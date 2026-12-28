#!/usr/bin/env python3
"""Operate the Hakoniwa Sensor PRO release-test Recipe (recipes/examples/sensor-pro-release-tests.yaml).

    python tools/recipe/sensor_pro_release_tests.py configure   # Foundation (Hakoniwa core) and the pinned repositories
    python tools/recipe/sensor_pro_release_tests.py doctor
    python tools/recipe/sensor_pro_release_tests.py fetch       # the v1.2.0 archive of this host and MuJoCo, SHA-256 checked
    python tools/recipe/sensor_pro_release_tests.py check       # the plugin finds every library it needs
    python tools/recipe/sensor_pro_release_tests.py test        # the release tests against the archive

Everything it downloads stays under <work>/recipes/sensor-pro-release-tests/; the tests build under the
hakoniwa-sensor-pro checkout's build/. macOS arm64, Linux x86_64 or Windows x64. No sudo; the host tools (CMake, a C++
compiler, GoogleTest, GLFW) come from the host's package manager first. On Windows the compiler is Zig, for a
Foundation built with Zig; GLFW and GoogleTest are built from pinned sources.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from workdir import foundation_install, recipe_root  # noqa: E402
RECIPE_ID = "sensor-pro-release-tests"
RECIPE = ROOT / "recipes/examples" / f"{RECIPE_ID}.yaml"
CATALOG = ROOT / "catalog/components/hakoniwa-sensor-pro.yaml"
WORK = recipe_root(ROOT, RECIPE_ID)
RUNTIME = WORK / "runtime"            # the native runtime root of the catalog profile: archive/, mujoco/, MUJOCO_VERSION.txt
FOUNDATION = foundation_install(ROOT)
VERSION = "1.2.0"
RELEASE = f"https://github.com/hakoniwalab/hakoniwa-sensor-pro/releases/download/v{VERSION}"
MUJOCO = "4.2.0"
MUJOCO_RELEASE = f"https://github.com/google-deepmind/mujoco/releases/download/{MUJOCO}"
HOSTS = {
    ("Darwin", "arm64"): {
        "platform": "macos-arm64",
        "archive_sha256": "fac686f526c2bc73f16febc695e7aec3e899d068a825e5b300fbac3aaca10053",
        "mujoco": f"mujoco-{MUJOCO}-macos-arm64.dmg",
        "mujoco_sha256": "88957351b58ed052e06d1c905083f745796ea2b61119800ff3b32c311047f5bf",
    },
    ("Linux", "x86_64"): {
        "platform": "linux-x64",
        "archive_sha256": "be6db7790d2f7d02ab6f20981d695b5b20b648b5211bc1023af95001c2af9791",
        "mujoco": f"mujoco-{MUJOCO}-linux-x86_64.tar.gz",
        "mujoco_sha256": "dcee29be206ff8a6505e976c92276943eefc5b7dc74a5ff3cd2522ef03df3152",
    },
    ("Windows", "AMD64"): {
        "platform": "windows-x64",
        "archive_sha256": "d0945c38c77e1ebcbd4e8015fbb69c11852ea9abe8d2019417732a62f4ce0b06",
        "mujoco": f"mujoco-{MUJOCO}-windows-x86_64.zip",
        "mujoco_sha256": "3e423ba77687a34cdca54d25db443542708c746a46373e7e0673006c699872ff",
    },
}
WINDOWS = platform.system() == "Windows"
PLUGIN = "hakoniwa_mujoco_sensors_plugin." + ("dll" if WINDOWS else "so")


class RecipeError(RuntimeError):
    pass


def enter_workspace_if_needed() -> int | None:
    """Re-run this command through the managed non-interactive Workspace."""
    if os.environ.get("HAKONIWA_WORKSPACE_ACTIVE") == "1":
        return None
    command = [sys.executable, str(ROOT / "tools/workspace.py"), "run", "--",
               sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]]
    return run(command)


def run(command: list, *, env: dict[str, str] | None = None, cwd: Path = ROOT) -> int:
    print(">", subprocess.list2cmdline([str(c) for c in command]), flush=True)
    return subprocess.run([str(c) for c in command], cwd=cwd, env=env, check=False).returncode


def must(rc: int, what: str) -> None:
    if rc != 0:
        raise RecipeError(f"{what} failed (exit {rc})")


def host() -> dict[str, str]:
    key = (platform.system(), platform.machine())
    if key not in HOSTS:
        raise RecipeError(f"no Sensor PRO archive for {key[0]} {key[1]} (macOS arm64, Linux x86_64 or Windows x64)")
    return HOSTS[key]


def dependency(name: str, env_name: str) -> Path:
    root = Path(os.environ.get(env_name, ROOT.parent / name)).resolve()
    if not root.is_dir():
        raise RecipeError(f"{name} is missing at {root}; run configure first")
    return root


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_checked(url: str, destination: Path, expected: str) -> Path:
    if not destination.is_file() or sha256(destination) != expected:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + ".download")
        print(f"> download {url}", flush=True)
        urllib.request.urlretrieve(url, temporary)
        os.replace(temporary, destination)
    actual = sha256(destination)
    if actual != expected:
        raise RecipeError(f"{destination.name}: SHA-256 {actual} != {expected}")
    print(f"{destination.name}: OK (sha256 {expected[:12]}...)")
    return destination


def extract_mujoco(package: Path, target: Path) -> None:
    """MuJoCo's include/ and lib/ (and on macOS its framework, which the plugin names) under target."""
    if target.exists():
        shutil.rmtree(target)
    if package.suffix == ".zip":
        # Windows: bin/ (mujoco.dll), include/ and lib/ (mujoco.lib) at the top of the archive.
        target.mkdir(parents=True)
        with zipfile.ZipFile(package) as z:
            z.extractall(target)
    elif package.suffix == ".dmg":
        (target / "include/mujoco").mkdir(parents=True)
        (target / "lib").mkdir()
        with tempfile.TemporaryDirectory() as mount:
            must(run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount, package]), "attach MuJoCo dmg")
            try:
                shutil.copytree(Path(mount) / "MuJoCo.app/Contents/Frameworks/MuJoCo.framework",
                                target / "MuJoCo.framework", symlinks=True)
            finally:
                must(run(["hdiutil", "detach", mount]), "detach MuJoCo dmg")
        framework = target / "MuJoCo.framework"
        for header in (framework / "Headers").iterdir():
            shutil.copy2(header, target / "include/mujoco" / header.name)
        shutil.copy2(framework / f"Versions/Current/libmujoco.{MUJOCO}.dylib", target / "lib")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            must(run(["tar", "-xzf", package, "-C", tmp]), "extract MuJoCo")
            shutil.move(str(Path(tmp) / f"mujoco-{MUJOCO}"), target)


