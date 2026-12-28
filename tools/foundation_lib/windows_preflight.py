"""Read-only checks for the x64 Windows build shell, independent of receipts."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from foundation_lib.inspection import load_foundation_requirements
from foundation_lib.plan import dependency_order, load_build_catalog
from foundation_lib.runtime import FoundationError, inspect_foundation_toolchain, repository_root


def cmake_problem(vs_version: str) -> str | None:
    cmake = shutil.which("cmake.exe")
    if not cmake:
        return "Install CMake and make cmake.exe available on PATH."
    try:
        probe = subprocess.run(
            [cmake, "-E", "capabilities"], capture_output=True, timeout=10, check=True
        )
        generators = {g["name"] for g in json.loads(probe.stdout)["generators"]}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        return f"Cannot query {cmake} -E capabilities ({exc}). Check your CMake installation."

    # Ask the installed CMake which VS versions it supports. An explicit generator
    # such as Ninja can also use the MSVC tools from this shell.
    selected = os.environ.get("CMAKE_GENERATOR")
    if selected and selected not in generators:
        return f"{cmake} does not support CMAKE_GENERATOR={selected}. Check cmake --help."
    if vs_version:
        prefix = f"Visual Studio {vs_version.split('.')[0]} "
        if selected and selected.startswith("Visual Studio ") and not selected.startswith(prefix):
            return f"CMAKE_GENERATOR={selected} conflicts with VisualStudioVersion={vs_version}."
        if not selected and not any(name.startswith(prefix) for name in generators):
            return f"Use a CMake release with a {prefix}generator or select a compatible CMAKE_GENERATOR."
    return None


def run_preflight(recipe: Path, prefix: Path, json_output: bool) -> int:
    if platform.system() != "Windows":
        raise FoundationError("windows-preflight requires a Windows host")
    try:
        required = load_foundation_requirements(recipe)
    except (OSError, UnicodeError) as exc:
        raise FoundationError(f"Cannot read Recipe {recipe}: {exc}") from exc
    catalog = load_build_catalog(repository_root() / "catalog" / "foundation-components.json")
    components = dependency_order(list(required), catalog, required)
    toolchain = inspect_foundation_toolchain(
        recipe, prefix, {name: required.get(name, {}) for name in components}
    )

    errors = []
    warnings = []
    zig = bool(toolchain) and toolchain.get("toolchain") == "zig"
    version = os.environ.get("VisualStudioVersion", "")
    if zig:
        missing = [tool for tool in ("cmake", "zig", "ninja") if not shutil.which(tool)]
        if missing:
            errors.append(f"Missing on PATH: {', '.join(missing)}.")
    elif not version or os.environ.get("VSCMD_ARG_TGT_ARCH", "").lower() != "x64":
        errors.append("Open an x64 Developer Command Prompt or run VsDevCmd.bat -arch=x64.")
    for tools, package in (
        (("cl.exe", "link.exe"), "Visual Studio Desktop development with C++"),
        (("rc.exe", "mt.exe"), "Windows SDK"),
    ) if not zig else ():
        missing = [tool for tool in tools if not shutil.which(tool)]
        if missing:
            errors.append(f"Missing on PATH: {', '.join(missing)}. Check {package} in the developer shell.")
    problem = None if zig else cmake_problem(version)
    if problem:
        errors.append(problem)
    if toolchain and toolchain["status"] != "SATISFIED":
        errors.append(f"{toolchain['reason']}. {toolchain['remediation']}")

    # See knowledge/candidates/endpoint-nlohmann-fetch-exhausts-max-path-on-windows.yaml.
    # The fallback checkout of nlohmann/json v3.11.3 has 127-character relative paths.
    if "hakoniwa-pdu-endpoint" in components and not os.environ.get("HAKO_LOCAL_NLOHMANN_JSON_ROOT"):
        source = prefix.parent / "build" / "hakoniwa-pdu-endpoint" / "_deps" / "nlohmann_json-src"
        if len(str(source)) + 1 + 127 >= 260:
            warnings.append(
                f"If Endpoint fetches nlohmann/json under {source}, Git may exceed MAX_PATH. "
                "Consider a shorter HAKONIWA_WORK_DIR."
            )

    if json_output:
        print(json.dumps({"errors": errors, "warnings": warnings, "toolchain": toolchain}))
    else:
        for error in errors:
            print(f"[ERROR] {error}")
        for warning in warnings:
            print(f"[WARNING] {warning}")
        if not errors:
            print("[OK] Windows x64 build shell checks passed.")
    return 1 if errors else 0
