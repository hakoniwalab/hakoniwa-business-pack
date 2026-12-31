"""Component manifest adapters and build command generation."""

from __future__ import annotations

import json
import platform
import re
import sys
from pathlib import Path

from foundation_lib.plan import foundation_source_root
from foundation_lib.runtime import (
    VCPKG_COMPONENTS,
    ZIG_COMPONENTS,
    FoundationError,
    WorkspacePaths,
    foundation_python_executable,
    foundation_uses_zig,
    load_foundation_toolchain,
)


def _yaml_string(value: Path | str) -> str:
    return json.dumps(str(value))


def _set_manifest_boolean(
    lines: list[str], section: str, key: str, value: bool
) -> list[str]:
    section_index: int | None = None
    key_index: int | None = None
    active_section: str | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")) and stripped.endswith(":"):
            active_section = stripped[:-1]
            if active_section == section:
                section_index = index
            continue
        if active_section == section and re.match(rf"^\s+{re.escape(key)}\s*:", line):
            key_index = index
    rendered = str(value).lower()
    if key_index is not None:
        indentation = lines[key_index][
            : len(lines[key_index]) - len(lines[key_index].lstrip())
        ]
        lines[key_index] = f"{indentation}{key}: {rendered}"
    elif section_index is not None:
        lines.insert(section_index + 1, f"  {key}: {rendered}")
    else:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend([f"{section}:", f"  {key}: {rendered}"])
    return lines


def _set_manifest_string(
    lines: list[str], section: str, key: str, value: str
) -> list[str]:
    section_index: int | None = None
    key_index: int | None = None
    active_section: str | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")) and stripped.endswith(":"):
            active_section = stripped[:-1]
            if active_section == section:
                section_index = index
            continue
        if active_section == section and re.match(rf"^\s+{re.escape(key)}\s*:", line):
            key_index = index
    if key_index is not None:
        indentation = lines[key_index][
            : len(lines[key_index]) - len(lines[key_index].lstrip())
        ]
        lines[key_index] = f"{indentation}{key}: {value}"
    elif section_index is not None:
        lines.insert(section_index + 1, f"  {key}: {value}")
    else:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend([f"{section}:", f"  {key}: {value}"])
    return lines


def _remove_manifest_key(lines: list[str], section: str, key: str) -> list[str]:
    active_section: str | None = None
    result: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            if not line.startswith((" ", "\t")) and stripped.endswith(":"):
                active_section = stripped[:-1]
            elif active_section == section and re.match(
                rf"^\s+{re.escape(key)}\s*:", line
            ):
                continue
        result.append(line)
    return result


def _core_supports_binding_mode(source_manifest: Path) -> bool:
    """Return whether the Core PRO checkout accepts python.binding_mode."""
    if re.search(r"^\s+binding_mode\s*:", source_manifest.read_text(encoding="utf-8"), re.M):
        return True
    hako = source_manifest.parent / "tools" / "hako.py"
    try:
        return '"binding_mode"' in hako.read_text(encoding="utf-8")
    except OSError:
        return False


def _core_foundation_manifest(
    source_manifest: Path,
    *,
    callback_assets_shared: bool = False,
    core_shared: bool = False,
    zig: bool = False,
) -> str:
    if not source_manifest.is_file():
        raise FoundationError(
            f"hakoniwa-core-pro build manifest not found: {source_manifest}"
        )
    lines = source_manifest.read_text(encoding="utf-8").splitlines()
    if _core_supports_binding_mode(source_manifest):
        lines = _remove_manifest_key(lines, "python", "soabi")
        lines = _set_manifest_string(lines, "python", "binding_mode", "abi3")
    else:
        # An existing, older Core PRO checkout (configure never updates it) does
        # not know python.binding_mode and would reject it. Keep the previous
        # SOABI contract for it; the Receipt check still accepts SOABI hakopy.
        print(
            "NOTICE: this hakoniwa-core-pro checkout predates python.binding_mode; "
            "building hakopy with SOABI for the selected Python only. Update "
            "hakoniwa-core-pro to build one abi3 hakopy for Python 3.12 or later "
            "(hakoniwalab/hakoniwa-core-pro#129).",
            file=sys.stderr,
        )
        lines = _set_manifest_boolean(lines, "python", "soabi", True)
    lines = _set_manifest_boolean(
        lines, "features", "callback_assets_shared", callback_assets_shared
    )
    # Windows opt-in (hakoniwalab/hakoniwa-core-pro#95): the Core library as one
    # hako.dll. Written only when a Recipe requires it, so a Foundation that does
    # not ask for it gets the same build input as before, and an older Core PRO
    # that does not know the key is never handed it.
    if core_shared:
        lines = _set_manifest_boolean(lines, "features", "core_shared", True)
    if zig:
        if not (source_manifest.parent / "cmake/zig/zig-windows.cmake").is_file():
            raise FoundationError(
                "this hakoniwa-core-pro checkout cannot be built with Zig: "
                f"{source_manifest.parent}"
            )
        lines = _set_manifest_string(lines, "build", "toolchain", "zig")
    lines = _set_manifest_boolean(lines, "validation", "tests", False)
    return "\n".join(lines) + "\n"


