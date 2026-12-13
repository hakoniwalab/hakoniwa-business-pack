"""Stage the RX line-trace fixture and check a completed run."""

import argparse
import ctypes
import json
import math
import os
import re
import runpy
import shutil
import sys
from collections import Counter
from pathlib import Path


def stage_core_config(run: Path, prefix: Path) -> None:
    build_config = prefix / "etc/cpp_core_config.json"
    mmap = run / "mmap"
    mmap.mkdir()
    config = json.loads(build_config.read_text(encoding="utf-8"))
    config.update(shm_type="mmap", core_mmap_path=str(mmap))
    Path(os.environ["HAKO_CONFIG_PATH"]).write_text(
        json.dumps(config, indent=2) + "\n", encoding="utf-8"
    )

def stage_fixture(run: Path) -> None:
    prefix = Path(os.environ["HAKO_PREFIX"])
    demo = prefix / "share/hakoniwa-qemu/linetrace"
    root = prefix / "share/hakoniwa-mujoco-robots"
    stage_core_config(run, prefix)

    pdu = run / "pdu"
    pdu.mkdir()
    for filename in ("rx.json", "rx-pdutypes.json"):
        shutil.copyfile(demo / "pdu" / filename, pdu / filename)
    shutil.copyfile(demo / "pdu/bridge.json", pdu / "linetrace-asset-pdudef.json")
    shutil.copyfile(root / "config/tb3-pdutypes.json", pdu / "tb3-pdutypes.json")

    shutil.copyfile(demo / "linetrace_world.xml", run / "linetrace_world.xml")

    original = root / "config/assets/tb3-hakoniwa-asset.json"
    manifest = json.loads(original.read_text())
    manifest["name"] = "tb3_linetrace_asset"
    manifest["model"] = str(run / "linetrace_world.xml")
    for field in ("pdu_def", "endpoint", "runtime_config"):
        if field in manifest:
            manifest[field] = str((original.parent / manifest[field]).resolve())
    manifest["components"] = [
        {**component, "config": str((original.parent / component["config"]).resolve())}
        for component in manifest["components"] if component["id"] != "color_camera"
    ]
    (run / "tb3-linetrace-asset.json").write_text(json.dumps(manifest, indent=2) + "\n")


# The QEMU component installs Core without hakopy. Bind the callback functions
# used by Urban's Pacer directly to the same installed libassets as the C assets.
class PacerCore:
    HAKO_ASSET_MODEL_CONTROLLER = 1
    callback = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)

    class Callbacks(ctypes.Structure):
        pass

    Callbacks._fields_ = [
        ("on_initialize", callback),
        ("on_simulation_step", callback),
        ("on_manual_timing_control", callback),
        ("on_reset", callback),
    ]

    def __init__(self, library: Path) -> None:
        core = ctypes.CDLL(str(library))
        core.hako_asset_register.argtypes = (
            ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(self.Callbacks),
            ctypes.c_longlong, ctypes.c_int,
        )
        core.hako_asset_start_no_wait.argtypes = (ctypes.c_void_p,)
        core.hako_asset_usleep_no_wait.argtypes = (ctypes.c_longlong, ctypes.c_void_p)
        core.hako_asset_current_time.argtypes = ()
        core.hako_asset_current_time.restype = ctypes.c_longlong
        core.hako_asset_simulation_time.argtypes = ()
        core.hako_asset_simulation_time.restype = ctypes.c_longlong
        self.core = core

    def asset_register(self, name, config, callbacks, delta_usec, model):
        self.callbacks = self.Callbacks(*(
            self.callback(callbacks[field]) if callbacks[field] else self.callback()
            for field, _ in self.Callbacks._fields_
        ))
        return self.core.hako_asset_register(
            name.encode(), os.fsencode(config), ctypes.byref(self.callbacks), delta_usec, model
        ) == 0

    def start(self):
        return self.core.hako_asset_start_no_wait(None) == 0

    def usleep(self, usec):
        return self.core.hako_asset_usleep_no_wait(usec, None) == 0

    def asset_current_time(self):
        return self.core.hako_asset_current_time()

    def simulation_time(self):
        return self.core.hako_asset_simulation_time()


