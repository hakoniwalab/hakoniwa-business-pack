"""Regression tests for explicit Foundation update (no native build needed)."""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace

isolate_from_active_workspace()

import foundation
from foundation_lib import update
from foundation_lib.runtime import FoundationError


class FoundationUpdateTest(unittest.TestCase):
    def test_update_cli_options(self):
        args = foundation.build_parser().parse_args(
            ["update", "--recipe", "test.yaml", "--force", update.CORE,
             "--dry-run", "--consumer-dir", "other"]
        )
        self.assertEqual(args.force, [update.CORE])
        self.assertTrue(args.dry_run)
        self.assertEqual(args.consumer_dir, [Path("other")])

    def test_receipt_dependents_and_profile_are_preserved(self):
        core, endpoint, python, bridge = (
            update.CORE, "hakoniwa-pdu-endpoint", "hakoniwa-pdu-python",
            "hakoniwa-pdu-bridge-core",
        )
        components = {
            core: {"dependencies": []},
            endpoint: {"dependencies": [core]},
            python: {"dependencies": [core]},
            bridge: {"dependencies": [endpoint, core]},
            "unrelated": {"dependencies": []},
        }
        receipts = {
            core: {"dependencies": {}, "capabilities": {"core_shared": True},
                   "build_limits": {"asset_num": 128}},
            endpoint: {"dependencies": {core: {}}, "capabilities": {"hakoniwa_core": True}},
            python: {"dependencies": {core: {}}},
            bridge: {"dependencies": {endpoint: {}, core: {}}},
            "unrelated": {"dependencies": {}},
        }
        api = SimpleNamespace(
            load_foundation_requirements=lambda _: {core: {"capabilities": {"python_binding": True}}},
            dependency_order=foundation.dependency_order,
        )
        req = update.update_requirements(api, Path("camera.yaml"), components, receipts)
        self.assertEqual(set(req), {core, endpoint, python, bridge})
        self.assertTrue(req[core]["capabilities"]["core_shared"])
        self.assertEqual(req[core]["build_limits"]["asset_num"]["min"], 128)
        order = api.dependency_order(list(req), components, req)
        self.assertLess(order.index(core), order.index(endpoint))
        self.assertLess(order.index(endpoint), order.index(bridge))

    def test_conflicting_profile_is_rejected(self):
        with self.assertRaises(FoundationError):
            update._merge_installed_profile(
                update.CORE, {"capabilities": {"core_shared": False}},
                {"capabilities": {"core_shared": True}},
            )

    def test_changed_revision_forces_existing_dependency_plan(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            paths = SimpleNamespace(business_pack_root=root, install_prefix=root / "install")
            core = update.CORE
            components = {core: {"dependencies": [], "source": core}}
            receipts = {core: {"component": {"source_revision": "a" * 40}, "dependencies": {}}}
            action = {"component": core, "source": str(root / core), "reason": "FORCED"}
            api = SimpleNamespace(
                load_foundation_requirements=lambda _: {core: {}},
                dependency_order=foundation.dependency_order,
                create_build_plan=mock.Mock(return_value={"actions": [action]}),
            )
            with mock.patch.object(update, "installed_receipts", return_value=receipts), \
                 mock.patch.object(update, "source_revision", return_value="b" * 40), \
                 mock.patch.object(update, "_git", return_value=""):
                plan = update.make_update_plan(api, root / "recipe.yaml", paths, components, set())
            self.assertEqual(api.create_build_plan.call_args.args[-1], {core})
            self.assertIn("source revision changed", plan["actions"][0]["reason"])
            self.assertTrue(plan["update"])

    def test_update_preserves_implicit_device_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            paths = foundation.resolve_workspace(root, "test")
            source = root / "sources"
            source.mkdir()
            device = "athrill-device"
            core = update.CORE
            components = {
                core: {"dependencies": [], "source": "../" + core},
                device: {"dependencies": [core], "source": "../" + device},
            }
            receipts = {
                name: {"component": {"source_revision": "a" * 40},
                       "dependencies": {core: {}} if name == device else {}}
                for name in components
            }
            previous = {"ATHRILL_ROOT": str(root / "custom athrill")}
            manifest = foundation.write_component_manifest(
                device, source / device, paths, local_sources=previous
            )
            action = {"component": device, "source": str(source / device)}
            api = SimpleNamespace(
                load_foundation_requirements=lambda _: {core: {}},
                dependency_order=foundation.dependency_order,
                create_build_plan=mock.Mock(return_value={"actions": [action]}),
            )
            with mock.patch.dict(os.environ, {"HAKONIWA_FOUNDATION_SOURCE_ROOT": str(source)}), \
                 mock.patch.object(update, "installed_receipts", return_value=receipts), \
                 mock.patch.object(update, "source_revision", return_value="b" * 40), \
                 mock.patch.object(update, "has_tracked_changes", return_value=False):
                plan = update.make_update_plan(api, root / "core.yaml", paths, components, set())
                self.assertEqual(plan["actions"][0]["local_sources"], previous)
                manifest.unlink()
                with self.assertRaisesRegex(FoundationError, "missing local inputs"):
                    update.make_update_plan(api, root / "core.yaml", paths, components, set())

    def test_update_preserves_device_override_without_source_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            paths = foundation.resolve_workspace(root, "test")
            device = "athrill-device"
            core = update.CORE
            components = {
                core: {"dependencies": [], "source": "../" + core},
                device: {"dependencies": [core], "source": "../" + device},
            }
            receipts = {
                name: {"component": {"source_revision": "a" * 40},
                       "dependencies": {core: {}} if name == device else {}}
                for name in components
            }
            source = root / device
            previous = {"ATHRILL_ROOT": str(root / "custom athrill")}
            manifest = foundation.write_component_manifest(
                device, source, paths, local_sources=previous
            )
            api = SimpleNamespace(
                load_foundation_requirements=lambda _: {core: {}},
                dependency_order=foundation.dependency_order,
                create_build_plan=mock.Mock(
                    side_effect=lambda *_a, **_k: {"actions": [{"component": device, "source": str(source)}]}
                ),
            )
            environ = {k: v for k, v in os.environ.items() if k != "HAKONIWA_FOUNDATION_SOURCE_ROOT"}
            with mock.patch.dict(os.environ, environ, clear=True), \
                 mock.patch.object(update, "installed_receipts", return_value=receipts), \
                 mock.patch.object(update, "source_revision", return_value="b" * 40), \
                 mock.patch.object(update, "has_tracked_changes", return_value=False):
                plan = update.make_update_plan(api, root / "core.yaml", paths, components, set())
                self.assertEqual(plan["actions"][0]["local_sources"], previous)
                # A missing manifest keeps the earlier sibling default instead of failing.
                manifest.unlink()
                plan = update.make_update_plan(api, root / "core.yaml", paths, components, set())
                self.assertEqual(plan["actions"][0]["local_sources"], {})

    def test_build_tree_cannot_hold_isolated_checkout(self):
        from foundation_lib.plan import check_source_location

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            paths = foundation.resolve_workspace(root, "test")
            target = paths.foundation_build / update.CORE
            (target / ".git").mkdir(parents=True)
            untracked = target / "notes"
            untracked.write_text("local")
            for danger in (target, target / "nested", paths.foundation_root, paths.install_prefix):
                with self.assertRaisesRegex(FoundationError, "overlaps"):
                    check_source_location(danger, paths.install_prefix)
            with self.assertRaisesRegex(FoundationError, "Git checkout"):
                update.clean_build_tree(paths, update.CORE)
            self.assertEqual(untracked.read_text(), "local")

    def test_clean_build_tree_only_removes_owned_component(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            build = root / "build"
            target = build / update.CORE
            target.mkdir(parents=True)
            (target / "CMakeCache.txt").touch()
            (build / "other").mkdir()
            (root / "install").mkdir()
            paths = SimpleNamespace(foundation_root=root, foundation_build=build)
            update.clean_build_tree(paths, update.CORE)
            self.assertFalse(target.exists())
            self.assertTrue((build / "other").is_dir())
            self.assertTrue((root / "install").is_dir())
            with self.assertRaises(FoundationError):
                update.clean_build_tree(paths, "../install")

    def test_dll_copy_comparison_reports_mismatch_without_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            prefix = root / "install"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin/shakoc.dll").write_bytes(b"new")
            consumer = root / "consumer"
            (consumer / "old").mkdir(parents=True)
            (consumer / "current").mkdir()
            old = consumer / "old/ShakoC.DLL"
            old.write_bytes(b"old")
            (consumer / "current/shakoc.dll").write_bytes(b"new")
            result = update.stale_dll_copies(prefix, [consumer])
            self.assertEqual([path for path, _ in result], [old.resolve()])
            self.assertEqual(old.read_bytes(), b"old")

    def test_dll_copy_comparison_includes_core_endpoint_and_receipt_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            prefix = root / "install"
            (prefix / "bin").mkdir(parents=True)
            receipt_dir = prefix / "share/hakoniwa/receipts"
            receipt_dir.mkdir(parents=True)
            (receipt_dir / "example.yaml").write_text(
                "artifacts:\n  - path: bin/custom_native.dll\n    kind: library\n",
                encoding="utf-8",
            )
            consumer = root / "consumer"
            consumer.mkdir()
            names = ["assets.dll", "hakoniwa_pdu_endpoint.dll",
                     "hakoniwa_pdu_endpoint_core_callback.dll", "custom_native.dll"]
            for name in names:
                (prefix / "bin" / name).write_bytes(b"new")
                (consumer / name.upper()).write_bytes(b"old")
            missing = "hakoniwa_pdu_endpoint_core_polling.dll"
            (consumer / missing).write_bytes(b"old")
            # Unrelated DLLs with no declared Foundation ownership are ignored.
            (prefix / "bin/unrelated.dll").write_bytes(b"new")
            (consumer / "unrelated.dll").write_bytes(b"old")
            warnings = dict(update.stale_dll_copies(prefix, [consumer]))
            self.assertEqual(
                {path.name.lower() for path in warnings}, set(names) | {missing}
            )
            self.assertIn("no unique", warnings[consumer / missing])
            for name in names:
                self.assertEqual((consumer / name.upper()).read_bytes(), b"old")

    def test_conflicting_canonical_dlls_are_not_silently_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            prefix = root / "install"
            for name in ("bin", "lib"):
                (prefix / name).mkdir(parents=True)
                (prefix / name / "assets.dll").write_bytes(name.encode())
            consumer = root / "consumer"
            consumer.mkdir()
            dll = consumer / "assets.dll"
            dll.write_bytes(b"bin")
            self.assertIn("no unique", dict(update.stale_dll_copies(prefix, [consumer]))[dll])

    def test_dry_run_does_not_execute_or_reconcile(self):
        api = SimpleNamespace(
            validate_build_plan_sources=mock.Mock(), print_build_plan=mock.Mock(),
            execute_build_plan=mock.Mock(),
        )
        args = argparse.Namespace(dry_run=True, force=[], consumer_dir=[])
        paths = SimpleNamespace()
        with mock.patch.object(update, "make_update_plan", return_value={"blocked": [], "actions": [{}]}), \
             mock.patch.object(update, "finish_runtime") as reconcile, \
             mock.patch.object(update, "report_consumer_dlls", return_value=False) as report:
            self.assertEqual(update.run_update(api, Path("recipe.yaml"), paths, {}, args), 0)
        api.execute_build_plan.assert_not_called()
        reconcile.assert_not_called()
        report.assert_called_once_with(paths, [])

    def test_dry_run_reports_stale_dll_even_when_no_build_is_needed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            prefix = root / "work/foundation/install"
            (prefix / "bin").mkdir(parents=True)
            (prefix / "bin/assets.dll").write_bytes(b"new")
            consumer = root / "work/recipes/camera/build"
            consumer.mkdir(parents=True)
            dll = consumer / "assets.dll"
            dll.write_bytes(b"old")
            paths = SimpleNamespace(
                business_pack_root=root / "business-pack",
                work_root=root / "work", install_prefix=prefix,
            )
            api = SimpleNamespace(
                validate_build_plan_sources=mock.Mock(), print_build_plan=mock.Mock(),
                execute_build_plan=mock.Mock(),
            )
            args = argparse.Namespace(dry_run=True, force=[], consumer_dir=[])
            stderr = io.StringIO()
            before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with mock.patch.object(update, "make_update_plan", return_value={"blocked": [], "actions": []}), \
                 mock.patch.object(update, "finish_runtime") as reconcile, \
                 contextlib.redirect_stderr(stderr):
                self.assertEqual(update.run_update(api, Path("recipe.yaml"), paths, {}, args), 1)
            self.assertIn(str(dll), stderr.getvalue())
            self.assertIn("SHA-256 differs", stderr.getvalue())
            self.assertEqual(before, {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()})
            api.execute_build_plan.assert_not_called()
            reconcile.assert_not_called()

    def test_active_launcher_blocks_upgrade(self):
        paths = SimpleNamespace(work_root=Path("work"))
        with mock.patch.object(update.runtime_upgrade, "active_sessions", return_value=[Path("session.json")]):
            with self.assertRaisesRegex(FoundationError, "Stop all Launcher"):
                update._check_stopped(paths)


if __name__ == "__main__":
    unittest.main()