def _endpoint_python_enabled(capabilities: dict, zig: bool) -> bool:
    """The Endpoint's cffi extension needs Visual Studio, so Zig leaves it out."""
    core_free = (
        capabilities.get("core_free_runtime") is True
        or capabilities.get("hakoniwa_core") is False
    )
    return bool(capabilities.get("python_binding", not core_free and not zig))


def write_component_manifest(
    component_id: str,
    source: Path,
    paths: WorkspacePaths,
    required: dict | None = None,
    local_sources: dict[str, str] | None = None,
) -> Path | None:
    build_dir = paths.foundation_build / component_id
    manifest = paths.foundation_build / f"{component_id}.yaml"
    prefix = paths.install_prefix
    toolchain = (
        load_foundation_toolchain(paths)
        if component_id in VCPKG_COMPONENTS
        else {}
    )
    vcpkg_root = toolchain.get("vcpkg_root", "")
    zig = component_id in ZIG_COMPONENTS and foundation_uses_zig(paths)
    # Written only for Zig: older checkouts do not know these keys.
    zig_build = "\n  toolchain: zig" if zig else ""
    zig_paths = (
        f"\n  boost_include_dir: {_yaml_string(toolchain.get('boost_include_dir', ''))}"
        if zig
        else ""
    )
    def local_source(name: str) -> Path:
        key = name.upper().replace("-", "_") + "_ROOT"
        if local_sources and key in local_sources:
            return Path(local_sources[key])
        # A separate source root holds only Foundation checkouts, never these inputs.
        if foundation_source_root() is not None:
            raise FoundationError(
                f"{component_id}: Recipe-local input {key} is not declared; "
                "add it to recipe_local_requirements or unset HAKONIWA_FOUNDATION_SOURCE_ROOT"
            )
        return source.parent / name

    required_capabilities = (required or {}).get("capabilities", {})
    if component_id == "hakoniwa-core-pro":
        content = _core_foundation_manifest(
            source / "hakoniwa-build.yaml",
            callback_assets_shared=(
                required_capabilities.get("callback_assets_shared") is True
            ),
            core_shared=(required_capabilities.get("core_shared") is True),
            zig=zig,
        )
    elif component_id == "zenoh-c":
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0
  in_source_tree: true

features:
  unstable_api: true
  shared_memory: false

validation:
  tests: false
"""
    elif component_id == "hakoniwa-pdu-endpoint":
        core_free = (
            required_capabilities.get("core_free_runtime") is True
            or required_capabilities.get("hakoniwa_core") is False
        )
        core_enabled = not core_free
        python_enabled = _endpoint_python_enabled(required_capabilities, zig)
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  shared: true
  parallel: 0{zig_build}

bindings:
  python: {str(bool(python_enabled)).lower()}

features:
  hakoniwa_core: {str(core_enabled).lower()}
  zenoh: false
  mqtt: false

validation:
  tests: false
  examples: false
  tools: false
  benchmarks: false
  python_import: {str(bool(python_enabled)).lower()}

paths:
  hakoniwa_core_root: {_yaml_string(prefix) if core_enabled else '""'}
  vcpkg_root: {_yaml_string(vcpkg_root)}{zig_paths}
"""
    elif component_id == "hakoniwa-pdu-rpc":
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  install_dir: {_yaml_string(prefix)}{zig_build}

paths:
  pdu_endpoint_root: {_yaml_string(prefix)}
  vcpkg_root: {_yaml_string(vcpkg_root)}{zig_paths}
