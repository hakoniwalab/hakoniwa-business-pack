#!/usr/bin/env python3
"""Operate the Business Pack Athrill Pixhawk validation Recipes."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
import zipfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from workdir import recipe_root, work_dir  # noqa: E402
from foundation_lib.runtime_upgrade import active_sessions  # noqa: E402
VIEWER_URL = (
    "http://127.0.0.1:8000/index.html?"
    "viewerConfigPath=/config/viewer-config-disturb-x500.json"
)
# PX4's TELEM1 MAVLink (UART2): a TCP listener by default, or UDP to these peers with
# `start <profile> --udp`, as examples/px4-hakoniwa/run.py of athrill-target-stm32 names them.
MAVLINK_TCP = "127.0.0.1:5760"
DEFAULT_PEERS = {"127.0.0.1@19410": "Hawkeye", "127.0.0.1@14550": "QGroundControl"}
# How start tells the Athrill asset, through the Launcher's environment. The Gazebo run.sh reads the same name.
UDP_PEERS_ENV = "MAVLINK_UDP_PEERS"

PROFILES = {
    "ardupilot": {
        "recipe_id": "athrill-pixhawk-ardupilot-dos-viewer",
        "recipe": ROOT / "recipes/examples/athrill-pixhawk-ardupilot-dos-viewer.yaml",
        "run": "examples/ardupilot-hakoniwa/run.sh",
        "firmware": "ARDUPILOT_ELF",
        "firmware_sha256": "cfa1b3f04f326ab91760c53b93503b669d4d62e2d43dd1ffc4d09cb15198eb2c",
        "extra": ROOT / "recipes/config/athrill-pixhawk/ardupilot-dos.txt",
        "scenario": "examples/ardupilot-hakoniwa/fly_and_attack.py",
    },
    "px4-gazebo": {
        "recipe_id": "athrill-pixhawk-px4-gazebo-x500-viewer",
        "recipe": ROOT / "recipes/examples/athrill-pixhawk-px4-gazebo-x500-viewer.yaml",
        "firmware": "PX4_ELF",
        "firmware_url": "https://github.com/hakoniwalab/athrill-target-stm32/releases/download/v0.5.0/px4_fmu-v5_default.elf",
        "firmware_sha256": "f8a78a13f3a545305cce45eeef677e4d436325ee6a6065b1753c387283f3d05e",
        "extra": ROOT / "recipes/config/athrill-pixhawk/px4-gazebo-viewer.txt",
        # flown by a person from QGroundControl: no scripted scenario
        "gazebo": True,
        "viewer": "threejs",
    },
    "px4-hakoniwa-viewer": {
        # the Gazebo profile's counterpart: the same ELF, athrill3 and viewer, with
        # Hakoniwa Drone's x500 (MuJoCo) inside the Athrill process
        "recipe_id": "athrill-pixhawk-px4-hakoniwa-x500-viewer",
        "recipe": ROOT / "recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-viewer.yaml",
        "run": "examples/px4-hakoniwa/run.sh",
        "firmware": "PX4_ELF",
        "firmware_url": "https://github.com/hakoniwalab/athrill-target-stm32/releases/download/v0.5.0/px4_fmu-v5_default.elf",
        "firmware_sha256": "f8a78a13f3a545305cce45eeef677e4d436325ee6a6065b1753c387283f3d05e",
        "extra": ROOT / "recipes/config/athrill-pixhawk/px4-hakoniwa-viewer.txt",
        "drone_release": "v5.2.0",
        "drone_sha256": {
            "mac.zip": "de7f4f340ffe2151e5d41aa1814a6a154bed067de7f17cc3b596e886e8b1b64b",
            "lnx.zip": "2c41dab2072592d47c38dcfd8a8b374da9af4bfa7e483a5193539b21674fc9e7",
        },
        "airframe": "config/drone/x500-athrill-px4",
        # flown by a person from QGroundControl: no scripted scenario
        "inproc": True,
        "viewer": "threejs",
    },
    "px4-hakoniwa": {
        "recipe_id": "athrill-pixhawk-px4-hakoniwa-x500",
        "recipe": ROOT / "recipes/examples/athrill-pixhawk-px4-hakoniwa-x500.yaml",
        "run": "examples/px4-hakoniwa/run.sh",
        "firmware": "PX4_ELF",
        "firmware_url": "https://github.com/hakoniwalab/athrill-target-stm32/releases/download/v0.5.0/px4_fmu-v5_default.elf",
        "firmware_sha256": "f8a78a13f3a545305cce45eeef677e4d436325ee6a6065b1753c387283f3d05e",
        "extra": ROOT / "recipes/config/athrill-pixhawk/px4-hakoniwa.txt",
        "scenario": "examples/px4-sih/verify/fly_scenario.py",
        "analyze": "examples/px4-sih/verify/analyze_ulog.py",
        "extract": "examples/px4-hakoniwa/get-sd-file.py",
        "drone_release": "v5.2.0",
        "drone_sha256": {
            "mac.zip": "de7f4f340ffe2151e5d41aa1814a6a154bed067de7f17cc3b596e886e8b1b64b",
            "lnx.zip": "2c41dab2072592d47c38dcfd8a8b374da9af4bfa7e483a5193539b21674fc9e7",
            "win.zip": "dd3d9b7f3b0ca2e2f00b533cfd09961f7cc85b7ccb8e8c77b68a06a9ecb4f080",
        },
        "hakoniwa_link": True,
    },
}


class RecipeError(RuntimeError):
    pass


def enter_workspace_if_needed() -> int | None:
    """Re-run this command through the managed non-interactive Workspace."""
    if os.environ.get("HAKONIWA_WORKSPACE_ACTIVE") == "1":
        return None
    command = [
        sys.executable,
        str(ROOT / "tools/workspace.py"),
        "run",
        "--",
        sys.executable,
        str(Path(__file__).resolve()),
        *sys.argv[1:],
    ]
    return run(command)


def workspace(profile: dict) -> Path:
    return recipe_root(ROOT, profile["recipe_id"])


def environment_file(profile: dict) -> Path:
    return workspace(profile) / "environment.json"


def launcher_file(profile: dict) -> Path:
    return workspace(profile) / "config/launcher.json"


def session_file(profile: dict) -> Path:
    return workspace(profile) / "runtime/launcher-session.json"


def run(
    command: list[str | Path],
    *,
    env: dict[str, str] | None = None,
    cwd: Path = ROOT,
) -> int:
    command_text = [str(item) for item in command]
    print(">", subprocess.list2cmdline(command_text), flush=True)
    return subprocess.run(command_text, cwd=cwd, env=env, check=False).returncode


def generic(command: str, profile: dict) -> int:
    return run(
        [
            sys.executable,
            str(ROOT / "tools/recipe.py"),
            command,
            "--recipe",
            str(profile["recipe"]),
        ]
    )


def load_variables(profile: dict) -> dict[str, str]:
    path = environment_file(profile)
    if not path.is_file():
        raise RecipeError(f"Recipe environment is missing: {path}; run configure first")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RecipeError(f"Recipe environment is invalid: {path}: {exc}") from exc
    variables = payload.get("variables")
    if not isinstance(variables, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in variables.items()
    ):
        raise RecipeError(f"Recipe environment has no string variables: {path}")
    return variables


def foundation_python(variables: dict[str, str]) -> str:
    python = variables.get("HAKO_FOUNDATION_PYTHON")
    if not python or not Path(python).is_file():
        raise RecipeError("Foundation Python is missing; run configure first")
    return python


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def host_release(
    system: str | None = None, machine: str | None = None
) -> dict[str, str]:
    """Return the published Drone archive contract for a supported native host."""
    system = platform.system() if system is None else system
    machine = platform.machine().lower() if machine is None else machine.lower()
    if (system, machine) == ("Darwin", "arm64"):
        return {"archive": "mac.zip", "library": ".dylib", "executable": ""}
    if system == "Linux" and machine in {"x86_64", "amd64"}:
        return {"archive": "lnx.zip", "library": ".so", "executable": ""}
    if system == "Windows" and machine in {"amd64", "x86_64"}:
        return {"archive": "win.zip", "library": ".dll", "executable": ".exe"}
    raise RecipeError(
        f"unsupported host {system} {machine}; expected macOS arm64, "
        "Linux x86_64, or Windows x64"
    )


def verify_sha256(path: Path, expected: str, label: str | None = None) -> None:
    actual = sha256(path)
    if actual != expected:
        raise RecipeError(
            f"{label or path.name} SHA-256 mismatch: {actual} != {expected}"
        )


def download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".download")
    print(f"> download {url}", flush=True)
    try:
        try:
            urllib.request.urlretrieve(url, temporary)
        except (OSError, urllib.error.URLError) as exc:
            raise RecipeError(f"Download failed: {url}: {exc}") from exc
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _safe_zip_members(archive: zipfile.ZipFile, destination: Path) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    root = destination.resolve()
    for member in members:
        target = (destination / member.filename).resolve()
        if target != root and root not in target.parents:
            raise RecipeError(f"unsafe path in Drone archive: {member.filename}")
    return members


def select_aircraft_service(paths: list[Path], system: str) -> Path:
    """Select the PX4 aircraft service without assuming the Windows filename."""
    candidates = []
    for path in paths:
        name = path.name.lower()
        if "main_hako_aircraft_service_px4" not in name:
            continue
        if system == "Windows" and path.suffix.lower() != ".exe":
            continue
        if system != "Windows" and path.suffix.lower() == ".exe":
            continue
        candidates.append(path)
    if len(candidates) != 1:
        found = ", ".join(str(path) for path in candidates) or "none"
        raise RecipeError(
            "Drone archive must contain exactly one PX4 aircraft service for "
            f"{system}; found {found}"
        )
    return candidates[0]


def extract_drone_archive(
    archive_path: Path, destination: Path, *, system: str | None = None
) -> Path:
    system = platform.system() if system is None else system
    temporary: Path | None = Path(
        tempfile.mkdtemp(prefix="drone-core-bin.", dir=destination.parent)
    )
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = _safe_zip_members(archive, temporary)
            archive.extractall(temporary, members)
            if system != "Windows":
                for member in members:
                    mode = (member.external_attr >> 16) & 0o777
                    target = temporary / member.filename
                    if mode and target.is_file():
                        target.chmod(mode)
        service = select_aircraft_service(
            [path for path in temporary.rglob("*") if path.is_file()], system
        )
        if system != "Windows":
            service.chmod(service.stat().st_mode | 0o111)
        relative_service = service.relative_to(temporary)
        if destination.exists():
            shutil.rmtree(destination)
        temporary.replace(destination)
        temporary = None
        return destination / relative_service
    finally:
        if temporary is not None and temporary.exists():
            shutil.rmtree(temporary)


def _fetch_firmware(profile: dict) -> Path:
    destination = work_dir(ROOT) / "inputs/px4-v1.17.0/px4_fmu-v5_default.elf"
    if destination.is_file():
        if sha256(destination) == profile["firmware_sha256"]:
            print(f"[OK] pinned firmware already exists: {destination}")
            return destination
        print(f"[WARN] replacing firmware with an invalid SHA-256: {destination}")
    download(profile["firmware_url"], destination)
    try:
        verify_sha256(destination, profile["firmware_sha256"], "PX4 ELF")
    except RecipeError:
        destination.unlink(missing_ok=True)
        raise
    print(f"[OK] pinned firmware: {destination}")
    return destination


def require_drone_archive(archive_path: Path) -> None:
    """Hakoniwa Drone publishes no Windows binaries; only an archive already in place can be used."""
    if archive_path.name == "win.zip" and not archive_path.is_file():
        raise RecipeError(
            "Hakoniwa Drone no longer provides Windows binaries (win.zip); "
            "run this Recipe in Ubuntu 24.04 on WSL2"
        )


def drone_archive_path(profile: dict) -> Path:
    inputs = workspace(profile) / "inputs" / f"hakoniwa-drone-core-{profile['drone_release']}"
    return inputs / host_release()["archive"]


def _fetch_drone(profile: dict) -> Path:
    release = profile["drone_release"]
    archive_path = drone_archive_path(profile)
    archive_name = archive_path.name
    require_drone_archive(archive_path)
    base = f"https://github.com/toppers/hakoniwa-drone-core/releases/download/{release}"
    if not archive_path.is_file():
        download(f"{base}/{archive_name}", archive_path)
    try:
        verify_sha256(archive_path, profile["drone_sha256"][archive_name], archive_name)
    except RecipeError:
        archive_path.unlink(missing_ok=True)
        raise
    destination = workspace(profile) / "drone-core-bin"
    service = extract_drone_archive(archive_path, destination)
    manifest = workspace(profile) / "config/drone-core-bin.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps(
            {
                "release": release,
                "archive": archive_name,
                "sha256": profile["drone_sha256"][archive_name],
                "aircraft_service": str(service.relative_to(destination)),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[OK] Hakoniwa Drone {release}: {service}")
    return service


def drone_root(profile: dict) -> Path:
    """The unpacked Drone release, as the in-process sensor device and run.sh see it."""
    return workspace(profile) / "drone-core-bin"


def airframe_path(profile: dict) -> Path:
    return drone_root(profile) / profile["airframe"]


def stage_inproc_drone(root: Path, checkout: Path) -> None:
    """Complete the unpacked release (mac/ or lnx/) into a Drone root for the in-process build:
    the checkout's public headers and third-party headers, and a copy of its configuration (the
    in-process aircraft writes its log next to the airframe, so the checkout stays clean)."""
    for name in ("include", "thirdparty"):
        link = root / name
        if link.is_symlink() or link.exists():
            if link.is_dir() and not link.is_symlink():
                shutil.rmtree(link)
            else:
                link.unlink()
        link.symlink_to(checkout / name, target_is_directory=True)
    config = root / "config"
    if config.exists():
        shutil.rmtree(config)
    shutil.copytree(checkout / "config", config)


def require_inproc_host(system: str | None = None, machine: str | None = None) -> None:
    """The in-process profile runs on macOS arm64 and Linux x86_64 (WSL2 included)."""
    contract = host_release(system, machine)
    if contract["archive"] not in ("mac.zip", "lnx.zip"):
        raise RecipeError("the in-process Hakoniwa Drone profile runs on macOS arm64 or Linux x86_64")


def fetch(profile: dict) -> int:
    url = profile.get("firmware_url")
    if not url:
        raise RecipeError(
            "This profile requires separately supplied firmware; set its firmware root before configure"
        )
    if profile.get("inproc"):
        require_inproc_host()
        checkout = Path(load_variables(profile)["HAKO_DRONE_CHECKOUT"])
    if profile.get("drone_release"):
        require_drone_archive(drone_archive_path(profile))
    _fetch_firmware(profile)
    if profile.get("drone_release"):
        _fetch_drone(profile)
    if profile.get("inproc"):
        stage_inproc_drone(drone_root(profile), checkout)
        print(f"[OK] Hakoniwa Drone root for the in-process aircraft: {drone_root(profile)}")
    return 0


def must(rc: int, what: str) -> None:
    if rc != 0:
        raise RecipeError(f"{what} failed (exit {rc})")


def find_windows_sh(environ: dict[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    candidates: list[Path] = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        root = environ.get(variable)
        if root:
            candidates.extend(
                [Path(root) / "Git/bin/sh.exe", Path(root) / "Git/usr/bin/sh.exe"]
            )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("sh.exe", path=environ.get("PATH"))
    if found:
        return Path(found)
    raise RecipeError(
        "Git for Windows sh.exe was not found; install Git for Windows "
        "under Program Files (Git/bin or Git/usr/bin)"
    )


def shell_command(script: Path, arguments: list[str | Path]) -> list[str]:
    shell = find_windows_sh() if platform.system() == "Windows" else shutil.which("sh")
    if not shell:
        raise RecipeError("POSIX sh was not found")
    if platform.system() == "Windows":
        # Git for Windows sh accepts drive-letter paths in C:/... form.  Native
        # backslashes reach dirname(1) as ordinary characters inside run.sh.
        script_text = str(script).replace("\\", "/")
        argument_text = [str(argument).replace("\\", "/") for argument in arguments]
    else:
        script_text = str(script)
        argument_text = [str(argument) for argument in arguments]
    return [str(shell), script_text, *argument_text]


def _find_vsdevcmd(environ: dict[str, str] | None = None) -> Path | None:
    environ = os.environ if environ is None else environ
    install = environ.get("VSINSTALLDIR")
    if install:
        candidate = Path(install) / "Common7/Tools/VsDevCmd.bat"
        if candidate.is_file():
            return candidate
    roots = [
        environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        environ.get("ProgramFiles", r"C:\Program Files"),
    ]
    for root in roots:
        vswhere = Path(root) / "Microsoft Visual Studio/Installer/vswhere.exe"
        if not vswhere.is_file():
            continue
        result = subprocess.run(
            [
                str(vswhere),
                "-latest",
                "-products",
                "*",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            candidate = Path(result.stdout.strip()) / "Common7/Tools/VsDevCmd.bat"
            if candidate.is_file():
                return candidate
    return None


def run_build_command(command: list[str | Path], *, cwd: Path = ROOT) -> int:
    """Run CMake in the MSVC developer environment on Windows."""
    if platform.system() != "Windows":
        env = {key: value for key, value in os.environ.items() if key != "DYLD_LIBRARY_PATH"}
        return run(command, env=env, cwd=cwd)
    vsdevcmd = _find_vsdevcmd()
    if vsdevcmd is None:
        raise RecipeError(
            "Visual Studio C++ developer environment was not found; install the "
            "Desktop development with C++ workload"
        )
    native = subprocess.list2cmdline([str(item) for item in command])
    script = (
        f'call "{vsdevcmd}" -arch=x64 -host_arch=x64'
        f' && pushd "{cwd}" && {native}'
    )
    return run(
        ["cmd.exe", "/d", "/c", script],
        cwd=Path(os.environ.get("SystemDrive", "C:") + "\\"),
    )


def sensor_device_path(profile: dict, variables: dict[str, str]) -> Path:
    contract = host_release()
    base = workspace(profile) / "build-device"
    prefix = "" if platform.system() == "Windows" else "lib"
    name = f"{prefix}hako_sensor_device{contract['library']}"
    candidates = [base / name, base / "Release" / name]
    return next((candidate for candidate in candidates if candidate.is_file()), candidates[0])


def athrill3_path(variables: dict[str, str]) -> Path:
    suffix = ".exe" if platform.system() == "Windows" else ""
    return Path(variables["HAKO_FOUNDATION_INSTALL"]) / "bin" / f"athrill3{suffix}"


def foundation_command(variables: dict[str, str], name: str) -> Path:
    base = Path(variables["HAKO_FOUNDATION_INSTALL"]) / "bin"
    candidates = (
        [base / (name + ".exe"), base / name]
        if platform.system() == "Windows"
        else [base / name]
    )
    return next((candidate for candidate in candidates if candidate.is_file()), candidates[0])


def runtime_env(variables: dict[str, str]) -> dict[str, str]:
    env = {**os.environ, **variables}
    if platform.system() == "Darwin":
        env.pop("DYLD_LIBRARY_PATH", None)
    elif platform.system() == "Linux":
        library = str(Path(variables["HAKO_FOUNDATION_INSTALL"]) / "lib")
        env["LD_LIBRARY_PATH"] = library + (
            os.pathsep + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else ""
        )
    return env


def workspace_athrill3(profile: dict) -> Path:
    """athrill3 built in the Recipe workspace (Hakoniwa, JIT, tick skip)."""
    return workspace(profile) / "build-athrill3" / "athrill3"


def inproc_device_path(profile: dict) -> Path:
    suffix = host_release()["library"]
    return workspace(profile) / "build-inproc" / f"libhako_sensor_device_inproc_motor{suffix}"


def build_athrill3(profile: dict, variables: dict[str, str], env: dict[str, str]) -> Path:
    """athrill3 with Hakoniwa, the JIT and tick skip, against the Foundation's Hakoniwa Core."""
    target = Path(variables["ATHRILL_TARGET_ROOT"])
    athrill_build = workspace(profile) / "build-athrill3"
    must(run([
        "cmake", "-S", str(target), "-B", str(athrill_build), "-DCMAKE_BUILD_TYPE=Release",
        "-DATHRILL_ENABLE_HAKONIWA=ON", "-DATHRILL_ENABLE_JIT=ON", "-DATHRILL_DEVICE_ENABLE_TICK_SKIP=ON",
        f"-DCMAKE_PREFIX_PATH={variables['HAKO_FOUNDATION_INSTALL']}",
        f"-DATHRILL_SOURCE_DIR={variables['ATHRILL_ROOT']}",
        f"-DATHRILL_ARM_COMMON_DIR={variables['ATHRILL_ARM_COMMON_ROOT']}",
        f"-DATHRILL_SLJIT_DIR={variables['SLJIT_ROOT']}",
        f"-DATHRILL_DEVICE_DIR={variables['ATHRILL_DEVICE_ROOT']}",
    ], env=env), "athrill3 configure")
    must(run(["cmake", "--build", str(athrill_build), "--target", "athrill3", "--parallel"], env=env),
         "athrill3 build")
    return athrill_build / "athrill3"


