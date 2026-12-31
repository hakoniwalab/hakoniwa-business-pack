"""Explicit, local Foundation upgrade. No implicit Git checkout or consumer writes."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from foundation_lib import runtime_upgrade
from foundation_lib.plan import check_source_location, foundation_source, foundation_source_root
from foundation_lib.inspection import load_receipt
from foundation_lib.runtime import FoundationError, WorkspacePaths

CORE = "hakoniwa-core-pro"
# Preserve explicitly configurable false values, as well as existing true
# capabilities. In particular a Camera recipe must not downgrade Urban's Core.
PROFILE_FLAGS = {
    CORE: {"callback_assets_shared", "core_shared"},
    "hakoniwa-pdu-endpoint": {"hakoniwa_core", "core_free_runtime", "python_binding"},
    "hakoniwa-pdu-bridge-core": {"hakoniwa_app", "standalone_app", "monitor"},
    "athrill-device": {"hakotime_shared", "hakopdu_ev3"},
    "athrill-target-v850e2m": {"exdev"},
    "athrill-target-stm32": {"exdev", "jit", "tick_skip", "gdb_rsp", "hakoniwa", "libyaml_source"},
    "athrill-target-armv8a": {"jit"},
    "athrill-target-riscv": {"jit"},
    "athrill-target-xtensa": {"multi_instance", "jit"},
}
CORE_DLL_NAMES = {"shakoc.dll", "hako.dll", "assets.dll"}
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _git(source: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(source), *args], capture_output=True,
            text=True, encoding="utf-8", errors="replace", check=False,
        )
    except OSError as exc:
        raise FoundationError(f"cannot run Git for {source}: {exc}") from exc
    if result.returncode:
        raise FoundationError(f"Git {' '.join(args)} failed for {source}: {result.stderr.strip()}")
    return result.stdout.strip()


def source_revision(source: Path) -> str:
    if not source.is_dir() or Path(_git(source, "rev-parse", "--show-toplevel")).resolve() != source.resolve():
        raise FoundationError(
            f"Foundation source is not its own Git checkout: {source}. "
            "Source paths are resolved relative to the Business Pack checkout; "
            "check sibling repositories or the selected Foundation catalog."
        )
    revision = _git(source, "rev-parse", "HEAD")
    if not SHA.fullmatch(revision):
        raise FoundationError(f"invalid Git HEAD for {source}: {revision}")
    return revision


def has_tracked_changes(source: Path) -> bool:
    return bool(_git(source, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=none"))


def installed_receipts(api, prefix: Path) -> dict[str, dict]:
    result = {}
    for path in sorted((prefix / "share/hakoniwa/receipts").glob("*.yaml")):
        receipt = api.load_receipt(path)
        if receipt.get("component", {}).get("id") != path.stem:
            raise FoundationError(f"invalid Component Receipt identity: {path}")
        result[path.stem] = receipt
    return result


def _merge_installed_profile(component: str, required: dict, receipt: dict) -> None:
    capabilities = required.setdefault("capabilities", {})
    for name, enabled in receipt.get("capabilities", {}).items():
        if not isinstance(enabled, bool):
            continue
        if enabled and capabilities.get(name) is False:
            raise FoundationError(
                f"{component}: update would disable installed capability {name}; "
                "use an explicit Foundation build to change profiles"
            )
        if enabled or name in PROFILE_FLAGS.get(component, set()):
            capabilities.setdefault(name, enabled)
    limits = required.setdefault("build_limits", {})
    for name, installed in receipt.get("build_limits", {}).items():
        if isinstance(installed, int) and not isinstance(installed, bool):
            limit = limits.setdefault(name, {})
            limit["min"] = max(limit.get("min", 0), installed)


def update_requirements(api, recipe: Path, components: dict, receipts: dict) -> dict:
    """Include already-installed reverse dependents, not unrelated installs."""
    required = copy.deepcopy(api.load_foundation_requirements(recipe))
    if not required:
        raise FoundationError("update requires a Recipe with Foundation components")
    selected = set(api.dependency_order(list(required), components, required))
    while True:
        extra = {
            name for name, receipt in receipts.items()
            if name not in selected
            and set(receipt.get("dependencies", {})) & selected
        }
        if not extra:
            break
        unknown = extra - components.keys()
        if unknown:
            raise FoundationError(
                "installed dependents have no Foundation build adapter: " + ", ".join(sorted(unknown))
            )
        for name in sorted(extra):
            required.setdefault(name, {})
            _merge_installed_profile(name, required[name], receipts[name])
        selected.update(api.dependency_order(list(required), components, required))
    # Also preserve the profile of transitive dependencies and explicitly
    # requested components. Recompute closure if a saved profile narrows it.
    for name in sorted(selected):
        if name in receipts:
            _merge_installed_profile(name, required.setdefault(name, {}), receipts[name])
    return required


def previous_local_sources(paths: WorkspacePaths, name: str, required: bool = True) -> dict[str, str]:
    # These paths are JSON-quoted scalars in the generated component manifest.
    fields = {
        "athrill-target-v850e2m": {"athrill_root": "ATHRILL_ROOT"},
        "athrill-device": {"athrill_root": "ATHRILL_ROOT"},
        "athrill-target-stm32": {
            "athrill_root": "ATHRILL_ROOT", "athrill_device_root": "ATHRILL_DEVICE_ROOT",
            "athrill_arm_common_root": "ATHRILL_ARM_COMMON_ROOT", "sljit_root": "SLJIT_ROOT",
            "libyaml_root": "LIBYAML_ROOT",
        },
        "athrill-target-armv8a": {
            "athrill_root": "ATHRILL_ROOT", "athrill_device_root": "ATHRILL_DEVICE_ROOT",
            "athrill_arm_common_root": "ATHRILL_ARM_COMMON_ROOT", "sljit_root": "SLJIT_ROOT",
            "libyaml_root": "LIBYAML_ROOT",
        },
        "athrill-target-riscv": {
            "athrill_root": "ATHRILL_ROOT", "athrill_device_root": "ATHRILL_DEVICE_ROOT",
            "sljit_root": "SLJIT_ROOT", "libyaml_root": "LIBYAML_ROOT",
        },
        "athrill-target-xtensa": {
            "athrill_root": "ATHRILL_ROOT", "athrill_device_root": "ATHRILL_DEVICE_ROOT",
            "libyaml_root": "LIBYAML_ROOT", "sljit_root": "SLJIT_ROOT",
        },
        "hakoniwa-zenoh-topology-viewer": {
            "pdu_registry_root": "HAKONIWA_PDU_REGISTRY_ROOT",
            "pdu_javascript_root": "HAKONIWA_PDU_JAVASCRIPT_ROOT",
        },
    }.get(name)
    if not fields:
        return {}
    # Empty in a manifest that links the host's libyaml.
    optional = {"LIBYAML_ROOT"} if name == "athrill-target-stm32" else set()
    manifest = paths.foundation_build / f"{name}.yaml"
    result = {}
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            key, _, raw = line.strip().partition(":")
            if key in fields:
                try:
                    value = json.loads(raw)
                except ValueError as exc:
                    raise FoundationError(f"invalid {key} in {manifest}") from exc
                if value == "" and fields[key] in optional:
                    continue
                if not isinstance(value, str) or not Path(value).is_absolute():
                    raise FoundationError(f"invalid {key} in {manifest}")
                result[fields[key]] = value
    if set(fields.values()) - optional - result.keys():
        if not required:
            # Without a source root the sibling defaults still apply, as before.
            return {}
        raise FoundationError(f"missing local inputs in {manifest}; configure the owning Recipe first")
    return result


def make_update_plan(api, recipe: Path, paths: WorkspacePaths, components: dict, force: set[str]) -> dict:
    receipts = installed_receipts(api, paths.install_prefix)
    required = update_requirements(api, recipe, components, receipts)
    order = api.dependency_order(list(required), components, required)
    if force - set(order):
        raise FoundationError("forced components are outside the update closure: " + ", ".join(sorted(force - set(order))))
    revisions = {}
    changed = set()
    for component in order:
        source = foundation_source(paths.business_pack_root, components[component]["source"])
        if component not in receipts:
            # Missing components are handled by the normal build plan.
            continue
        head = source_revision(source)
        revisions[component] = head
        installed = receipts[component]["component"].get("source_revision")
        if head != installed:
            changed.add(component)
    plan = api.create_build_plan(
        recipe, paths.install_prefix, components, paths.business_pack_root,
        force | changed, requirements_override=required,
    )
    isolated = foundation_source_root() is not None
    selected = api.load_foundation_requirements(recipe)
    plan["update"] = True
    plan["revisions"] = revisions
    for action in plan["actions"]:
        name = action["component"]
        if name in changed:
            old = receipts[name]["component"].get("source_revision")
            action["reason"] = f"source revision changed: {old} -> {revisions[name]}"
        source = Path(action["source"])
        if isolated:
            check_source_location(source, paths.install_prefix)
        # An installed dependent owned by another Recipe keeps its previous inputs.
        if name in receipts and name not in selected:
            # Empty means sibling defaults, never the updating Recipe's inputs.
            action["local_sources"] = previous_local_sources(paths, name, required=isolated)
        head = revisions.get(name) or source_revision(source)
        revisions[name] = head
        pinned = components[name].get("revision")
        if isinstance(pinned, str) and SHA.fullmatch(pinned) and pinned != head:
            raise FoundationError(f"{name}: checkout {head} differs from catalog pin {pinned}")
        if has_tracked_changes(source):
            raise FoundationError(f"{name}: tracked source or submodule changes; commit or restore them before updating: {source}")
    return plan


def clean_build_tree(paths: WorkspacePaths, component: str) -> None:
    """Delete only the generated component build tree owned by this Foundation."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", component):
        raise FoundationError(f"invalid component build directory: {component}")
    build = paths.foundation_build
    target = build / component
    # Refuse symlinks/junctions, including a redirected build root.
    if build.resolve() != paths.foundation_root / "build" or target.resolve() != build / component:
        raise FoundationError(f"refusing redirected Foundation build directory: {target}")
    if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
        raise FoundationError(f"refusing linked Foundation build directory: {target}")
    source_root = foundation_source_root()
    if source_root is not None and source_root.is_relative_to(build.resolve()):
        raise FoundationError(f"refusing to clean within the selected source root: {target}")
    if (target / ".git").exists():
        raise FoundationError(f"refusing to clean a Git checkout: {target}")
    if target.exists():
        if not target.is_dir():
            raise FoundationError(f"Foundation build path is not a directory: {target}")
        print(f"Clean Foundation build tree: {target}")
        shutil.rmtree(target, onexc=_clear_readonly_and_retry)


