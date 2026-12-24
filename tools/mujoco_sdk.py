#!/usr/bin/env python3
"""The one copy of MuJoCo that the repositories of a Workspace build against.

    python tools/mujoco_sdk.py --version-file ../hakoniwa-mujoco-robots/MUJOCO_VERSION.txt
    python tools/mujoco_sdk.py --version 4.2.0 --with camera

Downloads the official release once, checks its SHA-256 (catalog/mujoco-releases.json) and
keeps the parts a purpose needs in <work>/foundation/mujoco/mujoco-<version>/:

    physics  headers and libmujoco (simulation, ray casts)
    camera   physics plus libmujoco_filament and its materials (from 4.2.0)

Versions stand side by side, so a repository finds the one its MUJOCO_VERSION.txt names in
$HAKONIWA_WORK_DIR/foundation/mujoco/mujoco-<version>. Layout on every system: include/ and
lib/ (Windows: also bin/); on macOS they point into mujoco.framework.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from workdir import work_dir

ROOT = Path(__file__).resolve().parents[1]
RELEASES = ROOT / "catalog" / "mujoco-releases.json"
PURPOSES = ("physics", "camera")
RECEIPT = "hakoniwa-mujoco.json"
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES")


class MujocoSdkError(RuntimeError):
    pass


def host_platform(system: str | None = None, machine: str | None = None) -> str:
    system = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}.get(system or platform.system(), "unknown")
    machine = (machine or platform.machine()).lower()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    if system == "macos" and machine == "aarch64":
        machine = "arm64"
    return f"{system}-{machine}"


def release_archive(version: str, host: str) -> tuple[str, str, str]:
    """The file name, URL and SHA-256 of a release archive."""
    data = json.loads(RELEASES.read_text(encoding="utf-8"))
    if version not in data["releases"]:
        raise MujocoSdkError(f"MuJoCo {version} is not in {RELEASES.name} (known: {', '.join(data['releases'])})")
    archive = data["releases"][version].get(host)
    if archive is None:
        raise MujocoSdkError(f"MuJoCo {version} has no release for {host}")
    return archive["file"], data["source"].format(version=version, file=archive["file"]), archive["sha256"]


def read_version(path: Path) -> str:
    try:
        version = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise MujocoSdkError(f"cannot read the MuJoCo version: {path}") from exc
    if not version:
        raise MujocoSdkError(f"the MuJoCo version file is empty: {path}")
    return version


def sdk_root(work_root: Path, version: str) -> Path:
    return work_root / "foundation" / "mujoco" / f"mujoco-{version}"


def installed_purposes(sdk: Path) -> tuple[str, ...]:
    try:
        return tuple(json.loads((sdk / RECEIPT).read_text(encoding="utf-8"))["purposes"])
    except (OSError, ValueError, KeyError):
        return ()


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _archive(version: str, host: str, downloads: Path) -> Path:
    name, url, expected = release_archive(version, host)
    archive = downloads / name
    if archive.is_file() and _sha256(archive) == expected:
        return archive
    downloads.mkdir(parents=True, exist_ok=True)
    print(f"MuJoCo {version}: downloading {url}", flush=True)
    partial = archive.with_name(archive.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        actual = _sha256(partial)
        if actual != expected:
            raise MujocoSdkError(f"{url}: SHA-256 {actual}, expected {expected}")
        partial.replace(archive)
    except OSError as exc:
        raise MujocoSdkError(f"cannot download {url}: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return archive


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)


def _is_filament(path: Path) -> bool:
    return "filament" in path.name


def _install_macos(archive: Path, out: Path, scratch: Path, version: str, purposes: tuple[str, ...]) -> None:
    mount = scratch / "mount"
    mount.mkdir()
    subprocess.run(["hdiutil", "attach", "-quiet", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(archive)],
                   check=True)
    try:
        def unused(folder: str, names: list[str]) -> list[str]:
            if "camera" in purposes:
                return []
            return [name for name in names if name == "libmujoco_filament.dylib"
                    or (name == "assets" and Path(folder).name == "Resources")]

        shutil.copytree(mount / "mujoco.framework", out / "mujoco.framework", symlinks=True, ignore=unused)
        for notice in NOTICES:
            if (mount / notice).is_file():
                _copy(mount / notice, out / notice)
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], check=True)
    # The same include/ and lib/ as on the other systems.
    (out / "include").mkdir()
    (out / "lib").mkdir()
    (out / "include" / "mujoco").symlink_to("../mujoco.framework/Versions/A/Headers")
    (out / "lib" / "mujoco.framework").symlink_to("../mujoco.framework")
    library = f"libmujoco.{version}.dylib"
    (out / "lib" / library).symlink_to(f"../mujoco.framework/Versions/A/{library}")


def _install_archive(archive: Path, out: Path, scratch: Path, purposes: tuple[str, ...]) -> None:
    unpacked = scratch / "unpacked"
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as stream:
            for member in stream.infolist():
                member.filename = member.filename.replace("\\", "/")  # the Windows archives use both
                stream.extract(member, unpacked)
    else:
        with tarfile.open(archive) as stream:
            stream.extractall(unpacked, filter="data")
    # The Linux archives have one top folder, the Windows ones none.
    header = next(iter(sorted(unpacked.glob("**/include/mujoco/mujoco.h"), key=lambda path: len(path.parts))), None)
    if header is None:
        raise MujocoSdkError(f"{archive.name} has no include/mujoco/mujoco.h")
    source = header.parents[2]
    camera = "camera" in purposes
    _copy(source / "include" / "mujoco", out / "include" / "mujoco")
    for library in sorted((source / "lib").iterdir()):
        if library.name.startswith(("libmujoco", "mujoco")) and (camera or not _is_filament(library)):
            _copy(library, out / "lib" / library.name)
    for library in sorted((source / "bin").glob("mujoco*.dll")):
        if camera or not _is_filament(library):
            _copy(library, out / "bin" / library.name)
    if camera:
        _copy(source / "bin" / "assets", out / "bin" / "assets")
    for notice in NOTICES:
        if (source / notice).is_file():
            _copy(source / notice, out / notice)


def _provides(sdk: Path, purposes: tuple[str, ...], host: str, version: str) -> None:
    system = host.split("-")[0]
    library = {"macos": f"lib/libmujoco.{version}.dylib", "linux": f"lib/libmujoco.so.{version}",
               "windows": "bin/mujoco.dll"}[system]
    needed = ["include/mujoco/mujoco.h", library]
    if "camera" in purposes:
        needed.append({"macos": "mujoco.framework/Versions/A/libmujoco_filament.dylib",
                       "linux": "lib/libmujoco_filament.so", "windows": "bin/mujoco_filament.dll"}[system])
    missing = [name for name in needed if not (sdk / name).is_file()]
    if missing:
        raise MujocoSdkError(f"MuJoCo {version} for {host} has no {', '.join(missing)}")


def install(version: str, work_root: Path, purposes: tuple[str, ...] = ("physics",), *,
            host: str | None = None) -> Path:
    """Make <work>/foundation/mujoco/mujoco-<version> serve the purposes, and return it."""
    host = host or host_platform()
    target = sdk_root(work_root, version)
    present = installed_purposes(target)
    if set(purposes) <= set(present):
        return target
    purposes = tuple(name for name in PURPOSES if name in {"physics", *present, *purposes})
    archive = _archive(version, host, target.parent / "downloads")
    # Beside the target, so the last step is a rename and a stopped run leaves no half copy.
    with tempfile.TemporaryDirectory(prefix=".install-", dir=target.parent) as temporary:
        scratch = Path(temporary)
        ready = scratch / "ready"
        ready.mkdir()
        if host.startswith("macos"):
            _install_macos(archive, ready, scratch, version, purposes)
        else:
            _install_archive(archive, ready, scratch, purposes)
        _provides(ready, purposes, host, version)
        (ready / RECEIPT).write_text(json.dumps(
            {"version": version, "platform": host, "purposes": list(purposes), "archive": archive.name,
             "sha256": _sha256(archive)}, indent=2) + "\n", encoding="utf-8", newline="\n")
        if target.exists():
            target.rename(scratch / "previous")
        ready.rename(target)
    print(f"MuJoCo {version} ({', '.join(purposes)}): {target}", flush=True)
    return target


# Python packages that write the same folder (mujoco/, pygame/); only one of a family may be installed.
PYTHON_PACKAGE_FAMILIES = (("mujoco", "mujoco-core"), ("pygame", "pygame-ce"))


def python_packages_to_remove(python: Path, requirements: Path) -> list[str]:
    """The Python packages to uninstall before pip installs the requirements.

    Up to 3.x `mujoco` holds the files itself; from 4.0 they are in `mujoco-core`. Both write
    the same mujoco/ folder and pip does not know it: one over the other leaves plugins of
    both versions, and `import mujoco` fails. `pygame-ce` replaces `pygame` in pygame/ the
    same way. Only families that the requirements pin are looked at."""
    names = "|".join(re.escape(name) for family in PYTHON_PACKAGE_FAMILIES for name in family)
    wanted = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        match = re.match(rf"({names})==([^\s;#]+)", line.strip())
        if match:
            wanted[match[1]] = match[2]
    families = [family for family in PYTHON_PACKAGE_FAMILIES if wanted.keys() & set(family)]
    if not families:
        return []
    result = subprocess.run(
        [str(python), "-c",
         "import importlib.metadata as m, json, sys\n"
         "found = {}\n"
         "for name in sys.argv[1:]:\n"
         "    try: found[name] = m.version(name)\n"
         "    except m.PackageNotFoundError: pass\n"
         "print(json.dumps(found))", *(name for family in families for name in family)],
        text=True, encoding="utf-8", capture_output=True, check=True)
    installed = json.loads(result.stdout)
    remove = []
    for family in families:
        present = [name for name in family if name in installed]
        if any(wanted.get(name) != installed[name] for name in present):
            remove += present
    return remove


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--version")
    which.add_argument("--version-file", type=Path, help="a repository's MUJOCO_VERSION.txt")
    parser.add_argument("--with", dest="purposes", action="append", choices=PURPOSES, default=[],
                        help="what it is for (default: physics)")
    args = parser.parse_args()
    try:
        version = args.version or read_version(args.version_file)
        print(install(version, work_dir(ROOT), tuple(args.purposes) or ("physics",)))
    except (MujocoSdkError, OSError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