def build_inproc(profile: dict) -> int:
    """athrill3 as for Gazebo, and the in-process sensor device that also publishes the pose
    (libhako_sensor_device_inproc_motor), against the Foundation's Hakoniwa Core and the
    Hakoniwa Drone release fetched into the Recipe workspace."""
    require_inproc_host()
    variables = load_variables(profile)
    root = drone_root(profile)
    if not (root / "include").exists() or not airframe_path(profile).is_dir():
        raise RecipeError(f"Hakoniwa Drone root is missing or incomplete: {root}; run fetch")
    env = {key: value for key, value in os.environ.items() if key != "DYLD_LIBRARY_PATH"}
    build_athrill3(profile, variables, env)
    checkout = Path(variables["HAKO_DRONE_CHECKOUT"])
    must(run(["git", "-C", checkout, "submodule", "update", "--init", "thirdparty/glm"], env=env),
         "Hakoniwa Drone glm submodule")
    device_build = workspace(profile) / "build-inproc"
    must(run([
        "cmake", "-S", Path(variables["ATHRILL_DEVICE_ROOT"]) / "board/common", "-B", device_build,
        "-DCMAKE_BUILD_TYPE=Release", "-DATHRILL_ADDRESS_WIDTH=32",
        f"-DCMAKE_PREFIX_PATH={variables['HAKO_FOUNDATION_INSTALL']}",
        f"-DATHRILL_SOURCE_DIR={variables['ATHRILL_ROOT']}",
        f"-DHAKO_PDU_REGISTRY_DIR={variables['HAKONIWA_PDU_REGISTRY_ROOT']}",
        "-DHAKO_SENSOR_DEVICE_BUILD_INPROC=ON", "-DHAKO_SENSOR_DEVICE_BUILD_INPROC_MOTOR=ON",
        f"-DHAKO_DRONE_ROOT={root}",
    ], env=env), "in-process sensor device configure")
    must(run([
        "cmake", "--build", device_build, "--target", "hako_sensor_device_inproc_motor", "--parallel",
    ], env=env), "in-process sensor device build")
    for built in (workspace_athrill3(profile), inproc_device_path(profile)):
        if not built.is_file():
            raise RecipeError(f"build did not produce {built}")
        print(f"[OK] {built}")
    return 0