def _clear_readonly_and_retry(function, path, _exc_info):
    """Windows: git objects fetched by CMake FetchContent are read-only."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _known_dll(name: str) -> bool:
    name = name.lower()
    # Core receipts may omit Windows DLLs installed into bin; endpoint
    # variants may disappear when a profile changes. Keep these names
    # discoverable even when the installed canonical file is absent.
    return name in CORE_DLL_NAMES or (
        name.startswith("hakoniwa_pdu_endpoint") and name.endswith(".dll")
    )


def _canonical_dlls(prefix: Path) -> dict[str, set[str]]:
    """Index receipt-declared DLLs plus known Core/Endpoint install surfaces."""
    prefix = prefix.resolve()
    paths: set[Path] = set()
    canonical: dict[str, set[str]] = {}
    for receipt in sorted((prefix / "share/hakoniwa/receipts").glob("*.yaml")):
        for artifact in load_receipt(receipt).get("artifacts", []):
            relative = artifact.get("path") if isinstance(artifact, dict) else None
            if not isinstance(relative, str):
                continue
            path = Path(relative)
            if path.suffix.lower() != ".dll":
                continue
            if path.is_absolute() or ".." in path.parts:
                raise FoundationError(f"invalid DLL artifact path in {receipt}: {relative}")
            installed = prefix / path
            if not installed.resolve().is_relative_to(prefix):
                raise FoundationError(f"DLL artifact escapes Foundation: {installed}")
            canonical.setdefault(path.name.lower(), set())
            paths.add(installed)
    # Include copies in both bin and lib for a known or receipt-declared name;
    # differing canonical hashes are reported as ambiguous, not silently picked.
    for directory in (prefix / "bin", prefix / "lib"):
        if directory.is_dir():
            for path in directory.iterdir():
                if _known_dll(path.name) or path.name.lower() in canonical:
                    paths.add(path)
    for path in paths:
        if path.is_file():
            if not path.resolve().is_relative_to(prefix):
                raise FoundationError(f"DLL artifact escapes Foundation: {path}")
            canonical.setdefault(path.name.lower(), set()).add(_digest(path))
    return canonical


def stale_dll_copies(prefix: Path, roots: list[Path]) -> list[tuple[Path, str]]:
    """Report content differences, never overwrite a consumer's binaries."""
    prefix = prefix.resolve()
    canonical = _canonical_dlls(prefix)
    found: dict[Path, str] = {}
    for root in roots:
        if not root.is_dir():
            continue
        def onerror(error):
            raise error
        for folder, dirs, names in os.walk(root, followlinks=False, onerror=onerror):
            parent = Path(folder)
            dirs[:] = [
                name for name in dirs
                if name not in {".git", ".venv", "venv", "node_modules", "__pycache__"}
                and not (parent / name).is_symlink()
                and not getattr(parent / name, "is_junction", lambda: False)()
                and not (parent / name).resolve().is_relative_to(prefix)
            ]
            for name in names:
                if not _known_dll(name) and name.lower() not in canonical:
                    continue
                path = parent / name
                if path.is_symlink() or not path.is_file() or path.resolve().is_relative_to(prefix):
                    continue
                hashes = canonical.get(name.lower(), set())
                if len(hashes) != 1:
                    found[path.resolve()] = "no unique installed Foundation DLL to compare"
                elif _digest(path) not in hashes:
                    found[path.resolve()] = "SHA-256 differs from installed Foundation DLL"
    return sorted(found.items(), key=lambda item: str(item[0]))


