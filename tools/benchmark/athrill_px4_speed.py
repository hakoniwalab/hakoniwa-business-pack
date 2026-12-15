#!/usr/bin/env python3
"""Speed of the Athrill PX4 x500 with Gazebo and with Hakoniwa Drone on the same board.

    athrill_px4_speed.py setup [GZ_DIR HK_DIR]   first prepare px4-gazebo and px4-hakoniwa-viewer, and
                                                 start and stop px4-gazebo once
                                                 (tools/recipe/athrill_pixhawk.py); GZ_DIR and HK_DIR are the
                                                 directories that hold those checkouts (default: this one's parent)
    athrill_px4_speed.py run KIND:I [KIND:I ...] kinds: gz same0 same1 hako1; round 0 is a trial
    athrill_px4_speed.py report

Works in work/benchmark/athrill-px4-speed (or $ATHRILL_PX4_SPEED_DIR) and changes nothing in the Recipe
workspaces. macOS and Linux. Results and method: docs/athrill-px4-physics-speed-ja.md.
gz: Gazebo. same0/same1: Hakoniwa Drone on gz's board, sensor models and 500 us step, without/with
the aircraft worker thread. hako1: Hakoniwa Drone as the Recipe ships it.
"""
import json, os, platform, re, shutil, signal, statistics, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
K = Path(os.environ.get("ATHRILL_PX4_SPEED_DIR", ROOT / "work/benchmark/athrill-px4-speed")).resolve()
MAC = platform.system() == "Darwin"
LIB = ".dylib" if MAC else ".so"
DEVICE_REV = "21ccbb78cbd115a60897bfb3a42f676c7fb8d950"   # athrill-device main with #205
PORT = 5771
REC = "hakoniwa-business-pack/work/recipes/"
GZW = REC + "athrill-pixhawk-px4-gazebo-x500-viewer"
HKW = REC + "athrill-pixhawk-px4-hakoniwa-x500-viewer"

TIMER = r'''// speed measurement only: wall time in the physics and in the sensor host
#pragma once
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
namespace speed_timer {
inline int64_t physics_ns = 0, sensors_ns = 0, steps = 0;
inline int64_t now() { return std::chrono::steady_clock::now().time_since_epoch().count(); }
struct Timer {
	int64_t& sum; int64_t t0;
	explicit Timer(int64_t& s) : sum(s), t0(now()) {}
	~Timer() { sum += now() - t0; }
};
inline void step() {
	static std::FILE *f = std::getenv("SPEED_TIMER_LOG") ? std::fopen(std::getenv("SPEED_TIMER_LOG"), "w") : nullptr;
	if (++steps % 1000 == 0 && f) {
		const auto wall = std::chrono::duration_cast<std::chrono::nanoseconds>(
			std::chrono::system_clock::now().time_since_epoch()).count();
		std::fprintf(f, "%lld %lld %lld %lld\n", (long long)steps, (long long)wall, (long long)physics_ns, (long long)sensors_ns);
		std::fflush(f);
	}
}
}
'''

def sh(*a, **k):
    r = subprocess.run([str(x) for x in a], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **k)
    if r.returncode:
        sys.exit(f"FAILED: {' '.join(map(str, a))}\n{r.stdout[-3000:]}")
    return r.stdout

def clone_file(a, b):
    sh(*(["cp", "-c"] if MAC else ["cp", "--reflink=auto", "--sparse=always"]), a, b)

def once(path, old, new):
    t = path.read_text()
    assert t.count(old) == 1, (path, t.count(old), old)
    path.write_text(t.replace(old, new))

def cache(path):
    out = {}
    for l in path.read_text().splitlines():
        m = re.match(r"^(\w+):(?!INTERNAL|STATIC)\w+=(.*)$", l)
        if m and re.match(r"(HAKO|ATHRILL_|CMAKE_PREFIX_PATH$|CMAKE_BUILD_TYPE$|Boost_INCLUDE_DIR$)", m[1]) and m[2]:
            out[m[1]] = m[2]
    return out

def paths():
    return json.loads((K / "paths.json").read_text())