def build(profile: dict) -> int:
    """athrill3 with Hakoniwa (JIT, tick skip) and the Gazebo sensor device, both against the
    Foundation's Hakoniwa Core, in the Recipe workspace (only the profiles that need them)."""
    if profile.get("hakoniwa_link"):
        variables = load_variables(profile)
        foundation = Path(variables["HAKO_FOUNDATION_INSTALL"])
        target = Path(variables["ATHRILL_TARGET_ROOT"])
        device = Path(variables["ATHRILL_DEVICE_ROOT"])
        athrill = Path(variables["ATHRILL_ROOT"])
        core = Path(variables.get("HAKO_CORE_SOURCE", target.parent / "hakoniwa-core-pro"))
        registry = core / "hakoniwa-pdu-registry"
        if not registry.is_dir():
            raise RecipeError(
                f"Foundation hakoniwa-core-pro PDU registry is missing: {registry}"
            )
        build_dir = workspace(profile) / "build-device"
        command: list[str | Path] = [
            "cmake",
            "--fresh",
            "-S",
            device / "board/common",
            "-B",
            build_dir,
            "-DCMAKE_BUILD_TYPE=Release",
            "-DATHRILL_ADDRESS_WIDTH=32",
            f"-DCMAKE_PREFIX_PATH={foundation}",
            f"-DHAKO_PDU_REGISTRY_DIR={registry}",
            f"-DATHRILL_SOURCE_DIR={athrill}",
        ]
        if platform.system() == "Windows":
            command.extend(["-G", "Ninja"])
        must(run_build_command(command), "Hakoniwa sensor device configure")
        must(
            run_build_command(
                [
                    "cmake",
                    "--build",
                    build_dir,
                    "--config",
                    "Release",
                    "--target",
                    "hako_sensor_device",
                    "--parallel",
                ]
            ),
            "Hakoniwa sensor device build",
        )
        library = sensor_device_path(profile, variables)
        if not library.is_file():
            raise RecipeError(f"build did not produce {library}")
        print(f"[OK] {library}")
        return 0
    if profile.get("inproc"):
        return build_inproc(profile)
    if not profile.get("gazebo"):
        raise RecipeError("This profile uses prebuilt artifacts; it has no build step")
    variables = load_variables(profile)
    foundation = variables["HAKO_FOUNDATION_INSTALL"]
    device = Path(variables["ATHRILL_DEVICE_ROOT"])
    recipe_work = workspace(profile)
    athrill_build = recipe_work / "build-athrill3"
    device_build = recipe_work / "build-gz"
    env = {key: value for key, value in os.environ.items() if key != "DYLD_LIBRARY_PATH"}
    build_athrill3(profile, variables, env)
    manifest = str(device / "board/gazebo/pixi.toml")
    pixi_env = device / "board/gazebo/.pixi/envs/default"
    must(run(["pixi", "install", "--manifest-path", manifest], env=env), "pixi install")
    must(run([
        "pixi", "run", "--manifest-path", manifest,
        "cmake", "-S", str(device / "board/common"), "-B", str(device_build), "-DCMAKE_BUILD_TYPE=Release",
        "-DATHRILL_ADDRESS_WIDTH=32", "-DHAKO_SENSOR_DEVICE_BUILD_GAZEBO=ON",
        f"-DATHRILL_SOURCE_DIR={variables['ATHRILL_ROOT']}",
        f"-DHAKO_PDU_REGISTRY_DIR={variables['HAKONIWA_PDU_REGISTRY_ROOT']}",
        f"-DHAKONIWA_SENSOR_ADAPTER_DIR={variables['HAKONIWA_SENSOR_ADAPTER_ROOT']}",
        f"-DHAKONIWA_SENSOR_ADAPTER_AIRSIM_DIR={variables['HAKONIWA_SENSOR_ADAPTER_AIRSIM_ROOT']}",
        f"-DCMAKE_PREFIX_PATH={pixi_env};{foundation}",
    ], env=env), "Gazebo sensor device configure")
    must(run([
        "pixi", "run", "--manifest-path", manifest,
        "cmake", "--build", str(device_build), "--target", "hako_sensor_device_gz", "--parallel",
    ], env=env), "Gazebo sensor device build")
    for built in (athrill_build / "athrill3", Path(variables["HAKO_SENSOR_DEVICE_GZ"])):
        if not built.is_file():
            raise RecipeError(f"build did not produce {built}")
        print(f"[OK] {built}")
    return 0


