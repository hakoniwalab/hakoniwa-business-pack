#!/usr/bin/env python3
"""Build, stage and run the single-process PX4/Hakoniwa quickstart."""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

from athrill_pixhawk import (
    PROFILES,
    ROOT,
    RecipeError,
    download,
    extract_drone_archive,
    host_release,
    must,
    run,
    sha256,
    verify_sha256,
)

RECIPE_ID = "athrill-pixhawk-px4-hakoniwa-x500-hawkeye"
RECIPE = ROOT / "recipes/examples" / f"{RECIPE_ID}.yaml"
EXAMPLE = Path("examples/px4-hakoniwa")
FIRMWARE = "px4_fmu-v5_default.elf"
FIRMWARE_URL = f"https://github.com/hakoniwalab/athrill-target-stm32/releases/download/v1.1.0/{FIRMWARE}"
DRONE_URL = "https://github.com/toppers/hakoniwa-drone-core/releases/download/v5.2.0"
ELF_SHA256 = PROFILES["px4-hakoniwa"]["firmware_sha256"]
DRONE_SHA256 = PROFILES["px4-hakoniwa"]["drone_sha256"]
WINDOWS_DEVICE_REVISION = "ce3c5c8548ae5ca3be533c546f3f826232d6709d"  # athrill-device with PR #195 (merged)
LINUX_CORE_LIBS = ("libassets.so.1", "libconductor.so.1", "libshakoc.so.1")