def setup(gz, hk):
    gz, hk = Path(gz).resolve(), Path(hk).resolve()
    K.mkdir(parents=True, exist_ok=True)
    (K / "paths.json").write_text(json.dumps({"gz": str(gz), "hk": str(hk)}))
    G, H = gz / GZW, hk / HKW
    if not (G / "state/device_config-run.txt").is_file():
        sys.exit("start px4-gazebo once and stop it (tools/recipe/athrill_pixhawk.py): its first start writes "
                 f"{G}/state/device_config-run.txt")
    # the two in-process plugins, from one athrill-device revision, with the timers
    dev = K / "athrill-device"
    if not dev.exists():
        sh("git", "clone", "-q", "https://github.com/hakoniwalab/athrill-device.git", dev)
    sh("git", "-C", dev, "checkout", "-q", "-f", DEVICE_REV)
    src = dev / "board/common/src"
    (src / "speed_timer.hpp").write_text(TIMER)
    inc = '#include "speed_timer.hpp"\n'
    rt = src / "hako_sensor_host_runtime.cpp"
    once(rt, '#include "hako_sensor_host_runtime.hpp"\n', '#include "hako_sensor_host_runtime.hpp"\n' + inc)
    once(rt, "	checkChipPeriods(state);\n	std::string error;\n",
         "	speed_timer::step();\n	speed_timer::Timer timer(speed_timer::sensors_ns);\n	checkChipPeriods(state);\n	std::string error;\n")
    once(rt, "	/* HIL time = host time + base:", "	speed_timer::Timer timer(speed_timer::sensors_ns);\n	/* HIL time = host time + base:")
    ip = src / "hako_sensor_device_link_inproc.cpp"
    once(ip, "		callback_->onReceiveMessage(0);\n		return true;", "		speed_timer::Timer timer(speed_timer::physics_ns);\n		callback_->onReceiveMessage(0);\n		return true;")
    ip.write_text(inc + ip.read_text())
    gl = dev / "board/gazebo/src/hako_sensor_device_link_gz.cpp"
    once(gl, "	if (!state.server->RunOnce(false)) {",
         "	bool ran;\n	{ speed_timer::Timer timer(speed_timer::physics_ns); ran = state.server->RunOnce(false); }\n	if (!ran) {")
    gl.write_text(inc + gl.read_text())
    cg, ch = cache(G / "build-gz/CMakeCache.txt"), cache(H / "build-inproc/CMakeCache.txt")
    prefix = f"{gz}/athrill-device-gazebo/board/gazebo/.pixi/envs/default;{gz}/hakoniwa-business-pack/work/foundation/install"
    cg["CMAKE_PREFIX_PATH"] = prefix
    ch.update(HAKO_SENSOR_DEVICE_SENSOR_HOST="ON", HAKONIWA_SENSOR_ADAPTER_DIR=cg["HAKONIWA_SENSOR_ADAPTER_DIR"],
              HAKONIWA_SENSOR_ADAPTER_AIRSIM_DIR=cg["HAKONIWA_SENSOR_ADAPTER_AIRSIM_DIR"],
              Boost_INCLUDE_DIR=cg["Boost_INCLUDE_DIR"], Boost_NO_BOOST_CMAKE="ON",
              CMAKE_PREFIX_PATH=f"{hk}/hakoniwa-business-pack/work/foundation/install")
    env = {k: v for k, v in os.environ.items() if not k.startswith("DYLD_")}
    for d, c, target in (("build-gz", cg, "hako_sensor_device_gz"), ("build-inproc", ch, "hako_sensor_device_inproc_motor")):
        sh("cmake", "-S", dev / "board/common", "-B", K / d, *[f"-D{a}={b}" for a, b in c.items()], env=env)
        sh("cmake", "--build", K / d, "--target", target, "--parallel", env=env)
        print("built", d)
    # Hakoniwa Drone: its own copy; the "same" airframe has no own sensor models and no CSV logs
    if not (K / "drone").exists():
        sh("cp", "-cR" if MAC else "-R", H / "drone-core-bin", K / "drone")
    a = K / "drone/config/drone/x500-athrill-px4"
    c = json.loads((a / "drone_config_0.json").read_text())
    c["simulation"]["sensorModels"] = False
    c["simulation"]["logging"] = {"mode": "none"}
    b = K / "drone/config/drone/x500-athrill-px4-same"
    b.mkdir(exist_ok=True)
    (b / "drone_config_0.json").write_text(json.dumps(c, indent=2))
    # the first boot with the x500 parameters for gz's board (BMI055 only) and gz's second MAVLink
    st, kit = K / "same-state", H / "run-kit"
    shutil.rmtree(st, ignore_errors=True); st.mkdir()
    p = [l for l in (kit / "docs/px4/x500-hakoniwa-params.sh").read_text().splitlines()
         if not re.match(r"param set CAL_(ACC|GYRO)\d_ID|param save", l)]
    p += ["param set CAL_ACC0_ID 4259850", "param set CAL_GYRO0_ID 4325386", "param set CAL_ACC1_ID 0", "param set CAL_GYRO1_ID 0",
          "param set MAV_1_CONFIG 102", "param set MAV_1_MODE 0", "param set SER_TEL2_BAUD 57600", "param save"]
    (st / "x500.sh").write_text("\n".join(p) + "\n")
    ex = kit / "examples/px4-hakoniwa"
    sh("sh", kit / "examples/px4-sih/make-sd-image.sh", st / "sd.img")
    sh("python3", ex / "put-sd-file.py", st / "sd.img", st / "x500.sh", "X500.SH")
    L = (ex / "first-boot-config-run.txt").read_text()
    for x, y in ((" fram.bin", f" {st}/fram.bin"), (" sd.img", f" {st}/sd.img"), (" first-boot.nsh", f" {ex}/first-boot.nsh")):
        assert L.count(x) == 1, x
        L = L.replace(x, y)
    (st / "first-boot.txt").write_text(L)
    with open(st / "first-boot.log", "wb") as f:
        subprocess.run([H / "build-athrill3/athrill3", "-c1", "-m", ex / "memory.txt", "-d", st / "first-boot.txt", "-t", "8640000000",
                        firmware(hk)], cwd=st, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    log = (st / "first-boot.log").read_bytes()
    if b"SYS_AUTOSTART: curr: 0 -> new: 4019" not in log or re.search(rb"Parameter .* not found", log):
        sys.exit("first boot failed: " + str(st / "first-boot.log"))
    print("setup done")

def firmware(hk):
    return next((Path(hk) / "hakoniwa-business-pack/work/inputs").glob("px4-v1.17.0/px4_fmu-v5_default.elf"))

def config(kind, d):
    p = paths(); G, H = Path(p["gz"]) / GZW, Path(p["hk"]) / HKW
    gz, same = kind == "gz", kind.startswith("same")
    ex = H / "run-kit/examples/px4-hakoniwa"
    src = G / "state/device_config-run.txt" if gz else ex / "device_config-run.txt"
    state = K / "same-state" if same else G / "state" if gz else H / "state"
    for f in ("fram.bin", "sd.img"):
        clone_file(state / f, d / f)
    drop = ["UDP_PEER", "TCP_PORT", "PUBLISH_ASSET", "FRAM_FILE", "SDCARD_IMAGE", "HAKO_AIRCRAFT_WORKER"]
    drop += ["DEVICE_PLUGIN"] if gz else ["HAKO_AIRCRAFT_CONFIG_PATH"]
    drop += ["DEVICE_TREE", "DEVICE_PLUGIN"] if same else []
    L = [l for l in src.read_text().splitlines() if not any(x in l for x in drop)]
    L += [f"DEVICE_CONFIG_STM32_FRAM_FILE {d}/fram.bin", f"DEVICE_CONFIG_STM32_SDCARD_IMAGE {d}/sd.img", f"DEVICE_CONFIG_STM32_UART2_TCP_PORT {PORT}"]
    lib = K / ("build-gz/libhako_sensor_device_gz" + LIB if gz else "build-inproc/libhako_sensor_device_inproc_motor" + LIB)
    if gz or same:
        L += [f"DEVICE_CONFIG_DEVICE_PLUGIN_0 hakoniwa%2Csensor-device={lib}", f"DEVICE_CONFIG_DEVICE_PLUGIN_1 hakoniwa%2Csensor-instance={lib}"]
    if not gz:
        L += [f"HAKO_AIRCRAFT_WORKER {kind[-1]}", f"HAKO_AIRCRAFT_CONFIG_PATH {K}/drone/config/drone/x500-athrill-px4" + ("-same" if same else "")]
    if same:
        L += [f"DEVICE_CONFIG_DEVICE_TREE {G}/state/pixhawk4-hakoniwa-sensors-lite.dtb",
              f"HAKO_SENSOR_DEVICE_SENSORS {p['gz']}/athrill-device-gazebo/board/gazebo/examples/px4-x500/sensors/sensors.json",
              "HAKO_AIRCRAFT_PHYSICS_STEP_USEC 500"]
    (d / "cfg.txt").write_text("\n".join(L) + "\n")
    mem = Path(p["gz"]) / "athrill-device-gazebo/board/gazebo/examples/px4-x500/memory.txt" if gz else ex / "memory.txt"
    return mem, d if gz else K / "drone"

def cpu(pid):
    if not MAC:
        v = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(v[11]) + int(v[12])) / os.sysconf("SC_CLK_TCK")
    s = 0.0
    for x in subprocess.check_output(["ps", "-o", "cputime=", "-p", str(pid)], text=True).strip().split(":"):
        s = s * 60 + float(x)
    return s