"""
    elif component_id == "hakoniwa-pdu-bridge-core":
        hakoniwa_app = required_capabilities.get("hakoniwa_app", True) is True
        standalone_app = required_capabilities.get("standalone_app", False) is True
        monitor = required_capabilities.get("monitor", False) is True
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0{zig_build}

components:
  library: true
  standalone_app: {str(standalone_app).lower()}
  hakoniwa_app: {str(hakoniwa_app).lower()}
  monitor: {str(monitor).lower()}

validation:
  tests: false
  examples: false
  integration_tcp: false

paths:
  pdu_endpoint_root: {_yaml_string(prefix)}
  hakoniwa_core_root: {_yaml_string(prefix) if hakoniwa_app else '\"\"'}
  vcpkg_root: {_yaml_string(vcpkg_root)}{zig_paths}
"""
    elif component_id == "hakoniwa-pdu-python":
        content = f"""version: 1

build:
  dir: {_yaml_string(build_dir)}
  install_dir: {_yaml_string(prefix)}

paths:
  hakoniwa_core_root: {_yaml_string(prefix)}
"""
    elif component_id == "hakoniwa-zenoh-topology-viewer":
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0

components:
  collector: true
  web: true

validation:
  tests: true
  smoke: true

paths:
  zenohc_root: {_yaml_string(prefix)}
  pdu_endpoint_root: {_yaml_string(prefix)}
  pdu_registry_root: {_yaml_string(local_source("hakoniwa-pdu-registry"))}
  pdu_javascript_root: {_yaml_string(local_source("hakoniwa-pdu-javascript"))}
"""
    elif component_id == "athrill-target-v850e2m":
        athrill_source = local_source("athrill")
        exdev_enabled = required_capabilities.get("exdev", True) is True
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0

features:
  exdev: {str(exdev_enabled).lower()}
  mros: false
  vdev: false

validation:
  tests: true

paths:
  athrill_root: {_yaml_string(athrill_source)}
  vcpkg_root: {_yaml_string(vcpkg_root)}
"""
    elif component_id == "athrill-target-stm32":
        exdev_enabled = required_capabilities.get("exdev", True) is True
        jit_enabled = required_capabilities.get("jit", True) is True
        tick_skip_enabled = required_capabilities.get("tick_skip", True) is True
        gdb_rsp_enabled = required_capabilities.get(
            "gdb_rsp", platform.system() != "Windows"
        ) is True
        hakoniwa_enabled = required_capabilities.get("hakoniwa", False) is True
        libyaml_source = required_capabilities.get("libyaml_source", False) is True
        toolchain_name = "zig" if libyaml_source and platform.system() == "Windows" else "auto"
        libyaml_root = str(local_source("libyaml")) if libyaml_source else ""
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0
  toolchain: {toolchain_name}

features:
  exdev: {str(exdev_enabled).lower()}
  jit: {str(jit_enabled).lower()}
  tick_skip: {str(tick_skip_enabled).lower()}
  gdb_rsp: {str(gdb_rsp_enabled).lower()}
  hakoniwa: {str(hakoniwa_enabled).lower()}

validation:
  tests: true

paths:
  athrill_root: {_yaml_string(local_source("athrill"))}
  athrill_arm_common_root: {_yaml_string(local_source("athrill-arm-common"))}
  athrill_device_root: {_yaml_string(local_source("athrill-device"))}
  sljit_root: {_yaml_string(local_source("sljit"))}
  libyaml_root: {_yaml_string(libyaml_root)}
  vcpkg_root: {_yaml_string("" if libyaml_source else vcpkg_root)}
"""
    elif component_id in {"athrill-target-armv8a", "athrill-target-riscv", "athrill-target-xtensa"}:
        chip = ""
        if component_id == "athrill-target-armv8a":
            features = ("jit",)
            siblings = ("athrill", "athrill-arm-common", "athrill-device", "sljit", "libyaml")
        elif component_id == "athrill-target-riscv":
            chip = "  chip: esp32c3\n"
            features = ("jit",)
            siblings = ("athrill", "athrill-device", "sljit", "libyaml")
        else:
            features = ("multi_instance", "jit")
            siblings = ("athrill", "athrill-device", "libyaml", "sljit")
        feature_lines = "\n".join(
            f"  {name}: {str(required_capabilities.get(name, True) is True).lower()}"
            for name in features
        )
        roots = "\n".join(
            f"  {name.replace('-', '_')}_root: {_yaml_string(local_source(name))}"
            for name in siblings
        )
        content = f"""version: 1

build:
{chip}  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0

features:
{feature_lines}

validation:
  tests: true

paths:
{roots}
"""
    elif component_id == "athrill-device":
        athrill_source = local_source("athrill")
        capabilities = required_capabilities
        hakotime_enabled = capabilities.get("hakotime_shared", True) is True
        hakopdu_enabled = capabilities.get("hakopdu_ev3", True) is True
        content = f"""version: 1

build:
  type: Release
  dir: {_yaml_string(build_dir)}
  parallel: 0