def fetch(local_archive: str | None = None) -> int:
    h = host()
    name = f"hakoniwa-sensor-pro-{VERSION}-{h['platform']}"
    downloads = WORK / "downloads"
    if local_archive:
        # Before the upload: the archive the Recipe sensor-pro-release-build made, checked against the
        # same pinned SHA-256, so the file uploaded is the file tested here.
        source = Path(local_archive).resolve()
        if source.name != f"{name}.zip":
            raise RecipeError(f"{source.name} is not {name}.zip")
        downloads.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, downloads / source.name)
        archive = downloads / source.name
        if sha256(archive) != h["archive_sha256"]:
            raise RecipeError(f"{source.name}: SHA-256 {sha256(archive)} is not the pinned {h['archive_sha256']}")
        print(f"{archive.name}: OK (local, sha256 {h['archive_sha256'][:12]}...)")
    else:
        archive = download_checked(f"{RELEASE}/{name}.zip", downloads / f"{name}.zip", h["archive_sha256"])
    package = download_checked(f"{MUJOCO_RELEASE}/{h['mujoco']}", downloads / h["mujoco"], h["mujoco_sha256"])
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        shutil.move(str(Path(tmp) / name), RUNTIME / "archive")
    for f in (RUNTIME / "archive/lib").iterdir():  # zipfile drops the mode bits
        f.chmod(0o755 if f.suffix == ".so" else 0o644)
    extract_mujoco(package, RUNTIME / "mujoco")
    shutil.copy2(dependency("hakoniwa-sensor-pro", "HAKONIWA_SENSOR_PRO_ROOT") / "MUJOCO_VERSION.txt", RUNTIME)
    print(f"[OK] {RUNTIME}: archive/ ({name}), mujoco/ (MuJoCo {MUJOCO})")
    return 0


def windows_dependencies() -> Path:
    """GLFW and GoogleTest built with Zig by hakoniwa-sensor-pro's own tool, once, where its tests look for them."""
    sensor_pro = dependency("hakoniwa-sensor-pro", "HAKONIWA_SENSOR_PRO_ROOT")
    sys.path.insert(0, str(sensor_pro / "tools"))
    import zig

    return zig.build_dependencies(FOUNDATION, sensor_pro / "build/windows")


def library_environment() -> dict[str, str]:
    """Where a host would find the plugin's libraries: the Foundation core, MuJoCo, and GLFW."""
    env = os.environ.copy()
    dirs = [str(FOUNDATION / "lib"), str(RUNTIME / "mujoco/lib")]
    if WINDOWS:
        # The DLLs: the Foundation core (assets.dll, hako.dll), MuJoCo and GLFW.
        dirs = [str(FOUNDATION / "bin"), str(RUNTIME / "mujoco/bin"), str(windows_dependencies() / "bin")]
        key = next((k for k in env if k.upper() == "PATH"), "PATH")
    elif platform.system() == "Darwin":
        dirs.append(str(RUNTIME / "mujoco"))  # @rpath/mujoco.framework/...
        brew = shutil.which("brew")
        if brew:
            prefix = subprocess.run([brew, "--prefix"], capture_output=True, text=True).stdout.strip()
            dirs.append(str(Path(prefix) / "lib"))
        key = "DYLD_LIBRARY_PATH"
    else:
        key = "LD_LIBRARY_PATH"
    env[key] = os.pathsep.join(dirs + ([env[key]] if env.get(key) else []))
    return env


