#!/usr/bin/env python3
from __future__ import annotations

import json
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

FOUNDATION_SCRIPT = Path(__file__).with_name("foundation.py")
SPEC = importlib.util.spec_from_file_location("business_pack_foundation", FOUNDATION_SCRIPT)
assert SPEC is not None and SPEC.loader is not None
foundation = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = foundation
SPEC.loader.exec_module(foundation)


class FoundationWorkspaceTest(unittest.TestCase):
    def test_repository_root_is_business_pack_root(self) -> None:
        expected = Path(foundation.__file__).resolve().parents[1]
        self.assertEqual(foundation.repository_root(), expected)

    def test_selected_components_share_state_across_all_operations(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            components = {
                "hakoniwa-core-pro": ["doctor", "build", "install"],
                "hakoniwa-pdu-endpoint": ["prepare", "doctor", "configure", "build", "install"],
                "hakoniwa-pdu-bridge-core": ["doctor", "configure", "build", "test", "install"],
                "hakoniwa-pdu-python": ["doctor", "configure", "build", "install", "smoke"],
                "hakoniwa-pdu-rpc": ["doctor", "configure", "build", "install", "package-test"],
            }
            for work in (root / "host", root / "docker"):
                with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(work)}):
                    paths = foundation.resolve_workspace(root / "bp", "test")
                for component, operations in components.items():
                    with self.subTest(work=work, component=component):
                        source = root / component
                        (source / "tools").mkdir(parents=True, exist_ok=True)
                        (source / "tools/hako.py").touch()
                        if component == "hakoniwa-core-pro":
                            (source / "hakoniwa-build.yaml").write_text("version: 1\n", encoding="utf-8")
                        commands = foundation.component_commands(component, source, operations, paths)
                        self.assertEqual(len(commands), len(operations))
                        for command in commands:
                            self.assertEqual(command.count("--state-dir"), 1)
                            self.assertEqual(
                                Path(command[command.index("--state-dir") + 1]),
                                work / "foundation/state" / component,
                            )

    def test_doctor_warns_about_workspace_and_continues(self) -> None:
        inspection = {"status": "SATISFIED", "components": [], "runtime": {}}
        with mock.patch.object(foundation, "warn_if_workspace_invalid") as warning:
            with mock.patch.object(
                foundation, "inspect_foundation", return_value=inspection
            ):
                with mock.patch.object(foundation, "print_inspection"):
                    result = foundation.main(["doctor", "--recipe", "recipe.yaml"])

        self.assertEqual(result, 0)
        warning.assert_called_once_with(foundation.repository_root())

    def test_prepare_does_not_warn_about_workspace(self) -> None:
        with mock.patch.object(foundation, "warn_if_workspace_invalid") as warning:
            with mock.patch.object(foundation, "prepare_workspace"):
                with mock.patch.object(foundation, "print_paths"):
                    result = foundation.main(["prepare", "--recipe-id", "test"])

        self.assertEqual(result, 0)
        warning.assert_not_called()

    def test_build_installs_python_bootstrap_after_foundation_venv_creation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "business-pack"
            paths = foundation.resolve_workspace(root, "test")
            site_packages = (
                paths.foundation_python / "Lib" / "site-packages"
                if os.name == "nt"
                else paths.foundation_python / "lib" / "python3.12" / "site-packages"
            )
            site_packages.mkdir(parents=True)
            bootstrap_source = (
                paths.business_pack_root / "foundation" / "python"
            )
            bootstrap_source.mkdir(parents=True)
            (bootstrap_source / "hakoniwa_workspace_bootstrap.py").write_text(
                "# test bootstrap\n", encoding="utf-8"
            )
            python = foundation.foundation_python_executable(paths.foundation_python)
            plan = {"blocked": [], "recipe": str(root / "recipe.yaml"), "actions": []}
            contract = {
                "version": "3.12.0",
                "soabi": "cpython-312-test",
            }

            with mock.patch.object(
                foundation,
                "ensure_foundation_python",
                return_value=(python, contract),
            ), mock.patch.object(
                foundation,
                "inspect_foundation",
                return_value={"status": "SATISFIED"},
            ), mock.patch.object(
                foundation, "component_commands"
            ) as component_commands:
                foundation.execute_build_plan(plan, paths)

            component_commands.assert_not_called()

            pth = site_packages / "hakoniwa_workspace_bootstrap.pth"
            self.assertTrue(pth.is_file())
            self.assertEqual(
                pth.read_text(encoding="utf-8"),
                "import hakoniwa_workspace_bootstrap\n",
            )

    def test_resolve_workspace_stays_under_business_pack_work(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "business-pack"
            paths = foundation.resolve_workspace(root, "drone-threejs")
            resolved_root = root.resolve()

            self.assertEqual(
                paths.foundation_root, resolved_root / "work" / "foundation"
            )
            self.assertEqual(
                paths.recipe_root,
                resolved_root / "work" / "recipes" / "drone-threejs",
            )
            self.assertEqual(
                paths.foundation_python,
                resolved_root / "work" / "foundation" / "install" / "python",
            )
            for directory in paths.directories():
                self.assertTrue(directory.is_relative_to(resolved_root / "work"))
                value = str(directory)
                self.assertNotIn("/usr/local", value)
                self.assertNotIn("/etc/hakoniwa", value)
                self.assertNotIn("/var/lib/hakoniwa", value)

    def test_resolve_workspace_uses_selected_external_workdir(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "business-pack"
            work = Path(temporary) / "external-work"
            with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(work)}):
                paths = foundation.resolve_workspace(root, "demo")
            expected_work = work.resolve()
            self.assertEqual(paths.work_root, expected_work)
            self.assertEqual(paths.recipe_root, expected_work / "recipes" / "demo")
            self.assertEqual(paths.business_pack_root, root.resolve())

    def test_resolve_workspace_accepts_symlinked_workdir_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            # Expand any Windows 8.3 TEMP alias before creating the dangling link.
            base = Path(temporary).resolve()
            root = base / "business-pack"
            real_work = base / "real-work"
            link_work = base / "linked-work"
            link_work.symlink_to(real_work, target_is_directory=True)
            with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(link_work)}):
                paths = foundation.resolve_workspace(root, "demo")
                override = foundation.resolve_workspace(root, "demo", link_work / "foundation")
            self.assertEqual(paths.work_root, real_work.resolve())
            self.assertEqual(override.foundation_root, (real_work / "foundation").resolve())

    def test_windows_layout_uses_the_same_relative_contract(self) -> None:
        root = PureWindowsPath("C:/work/hakoniwa-business-pack")

        self.assertEqual(
            root / "work" / "foundation" / "install",
            PureWindowsPath(
                "C:/work/hakoniwa-business-pack/work/foundation/install"
            ),
        )
        self.assertEqual(
            root / "work" / "recipes" / "drone-threejs" / "config",
            PureWindowsPath(
                "C:/work/hakoniwa-business-pack/work/recipes/drone-threejs/config"
            ),
        )

    def test_prepare_is_idempotent_and_does_not_create_run_directories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "business-pack"
            paths = foundation.resolve_workspace(root, "drone-threejs")

            foundation.prepare_workspace(paths)
            first = sorted(
                path.relative_to(root).as_posix()
                for path in (root / "work").rglob("*")
                if path.is_dir()
            )
            foundation.prepare_workspace(paths)
            second = sorted(
                path.relative_to(root).as_posix()
                for path in (root / "work").rglob("*")
                if path.is_dir()
            )

            self.assertEqual(first, second)
            self.assertFalse(any("run-" in path for path in second))

    def test_rejects_unsafe_recipe_id(self) -> None:
        with self.assertRaises(foundation.FoundationError):
            foundation.resolve_workspace(Path("/tmp/example"), "../other")

    def test_rejects_foundation_override_outside_business_pack_work(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "business-pack"
            with self.assertRaises(foundation.FoundationError):
                foundation.resolve_workspace(
                    root,
                    "test",
                    root.parent / "outside",
                )

    def test_cli_paths_json_does_not_create_workspace(self) -> None:
        script = Path(foundation.__file__).resolve()
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "paths",
                "--recipe-id",
                "drone-threejs",
                "--json",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        data = json.loads(result.stdout)

        self.assertEqual(Path(data["foundation_root"]), foundation.repository_root() / "work" / "foundation")
        self.assertEqual(Path(data["foundation_python"]), foundation.repository_root() / "work" / "foundation" / "install" / "python")
        self.assertEqual(Path(data["recipe_root"]), foundation.repository_root() / "work" / "recipes" / "drone-threejs")


class FoundationPythonContractTest(unittest.TestCase):
    def test_accepts_cpython_312_and_later_with_foundation_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            python_root = Path(temporary) / "install" / "python"
            for minor in (12, 14):
                with self.subTest(minor=minor):
                    probe = {
                        "implementation": "CPython",
                        "executable": str(python_root / "bin" / "python"),
                        "prefix": str(python_root),
                        "version": f"3.{minor}.10",
                        "major": 3,
                        "minor": minor,
                        "soabi": f"cpython-3{minor}-test",
                        "extension_suffix": f".cpython-3{minor}-test.so",
                    }

                    foundation.validate_foundation_python_probe(probe, python_root)

    def test_rejects_python_311_and_python_4(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            python_root = Path(temporary) / "install" / "python"
            for major, minor in ((3, 11), (4, 0)):
                with self.subTest(major=major, minor=minor):
                    probe = {
                        "implementation": "CPython",
                        "executable": str(python_root / "bin" / "python"),
                        "prefix": str(python_root),
                        "version": f"{major}.{minor}.0",
                        "major": major,
                        "minor": minor,
                        "soabi": f"cpython-{major}{minor}-test",
                        "extension_suffix": f".cpython-{major}{minor}-test.so",
                    }
                    with self.assertRaisesRegex(
                        foundation.FoundationError,
                        "Python 3.12 or later",
                    ):
                        foundation.validate_foundation_python_probe(
                            probe, python_root
                        )

    def test_missing_foundation_python_is_reported_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary) / "install"

            result = foundation.inspect_foundation_python(prefix)

            self.assertEqual(result["status"], "MISSING")
            self.assertFalse(prefix.exists())

    def test_python_311_fails_before_creating_foundation_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = foundation.resolve_workspace(root, "test")
            recipe = root / "recipe.yaml"
            with mock.patch.object(
                foundation.platform,
                "python_implementation",
                return_value="CPython",
            ), mock.patch.object(foundation.sys, "version_info", (3, 11, 0)):
                with self.assertRaisesRegex(
                    foundation.FoundationError,
                    "must be created with CPython 3.12 or later",
                ):
                    foundation.ensure_foundation_python(paths, recipe)

            self.assertFalse(paths.work_root.exists())

    def test_build_catalog_declares_the_runtime_python_contract(self) -> None:
        catalog = foundation.load_build_catalog(
            FOUNDATION_SCRIPT.parent.parent / "catalog" / "foundation-components.json"
        )

        self.assertIn("hakoniwa-core-pro", catalog)

    def test_python_probe_strips_windows_extension_from_soabi_fallback(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout=json.dumps({
                "implementation": "CPython", "executable": "python.exe", "prefix": "python",
                "version": "3.12.10", "major": 3, "minor": 12,
                "soabi": "", "extension_suffix": ".cp312-win_amd64.pyd",
            }),
            stderr="",
        )
        with mock.patch.object(foundation.subprocess, "run", return_value=completed):
            probe = foundation.probe_python(Path("python.exe"))
        self.assertEqual(probe["soabi"], "cp312-win_amd64")

    def test_untagged_extension_does_not_invent_soabi(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0,
            stdout=json.dumps({
                "implementation": "CPython", "executable": "python", "prefix": "python",
                "version": "3.12.10", "major": 3, "minor": 12,
                "soabi": "", "extension_suffix": ".so",
            }),
            stderr="",
        )
        with mock.patch.object(foundation.subprocess, "run", return_value=completed):
            probe = foundation.probe_python(Path("python"))
        self.assertFalse(probe["soabi"])

    def test_toolchain_selection_is_persisted_under_foundation_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = foundation.resolve_workspace(root, "test-recipe")
            vcpkg = root / "external" / "vcpkg"
            vcpkg.mkdir(parents=True)
            (vcpkg / ("vcpkg.exe" if sys.platform == "win32" else "vcpkg")).write_text("test\n", encoding="utf-8")
            cmake = vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake"
            cmake.parent.mkdir(parents=True)
            cmake.write_text("# test\n", encoding="utf-8")
            output = foundation.configure_foundation_toolchain(paths, vcpkg)
            self.assertEqual(output, paths.foundation_config / "toolchain.json")
            self.assertEqual(foundation.load_foundation_toolchain(paths)["vcpkg_root"], str(vcpkg.resolve()))

    def test_toolchain_cli_can_target_alternate_install_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            vcpkg = root / "external" / "vcpkg"
            vcpkg.mkdir(parents=True)
            (vcpkg / ("vcpkg.exe" if sys.platform == "win32" else "vcpkg")).write_text("test\n", encoding="utf-8")
            cmake = vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake"
            cmake.parent.mkdir(parents=True)
            cmake.write_text("# test\n", encoding="utf-8")
            alt_install = root / "work" / "alt-prefix" / "install"
            with mock.patch.object(foundation, "repository_root", return_value=root), mock.patch.object(foundation, "warn_if_workspace_invalid"):
                result = foundation.main([
                    "toolchain", "--recipe-id", "test-recipe",
                    "--install-dir", str(alt_install),
                    "--vcpkg-root", str(vcpkg),
                ])
            self.assertEqual(result, 0)
            alt_paths = foundation.resolve_workspace(root, "test-recipe", alt_install.parent)
            self.assertEqual(foundation.load_foundation_toolchain(alt_paths)["vcpkg_root"], str(vcpkg.resolve()))
            default_paths = foundation.resolve_workspace(root, "test-recipe")
            self.assertFalse(foundation.foundation_toolchain_path(default_paths).exists())
            source = root / "athrill-target-v850e2m"
            source.mkdir()
            manifest = foundation.write_component_manifest("athrill-target-v850e2m", source, alt_paths, {})
            self.assertIsNotNone(manifest)
            self.assertIn(json.dumps(str(vcpkg.resolve())), manifest.read_text(encoding="utf-8"))

    def test_toolchain_cli_rejects_install_prefix_outside_selected_workdir(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            outside = root / "outside" / "install"
            with mock.patch.object(foundation, "repository_root", return_value=root), mock.patch.object(foundation, "warn_if_workspace_invalid"):
                result = foundation.main([
                    "toolchain", "--recipe-id", "test-recipe",
                    "--install-dir", str(outside),
                    "--vcpkg-root", str(root / "missing-vcpkg"),
                ])
            self.assertEqual(result, 2)


class WindowsPreflightTest(unittest.TestCase):
    def setUp(self):
        from foundation_lib import windows_preflight as preflight

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.recipe = self.root / "example.yaml"
        self.recipe.write_text("foundation_requirements:\n  hakoniwa-core-pro:\n", encoding="utf-8")
        self.prefix = self.root / "work" / "alternate" / "install"
        self.enterContext(mock.patch.dict(os.environ, {
            "HAKONIWA_WORK_DIR": str(self.root / "work"),
            "VisualStudioVersion": "17.0", "VSCMD_ARG_TGT_ARCH": "x64",
            "CMAKE_GENERATOR": "", "HAKO_LOCAL_NLOHMANN_JSON_ROOT": "",
        }))
        self.enterContext(mock.patch.object(preflight.platform, "system", return_value="Windows"))
        # Exercise the standalone bootstrap path. Only CMake should invoke a subprocess.
        self.which = self.enterContext(mock.patch.object(
            preflight.shutil, "which", side_effect=lambda name: None if name == "ruby" else name
        ))
        self.probe = self.enterContext(mock.patch.object(preflight.subprocess, "run"))
        self.probe.return_value.stdout = json.dumps({
            "generators": [{"name": "Visual Studio 17 2022"}, {"name": "Ninja"}]
        })

    def check_shell(self, expected):
        output = io.StringIO()
        with mock.patch("sys.stdout", output):
            status = foundation.main([
                "windows-preflight", "--recipe", str(self.recipe),
                "--install-dir", str(self.prefix), "--json",
            ])
        self.assertEqual(status, expected, output.getvalue())
        return json.loads(output.getvalue())

    def test_clean_shell_check_does_not_need_installed_receipts_or_create_work(self):
        self.assertEqual(self.check_shell(0), {"errors": [], "warnings": [], "toolchain": None})
        self.assertFalse((self.root / "work").exists())

    def test_reports_wrong_target_and_all_missing_tools(self):
        os.environ["VSCMD_ARG_TGT_ARCH"] = "x86"
        self.which.side_effect = lambda tool: None
        errors = " ".join(self.check_shell(1)["errors"])
        for hint in ("VsDevCmd", "cl.exe", "link.exe", "rc.exe", "mt.exe", "cmake.exe"):
            self.assertIn(hint, errors)
        self.probe.assert_not_called()

    def test_checks_available_generators_for_active_vs_and_explicit_selection(self):
        os.environ["VisualStudioVersion"] = "18.0"
        self.assertIn("Visual Studio 18", self.check_shell(1)["errors"][0])
        os.environ["CMAKE_GENERATOR"] = "Visual Studio 17 2022"
        self.assertIn("conflicts", self.check_shell(1)["errors"][0])
        os.environ["CMAKE_GENERATOR"] = "Visual Studio 18 2026"
        self.assertIn("does not support", self.check_shell(1)["errors"][0])
        os.environ["CMAKE_GENERATOR"] = "Ninja"
        self.check_shell(0)

    def test_cmake_probe_failure_is_actionable(self):
        self.probe.side_effect = subprocess.TimeoutExpired("cmake", 10)
        self.assertIn("capabilities", self.check_shell(1)["errors"][0])

    def test_vcpkg_registration_and_path_warning_for_transitive_endpoint(self):
        self.recipe.write_text("foundation_requirements:\n  hakoniwa-pdu-rpc:\n", encoding="utf-8")
        self.prefix = self.root / ("x" * 75) / "install"
        missing = self.check_shell(1)
        self.assertEqual(missing["toolchain"]["status"], "MISSING")
        self.assertIn("hakoniwa-pdu-endpoint", missing["toolchain"]["required_by"])
        config = self.prefix.parent / "config" / "toolchain.json"
        config.parent.mkdir(parents=True)
        config.write_text("null", encoding="utf-8")
        self.assertEqual(self.check_shell(1)["toolchain"]["status"], "INCOMPATIBLE")
        vcpkg = self.root / "vcpkg"
        (vcpkg / "scripts" / "buildsystems").mkdir(parents=True)
        (vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake").touch()
        (vcpkg / "vcpkg.exe").touch()
        config.write_text(json.dumps({"schema_version": 1, "vcpkg_root": str(vcpkg)}), encoding="utf-8")
        ok = self.check_shell(0)
        self.assertEqual(ok["toolchain"]["status"], "SATISFIED")
        self.assertIn("MAX_PATH", ok["warnings"][0])
        self.assertFalse(self.prefix.exists())


class FoundationInspectorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / ".git").mkdir()
        self.prefix = self.root / "install"
        self.recipe = self.root / "recipe.yaml"
        self.python_patcher = mock.patch.object(
            foundation,
            "inspect_foundation_python",
            return_value={
                "status": "SATISFIED",
                "executable": str(self.prefix / "python" / "bin" / "python"),
                "implementation": "CPython",
                "version": "3.12.10",
                "major": 3,
                "minor": 12,
                "soabi": "cpython-312-test",
                "reason": None,
            },
        )
        self.python_patcher.start()

    def tearDown(self) -> None:
        self.python_patcher.stop()
        self.temporary.cleanup()

    def write_recipe(self, body: str) -> None:
        self.recipe.write_text(
            "id: test\nfoundation_requirements:\n" + body,
            encoding="utf-8",
        )

    def write_python_only_recipe(self, comment: str = "", mapping: str = "{}") -> None:
        (self.root / "requirements.txt").write_text(
            "example-package==1.0.0\n",
            encoding="utf-8",
        )
        self.recipe.write_text(
            "id: test\n"
            "foundation_contract:\n"
            "  mode: required\n"
            "  reason: Uses Foundation Python.\n"
            f"foundation_requirements: {mapping}{comment}\n"
            "execution_environment:\n"
            "  workspace:\n"
            "    mode: managed\n"
            "  hakoniwa:\n"
            "    install_prefix: work/foundation/install\n"
            "runtime_dependencies:\n"
            "  python:\n"
            "    interpreter: work/foundation/install/python\n"
            "    requirements: requirements.txt\n",
            encoding="utf-8",
        )

    def write_receipt(
        self,
        component: str,
        *,
        capabilities: str = "  available: true\n",
        build_limits: str = "{}",
        dependencies: str = "{}",
        version: str = "1.0.0",
        platform_os: str | None = None,
        artifact: str = "lib/component.marker",
        create_artifact: bool = True,
        binding_mode: str = "abi3",
    ) -> None:
        os_name, architecture = foundation._host_contract()
        if component == "hakoniwa-core-pro" and artifact == "lib/component.marker":
            artifact = (
                "share/hakoniwa/python/hakopy.abi3.so"
                if binding_mode == "abi3"
                else "share/hakoniwa/python/hakopy.cpython-312-test.so"
            )
        resolved = (
            self.prefix
            / "share"
            / "hakoniwa"
            / "receipts"
            / "resolved"
            / f"{component}.yaml"
        )
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text("version: 1\n", encoding="utf-8")
        if create_artifact:
            artifact_path = self.prefix / artifact
            artifact_path.parent.mkdir(parents=True, exist_ok=True)
            artifact_path.write_text("installed\n", encoding="utf-8")
        receipt = resolved.parent.parent / f"{component}.yaml"
        python_receipt = (
            "python:\n"
            f"  binding_mode: {binding_mode}\n"
            "  implementation: CPython\n"
            "  version: 3.12.10\n"
            "  major: 3\n"
            "  minor: 12\n"
            + (
                "  abi: abi3\n"
                "  abi_floor: 3.12\n"
                "  extension_suffix: .abi3.so\n"
                if binding_mode == "abi3"
                else "  soabi: cpython-312-test\n"
                "  extension_suffix: .cpython-312-test.so\n"
            )
            + f"  artifact: {artifact}\n"
            if component == "hakoniwa-core-pro"
            else ""
        )
        receipt.write_text(
            "schema_version: 1\n"
            "component:\n"
            f"  id: {component}\n"
            f'  version: "{version}"\n'
            '  source_revision: "revision-current"\n'
            "platform:\n"
            f'  os: "{platform_os or os_name}"\n'
            f'  architecture: "{architecture}"\n'
            '  toolchain: "test"\n'
            "install:\n"
            f"  prefix: {json.dumps(str(self.prefix))}\n"
            "capabilities:\n"
            f"{capabilities}"
            f"build_limits: {build_limits}\n"
            f"dependencies: {dependencies}\n"
            "artifacts:\n"
            f'  - path: "{artifact}"\n'
            "    kind: test\n"
            f"{python_receipt}"
            "resolved_manifest: "
            f'"share/hakoniwa/receipts/resolved/{component}.yaml"\n',
            encoding="utf-8",
        )

    def test_satisfied(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("component-a")

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "SATISFIED")
        self.assertEqual(result["components"][0]["reasons"], [])

    @mock.patch("foundation_lib.inspection.shutil.which", return_value=None)
    def test_bootstrap_doctor_without_ruby(self, _which) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        output = io.StringIO()
        with mock.patch.object(foundation, "warn_if_workspace_invalid"), \
                mock.patch(
                    "foundation_lib.inspection.subprocess.run",
                    side_effect=FileNotFoundError("ruby is unavailable"),
                ) as ruby, \
                mock.patch("sys.stdout", output):
            status = foundation.main([
                "doctor",
                "--recipe",
                str(self.recipe),
                "--install-dir",
                str(self.prefix),
                "--json",
            ])

        self.assertEqual(status, 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "MISSING")
        self.assertEqual(result["components"][0]["component"], "component-a")
        ruby.assert_not_called()

    def test_inline_and_block_requirements_reject_the_same_receipt(self):
        self.write_receipt("component-a")
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n      available: false\n"
            "    version:\n      min: 2.0.0\n"
            "    build_limits:\n      size:\n        min: 5\n"
        )
        expected = foundation.load_foundation_requirements(self.recipe)
        for body in (
            "  component-a:\n    capabilities: {available: false}\n"
            "    version: {min: 2.0.0}\n    build_limits: {size: {min: 5}}\n",
            "  component-a: {capabilities: {available: false}, version: {min: 2.0.0}, "
            "build_limits: {size: {min: 5}}}\n",
        ):
            with self.subTest(body=body):
                self.write_recipe(body)
                self.assertEqual(foundation.load_foundation_requirements(self.recipe), expected)
                result = foundation.inspect_foundation(self.recipe, self.prefix)
                self.assertEqual(result["status"], "INCOMPATIBLE")
                self.assertEqual(len(result["components"][0]["reasons"]), 3)

    def test_duplicate_foundation_constraints_are_not_overwritten(self):
        for body in (
            "  component-a:\n    capabilities: {available: false}\n"
            "  component-a:\n    version: {min: 1.0.0}\n",
            "  component-a:\n    source: {revision: " + "a" * 40 + "}\n"
            "    source: {revision: " + "b" * 40 + "}\n",
            "  component-a: {capabilities: {available: false, available: true}}\n",
        ):
            with self.subTest(body=body):
                self.write_recipe(body)
                with self.assertRaisesRegex(foundation.FoundationError, "duplicate Foundation key"):
                    foundation.inspect_foundation(self.recipe, self.prefix)

    def test_missing_minimum_version_fails_closed(self):
        self.write_receipt("component-a")
        for value in ("{}", "{min: null}", "\n      min:", "\n      min: ~", "{min: nope}"):
            self.write_recipe(f"  component-a:\n    version: {value}\n")
            with self.assertRaisesRegex(foundation.FoundationError, "version.min"):
                foundation.inspect_foundation(self.recipe, self.prefix)

    def test_structured_capabilities_cannot_be_skipped(self):
        self.write_receipt("component-a")
        for value in ("\n        required: false", "[false]", '"false"'):
            self.write_recipe(f"  component-a:\n    capabilities:\n      available: {value}\n")
            with self.assertRaisesRegex(foundation.FoundationError, "expected boolean"):
                foundation.inspect_foundation(self.recipe, self.prefix)

    def test_bootstrap_cannot_silently_drop_inline_requirements(self):
        with mock.patch("foundation_lib.inspection.shutil.which", return_value=None):
            for body in ("    capabilities: {available: false}", "    version: {min: 2.0.0}",
                         "    build_limits:\n      size: {min: 5}"):
                self.write_recipe(f"  component-a:\n{body}\n")
                with self.assertRaisesRegex(foundation.FoundationError, "Ruby"):
                    foundation.load_foundation_requirements(self.recipe)

    def test_python_only_inspection_checks_python_without_components(self) -> None:
        self.write_python_only_recipe()

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "SATISFIED")
        self.assertEqual(result["components"], [])
        self.assertEqual(result["runtime"]["python"]["status"], "SATISFIED")

    def test_incomplete_python_only_recipe_is_rejected_before_inspection(self) -> None:
        self.recipe.write_text(
            "id: test\nfoundation_requirements: {}\n",
            encoding="utf-8",
        )

        with self.assertRaisesRegex(
            foundation.FoundationError,
            "invalid Foundation-Python-only Recipe",
        ):
            foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertFalse(self.prefix.exists())

    def test_python_only_plan_has_no_component_actions(self) -> None:
        self.write_python_only_recipe()

        plan = foundation.create_build_plan(
            self.recipe, self.prefix, self.build_catalog(), self.root
        )

        self.assertEqual(plan["status"], "SATISFIED")
        self.assertEqual(plan["requirements"], {})
        self.assertEqual(plan["dependency_order"], [])
        self.assertEqual(plan["actions"], [])

    def test_python_only_inline_empty_mapping_comment_is_loaded_as_yaml(self) -> None:
        self.write_python_only_recipe(" # Python only")

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "SATISFIED")
        self.assertEqual(result["components"], [])

    def test_python_only_spaced_and_multiline_empty_mappings_are_loaded_as_yaml(self) -> None:
        for mapping in ("{ }", "{\n  }", "\n  {}", "\n  # Python only\n  {}"):
            with self.subTest(mapping=mapping):
                self.write_python_only_recipe(mapping=mapping)

                result = foundation.inspect_foundation(self.recipe, self.prefix)

                self.assertEqual(result["status"], "SATISFIED")
                self.assertEqual(result["components"], [])

    def test_windows_vcpkg_component_reports_missing_foundation_toolchain(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-endpoint:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        with mock.patch.object(foundation.platform, "system", return_value="Windows"):
            self.write_receipt("hakoniwa-pdu-endpoint")
            result = foundation.inspect_foundation(self.recipe, self.prefix)
            output = io.StringIO()
            with mock.patch("sys.stdout", output):
                foundation.print_inspection(result, False)

        self.assertEqual(result["status"], "MISSING")
        self.assertEqual(result["toolchain"]["status"], "MISSING")
        self.assertIn("hakoniwa-pdu-endpoint", result["toolchain"]["required_by"])
        self.assertIn("foundation.py toolchain", result["toolchain"]["remediation"])
        self.assertIn("[MISSING] Foundation toolchain", output.getvalue())
        self.assertIn("--vcpkg-root <vcpkg-root>", output.getvalue())

    def test_windows_vcpkg_component_accepts_registered_foundation_toolchain(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-endpoint:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        vcpkg = self.root / "vcpkg"
        toolchain = vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake"
        toolchain.parent.mkdir(parents=True)
        toolchain.write_text("# test toolchain\n", encoding="utf-8")
        config = self.prefix.parent / "config" / "toolchain.json"
        config.parent.mkdir(parents=True)
        config.write_text(
            json.dumps({"schema_version": 1, "vcpkg_root": str(vcpkg)}),
            encoding="utf-8",
        )

        with mock.patch.object(foundation.platform, "system", return_value="Windows"):
            (vcpkg / "vcpkg.exe").write_text("test\n", encoding="utf-8")
            self.write_receipt("hakoniwa-pdu-endpoint")
            result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "SATISFIED")
        self.assertEqual(result["toolchain"]["status"], "SATISFIED")
        self.assertEqual(result["toolchain"]["vcpkg_root"], str(vcpkg.resolve()))

    def test_windows_vcpkg_component_rejects_missing_executable(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-endpoint:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        vcpkg = self.root / "vcpkg"
        toolchain = vcpkg / "scripts" / "buildsystems" / "vcpkg.cmake"
        toolchain.parent.mkdir(parents=True)
        toolchain.write_text("# test toolchain\n", encoding="utf-8")
        config = self.prefix.parent / "config" / "toolchain.json"
        config.parent.mkdir(parents=True)
        config.write_text(
            json.dumps({"schema_version": 1, "vcpkg_root": str(vcpkg)}),
            encoding="utf-8",
        )

        with mock.patch.object(foundation.platform, "system", return_value="Windows"):
            self.write_receipt("hakoniwa-pdu-endpoint")
            result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertEqual(result["toolchain"]["status"], "INCOMPATIBLE")
        self.assertIn("vcpkg.exe", result["toolchain"]["reason"])

    def test_minimum_component_version_is_enforced(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    version:\n"
            "      min: 1.6.5\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("component-a", version="1.6.4")

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "INCOMPATIBLE")
        reason = result["components"][0]["reasons"][0]
        self.assertEqual(reason["field"], "component.version.min")
        self.assertEqual(reason["required"], "1.6.5")
        self.assertEqual(reason["installed"], "1.6.4")

    def test_minimum_component_version_accepts_newer_numeric_version(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    version:\n"
            "      min: 1.6.5\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("component-a", version="1.6.10")

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "SATISFIED")

    def test_pin_checks_receipt_and_checkout_before_build(self):
        component = "component-a"
        target = self.root / component
        (target / "tools").mkdir(parents=True)
        (target / "tools/hako.py").write_text("# test", encoding="utf-8")

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
                cwd=target, text=True,
            ).strip()

        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "initial")
        pin = git("rev-parse", "HEAD")
        self.write_recipe(f'  component-a:\n    source:\n      revision: "{pin}"\n')
        self.write_receipt(component)
        entry = {"source": component, "operations": ["build", "install"], "dependencies": []}

        def plan():
            return foundation.create_build_plan(self.recipe, self.prefix, {component: entry}, self.root)

        stale = plan()
        self.assertEqual(stale["actions"][0]["reason"], "INCOMPATIBLE")
        reasons = stale["inspection"]["components"][0]["reasons"]
        self.assertIn("component.source_revision", [r["field"] for r in reasons])
        foundation.validate_build_plan_sources(stale)
        (target / "tools/hako.py").write_text("# modified", encoding="utf-8")
        with self.assertRaisesRegex(foundation.FoundationError, "tracked changes"):
            foundation.validate_build_plan_sources(stale)
        git("commit", "-qam", "different checkout")
        with self.assertRaisesRegex(foundation.FoundationError, "expected " + pin):
            foundation.validate_build_plan_sources(stale)

        receipt = self.prefix / "share/hakoniwa/receipts/component-a.yaml"
        receipt.write_text(receipt.read_text(encoding="utf-8").replace("revision-current", pin),
                           encoding="utf-8")
        self.assertEqual(plan()["actions"], [])
        self.assertEqual(plan()["status"], "SATISFIED")
        entry["revision"] = "b" * 40
        with self.assertRaisesRegex(foundation.FoundationError, "conflicts with catalog"):
            plan()

    def test_reject_invalid_foundation_pin(self):
        for source in (" {}", "\n      revision: main", "\n      revision: abc123", "\n      url: example", ""):
            with self.subTest(source=source):
                self.write_recipe(f"  component-a:\n    source:{source}\n")
                with self.assertRaisesRegex(foundation.FoundationError, "source"):
                    foundation.load_foundation_requirements(self.recipe)

    def test_missing_when_neither_receipt_nor_known_artifact_exists(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "MISSING")

    def test_unknown_when_known_artifact_exists_without_receipt(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )
        binary = self.prefix / "bin" / "hako-cmd"
        binary.parent.mkdir(parents=True)
        binary.write_text("legacy install\n", encoding="utf-8")

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(
            result["components"][0]["reasons"][0]["field"], "receipt"
        )

    def test_shared_python_runtime_does_not_imply_pdu_python_install(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-python:\n"
            "    capabilities:\n"
            "      shm_backend: true\n"
        )
        (self.prefix / "python" / "Lib" / "site-packages").mkdir(parents=True)
        result = foundation.inspect_foundation(self.recipe, self.prefix)
        self.assertEqual(result["components"][0]["status"], "MISSING")

    def test_pdu_owned_package_without_receipt_is_unknown(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-python:\n"
            "    capabilities:\n"
            "      shm_backend: true\n"
        )
        package = self.prefix / "python" / "Lib" / "site-packages" / "hakoniwa_pdu"
        package.mkdir(parents=True)
        result = foundation.inspect_foundation(self.recipe, self.prefix)
        self.assertEqual(result["components"][0]["status"], "UNKNOWN")

    def test_malformed_receipt_is_unknown_instead_of_crashing(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        receipt = (
            self.prefix
            / "share"
            / "hakoniwa"
            / "receipts"
            / "component-a.yaml"
        )
        receipt.parent.mkdir(parents=True)
        receipt.write_text(
            "schema_version: 1\n"
            "component: invalid\n"
            "platform: invalid\n"
            "install: invalid\n"
            "capabilities: invalid\n"
            "build_limits: invalid\n"
            "dependencies: invalid\n"
            "artifacts: invalid\n"
            "resolved_manifest: invalid\n",
            encoding="utf-8",
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(
            result["components"][0]["reasons"][0]["field"],
            "receipt.schema",
        )

    def test_incompatible_reports_capability_limit_platform_and_artifact(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      required_feature: true\n"
            "    build_limits:\n"
            "      asset_num:\n"
            "        min: 256\n"
        )
        self.write_receipt(
            "component-a",
            capabilities="  required_feature: false\n",
            build_limits="\n  asset_num: 16",
            platform_os="other-os",
            create_artifact=False,
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)
        fields = {
            reason["field"] for reason in result["components"][0]["reasons"]
        }

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("capabilities.required_feature", fields)
        self.assertIn("build_limits.asset_num.min", fields)
        self.assertIn("platform.os", fields)
        self.assertIn("artifacts.lib/component.marker", fields)

    def test_build_limit_without_nested_integer_min_is_actionable(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    build_limits:\n"
            "      asset_num: {min: invalid}\n"
        )
        self.write_receipt("component-a", build_limits="\n  asset_num: 16")

        with self.assertRaisesRegex(
            foundation.FoundationError,
            "build_limits.asset_num.min must be an integer",
        ):
            foundation.inspect_foundation(self.recipe, self.prefix)

    def test_core_receipt_soabi_must_match_foundation_python(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )
        self.write_receipt(
            "hakoniwa-core-pro",
            capabilities="  shared_memory: true\n",
            binding_mode="soabi",
        )
        receipt = (
            self.prefix
            / "share"
            / "hakoniwa"
            / "receipts"
            / "hakoniwa-core-pro.yaml"
        )
        receipt.write_text(
            receipt.read_text(encoding="utf-8").replace(
                "soabi: cpython-312-test",
                "soabi: cpython-313-test",
            ),
            encoding="utf-8",
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)
        core = result["components"][0]

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn(
            {
                "field": "python.soabi",
                "required": "cpython-312-test",
                "installed": "cpython-313-test",
            },
            core["reasons"],
        )

    def test_abi3_receipt_accepts_312_313_and_314_metadata(self) -> None:
        installed = {
            "binding_mode": "abi3",
            "implementation": "CPython",
            "abi": "abi3",
            "abi_floor": "3.12",
        }
        for minor in (12, 13, 14):
            with self.subTest(minor=minor):
                runtime = {
                    "implementation": "CPython",
                    "version": f"3.{minor}.0",
                    "major": 3,
                    "minor": minor,
                    "soabi": f"cpython-3{minor}-test",
                }
                self.assertIsNone(
                    foundation._core_python_compatibility_reason(installed, runtime)
                )

    def test_abi3_receipt_rejects_311_metadata(self) -> None:
        reason = foundation._core_python_compatibility_reason(
            {
                "binding_mode": "abi3",
                "implementation": "CPython",
                "abi": "abi3",
                "abi_floor": "3.12",
            },
            {
                "implementation": "CPython",
                "version": "3.11.9",
                "major": 3,
                "minor": 11,
                "soabi": "cpython-311-test",
            },
        )
        self.assertEqual(reason["field"], "python.abi_floor")
        self.assertIn("3.12 or later", reason["required"])

    def test_soabi_and_old_receipts_require_exact_soabi(self) -> None:
        runtime = {
            "implementation": "CPython",
            "version": "3.12.10",
            "major": 3,
            "minor": 12,
            "soabi": "cpython-312-test",
        }
        for installed in (
            {"binding_mode": "soabi", "soabi": "cpython-312-test"},
            {"soabi": "cpython-312-test"},
        ):
            with self.subTest(installed=installed):
                self.assertIsNone(
                    foundation._core_python_compatibility_reason(installed, runtime)
                )
                mismatch = dict(installed, soabi="cpython-313-test")
                self.assertEqual(
                    foundation._core_python_compatibility_reason(
                        mismatch, runtime
                    )["field"],
                    "python.soabi",
                )

    def test_stale_hakopy_cleanup_keeps_only_receipt_artifact(self) -> None:
        python_dir = self.prefix / "share/hakoniwa/python"
        python_dir.mkdir(parents=True)
        expected = python_dir / "hakopy.abi3.so"
        expected.write_text("expected\n", encoding="utf-8")
        stale = [
            python_dir / "hakopy.so",
            python_dir / "hakopy.pyd",
            python_dir / "hakopy.cpython-312-test.so",
            python_dir / "hakopy.cp312-win_amd64.pyd",
        ]
        for path in stale:
            path.write_text("stale\n", encoding="utf-8")
        unrelated = python_dir / "hakopy-helper.so"
        unrelated.write_text("keep\n", encoding="utf-8")

        removed = foundation.remove_stale_hakopy_artifacts(
            self.prefix, "share/hakoniwa/python/hakopy.abi3.so"
        )

        self.assertEqual(set(removed), set(stale))
        self.assertEqual(
            sorted(path.name for path in python_dir.iterdir()),
            ["hakopy-helper.so", "hakopy.abi3.so"],
        )

    def test_core_receipt_warns_about_stale_hakopy_alongside_receipt_artifact(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )
        self.write_receipt(
            "hakoniwa-core-pro",
            capabilities="  shared_memory: true\n",
        )
        legacy = self.prefix / "share/hakoniwa/python/hakopy.so"
        legacy.write_text("legacy\n", encoding="utf-8")

        result = foundation.inspect_foundation(self.recipe, self.prefix)
        core = result["components"][0]

        self.assertEqual(result["status"], "SATISFIED")
        self.assertTrue(
            any(warning["field"] == "python.artifacts.unique" for warning in core["warnings"])
        )

    def test_core_receipt_rejects_python_artifact_not_derived_from_extension_suffix(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )
        self.write_receipt(
            "hakoniwa-core-pro",
            capabilities="  shared_memory: true\n",
        )
        receipt = self.prefix / "share/hakoniwa/receipts/hakoniwa-core-pro.yaml"
        receipt.write_text(
            receipt.read_text(encoding="utf-8").replace(
                "artifact: share/hakoniwa/python/hakopy.abi3.so",
                "artifact: share/hakoniwa/python/hakopy.so",
            ),
            encoding="utf-8",
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)
        core = result["components"][0]

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertTrue(
            any(reason["field"] == "python.artifact" for reason in core["reasons"])
        )

    def test_false_capability_requires_installed_false(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      optional_feature: false\n"
        )
        self.write_receipt(
            "component-a",
            capabilities="  optional_feature: true\n",
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertEqual(
            result["components"][0]["reasons"][0],
            {
                "field": "capabilities.optional_feature",
                "required": False,
                "installed": True,
            },
        )

    def test_dependency_receipt_mismatch_is_incompatible(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("dependency-a")
        self.write_receipt(
            "component-a",
            dependencies=(
                "\n"
                "  dependency-a:\n"
                '    version: "0.9.0"\n'
                '    source_revision: "revision-old"\n'
            ),
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)
        fields = {
            reason["field"] for reason in result["components"][0]["reasons"]
        }

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("dependencies.dependency-a.version", fields)
        self.assertIn("dependencies.dependency-a.source_revision", fields)

    def test_aggregate_status_uses_actionable_priority(self) -> None:
        self.write_recipe(
            "  component-a:\n"
            "    capabilities:\n"
            "      available: true\n"
            "  missing-component:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt(
            "component-a",
            capabilities="  available: false\n",
        )

        result = foundation.inspect_foundation(self.recipe, self.prefix)

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertEqual(
            [component["status"] for component in result["components"]],
            ["INCOMPATIBLE", "MISSING"],
        )

    def build_catalog(self) -> dict[str, dict]:
        return {
            "hakoniwa-core-pro": {
                "source": "../hakoniwa-core-pro",
                "dependencies": [],
                "operations": ["doctor", "build", "install"],
            },
            "hakoniwa-pdu-endpoint": {
                "source": "../hakoniwa-pdu-endpoint",
                "dependencies": ["hakoniwa-core-pro"],
                "operations": ["doctor", "configure", "build", "install"],
            },
            "hakoniwa-pdu-bridge-core": {
                "source": "../hakoniwa-pdu-bridge-core",
                "dependencies": [
                    "hakoniwa-core-pro",
                    "hakoniwa-pdu-endpoint",
                ],
                "operations": ["doctor", "configure", "build", "install"],
            },
        }

    def test_dependency_order_uses_catalog_graph(self) -> None:
        order = foundation.dependency_order(
            ["hakoniwa-pdu-bridge-core"], self.build_catalog()
        )

        self.assertEqual(
            order,
            [
                "hakoniwa-core-pro",
                "hakoniwa-pdu-endpoint",
                "hakoniwa-pdu-bridge-core",
            ],
        )

    def test_core_free_endpoint_narrows_optional_core_dependency(self) -> None:
        requirements = {
            "hakoniwa-pdu-endpoint": {
                "capabilities": {
                    "tcp": True,
                    "hakoniwa_core": False,
                }
            }
        }

        order = foundation.dependency_order(
            ["hakoniwa-pdu-endpoint"],
            self.build_catalog(),
            requirements,
        )

        self.assertEqual(order, ["hakoniwa-pdu-endpoint"])

    def test_standalone_bridge_narrows_optional_core_dependency(self) -> None:
        requirements = {
            "hakoniwa-pdu-endpoint": {
                "capabilities": {"hakoniwa_core": False}
            },
            "hakoniwa-pdu-bridge-core": {
                "capabilities": {
                    "standalone_app": True,
                    "hakoniwa_app": False,
                }
            },
        }

        order = foundation.dependency_order(
            ["hakoniwa-pdu-bridge-core"],
            self.build_catalog(),
            requirements,
        )

        self.assertEqual(
            order,
            ["hakoniwa-pdu-endpoint", "hakoniwa-pdu-bridge-core"],
        )

    def test_plan_has_no_actions_when_foundation_is_satisfied(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("hakoniwa-core-pro")

        plan = foundation.create_build_plan(
            self.recipe, self.prefix, self.build_catalog(), self.root
        )

        self.assertEqual(plan["status"], "SATISFIED")
        self.assertEqual(plan["actions"], [])

    def test_isolated_sources_preserve_sibling_and_catalog_directory(self):
        from foundation_lib.plan import foundation_source

        self.write_recipe("  hakoniwa-core-pro:\n    capabilities:\n      available: true\n")
        catalog = self.build_catalog()
        catalog["hakoniwa-core-pro"]["source"] = "../different-name"
        pack = self.root / "pack"
        pack.mkdir()
        sibling = self.root / "different-name"
        sibling.mkdir()
        marker = sibling / "local.txt"
        marker.write_text("modified")
        isolated = self.root / "isolated"
        isolated.mkdir()
        def source():
            plan = foundation.create_build_plan(self.recipe, self.prefix, catalog, pack)
            return Path(plan["actions"][0]["source"])

        key = "HAKONIWA_FOUNDATION_SOURCE_ROOT"
        with mock.patch.dict(os.environ):
            os.environ.pop(key, None)
            self.assertEqual(source(), sibling.resolve())
            for bad in ("", "relative", str(isolated / "missing")):
                os.environ[key] = bad
                with self.assertRaisesRegex(foundation.FoundationError, key):
                    source()
            build = self.prefix.parent / "build"
            build.mkdir(exist_ok=True)
            os.environ[key] = str(build)
            with self.assertRaisesRegex(foundation.FoundationError, "overlaps"):
                source()
            os.environ[key] = str(isolated)
            target = isolated / sibling.name
            self.assertEqual(source(), target.resolve())
            self.assertFalse(target.exists())
            with self.assertRaises(foundation.FoundationError):
                foundation_source(pack, "../../escape")
            if os.name != "nt":
                target.symlink_to(sibling, target_is_directory=True)
                with self.assertRaisesRegex(foundation.FoundationError, "redirected"):
                    source()
        self.assertEqual(marker.read_text(), "modified")

    def test_plan_adds_dependencies_and_rebuilds_downstream(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-bridge-core:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        self.write_receipt("hakoniwa-pdu-endpoint")
        self.write_receipt("hakoniwa-pdu-bridge-core")

        plan = foundation.create_build_plan(
            self.recipe, self.prefix, self.build_catalog(), self.root
        )

        self.assertEqual(
            [action["component"] for action in plan["actions"]],
            [
                "hakoniwa-core-pro",
                "hakoniwa-pdu-endpoint",
                "hakoniwa-pdu-bridge-core",
            ],
        )
        self.assertEqual(plan["actions"][0]["reason"], "MISSING")
        self.assertIn("dependency rebuild", plan["actions"][1]["reason"])
        self.assertIn("dependency rebuild", plan["actions"][2]["reason"])

    def test_plan_blocks_unknown_without_overwriting_it(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      shared_memory: true\n"
        )
        binary = self.prefix / "bin" / "hako-cmd"
        binary.parent.mkdir(parents=True)
        binary.write_text("unmanaged install\n", encoding="utf-8")

        plan = foundation.create_build_plan(
            self.recipe, self.prefix, self.build_catalog(), self.root
        )

        self.assertEqual(plan["status"], "BLOCKED")
        self.assertEqual(plan["blocked"], ["hakoniwa-core-pro"])
        self.assertEqual(plan["actions"], [])

    def test_force_rebuilds_component_and_downstream_dependencies(self) -> None:
        self.write_recipe(
            "  hakoniwa-pdu-bridge-core:\n"
            "    capabilities:\n"
            "      available: true\n"
        )
        for component_id in (
            "hakoniwa-core-pro",
            "hakoniwa-pdu-endpoint",
            "hakoniwa-pdu-bridge-core",
        ):
            self.write_receipt(component_id)

        plan = foundation.create_build_plan(
            self.recipe,
            self.prefix,
            self.build_catalog(),
            self.root,
            {"hakoniwa-core-pro"},
        )

        self.assertEqual(
            [action["component"] for action in plan["actions"]],
            [
                "hakoniwa-core-pro",
                "hakoniwa-pdu-endpoint",
                "hakoniwa-pdu-bridge-core",
            ],
        )
        self.assertEqual(plan["actions"][0]["reason"], "FORCED")
        self.assertIn("dependency rebuild", plan["actions"][1]["reason"])

    def test_force_rejects_component_outside_recipe_dependency_closure(self) -> None:
        self.write_recipe(
            "  hakoniwa-core-pro:\n"
            "    capabilities:\n"
            "      available: true\n"
        )

        with self.assertRaisesRegex(
            foundation.FoundationError, "outside the Recipe dependency closure"
        ):
            foundation.create_build_plan(
                self.recipe,
                self.prefix,
                self.build_catalog(),
                self.root,
                {"hakoniwa-pdu-bridge-core"},
            )

    def test_core_build_uses_foundation_python_and_abi3_manifest(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-core-pro"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        # A Core PRO that accepts python.binding_mode (core-pro#129).
        hako.write_text('# test\nKEYS = {"binding_mode", "soabi"}\n', encoding="utf-8")
        (source / "hakoniwa-build.yaml").write_text(
            "version: 1\nlimits:\n  asset_num: 16\npython:\n  soabi: false\n"
            "validation:\n  tests: true\n",
            encoding="utf-8",
        )

        commands = foundation.component_commands(
            "hakoniwa-core-pro", source, ["build"], paths
        )

        command = commands[0]
        python_index = command.index("--python-executable") + 1
        expected_python = foundation.foundation_python_executable(
            paths.foundation_python
        )
        self.assertEqual(command[0], str(expected_python))
        self.assertEqual(command[python_index], str(expected_python))
        mmap_index = command.index("--core-mmap-dir") + 1
        self.assertEqual(command[mmap_index], paths.foundation_mmap.as_posix())
        self.assertNotIn("\\", command[mmap_index])
        manifest_index = command.index("--config") + 1
        manifest = Path(command[manifest_index])
        content = manifest.read_text(encoding="utf-8")
        self.assertIn("  binding_mode: abi3", content)
        self.assertNotIn("  soabi:", content)
        self.assertIn("  tests: false", manifest.read_text(encoding="utf-8"))

    def test_build_stops_after_failed_component_doctor(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-core-pro"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        hako.write_text("# test\n", encoding="utf-8")
        foundation_python = foundation.foundation_python_executable(
            paths.foundation_python
        )
        doctor = [str(foundation_python), "tools/hako.py", "doctor"]
        build = [str(foundation_python), "tools/hako.py", "build"]
        plan = {
            "blocked": [],
            "recipe": str(self.recipe),
            "actions": [
                {
                    "component": "hakoniwa-core-pro",
                    "source": str(self.root / "hakoniwa-core-pro"),
                    "operations": ["doctor", "build"],
                    "requirements": {},
                }
            ],
        }
        python_contract = {
            "version": "3.12.0",
            "soabi": "cpython-312-test",
        }

        with mock.patch.object(
            foundation,
            "ensure_foundation_python",
            return_value=(foundation_python, python_contract),
        ), mock.patch.object(
            foundation, "install_workspace_python_bootstrap"
        ), mock.patch.object(
            foundation, "prepare_workspace"
        ), mock.patch.object(
            foundation, "component_commands", return_value=[doctor, build]
        ), mock.patch.object(
            foundation.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(doctor, 1),
        ) as run:
            with self.assertRaisesRegex(
                foundation.FoundationError,
                "hakoniwa-core-pro command failed with exit code 1",
            ):
                foundation.execute_build_plan(plan, paths)

        run.assert_called_once_with(
            doctor,
            cwd=source,
            check=False,
        )

    def test_build_source_validation_fails_before_bootstrap_with_recipe_hint(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "missing-core"
        plan = {
            "blocked": [],
            "recipe": str(self.recipe),
            "actions": [
                {
                    "component": "hakoniwa-core-pro",
                    "source": str(source),
                    "operations": ["doctor", "build", "install"],
                    "requirements": {},
                }
            ],
        }

        with mock.patch.object(foundation, "ensure_foundation_python") as bootstrap:
            with self.assertRaisesRegex(
                foundation.FoundationError, "Foundation source is missing"
            ) as raised:
                foundation.execute_build_plan(plan, paths)

        bootstrap.assert_not_called()
        self.assertIn("recipe.py configure", str(raised.exception))

    def test_direct_foundation_plan_rejects_missing_source(self) -> None:
        source = self.root / "missing-core"
        plan = {
            "blocked": [],
            "recipe": str(self.recipe),
            "actions": [
                {
                    "component": "hakoniwa-core-pro",
                    "source": str(source),
                    "operations": ["build"],
                    "requirements": {},
                }
            ],
        }
        stderr = io.StringIO()

        with mock.patch.object(foundation, "warn_if_workspace_invalid"):
            with mock.patch.object(foundation, "load_build_catalog", return_value={}):
                with mock.patch.object(
                    foundation, "create_build_plan", return_value=plan
                ):
                    with mock.patch.object(foundation.sys, "stderr", stderr):
                        result = foundation.main(
                            ["plan", "--recipe", str(self.recipe)]
                        )

        self.assertEqual(result, 2)
        self.assertIn("recipe.py configure", stderr.getvalue())

    def test_normalize_core_config_repairs_unescaped_windows_path(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        config = paths.foundation_config / "cpp_core_config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        windows_path = paths.foundation_mmap.as_posix()
        config.write_text(
            '{\n  "shm_type": "mmap",\n'
            f'  "core_mmap_path": "{windows_path.replace("/", chr(92))}",\n'
            '  "asset_timeout_usec": 600000000\n}\n',
            encoding="utf-8",
        )

        with mock.patch.object(foundation.platform, "system", return_value="Windows"):
            foundation.normalize_core_config_for_windows(config, paths.foundation_mmap)

        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(data["core_mmap_path"], windows_path)

    def test_normalize_core_config_preserves_valid_escaped_windows_path(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        config = paths.foundation_config / "cpp_core_config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        windows_path = paths.foundation_mmap.as_posix()
        config.write_text(
            json.dumps({"shm_type": "mmap", "core_mmap_path": windows_path.replace("/", "\\")}),
            encoding="utf-8",
        )

        with mock.patch.object(foundation.platform, "system", return_value="Windows"):
            foundation.normalize_core_config_for_windows(config, paths.foundation_mmap)

        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(data["core_mmap_path"], windows_path)

    def test_core_runtime_config_inspection_rejects_invalid_json(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        config = paths.foundation_config / "cpp_core_config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(
            '{"core_mmap_path": "C:\\project\\broken"}',
            encoding="utf-8",
        )

        result = foundation.inspect_core_runtime_config(paths.install_prefix)

        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("not valid JSON", result["reason"])

    def test_core_runtime_config_inspection_accepts_managed_mmap(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        config = paths.foundation_config / "cpp_core_config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(
            json.dumps({"core_mmap_path": paths.foundation_mmap.as_posix()}),
            encoding="utf-8",
        )

        result = foundation.inspect_core_runtime_config(paths.install_prefix)

        self.assertEqual(result["status"], "SATISFIED")
        self.assertEqual(result["core_mmap_path"], paths.foundation_mmap.as_posix())

    def test_component_commands_keep_shared_python_before_endpoint_cffi(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-pdu-endpoint"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        hako.write_text("# test\n", encoding="utf-8")

        commands = foundation.component_commands(
            "hakoniwa-pdu-endpoint",
            source,
            ["doctor", "configure", "build", "install"],
            paths,
        )

        self.assertEqual([command[-1] for command in commands], [
            "doctor",
            "configure",
            "build",
            "install",
        ])
        for command in commands:
            venv_index = command.index("--python-venv") + 1
            self.assertEqual(
                command[venv_index], str(paths.install_prefix / "python")
            )
            state_index = command.index("--state-dir") + 1
            self.assertEqual(
                command[state_index],
                str(paths.foundation_root / "state" / "hakoniwa-pdu-endpoint"),
            )
        manifest = paths.foundation_build / "hakoniwa-pdu-endpoint.yaml"
        content = manifest.read_text(encoding="utf-8")
        self.assertIn(f"hakoniwa_core_root: {json.dumps(str(paths.install_prefix))}", content)
        self.assertIn("  python: true", content)

    def test_core_free_endpoint_manifest_disables_core_and_python(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-pdu-endpoint"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        hako.write_text("# test\n", encoding="utf-8")

        commands = foundation.component_commands(
            "hakoniwa-pdu-endpoint",
            source,
            ["doctor", "build", "install"],
            paths,
            {
                "capabilities": {
                    "tcp": True,
                    "hakoniwa_core": False,
                }
            },
        )

        manifest = paths.foundation_build / "hakoniwa-pdu-endpoint.yaml"
        content = manifest.read_text(encoding="utf-8")
        self.assertIn("  hakoniwa_core: false", content)
        self.assertIn("  python: false", content)
        self.assertIn('  hakoniwa_core_root: ""', content)
        self.assertTrue(all("--python-venv" not in command for command in commands))

    def test_standalone_bridge_manifest_disables_core_app(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-pdu-bridge-core"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        hako.write_text("# test\n", encoding="utf-8")

        foundation.component_commands(
            "hakoniwa-pdu-bridge-core",
            source,
            ["doctor"],
            paths,
        )

        manifest = paths.foundation_build / "hakoniwa-pdu-bridge-core.yaml"
        legacy_content = manifest.read_text(encoding="utf-8")
        self.assertIn("  standalone_app: false", legacy_content)
        self.assertIn("  hakoniwa_app: true", legacy_content)
        self.assertIn("  monitor: false", legacy_content)
        self.assertIn(
            f"  hakoniwa_core_root: {json.dumps(str(paths.install_prefix))}",
            legacy_content,
        )

        foundation.component_commands(
            "hakoniwa-pdu-bridge-core",
            source,
            ["doctor", "build", "install"],
            paths,
            {
                "capabilities": {
                    "standalone_app": True,
                    "hakoniwa_app": False,
                    "monitor": False,
                }
            },
        )

        content = manifest.read_text(encoding="utf-8")
        self.assertIn("  standalone_app: true", content)
        self.assertIn("  hakoniwa_app: false", content)
        self.assertIn("  monitor: false", content)
        self.assertIn('  hakoniwa_core_root: ""', content)

    def test_zenoh_topology_manifests_use_optional_core_free_graph(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        tutorial = self.root / "zenoh-tutorial"
        viewer = self.root / "hakoniwa-zenoh-topology-viewer"
        for source in (tutorial, viewer):
            hako = source / "tools" / "hako.py"
            hako.parent.mkdir(parents=True)
            hako.write_text("# test\n", encoding="utf-8")

        zenoh_commands = foundation.component_commands(
            "zenoh-c", tutorial, ["doctor", "configure", "build", "install", "smoke"], paths
        )
        zenoh_manifest = (paths.foundation_build / "zenoh-c.yaml").read_text(encoding="utf-8")
        self.assertIn("  unstable_api: true", zenoh_manifest)
        self.assertIn("  shared_memory: false", zenoh_manifest)
        self.assertIn("  in_source_tree: true", zenoh_manifest)
        self.assertEqual([command[-1] for command in zenoh_commands], [
            "doctor", "configure", "build", "install", "smoke"
        ])

        viewer_commands = foundation.component_commands(
            "hakoniwa-zenoh-topology-viewer",
            viewer,
            ["doctor", "build", "test", "install", "smoke"],
            paths,
        )
        viewer_manifest = (
            paths.foundation_build / "hakoniwa-zenoh-topology-viewer.yaml"
        ).read_text(encoding="utf-8")
        self.assertIn(f"  zenohc_root: {json.dumps(str(paths.install_prefix))}", viewer_manifest)
        self.assertIn(f"  pdu_endpoint_root: {json.dumps(str(paths.install_prefix))}", viewer_manifest)
        self.assertIn(
            f"  pdu_registry_root: {json.dumps(str(viewer.parent / 'hakoniwa-pdu-registry'))}",
            viewer_manifest,
        )
        self.assertEqual([command[-1] for command in viewer_commands], [
            "doctor", "build", "test", "install", "smoke"
        ])
        self.assertTrue(all("--state-dir" in command for command in viewer_commands))

    def test_rpc_commands_install_python_into_foundation_venv(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "hakoniwa-pdu-rpc"
        hako = source / "tools" / "hako.py"
        hako.parent.mkdir(parents=True)
        hako.write_text("# test\n", encoding="utf-8")

        commands = foundation.component_commands(
            "hakoniwa-pdu-rpc",
            source,
            ["doctor", "build", "install"],
            paths,
        )

        for command in commands:
            index = command.index("--python-venv") + 1
            self.assertEqual(command[index], str(paths.foundation_python))

    def test_athrill_manifest_enables_required_exdev_on_windows(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "athrill-target-v850e2m"
        source.mkdir()

        with mock.patch.object(
            foundation, "load_foundation_toolchain",
            return_value={"vcpkg_root": "C:/project/vcpkg"},
        ):
            manifest = foundation.write_component_manifest(
                "athrill-target-v850e2m",
                source,
                paths,
                {
                    "capabilities": {
                        "exdev": True,
                        "mros": False,
                        "vdev": False,
                    }
                },
            )

        self.assertIsNotNone(manifest)
        content = manifest.read_text(encoding="utf-8")
        self.assertIn("  exdev: true", content)
        self.assertIn("  mros: false", content)
        self.assertIn("  vdev: false", content)

    def test_athrill_stm32_manifest_maps_features_and_sibling_sources(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "athrill-target-stm32"
        source.mkdir()

        with mock.patch.object(
            foundation, "load_foundation_toolchain", return_value={}
        ):
            manifest = foundation.write_component_manifest(
                "athrill-target-stm32",
                source,
                paths,
                {
                    "capabilities": {
                        "exdev": True,
                        "jit": True,
                        "tick_skip": True,
                        "gdb_rsp": True,
                        "hakoniwa": False,
                    }
                },
            )

        self.assertIsNotNone(manifest)
        content = manifest.read_text(encoding="utf-8")
        for feature in (
            "  exdev: true",
            "  jit: true",
            "  tick_skip: true",
            "  gdb_rsp: true",
            "  hakoniwa: false",
        ):
            self.assertIn(feature, content)
        for key, sibling in (
            ("athrill_root", "athrill"),
            ("athrill_arm_common_root", "athrill-arm-common"),
            ("athrill_device_root", "athrill-device"),
            ("sljit_root", "sljit"),
        ):
            self.assertIn(
                f"  {key}: {json.dumps(str(source.parent / sibling))}", content
            )

    def test_athrill_esp32_manifests_use_only_target_keys_and_restore_local_sources(self) -> None:
        from foundation_lib.update import previous_local_sources
        from native_runtime import load_simple_yaml

        paths = foundation.resolve_workspace(self.root, "test")
        common = {
            "ATHRILL_ROOT": str(self.root / "core"),
            "ATHRILL_DEVICE_ROOT": str(self.root / "devices"),
            "LIBYAML_ROOT": str(self.root / "yaml"),
        }
        cases = (
            ("athrill-target-riscv", {"chip": "esp32c3"}, ("jit",),
             {**common, "SLJIT_ROOT": str(self.root / "jit")}),
            ("athrill-target-xtensa", {}, ("multi_instance", "jit"),
             {**common, "SLJIT_ROOT": str(self.root / "jit")}),
        )
        for component, chip, features, sources in cases:
            for enabled in (True, False):
                with self.subTest(component=component, enabled=enabled):
                    required = {} if enabled else {"capabilities": dict.fromkeys(features, False)}
                    manifest = foundation.write_component_manifest(
                        component, self.root / component, paths, required, local_sources=sources
                    )
                    self.assertEqual(load_simple_yaml(manifest), {
                        "version": 1,
                        "build": {
                            **chip, "type": "Release", "parallel": 0,
                            "dir": json.dumps(str(paths.foundation_build / component)),
                        },
                        "features": dict.fromkeys(features, enabled),
                        "validation": {"tests": True},
                        "paths": {key.lower(): json.dumps(value) for key, value in sources.items()},
                    })
                    self.assertEqual(previous_local_sources(paths, component), sources)

    def test_athrill_libyaml_source_builds_with_zig_on_windows_and_needs_no_vcpkg(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        from foundation_lib import build, runtime

        for component, wanted in (
            ("athrill-target-stm32", {"libyaml_source": True}),
            ("athrill-target-armv8a", {}),
            ("athrill-target-riscv", {}),
            ("athrill-target-xtensa", {}),
        ):
            source = self.root / component
            source.mkdir()
            required = {component: {"capabilities": wanted}}
            for system, toolchain in (("Windows", "zig"), ("Darwin", "auto"), ("Linux", "auto")):
                with self.subTest(component=component, system=system), \
                        mock.patch.object(build.platform, "system", return_value=system), \
                        mock.patch.object(build, "load_foundation_toolchain", return_value={}):
                    content = foundation.write_component_manifest(
                        component, source, paths, required[component]
                    ).read_text(encoding="utf-8")
                    self.assertIn(f"  libyaml_root: {json.dumps(str(self.root / 'libyaml'))}", content)
                    if component == "athrill-target-stm32":
                        self.assertIn(f"  toolchain: {toolchain}\n", content)
                        self.assertIn('  vcpkg_root: ""', content)
                    self.assertIsNone(runtime.inspect_foundation_toolchain(
                        self.root / "recipe.yaml", self.root / "install", required
                    ))

    def test_athrill_stm32_without_libyaml_source_still_needs_vcpkg_on_windows(self) -> None:
        from foundation_lib import runtime

        with mock.patch.object(runtime.platform, "system", return_value="Windows"):
            found = runtime.inspect_foundation_toolchain(
                self.root / "recipe.yaml", self.root / "install", {"athrill-target-stm32": {"capabilities": {"jit": True}}}
            )
        self.assertEqual((found["status"], found["required_by"]), ("MISSING", ["athrill-target-stm32"]))

    def test_athrill_device_manifest_resolves_core_and_component_split(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "athrill-device"
        source.mkdir()

        manifest = foundation.write_component_manifest(
            "athrill-device",
            source,
            paths,
            {
                "capabilities": {
                    "hakotime_static": True,
                    "hakotime_shared": False,
                    "hakopdu_ev3": True,
                }
            },
        )

        self.assertIsNotNone(manifest)
        content = manifest.read_text(encoding="utf-8")
        self.assertIn("  hakotime: false", content)
        self.assertIn("  hakopdu_ev3: true", content)
        self.assertIn(f"  hakoniwa_core_root: {json.dumps(str(paths.install_prefix))}", content)
        self.assertIn(f"  athrill_root: {json.dumps(str(source.parent / 'athrill'))}", content)

    def test_athrill_device_does_not_require_saved_vcpkg_toolchain(self) -> None:
        paths = foundation.resolve_workspace(self.root, "test")
        source = self.root / "athrill-device"
        source.mkdir()

        with mock.patch.object(
            foundation,
            "load_foundation_toolchain",
            side_effect=AssertionError("vcpkg must not be inspected"),
        ):
            manifest = foundation.write_component_manifest(
                "athrill-device", source, paths, {}
            )

        self.assertIsNotNone(manifest)


if __name__ == "__main__":
    unittest.main()