def load_recipe_module():
    # The tools/recipe/ package and the Recipe CLI share a name.
    script = ROOT / "tools" / "recipe.py"
    spec = importlib.util.spec_from_file_location("business_pack_recipe_cli", script)
    if spec is None or spec.loader is None:
        raise RecipeError(f"cannot load Recipe helper: {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


recipe = load_recipe_module()


def sources(data: dict) -> dict[str, Path]:
    inspected = recipe.inspect_local_requirements(RECIPE, data, check_installed=False)
    missing = [f"{item['dependency']}: {', '.join(item['missing'])}"
               for item in inspected if item["status"] != "SATISFIED"]
    if missing:
        raise RecipeError("Run recipe.py configure first. " + "; ".join(missing))
    return {item["dependency"]: Path(item["root"]) for item in inspected}


def checked_download(url: str, path: Path, checksum: str) -> None:
    if path.is_file() and sha256(path) == checksum:
        return
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        download(url, temporary)
        verify_sha256(temporary, checksum)
        temporary.replace(path)


def prepare_drone(inputs: Path, drone_source: Path, archive: str) -> Path:
    checksum = DRONE_SHA256[archive]
    if archive == "win.zip":
        # The Windows asset was republished to add the C++ import library.
        sidecar = inputs / "win.zip.sha256"
        download(f"{DRONE_URL}/{sidecar.name}", sidecar)
        line = sidecar.read_text(encoding="utf-8").split()
        if not line or not re.fullmatch(r"[0-9a-fA-F]{64}", line[0]):
            raise RecipeError("Invalid published win.zip SHA-256")
        checksum = line[0].lower()

    archive_path = inputs / archive
    checked_download(f"{DRONE_URL}/{archive}", archive_path, checksum)
    drone = inputs / "hakoniwa-drone-core"
    extract_drone_archive(archive_path, drone)
    if archive == "win.zip" and not (drone / "win/hako_service_c.lib").is_file():
        raise RecipeError("Windows needs the republished Drone v5.2.0 win.zip with hako_service_c.lib")
    shutil.copytree(drone_source / "include", drone / "include")
    return drone


def windows_device(device: Path, build: Path) -> Path:
    checkout = build / "athrill-device-inproc-windows"
    if not checkout.exists():
        must(run(["git", "-C", device, "fetch", "origin", WINDOWS_DEVICE_REVISION]),
             "fetch athrill-device PR #195")
        must(run(["git", "-C", device, "worktree", "add", "--detach",
                  checkout, WINDOWS_DEVICE_REVISION]), "check out athrill-device PR #195")
    revision = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if revision != WINDOWS_DEVICE_REVISION:
        raise RecipeError(f"Expected athrill-device PR #195 at {checkout}, found {revision}")
    return checkout


def cmake_build(source: Path, directory: Path, options: list[str], target: str | None = None) -> None:
    must(run(["cmake", "-S", source, "-B", directory, "-DCMAKE_BUILD_TYPE=Release", *options]),
         f"configure {source.name}")
    command = ["cmake", "--build", directory, "--config", "Release", "--parallel"]
    if target:
        command.extend(["--target", target])
    must(run(command), f"build {target or source.name}")


def build(work: Path, roots: dict[str, Path], host: dict[str, str]) -> None:
    inputs = work / "inputs"
    build_dir = work / "build"
    inputs.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)
    checked_download(FIRMWARE_URL, inputs / FIRMWARE, ELF_SHA256)
    drone = prepare_drone(inputs, roots["hakoniwa-drone-core"], host["archive"])
    core = roots["hakoniwa-core-pro"]
    target = roots["athrill-target-stm32"]
    athrill = roots["athrill"]
    device = roots["hakoniwalab-athrill-device"]
    emulator = build_dir / "athrill3"
    sdk = build_dir / "hako-sdk"

    options: list[str] = []
    emulator_options: list[str] = []
    device_options: list[str] = []
    if host["archive"] == "win.zip":
        options = ["-G", "Visual Studio 17 2022", "-A", "x64"]
        device = windows_device(device, build_dir)
        vcpkg = os.environ.get("VCPKG_ROOT") or os.environ.get("VCPKG_INSTALLATION_ROOT")
        if not vcpkg:
            raise RecipeError("Set VCPKG_ROOT to the vcpkg installation before building on Windows")
        toolchain = Path(vcpkg).resolve() / "scripts/buildsystems/vcpkg.cmake"
        if not toolchain.is_file():
            raise RecipeError(f"Missing vcpkg toolchain: {toolchain}")
        yaml_lib = emulator / "vcpkg_installed/x64-windows-static/lib/yaml.lib"
        emulator_options = [
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}",
            "-DVCPKG_TARGET_TRIPLET=x64-windows-static",
            f"-DATHRILL_DEVICE_YAML_STATIC={yaml_lib.as_posix()}",
        ]
    elif host["archive"] == "mac.zip":
        options = ["-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0"]
    else:
        device_options = ["-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON", "-DCMAKE_INSTALL_RPATH=$ORIGIN"]

    cmake_build(target, emulator, [
        *options, *emulator_options,
        "-DBUILD_TESTING=OFF", "-DATHRILL_DEVICE_STATIC_YAML=ON",
        "-DATHRILL_ENABLE_JIT=ON", "-DATHRILL_DEVICE_ENABLE_TICK_SKIP=ON",
        f"-DATHRILL_SOURCE_DIR={athrill.as_posix()}",
        f"-DATHRILL_ARM_COMMON_DIR={roots['athrill-arm-common'].as_posix()}",
        f"-DATHRILL_DEVICE_DIR={device.as_posix()}",
        f"-DATHRILL_SLJIT_DIR={roots['sljit'].as_posix()}",
    ], target="athrill3")
    core_build = build_dir / "core"
    cmake_build(core, core_build, [
        *options, f"-DCMAKE_INSTALL_PREFIX={sdk.as_posix()}",
        "-DHAKO_CORE_CONFIG_INSTALL_DIR=etc/hakoniwa",
        "-DHAKO_CORE_PRO_BUILD_COMMAND=OFF", "-DHAKO_CORE_PRO_BUILD_EXAMPLES=OFF",
        "-DHAKO_CORE_PRO_BUILD_PYTHON_BINDINGS=OFF", "-DHAKO_ENABLE_GTEST=OFF",
    ])
    must(run(["cmake", "--install", core_build, "--config", "Release"]), "install Core PRO SDK")
    cmake_build(device / "board/common", build_dir / "device", [
        *options, *device_options,
        f"-DCMAKE_PREFIX_PATH={sdk.as_posix()}", "-DATHRILL_ADDRESS_WIDTH=32",
        f"-DATHRILL_SOURCE_DIR={athrill.as_posix()}",
        "-DHAKO_SENSOR_DEVICE_BUILD_INPROC=ON",
        f"-DHAKO_DRONE_ROOT={drone.as_posix()}",
        f"-DHAKO_DRONE_SOURCE_DIR={roots['hakoniwa-drone-core'].as_posix()}",
        f"-DHAKO_PDU_REGISTRY_DIR={core.as_posix()}/hakoniwa-pdu-registry",
        f"-DHAKO_NLOHMANN_JSON_INCLUDE_DIR={core_build.as_posix()}/_deps/json-src/single_include",
    ], target="hako_sensor_device_inproc")


