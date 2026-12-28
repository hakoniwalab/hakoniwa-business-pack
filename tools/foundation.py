#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import platform
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path


TOOLS_DIR = Path(__file__).absolute().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from workspace_guard import warn_if_workspace_invalid


from foundation_lib.runtime import (
    FOUNDATION_PYTHON_IMPLEMENTATION,
    FOUNDATION_PYTHON_VERSION,
    VCPKG_COMPONENTS,
    ZIG_TOOLCHAIN_FILE,
    FoundationError,
    WorkspacePaths,
    configure_foundation_toolchain,
    configure_foundation_zig,
    ensure_foundation_python,
    foundation_python_executable,
    foundation_toolchain_path,
    inspect_foundation_toolchain,
    load_foundation_toolchain,
    load_foundation_toolchain_file,
    prepare_workspace,
    print_paths,
    probe_python,
    repository_root,
    resolve_workspace,
    validate_foundation_python_probe,
    validate_recipe_id,
)
from foundation_lib.python_bootstrap import install_workspace_python_bootstrap

from foundation_lib.inspection import (
    ARTIFACT_PROBES,
    RECEIPT_REQUIRED_FIELDS,
    _core_python_compatibility_reason,
    _host_contract,
    evaluate_component,
    inspect_core_runtime_config,
    inspect_foundation_impl,
    inspect_foundation_python,
    load_foundation_requirements,
    load_receipt,
    remove_stale_hakopy_artifacts,
)


def inspect_foundation(
    recipe: Path,
    prefix: Path,
    validate_core_config: bool = False,
    *,
    requirements_override: dict[str, dict] | None = None,
) -> dict:
    return inspect_foundation_impl(
        recipe,
        prefix,
        validate_core_config,
        inspect_foundation_python_callback=inspect_foundation_python,
        inspect_foundation_toolchain_callback=inspect_foundation_toolchain,
        requirements_override=requirements_override,
    )


from foundation_lib.plan import (
    create_build_plan_impl,
    dependency_order,
    load_build_catalog,
)


def create_build_plan(
    recipe: Path,
    prefix: Path,
    components: dict[str, dict],
    business_pack_root: Path,
    force: set[str] | None = None,
    *,
    requirements_override: dict[str, dict] | None = None,
) -> dict:
    plan = create_build_plan_impl(
        recipe,
        prefix,
        components,
        business_pack_root,
        force,
        load_foundation_requirements=(
            load_foundation_requirements if requirements_override is None
            else lambda _recipe: requirements_override
        ),
        inspect_foundation=(
            inspect_foundation if requirements_override is None
            else lambda recipe, prefix: inspect_foundation(
                recipe, prefix, requirements_override=requirements_override
            )
        ),
        load_receipt=load_receipt,
        evaluate_component=evaluate_component,
    )
    # Both standalone build and update enter here. Generated requirements
    # can lack Recipe metadata, in which case configure supplies the inputs.
    # Resolved inputs equal the sibling defaults unless an override is set.
    if re.search(
        r"^(?:recipe_local_requirements_schema_version|extends)\s*:",
        recipe.read_text(encoding="utf-8"), re.MULTILINE,
    ):
        guide = runpy.run_path(str(TOOLS_DIR / "recipe.py"))
        try:
            data = guide["load_recipe"](recipe)
            plan["local_sources"] = guide["manifest_local_sources"](recipe, data)
        except guide["RecipeGuideError"] as exc:
            raise FoundationError(str(exc)) from exc
    return plan


from foundation_lib.build import (
    component_commands,
    normalize_core_config_for_windows,
    write_component_manifest,
)


def _run_component_command(
    component: str, operation: str, command: list[str], source: Path
) -> subprocess.CompletedProcess:
    """Optionally stream per-operation timings, including failed commands."""
    report = os.environ.get("HAKO_FOUNDATION_TIMING_REPORT")
    if not report:
        return subprocess.run(command, cwd=source, check=False)

    started = time.monotonic()
    status = "error"
    try:
        result = subprocess.run(command, cwd=source, check=False)
        status = str(result.returncode)
        return result
    finally:
        elapsed = time.monotonic() - started
        try:
            with Path(report).open("a", encoding="utf-8") as stream:
                stream.write(f"| {component} | {operation} | {elapsed:.2f} | {status} |\n")
        except OSError as exc:
            print(f"Warning: cannot write Foundation timings: {exc}", file=sys.stderr)