RUN_KIT_STATE_FILES = ("fram.bin", "sd.img", "sd.img.blank")


def stage_px4_run_kit(profile: dict, target: Path) -> Path:
    kit = workspace(profile) / "run-kit"
    examples = kit / "examples"
    run_dir = examples / "px4-hakoniwa"
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    # The run kit hard-links the prepared state under these names; a stale copy left in
    # the source checkout would be written through the links into state/.
    shutil.copytree(
        target / "examples/px4-hakoniwa", run_dir, dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(*RUN_KIT_STATE_FILES),
    )
    shutil.copy2(target / "examples/boards.sh", examples / "boards.sh")
    shutil.copytree(
        target / "examples/px4-sih", examples / "px4-sih", dirs_exist_ok=True
    )
    shutil.copytree(target / "docs/px4", kit / "docs/px4", dirs_exist_ok=True)
    return run_dir


def udp_peer(value: str) -> str:
    """HOST@PORT as athrill-device reads it: a dotted IPv4 address and a port."""
    host, _, port = value.partition("@")
    try:
        ipaddress.IPv4Address(host)
        valid = port.isascii() and port.isdigit() and 1 <= int(port) <= 65535
    except ValueError:
        valid = False
    if not valid:
        raise argparse.ArgumentTypeError(
            f"expected a UDP peer as IPv4@PORT, for example 127.0.0.1@19410, got {value!r}"
        )
    return f"{host}@{int(port)}"


