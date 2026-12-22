#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

TOOLS_DIR = Path(__file__).absolute().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from recipe_portal import (
    PortalCommand,
    PortalEnvironment,
    PortalExecutionContext,
    PortalLink,
    write_recipe_portal,
)
from workspace_guard import warn_if_workspace_invalid
import mujoco_sdk
from foundation_lib.inspection import validate_foundation_execution_contract
from foundation_lib.plan import foundation_source, foundation_source_root
from foundation_lib.runtime import FoundationError


class RecipeGuideError(RuntimeError):
    pass


LOCAL_REQUIREMENTS_SCHEMA_VERSION = 1
# Version 2 adds, per dependency, a build through the component's tools/hako.py
# and artifacts checked after that install (docs/recipe-local-component-build-ja.md).
LOCAL_REQUIREMENTS_SCHEMA_VERSIONS = {1, 2}
LOCAL_REQUIREMENT_OPTIONAL_FIELDS_V2 = {"build", "enabled_if_env"}
LOCAL_ARTIFACT_OPTIONAL_FIELDS_V2 = {"phase"}
LOCAL_ARTIFACT_PHASES = {"source", "installed"}
LOCAL_BUILD_REQUIRED_FIELDS = {"contract"}
LOCAL_BUILD_OPTIONAL_FIELDS = {"config", "recipe_config", "operations", "requires_installed"}
LOCAL_BUILD_CONTRACTS = {"hako_cli"}
LOCAL_BUILD_OPERATIONS = ("configure", "build", "install")
RECIPE_RECEIPT_DIR = Path("share/hakoniwa/recipe-receipts")
LOCAL_REQUIREMENT_FIELDS = {"root", "source", "required_artifacts"}
LOCAL_ROOT_FIELDS = {"default_path", "override_env", "relative_to"}
LOCAL_SOURCE_FIELDS = {"type", "url", "revision", "submodules"}
LOCAL_ARTIFACT_FIELDS = {"path", "kind"}
LOCAL_ARTIFACT_KINDS = {"file", "directory", "executable"}
RECIPE_RUNTIME_SCHEMA_VERSION = 1
RECIPE_RUNTIME_FIELDS = {"environment", "launcher"}
RECIPE_LAUNCHER_FIELDS = {"template", "output", "mode"}
RECIPE_LAUNCHER_MODES = {"immediate", "activate-only", "serve"}
SECRET_ENV_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY")
RUNTIME_PLACEHOLDER = re.compile(r"\$\{([^{}]+)\}")
GIT_FULL_SHA1_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")


def root() -> Path:
    return Path(__file__).absolute().parents[1]