def install(work: Path, roots: dict[str, Path], host: dict[str, str]) -> None:
    build_dir = work / "build"
    target = roots["athrill-target-stm32"]
    device = roots["hakoniwalab-athrill-device"]
    drone_source = roots["hakoniwa-drone-core"]
    platform_dir = Path(host["archive"]).stem
    config_dir = Path("Release") if platform_dir == "win" else Path(".")
    executable = f"athrill3{host['executable']}"
    plugin = f"libhako_sensor_device_inproc{host['library']}"
    built_plugin = plugin
    if platform_dir == "win":
        device = build_dir / "athrill-device-inproc-windows"
        built_plugin = "hako_sensor_device_inproc.dll"

    destination = work / "install" / EXAMPLE
    with tempfile.TemporaryDirectory(dir=work) as directory:
        kit = Path(directory)
        shutil.copytree(target / EXAMPLE / "x500-gps", kit / "x500-gps")
        for name in ("run.py", "put-sd-file.py", "get-sd-file.py", "memory.txt",
                     "device_config.txt", "first-boot-config.txt", "first-boot.nsh"):
            shutil.copy2(target / EXAMPLE / name, kit / name)
        shutil.copy2(target / "examples/px4-sih/sd_image.py", kit)
        shutil.copy2(target / "docs/px4/x500-hakoniwa-params.sh", kit)
        shutil.copy2(work / "inputs" / FIRMWARE, kit)
        shutil.copy2(build_dir / "athrill3" / config_dir / executable, kit)
        shutil.copy2(device / "boards/pixhawk4/pixhawk4-hakoniwa.dtb", kit)
        shutil.copytree(device / "spec/bindings", kit / "bindings")

        drone = kit / "hakoniwa-drone-core"
        runtime = drone / platform_dir
        shutil.copytree(work / "inputs/hakoniwa-drone-core" / platform_dir, runtime)
        shutil.copytree(drone_source / "config", drone / "config")
        for name in ("LICENSE.md", "LICENSE-ja.md", "VERSION.txt"):
            shutil.copy2(drone_source / name, drone)
        shutil.copy2(build_dir / "device" / config_dir / built_plugin, runtime / plugin)
        if platform_dir == "lnx":
            for name in LINUX_CORE_LIBS:
                shutil.copy2(build_dir / "hako-sdk/lib" / name, runtime / name)

        # Keep the FRAM and virtual SD card generated by run.py across reinstalls.
        shutil.copytree(kit, destination, dirs_exist_ok=True)
    print(f"Installed PX4 quickstart at {destination}")


def launch(work: Path, python: Path, takeoff: bool) -> int:
    kit = work / "install" / EXAMPLE
    script = kit / "run.py"
    if not script.is_file():
        raise RecipeError("Run install before launch")
    env = os.environ.copy()
    env.pop("DYLD_LIBRARY_PATH", None)
    env["ATHRILL_DEVICE_BINDINGS_DIR"] = str(kit / "bindings")
    env["DEVICE_CONFIG_DEVICE_TREE"] = str(kit / "pixhawk4-hakoniwa.dtb")
    env["HAKO_DRONE_ROOT"] = str(kit / "hakoniwa-drone-core")
    env["HAKO_AIRCRAFT_CONFIG_PATH"] = str(kit / "x500-gps")
    command = [str(python), str(script)]
    if takeoff:
        command.append("--takeoff")
    if os.name != "nt":
        os.chdir(kit)
        os.execve(command[0], command, env)
    return run(command, cwd=kit, env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("build", "install", "launch"))
    parser.add_argument("--takeoff", action="store_true", help="request takeoff at launch")
    args = parser.parse_args()
    if args.takeoff and args.operation != "launch":
        parser.error("--takeoff is only valid with launch")

    try:
        host = host_release()
        data = recipe.load_recipe(RECIPE)
        recipe._foundation_requirements_input(RECIPE, data)
        foundation = recipe.load_foundation_module()
        paths = foundation.resolve_workspace(ROOT, RECIPE_ID)
        python = foundation.foundation_python_executable(paths.foundation_python)
        if not python.is_file():
            raise RecipeError("Run recipe.py configure before " + args.operation)
        if args.operation == "launch":
            return launch(paths.recipe_root, python, args.takeoff)
        roots = sources(data)
        if args.operation == "build":
            build(paths.recipe_root, roots, host)
        else:
            install(paths.recipe_root, roots, host)
        return 0
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