def parse_start_args(profile: dict, arguments: list[str]) -> list[str]:
    """The UDP peers of `start <profile> [--udp [IPv4@PORT]]...`; none means TCP 5760."""
    parser = argparse.ArgumentParser(prog="athrill_pixhawk.py start <profile>")
    if profile.get("gazebo") or profile.get("inproc"):
        parser.add_argument(
            "--udp",
            metavar="IPv4@PORT",
            type=udp_peer,
            nargs="?",
            action="append",
            help="send MAVLink over UDP instead of serving TCP 5760; without a value, to "
            + " and ".join(f"{peer} ({name})" for peer, name in DEFAULT_PEERS.items())
            + "; repeat with values to replace them (up to 8)",
        )
    given = getattr(parser.parse_args(arguments), "udp", None)
    if given is None:
        return []
    peers = [peer for peer in given if peer] or list(DEFAULT_PEERS)
    if len(peers) > 8:
        parser.error("--udp accepts up to 8 peers")
    return peers


def mavlink_text(peers: list[str]) -> str:
    if not peers:
        return f"TCP {MAVLINK_TCP} (one client at a time)"
    names = {peer.partition("@")[2]: name for peer, name in DEFAULT_PEERS.items()}
    shown = []
    for peer in peers:
        host, _, port = peer.partition("@")
        shown.append(f"{host}:{port}" + (f" ({names[port]})" if port in names else ""))
    return "UDP to " + ", ".join(shown)


def mavlink_file(profile: dict) -> Path:
    """The MAVLink link of the running session, for status."""
    return workspace(profile) / "runtime/mavlink.json"