def execute_build_plan(plan: dict, paths: WorkspacePaths) -> dict:
    if plan["blocked"]:
        raise FoundationError(
            "Foundation plan is blocked by UNKNOWN components: "
            + ", ".join(plan["blocked"])
        )
    # A Windows component may otherwise find an ambient vcpkg installation
    # during its own build.  Require the Foundation-owned selection first so
    # the manifest, receipt, and downstream consumers share one provenance.
    requirements = plan.get("requirements", {})
    toolchain = inspect_foundation_toolchain(
        Path(plan["recipe"]), paths.install_prefix, requirements
    )
    if toolchain is not None and toolchain["status"] != "SATISFIED":
        raise FoundationError(
            "Windows Foundation toolchain must be registered before build: "
            f"{toolchain['reason']}. {toolchain['remediation']}"
        )
    validate_build_plan_sources(plan)
    python, python_contract = ensure_foundation_python(
        paths, Path(plan["recipe"])
    )
    install_workspace_python_bootstrap(
        paths.business_pack_root,
        paths.foundation_python,
    )
    print(
        "Foundation Python: "
        f"{python_contract['version']} ({python}) "
        f"SOABI={python_contract['soabi']}"
    )
    prepare_workspace(paths)
    for action in plan["actions"]:
        source = Path(action["source"])
        if plan.get("update"):
            from foundation_lib.update import clean_build_tree

            clean_build_tree(paths, action["component"])
        commands = component_commands(
            action["component"],
            source,
            action["operations"],
            paths,
            action.get("requirements"),
            action.get("local_sources", plan.get("local_sources")),
        )
        for operation, command in zip(action["operations"], commands, strict=True):
            if Path(command[0]) != python:
                raise FoundationError(
                    f"{action['component']}: component command does not use "
                    f"Foundation Python: {command[0]}"
                )
            print(f"> {subprocess.list2cmdline(command)}", flush=True)
            result = _run_component_command(action["component"], operation, command, source)
            if result.returncode != 0:
                message = (
                    f"{action['component']} command failed "
                    f"with exit code {result.returncode}"
                )
                toolchain_path = foundation_toolchain_path(paths)
                if platform.system() == "Windows" and not toolchain_path.is_file():
                    message += (
                        f". Foundation toolchain config for install prefix "
                        f"{paths.install_prefix} was not found at {toolchain_path}. "
                        "If this component needs vcpkg, configure this prefix with: "
                        f"python tools/foundation.py toolchain --recipe-id "
                        f"{Path(plan['recipe']).stem} --install-dir "
                        f"{paths.install_prefix} --vcpkg-root <vcpkg-root>"
                    )
                raise FoundationError(message)
            if action["component"] == "hakoniwa-pdu-endpoint" and command[-1] == "configure":
                # The owner build reuses this cache. Set PIC explicitly so a
                # static Endpoint can also be linked into a shared consumer.
                configure_pic = [
                    "cmake", "-S", str(source),
                    "-B", str(paths.foundation_build / action["component"]),
                    "-DCMAKE_POSITION_INDEPENDENT_CODE:BOOL=ON",
                ]
                print(f"> {subprocess.list2cmdline(configure_pic)}", flush=True)
                if _run_component_command(
                    action["component"], "configure PIC", configure_pic, source
                ).returncode:
                    raise FoundationError("hakoniwa-pdu-endpoint PIC configuration failed")
            if action["component"] == "hakoniwa-core-pro":
                normalize_core_config_for_windows(
                    paths.foundation_config / "cpp_core_config.json",
                    paths.foundation_mmap,
                )
                if len(command) > 2 and command[2] == "install":
                    core_receipt = load_receipt(
                        paths.install_prefix
                        / "share/hakoniwa/receipts/hakoniwa-core-pro.yaml"
                    )
                    remove_stale_hakopy_artifacts(
                        paths.install_prefix,
                        core_receipt.get("python", {}).get("artifact"),
                    )
    inspection_options = (
        {"requirements_override": plan["requirements"]}
        if plan.get("update") else {}
    )
    final = inspect_foundation(
        Path(plan["recipe"]), paths.install_prefix, validate_core_config=True,
        **inspection_options,
    )
    if final["status"] != "SATISFIED":
        raise FoundationError(
            f"Foundation remains {final['status']} after build/install"
        )
    return final