def _check_stopped(paths: WorkspacePaths) -> None:
    sessions = runtime_upgrade.active_sessions(paths.work_root)
    if sessions:
        raise FoundationError(
            "Stop all Launcher sessions before updating Foundation:\n  "
            + "\n  ".join(map(str, sessions))
        )


def finish_runtime(api, paths: WorkspacePaths) -> None:
    prefix = paths.install_prefix
    receipt = prefix / "share/hakoniwa/receipts" / (CORE + ".yaml")
    if not receipt.is_file():
        return
    config = api.inspect_core_runtime_config(prefix)
    if config["status"] != "SATISFIED":
        raise FoundationError(f"cannot reconcile Foundation runtime: {config['reason']}")
    _check_stopped(paths)
    hako_cmd = prefix / "bin" / ("hako-cmd.exe" if os.name == "nt" else "hako-cmd")
    check = runtime_upgrade.inspect(paths.foundation_config / "cpp_core_config.json", hako_cmd, paths.work_root)
    if (
        paths.foundation_mmap.resolve() != paths.foundation_mmap
        or check.directory is None
        or check.directory.resolve() != paths.foundation_mmap
    ):
        raise FoundationError("refusing to reconcile mmap outside the selected Foundation")
    if check.core is None:
        raise FoundationError("could not identify installed Core; runtime reconciliation not performed")
    result = runtime_upgrade.reconcile(check)
    if result in {"in-use", "skipped"}:
        raise FoundationError(f"Foundation runtime reconciliation incomplete: {result}")