def run(kind, i):
    p = paths(); d = K / "runs" / f"{kind}-{i}"
    shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    mem, cwd = config(kind, d)
    env = dict(os.environ, SPEED_TIMER_LOG=str(d / "timer.txt"))
    if kind == "gz":
        pixi = shutil.which("pixi") or os.path.expanduser("~/.pixi/bin/pixi")
        toml = Path(p["gz"]) / "athrill-device-gazebo/board/gazebo/pixi.toml"
        env.update(json.loads(subprocess.check_output([pixi, "shell-hook", "--json", "--manifest-path", toml, "--frozen"], text=True))["environment_variables"])
    ath = Path(p["hk"]) / HKW / "build-athrill3/athrill3"      # one athrill3 and one PX4 ELF for every run
    py = Path(p["hk"]) / "hakoniwa-business-pack/work/foundation/install/python/bin/python"
    fly = Path(p["hk"]) / "athrill-target-stm32/examples/px4-hakoniwa/fly.py"
    a = subprocess.Popen([ath, "-c1", "-m", mem, "-d", d / "cfg.txt", "-t", "-1", firmware(p["hk"])], cwd=cwd, env=env,
                         stdout=open(d / "ath.log", "wb"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    r = {"kind": kind, "i": i, "load1": os.getloadavg()[0]}
    try:
        time.sleep(3)
        f = subprocess.Popen([py, "-u", fly, f"tcp:127.0.0.1:{PORT}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        with open(d / "fly.log", "w") as log:
            for l in f.stdout:
                log.write(l); log.flush()
                if l.startswith("armed"):
                    c0, r["t0"] = cpu(a.pid), time.time()
                if l.startswith("RTF"):
                    c1, r["t1"] = cpu(a.pid), time.time()
                    r.update(rtf=float(l.split()[1]), cpu=round(c1 - c0, 2), cores=round((c1 - c0) / (r["t1"] - r["t0"]), 2))
                if l.startswith("max"):
                    r["alt"] = re.search(r"last 10 s (.*) m \(", l)[1]
                if l.startswith(("PASS", "FAIL")):
                    r["result"] = l.strip()
        f.wait()
    finally:
        a.send_signal(signal.SIGTERM)
        try:
            a.wait(15)
        except subprocess.TimeoutExpired:
            a.kill(); a.wait()
    t = d / "timer.txt"
    if t.exists() and "t1" in r:
        v = [list(map(int, l.split())) for l in t.read_text().splitlines() if len(l.split()) == 4]
        v = [x for x in v if r["t0"] + 1 <= x[1] / 1e9 <= r["t1"] - 1]
        if len(v) > 10:
            s = (v[-1][0] - v[0][0]) * 500e-6                         # simulated seconds (500 us steps)
            r.update(sim_s=s, wall_ms=(v[-1][1] - v[0][1]) / 1e6 / s, physics_ms=(v[-1][2] - v[0][2]) / 1e6 / s,
                     sensors_ms=(v[-1][3] - v[0][3]) / 1e6 / s)
    (d / "sd.img").unlink()
    (d / "result.json").write_text(json.dumps(r))
    print(" ".join(f"{k}={round(v, 2) if isinstance(v, float) else v}" for k, v in r.items() if k not in ("t0", "t1")), flush=True)
    time.sleep(2)

def report():
    R = [json.loads(f.read_text()) for f in sorted((K / "runs").glob("*/result.json"))]
    R = [r for r in R if r["i"] > 0]        # round 0 is the trial
    by = lambda k: sorted((r for r in R if r["kind"] == k), key=lambda r: r["i"])
    for k in ("gz", "same0", "same1", "hako1"):
        v = by(k)
        if not v:
            continue
        m = lambda n: statistics.median(r[n] for r in v if n in r)
        x = [r.get("rtf", 0) for r in v]
        print(f"{k:6} n={len(v)} PASS={sum(r.get('result') == 'PASS' for r in v)} rtf median {statistics.median(x)} range {min(x)}-{max(x)} {x} cores {m('cores')}")
        if "wall_ms" in v[0]:
            w, ph, se = m("wall_ms"), m("physics_ms"), m("sensors_ms")
            print(f"       ms per simulated second: wall {w:.1f} physics {ph:.1f} sensors {se:.1f} rest {w - ph - se:.1f}" +
                  ("  (physics and sensors run beside the firmware)" if k == "same1" else ""))
    g = {r["i"]: r["rtf"] for r in by("gz")}
    for k in ("same0", "same1", "hako1"):
        q = [round(r["rtf"] / g[r["i"]], 2) for r in by(k) if r["i"] in g]
        if q:
            print(f"{k}/gz per round {q} median {statistics.median(q)}")

if __name__ == "__main__":
    if len(sys.argv) in (2, 4) and sys.argv[1] == "setup":
        setup(*(sys.argv[2:] or [ROOT.parent, ROOT.parent]))
    elif len(sys.argv) > 2 and sys.argv[1] == "run":
        for s in sys.argv[2:]:
            k, i = s.split(":"); run(k, int(i))
    elif sys.argv[1:] == ["report"]:
        report()
    else:
        sys.exit(__doc__)