def check() -> int:
    if not (RUNTIME / "archive").is_dir():
        raise RecipeError(f"{RUNTIME / 'archive'} is missing; run fetch first")
    sys.path.insert(0, str(ROOT / "tools"))
    import native_runtime

    try:
        _contract, checks = native_runtime.validate_requirement(
            CATALOG, RECIPE, "hakoniwa-sensor-pro", RUNTIME, library_environment())
    except native_runtime.NativeRuntimeError as exc:
        raise RecipeError(str(exc)) from exc
    failed = 0
    for c in checks:
        print(f"[{'OK' if c.ok else 'NG'}] {c.label}: {c.detail}")
        failed += 0 if c.ok else 1
    # A core library of the right name can still be too old: every Hakoniwa core function the plugin
    # imports (MANIFEST.json runtime_dependencies) must be exported by the Foundation's libassets.
    manifest = json.loads((RUNTIME / "archive/MANIFEST.json").read_text(encoding="utf-8"))
    dependencies = manifest["runtime_dependencies"][f"lib/{PLUGIN}"]
    library = next(iter(sorted((FOUNDATION / "lib").glob("libassets.*"))), None)
    if WINDOWS:
        # The plugin takes the core from its DLLs. The Windows manifest names the DLLs, not the functions:
        # a function that the core lacks shows when the tests load the plugin.
        missing = [n for n in ("assets.dll", "hako.dll") if not (FOUNDATION / "bin" / n).is_file()]
        ok = not missing and "assets.dll" in dependencies["shared_libraries"]
        print(f"[{'OK' if ok else 'NG'}] Hakoniwa core: "
              + ("the plugin takes it from the Foundation's assets.dll" if ok
                 else f"missing in {FOUNDATION / 'bin'}: {', '.join(missing)}" if missing
                 else "the plugin does not import assets.dll"))
        failed += 0 if ok else 1
    elif library is None:
        print(f"[NG] Hakoniwa core functions: no libassets in {FOUNDATION / 'lib'}")
        failed += 1
    else:
        needed = dependencies["hakoniwa_core_functions"]
        flags = ["-gU"] if platform.system() == "Darwin" else ["-D", "--defined-only"]
        exported = {s.lstrip("_") for s in subprocess.run(["nm", *flags, str(library)], capture_output=True,
                                                          text=True, check=True).stdout.split()}
        missing = [f for f in needed if f not in exported]
        print(f"[{'NG' if missing else 'OK'}] Hakoniwa core functions: "
              + (f"missing in {library}: {', '.join(missing)}" if missing
                 else f"all {len(needed)} the plugin imports are in {library.name}"))
        failed += 1 if missing else 0
    if failed:
        raise RecipeError(f"{failed} native runtime check(s) failed: install the missing host libraries (GLFW) "
                          "or run configure for the Foundation core")
    return 0


def test() -> int:
    check()
    sensor_pro = dependency("hakoniwa-sensor-pro", "HAKONIWA_SENSOR_PRO_ROOT")
    dependency("hakoniwa-sensor-adapter", "HAKONIWA_SENSOR_ADAPTER_ROOT")
    dependency("hakoniwa-drone-core", "HAKONIWA_DRONE_CORE_ROOT")
    env = os.environ.copy()
    # nlohmann/json for the tests: the Foundation install has it when the host does not.
    env["CMAKE_PREFIX_PATH"] = os.pathsep.join([str(FOUNDATION)] + ([env["CMAKE_PREFIX_PATH"]] if env.get("CMAKE_PREFIX_PATH") else []))
    # The test tools read the UTF-8 specifications without naming the encoding; on Japanese
    # Windows the default is cp932 and the traceability update fails after the tests passed.
    env["PYTHONUTF8"] = "1"
    return run([sys.executable, "tools/run-tests.py", "--dist", RUNTIME / "archive", "--mujoco-root", RUNTIME / "mujoco",
                "--hakoniwa-prefix", FOUNDATION], env=env, cwd=sensor_pro)


def main() -> int:
    parser = argparse.ArgumentParser(description="Operate the Hakoniwa Sensor PRO release-test Recipe")
    parser.add_argument("command", choices=("configure", "doctor", "fetch", "check", "test"))
    parser.add_argument("--archive", help="fetch: a local release archive (before its upload) instead of the download")
    args = parser.parse_args()
    if args.command in ("configure", "doctor"):
        return run([sys.executable, ROOT / "tools/recipe.py", args.command, "--recipe", RECIPE])
    if args.command == "fetch":
        return fetch(args.archive)
    return {"check": check, "test": test}[args.command]()


if __name__ == "__main__":
    try:
        workspace_rc = enter_workspace_if_needed()
        if workspace_rc is not None:
            raise SystemExit(workspace_rc)
        raise SystemExit(main())
    except RecipeError as exc:
        print(f"[NG] {exc}", file=sys.stderr)
        raise SystemExit(1)