def verify_lap(run: Path) -> None:
    trace = run / "bridge.log"
    if not trace.is_file():
        raise SystemExit(f"Line-trace log is missing: {trace}")
    pattern = re.compile(
        r"^t=\s*([\d.]+) s\s+x=\s*(-?[\d.]+)\s+y=\s*(-?[\d.]+).*"
        r"\bticks=(\d+)\s+steps=(\d+)"
    )
    samples = []
    for line in trace.read_text().splitlines():
        match = pattern.match(line)
        if match and int(match[5]) > 0:
            samples.append((*map(float, match.group(1, 2, 3)), int(match[4]), int(match[5])))

    if not samples:
        raise SystemExit("No Rust control steps were observed.")
    if any(right[4] <= left[4] or right[0] <= left[0] for left, right in zip(samples, samples[1:])):
        raise SystemExit("Logged guest step counts and simulation times must advance.")

    start_t, start_x, start_y, _, _ = samples[0]
    previous = math.atan2(start_y - 0.5, start_x)
    turn = 0.0
    visited = set()
    ticks = Counter()
    print(f"Recorded {len(samples)} control samples through t={samples[-1][0]:.2f} s.")
    for t, x, y, interrupts, steps in samples:
        angle = math.atan2(y - 0.5, x)
        turn += math.remainder(angle - previous, math.tau)
        previous = angle
        ticks[interrupts] += 1
        if x > 0.7:
            visited.add("right")
        if y > 0.8:
            visited.add("top")
        if x < -0.7:
            visited.add("left")
        if turn >= math.tau and math.hypot(x - start_x, y - start_y) < 0.15 and len(visited) == 3:
            if ticks.most_common(1)[0][0] != 10:
                raise SystemExit(f"CMT0 interrupts per step: {ticks.most_common()}")
            print(f"PASS: full lap in {t - start_t:.2f} simulated seconds. CMT0 mode=10; guest steps={steps}.")
            break
    else:
        raise SystemExit(f"Full lap not observed. Winding={turn / math.tau:.2f} turns; regions={sorted(visited)}.")


def latest_session() -> Path:
    repository = Path(__file__).resolve().parents[2]
    work = repository / Path(os.environ.get("HAKONIWA_WORK_DIR") or "work").expanduser()
    runs = work / "recipes/qemu-rx-hakoniwa/runs"
    sessions = []
    for session in runs.glob("run-*"):
        if session.is_dir():
            stat = session.stat()
            sessions.append((getattr(stat, "st_birthtime", stat.st_mtime), session))
    if not sessions:
        raise SystemExit(f"No line-trace sessions found in {runs}")
    return max(sessions)[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("prepare").add_argument("run_directory", type=Path)
    operations.add_parser("prepare-determinism").add_argument("run_directory", type=Path)
    pace = operations.add_parser("pace")
    pace.add_argument("library", type=Path)
    pace.add_argument("pacer", type=Path)
    pace.add_argument("arguments", nargs=argparse.REMAINDER)
    verify = operations.add_parser("verify").add_mutually_exclusive_group(required=True)
    verify.add_argument("run_directory", type=Path, nargs="?")
    verify.add_argument("--latest", action="store_true")
    args = parser.parse_args()
    if args.operation == "pace":
        sys.modules["hakopy"] = PacerCore(args.library)
        return runpy.run_path(str(args.pacer))["main"](args.arguments)
    if args.operation == "prepare":
        stage_fixture(args.run_directory.resolve())
    elif args.operation == "prepare-determinism":
        run = args.run_directory.resolve()
        run.mkdir(parents=True, exist_ok=True)
        stage_core_config(run, Path(os.environ["HAKO_PREFIX"]))
        (run / "bios.bin").write_bytes(bytes(16))
    else:
        run = latest_session() if args.latest else args.run_directory.resolve()
        print(f"Verifying line-trace session {run}", flush=True)
        verify_lap(run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
