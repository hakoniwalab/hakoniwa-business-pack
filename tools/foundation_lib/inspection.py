"""Foundation requirement, receipt, and runtime inspection."""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

from foundation_lib.runtime import (
    FOUNDATION_PYTHON_IMPLEMENTATION,
    FOUNDATION_PYTHON_VERSION,
    FoundationError,
    foundation_python_executable,
    probe_python,
    validate_foundation_python_probe,
)


RECEIPT_REQUIRED_FIELDS = {
    "schema_version", "component", "platform", "install",
    "capabilities", "build_limits", "dependencies", "artifacts",
    "resolved_manifest",
}
ARTIFACT_PROBES = {
    "athrill-target-v850e2m": ("bin/athrill2", "bin/athrill2.exe"),
    "athrill-target-stm32": ("bin/athrill3", "bin/athrill3.exe"),
    "athrill-target-armv8a": ("bin/athrill3-armv8a", "bin/athrill3-armv8a.exe"),
    "athrill-target-riscv": ("bin/athrill3-esp32c3", "bin/athrill3-esp32c3.exe"),
    "athrill-target-xtensa": ("bin/athrill3-esp32s3", "bin/athrill3-esp32s3.exe"),
    "athrill-device": ("lib/libhakotime.so", "lib/libhakotime.dylib", "bin/hakotime.dll"),
    "hakoniwa-core-pro": ("bin/hako-cmd", "bin/hako-cmd.exe"),
    "hakoniwa-pdu-endpoint": ("lib/cmake/hakoniwa_pdu_endpoint",),
    "hakoniwa-pdu-rpc": ("lib/cmake/hakoniwa_pdu_rpc",),
    "hakoniwa-pdu-bridge-core": ("bin/hakoniwa-pdu-web-bridge", "bin/hakoniwa-pdu-web-bridge.exe"),
}