def report_consumer_dlls(paths: WorkspacePaths, consumer_dirs: list[Path]) -> bool:
    roots = [
        paths.work_root / "recipes",
        paths.business_pack_root.parent / "hakoniwa-urban-mobility",
        paths.business_pack_root.parent / "hakoniwa-camera-pro",
        *(path.resolve() for path in consumer_dirs),
    ]
    warnings = stale_dll_copies(paths.install_prefix, roots)
    for path, reason in warnings:
        print(f"WARNING: {reason}: {path}; rebuild/reconfigure the owning consumer", file=sys.stderr)
    return bool(warnings)


def run_update(api, recipe: Path, paths: WorkspacePaths, components: dict, args) -> int:
    from workspace_guard import validate_workspace

    try:
        if not args.dry_run:
            if validate_workspace(paths.business_pack_root):
                raise FoundationError("update must run inside the selected managed Workspace")
            if paths.foundation_root != paths.work_root / "foundation":
                raise FoundationError("update must target the active Foundation install prefix")
            _check_stopped(paths)
        plan = make_update_plan(api, recipe, paths, components, set(args.force))
        api.validate_build_plan_sources(plan)
        api.print_build_plan(plan, False)
        if plan["blocked"]:
            return 2
        if args.dry_run:
            print("Dry run: comparing consumer DLLs with the currently installed Foundation.")
            warnings = report_consumer_dlls(paths, args.consumer_dir)
            if plan["actions"]:
                print("Recheck after the build: planned updates may change the canonical DLLs.")
            if not warnings:
                print("No stale DLL copies found in the scanned roots.")
            print("Dry run: no build trees, install files, or mmap files changed.")
            return 1 if warnings else 0
        if plan["actions"] or plan["status"] != "SATISFIED":
            _check_stopped(paths)
            final = api.execute_build_plan(plan, paths)
            api.print_inspection(final, False)
            # Verify each rebuilt component actually installed its selected revision.
            receipts = installed_receipts(api, paths.install_prefix)
            for action in plan["actions"]:
                name = action["component"]
                if receipts.get(name, {}).get("component", {}).get("source_revision") != plan["revisions"][name]:
                    raise FoundationError(f"{name}: installed Receipt revision does not match selected source")
        finish_runtime(api, paths)
        if report_consumer_dlls(paths, args.consumer_dir):
            print("Foundation updated; consumer DLL compatibility requires attention.", file=sys.stderr)
            return 1
        print("Foundation update complete. No stale DLL copies found in the scanned roots.")
        return 0
    except (OSError, ValueError) as exc:
        raise FoundationError(f"Foundation update failed: {exc}") from exc
