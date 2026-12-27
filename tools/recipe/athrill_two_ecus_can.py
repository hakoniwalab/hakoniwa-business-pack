#!/usr/bin/env python3
"""Build and run examples/athrill-two-ecus-can from sibling checkouts.

    python tools/recipe/athrill_two_ecus_can.py doctor
    python tools/recipe/athrill_two_ecus_can.py fetch
    python tools/recipe/athrill_two_ecus_can.py build rh850
    python tools/recipe/athrill_two_ecus_can.py build
    python tools/recipe/athrill_two_ecus_can.py run --runs 2
    python tools/recipe/athrill_two_ecus_can.py build screen
    python tools/recipe/athrill_two_ecus_can.py run --screen --real-time
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from workdir import recipe_root  # noqa: E402

RECIPE_ID = "athrill-two-ecus-can"
EXAMPLE = ROOT / "examples" / RECIPE_ID
WORK = recipe_root(ROOT, RECIPE_ID)
DOWNLOADS = WORK / "downloads"
BUILD = WORK / "build"
PARTS = WORK / "parts"
RUNS = WORK / "runs"

GCC = "athrill-gcc-package.tar.gz"
CFG = "cfg-1.9.7-x86_64-unknown-linux-gnu.tar.gz"
BUSYBOX = "busybox-1.36.1.tar.bz2"
ARCHIVES = {
    GCC: ("https://github.com/toppers/athrill-gcc-v850e2m/releases/download/v1.1/" + GCC,
          236202431, "b36aa32c1407cbae49e1120b264ae48abeeb682f06807874f3aacfeb948702f5", "GPL"),
    CFG: ("https://github.com/mitsut/cfg/releases/download/1.9.7/" + CFG,
          20569162, "255c4eebdc3b20029caa3a7d2c347f16a612ae6447dd05219efc9b423d47477b", "TOPPERS"),
    BUSYBOX: ("https://busybox.net/downloads/" + BUSYBOX,
              2525473, "b8cc24c9574d809e7279c3be349795c5d5ceb6fdf19ca709f80cde50e47de314", "GPL-2.0"),
}
LINUX_URL = "https://github.com/raspberrypi/linux.git"
LINUX_COMMIT = "73f9ff1d14b6117a23b9e089aa1481598ac8eb66"
UBUNTU = "ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09"
PROBE_IMAGES = {
    "linux/arm64": "ubuntu@sha256:90aa95dc2dc1c90f4757324b71c82f19bcafc69e46b22ac44fa3aeef7541a563",
    "linux/amd64": "ubuntu@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a",
}
MIN_FREE_BYTES = 10_000_000_000
IMAGES = {name: f"athrill-two-ecus-{name}" for name in ("ecu", "linux", "ros", "screen")}
VOLUME = "athrill-two-ecus-linux"


def source(name: str) -> Path:
    variable = name.upper().replace("-", "_") + "_ROOT"
    path = Path(os.environ.get(variable) or ROOT.parent / name).expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"missing {name}: {path} (set {variable})")
    return path


def command(*args, **kwargs):
    print(">", subprocess.list2cmdline([str(arg) for arg in args]), flush=True)
    return subprocess.run(args, check=True, cwd=WORK, **kwargs)


def doctor() -> int:
    failures = []

    def check(label, ok, help_text):
        print(f"{'OK' if ok else 'NG'} {label}" + ("" if ok else f": {help_text}"))
        if not ok:
            failures.append(label)

    for name in ("git", "cmake", os.environ.get("CC", "cc"), os.environ.get("CXX", "c++")):
        check(name, shutil.which(name), f"install {name} or put it on PATH")
    free = shutil.disk_usage(WORK).free
    check(f"disk space ({free / 1e9:.1f} GB free)", free >= MIN_FREE_BYTES, "free at least 10 GB")
    with socket.socket() as port:
        try:
            port.bind(("", 5987))
        except OSError as exc:
            check("port 5987", False, str(exc))
        else:
            check("port 5987", True, "")

    def probe(*args):
        try:
            result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            return result.stdout if result.returncode == 0 else None
        except OSError:
            return None

    running = probe("docker", "info") is not None
    check("Docker", running, "install and start Docker and check daemon access")
    docker_free = None
    for platform, image in PROBE_IMAGES.items():
        test = ("df", "-Pk", "/") if docker_free is None else ("true",)
        output = probe("docker", "run", "--rm", "--platform", platform, image, *test) if running else None
        check(f"Docker {platform}", output is not None,
              f"enable {platform} emulation in Docker Desktop or configure binfmt/QEMU on Linux "
              "and check access to the Ubuntu image")
        if output is not None and docker_free is None:
            try:
                # POSIX df reports available 1024-byte blocks in the fourth column.
                docker_free = int(output.splitlines()[-1].split()[3]) * 1024
            except (IndexError, ValueError):
                continue
    if docker_free is None:
        check("Docker disk space", False, "check that df -Pk / works inside an Ubuntu container")
    else:
        check(f"Docker disk space ({docker_free / 1e9:.1f} GB free)", docker_free >= MIN_FREE_BYTES,
              "free at least 10 GB inside Docker: raise the disk limit in Docker Desktop "
              "or remove images and build cache you no longer need. A full disk can make apt report "
              "'At least one invalid signature was encountered'")
    return int(bool(failures))


def verify_archive(path: Path, name: str) -> None:
    _, size, expected, _ = ARCHIVES[name]
    actual = path.stat().st_size
    if actual != size:
        raise ValueError(f"{path}: expected {size} bytes, got {actual}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise ValueError(f"{path}: SHA-256 mismatch")


def verify_linux(path: Path) -> None:
    commit = command("git", "--git-dir", path, "rev-parse", "--verify", "FETCH_HEAD^{commit}",
                     stdout=subprocess.PIPE, text=True).stdout.strip()
    if commit != LINUX_COMMIT:
        raise ValueError(f"{path}: expected Linux commit {LINUX_COMMIT}, got {commit}")


def fetch() -> None:
    for name, (url, size, _, licence) in ARCHIVES.items():
        print(f"{name}  {url}  {size} bytes  {licence}")
    print(f"linux.git  {LINUX_URL}  {LINUX_COMMIT}  about 280 MB  GPL-2.0")
    print("Docker builds (sizes depend on platform and apt packages)")
    print(f"  {UBUNTU}  Ubuntu packages, individual licences")
    print("  ros:jazzy  ROS 2 Apache-2.0 and BSD, Ubuntu packages with individual licences", flush=True)
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    for name, (url, _, _, _) in ARCHIVES.items():
        path = DOWNLOADS / name
        if path.exists():
            verify_archive(path, name)
            continue
        with tempfile.TemporaryDirectory(dir=DOWNLOADS) as staging:
            temporary = Path(staging) / name
            urllib.request.urlretrieve(url, temporary)
            verify_archive(temporary, name)
            temporary.replace(path)
    linux = DOWNLOADS / "linux.git"
    if linux.exists():
        verify_linux(linux)
        return
    with tempfile.TemporaryDirectory(dir=DOWNLOADS) as staging:
        temporary = Path(staging) / "linux.git"
        command("git", "init", "--bare", temporary)
        command("git", "--git-dir", temporary, "fetch", "--depth", "1", LINUX_URL, LINUX_COMMIT)
        verify_linux(temporary)
        temporary.rename(linux)


def athrill_options() -> list[str]:
    return [
        "-DCMAKE_BUILD_TYPE=Release", f"-DATHRILL_SOURCE_DIR={source('athrill')}",
        f"-DATHRILL_SLJIT_DIR={source('sljit')}", f"-DATHRILL_DEVICE_DIR={source('athrill-device')}",
        "-DATHRILL_ENABLE_HAKONIWA=OFF",
        "-DATHRILL_ENABLE_MULTI_INSTANCE=ON", "-DBUILD_TESTING=OFF",
    ]


def build_rh850() -> None:
    rh850 = BUILD / "rh850"
    command("cmake", "-S", source("athrill-target-rh850f1x"), "-B", rh850, *athrill_options(),
            "-DATHRILL_ENABLE_MROS=OFF", "-DRH850_ENABLE_DEVICE_BUS_CAN=ON")
    command("cmake", "--build", rh850, "--parallel", "4", "--target", "athrill3")
    shutil.copy2(rh850 / "athrill3", PARTS)


def build_athrill() -> None:
    build_rh850()
    arm = BUILD / "armv8a"
    command("cmake", "-S", source("athrill-target-armv8a"), "-B", arm, *athrill_options(),
            f"-DATHRILL_ARM_COMMON_DIR={source('athrill-arm-common')}",
            f"-DATHRILL_DEVICE_YAML_SOURCE_DIR={source('libyaml')}",
            "-DATHRILL_ENABLE_JIT=ON", "-DATHRILL_BUILD_CPU_MODULE=ON", "-DATHRILL_DEVICE_BUILD_BUS=ON")
    command("cmake", "--build", arm, "--parallel", "4", "--target", "athrill-cpu-armv8a", "athrill_device_bus")
    for output in (arm / "athrill-cpu-armv8a.so", arm / "athrill-device/athrill_device_bus.so"):
        shutil.copy2(output, PARTS)


def build_image(name: str, platform: str = "") -> None:
    docker = EXAMPLE / "docker"
    options = ["--platform", platform] if platform else []
    command("docker", "build", *options, "-t", IMAGES[name], "-f", docker / f"{name}.Dockerfile",
            DOWNLOADS if name == "ecu" else docker)


def build_ecus() -> None:
    for name in (GCC, CFG):
        verify_archive(DOWNLOADS / name, name)
    schema = DOWNLOADS / "schema"
    if schema.exists():
        for name in ("AUTOSAR_4-0-3_STRICT.xsd", "xml.xsd"):
            if not (schema / name).is_file():
                raise FileNotFoundError(f"missing {schema / name}")
        print(f"Using official AUTOSAR schema files in {schema}", flush=True)
        schema_mount = ["-v", f"{schema}:/schema:ro"]
    else:
        print("Using schema-stand-in.xsd (accepts every content without AUTOSAR validation)", flush=True)
        schema_mount = []
    repo = source("hakoniwa-ecu-multiplay")
    build_image("ecu", "linux/amd64")
    command("docker", "run", "--rm", "--pull", "never", "--network", "none", "--platform", "linux/amd64",
            "-v", f"{repo}:/source:ro", "-v", f"{EXAMPLE / 'ecu'}:/ecu:ro", *schema_mount,
            "-v", f"{PARTS}:/parts", IMAGES["ecu"], "sh", "/ecu/build.sh")


def build_linux() -> None:
    verify_archive(DOWNLOADS / BUSYBOX, BUSYBOX)
    verify_linux(DOWNLOADS / "linux.git")
    target = source("athrill-target-armv8a")
    build_image("linux")
    build_image("ros", "linux/arm64")
    command("sh", EXAMPLE / "linux/build.sh", target, BUILD / "linux", DOWNLOADS, LINUX_COMMIT)
    for name in ("linux.elf", "board.dtb"):
        shutil.copy2(BUILD / "linux" / name, PARTS)


def build_screen() -> None:
    build_image("linux")
    build_image("screen", "linux/arm64")
    with tempfile.TemporaryDirectory(dir=BUILD) as staging:
        container = command("docker", "create", "--platform", "linux/arm64", IMAGES["screen"], "true",
                            stdout=subprocess.PIPE, text=True).stdout.strip()
        try:
            with (Path(staging) / "root.tar").open("wb") as stream:
                command("docker", "export", container, stdout=stream)
        finally:
            command("docker", "rm", container)
        command("docker", "run", "--rm", "--pull", "never", "--network", "none",
                "-v", f"{EXAMPLE / 'linux'}:/linux:ro", "-v", f"{staging}:/work", "-w", "/work",
                IMAGES["linux"], "sh", "/linux/disk.sh")
        (Path(staging) / "root.img").replace(PARTS / "root.img")


def run(args) -> None:
    seconds = args.seconds or (45 if args.screen else 15)
    env = os.environ.copy()
    env["SCREEN"] = "1" if args.screen else ""
    env["REAL_TIME"] = "1" if args.real_time else ""
    RUNS.mkdir(parents=True, exist_ok=True)
    records = []
    for _ in range(args.runs):
        out = Path(tempfile.mkdtemp(dir=RUNS))
        records.append(out)
        print(f"Run: {out}", flush=True)
        picture = None
        if args.screen:
            picture = subprocess.Popen([sys.executable, EXAMPLE / "picture.py", out / "linux.txt", out / "graph.png"])
        try:
            command("sh", EXAMPLE / "run.sh", PARTS, out, str(seconds), env=env)
            if picture:
                status = picture.wait()
                if status:
                    raise subprocess.CalledProcessError(status, picture.args)
        finally:
            if picture and picture.poll() is None:
                picture.terminate()
                picture.wait()
    command(sys.executable, EXAMPLE / "check.py", *records)


def clean(downloads: bool) -> None:
    for kind, names, fmt in (("image", [name + ":latest" for name in IMAGES.values()], "{{.Repository}}:{{.Tag}}"),
                             ("volume", [VOLUME], "{{.Name}}")):
        existing = command("docker", kind, "ls", "--format", fmt, stdout=subprocess.PIPE, text=True)
        for name in names:
            if name in existing.stdout.splitlines():
                command("docker", kind, "rm", name)
    for path in ([BUILD, PARTS, DOWNLOADS] if downloads else [BUILD, PARTS]):
        if path.exists():
            print(f"Removing {path}", flush=True)
            shutil.rmtree(path)


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    commands.add_parser("fetch")
    builds = {"rh850": build_rh850, "athrill": build_athrill, "ecus": build_ecus,
              "linux": build_linux, "screen": build_screen}
    commands.add_parser("build").add_argument("target", nargs="?", choices=builds)
    simulate = commands.add_parser("run")
    simulate.add_argument("--seconds", type=positive)
    simulate.add_argument("--runs", type=positive, default=1)
    simulate.add_argument("--screen", action="store_true")
    simulate.add_argument("--real-time", action="store_true")
    commands.add_parser("clean").add_argument("--downloads", action="store_true")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    if args.command == "doctor":
        return doctor()
    if args.command == "fetch":
        fetch()
    elif args.command == "build":
        BUILD.mkdir(exist_ok=True)
        PARTS.mkdir(exist_ok=True)
        for target in ([args.target] if args.target else ["athrill", "ecus", "linux"]):
            builds[target]()
    elif args.command == "run":
        run(args)
    else:
        clean(args.downloads)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