def _load_recipe_document(path: Path) -> dict:
    exporter = (
        Path(__file__).resolve().parents[2]
        / "recipes"
        / "tools"
        / "export_recipe_json.rb"
    )
    try:
        result = subprocess.run(
            ["ruby", str(exporter), str(path.resolve())],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise FoundationError(f"cannot load Recipe {path}: {exc}") from exc
    if result.returncode != 0:
        raise FoundationError(
            result.stderr.strip() or f"cannot load Recipe: {path}"
        )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise FoundationError(
            f"invalid Recipe exporter output for {path}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise FoundationError(f"Recipe root must be a mapping: {path}")
    return data


def _recipe_repository_root(path: Path) -> Path:
    recipe = path.resolve()
    for candidate in (recipe.parent, *recipe.parent.parents):
        if (candidate / ".git").exists() or (
            candidate / ".hakoniwa-repository-root"
        ).is_file():
            return candidate.resolve()
    business_pack_root = Path(__file__).resolve().parents[2]
    if recipe.is_relative_to(business_pack_root / "recipes"):
        return business_pack_root
    return recipe.parent


def _foundation_usage_signals(execution_environment: object) -> list[str]:
    if not isinstance(execution_environment, dict):
        return []

    def required(value: object) -> bool:
        return value is True or (
            isinstance(value, str) and value.startswith("required")
        )

    signals = []
    shared_memory = execution_environment.get("shared_memory")
    if isinstance(shared_memory, dict) and required(shared_memory.get("required")):
        signals.append("shared_memory.required")
    python = execution_environment.get("python")
    if isinstance(python, dict) and required(python.get("hakopy_available")):
        signals.append("python.hakopy_available")
    hakoniwa = execution_environment.get("hakoniwa")
    if isinstance(hakoniwa, dict) and required(hakoniwa.get("hako_cmd_access")):
        signals.append("hakoniwa.hako_cmd_access")
    return signals


def validate_foundation_execution_contract(
    recipe: Path,
    data: dict,
    repository_root: Path | None = None,
) -> None:
    """Validate the executable exception for a Foundation-Python-only Recipe."""
    if data.get("foundation_requirements") != {}:
        return

    errors: list[str] = []
    contract = data.get("foundation_contract")
    if not isinstance(contract, dict) or set(contract) != {"mode", "reason"}:
        errors.append("foundation_contract must contain exactly mode and reason")
    else:
        if contract.get("mode") != "required":
            errors.append("foundation_contract.mode must be required")
        reason = contract.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append("foundation_contract.reason must be a non-empty string")

    execution_environment = data.get("execution_environment")
    workspace_mode = None
    install_prefix = None
    if isinstance(execution_environment, dict):
        workspace = execution_environment.get("workspace")
        if isinstance(workspace, dict):
            workspace_mode = workspace.get("mode")
        hakoniwa = execution_environment.get("hakoniwa")
        if isinstance(hakoniwa, dict):
            install_prefix = hakoniwa.get("install_prefix")
    if workspace_mode != "managed":
        errors.append("execution_environment.workspace.mode must be managed")
    if install_prefix != "work/foundation/install":
        errors.append(
            "execution_environment.hakoniwa.install_prefix must be "
            "work/foundation/install"
        )

    runtime_dependencies = data.get("runtime_dependencies")
    python = (
        runtime_dependencies.get("python")
        if isinstance(runtime_dependencies, dict)
        else None
    )
    if not isinstance(python, dict) or (
        python.get("interpreter") != "work/foundation/install/python"
    ):
        errors.append(
            "runtime_dependencies.python.interpreter must be "
            "work/foundation/install/python"
        )

    requirements = python.get("requirements") if isinstance(python, dict) else None
    if not isinstance(requirements, str) or not requirements.strip():
        errors.append(
            "runtime_dependencies.python.requirements must be a non-empty string"
        )
    else:
        relative = Path(requirements.strip())
        if relative.is_absolute():
            errors.append(
                "runtime_dependencies.python.requirements must be relative to "
                "the Recipe repository"
            )
        else:
            repository = (
                repository_root.resolve()
                if repository_root is not None
                else _recipe_repository_root(recipe)
            )
            resolved = (repository / relative).resolve()
            if repository not in resolved.parents:
                errors.append(
                    "runtime_dependencies.python.requirements must stay inside "
                    "the Recipe repository"
                )
            elif not resolved.is_file():
                errors.append(
                    "runtime_dependencies.python.requirements file not found: "
                    f"{resolved}"
                )

    signals = _foundation_usage_signals(execution_environment)
    if signals:
        errors.append(
            "Foundation-Python-only Recipe conflicts with Core runtime signals: "
            + ", ".join(signals)
        )

    if errors:
        details = "\n".join(f"  - {error}" for error in errors)
        raise FoundationError(
            f"{recipe}: invalid Foundation-Python-only Recipe:\n{details}"
        )


def _scalar(value: str):
    value = value.strip()
    if value == "{}":
        return {}
    if value.lower() == "true":
        return True
    if value.lower() == "false":
        return False
    if value.startswith(('"', "'")) and len(value) >= 2 and value[-1] == value[0]:
        if value[0] == '"':
            return json.loads(value)
        return value[1:-1]
    try:
        return int(value)
    except ValueError:
        return value


def load_foundation_requirements(path: Path) -> dict[str, dict]:
    if shutil.which("ruby") is None:
        # Standalone doctor can run before Ruby is installed. Never retry a
        # failed YAML export with the limited bootstrap reader.
        requirements = _bootstrap_requirements(path)
    else:
        data = _load_recipe_document(path)
        requirements = data.get("foundation_requirements")
        if requirements == {}:
            validate_foundation_execution_contract(path, data)
    if not isinstance(requirements, dict):
        raise FoundationError(f"foundation_requirements must be a mapping: {path}")
    for name, sections in requirements.items():
        if not isinstance(sections, dict):
            raise FoundationError(f"{name}: expected a mapping of Foundation requirements")
        for section, values in sections.items():
            if section not in {"source", "version", "capabilities", "build_limits"} or not isinstance(values, dict):
                raise FoundationError(f"{name}.{section}: expected a supported requirement mapping")
            if section == "version" and (
                set(values) != {"min"} or not isinstance(values.get("min"), str)
                or not re.fullmatch(r"[0-9]+(?:[.][0-9]+)*", values["min"])
            ):
                raise FoundationError(f"{name}.version.min: expected a numeric version string")
            if section == "capabilities" and any(not isinstance(v, bool) for v in values.values()):
                raise FoundationError(f"{name}.capabilities: expected boolean values")
            if section == "source":
                revision = values.get("revision")
                if set(values) != {"revision"} or not isinstance(revision, str) or not re.fullmatch(
                    r"[0-9a-fA-F]{40}", revision
                ):
                    raise FoundationError(f"{name}.source requires only revision (full Git SHA-1)")
                values["revision"] = revision.lower()
            if section == "build_limits" and any(not isinstance(v, dict) for v in values.values()):
                raise FoundationError(f"{name}.build_limits: expected a mapping for each limit")
    return requirements


def _bootstrap_requirements(path: Path) -> dict[str, dict]:
    """Read the original block-only subset, rejecting inline mappings."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("foundation_requirements:")), None)
    if start is None:
        raise FoundationError(f"foundation_requirements not found: {path}")
    if lines[start].split(":", 1)[1].split("#", 1)[0].strip():
        raise FoundationError(f"Ruby is required to read inline Foundation requirements: {path}")

    result: dict[str, dict] = {}
    component: str | None = None
    section: str | None = None
    limit: str | None = None
    for raw in lines[start + 1 :]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            break
        text = raw.split("#", 1)[0].strip()
        if any(char in text for char in "{}[]&*"):
            raise FoundationError(f"Ruby is required to read complex Foundation requirements: {path}")
        if ":" not in text:
            raise FoundationError(f"invalid foundation requirement line: {raw}")
        key, value = text.split(":", 1)
        if indent == 2:
            if value.strip() or key in result:
                raise FoundationError(f"{key}: expected a single component block mapping")
            component = key
            result[component] = {}
            section = None
            limit = None
        elif indent == 4 and component:
            section = key
            if value.strip() or section in result[component]:
                raise FoundationError(f"{component}.{section} must be a single block mapping")
            result[component][section] = {}
            limit = None
        elif indent == 6 and component and section == "source":
            source = result[component][section]
            revision = _scalar(value.split("#", 1)[0])
            if key != "revision" or source or not isinstance(revision, str) or not re.fullmatch(
                r"[0-9a-fA-F]{40}", revision
            ):
                raise FoundationError(f"{component}.source requires only revision (full Git SHA-1)")
            source[key] = revision.lower()
        elif indent == 6 and component and section == "capabilities":
            result[component][section][key] = _scalar(value)
        elif indent == 6 and component and section == "version":
            result[component][section][key] = _scalar(value)
        elif indent == 6 and component and section == "build_limits":
            if value.strip():
                raise FoundationError(f"Ruby is required to read inline limits: {path}")
            limit = key
            result[component][section][limit] = {}
        elif (
            indent == 8
            and component
            and section == "build_limits"
            and limit
        ):
            result[component][section][limit][key] = _scalar(value)
        else:
            raise FoundationError(f"unsupported foundation requirement line: {raw}")
    for name, requirement in result.items():
        if requirement.get("source") == {}:
            raise FoundationError(f"{name}.source.revision is required")
    if not result:
        raise FoundationError(
            f"foundation_requirements must use {{}} for an explicit empty mapping: {path}"
        )
    return result


def _numeric_version(value: object) -> tuple[int, ...] | None:
    if not isinstance(value, str):
        return None
    parts = value.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _version_at_least(installed: object, minimum: object) -> bool:
    installed_parts = _numeric_version(installed)
    minimum_parts = _numeric_version(minimum)
    if installed_parts is None or minimum_parts is None:
        return False
    width = max(len(installed_parts), len(minimum_parts))
    return installed_parts + (0,) * (width - len(installed_parts)) >= (
        minimum_parts + (0,) * (width - len(minimum_parts))
    )


def _python_floor(value: object) -> tuple[int, int] | None:
    if not isinstance(value, str):
        return None
    parts = value.split(".")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def _hakopy_extension_name(name: str) -> bool:
    path = Path(name)
    return any(
        path.match(pattern)
        for pattern in (
            "hakopy.so",
            "hakopy.pyd",
            "hakopy.abi3.so",
            "hakopy.cpython-*.so",
            "hakopy.cp*-*.pyd",
        )
    )


def remove_stale_hakopy_artifacts(prefix: Path, artifact: object) -> list[Path]:
    if not isinstance(artifact, str):
        raise FoundationError("Core Receipt python.artifact must be a relative path")
    relative = Path(artifact)
    if relative.is_absolute() or ".." in relative.parts:
        raise FoundationError(
            "Core Receipt python.artifact must stay under the install prefix"
        )
    expected = prefix / relative
    if not expected.is_file():
        raise FoundationError(
            f"Core Receipt-declared hakopy artifact is missing: {expected}"
        )
    removed: list[Path] = []
    for candidate in expected.parent.iterdir():
        if candidate == expected or not candidate.is_file():
            continue
        if _hakopy_extension_name(candidate.name):
            candidate.unlink()
            removed.append(candidate)
            print(f"Removed stale hakopy artifact: {candidate}")
    return removed


def _core_python_compatibility_reason(
    installed: dict, runtime: dict
) -> dict | None:
    binding_mode = installed.get("binding_mode")
    if binding_mode == "abi3":
        floor = _python_floor(installed.get("abi_floor"))
        actual = runtime.get("major"), runtime.get("minor")
        if floor is None:
            return _reason(
                "python.abi_floor",
                "dotted major.minor",
                installed.get("abi_floor"),
            )
        if (
            runtime.get("implementation") != "CPython"
            or not all(isinstance(part, int) for part in actual)
            or actual < floor
        ):
            return _reason(
                "python.abi_floor",
                f"CPython {floor[0]}.{floor[1]} or later",
                runtime.get("version"),
            )
        return None
    if binding_mode == "soabi" or (
        binding_mode is None and installed.get("soabi")
    ):
        if installed.get("soabi") != runtime.get("soabi"):
            return _reason(
                "python.soabi", runtime.get("soabi"), installed.get("soabi")
            )
    return None


def load_receipt(path: Path) -> dict:
    receipt: dict = {}
    section: str | None = None
    dependency: str | None = None
    dependency_limits = False
    artifact: dict | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        text = raw.strip()
        if ":" not in text:
            raise FoundationError(f"{path}: invalid receipt line: {raw}")
        key, value = text.split(":", 1)
        if indent == 0:
            section = key
            dependency = None
            dependency_limits = False
            artifact = None
            if value.strip():
                receipt[key] = _scalar(value)
            elif key == "artifacts":
                receipt[key] = []
            else:
                receipt[key] = {}
        elif section == "artifacts" and indent == 2 and key.startswith("- "):
            artifact = {key[2:]: _scalar(value)}
            receipt["artifacts"].append(artifact)
        elif section == "artifacts" and indent == 4 and artifact is not None:
            artifact[key] = _scalar(value)
        elif section == "dependencies" and indent == 2:
            dependency = key
            receipt["dependencies"][dependency] = {}
            dependency_limits = False
        elif section == "dependencies" and indent == 4 and dependency:
            if key == "build_limits" and not value.strip():
                receipt["dependencies"][dependency][key] = {}
                dependency_limits = True
            else:
                receipt["dependencies"][dependency][key] = _scalar(value)
                dependency_limits = False
        elif (
            section == "dependencies"
            and indent == 6
            and dependency
            and dependency_limits
        ):
            receipt["dependencies"][dependency]["build_limits"][key] = _scalar(value)
        elif indent == 2 and isinstance(receipt.get(section), dict):
            receipt[section][key] = _scalar(value)
        else:
            raise FoundationError(f"{path}: unsupported receipt line: {raw}")
    return receipt


def _host_contract() -> tuple[str, str]:
    os_name = {
        "Darwin": "macos",
        "Linux": "linux",
        "Windows": "windows",
    }.get(platform.system(), platform.system().lower())
    machine = platform.machine().lower()
    architecture = {
        "amd64": "x64",
        "x86_64": "x64",
        "aarch64": "arm64",
    }.get(machine, machine)
    return os_name, architecture


def _reason(field: str, required, installed) -> dict:
    return {"field": field, "required": required, "installed": installed}


def _receipt_path(prefix: Path, component_id: str) -> Path:
    return (
        prefix
        / "share"
        / "hakoniwa"
        / "receipts"
        / f"{component_id}.yaml"
    )


def _probe_artifact(prefix: Path, component_id: str) -> bool:
    if component_id == "hakoniwa-pdu-python":
        site_packages = [prefix / "python" / "Lib" / "site-packages"]
        site_packages.extend((prefix / "python" / "lib").glob("python*/site-packages"))
        return any(
            (site / "hakoniwa_pdu").exists()
            or any(site.glob("hakoniwa_pdu-*.dist-info"))
            for site in site_packages
        )
    return any(
        (prefix / relative).exists()
        for relative in ARTIFACT_PROBES.get(component_id, ())
    )


def evaluate_component(
    prefix: Path,
    component_id: str,
    required: dict,
    all_receipts: dict[str, dict],
) -> dict:
    receipt_file = _receipt_path(prefix, component_id)
    if not receipt_file.is_file():
        status = "UNKNOWN" if _probe_artifact(prefix, component_id) else "MISSING"
        return {
            "component": component_id,
            "status": status,
            "reasons": [
                _reason(
                    "receipt",
                    str(receipt_file.relative_to(prefix)),
                    "missing",
                )
            ],
        }
    try:
        receipt = load_receipt(receipt_file)
    except (FoundationError, ValueError, json.JSONDecodeError) as exc:
        return {
            "component": component_id,
            "status": "UNKNOWN",
            "reasons": [_reason("receipt", "valid schema_version 1", str(exc))],
        }

    reasons: list[dict] = []
    warnings: list[dict] = []
    missing_fields = sorted(RECEIPT_REQUIRED_FIELDS - set(receipt))
    mapping_fields = (
        "component",
        "platform",
        "install",
        "capabilities",
        "build_limits",
        "dependencies",
    )
    invalid_types = [
        field for field in mapping_fields if not isinstance(receipt.get(field), dict)
    ]
    if not isinstance(receipt.get("artifacts"), list):
        invalid_types.append("artifacts")
    if not isinstance(receipt.get("resolved_manifest"), str):
        invalid_types.append("resolved_manifest")
    if (
        missing_fields
        or invalid_types
        or receipt.get("schema_version") != 1
    ):
        return {
            "component": component_id,
            "status": "UNKNOWN",
            "reasons": [
                _reason(
                    "receipt.schema",
                    {"version": 1, "fields": sorted(RECEIPT_REQUIRED_FIELDS)},
                    {
                        "version": receipt.get("schema_version"),
                        "missing_fields": missing_fields,
                        "invalid_types": invalid_types,
                    },
                )
            ],
        }
    if receipt.get("component", {}).get("id") != component_id:
        reasons.append(
            _reason(
                "component.id",
                component_id,
                receipt.get("component", {}).get("id"),
            )
        )
    pin = required.get("source", {}).get("revision")
    installed = receipt["component"].get("source_revision")
    if pin and (not isinstance(installed, str) or installed.lower() != pin):
        reasons.append(_reason("component.source_revision", pin, installed))
    minimum_version = required.get("version", {}).get("min")
    installed_version = receipt.get("component", {}).get("version")
    if minimum_version is not None and not _version_at_least(
        installed_version, minimum_version
    ):
        reasons.append(
            _reason("component.version.min", minimum_version, installed_version)
        )
    os_name, architecture = _host_contract()
    for field, expected in (("os", os_name), ("architecture", architecture)):
        installed = receipt.get("platform", {}).get(field)
        if installed != expected:
            reasons.append(_reason(f"platform.{field}", expected, installed))
    installed_prefix = receipt.get("install", {}).get("prefix")
    if installed_prefix != str(prefix):
        reasons.append(
            _reason("install.prefix", str(prefix), installed_prefix)
        )
    if component_id == "hakoniwa-core-pro":
        installed_python = receipt.get("python")
        if not isinstance(installed_python, dict):
            reasons.append(
                _reason(
                    "python",
                    "Foundation Python binding metadata",
                    installed_python or "missing",
                )
            )
        else:
            binding_mode = installed_python.get("binding_mode")
            if binding_mode not in {None, "abi3", "soabi", "legacy"}:
                reasons.append(
                    _reason(
                        "python.binding_mode",
                        "abi3, soabi, legacy, or an old Receipt",
                        binding_mode,
                    )
                )
            if (
                installed_python.get("implementation")
                != FOUNDATION_PYTHON_IMPLEMENTATION
            ):
                reasons.append(
                    _reason(
                        "python.implementation",
                        FOUNDATION_PYTHON_IMPLEMENTATION,
                        installed_python.get("implementation"),
                    )
                )
            major = installed_python.get("major")
            minor = installed_python.get("minor")
            if (
                major != FOUNDATION_PYTHON_VERSION[0]
                or not isinstance(minor, int)
                or minor < FOUNDATION_PYTHON_VERSION[1]
            ):
                reasons.append(
                    _reason(
                        "python.version",
                        "Python 3.12 or later",
                        installed_python.get("version"),
                    )
                )
            if binding_mode == "abi3":
                if installed_python.get("abi") != "abi3":
                    reasons.append(
                        _reason("python.abi", "abi3", installed_python.get("abi"))
                    )
                if _python_floor(installed_python.get("abi_floor")) is None:
                    reasons.append(
                        _reason(
                            "python.abi_floor",
                            "dotted major.minor",
                            installed_python.get("abi_floor"),
                        )
                    )
            elif binding_mode == "soabi" or (
                binding_mode is None and installed_python.get("soabi")
            ):
                if not installed_python.get("soabi"):
                    reasons.append(
                        _reason("python.soabi", "non-empty SOABI", "missing")
                    )
            extension_suffix = installed_python.get("extension_suffix")
            expected_artifact = (
                f"share/hakoniwa/python/hakopy{extension_suffix}"
                if isinstance(extension_suffix, str) and extension_suffix
                else None
            )
            installed_artifact = installed_python.get("artifact")
            if expected_artifact is None or installed_artifact != expected_artifact:
                reasons.append(
                    _reason(
                        "python.artifact",
                        expected_artifact or "Receipt-declared hakopy artifact",
                        installed_artifact or "missing",
                    )
                )
            artifact_paths = {
                artifact.get("path")
                for artifact in receipt.get("artifacts", [])
                if isinstance(artifact, dict)
            }
            if installed_artifact not in artifact_paths:
                reasons.append(
                    _reason(
                        "python.artifact.receipt",
                        "listed in artifacts",
                        installed_artifact or "missing",
                    )
                )
            python_dir = prefix / "share" / "hakoniwa" / "python"
            installed_bindings = sorted(
                path.name
                for path in python_dir.glob("hakopy*")
                if path.is_file() and _hakopy_extension_name(path.name)
            )
            expected_name = Path(expected_artifact).name if expected_artifact else None
            if installed_bindings != ([expected_name] if expected_name else []):
                warnings.append(
                    _reason(
                        "python.artifacts.unique",
                        [expected_name] if expected_name else ["one Receipt-declared hakopy"],
                        installed_bindings,
                    )
                )
    for capability, enabled in required.get("capabilities", {}).items():
        installed = receipt.get("capabilities", {}).get(capability)
        if isinstance(enabled, bool) and installed is not enabled:
            reasons.append(
                _reason(f"capabilities.{capability}", enabled, installed)
            )
    for limit, constraint in required.get("build_limits", {}).items():
        minimum = constraint.get("min") if isinstance(constraint, dict) else None
        if not isinstance(minimum, int):
            raise FoundationError(
                f"foundation requirement build_limits.{limit}.min must be an integer"
            )
        installed = receipt.get("build_limits", {}).get(limit)
        if not isinstance(installed, int) or installed < minimum:
            reasons.append(
                _reason(f"build_limits.{limit}.min", minimum, installed)
            )

    for artifact in receipt.get("artifacts", []):
        relative = artifact.get("path") if isinstance(artifact, dict) else None
        if (
            not isinstance(relative, str)
            or Path(relative).is_absolute()
            or ".." in Path(relative).parts
            or not (prefix / relative).exists()
        ):
            reasons.append(
                _reason(
                    f"artifacts.{relative or '<invalid>'}",
                    "exists under install prefix",
                    "missing",
                )
            )
    resolved = receipt.get("resolved_manifest")
    resolved_path = Path(resolved)
    if (
        resolved_path.is_absolute()
        or ".." in resolved_path.parts
        or not (prefix / resolved_path).is_file()
    ):
        reasons.append(
            _reason("resolved_manifest", "existing file", resolved or "missing")
        )

    for dependency_id, installed_dependency in receipt.get(
        "dependencies", {}
    ).items():
        current = all_receipts.get(dependency_id)
        if current is None:
            reasons.append(
                _reason(
                    f"dependencies.{dependency_id}.receipt",
                    "installed",
                    "missing",
                )
            )
            continue
        for field in ("version", "source_revision"):
            expected = installed_dependency.get(field)
            actual = current.get("component", {}).get(field)
            if expected != actual:
                reasons.append(
                    _reason(
                        f"dependencies.{dependency_id}.{field}",
                        expected,
                        actual,
                    )
                )
        for limit, expected in installed_dependency.get(
            "build_limits", {}
        ).items():
            actual = current.get("build_limits", {}).get(limit)
            if expected != actual:
                reasons.append(
                    _reason(
                        f"dependencies.{dependency_id}.build_limits.{limit}",
                        expected,
                        actual,
                    )
                )
    return {
        "component": component_id,
        "status": "INCOMPATIBLE" if reasons else "SATISFIED",
        "reasons": reasons,
        "warnings": warnings,
    }


def inspect_foundation_python(prefix: Path) -> dict:
    python_root = prefix / "python"
    executable = foundation_python_executable(python_root)
    if not executable.is_file():
        return {
            "status": "MISSING",
            "executable": str(executable),
            "version": None,
            "soabi": None,
            "reason": "Foundation Python executable is missing",
        }
    try:
        selected = probe_python(executable)
        validate_foundation_python_probe(selected, python_root)
    except FoundationError as exc:
        return {
            "status": "INCOMPATIBLE",
            "executable": str(executable),
            "version": None,
            "soabi": None,
            "reason": str(exc),
        }
    return {
        "status": "SATISFIED",
        "executable": str(executable),
        "implementation": selected["implementation"],
        "version": selected["version"],
        "major": selected["major"],
        "minor": selected["minor"],
        "soabi": selected["soabi"],
        "reason": None,
    }


def inspect_core_runtime_config(prefix: Path) -> dict:
    config = prefix.parent / "config" / "cpp_core_config.json"
    expected_mmap = (prefix.parent / "runtime" / "mmap").as_posix()
    if not config.is_file():
        return {
            "status": "MISSING",
            "path": str(config),
            "core_mmap_path": None,
            "reason": "Core runtime config is missing",
        }
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "INCOMPATIBLE",
            "path": str(config),
            "core_mmap_path": None,
            "reason": f"Core runtime config is not valid JSON: {exc}",
        }
    mmap_path = data.get("core_mmap_path") if isinstance(data, dict) else None
    normalized = mmap_path.replace("\\", "/") if isinstance(mmap_path, str) else None
    if normalized != expected_mmap:
        return {
            "status": "INCOMPATIBLE",
            "path": str(config),
            "core_mmap_path": normalized,
            "reason": f"Core mmap path mismatch: required={expected_mmap}, installed={normalized}",
        }
    return {
        "status": "SATISFIED",
        "path": str(config),
        "core_mmap_path": normalized,
        "reason": None,
    }


def inspect_foundation_impl(
    recipe: Path,
    prefix: Path,
    validate_core_config: bool = False,
    *,
    inspect_foundation_python_callback,
    inspect_foundation_toolchain_callback,
    requirements_override: dict[str, dict] | None = None,
) -> dict:
    requirements = (
        load_foundation_requirements(recipe)
        if requirements_override is None else requirements_override
    )
    toolchain = inspect_foundation_toolchain_callback(recipe, prefix, requirements)
    all_receipts: dict[str, dict] = {}
    receipt_dir = prefix / "share" / "hakoniwa" / "receipts"
    for path in sorted(receipt_dir.glob("*.yaml")) if receipt_dir.is_dir() else []:
        try:
            receipt = load_receipt(path)
            component = receipt.get("component")
            component_id = (
                component.get("id") if isinstance(component, dict) else None
            )
            if isinstance(component_id, str):
                all_receipts[component_id] = receipt
        except (FoundationError, ValueError, json.JSONDecodeError):
            continue
    components = [
        evaluate_component(prefix, component_id, required, all_receipts)
        for component_id, required in requirements.items()
    ]
    runtime_python = inspect_foundation_python_callback(prefix)
    core_receipt = all_receipts.get("hakoniwa-core-pro")
    if runtime_python["status"] == "SATISFIED" and core_receipt is not None:
        installed_python = core_receipt.get("python", {})
        compatibility_reason = (
            _core_python_compatibility_reason(installed_python, runtime_python)
            if isinstance(installed_python, dict)
            else None
        )
        if compatibility_reason is not None:
            for component in components:
                if component["component"] == "hakoniwa-core-pro":
                    component["status"] = "INCOMPATIBLE"
                    component["reasons"].append(compatibility_reason)
                    break
    statuses = {component["status"] for component in components}
    statuses.add(runtime_python["status"])
    if toolchain is not None:
        statuses.add(toolchain["status"])
    core_config = None
    if validate_core_config and "hakoniwa-core-pro" in requirements:
        core_config = inspect_core_runtime_config(prefix)
        statuses.add(core_config["status"])
    if "INCOMPATIBLE" in statuses:
        status = "INCOMPATIBLE"
    elif "UNKNOWN" in statuses:
        status = "UNKNOWN"
    elif "MISSING" in statuses:
        status = "MISSING"
    else:
        status = "SATISFIED"
    return {
        "recipe": str(recipe),
        "install_prefix": str(prefix),
        "status": status,
        "components": components,
        "toolchain": toolchain,
        "runtime": {"python": runtime_python, "core_config": core_config},
    }
