#!/usr/bin/env python3
"""The Foundation toolchain selection of Zig on Windows."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS_DIR), str(TOOLS_DIR.parent / "foundation" / "python")]
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

import foundation  # noqa: E402
import hakoniwa_foundation_consumer as consumer  # noqa: E402
from foundation_lib import windows_preflight  # noqa: E402

CORE = "hakoniwa-core-pro"
ENDPOINT = "hakoniwa-pdu-endpoint"
RPC = "hakoniwa-pdu-rpc"
BRIDGE = "hakoniwa-pdu-bridge-core"


class FoundationZigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.paths = foundation.resolve_workspace(self.root, "test-recipe")
        self.boost = self.root / "boost"
        (self.boost / "boost").mkdir(parents=True)
        for name in ("asio.hpp", "beast.hpp"):
            (self.boost / "boost" / name).touch()
        self.recipe = self.root / "test-recipe.yaml"
        self.enterContext(mock.patch.object(foundation.platform, "system", return_value="Windows"))
        self.enterContext(mock.patch.object(foundation, "repository_root", return_value=self.root))
        self.enterContext(mock.patch.object(foundation, "warn_if_workspace_invalid"))

    def select(self, *options: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = foundation.main(["toolchain", "--recipe-id", "test-recipe", *options])
        return code, output.getvalue()

    def select_zig(self) -> None:
        code, output = self.select("--zig", "--boost-include-dir", str(self.boost))
        self.assertEqual(code, 0, output)

    def make_vcpkg(self) -> Path:
        vcpkg = self.root / "vcpkg"
        (vcpkg / "scripts/buildsystems").mkdir(parents=True)
        (vcpkg / "scripts/buildsystems/vcpkg.cmake").touch()
        (vcpkg / "vcpkg.exe").touch()
        return vcpkg

    def write_receipt(self, component: str, toolchain: str) -> None:
        path = self.paths.install_prefix / f"share/hakoniwa/receipts/{component}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'platform:\n  toolchain: "{toolchain}"\n', encoding="utf-8")

    def make_core(self, *, zig: bool = True) -> Path:
        source = self.root / CORE
        (source / "cmake/zig").mkdir(parents=True)
        (source / "hakoniwa-build.yaml").write_text(
            "version: 1\n\nbuild:\n  toolchain: auto\n\npython:\n  binding_mode: abi3\n",
            encoding="utf-8",
        )
        if zig:
            (source / "cmake/zig/zig-windows.cmake").touch()
        return source

    def manifest(self, component: str, capabilities: dict | None = None) -> str:
        source = self.root / component
        source.mkdir(exist_ok=True)
        path = foundation.write_component_manifest(
            component, source, self.paths, {"capabilities": capabilities or {}}
        )
        return path.read_text(encoding="utf-8")

    def inspect(self, requirements: dict) -> dict:
        return foundation.inspect_foundation_toolchain(
            self.recipe, self.paths.install_prefix, requirements
        )

    def test_selection_is_persisted(self) -> None:
        self.select_zig()
        self.assertEqual(
            foundation.load_foundation_toolchain(self.paths),
            {"toolchain": "zig", "boost_include_dir": str(self.boost)},
        )

    def test_selection_is_rejected_without_boost_or_outside_windows(self) -> None:
        for options, message in (
            (("--zig",), "used together"),
            (("--vcpkg-root", "x", "--boost-include-dir", str(self.boost)), "used together"),
            (("--zig", "--boost-include-dir", str(self.root)), "boost/asio.hpp"),
        ):
            with self.subTest(options=options):
                code, output = self.select(*options)
                self.assertEqual(code, 2)
                self.assertIn(message, output)
        with mock.patch.object(foundation.platform, "system", return_value="Linux"):
            code, output = self.select("--zig", "--boost-include-dir", str(self.boost))
        self.assertEqual(code, 2)
        self.assertIn("for Windows", output)
        self.assertFalse(foundation.foundation_toolchain_path(self.paths).exists())

    def test_a_foundation_keeps_the_compiler_of_its_first_build(self) -> None:
        zig = ("--zig", "--boost-include-dir", str(self.boost))
        vcpkg = ("--vcpkg-root", str(self.make_vcpkg()))
        for component in (CORE, ENDPOINT, RPC, BRIDGE):
            for built, same, other in (
                ("C:/VS/bin/cl.exe", vcpkg, zig),
                ("zig", zig, vcpkg),
            ):
                with self.subTest(component=component, built=built):
                    self.write_receipt(component, built)
                    self.assertEqual(self.select(*same)[0], 0)
                    before = foundation.load_foundation_toolchain(self.paths)
                    code, output = self.select(*other)
                    self.assertEqual(code, 2)
                    self.assertIn(component, output)
                    self.assertEqual(foundation.load_foundation_toolchain(self.paths), before)
            (self.paths.install_prefix / f"share/hakoniwa/receipts/{component}.yaml").unlink()

    def test_manifests_select_zig(self) -> None:
        self.select_zig()
        self.make_core()
        self.assertIn("  toolchain: zig\n", self.manifest(CORE))
        endpoint = self.manifest(ENDPOINT, {"hakoniwa_core": True})
        self.assertIn("  toolchain: zig\n", endpoint)
        self.assertIn(f"  boost_include_dir: {json.dumps(str(self.boost))}\n", endpoint)
        self.assertIn('  vcpkg_root: ""\n', endpoint)
        self.assertIn("  python: false\n", endpoint)
        self.assertIn("  python_import: false\n", endpoint)
        for component in (RPC, BRIDGE):
            with self.subTest(component=component):
                manifest = self.manifest(component)
                self.assertIn("  toolchain: zig\n", manifest)
                self.assertIn(f"  boost_include_dir: {json.dumps(str(self.boost))}\n", manifest)
                self.assertIn('  vcpkg_root: ""\n', manifest)

    def test_manifests_without_zig_do_not_have_its_keys(self) -> None:
        # Older checkouts of Core and Endpoint reject keys that they do not know.
        self.select("--vcpkg-root", str(self.make_vcpkg()))
        self.make_core()
        self.assertIn("  toolchain: auto\n", self.manifest(CORE))
        for component in (ENDPOINT, RPC, BRIDGE):
            with self.subTest(component=component):
                manifest = self.manifest(component)
                self.assertNotIn("toolchain:", manifest)
                self.assertNotIn("boost_include_dir", manifest)
        self.assertIn("  python: true\n", self.manifest(ENDPOINT))

    def test_core_without_zig_support_is_rejected(self) -> None:
        self.select_zig()
        self.make_core(zig=False)
        with self.assertRaisesRegex(foundation.FoundationError, "cannot be built with Zig"):
            self.manifest(CORE)

    def test_endpoint_command_has_no_python_environment(self) -> None:
        self.select_zig()
        source = self.root / ENDPOINT
        (source / "tools").mkdir(parents=True)
        (source / "tools/hako.py").touch()
        for capabilities, expected in (({}, False), ({"python_binding": True}, True)):
            with self.subTest(capabilities=capabilities):
                command = foundation.component_commands(
                    ENDPOINT, source, ["build"], self.paths, {"capabilities": capabilities}
                )[0]
                self.assertEqual("--python-venv" in command, expected)

    def test_inspection_names_what_zig_cannot_build(self) -> None:
        self.select_zig()
        result = self.inspect({CORE: {}, ENDPOINT: {"capabilities": {"hakoniwa_core": True}}, RPC: {}, BRIDGE: {}})
        self.assertEqual(result["status"], "SATISFIED")
        for requirements, reason in (
            ({"athrill-target-v850e2m": {}}, "athrill-target-v850e2m cannot be built"),
            ({ENDPOINT: {"capabilities": {"python_binding": True}}}, "python_binding"),
            ({ENDPOINT: {"capabilities": {"core_free_runtime": True}}}, "without Core"),
        ):
            with self.subTest(reason=reason):
                result = self.inspect(requirements)
                self.assertEqual(result["status"], "INCOMPATIBLE")
                self.assertIn(reason, result["reason"])
                self.assertIn("--vcpkg-root", result["remediation"])

    def test_lost_boost_directory_is_reported(self) -> None:
        self.select_zig()
        (self.boost / "boost/beast.hpp").unlink()
        result = self.inspect({ENDPOINT: {}})
        self.assertEqual(result["status"], "INCOMPATIBLE")
        self.assertIn("boost/beast.hpp", result["reason"])

    def test_preflight_needs_no_visual_studio(self) -> None:
        self.select_zig()
        for missing in (None, "ninja"):
            output = io.StringIO()
            with self.subTest(missing=missing), mock.patch.object(
                windows_preflight, "load_foundation_requirements", return_value={CORE: {}, ENDPOINT: {}}
            ), mock.patch.object(
                windows_preflight, "repository_root", return_value=TOOLS_DIR.parent
            ), mock.patch.object(
                windows_preflight.shutil,
                "which",
                side_effect=lambda tool: tool if tool in {"cmake", "zig", "ninja"} - {missing} else None,
            ), mock.patch.dict(windows_preflight.os.environ, {}, clear=True), contextlib.redirect_stdout(output):
                code = windows_preflight.run_preflight(self.recipe, self.paths.install_prefix, True)
                errors = json.loads(output.getvalue())["errors"]
                self.assertEqual(code, 1 if missing else 0)
                self.assertEqual(errors, [f"Missing on PATH: {missing}."] if missing else [])

    def test_consumer_gets_the_toolchain_of_core(self) -> None:
        self.select_zig()
        args = consumer.cmake_consumer_args(self.paths, platform_name="win32", architecture="x64")
        toolchain = self.paths.install_prefix / "share/hakoniwa/cmake/zig/zig-windows.cmake"
        self.assertIn(f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}", args)
        self.assertIn(f"-DHAKO_BOOST_INCLUDE_DIR={self.boost.as_posix()}", args)
        self.assertFalse(any("VCPKG" in arg for arg in args))


if __name__ == "__main__":
    unittest.main()