def validate_build_plan_sources(plan: dict) -> None:
    invalid: list[str] = []
    for action in plan["actions"]:
        source = Path(action["source"])
        if not source.is_dir():
            invalid.append(
                f"{action['component']}: source directory is missing: {source}"
            )
            continue
        pin = action.get("requirements", {}).get("source", {}).get("revision")
        if pin:
            from foundation_lib.update import has_tracked_changes, source_revision

            actual = source_revision(source)
            if actual != pin:
                invalid.append(f"{action['component']}: expected {pin}, found {actual} in {source}")
            elif has_tracked_changes(source):
                invalid.append(f"{action['component']}: tracked changes in pinned source: {source}")
        hako = source / "tools" / "hako.py"
        if not hako.is_file():
            invalid.append(
                f"{action['component']}: component tool is missing: {hako}"
            )
    if not invalid:
        return
    recipe = Path(plan["recipe"])
    details = "\n".join(f"  - {message}" for message in invalid)
    raise FoundationError(
        "Foundation source is missing or invalid:\n"
        f"{details}\n\n"
        "Materialize the selected Recipe first:\n"
        f"  python tools/recipe.py configure --recipe {recipe}"
    )


def print_build_plan(plan: dict, json_output: bool) -> None:
    if json_output:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    print(f"Foundation plan: {plan['status']}")
    print(f"Dependency order: {' -> '.join(plan['dependency_order'])}")
    if plan["blocked"]:
        print(f"Blocked by UNKNOWN: {', '.join(plan['blocked'])}")
    if not plan["actions"]:
        if plan["status"] == "NEEDS_BUILD":
            print("Actions: initialize or validate Foundation Python 3.12 or later")
        else:
            print("Actions: none (installed Foundation is reusable)")
        return
    print("Actions:")
    for action in plan["actions"]:
        operations = " -> ".join(action["operations"])
        print(
            f"  - {action['component']}: {action['reason']} "
            f"({operations})"
        )


def print_inspection(result: dict, json_output: bool) -> None:
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"Foundation: {result['status']}")
    toolchain = result.get("toolchain")
    if isinstance(toolchain, dict):
        detail = (
            (
                f"zig boost_include_dir={toolchain.get('boost_include_dir')} "
                if toolchain.get("toolchain") == "zig"
                else f"vcpkg_root={toolchain.get('vcpkg_root')} "
            )
            + f"path={toolchain.get('path')}"
            if toolchain.get("status") == "SATISFIED"
            else f"{toolchain.get('reason')} path={toolchain.get('path')}"
        )
        print(f"[{toolchain.get('status')}] Foundation toolchain: {detail}")
        print(f"  - required by: {', '.join(toolchain.get('required_by', []))}")
        if toolchain.get("remediation"):
            print(f"  - remediation: {toolchain['remediation']}")
    runtime_python = result.get("runtime", {}).get("python")
    if isinstance(runtime_python, dict):
        detail = (
            f"{runtime_python.get('version')} "
            f"SOABI={runtime_python.get('soabi')} "
            f"executable={runtime_python.get('executable')}"
            if runtime_python.get("status") == "SATISFIED"
            else (
                f"{runtime_python.get('reason')} "
                f"executable={runtime_python.get('executable')}"
            )
        )
        print(f"[{runtime_python.get('status')}] Foundation Python: {detail}")
    core_config = result.get("runtime", {}).get("core_config")
    if isinstance(core_config, dict):
        detail = (
            f"path={core_config.get('path')} mmap={core_config.get('core_mmap_path')}"
            if core_config.get("status") == "SATISFIED"
            else f"{core_config.get('reason')} path={core_config.get('path')}"
        )
        print(f"[{core_config.get('status')}] Core runtime config: {detail}")
    for component in result["components"]:
        print(f"[{component['status']}] {component['component']}")
        for reason in component["reasons"]:
            print(
                f"  - {reason['field']}: required={reason['required']!r}, "
                f"installed={reason['installed']!r}"
            )
        for warning in component.get("warnings", []):
            print(
                f"  - WARNING {warning['field']}: "
                f"expected={warning['required']!r}, "
                f"visible={warning['installed']!r}"
            )


from foundation_lib.cli import build_parser, run as run_cli


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv, sys.modules[__name__])


if __name__ == "__main__":
    raise SystemExit(main())