def stage_mavlink_link(run_dir: Path, peers: list[str]) -> None:
    """Choose UART2's link in the staged run kit. run.sh copies device_config.txt, which serves
    TCP; athrill-device refuses a UART with both TCP and UDP keys, so one replaces the other."""
    path = run_dir / "device_config.txt"
    lines = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if not line.startswith(("DEVICE_CONFIG_STM32_UART2_TCP_", "DEVICE_CONFIG_STM32_UART2_UDP_"))
    ]
    if peers:
        lines += [
            f"DEVICE_CONFIG_STM32_UART2_UDP_PEER_{index} {peer}"
            for index, peer in enumerate(peers, start=1)
        ]
    else:
        lines.append(f"DEVICE_CONFIG_STM32_UART2_TCP_PORT {MAVLINK_TCP.partition(':')[2]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_runtime_extra(profile: dict) -> Path:
    state = workspace(profile) / "state"
    destination = workspace(profile) / "config/px4-hakoniwa-runtime.txt"
    destination.parent.mkdir(parents=True, exist_ok=True)
    base = Path(profile["extra"]).read_text(encoding="utf-8").rstrip()
    destination.write_text(
        base
        + "\n"
        + f"DEVICE_CONFIG_STM32_FRAM_FILE {(state / 'fram.bin').as_posix()}\n"
        + f"DEVICE_CONFIG_STM32_SDCARD_IMAGE {(state / 'sd.img').as_posix()}\n",
        encoding="utf-8",
    )
    return destination


def run_until_line(
    command: list[str | Path],
    marker: str,
    *,
    env: dict[str, str],
    cwd: Path,
    timeout_seconds: float,
) -> None:
    command_text = [str(item) for item in command]
    print(">", subprocess.list2cmdline(command_text), flush=True)
    windows = platform.system() == "Windows"
    process = subprocess.Popen(
        command_text,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0),
        start_new_session=not windows,
    )
    lines: queue.Queue[str | None] = queue.Queue()

    def read_output() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read_output, daemon=True).start()
    deadline = time.monotonic() + timeout_seconds
    found = False
    try:
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.25)
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            if line is None:
                break
            print(line, end="", flush=True)
            if marker in line:
                found = True
                break
        if not found:
            raise RecipeError(
                f"process did not print {marker!r} within {timeout_seconds:.0f} s "
                f"(exit {process.poll()})"
            )
    finally:
        if process.poll() is None:
            if windows:
                subprocess.run(
                    ["taskkill.exe", "/pid", str(process.pid), "/t", "/f"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def runtime_athrill3(profile: dict, variables: dict[str, str]) -> Path:
    if profile.get("inproc"):
        return workspace_athrill3(profile)
    return athrill3_path(variables)


def runtime_sensor_device(profile: dict, variables: dict[str, str]) -> Path:
    if profile.get("inproc"):
        return inproc_device_path(profile)
    return sensor_device_path(profile, variables)


def prepare_hakoniwa_link(profile: dict, variables: dict[str, str]) -> int:
    target = Path(variables["ATHRILL_TARGET_ROOT"])
    device = Path(variables["ATHRILL_DEVICE_ROOT"])
    state = workspace(profile) / "state"
    # Decide before touching any file: staging the run kit writes through the hard links
    # to the SD image that a running Athrill holds open.
    if recipe_running(profile):
        if all((state / name).is_file() for name in ("fram.bin", "sd.img", FIRST_BOOT_SD)):
            print(f"[OK] PX4 first-boot state is ready and {profile['recipe_id']} is running; nothing changed")
            return 0
        refuse_while_running(profile, "prepare")
    state.mkdir(parents=True, exist_ok=True)
    (workspace(profile) / "logs").mkdir(parents=True, exist_ok=True)
    firmware = Path(variables[profile["firmware"]])
    verify_sha256(firmware, profile["firmware_sha256"], "PX4 ELF")
    needs = [runtime_athrill3(profile, variables), runtime_sensor_device(profile, variables)]
    missing = [str(path) for path in needs if not path.is_file()]
    if missing:
        raise RecipeError("build artifacts are missing: " + ", ".join(missing))
    run_dir = stage_px4_run_kit(profile, target)
    write_runtime_extra(profile)
    clean_sd = state / FIRST_BOOT_SD
    if reuse_first_boot_state(profile, variables):
        ensure_runtime_state_links(profile, run_dir)
        print(f"[OK] PX4 first-boot state already exists: {state}")
        return 0
    refuse_while_running(profile, "prepare")
    for name in ("fram.bin", "sd.img", "sd.img.blank"):
        (run_dir / name).unlink(missing_ok=True)
    env = runtime_env(variables)
    env.update(
        {
            "ATHRILL_DEVICE_DIR": str(device),
            "PYTHON": foundation_python(variables),
        }
    )
    for name in ("HAKO_DRONE_ROOT", "HAKO_AIRCRAFT_CONFIG_PATH", "ATHRILL_OPTIONS"):
        env.pop(name, None)
    command = shell_command(
        run_dir / "run.sh",
        [
            firmware,
            runtime_athrill3(profile, variables),
            runtime_sensor_device(profile, variables),
            profile["extra"],
        ],
    )
    run_until_line(
        command,
        "PX4 on Athrill with Hakoniwa",
        env=env,
        cwd=run_dir,
        timeout_seconds=600,
    )
    for name in ("fram.bin", "sd.img"):
        source = run_dir / name
        if not source.is_file():
            raise RecipeError(f"PX4 preparation did not produce {source}")
        os.replace(source, state / name)
    shutil.copyfile(state / "sd.img", clean_sd)
    first_boot_log = run_dir / "first-boot.log"
    if first_boot_log.is_file():
        os.replace(first_boot_log, workspace(profile) / "logs/first-boot.log")
    ensure_runtime_state_links(profile, run_dir)
    print(f"[OK] PX4 first-boot state: {state}")
    return 0


def prepare(profile: dict) -> int:
    variables = load_variables(profile)
    if profile.get("hakoniwa_link") or profile.get("inproc"):
        # PX4's first boot on the test vehicle, without Hakoniwa and without the aircraft
        return prepare_hakoniwa_link(profile, variables)
    target = Path(variables["ATHRILL_TARGET_ROOT"])
    device = Path(variables["ATHRILL_DEVICE_ROOT"])
    recipe_work = workspace(profile)
    state = recipe_work / "state"
    state.mkdir(parents=True, exist_ok=True)
    (recipe_work / "logs").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(variables)
    env.update(
        {
            "ATHRILL_DEVICE_DIR": str(device),
            "ATHRILL_WORK_DIR": str(state),
            "ATHRILL_PREPARE_ONLY": "1",
            "PYTHON": foundation_python(variables),
        }
    )
    # Preparation uses the deterministic bench sensor source and must not join
    # an active Hakoniwa runtime.
    for name in ("HAKO_DRONE_ROOT", "HAKO_AIRCRAFT_CONFIG_PATH", "ATHRILL_OPTIONS"):
        env.pop(name, None)
    firmware = Path(variables[profile["firmware"]])
    actual_sha256 = sha256(firmware)
    if actual_sha256 != profile["firmware_sha256"]:
        raise RecipeError(
            f"Firmware SHA-256 mismatch: {firmware}: {actual_sha256} != "
            f"{profile['firmware_sha256']}"
        )
    if profile.get("gazebo"):
        # the Gazebo link's run kit, inside its pixi environment (gz-sim, dtc)
        env["PX4_GZ_MODELS"] = variables["PX4_GZ_MODELS"]
        env["ATHRILL_TARGET_ROOT"] = str(target)
        command = [
            "pixi", "run", "--manifest-path", str(device / "board/gazebo/pixi.toml"),
            str(device / "board/gazebo/examples/px4-x500/run.sh"),
            str(firmware),
            str(recipe_work / "build-athrill3/athrill3"),
            variables["HAKO_SENSOR_DEVICE_GZ"],
        ]
        return run(command, env=env)
    command = [
        str(target / profile["run"]),
        str(firmware),
        str(target / "build-hakoniwa/athrill3"),
        str(device / "build-stm32-inproc/libhako_sensor_device_inproc_motor.dylib"),
        str(profile["extra"]),
    ]
    return run(command, env=env)


FIRST_BOOT_SD = "sd-first-boot.img"


def archive_ulogs(profile: dict, variables: dict[str, str], sd_image: Path) -> list[Path]:
    """Copy the ULogs on an SD image to logs/previous/<host time>/ and return them."""
    target = Path(variables["ATHRILL_TARGET_ROOT"])
    extract = [foundation_python(variables), target / profile["extract"], sd_image]
    env = runtime_env(variables)
    names = list_ulogs(extract, env)
    if not names:
        return []
    base = workspace(profile) / "logs/previous" / time.strftime("%Y%m%d-%H%M%S")
    folder, index = base, 1
    while folder.exists():
        index += 1
        folder = base.with_name(f"{base.name}-{index}")
    folder.mkdir(parents=True)
    archived = []
    for name in names:
        output = folder / name.replace("/", "_")
        must(run([*extract, name, output], env=env), f"ULog archive of {name}")
        archived.append(output)
    print(f"[OK] kept {len(archived)} earlier ULog(s) in {folder}")
    return archived


def recipe_running(profile: dict) -> bool:
    """True while this Recipe's Launcher session is live (existing Workspace session check)."""
    session = session_file(profile).resolve()
    return session in {path.resolve() for path in active_sessions(work_dir(ROOT))}


def refuse_while_running(profile: dict, action: str) -> None:
    """The running Athrill keeps the SD image open; replacing it would lose its writes."""
    if recipe_running(profile):
        session = session_file(profile).resolve()
        raise RecipeError(
            f"{profile['recipe_id']} is running ({session}); stop it before {action} changes the SD image"
        )


def reuse_first_boot_state(profile: dict, variables: dict[str, str]) -> bool:
    """True when the prepared state can be used as is; False when a first boot is needed."""
    state = workspace(profile) / "state"
    clean_sd = state / FIRST_BOOT_SD
    if not all((state / name).is_file() for name in ("fram.bin", "sd.img")):
        return False
    if clean_sd.is_file():
        return True
    refuse_while_running(profile, "prepare")
    if not archive_ulogs(profile, variables, state / "sd.img"):
        shutil.copyfile(state / "sd.img", clean_sd)
        return True
    # Older state without a clean copy already holds flight logs: boot afresh.
    print(f"[INFO] recreating PX4 first-boot state without earlier flight logs: {state}")
    for name in ("fram.bin", "sd.img"):
        (state / name).unlink()
    return False


def reset_flight_sd(profile: dict, variables: dict[str, str]) -> None:
    """Give each flight the first-boot SD image so its ULog cannot collide with an earlier one."""
    refuse_while_running(profile, "start")
    state = workspace(profile) / "state"
    clean_sd = state / FIRST_BOOT_SD
    if not clean_sd.is_file():
        raise RecipeError(f"clean first-boot SD image is missing: {clean_sd}; run prepare before start")
    archive_ulogs(profile, variables, state / "sd.img")
    staged = state / "sd.img.restore"
    shutil.copyfile(clean_sd, staged)
    os.replace(staged, state / "sd.img")
    print(f"[OK] SD image reset to the first-boot state: {state / 'sd.img'}")


def ensure_runtime_state_links(profile: dict, run_dir: Path | None = None) -> None:
    state = workspace(profile) / "state"
    if run_dir is None:
        run_dir = workspace(profile) / "run-kit/examples/px4-hakoniwa"
    for name in ("fram.bin", "sd.img"):
        source = state / name
        target = run_dir / name
        if not source.is_file():
            raise RecipeError(f"prepared state is missing: {source}")
        try:
            if target.exists() and os.path.samefile(source, target):
                continue
        except OSError:
            pass
        target.unlink(missing_ok=True)
        try:
            os.link(source, target)
        except OSError as exc:
            raise RecipeError(
                f"cannot hard-link Recipe state into the staged PX4 run kit: {exc}"
            ) from exc


def drone_aircraft_service(profile: dict) -> Path:
    root = workspace(profile) / "drone-core-bin"
    manifest = workspace(profile) / "config/drone-core-bin.json"
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        relative = Path(payload["aircraft_service"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RecipeError(f"Drone binary manifest is missing or invalid: {manifest}") from exc
    if relative.is_absolute() or ".." in relative.parts:
        raise RecipeError(f"Drone binary manifest has an unsafe path: {relative}")
    service = root / relative
    if not service.is_file():
        raise RecipeError(f"Drone aircraft service is missing: {service}; run fetch")
    return service


def exec_asset(profile: dict, asset: str) -> int:
    variables = load_variables(profile)
    env = runtime_env(variables)
    if asset == "aircraft":
        service = drone_aircraft_service(profile)
        drone = Path(variables["HAKO_DRONE_CHECKOUT"])
        command = [
            str(service),
            "127.0.0.1",
            "4560",
            "config/drone/x500-athrill-px4",
            "config/pdudef/drone-pdudef-athrill-px4.json",
            "--mujoco-viewer",
            "--real-sleep-msec",
            "1",
        ]
        os.chdir(drone)
    elif asset == "athrill":
        target = Path(variables["ATHRILL_TARGET_ROOT"])
        run_dir = workspace(profile) / "run-kit/examples/px4-hakoniwa"
        ensure_runtime_state_links(profile, run_dir)
        extra = write_runtime_extra(profile)
        env.update(
            {
                "ATHRILL_DEVICE_DIR": variables["ATHRILL_DEVICE_ROOT"],
                "PYTHON": foundation_python(variables),
            }
        )
        if profile.get("inproc"):
            stage_mavlink_link(run_dir, env.get(UDP_PEERS_ENV, "").split())
            # the x500 in process (run.sh runs Athrill in the Drone root); run.sh gives athrill3
            # the Launcher's ATHRILL_OPTIONS, so Athrill joins Hakoniwa
            env["HAKO_DRONE_ROOT"] = str(drone_root(profile))
            env["HAKO_AIRCRAFT_CONFIG_PATH"] = str(airframe_path(profile))
            athrill3 = workspace_athrill3(profile)
        else:
            for name in ("HAKO_DRONE_ROOT", "HAKO_AIRCRAFT_CONFIG_PATH", "ATHRILL_OPTIONS"):
                env.pop(name, None)
            athrill3 = athrill3_path(variables)
        command = shell_command(
            run_dir / "run.sh",
            [
                variables[profile["firmware"]],
                athrill3,
                runtime_sensor_device(profile, variables),
                extra,
            ],
        )
        if not (target / profile["run"]).is_file():
            raise RecipeError(f"pinned PX4 run script is missing under {target}")
        os.chdir(run_dir)
    else:
        raise RecipeError(f"unknown Launcher asset: {asset}")
    print(">", subprocess.list2cmdline(command), flush=True)
    os.execvpe(command[0], command, env)
    return 1


def print_viewer(profile: dict) -> None:
    """Where to watch the physics: the Three.js x500 in the browser, over the Hakoniwa PDU."""
    print(f"Viewer : {VIEWER_URL}")
    if profile.get("viewer") == "threejs":
        print("Press Connect in the browser.")


def print_mavlink(peers: list[str]) -> None:
    """PX4's MAVLink link, and how its clients (the firmware's estimate) connect to it."""
    print(f"MAVLink: {mavlink_text(peers)}")
    if not peers:
        print(f"QGroundControl: add a TCP link to {MAVLINK_TCP}, connect, arm and take off.")
        return
    ports = {peer.partition("@")[2] for peer in peers}
    if "19410" in ports:
        print("Hawkeye: run hawkeye; it connects by itself on UDP 19410.")
    if "14550" in ports:
        print("QGroundControl: open it; it connects by itself on UDP 14550. Arm and take off.")


def start(profile: dict, peers: list[str] | None = None) -> int:
    peers = peers or []
    variables = load_variables(profile)
    state = workspace(profile) / "state"
    missing = [name for name in ("fram.bin", "sd.img") if not (state / name).is_file()]
    if missing:
        raise RecipeError(
            "Prepared firmware state is missing ("
            + ", ".join(missing)
            + "); run prepare before start"
        )
    if profile.get("hakoniwa_link"):
        required = [
            Path(variables[profile["firmware"]]),
            athrill3_path(variables),
            sensor_device_path(profile, variables),
            drone_aircraft_service(profile),
            workspace(profile) / "run-kit/examples/px4-hakoniwa/run.sh",
        ]
        absent = [str(path) for path in required if not path.is_file()]
        if absent:
            raise RecipeError("runtime artifacts are missing: " + ", ".join(absent))
        verify_sha256(required[0], profile["firmware_sha256"], "PX4 ELF")
        reset_flight_sd(profile, variables)
        ensure_runtime_state_links(profile)
    if profile.get("inproc"):
        required = [
            Path(variables[profile["firmware"]]),
            workspace_athrill3(profile),
            inproc_device_path(profile),
            airframe_path(profile) / "drone_config_0.json",
            workspace(profile) / "run-kit/examples/px4-hakoniwa/run.sh",
        ]
        absent = [str(path) for path in required if not path.is_file()]
        if absent:
            raise RecipeError("runtime artifacts are missing: " + ", ".join(absent))
        verify_sha256(required[0], profile["firmware_sha256"], "PX4 ELF")
        ensure_runtime_state_links(profile)
    if generic("doctor", profile) != 0:
        return 1
    for directory in (workspace(profile) / "logs", session_file(profile).parent):
        directory.mkdir(parents=True, exist_ok=True)
    command = [
        foundation_python(variables),
        "-m",
        "hakoniwa_pdu.apps.launcher.hako_launcher",
        str(launcher_file(profile)),
        "--mode",
        "immediate",
        "--background",
        str(session_file(profile)),
    ]
    launcher_env = (
        runtime_env(variables)
        if profile.get("hakoniwa_link") or profile.get("inproc")
        else {**os.environ, **variables}
    )
    launcher_env.pop(UDP_PEERS_ENV, None)
    if peers:
        launcher_env[UDP_PEERS_ENV] = " ".join(peers)
    rc = run(command, env=launcher_env)
    if rc == 0:
        if profile.get("hakoniwa_link"):
            print("MuJoCo viewer: opened by the Hakoniwa Drone aircraft service.")
            print("Next: run the scripted scenario after both assets are ready.")
        else:
            print_viewer(profile)
        if profile.get("gazebo") or profile.get("inproc"):
            mavlink_file(profile).write_text(json.dumps({"udp_peers": peers}) + "\n", encoding="utf-8")
            print_mavlink(peers)
            print(f"Follow : tail -f {workspace(profile) / 'logs/athrill.out'}")
        if profile.get("gazebo"):
            print(f"Gazebo : the world log goes to {workspace(profile) / 'gz-log'}")
        elif not profile.get("hakoniwa_link") and not profile.get("inproc"):
            print("Press Connect in the browser before running scenario.")
        print(f"Session: {session_file(profile)}")
    return rc


def control(profile: dict, command: str) -> int:
    variables = load_variables(profile)
    session = session_file(profile)
    if not session.is_file():
        raise RecipeError(f"Launcher session is missing: {session}")
    env = (
        runtime_env(variables)
        if profile.get("hakoniwa_link")
        else {**os.environ, **variables}
    )
    return run(
        [
            foundation_python(variables),
            "-m",
            "hakoniwa_pdu.apps.launcher.hako_launcher_ctl",
            command,
            str(session),
        ],
        env=env,
    )


def status(profile: dict) -> int:
    rc = control(profile, "status")
    link = mavlink_file(profile)
    if link.is_file():  # written by start, removed by stop
        print(f"MAVLink: {mavlink_text(json.loads(link.read_text(encoding='utf-8'))['udp_peers'])}")
    return rc


def scenario(profile: dict, extra_args: list[str]) -> int:
    if "scenario" not in profile:
        raise RecipeError("This profile is flown from QGroundControl; it has no scripted scenario")
    if control(profile, "status") != 0:
        return 1
    variables = load_variables(profile)
    target = Path(variables["ATHRILL_TARGET_ROOT"])
    command: list[str | Path] = [
        foundation_python(variables),
        str(target / profile["scenario"]),
    ]
    if profile.get("hakoniwa_link"):
        command.extend(["--north", "5"])
        command.extend(extra_args)
        env = runtime_env(variables)
        hako_cmd = foundation_command(variables, "hako-cmd")
        sd_image = workspace(profile) / "state/sd.img"
        extract = [foundation_python(variables), target / profile["extract"], sd_image]
        before = list_ulogs(extract, env)
        must(run([hako_cmd, "start"], env=env), "hako-cmd start")
        rc = 1
        try:
            rc = retry_until_success(
                lambda: run(command, env=env),
                timeout_seconds=300,
                interval_seconds=2,
            )
            if rc == 0:
                # PX4 closes the ULog shortly after disarming; keep time running so the
                # disarm and the end of the log reach the SD image before time stops.
                time.sleep(ULOG_CLOSE_WAIT_SECONDS)
        finally:
            stop_rc = run([hako_cmd, "stop"], env=env)
        if rc != 0:
            return rc
        must(stop_rc, "hako-cmd stop")
        logs = workspace(profile) / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        ulog = logs / "flight.ulg"
        # The emulated clock gives every boot the same FAT dates, so "newest" can pick an
        # earlier flight: take the ULog this flight added. start resets the SD image, so an
        # earlier ULog with the same name is not expected here.
        added = sorted(set(list_ulogs(extract, env)) - set(before))
        if len(added) != 1:
            detail = f"; earlier ULogs on the image: {before}" if before and not added else ""
            raise RecipeError(f"expected one new ULog in {sd_image}, found {added or 'none'}{detail}")
        must(run([*extract, added[0], ulog], env=env), "ULog extraction")
        return run(
            [
                foundation_python(variables),
                target / profile["analyze"],
                ulog,
                "--hover-alt",
                "2.5",
                "--target-north",
                "5",
                "--target-east",
                "0",
            ],
            env=env,
        )
    if profile["recipe_id"].endswith("ardupilot-dos-viewer"):
        command.extend(
            ["--watchdog-log", str(workspace(profile) / "logs/athrill.err")]
        )
    command.extend(extra_args)
    return run(command, env={**os.environ, **variables})


ULOG_CLOSE_WAIT_SECONDS = 5


def parse_ulog_listing(text: str) -> list[str]:
    """Paths of the .ulg files in get-sd-file.py --list output (time, size, path per line)."""
    paths = []
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[-1].lower().endswith(".ulg"):
            paths.append(fields[-1])
    return paths


def list_ulogs(extract: list, env: dict[str, str]) -> list[str]:
    result = subprocess.run(
        [str(part) for part in [*extract, "--list"]],
        cwd=ROOT, env=env, check=False, capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RecipeError(f"cannot list the SD image: {result.stderr.strip()}")
    return parse_ulog_listing(result.stdout)
RECOVER_WAIT_SECONDS = 20


def retry_until_success(
    runner,
    *,
    timeout_seconds: float,
    interval_seconds: float,
    monotonic=time.monotonic,
    sleeper=time.sleep,
    what: str = "flight scenario",
) -> int:
    """Retry a step (by default the arm/take-off scenario) until it succeeds or time expires."""
    deadline = monotonic() + timeout_seconds
    attempt = 0
    while True:
        attempt += 1
        print(f"> {what} attempt {attempt}", flush=True)
        rc = runner()
        if rc == 0:
            return 0
        if monotonic() >= deadline:
            print(
                f"[NG] {what} did not succeed within {timeout_seconds:.0f} s",
                file=sys.stderr,
            )
            return rc
        print(f"{what} not done yet; retrying...", flush=True)
        sleeper(interval_seconds)


def stop(profile: dict) -> int:
    rc = control(profile, "terminate")
    if rc == 0:
        mavlink_file(profile).unlink(missing_ok=True)
    if not profile.get("hakoniwa_link"):
        return rc
    # After hako-cmd stop the two assets end by themselves and the Launcher with them, so a
    # Launcher that is already gone (terminate fails, STALE) is the normal end here.
    variables = load_variables(profile)
    recover = [foundation_command(variables, "hako-cmd"), "recover"]
    return retry_until_success(
        lambda: run(recover, env=runtime_env(variables)),
        timeout_seconds=RECOVER_WAIT_SECONDS,
        interval_seconds=2,
        what="Hakoniwa runtime recover",
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare and operate Athrill Pixhawk validation Recipes"
    )
    parser.add_argument(
        "command",
        choices=("fetch", "configure", "doctor", "build", "prepare", "start", "status", "scenario", "stop", "asset", "url"),
    )
    parser.add_argument("profile", choices=tuple(PROFILES))
    parser.add_argument(
        "scenario_args",
        nargs=argparse.REMAINDER,
        help="start px4-gazebo or px4-hakoniwa-viewer: --udp sends MAVLink over UDP to Hawkeye and "
        "QGroundControl instead of serving TCP 5760 (start <profile> --help); scenario: its arguments",
    )
    args = parser.parse_args()
    profile = PROFILES[args.profile]
    if args.command == "fetch":
        return fetch(profile)
    if args.command == "configure":
        return generic("configure", profile)
    if args.command == "doctor":
        return generic("doctor", profile)
    if args.command == "build":
        return build(profile)
    if args.command == "prepare":
        return prepare(profile)
    if args.command == "start":
        return start(profile, parse_start_args(profile, args.scenario_args))
    if args.command == "status":
        return status(profile)
    if args.command == "scenario":
        return scenario(profile, args.scenario_args)
    if args.command == "stop":
        return stop(profile)
    if args.command == "asset":
        if len(args.scenario_args) != 1:
            raise RecipeError("asset requires exactly one name: aircraft or athrill")
        return exec_asset(profile, args.scenario_args[0])
    print(VIEWER_URL)
    return 0


if __name__ == "__main__":
    try:
        workspace_rc = enter_workspace_if_needed()
        if workspace_rc is not None:
            raise SystemExit(workspace_rc)
        raise SystemExit(main())
    except RecipeError as exc:
        print(f"[NG] {exc}", file=sys.stderr)
        raise SystemExit(1)