components:
  hakotime: {str(hakotime_enabled).lower()}
  hakopdu_ev3: {str(hakopdu_enabled).lower()}

validation:
  tests: true

paths:
  athrill_root: {_yaml_string(athrill_source)}
  hakoniwa_core_root: {_yaml_string(prefix)}
"""
    else:
        raise FoundationError(
            f"no Foundation manifest adapter for {component_id}"
        )
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(content, encoding="utf-8")
    return manifest


def component_commands(
    component_id: str,
    source: Path,
    operations: list[str],
    paths: WorkspacePaths,
    required: dict | None = None,
    local_sources: dict[str, str] | None = None,
) -> list[list[str]]:
    hako = source / "tools" / "hako.py"
    if not hako.is_file():
        raise FoundationError(f"{component_id}: hako.py not found: {hako}")
    manifest = write_component_manifest(component_id, source, paths, required, local_sources)
    python = str(foundation_python_executable(paths.foundation_python))
    build_dir = paths.foundation_build / component_id
    commands: list[list[str]] = []
    for operation in operations:
        if component_id == "hakoniwa-core-pro":
            command = [python, str(hako), operation]
            command.extend([
                "--state-dir",
                str(paths.foundation_root / "state" / component_id),
            ])
            if operation in {"doctor", "build", "install"}:
                assert manifest is not None
                command.extend(["--config", str(manifest)])
            if operation == "build":
                command.extend(
                    [
                        "--build-dir",
                        str(build_dir),
                        "--install-dir",
                        str(paths.install_prefix),
                        "--core-config-dir",
                        str(paths.foundation_config),
                        "--python-install-dir",
                        str(paths.install_prefix / "share" / "hakoniwa" / "python"),
                        "--python-executable",
                        python,
                        "--core-mmap-dir",
                        paths.foundation_mmap.as_posix(),
                    ]
                )
            elif operation == "install":
                command.extend(
                    [
                        "--build-dir",
                        str(build_dir),
                        "--install-dir",
                        str(paths.install_prefix),
                    ]
                )
        else:
            assert manifest is not None
            command = [
                python,
                str(hako),
                "--config",
                str(manifest),
                "--install-dir",
                str(paths.install_prefix),
            ]
            if component_id in {
                "zenoh-c",
                "hakoniwa-pdu-endpoint",
                "hakoniwa-pdu-bridge-core",
                "hakoniwa-pdu-python",
                "hakoniwa-pdu-rpc",
                "hakoniwa-zenoh-topology-viewer",
            }:
                command.extend(
                    [
                        "--state-dir",
                        str(paths.foundation_root / "state" / component_id),
                    ]
                )
            if component_id == "hakoniwa-pdu-endpoint":
                capabilities = (required or {}).get("capabilities", {})
                if _endpoint_python_enabled(capabilities, foundation_uses_zig(paths)):
                    command.extend(
                        ["--python-venv", str(paths.foundation_python)]
                    )
            if component_id == "hakoniwa-pdu-rpc":
                command.extend(
                    ["--python-venv", str(paths.foundation_python)]
                )
            command.append(operation)
        commands.append(command)
    return commands


def normalize_core_config_for_windows(
    config: Path,
    expected_mmap: Path | None = None,
) -> None:
    """Repair Core's Windows mmap JSON and enforce the Foundation-owned path."""
    if platform.system() != "Windows" or not config.is_file():
        return
    content = config.read_text(encoding="utf-8")
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        pattern = r'("core_mmap_path"\s*:\s*")([^"]*)(")'
        repaired, replacements = re.subn(
            pattern,
            lambda match: (
                match.group(1)
                + match.group(2).replace("\\", "/")
                + match.group(3)
            ),
            content,
            count=1,
        )
        if replacements != 1:
            raise FoundationError(
                f"core_mmap_path not found in invalid Core config: {config}"
            )
        try:
            data = json.loads(repaired)
        except json.JSONDecodeError as exc:
            raise FoundationError(
                f"Core config remains invalid after Windows path repair: {config}: {exc}"
            ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("core_mmap_path"), str):
        raise FoundationError(f"Core config has no string core_mmap_path: {config}")
    normalized = data["core_mmap_path"].replace("\\", "/")
    if expected_mmap is not None and normalized != expected_mmap.as_posix():
        raise FoundationError(
            "Core mmap path is outside the managed Foundation contract: "
            f"required={expected_mmap.as_posix()}, generated={normalized}"
        )
    data["core_mmap_path"] = normalized
    temporary = config.with_suffix(config.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(config)