def load_foundation_module():
    script = Path(__file__).with_name("foundation.py")
    spec = importlib.util.spec_from_file_location(
        "business_pack_foundation_recipe_guide", script
    )
    if spec is None or spec.loader is None:
        raise RecipeGuideError(f"cannot load Foundation helper: {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_workspace_module():
    script = Path(__file__).with_name("workspace.py")
    spec = importlib.util.spec_from_file_location(
        "business_pack_workspace_recipe_runtime", script
    )
    if spec is None or spec.loader is None:
        raise RecipeGuideError(f"cannot load Workspace helper: {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_recipe(path: Path) -> dict:
    recipe = path.expanduser().absolute()
    exporter = root() / "recipes" / "tools" / "export_recipe_json.rb"
    result = subprocess.run(
        ["ruby", str(exporter), str(recipe)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RecipeGuideError(
            result.stderr.strip() or f"failed to load Recipe: {recipe}"
        )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RecipeGuideError(f"invalid Recipe exporter output: {exc}") from exc
    if not isinstance(data, dict):
        raise RecipeGuideError("Recipe root must be a mapping")
    recipe_id = data.get("id")
    if not isinstance(recipe_id, str) or not recipe_id:
        raise RecipeGuideError("Recipe id is missing")
    if recipe.stem != recipe_id:
        raise RecipeGuideError("Recipe file name must match its id")
    return data


def extended_recipe(recipe_path: Path) -> Path | None:
    """The base of a Recipe that `extends` another (recipes/README.md), else None."""
    recipe = recipe_path.expanduser().resolve()
    try:
        text = recipe.read_text(encoding="utf-8")
    except OSError:
        return None
    if not re.search(r"^extends\s*:", text, re.MULTILINE):
        return None
    base = load_recipe(recipe).get("extends")
    return Path(base) if isinstance(base, str) else None


def recipe_section_file(recipe_path: Path, section: str) -> Path:
    """The file that writes a top-level section: the Recipe, or the base it extends.

    For readers that take a section from the file text (foundation_requirements)."""
    base = extended_recipe(recipe_path)
    if base is None:
        return recipe_path
    text = recipe_path.expanduser().resolve().read_text(encoding="utf-8")
    if re.search(rf"^{re.escape(section)}\s*:", text, re.MULTILINE):
        return recipe_path
    return base


def recipe_repository_root(recipe_path: Path) -> Path:
    # Repository-relative paths of an extending Recipe come from its base.
    base = extended_recipe(recipe_path)
    if base is not None:
        return recipe_repository_root(base)
    recipe = recipe_path.expanduser().resolve()
    start = recipe.parent
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists() or (
            candidate / ".hakoniwa-repository-root"
        ).is_file():
            return candidate.resolve()

    # Portable packages deliberately omit Git metadata.  Recipes distributed
    # with this tool still live below this checked-in package's recipes/ tree,
    # so the tool location is the authoritative repository root in that form.
    package_root = root().resolve()
    if recipe.is_relative_to(package_root / "recipes"):
        return package_root
    raise RecipeGuideError(
        f"Recipe repository root was not found from: {recipe_path}"
    )


def _required_string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RecipeGuideError(f"{path} must be a non-empty string")
    return value.strip()


def _exact_fields(value: object, expected: set[str], path: str) -> dict:
    if not isinstance(value, dict):
        raise RecipeGuideError(f"{path} must be a mapping")
    actual = set(value)
    missing = sorted(expected - actual)
    unknown = sorted(actual - expected)
    if missing:
        raise RecipeGuideError(f"{path} missing fields: {', '.join(missing)}")
    if unknown:
        raise RecipeGuideError(f"{path} has unknown fields: {', '.join(unknown)}")
    return value


def validate_local_requirements(data: dict) -> dict[str, dict]:
    requirements = data.get("recipe_local_requirements")
    if requirements is None:
        return {}
    schema_version = data.get("recipe_local_requirements_schema_version")
    # Existing Recipes used this field as human-readable provenance.  Only the
    # explicitly versioned form is an executable dependency contract.
    if schema_version is None:
        return {}
    if schema_version not in LOCAL_REQUIREMENTS_SCHEMA_VERSIONS:
        raise RecipeGuideError(
            "recipe_local_requirements_schema_version must be 1 or 2 when "
            "recipe_local_requirements is declared"
        )
    if not isinstance(requirements, dict) or not requirements:
        raise RecipeGuideError("recipe_local_requirements must be a non-empty mapping")

    result: dict[str, dict] = {}
    for dependency_id, raw in requirements.items():
        dependency_path = f"recipe_local_requirements.{dependency_id}"
        _required_string(dependency_id, "recipe_local_requirements dependency id")
        if schema_version == 2:
            requirement = _fields(
                raw,
                LOCAL_REQUIREMENT_FIELDS,
                LOCAL_REQUIREMENT_OPTIONAL_FIELDS_V2,
                dependency_path,
            )
        else:
            requirement = _exact_fields(raw, LOCAL_REQUIREMENT_FIELDS, dependency_path)
        if "enabled_if_env" in requirement:
            _env_name(requirement["enabled_if_env"], f"{dependency_path}.enabled_if_env")
        root_spec = _exact_fields(
            requirement["root"], LOCAL_ROOT_FIELDS, f"{dependency_path}.root"
        )
        default_path = _required_string(
            root_spec["default_path"], f"{dependency_path}.root.default_path"
        )
        override_env = _required_string(
            root_spec["override_env"], f"{dependency_path}.root.override_env"
        )
        if not override_env.replace("_", "A").isalnum() or not override_env[0].isalpha():
            raise RecipeGuideError(
                f"{dependency_path}.root.override_env must be an environment variable name"
            )
        if root_spec["relative_to"] != "recipe_repository":
            raise RecipeGuideError(
                f"{dependency_path}.root.relative_to must be recipe_repository"
            )

        source = requirement["source"]
        if not isinstance(source, dict):
            raise RecipeGuideError(f"{dependency_path}.source must be a mapping")
        unknown_source = sorted(set(source) - LOCAL_SOURCE_FIELDS)
        if unknown_source:
            raise RecipeGuideError(
                f"{dependency_path}.source has unknown fields: {', '.join(unknown_source)}"
            )
        source_type = _required_string(
            source.get("type"), f"{dependency_path}.source.type"
        )
        if source_type not in {"local", "git"}:
            raise RecipeGuideError(
                f"{dependency_path}.source.type must be local or git"
            )
        if source_type == "git":
            _required_string(source.get("url"), f"{dependency_path}.source.url")
        elif set(source) != {"type"}:
            raise RecipeGuideError(
                f"{dependency_path}.source type local must contain only type"
            )
        if "revision" in source:
            _required_string(source["revision"], f"{dependency_path}.source.revision")
        if "submodules" in source:
            submodules = source["submodules"]
            if not isinstance(submodules, list) or any(
                not isinstance(item, str) or not item or item.startswith("-")
                or Path(item).is_absolute() or ".." in Path(item).parts
                or item in {".", "./"}
                for item in submodules
            ):
                raise RecipeGuideError(
                    f"{dependency_path}.source.submodules must list dependency-relative paths"
                )

        artifacts = requirement["required_artifacts"]
        if not isinstance(artifacts, list) or not artifacts:
            raise RecipeGuideError(
                f"{dependency_path}.required_artifacts must be a non-empty list"
            )
        for index, artifact_raw in enumerate(artifacts):
            artifact_path = f"{dependency_path}.required_artifacts[{index}]"
            if schema_version == 2:
                artifact = _fields(
                    artifact_raw,
                    LOCAL_ARTIFACT_FIELDS,
                    LOCAL_ARTIFACT_OPTIONAL_FIELDS_V2,
                    artifact_path,
                )
                phase = artifact.get("phase", "source")
                if phase not in LOCAL_ARTIFACT_PHASES:
                    raise RecipeGuideError(
                        f"{artifact_path}.phase must be source or installed"
                    )
                if phase == "installed" and "build" not in requirement:
                    raise RecipeGuideError(
                        f"{artifact_path}.phase installed needs "
                        f"{dependency_path}.build"
                    )
            else:
                artifact = _exact_fields(
                    artifact_raw, LOCAL_ARTIFACT_FIELDS, artifact_path
                )
            relative = Path(_required_string(artifact["path"], f"{artifact_path}.path"))
            if relative.is_absolute() or ".." in relative.parts:
                raise RecipeGuideError(
                    f"{artifact_path}.path must stay under the dependency root"
                )
            if artifact["kind"] not in LOCAL_ARTIFACT_KINDS:
                raise RecipeGuideError(
                    f"{artifact_path}.kind must be file, directory, or executable"
                )
        if "build" in requirement:
            build = requirement["build"]
            _validate_local_build(build, f"{dependency_path}.build")
            for prerequisite in build.get("requires_installed", []):
                previous = result.get(prerequisite, {})
                if "build" not in previous or (
                    "enabled_if_env" in previous
                    and previous["enabled_if_env"] != requirement.get("enabled_if_env")
                ):
                    raise RecipeGuideError(
                        f"{dependency_path}.build.requires_installed needs an earlier enabled build: {prerequisite}"
                    )
        result[dependency_id] = requirement
    return result


def _fields(value: object, required: set[str], optional: set[str], path: str) -> dict:
    if not isinstance(value, dict):
        raise RecipeGuideError(f"{path} must be a mapping")
    actual = set(value)
    missing = sorted(required - actual)
    unknown = sorted(actual - required - optional)
    if missing:
        raise RecipeGuideError(f"{path} missing fields: {', '.join(missing)}")
    if unknown:
        raise RecipeGuideError(f"{path} has unknown fields: {', '.join(unknown)}")
    return value


def _env_name(value: object, label: str) -> str:
    name = _required_string(value, label)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise RecipeGuideError(f"{label} must be an environment variable name")
    return name


def _disabled_dependency(requirement: dict, environ=None) -> str | None:
    name = requirement.get("enabled_if_env")
    environ = os.environ if environ is None else environ
    return name if name and not environ.get(name, "").strip() else None


def _validate_local_build(raw: object, path: str) -> None:
    build = _fields(raw, LOCAL_BUILD_REQUIRED_FIELDS, LOCAL_BUILD_OPTIONAL_FIELDS, path)
    if build["contract"] not in LOCAL_BUILD_CONTRACTS:
        raise RecipeGuideError(f"{path}.contract must be hako_cli")
    if "config" in build:
        config = Path(_required_string(build["config"], f"{path}.config"))
        if config.is_absolute() or ".." in config.parts:
            raise RecipeGuideError(f"{path}.config must stay under the dependency root")
    if "recipe_config" in build:
        config = Path(_required_string(build["recipe_config"], f"{path}.recipe_config"))
        if config.is_absolute() or ".." in config.parts:
            raise RecipeGuideError(f"{path}.recipe_config must stay under the Recipe repository")
        if "config" in build:
            raise RecipeGuideError(f"{path} must choose either config or recipe_config")
    operations = build.get("operations", list(LOCAL_BUILD_OPERATIONS))
    if (
        not isinstance(operations, list)
        or not operations
        or any(item not in LOCAL_BUILD_OPERATIONS for item in operations)
        or len(set(operations)) != len(operations)
        or "build" not in operations
        or "install" not in operations
    ):
        raise RecipeGuideError(
            f"{path}.operations must list build and install, and may add "
            "configure (each once)"
        )
    if "requires_installed" in build:
        prerequisites = build["requires_installed"]
        if (
            "configure" not in operations
            or not isinstance(prerequisites, list)
            or not prerequisites
            or any(not isinstance(item, str) or not item for item in prerequisites)
            or len(prerequisites) != len(set(prerequisites))
        ):
            raise RecipeGuideError(
                f"{path}.requires_installed must list earlier build dependencies and needs configure"
            )


def local_build_operations(requirement: dict) -> list[str]:
    """Operations of a version 2 build, in lifecycle order; [] without a build."""
    build = requirement.get("build")
    if build is None:
        return []
    declared = build.get("operations", list(LOCAL_BUILD_OPERATIONS))
    return [operation for operation in LOCAL_BUILD_OPERATIONS if operation in declared]


def local_artifacts(requirement: dict, phase: str) -> list[dict]:
    """Artifacts of one phase: source (under the dependency root) or installed."""
    return [
        artifact
        for artifact in requirement["required_artifacts"]
        if artifact.get("phase", "source") == phase
    ]


def recipe_install_prefix(paths) -> Path:
    """Install prefix of Recipe dependency builds, under the Recipe workspace."""
    return paths.recipe_root / "install"


def recipe_dependency_build_dir(paths, dependency_id: str) -> Path:
    return paths.recipe_root / "build" / dependency_id


def resolve_local_requirement_root(
    recipe_path: Path,
    requirement: dict,
    environ: dict[str, str] | None = None,
) -> tuple[Path, bool]:
    environ = os.environ if environ is None else environ
    root_spec = requirement["root"]
    override = environ.get(root_spec["override_env"], "").strip()
    selected = Path(override).expanduser() if override else Path(root_spec["default_path"])
    if not selected.is_absolute():
        selected = recipe_repository_root(recipe_path) / selected
    return selected.resolve(), bool(override)


def native_platform_context() -> dict[str, str]:
    if sys.platform == "darwin":
        prefix = "mac"
    elif sys.platform.startswith("linux"):
        prefix = "linux"
    elif sys.platform == "win32":
        prefix = "win"
    else:
        raise RecipeGuideError(f"unsupported native Recipe platform: {sys.platform}")
    return {
        "NATIVE_BIN_PREFIX": prefix,
        "NATIVE_EXECUTABLE_SUFFIX": ".exe" if sys.platform == "win32" else "",
        "NATIVE_SHARED_LIBRARY_SUFFIX": {"mac": ".dylib", "linux": ".so", "win": ".dll"}[prefix],
    }


def validate_recipe_runtime(data: dict) -> dict:
    runtime = data.get("recipe_runtime")
    if runtime is None:
        return {}
    if data.get("recipe_runtime_schema_version") != RECIPE_RUNTIME_SCHEMA_VERSION:
        raise RecipeGuideError(
            "recipe_runtime_schema_version must be 1 when recipe_runtime is declared"
        )
    runtime = _fields(runtime, RECIPE_RUNTIME_FIELDS, {"workflow"}, "recipe_runtime")
    _validate_runtime_environment(runtime["environment"], "recipe_runtime.environment")
    workflow = _fields(
        runtime.get("workflow", {}), set(),
        {"prepare_launch", "session_environment"},
        "recipe_runtime.workflow",
    )
    if "prepare_launch" in workflow:
        argv = workflow["prepare_launch"]
        if not isinstance(argv, list) or not argv:
            raise RecipeGuideError("recipe_runtime.workflow.prepare_launch must be a non-empty argv list")
        for value in argv:
            _required_string(value, "recipe_runtime.workflow.prepare_launch argument")
    if "session_environment" in workflow:
        if "prepare_launch" not in workflow:
            raise RecipeGuideError("recipe_runtime.workflow.session_environment needs prepare_launch")
        _validate_runtime_environment(
            workflow["session_environment"], "recipe_runtime.workflow.session_environment"
        )

    launcher = _fields(
        runtime["launcher"], RECIPE_LAUNCHER_FIELDS,
        {"enabled_if_env", "prepend_path", "prepend_lib_path"}, "recipe_runtime.launcher",
    )
    if "enabled_if_env" in launcher:
        _env_name(launcher["enabled_if_env"], "recipe_runtime.launcher.enabled_if_env")
    for field in ("prepend_path", "prepend_lib_path"):
        if field in launcher:
            _required_string(launcher[field], f"recipe_runtime.launcher.{field}")
    for field in ("template", "output"):
        value = Path(_required_string(launcher[field], f"recipe_runtime.launcher.{field}"))
        if value.is_absolute() or ".." in value.parts:
            raise RecipeGuideError(
                f"recipe_runtime.launcher.{field} must be a safe relative path"
            )
    if launcher["mode"] not in RECIPE_LAUNCHER_MODES:
        raise RecipeGuideError(
            "recipe_runtime.launcher.mode must be immediate, activate-only, or serve"
        )
    return runtime


def _validate_runtime_environment(environment: object, label: str) -> None:
    if not isinstance(environment, dict) or not environment:
        raise RecipeGuideError(f"{label} must be a non-empty mapping")
    for name, value in environment.items():
        _required_string(name, f"{label} variable name")
        if not name.replace("_", "A").isalnum() or not name[0].isalpha():
            raise RecipeGuideError(f"{label} has invalid variable name: {name}")
        if any(marker in name.upper() for marker in SECRET_ENV_MARKERS):
            raise RecipeGuideError(f"{label} must not persist secret-like variable: {name}")
        _required_string(value, f"{label}.{name}")


def manifest_local_sources(recipe_path: Path, data: dict) -> dict[str, str]:
    return {
        requirement["root"]["override_env"]: str(resolve_local_requirement_root(recipe_path, requirement)[0])
        for requirement in validate_local_requirements(data).values()
        if not _disabled_dependency(requirement)
    }


def runtime_foundation_sources(data: dict) -> dict[str, str]:
    runtime = data.get("recipe_runtime") or {}
    names = set(re.findall(r"\$\{FOUNDATION_SOURCE:([^}]+)\}", json.dumps(runtime)))
    if not names:
        return {}
    catalog = load_foundation_module().load_build_catalog(root() / "catalog/foundation-components.json")
    for name in names:
        if name not in catalog or name not in (data.get("foundation_requirements") or {}):
            raise RecipeGuideError(f"undeclared runtime Foundation source: {name}")
    return {name: catalog[name]["source"] for name in sorted(names)}


def _runtime_context(recipe_path: Path, data: dict) -> tuple[dict[str, str], object]:
    foundation = load_foundation_module()
    paths = foundation.resolve_workspace(root(), data["id"])
    context = {
        "RECIPE_REPOSITORY": str(recipe_repository_root(recipe_path)),
        "RECIPE_WORKSPACE": str(paths.recipe_root),
        "WORK_DIR": str(paths.work_root),
        "FOUNDATION_ROOT": str(paths.foundation_root),
        "FOUNDATION_INSTALL": str(paths.install_prefix),
        "RECIPE_INSTALL": str(recipe_install_prefix(paths)),
        "FOUNDATION_PYTHON": str(
            foundation.foundation_python_executable(paths.foundation_python)
        ),
    }
    for name, directory in runtime_foundation_sources(data).items():
        context[f"FOUNDATION_SOURCE:{name}"] = str(foundation_source(root(), directory))
    context.update(native_platform_context())
    for dependency_id, requirement in validate_local_requirements(data).items():
        dependency_root, _ = resolve_local_requirement_root(recipe_path, requirement)
        context[f"DEPENDENCY:{dependency_id}"] = str(dependency_root)
    return context, paths


def _expand_runtime_value(value: str, context: dict[str, str], label: str) -> str:
    unresolved: list[str] = []

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in context:
            unresolved.append(key)
            return match.group(0)
        return context[key]

    expanded = RUNTIME_PLACEHOLDER.sub(replace, value)
    if unresolved:
        raise RecipeGuideError(
            f"{label} has unknown placeholders: {', '.join(sorted(set(unresolved)))}"
        )
    return expanded


def resolve_recipe_environment(recipe_path: Path, data: dict) -> tuple[dict[str, str], object]:
    runtime = validate_recipe_runtime(data)
    context, paths = _runtime_context(recipe_path, data)
    if not runtime:
        return {}, paths
    resolved = {
        name: _expand_runtime_value(
            value, context, f"recipe_runtime.environment.{name}"
        )
        for name, value in runtime["environment"].items()
    }
    return resolved, paths


def _session_environment(runtime: dict, directory: Path) -> dict[str, str]:
    variables = runtime.get("workflow", {}).get("session_environment", {})
    context = {"RECIPE_SESSION": str(directory)}
    return {
        name: _expand_runtime_value(value, context, f"Recipe session environment {name}")
        for name, value in variables.items()
    }


def _prepare_launch(recipe_path: Path, data: dict, workflow: dict, session: Path, env: dict) -> None:
    context, _ = _runtime_context(recipe_path, data)
    context["RECIPE_SESSION"] = str(session)
    command = [
        _expand_runtime_value(value, context, "Recipe launch preparation")
        for value in workflow["prepare_launch"]
    ]
    print(">", subprocess.list2cmdline(command), flush=True)
    completed = subprocess.run(
        command, cwd=recipe_repository_root(recipe_path), env=env, check=False
    )
    if completed.returncode:
        raise RecipeGuideError(f"Recipe launch preparation failed: exit={completed.returncode}")


def _atomic_write_text(path: Path, content: str, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    if executable:
        temporary.chmod(temporary.stat().st_mode | 0o111)
    temporary.replace(path)


def _render_recipe_activate(recipe_id: str, variables: dict[str, str]) -> str:
    managed = ("HAKONIWA_RECIPE_ACTIVE", "HAKONIWA_RECIPE_ID", *variables)
    lines = [
        "# Generated by tools/recipe.py configure. Source this file; do not execute it.",
        'if [ "${HAKONIWA_WORKSPACE_ACTIVE-}" != "1" ]; then',
        '  echo "Enter the Hakoniwa Workspace before activating a Recipe." >&2',
        "  return 1 2>/dev/null || exit 1",
        "fi",
        'if [ -n "${HAKONIWA_RECIPE_ACTIVE-}" ]; then',
        '  echo "A Hakoniwa Recipe environment is already active." >&2',
        "  return 1 2>/dev/null || exit 1",
        "fi",
        "",
    ]
    for name in managed:
        lines.extend(
            [
                f"_HAKONIWA_RECIPE_OLD_{name}_SET=${{{name}+x}}",
                f"_HAKONIWA_RECIPE_OLD_{name}=${{{name}-}}",
            ]
        )
    lines.append("deactivate_hakoniwa_recipe() {")
    for name in managed:
        lines.extend(
            [
                f'  if [ "${{_HAKONIWA_RECIPE_OLD_{name}_SET-}}" = x ]; then',
                f'    export {name}="${{_HAKONIWA_RECIPE_OLD_{name}}}"',
                "  else",
                f"    unset {name}",
                "  fi",
                f"  unset _HAKONIWA_RECIPE_OLD_{name}_SET _HAKONIWA_RECIPE_OLD_{name}",
            ]
        )
    lines.extend(
        [
            "  unset -f deactivate_hakoniwa_recipe 2>/dev/null || true",
            "}",
            f"export HAKONIWA_RECIPE_ACTIVE={shlex.quote(recipe_id)}",
            f"export HAKONIWA_RECIPE_ID={shlex.quote(recipe_id)}",
        ]
    )
    lines.extend(
        f"export {name}={shlex.quote(value)}" for name, value in variables.items()
    )
    lines.extend(
        [
            f'echo "Activated Hakoniwa Recipe: {recipe_id}"',
            'echo "Run deactivate_hakoniwa_recipe to restore the previous Recipe environment."',
            "",
        ]
    )
    return "\n".join(lines)


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _render_recipe_activate_powershell(recipe_id: str, variables: dict[str, str]) -> str:
    managed = ("HAKONIWA_RECIPE_ACTIVE", "HAKONIWA_RECIPE_ID", *variables)
    lines = [
        "# Generated by tools/recipe.py configure. Dot-source this file.",
        "if ($env:HAKONIWA_WORKSPACE_ACTIVE -ne '1') { throw 'Enter the Hakoniwa Workspace before activating a Recipe.' }",
        "if ($env:HAKONIWA_RECIPE_ACTIVE) { throw 'A Hakoniwa Recipe environment is already active.' }",
        "$global:HAKONIWA_RECIPE_SAVED_ENV = @{}",
    ]
    for name in managed:
        lines.append(
            f"$global:HAKONIWA_RECIPE_SAVED_ENV[{_ps_quote(name)}] = "
            f"[Environment]::GetEnvironmentVariable({_ps_quote(name)}, 'Process')"
        )
    lines.extend(
        [
            "function global:Exit-HakoniwaRecipe {",
            "  foreach ($entry in $global:HAKONIWA_RECIPE_SAVED_ENV.GetEnumerator()) {",
            "    if ($null -eq $entry.Value) { Remove-Item (\"Env:\\{0}\" -f $entry.Key) -ErrorAction SilentlyContinue }",
            "    else { [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'Process') }",
            "  }",
            "  Remove-Variable HAKONIWA_RECIPE_SAVED_ENV -Scope Global -ErrorAction SilentlyContinue",
            "  Remove-Item Function:\\Exit-HakoniwaRecipe -ErrorAction SilentlyContinue",
            "}",
            f"$env:HAKONIWA_RECIPE_ACTIVE = {_ps_quote(recipe_id)}",
            f"$env:HAKONIWA_RECIPE_ID = {_ps_quote(recipe_id)}",
        ]
    )
    lines.extend(f"$env:{name} = {_ps_quote(value)}" for name, value in variables.items())
    lines.extend(
        [
            f"Write-Host {_ps_quote('Activated Hakoniwa Recipe: ' + recipe_id)}",
            "Write-Host 'Run Exit-HakoniwaRecipe to restore the previous Recipe environment.'",
            "",
        ]
    )
    return "\n".join(lines)


def materialize_recipe_runtime(recipe_path: Path, data: dict) -> dict | None:
    runtime = validate_recipe_runtime(data)
    if not runtime:
        return None
    variables, paths = resolve_recipe_environment(recipe_path, data)
    environment_path = paths.recipe_root / "environment.json"
    activate_path = paths.recipe_root / "activate"
    activate_powershell_path = paths.recipe_root / "Activate.ps1"
    launcher = runtime["launcher"]
    template_path = recipe_repository_root(recipe_path) / launcher["template"]
    if not template_path.is_file():
        raise RecipeGuideError(f"Recipe Launcher template not found: {template_path}")
    launcher_path = paths.recipe_root / launcher["output"]
    payload = {
        "schema_version": RECIPE_RUNTIME_SCHEMA_VERSION,
        "recipe_id": data["id"],
        "variables": variables,
        "launcher": {"path": str(launcher_path), "mode": launcher["mode"]},
    }
    _atomic_write_text(
        environment_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    )
    _atomic_write_text(
        activate_path,
        _render_recipe_activate(data["id"], variables),
        executable=True,
    )
    _atomic_write_text(
        activate_powershell_path,
        _render_recipe_activate_powershell(data["id"], variables),
    )
    _atomic_write_text(launcher_path, template_path.read_text(encoding="utf-8"))
    return payload


def _artifact_satisfied(target: Path, kind: str) -> bool:
    if kind == "file":
        return target.is_file()
    if kind == "directory":
        return target.is_dir()
    return target.is_file() and os.access(target, os.X_OK)


def inspect_local_requirements(
    recipe_path: Path,
    data: dict,
    environ: dict[str, str] | None = None,
    *,
    check_installed: bool = True,
) -> list[dict]:
    requirements = validate_local_requirements(data)
    platform_context = native_platform_context()
    results: list[dict] = []
    install_prefix: Path | None = None
    if any(
        local_build_operations(item) and not _disabled_dependency(item, environ)
        for item in requirements.values()
    ):
        paths = load_foundation_module().resolve_workspace(root(), data["id"])
        install_prefix = recipe_install_prefix(paths)
    for dependency_id, requirement in requirements.items():
        dependency_root, overridden = resolve_local_requirement_root(
            recipe_path, requirement, environ
        )
        if name := _disabled_dependency(requirement, environ):
            results.append({
                "dependency": dependency_id, "status": "UNAVAILABLE",
                "root": str(dependency_root), "missing": [],
                "notes": [f"set {name} to enable this dependency"],
            })
            continue
        missing: list[str] = []
        warning: str | None = None
        notes: list[str] = []
        if not dependency_root.is_dir():
            missing.append("dependency root")
        else:
            source_artifacts = local_artifacts(requirement, "source")
            if local_build_operations(requirement):
                source_artifacts = source_artifacts + [
                    {"path": "tools/hako.py", "kind": "file"}
                ]
            for artifact in source_artifacts:
                artifact_path = _expand_runtime_value(
                    artifact["path"],
                    platform_context,
                    f"recipe_local_requirements.{dependency_id}.required_artifacts.path",
                )
                target = dependency_root / artifact_path
                kind = artifact["kind"]
                if not _artifact_satisfied(target, kind):
                    missing.append(f"{kind}:{artifact_path}")
            source = requirement["source"]
            revision = source.get("revision")
            if (
                source["type"] == "git"
                and isinstance(revision, str)
                and GIT_FULL_SHA1_PATTERN.fullmatch(revision)
            ):
                resolved_revision = _checkout_revision(dependency_root)
                if resolved_revision is None:
                    missing.append("git checkout")
                elif resolved_revision.lower() != revision.lower():
                    missing.append(
                        f"revision:{resolved_revision} != {revision}"
                    )
            elif source["type"] == "git" and isinstance(revision, str):
                warning = _checkout_ref_mismatch(dependency_root, revision)
        if local_build_operations(requirement) and install_prefix is not None:
            if not check_installed:
                notes.append(
                    "installed artifacts are checked after recipe.py build and install"
                )
            else:
                for artifact in local_artifacts(requirement, "installed"):
                    artifact_path = _expand_runtime_value(
                        artifact["path"],
                        platform_context,
                        f"recipe_local_requirements.{dependency_id}.required_artifacts.path",
                    )
                    if not _artifact_satisfied(install_prefix / artifact_path, artifact["kind"]):
                        missing.append(f"installed {artifact['kind']}:{artifact_path}")
                receipt = read_dependency_receipt(install_prefix, dependency_id)
                if receipt is None:
                    missing.append("install receipt (run recipe.py build and install)")
                elif dependency_root.is_dir():
                    current = _checkout_revision(dependency_root)
                    if current is not None and receipt.get("revision") not in {None, current}:
                        warning = (
                            f"installed from {receipt.get('revision')}, the checkout is "
                            f"now {current}; run recipe.py build and install again"
                        )
        results.append(
            {
                "dependency": dependency_id,
                "status": "SATISFIED" if not missing else "MISSING",
                "root": str(dependency_root),
                "overridden": overridden,
                "override_env": requirement["root"]["override_env"],
                "missing": missing,
                "warning": warning,
                "notes": notes,
            }
        )
    return results


def print_local_inspection(results: list[dict]) -> None:
    for result in results:
        print(
            f"[{result['status']}] Recipe dependency {result['dependency']}: "
            f"{result['root']}"
        )
        for missing in result["missing"]:
            print(f"  - missing {missing}")
        if result.get("warning"):
            print(f"  - WARNING: {result['warning']}")
        for note in result.get("notes", []):
            print(f"  - {note}")
        if result["status"] == "MISSING":
            print(f"  - override with {result['override_env']}")


def recipe_python_requirements(recipe_path: Path, data: dict) -> Path | None:
    runtime_dependencies = data.get("runtime_dependencies")
    if not isinstance(runtime_dependencies, dict):
        return None
    python = runtime_dependencies.get("python")
    if not isinstance(python, dict):
        return None
    value = python.get("requirements")
    if value is None:
        return None
    path = Path(_required_string(value, "runtime_dependencies.python.requirements"))
    if path.is_absolute():
        raise RecipeGuideError(
            "runtime_dependencies.python.requirements must be relative to the Recipe repository"
        )
    resolved = (recipe_repository_root(recipe_path) / path).resolve()
    repository = recipe_repository_root(recipe_path)
    if repository not in resolved.parents:
        raise RecipeGuideError(
            "runtime_dependencies.python.requirements must stay inside the Recipe repository"
        )
    return resolved


def recipe_mujoco(recipe_path: Path, data: dict) -> tuple[Path, tuple[str, ...]] | None:
    """runtime_dependencies.mujoco: the version file and the purposes of the shared MuJoCo."""
    mujoco = (data.get("runtime_dependencies") or {}).get("mujoco")
    if mujoco is None:
        return None
    if not isinstance(mujoco, dict):
        raise RecipeGuideError("runtime_dependencies.mujoco must be a mapping")
    path = Path(_required_string(mujoco.get("version_file"), "runtime_dependencies.mujoco.version_file"))
    # On Windows "/x" has a root but is not absolute.
    if path.root or path.is_absolute():
        raise RecipeGuideError(
            "runtime_dependencies.mujoco.version_file must be relative to the Recipe repository"
        )
    purposes = mujoco.get("purposes", ["physics"])
    if not isinstance(purposes, list) or not purposes or set(purposes) - set(mujoco_sdk.PURPOSES):
        raise RecipeGuideError(
            "runtime_dependencies.mujoco.purposes must be a list of " + ", ".join(mujoco_sdk.PURPOSES)
        )
    return (recipe_repository_root(recipe_path) / path).resolve(), tuple(purposes)


def _clone_repository(
    url: str, target: Path, *,
    revision: str | None = None, submodules: list[str] | None = None,
) -> None:
    if target.exists():
        raise RecipeGuideError(f"refusing to overwrite clone target: {target}")

    def run_git(command: list[str], operation: str) -> None:
        print(">", subprocess.list2cmdline(command), flush=True)
        completed = subprocess.run(command, cwd=target.parent, check=False)
        if completed.returncode:
            raise RecipeGuideError(
                f"git {operation} failed with exit code {completed.returncode}: {target}"
            )

    # Keep the existing clone behavior for unpinned and named revisions so
    # branches/tags retain their current semantics. A full commit SHA cannot be
    # passed to `git clone --branch`, so materialize it explicitly and then
    # resolve submodules from that exact detached commit.
    if revision and GIT_FULL_SHA1_PATTERN.fullmatch(revision):
        run_git(["git", "clone", "--no-checkout", url, str(target)], "clone")
        run_git(
            ["git", "-C", str(target), "checkout", "--detach", revision],
            "checkout",
        )
        if submodules != []:
            run_git(_git_submodule_command(target, submodules), "submodule update")
        return

    # Recipe dependencies are runtime source trees, not shallow file bundles.
    # Their declared artifacts may live in nested submodules, so every managed
    # clone materializes the complete pinned repository graph by default.
    command = ["git", "clone"]
    if submodules is None:
        command.append("--recurse-submodules")
    if revision:
        command.extend(["--branch", revision, "--single-branch"])
    command.extend([url, str(target)])
    run_git(command, "clone")
    if submodules:
        run_git(_git_submodule_command(target, submodules), "submodule update")


def _git_submodule_command(target: Path, submodules: list[str] | None) -> list[str]:
    command = ["git", "-C", str(target), "submodule", "update", "--init", "--recursive"]
    if submodules:
        command.extend(["--", *submodules])
    return command


def _checkout_revision(target: Path) -> str | None:
    if not (target / ".git").exists():
        return None
    completed = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    revision = completed.stdout.strip()
    return revision if completed.returncode == 0 and revision else None


def _checkout_ref_mismatch(target: Path, revision: str) -> str | None:
    """Describe an existing checkout that is not on the branch or tag a Recipe names.

    Only full commit SHAs are enforced; for a branch or tag name the existing
    checkout is reused, so report when it sits somewhere else instead of
    silently accepting it. Returns None when the checkout matches or when git
    cannot tell.
    """
    head = _checkout_revision(target)
    if head is None:
        return None
    branch = subprocess.run(
        ["git", "-C", str(target), "symbolic-ref", "--quiet", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if branch == revision:
        return None
    named = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if named and named.lower() == head.lower():
        return None
    location = f"branch {branch}" if branch else "a detached HEAD"
    return f"checkout is on {location} ({head[:12]}), not the requested {revision}"


def _git_worktree_is_dirty(target: Path) -> bool:
    completed = subprocess.run(
        [
            "git",
            "-C",
            str(target),
            "status",
            "--porcelain",
            "--untracked-files=normal",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode:
        raise RecipeGuideError(
            f"git status failed with exit code {completed.returncode}: {target}"
        )
    return bool(completed.stdout.strip())


def _git_revision_available(target: Path, revision: str) -> bool:
    completed = subprocess.run(
        ["git", "-C", str(target), "cat-file", "-e", f"{revision}^{{commit}}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.returncode == 0


def _checkout_existing_pinned_revision(
    target: Path, revision: str, *, submodules: list[str] | None = None
) -> None:
    current = _checkout_revision(target)
    if current is None:
        raise RecipeGuideError(f"existing source is not a git checkout: {target}")
    if current.lower() == revision.lower():
        return
    if _git_worktree_is_dirty(target):
        raise RecipeGuideError(
            "refusing to change a dirty git checkout for pinned Recipe source: "
            f"{target} (current={current}, requested={revision})"
        )

    def run_git(command: list[str], operation: str) -> None:
        print(">", subprocess.list2cmdline(command), flush=True)
        completed = subprocess.run(command, cwd=target.parent, check=False)
        if completed.returncode:
            raise RecipeGuideError(
                f"git {operation} failed with exit code {completed.returncode}: {target}"
            )

    if not _git_revision_available(target, revision):
        run_git(
            [
                "git",
                "-C",
                str(target),
                "fetch",
                "--recurse-submodules=no",
                "origin",
                revision,
            ],
            "fetch",
        )
    run_git(
        ["git", "-C", str(target), "checkout", "--detach", revision],
        "checkout",
    )
    if submodules != []:
        run_git(_git_submodule_command(target, submodules), "submodule update")
    resolved = _checkout_revision(target)
    if resolved is None or resolved.lower() != revision.lower():
        raise RecipeGuideError(
            f"git checkout did not reach requested revision: {target}; "
            f"requested={revision}, resolved={resolved or 'unknown'}"
        )


def _missing_source_artifacts(source: dict) -> list[str]:
    target = Path(source["target"])
    if not target.is_dir():
        return ["directory:."]
    missing: list[str] = []
    for artifact in source["required_artifacts"]:
        path = target / artifact["path"]
        kind = artifact["kind"]
        satisfied = (
            path.is_file()
            if kind == "file"
            else path.is_dir()
            if kind == "directory"
            else path.is_file() and os.access(path, os.X_OK)
        )
        if not satisfied:
            missing.append(f"{kind}:{artifact['path']}")
    return missing


def _resolve_source_requirement(
    *,
    source_id: str,
    kind: str,
    target: Path,
    source_type: str,
    repository: str | None,
    revision: str | None,
    required_artifacts: list[dict],
    clone_boundary: Path,
    overridden: bool = False,
    override_env: str | None = None,
) -> dict:
    target = target.expanduser().resolve()
    if source_type == "git" and (
        not isinstance(repository, str) or not repository.strip()
    ):
        raise RecipeGuideError(
            f"{kind} source {source_id} has no repository URL: {target}"
        )
    if revision is not None and (
        not isinstance(revision, str) or not revision.strip()
    ):
        raise RecipeGuideError(
            f"{kind} source {source_id} has an invalid revision"
        )

    resolved_revision = (
        _checkout_revision(target)
        if target.exists() and source_type == "git"
        else None
    )
    if target.exists():
        action = "reuse"
        if (
            source_type == "git"
            and revision is not None
            and GIT_FULL_SHA1_PATTERN.fullmatch(revision)
        ):
            if resolved_revision is None:
                raise RecipeGuideError(
                    f"existing {kind} source is not a git checkout: "
                    f"{source_id} target={target}"
                )
            if resolved_revision.lower() != revision.lower():
                if overridden:
                    raise RecipeGuideError(
                        f"overridden {kind} source revision does not match Recipe pin: "
                        f"{source_id} target={target}; requested={revision}, "
                        f"resolved={resolved_revision}. Update the overridden checkout "
                        "explicitly before continuing."
                    )
                if _git_worktree_is_dirty(target):
                    raise RecipeGuideError(
                        "refusing to change a dirty git checkout for pinned Recipe source: "
                        f"{source_id} target={target}; requested={revision}, "
                        f"resolved={resolved_revision}"
                    )
                action = "checkout"
    elif source_type != "git":
        action = "provide-local"
    elif overridden:
        action = "provide-overridden-path"
    else:
        if target.parent != clone_boundary.expanduser().resolve():
            raise RecipeGuideError(
                f"automatic {kind} source is outside the declared sibling "
                f"boundary: target={target}, boundary={clone_boundary}"
            )
        action = "clone"

    result = {
        "id": source_id,
        "kind": kind,
        "action": action,
        "target": str(target),
        "repository": repository,
        "revision": revision,
        "required_artifacts": required_artifacts,
        "override_env": override_env,
        "provenance": {
            "mode": (
                "existing-checkout"
                if action in {"reuse", "checkout"}
                else action
            ),
            "requested_revision": revision,
            "resolved_revision": (
                resolved_revision if action in {"reuse", "checkout"} else None
            ),
            "reproducibility": (
                "pinned"
                if revision and GIT_FULL_SHA1_PATTERN.fullmatch(revision)
                else "local"
                if source_type == "local"
                else "unpinned"
            ),
        },
    }
    if (
        action == "reuse"
        and source_type == "git"
        and revision is not None
        and not GIT_FULL_SHA1_PATTERN.fullmatch(revision)
    ):
        warning = _checkout_ref_mismatch(target, revision)
        if warning is not None:
            result["warning"] = warning
    if action == "reuse":
        missing = _missing_source_artifacts(result)
        if missing:
            raise RecipeGuideError(
                f"existing {kind} source is invalid: {source_id} target={target}; "
                f"missing={', '.join(missing)}"
            )
    return result


def materialize_sources(sources: list[dict]) -> None:
    unresolved = [
        source
        for source in sources
        if source["action"] not in {"clone", "reuse", "checkout"}
    ]
    if unresolved:
        details = ", ".join(
            f"{source['kind']}:{source['id']} ({source['action']})"
            for source in unresolved
        )
        raise RecipeGuideError(
            "Recipe has source dependencies that cannot be materialized "
            f"automatically: {details}"
        )

    for source in sources:
        submodule_options = {"submodules": source["submodules"]} if "submodules" in source else {}
        if source["action"] == "clone":
            _clone_repository(
                source["repository"],
                Path(source["target"]),
                revision=source.get("revision"),
                **submodule_options,
            )
        elif source["action"] == "checkout":
            revision = source.get("revision")
            if not isinstance(revision, str) or not GIT_FULL_SHA1_PATTERN.fullmatch(revision):
                raise RecipeGuideError(
                    f"checkout action requires a full commit SHA: {source['id']}"
                )
            _checkout_existing_pinned_revision(
                Path(source["target"]), revision, **submodule_options
            )

    for source in sources:
        missing = _missing_source_artifacts(source)
        if missing:
            raise RecipeGuideError(
                f"materialized {source['kind']} source is invalid: "
                f"{source['id']} target={source['target']}; "
                f"missing={', '.join(missing)}"
            )


def _foundation_requirements_input(
    recipe_path: Path,
    data: dict,
    generated_path: Path | None = None,
) -> Path | None:
    contract = data.get("foundation_contract")
    if (
        isinstance(contract, dict)
        and contract.get("mode") == "required"
        and not isinstance(data.get("foundation_requirements"), dict)
    ):
        raise RecipeGuideError(
            "foundation_contract.mode is required but foundation_requirements is "
            "missing; declare the components, or {} for a Foundation-Python-only Recipe"
        )
    if data.get("foundation_requirements") == {}:
        try:
            validate_foundation_execution_contract(
                recipe_path,
                data,
                repository_root=recipe_repository_root(recipe_path),
            )
        except FoundationError as exc:
            raise RecipeGuideError(str(exc)) from exc
    if generated_path is not None:
        return generated_path.expanduser().resolve()
    if isinstance(data.get("foundation_requirements"), dict):
        return recipe_section_file(recipe_path, "foundation_requirements")
    return None


def pinned_sources(recipe_path: Path, data: dict, generated: Path | None):
    foundation = load_foundation_module()
    path = _foundation_requirements_input(recipe_path, data, generated)
    if path:
        catalog = root() / "catalog" / "foundation-components.json"
        components = foundation.load_build_catalog(catalog)
        requirements = foundation.load_foundation_requirements(path)
        for name in foundation.dependency_order(list(requirements), components, requirements):
            component = components[name]
            pin = requirements.get(name, {}).get("source", {}).get("revision")
            default = component.get("revision") or ""
            if re.fullmatch(r"[a-fA-F0-9]{40}", default):
                if pin and pin.lower() != default.lower():
                    raise RecipeGuideError(f"{name}: Recipe and catalog pins conflict")
                yield "catalog", name, component.get("repository"), default, catalog, f"components.{name}.revision"
            if pin:
                yield "foundation", name, component.get("repository"), pin, path, f"foundation_requirements.{name}.source.revision"

    for name, requirement in validate_local_requirements(data).items():
        source = requirement["source"]
        pin = source.get("revision", "")
        if source["type"] == "git" and re.fullmatch(r"[a-fA-F0-9]{40}", pin):
            path = recipe_section_file(recipe_path, "recipe_local_requirements")
            yield "local", name, source["url"], pin, path, f"recipe_local_requirements.{name}.source.revision"


def branch_head(url: str, ref: str) -> tuple[str, str | None]:
    try:
        result = subprocess.run(
            ["git", "ls-remote", "--exit-code", "--heads", "--", url, ref],
            capture_output=True, text=True, timeout=30,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return "lookup_failed", None
    if result.returncode == 2:
        return "missing_ref", None
    sha, _, found = result.stdout.rstrip("\n").partition("\t")
    if result.returncode or found != ref or not re.fullmatch(r"[a-f0-9]{40}", sha):
        return "lookup_failed", None
    return "ok", sha


def update_revision(path: Path, selection: list[str], write: bool) -> int:
    """Edit one directly owned Foundation pin without serializing the YAML."""
    name, expected, new = selection
    if not all(re.fullmatch("[0-9a-fA-F]{40}", s) for s in (expected, new)):
        raise RecipeGuideError("expected and replacement revisions must be full Git SHAs")
    expected, new = expected.lower(), new.lower()
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise RecipeGuideError("expected a regular, unlinked Recipe file")
    path = path.resolve()
    original = path.read_bytes()
    data = load_recipe(path)
    if "extends" in data:
        raise RecipeGuideError("edit the declaring standalone Recipe directly")
    matches = [pin for pin in pinned_sources(path, data, None)
               if pin[0] in ("foundation", "catalog") and pin[1] == name]
    if len(matches) != 1 or matches[0][0] != "foundation" or matches[0][4] != path:
        raise RecipeGuideError(f"{name}: expected one Recipe-owned Foundation pin")
    _, _, _, current, _, field = matches[0]
    if current != expected:
        raise RecipeGuideError(f"{field}: expected {expected}, found {current}")
    if new == current:
        print(f"{field}: unchanged")
        return 0

    # Never guess which literal to replace, including comments and local pins.
    if original.lower().count(current.encode()) != 1:
        raise RecipeGuideError(f"{field}: missing or ambiguous SHA literal")
    candidate = re.sub(current.encode(), new.encode(), original, flags=re.IGNORECASE)
    data["foundation_requirements"][name]["source"]["revision"] = new
    with tempfile.TemporaryDirectory(dir=path.parent if write else None) as directory:
        staged = Path(directory) / path.name
        staged.write_bytes(candidate)
        if load_recipe(staged) != data:
            raise RecipeGuideError(f"{field}: edit did not change exactly the selected field")
        # Reuse Foundation validation, including catalog and dependency checks.
        list(pinned_sources(staged, data, None))
        if write:
            shutil.copymode(path, staged)
            if path.is_symlink() or path.read_bytes() != original:
                raise RecipeGuideError("Recipe changed during validation")
            staged.replace(path)
    print(f"{'updated' if write else 'preview'} {field}: {current} -> {new}")
    return 0


def outdated(recipe_path: Path, data: dict, generated: Path | None, tracks: list[str]) -> int:
    pins = list(pinned_sources(recipe_path, data, generated))
    keys = {f"{kind}/{name}" for kind, name, *_ in pins}
    refs = {}
    for track in tracks:
        key, _, branch = track.partition("=")
        ref = f"refs/heads/{branch}"
        if key not in keys or key in refs or not branch or subprocess.run(
            ["git", "check-ref-format", ref], capture_output=True
        ).returncode:
            raise RecipeGuideError(f"invalid or duplicate tracking selection: {track}")
        refs[key] = ref

    rows = []
    failed = False
    for kind, name, url, pin, path, field in pins:
        ref = refs.get(f"{kind}/{name}")
        candidate = None
        status = "unknown_tracking"
        # Do not expose embedded credentials or let Git execute remote helpers.
        if not url or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?/[a-zA-Z0-9._/-]+", url):
            url = None
            status = "unsupported_url"
        elif ref:
            status, candidate = branch_head(url, ref)
            if candidate:
                status = "unchanged" if candidate == pin.lower() else "update_available"
        failed |= bool(ref and not candidate)
        rows.append(dict(kind=kind, component=name, url=url, ref=ref,
                         pin_file=str(path), pin_field=field, current_sha=pin.lower(),
                         candidate_sha=candidate, status=status))
    print(json.dumps({"schema_version": 1, "pins": rows}, indent=2))
    return int(failed)


def create_recipe_plan(
    recipe_path: Path,
    data: dict,
    foundation_requirements_path: Path | None = None,
) -> dict:
    foundation = load_foundation_module()
    business_root = root()
    paths = foundation.resolve_workspace(business_root, data["id"])
    foundation_plan = None
    sources: list[dict] = []
    recipe_repo = recipe_repository_root(recipe_path)
    clone_boundary = recipe_repo.parent
    foundation_input = _foundation_requirements_input(
        recipe_path, data, foundation_requirements_path
    )
    if foundation_input is not None:
        catalog_path = business_root / "catalog" / "foundation-components.json"
        components = foundation.load_build_catalog(catalog_path)
        foundation_plan = foundation.create_build_plan(
            foundation_input,
            paths.install_prefix,
            components,
            business_root,
        )
        # A satisfied binary Receipt does not provide source assets consumed at runtime.
        source_actions = list(foundation_plan["actions"])
        runtime_sources = runtime_foundation_sources(data) if foundation_source_root() else {}
        for name, directory in runtime_sources.items():
            if not any(action["component"] == name for action in source_actions):
                source_actions.append({
                    "component": name,
                    "source": str(foundation_source(business_root, directory)),
                    "requirements": foundation.load_foundation_requirements(foundation_input).get(name, {}),
                })
        for action in source_actions:
            source = Path(action["source"])
            component = action["component"]
            repository_url = components[component].get("repository")
            sources.append(
                _resolve_source_requirement(
                    source_id=component,
                    kind="foundation",
                    target=source,
                    source_type="git",
                    repository=repository_url,
                    revision=action.get("requirements", {}).get("source", {}).get(
                        "revision", components[component].get("revision")
                    ),
                    required_artifacts=[
                        {"path": "tools/hako.py", "kind": "file"}
                    ],
                    clone_boundary=foundation_source_root() or business_root.parent,
                )
            )

    requirements = validate_local_requirements(data)
    platform_context = native_platform_context() if requirements else {}
    builds: list[dict] = []
    unavailable = []
    for dependency_id, requirement in requirements.items():
        if name := _disabled_dependency(requirement):
            unavailable.append(f"{dependency_id}: set {name} to enable this dependency")
            continue
        target, overridden = resolve_local_requirement_root(recipe_path, requirement)
        source = requirement["source"]
        source_artifacts = local_artifacts(requirement, "source")
        operations = local_build_operations(requirement)
        if operations:
            # The plan asks only for what the source has; the build makes the rest.
            source_artifacts = source_artifacts + [
                {"path": "tools/hako.py", "kind": "file"}
            ]
            builds.append(
                {
                    "id": dependency_id,
                    "root": str(target),
                    "contract": requirement["build"]["contract"],
                    "config": (
                        str(_recipe_config_source(recipe_path, requirement["build"]))
                        if "recipe_config" in requirement["build"]
                        else requirement["build"].get("config")
                    ),
                    "operations": operations,
                    **(
                        {"requires_installed": requirement["build"]["requires_installed"]}
                        if "requires_installed" in requirement["build"] else {}
                    ),
                    "build_dir": str(recipe_dependency_build_dir(paths, dependency_id)),
                    "install_prefix": str(recipe_install_prefix(paths)),
                }
            )
        artifacts = [
            {
                "path": _expand_runtime_value(
                    artifact["path"],
                    platform_context,
                    f"recipe_local_requirements.{dependency_id}.required_artifacts.path",
                ),
                "kind": artifact["kind"],
            }
            for artifact in source_artifacts
        ]
        sources.append(
            _resolve_source_requirement(
                source_id=dependency_id,
                kind="recipe",
                target=target,
                source_type=source["type"],
                repository=source.get("url"),
                revision=source.get("revision"),
                required_artifacts=artifacts,
                clone_boundary=clone_boundary,
                overridden=overridden,
                override_env=requirement["root"]["override_env"],
            )
        )
        if "submodules" in source:
            sources[-1]["submodules"] = source["submodules"]

    python_requirements = recipe_python_requirements(recipe_path, data)
    runtime = validate_recipe_runtime(data)
    return {
        "foundation": foundation_plan,
        "foundation_requirements": (
            str(foundation_input) if foundation_input is not None else None
        ),
        "sources": sources,
        "builds": builds,
        **({"unavailable": unavailable} if unavailable else {}),
        "python_requirements": str(python_requirements) if python_requirements else None,
        "runtime": (
            {
                "action": "materialize",
                "environment": f"work/recipes/{data['id']}/environment.json",
                "launcher": f"work/recipes/{data['id']}/{runtime['launcher']['output']}",
                **({"workflow": runtime["workflow"]} if "workflow" in runtime else {}),
                **({"unavailable": message} if (message := _launcher_unavailable(runtime["launcher"])) else {}),
            }
            if runtime
            else None
        ),
    }


def print_recipe_plan(plan: dict) -> None:
    print("Recipe plan:")
    for item in plan.get("unavailable", []):
        print(f"  - Recipe dependency unavailable: {item}")
    for source in plan["sources"]:
        label = (
            f"Foundation {source['id']}"
            if source["kind"] == "foundation"
            else f"Recipe dependency {source['id']}"
        )
        if source["action"] == "clone":
            revision = source["revision"] or "unpinned"
            print(
                f"  - clone {label}: {source['repository']} -> "
                f"{source['target']} (revision={revision})"
            )
        elif source["action"] == "checkout":
            resolved = source["provenance"]["resolved_revision"] or "unknown"
            requested = source["revision"] or "unknown"
            print(
                f"  - checkout {label}: {source['target']} "
                f"(resolved={resolved} -> requested={requested})"
            )
        elif source["action"] == "reuse":
            resolved = source["provenance"]["resolved_revision"] or "unknown"
            requested = source["revision"] or "unpinned"
            print(
                f"  - reuse {label}: {source['target']} "
                f"(requested={requested}, resolved={resolved})"
            )
            if source.get("warning"):
                print(f"    WARNING: {source['warning']}")
        else:
            print(
                f"  - {source['action']} for {label}: {source['target']} "
                f"(override={source['override_env']})"
            )
        if "submodules" in source and source["action"] in {"clone", "checkout"}:
            selection = ", ".join(source["submodules"]) or "none"
            print(f"    submodules: {selection}")
    foundation_plan = plan["foundation"]
    if foundation_plan is not None:
        print(f"  - Foundation status: {foundation_plan['status']}")
        for action in foundation_plan["actions"]:
            print(
                f"  - Foundation {action['component']}: "
                f"{', '.join(action['operations'])} ({action['reason']})"
            )
    if plan["python_requirements"]:
        print(
            "  - install Recipe Python requirements into Foundation Python: "
            f"{plan['python_requirements']}"
        )
    if plan["runtime"]:
        print(
            "  - materialize Recipe environment and Launcher: "
            f"{plan['runtime']['environment']}, {plan['runtime']['launcher']}"
        )
        workflow = plan["runtime"].get("workflow", {})
        if plan["runtime"].get("unavailable"):
            print(f"  - {plan['runtime']['unavailable']}")
        elif "prepare_launch" in workflow:
            print(f"  - prepare launch: {subprocess.list2cmdline(workflow['prepare_launch'])}")
    for build in plan.get("builds", []):
        config = f" --config {build['config']}" if build["config"] else ""
        prerequisites = build.get("requires_installed", [])
        steps = ", ".join(
            f"configure at recipe.py build after installing {', '.join(prerequisites)}"
            if operation == "configure" and prerequisites
            else f"{operation} at recipe.py {operation}"
            for operation in build["operations"]
        )
        print(
            f"  - build Recipe dependency {build['id']} with tools/hako.py{config} "
            f"({steps}) -> {build['install_prefix']}"
        )
    if (
        not plan["sources"]
        and not plan.get("builds")
        and (foundation_plan is None or not foundation_plan["actions"])
        and not plan["python_requirements"]
        and not plan["runtime"]
    ):
        print("  - no actions")


def configure_recipe(
    recipe_path: Path,
    data: dict,
    foundation_requirements_path: Path | None = None,
) -> int:
    plan = create_recipe_plan(recipe_path, data, foundation_requirements_path)
    print_recipe_plan(plan)
    materialize_sources(plan["sources"])

    foundation = load_foundation_module()
    paths = foundation.resolve_workspace(root(), data["id"])
    foundation_input = _foundation_requirements_input(
        recipe_path, data, foundation_requirements_path
    )
    if foundation_input is not None:
        components = foundation.load_build_catalog(
            root() / "catalog" / "foundation-components.json"
        )
        foundation_plan = foundation.create_build_plan(
            foundation_input,
            paths.install_prefix,
            components,
            root(),
        )
        if foundation_plan["blocked"]:
            raise RecipeGuideError(
                "Foundation plan is blocked: " + ", ".join(foundation_plan["blocked"])
            )
        foundation_plan["local_sources"] = manifest_local_sources(recipe_path, data)
        foundation.execute_build_plan(foundation_plan, paths)

    mujoco = recipe_mujoco(recipe_path, data)
    if mujoco is not None:
        version_file, purposes = mujoco
        try:
            mujoco_sdk.install(mujoco_sdk.read_version(version_file), paths.work_root, purposes)
        except (mujoco_sdk.MujocoSdkError, OSError, subprocess.CalledProcessError) as exc:
            raise RecipeGuideError(f"MuJoCo installation failed: {exc}") from exc

    requirements = recipe_python_requirements(recipe_path, data)
    if requirements is not None:
        if not requirements.is_file():
            raise RecipeGuideError(f"Recipe Python requirements not found: {requirements}")
        python = foundation.foundation_python_executable(paths.foundation_python)
        replaced = mujoco_sdk.python_packages_to_remove(python, requirements)
        if replaced:
            command = [str(python), "-m", "pip", "uninstall", "-y", *replaced]
            print(">", subprocess.list2cmdline(command), flush=True)
            if subprocess.run(command, check=False).returncode:
                raise RecipeGuideError(f"could not remove the previous {', '.join(replaced)}")
        command = [str(python), "-m", "pip", "install", "-r", str(requirements)]
        print(">", subprocess.list2cmdline(command), flush=True)
        completed = subprocess.run(command, cwd=recipe_repository_root(recipe_path), check=False)
        if completed.returncode:
            raise RecipeGuideError(
                f"Recipe Python dependency installation failed: exit={completed.returncode}"
            )
    materialized = materialize_recipe_runtime(recipe_path, data)
    if materialized is not None:
        print(
            "Recipe environment: "
            f"{paths.recipe_root / 'environment.json'}"
        )
        print(f"Recipe Launcher   : {materialized['launcher']['path']}")
    run_dependency_operation(recipe_path, data, "configure")
    return doctor_recipe(
        recipe_path, data, foundation_requirements_path, check_installed=False
    )


def read_dependency_receipt(install_prefix: Path, dependency_id: str) -> dict | None:
    path = install_prefix / RECIPE_RECEIPT_DIR / f"{dependency_id}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _recipe_config_source(recipe_path: Path, build: dict) -> Path:
    repository = recipe_repository_root(recipe_path)
    source = (repository / build["recipe_config"]).resolve()
    if not source.is_relative_to(repository) or not source.is_file():
        raise RecipeGuideError(f"Recipe build manifest must be a file inside the Recipe repository: {source}")
    return source


def _expand_manifest_value(value, context: dict[str, str], label: str):
    if isinstance(value, dict):
        return {key: _expand_manifest_value(item, context, label) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_manifest_value(item, context, label) for item in value]
    if not isinstance(value, str):
        return value

    match = re.fullmatch(r"\$\{ENV:([^}:]+):-(.*)\}", value)
    if match:
        name = _env_name(match[1], label)
        if any(marker in name.upper() for marker in SECRET_ENV_MARKERS):
            raise RecipeGuideError(f"{label} must not persist secret-like variable: {name}")
        return os.environ.get(name, "").strip() or match[2] or None
    return _expand_runtime_value(value, context, label)


def _dependency_config(
    recipe_path: Path, data: dict, build: dict, dependency_root: Path,
    build_dir: Path, operation: str,
) -> Path | None:
    if "config" in build:
        return dependency_root / build["config"]
    if "recipe_config" not in build:
        return None

    source = _recipe_config_source(recipe_path, build)
    if source.suffix != ".json":
        return source

    context, _ = _runtime_context(recipe_path, data)
    try:
        manifest = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecipeGuideError(f"Could not read Recipe build manifest {source}: {exc}") from exc
    resolved = json.dumps(_expand_manifest_value(manifest, context, str(source)), indent=2) + "\n"
    destination = build_dir / source.name
    if operation == "configure":
        _atomic_write_text(destination, resolved)
    elif not destination.is_file() or destination.read_text(encoding="utf-8") != resolved:
        raise RecipeGuideError(
            f"Recipe build manifest is missing or changed: {destination}; run recipe.py configure again"
        )
    return destination


def run_dependency_operation(recipe_path: Path, data: dict, operation: str) -> int:
    """Run each selected hako.py in declaration order with a shared install prefix."""
    requirements = validate_local_requirements(data)
    selected = {
        dependency_id: requirement["build"]
        for dependency_id, requirement in requirements.items()
        if operation in local_build_operations(requirement)
        and not _disabled_dependency(requirement)
        and not (operation == "configure" and requirement["build"].get("requires_installed"))
    }
    if not selected:
        return 0
    foundation = load_foundation_module()
    paths = foundation.resolve_workspace(root(), data["id"])
    python = _foundation_python(foundation, paths)
    if not python.is_file():
        raise RecipeGuideError(
            f"Foundation Python not found: {python}; run recipe.py configure first"
        )
    install_prefix = recipe_install_prefix(paths)
    env = {
        **os.environ,
        "HAKONIWA_RECIPE_ID": data["id"],
        "HAKONIWA_RECIPE_INSTALL": str(install_prefix),
        "HAKONIWA_FOUNDATION_INSTALL": str(paths.install_prefix),
    }

    def run(dependency_id: str, step: str) -> None:
        requirement = requirements[dependency_id]
        build = requirement["build"]
        dependency_root, _ = resolve_local_requirement_root(recipe_path, requirement)
        hako = dependency_root / "tools" / "hako.py"
        if not hako.is_file():
            raise RecipeGuideError(f"{dependency_id}: tools/hako.py not found: {hako}")
        build_dir = recipe_dependency_build_dir(paths, dependency_id)
        build_dir.mkdir(parents=True, exist_ok=True)
        install_prefix.mkdir(parents=True, exist_ok=True)
        config = _dependency_config(recipe_path, data, build, dependency_root, build_dir, step)
        command = [str(python), str(hako), step]
        if config:
            command += ["--config", str(config)]
        command += ["--build-dir", str(build_dir), "--install-dir", str(install_prefix)]
        print(f"> {subprocess.list2cmdline(command)}", flush=True)
        completed = subprocess.run(command, cwd=dependency_root, env=env, check=False)
        if completed.returncode:
            raise RecipeGuideError(
                f"{dependency_id}: hako.py {step} failed: exit={completed.returncode}"
            )
        if step == "install":
            receipt = {
                "dependency": dependency_id,
                "recipe": data["id"],
                "root": str(dependency_root),
                "revision": _checkout_revision(dependency_root),
                "dirty": (
                    _git_worktree_is_dirty(dependency_root)
                    if (dependency_root / ".git").exists()
                    else None
                ),
                "contract": build["contract"],
                "config": build.get("recipe_config", build.get("config")),
                "operations": local_build_operations(requirement),
            }
            _atomic_write_text(
                install_prefix / RECIPE_RECEIPT_DIR / f"{dependency_id}.json",
                json.dumps(receipt, indent=2) + "\n",
            )

    installed = set()
    for dependency_id, build in selected.items():
        if operation == "build" and "requires_installed" in build:
            for prerequisite in build["requires_installed"]:
                if prerequisite not in installed:
                    run(prerequisite, "install")
                    installed.add(prerequisite)
            run(dependency_id, "configure")
        run(dependency_id, operation)
    return 0


def _foundation_python(foundation, paths) -> Path:
    return foundation.foundation_python_executable(paths.foundation_python)


def build_recipe(recipe_path: Path, data: dict) -> int:
    if any(
        item.get("build", {}).get("requires_installed")
        and not _disabled_dependency(item)
        for item in validate_local_requirements(data).values()
    ):
        inputs = inspect_local_requirements(recipe_path, data, check_installed=False)
        if any(item["status"] == "MISSING" for item in inputs):
            print_local_inspection(inputs)
            raise RecipeGuideError("Recipe build inputs are not ready; run configure first")
    return run_dependency_operation(recipe_path, data, "build")


def install_recipe(
    recipe_path: Path,
    data: dict,
    foundation_requirements_path: Path | None = None,
) -> int:
    run_dependency_operation(recipe_path, data, "install")
    return doctor_recipe(recipe_path, data, foundation_requirements_path)


def _launcher_environment(recipe_path: Path, data: dict, variables: dict[str, str]) -> dict[str, str]:
    workspace = load_workspace_module()
    env = workspace.build_environment(workspace.resolve_workspace(root()))
    env.update(variables)
    launcher = data["recipe_runtime"]["launcher"]
    if "prepend_path" in launcher or "prepend_lib_path" in launcher:
        context, _ = _runtime_context(recipe_path, data)
        lib_var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
        for field, name in (("prepend_path", "PATH"), ("prepend_lib_path", lib_var)):
            if field in launcher:
                path = _expand_runtime_value(launcher[field], context, f"Recipe Launcher {field}")
                env[name] = os.pathsep.join(filter(None, (path, env.get(name))))
    env["HAKONIWA_RECIPE_ACTIVE"] = data["id"]
    env["HAKONIWA_RECIPE_ID"] = data["id"]
    return env


def _substitute_launcher_environment(content: str, env: dict[str, str]) -> str:
    pattern = re.compile(r"\$\{([A-Za-z0-9_]+)(?::-?([^}]+))?\}")

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in {"asset", "timestamp"}:
            return match.group(0)
        if name in env:
            # Launcher templates are JSON.  Windows paths contain backslashes,
            # which must be escaped before the substituted document is parsed.
            return json.dumps(env[name])[1:-1]
        default = match.group(2)
        return json.dumps(default)[1:-1] if default is not None else match.group(0)

    return pattern.sub(replace, content)


def _launcher_unavailable(launcher: dict) -> str | None:
    name = launcher.get("enabled_if_env")
    if name and not os.environ.get(name, "").strip():
        demo = Path(launcher["template"]).stem
        return f"Recipe Launcher {demo} unavailable: set {name} to enable this demo"
    return None


def inspect_recipe_runtime(
    recipe_path: Path, data: dict, *,
    check_executables: bool = True, session: Path | None = None,
) -> dict:
    runtime = validate_recipe_runtime(data)
    if not runtime:
        return {"status": "NOT_DECLARED", "reasons": []}
    unavailable = _launcher_unavailable(runtime["launcher"])
    if unavailable:
        return {"status": "UNAVAILABLE", "reasons": [unavailable]}
    variables, paths = resolve_recipe_environment(recipe_path, data)
    workflow = runtime.get("workflow", {})
    preview = paths.recipe_root / "runs" / ".unprepared-session"
    environment_path = paths.recipe_root / "environment.json"
    launcher_path = paths.recipe_root / runtime["launcher"]["output"]
    reasons: list[str] = []
    payload: dict = {}
    if not environment_path.is_file():
        reasons.append(f"environment.json is missing: {environment_path}")
    else:
        try:
            payload = json.loads(environment_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            reasons.append(f"environment.json is invalid: {exc}")
        else:
            if payload.get("schema_version") != RECIPE_RUNTIME_SCHEMA_VERSION:
                reasons.append("environment.json schema_version is incompatible")
            if payload.get("recipe_id") != data["id"]:
                reasons.append("environment.json recipe_id does not match")
            if payload.get("variables") != variables:
                reasons.append("environment.json is stale; rerun configure")
    for activation in (paths.recipe_root / "activate", paths.recipe_root / "Activate.ps1"):
        if not activation.is_file():
            reasons.append(f"Recipe activation is missing: {activation}")
    if not launcher_path.is_file():
        reasons.append(f"Recipe Launcher is missing: {launcher_path}")
    else:
        env = _launcher_environment(recipe_path, data, variables)
        env.update(_session_environment(runtime, session or preview))
        try:
            substituted = _substitute_launcher_environment(
                launcher_path.read_text(encoding="utf-8"), env
            )
            launcher = json.loads(substituted)
        except (OSError, json.JSONDecodeError) as exc:
            reasons.append(f"Recipe Launcher is invalid: {exc}")
        else:
            unresolved = sorted(
                {
                    item
                    for item in re.findall(r"\$\{([A-Z][A-Z0-9_]*)[^}]*\}", substituted)
                }
            )
            if unresolved:
                reasons.append(
                    "Recipe Launcher has unresolved environment variables: "
                    + ", ".join(unresolved)
                )
            if not check_executables:
                return _runtime_inspection(reasons, environment_path, launcher_path)
            defaults = launcher.get("defaults", {})
            default_env = defaults.get("env", {}) if isinstance(defaults, dict) else {}
            prepend = default_env.get("prepend", {}) if isinstance(default_env, dict) else {}
            for key in ("lib_path", "PATH"):
                values = prepend.get(key, []) if isinstance(prepend, dict) else []
                for value in values if isinstance(values, list) else []:
                    target = Path(value)
                    if target.is_absolute() and not target.is_dir():
                        reasons.append(f"Launcher {key} directory is missing: {target}")
            for asset in launcher.get("assets", []):
                if not isinstance(asset, dict):
                    continue
                name = asset.get("name", "unknown")
                cwd = Path(str(asset.get("cwd", defaults.get("cwd", "."))))
                if not cwd.is_absolute():
                    cwd = (launcher_path.parent / cwd).resolve()
                generated_at_launch = (
                    "prepare_launch" in workflow and session is None and cwd.is_relative_to(preview)
                )
                if not cwd.is_dir() and not generated_at_launch:
                    reasons.append(f"Launcher asset {name} cwd is missing: {cwd}")
                command = str(asset.get("command", ""))
                if not command:
                    reasons.append(f"Launcher asset {name} command is missing")
                elif os.path.sep in command:
                    executable = Path(command)
                    if not executable.is_file() or not os.access(executable, os.X_OK):
                        reasons.append(
                            f"Launcher asset {name} command is not executable: {executable}"
                        )
                elif shutil.which(command, path=env.get("PATH")) is None:
                    reasons.append(
                        f"Launcher asset {name} command is not on PATH: {command}"
                    )
    return _runtime_inspection(reasons, environment_path, launcher_path)


def _runtime_inspection(reasons: list[str], environment: Path, launcher: Path) -> dict:
    return {
        "status": "SATISFIED" if not reasons else "MISSING",
        "reasons": reasons,
        "environment": str(environment),
        "launcher": str(launcher),
    }


def _check_launch_ready(inspection: dict) -> None:
    if inspection["status"] != "SATISFIED":
        for reason in inspection["reasons"]:
            print(f"[NG] {reason}", file=sys.stderr)
        raise RecipeGuideError("Recipe runtime is not ready; run configure and any declared build")


def launch_recipe(recipe_path: Path, data: dict, *, replace_process: bool = False) -> int:
    runtime = validate_recipe_runtime(data)
    workflow = runtime.get("workflow", {})
    inspection = inspect_recipe_runtime(recipe_path, data)
    if inspection["status"] == "UNAVAILABLE":
        print(inspection["reasons"][0])
        return 0
    _check_launch_ready(inspection)
    variables, paths = resolve_recipe_environment(recipe_path, data)
    if "prepare_launch" in workflow:
        runs = paths.recipe_root / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        session = Path(tempfile.mkdtemp(prefix="run-", dir=runs))
        variables = {**variables, **_session_environment(runtime, session)}
        env = _launcher_environment(recipe_path, data, variables)
        _prepare_launch(recipe_path, data, workflow, session, env)
        _check_launch_ready(inspect_recipe_runtime(recipe_path, data, session=session))
        print(f"Run directory: {session}", flush=True)
    launcher_path = paths.recipe_root / runtime["launcher"]["output"]
    python = _foundation_python(load_foundation_module(), paths)
    command = [
        str(python),
        "-m",
        "hakoniwa_pdu.apps.launcher.hako_launcher",
        "--mode",
        runtime["launcher"]["mode"],
        str(launcher_path),
    ]
    print(">", subprocess.list2cmdline(command), flush=True)
    cwd = recipe_repository_root(recipe_path)
    env = _launcher_environment(recipe_path, data, variables)
    if replace_process:
        # In the POSIX CLI, the Launcher keeps the foreground PID and receives
        # both terminal Ctrl+C and interrupts addressed to that PID.
        previous = Path.cwd()
        try:
            os.chdir(cwd)
            os.execvpe(command[0], command, env)
        finally:
            os.chdir(previous)
    process = subprocess.Popen(command, cwd=cwd, env=env)
    try:
        return process.wait()
    except KeyboardInterrupt:
        # The foreground child receives the same Ctrl+C and owns the normal
        # Launcher termination path.  Do not obscure its clean shutdown with a
        # wrapper traceback; only terminate if it fails to finish promptly.
        try:
            return process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            return process.wait(timeout=10)


def doctor_recipe(
    recipe_path: Path,
    data: dict,
    foundation_requirements_path: Path | None = None,
    *,
    check_installed: bool = True,
) -> int:
    foundation_status = "SATISFIED"
    foundation_input = _foundation_requirements_input(
        recipe_path, data, foundation_requirements_path
    )
    if foundation_input is not None:
        foundation = load_foundation_module()
        paths = foundation.resolve_workspace(root(), data["id"])
        result = foundation.inspect_foundation(
            foundation_input, paths.install_prefix, validate_core_config=True
        )
        foundation.print_inspection(result, False)
        foundation_status = result["status"]
    else:
        print("Foundation: not declared")
    local_results = inspect_local_requirements(
        recipe_path, data, check_installed=check_installed
    )
    print_local_inspection(local_results)
    local_satisfied = all(item["status"] in {"SATISFIED", "UNAVAILABLE"} for item in local_results)
    runtime = validate_recipe_runtime(data)
    runtime_result = (
        inspect_recipe_runtime(recipe_path, data, check_executables=False)
        if not check_installed and runtime.get("workflow")
        else inspect_recipe_runtime(recipe_path, data)
    )
    if runtime_result["status"] == "UNAVAILABLE":
        print(runtime_result["reasons"][0])
    elif runtime_result["status"] != "NOT_DECLARED":
        print(
            f"[{runtime_result['status']}] Recipe runtime: "
            f"{runtime_result['launcher']}"
        )
        for reason in runtime_result["reasons"]:
            print(f"  - {reason}")
    runtime_satisfied = runtime_result["status"] in {"SATISFIED", "NOT_DECLARED", "UNAVAILABLE"}
    return 0 if foundation_status == "SATISFIED" and local_satisfied and runtime_satisfied else 1


def _text(value: object, fallback: str = "") -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _foundation_state(recipe_path: Path, data: dict) -> tuple[str, str]:
    requirements = data.get("foundation_requirements")
    if not isinstance(requirements, dict):
        return "Foundation not declared", "このRecipeはFoundation要求を宣言していません。"
    foundation = load_foundation_module()
    paths = foundation.resolve_workspace(root(), data["id"])
    try:
        result = foundation.inspect_foundation(recipe_path, paths.install_prefix)
    except Exception as exc:  # noqa: BLE001 - render state without blocking the guide
        return "Foundation UNKNOWN", str(exc)
    status = _text(result.get("status"), "UNKNOWN")
    components = ", ".join(
        f"{item.get('component', '?')}={item.get('status', '?')}"
        for item in _list(result.get("components"))
        if isinstance(item, dict)
    )
    return f"Foundation {status}", components or status


def _relative_recipe_path(recipe_path: Path) -> str:
    try:
        return str(recipe_path.relative_to(root()))
    except ValueError:
        return str(recipe_path)


def _workspace_command(command: str) -> str:
    for prefix in ("python3.12 ", "python3 "):
        if command.startswith(prefix):
            return "python " + command[len(prefix) :]
    return command


def _execution_context(item: dict, path: str) -> PortalExecutionContext | None:
    if "execution_context" not in item:
        return None
    value = item["execution_context"]
    required = {"location", "terminal", "cwd", "environment"}
    if not isinstance(value, dict) or not value:
        raise RecipeGuideError(f"{path}.execution_context must be a non-empty mapping")
    unknown = set(value) - required - {"shell_transition"}
    if unknown:
        raise RecipeGuideError(
            f"{path}.execution_context has unknown fields: {', '.join(sorted(unknown))}"
        )
    fields = {
        key: _required_string(value.get(key), f"{path}.execution_context.{key}")
        for key in sorted(required)
    }
    if fields["location"] not in {"host", "container"}:
        raise RecipeGuideError(
            f"{path}.execution_context.location must be host or container"
        )
    transition = value.get("shell_transition", False)
    if not isinstance(transition, bool):
        raise RecipeGuideError(f"{path}.execution_context.shell_transition must be boolean")
    return PortalExecutionContext(
        location=fields["location"],
        terminal=fields["terminal"],
        cwd=fields["cwd"],
        environment=fields["environment"],
        shell_transition=transition,
    )


def _command_items(data: dict, recipe_path: Path) -> tuple[PortalCommand, ...]:
    demo = _mapping(data.get("demo"))
    raw_items = [
        (f"demo.{section}[{index}]", item)
        for section in ("prerequisites", "steps")
        for index, item in enumerate(_list(demo.get(section)))
    ]
    commands: list[PortalCommand] = []
    seen: set[str] = set()
    if (
        isinstance(data.get("foundation_requirements"), dict)
        and demo.get("foundation_workflow") != "declared"
    ):
        rendered_recipe = _relative_recipe_path(recipe_path)
        for label, action, description in (
            ("Recipe doctor", "doctor", "FoundationとRecipe固有依存をまとめて診断します。"),
            ("Recipe plan", "plan", "clone・Foundation構築・Python依存導入の計画を確認します。"),
            ("Recipe configure", "configure", "Recipeの実行環境を計画どおりに構成します。"),
        ):
            command = f"python tools/recipe.py {action} --recipe {rendered_recipe}"
            commands.append(PortalCommand(label, command, description))
            seen.add(command)
    for index, (path, item) in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            continue
        context = _execution_context(item, path)
        command = _text(item.get("command"))
        if context is None:
            command = _workspace_command(command)
        if not command or (context is None and command in seen):
            continue
        if (
            "tools/foundation.py doctor" in command
            and context is None
            and commands
            and demo.get("foundation_workflow") != "declared"
        ):
            continue
        if context is None:
            seen.add(command)
        label = _text(item.get("id"), _text(item.get("action"))).replace("_", " ")
        if not label:
            for operation in (
                "configure",
                "doctor",
                "start",
                "status",
                "reset",
                "stop",
                "open-viewer",
                "build",
                "test",
                "smoke",
            ):
                if operation in command.split():
                    label = operation
                    break
        if not label:
            label = f"Step {index}"
        expected = item.get("expected")
        if isinstance(expected, list):
            description = " / ".join(str(value) for value in expected)
        else:
            description = _text(
                expected,
                _text(
                    item.get("notes"),
                    _text(
                        item.get("description"),
                        _text(item.get("action"), "Recipeで宣言された操作"),
                    ),
                ),
            )
        commands.append(PortalCommand(label.title(), command, description, context))
    return tuple(commands)


def _configuration_items(data: dict) -> tuple[PortalEnvironment, ...]:
    contract = _mapping(data.get("experiment_contract"))
    if not contract:
        return ()
    items: list[PortalEnvironment] = []
    source = _text(contract.get("source"))
    if source:
        items.append(PortalEnvironment("Experiment YAML", source))
    inputs = [str(value) for value in _list(contract.get("user_inputs"))]
    if inputs:
        items.append(PortalEnvironment("Editable fields", ", ".join(inputs)))
    for index, rule in enumerate(_list(contract.get("resolution")), start=1):
        items.append(PortalEnvironment(f"Resolution rule {index}", str(rule)))
    return tuple(items)


def _agency_notes(data: dict) -> tuple[str, ...]:
    agency = _mapping(data.get("agency_boundary"))
    demo = _mapping(data.get("demo"))
    notes: list[str] = []
    for key, prefix in (
        ("human_decisions", "人の判断"),
        ("human_actions", "人の操作"),
        ("required_permissions", "必要な許可"),
    ):
        for item in _list(agency.get(key)):
            if isinstance(item, dict):
                description = _text(item.get("description"))
                if description:
                    notes.append(f"{prefix}: {description}")
    readiness = _mapping(demo.get("readiness"))
    lifecycle = _mapping(readiness.get("lifecycle_state"))
    if lifecycle:
        required = _text(lifecycle.get("required"), "not specified")
        sufficient = lifecycle.get("sufficient")
        notes.append(
            f"Launcher lifecycle: {required}"
            + (
                "（Demo Readyの十分条件）"
                if sufficient is True
                else "（これだけではDemo Readyではありません）"
            )
        )
    for check in _list(readiness.get("checks")):
        if not isinstance(check, dict):
            continue
        target = _text(check.get("target"), _text(check.get("id"), "readiness"))
        expected = _text(check.get("expected"), "ready")
        notes.append(f"Demo Ready: {target} — {expected}")
    handoff = _mapping(readiness.get("operator_handoff"))
    if handoff.get("background") is True:
        actions = ", ".join(str(item) for item in _list(handoff.get("next_actions")))
        notes.append(
            "Background handoff: startの復帰後もDemoは継続します。"
            + (f" 次の操作: {actions}" if actions else "")
        )

    cleanup = _mapping(demo.get("cleanup"))
    for caution in _list(cleanup.get("cautions")):
        notes.append(f"停止時の注意: {caution}")
    if not notes:
        notes.append("追加の人手・許可境界はRecipeに記載されていません。")
    return tuple(notes)


def _topology(data: dict) -> tuple[str, ...]:
    components = []
    for component in _list(data.get("components")):
        if isinstance(component, dict):
            component_id = _text(component.get("id"))
            if component_id:
                components.append(component_id)
    return tuple(components) or ("Recipe components not declared",)


def _links(paths, recipe_path: Path, data: dict) -> tuple[PortalLink, ...]:
    links = [
        PortalLink("Recipe YAML", recipe_path.as_uri(), "このページの一次情報"),
        PortalLink("Config", "config/", "Recipe固有の生成設定"),
        PortalLink("Assets", "assets/", "Recipe固有の生成・配布Asset"),
        PortalLink("Logs", "logs/", "実行時ログ"),
        PortalLink("Validation", "validation/", "検証証跡"),
    ]
    experiment_source = _text(_mapping(data.get("experiment_contract")).get("source"))
    if experiment_source:
        experiment_path = root() / experiment_source
        links.insert(
            1,
            PortalLink(
                "Experiment YAML",
                experiment_path.as_uri(),
                "機体数、process数、飛行シナリオを変更する入力",
            ),
        )
    launcher = next(
        (
            profile.get("launcher")
            for profile in _list(_mapping(data.get("demo")).get("profiles"))
            if isinstance(profile, dict) and isinstance(profile.get("launcher"), str)
        ),
        None,
    )
    if launcher:
        try:
            relative = Path(launcher).relative_to(paths.recipe_root)
            links.append(PortalLink("Launcher", str(relative), "Recipeが使用するLauncher"))
        except ValueError:
            pass
    return tuple(links)


def write_guide(
    recipe_path: Path,
    data: dict,
    foundation_requirements_path: Path | None = None,
) -> Path:
    foundation = load_foundation_module()
    paths = foundation.resolve_workspace(root(), data["id"])
    paths.recipe_root.mkdir(parents=True, exist_ok=True)
    status_label, foundation_detail = _foundation_state(
        foundation_requirements_path or recipe_path, data
    )
    if status_label.endswith("SATISFIED") or status_label == "Foundation not declared":
        status_tone = "ready"
    elif status_label.endswith("UNKNOWN"):
        status_tone = "warning"
    else:
        status_tone = "error"
    goal = _mapping(data.get("goal"))
    target = _mapping(data.get("target_environment"))
    execution = _mapping(data.get("execution_environment"))
    feasibility = _mapping(data.get("feasibility"))
    validation = _mapping(data.get("validation"))
    missing = " / ".join(str(item) for item in _list(data.get("missing_pieces")))
    environment = (
        PortalEnvironment("Recipe source", str(recipe_path)),
        PortalEnvironment("Recipe workspace", str(paths.recipe_root)),
        PortalEnvironment("Feasibility", _text(feasibility.get("status"), "unknown")),
        PortalEnvironment("Validation", _text(validation.get("status"), "unknown")),
        PortalEnvironment("Foundation", foundation_detail),
        PortalEnvironment("Target OS", _text(target.get("os"), "not specified")),
        PortalEnvironment(
            "Execution mode", _text(execution.get("execution_mode"), "not specified")
        ),
        PortalEnvironment("Missing pieces", missing or "none declared"),
    )
    summary = _text(
        goal.get("description"),
        _text(data.get("expected_result"), _text(goal.get("user_request"), data["id"])),
    )
    output = paths.recipe_root / "index.html"
    return write_recipe_portal(
        output,
        recipe_id=data["id"],
        title=_text(data.get("title"), data["id"]),
        summary=summary,
        commands=_command_items(data, recipe_path),
        links=_links(paths, recipe_path, data),
        environment=environment,
        topology=_topology(data),
        agency_notes=_agency_notes(data),
        status_label=status_label,
        status_tone=status_tone,
        configuration=_configuration_items(data),
    )


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Generate a human-facing workspace guide from a Hakoniwa Recipe"
    )
    result.add_argument(
        "command",
        choices=("update-revision", "outdated", "guide", "doctor", "plan", "configure", "build", "install", "launch"),
    )
    result.add_argument("--recipe", type=Path, required=True)
    result.add_argument(
        "--foundation-requirements",
        type=Path,
        help=(
            "Use generated Foundation requirements for doctor, plan, configure, "
            "and guide status"
        ),
    )
    result.add_argument(
        "--open",
        action="store_true",
        help="Open the generated workspace index.html in the default browser",
    )
    result.add_argument("--foundation", nargs=3, metavar=("COMPONENT", "EXPECTED", "NEW"),
                        help="select one existing Foundation pin for update-revision")
    result.add_argument("--write", action="store_true", help="save the validated revision change")
    result.add_argument("--track", action="append", default=[], metavar="KIND/NAME=BRANCH")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command in {"doctor", "plan", "configure", "build", "install", "launch"}:
        warn_if_workspace_invalid(root())
    try:
        if args.command == "update-revision":
            if not args.foundation or args.track or args.foundation_requirements or args.open:
                raise RecipeGuideError("use update-revision --recipe FILE --foundation COMPONENT EXPECTED NEW [--write]")
            return update_revision(args.recipe.expanduser(), args.foundation, args.write)
        if args.foundation or args.write:
            raise RecipeGuideError("--foundation and --write require update-revision")
        recipe_path = args.recipe.expanduser().resolve()
        data = load_recipe(recipe_path)
        requirements_path = (
            args.foundation_requirements.expanduser().resolve()
            if args.foundation_requirements is not None
            else None
        )
        if args.command == "outdated":
            return outdated(recipe_path, data, requirements_path, args.track)
        if args.track:
            raise RecipeGuideError("--track requires outdated")
        if args.command == "doctor":
            return doctor_recipe(recipe_path, data, requirements_path)
        if args.command == "plan":
            print_recipe_plan(
                create_recipe_plan(recipe_path, data, requirements_path)
            )
            return 0
        if args.command == "configure":
            return configure_recipe(recipe_path, data, requirements_path)
        if args.command == "build":
            return build_recipe(recipe_path, data)
        if args.command == "install":
            return install_recipe(recipe_path, data, requirements_path)
        if args.command == "launch":
            return launch_recipe(recipe_path, data, replace_process=os.name == "posix")
        output = write_guide(recipe_path, data, requirements_path)
        print(f"Recipe guide: {output}")
        if args.open and not webbrowser.open(output.as_uri()):
            raise RecipeGuideError(f"failed to open Recipe guide: {output}")
        return 0
    except (OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
