#!/usr/bin/env python3
"""Version 2 Recipe dependencies: build and install through the component's tools/hako.py.

A small component in a temporary git checkout records every hako.py call and
installs one file, so the whole flow (plan, configure, build, install, doctor)
runs without a real native build.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "recipe.py"
SPEC = importlib.util.spec_from_file_location("business_pack_recipe_local_build_v2", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
recipe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(recipe)

FAKE_HAKO = textwrap.dedent(
    """\
    import argparse, json, os, pathlib
    parser = argparse.ArgumentParser()
    parser.add_argument("operation")
    parser.add_argument("--config")
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--install-dir", required=True)
    args = parser.parse_args()
    root = pathlib.Path(__file__).resolve().parents[1]
    with open(root / "calls.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({
            "operation": args.operation,
            "config": args.config,
            "build_dir": args.build_dir,
            "install_dir": args.install_dir,
            "cwd": os.getcwd(),
            "recipe_install": os.environ.get("HAKONIWA_RECIPE_INSTALL"),
            "foundation_install": os.environ.get("HAKONIWA_FOUNDATION_INSTALL"),
        }) + "\\n")
    if os.environ.get("FAKE_HAKO_FAIL") == args.operation:
        raise SystemExit(3)
    if args.operation == "build":
        pathlib.Path(args.build_dir, "built.txt").write_text("built\\n")
    if args.operation == "install":
        lib = pathlib.Path(args.install_dir, "lib")
        lib.mkdir(parents=True, exist_ok=True)
        (lib / "libfake.a").write_text("fake\\n")
    """
)


def git(target: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(target), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def v2_data(recipe_id: str = "fake-v2", **build: object) -> dict:
    return {
        "id": recipe_id,
        "recipe_local_requirements_schema_version": 2,
        "recipe_local_requirements": {
            "fake-component": {
                "root": {
                    "default_path": "../fake-component",
                    "override_env": "FAKE_COMPONENT_ROOT",
                    "relative_to": "recipe_repository",
                },
                "source": {"type": "local"},
                "build": {"contract": "hako_cli", "config": "config/build/sensor.yaml", **build},
                "required_artifacts": [
                    {"path": "config/build/sensor.yaml", "kind": "file"},
                    {"path": "lib/libfake.a", "kind": "file", "phase": "installed"},
                ],
            }
        },
    }


class ValidationTest(unittest.TestCase):
    def test_version_1_rejects_the_version_2_fields(self) -> None:
        data = v2_data()
        data["recipe_local_requirements_schema_version"] = 1
        with self.assertRaisesRegex(recipe.RecipeGuideError, "unknown fields: build"):
            recipe.validate_local_requirements(data)

    def test_version_2_accepts_build_and_installed_artifacts(self) -> None:
        requirement = recipe.validate_local_requirements(v2_data())["fake-component"]
        self.assertEqual(recipe.local_build_operations(requirement), ["configure", "build", "install"])
        self.assertEqual(
            [item["path"] for item in recipe.local_artifacts(requirement, "installed")],
            ["lib/libfake.a"],
        )

    def test_operations_keep_lifecycle_order_and_need_build_and_install(self) -> None:
        requirement = recipe.validate_local_requirements(
            v2_data(operations=["install", "build"])
        )["fake-component"]
        self.assertEqual(recipe.local_build_operations(requirement), ["build", "install"])
        for bad in (["build"], ["configure", "install"], ["build", "install", "test"], ["build", "build", "install"]):
            with self.assertRaises(recipe.RecipeGuideError):
                recipe.validate_local_requirements(v2_data(operations=bad))

    def test_installed_artifact_needs_a_build(self) -> None:
        data = v2_data()
        del data["recipe_local_requirements"]["fake-component"]["build"]
        with self.assertRaisesRegex(recipe.RecipeGuideError, "phase installed needs"):
            recipe.validate_local_requirements(data)

    def test_rejects_unknown_contract_phase_and_escaping_config(self) -> None:
        with self.assertRaisesRegex(recipe.RecipeGuideError, "contract must be hako_cli"):
            recipe.validate_local_requirements(v2_data(contract="build.bash"))
        with self.assertRaisesRegex(recipe.RecipeGuideError, "config must stay under"):
            recipe.validate_local_requirements(v2_data(config="../other.yaml"))
        data = v2_data()
        data["recipe_local_requirements"]["fake-component"]["required_artifacts"][1]["phase"] = "built"
        with self.assertRaisesRegex(recipe.RecipeGuideError, "phase must be source or installed"):
            recipe.validate_local_requirements(data)

    def test_unsupported_schema_version(self) -> None:
        data = v2_data()
        data["recipe_local_requirements_schema_version"] = 3
        with self.assertRaisesRegex(recipe.RecipeGuideError, "must be 1 or 2"):
            recipe.validate_local_requirements(data)


class BuildFlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.repository = base / "recipe-repo"
        (self.repository / "recipes").mkdir(parents=True)
        (self.repository / ".hakoniwa-repository-root").write_text("")
        self.recipe_path = self.repository / "recipes" / "fake-v2.yaml"
        self.recipe_path.write_text("id: fake-v2\n")
        self.component = base / "fake-component"
        (self.component / "tools").mkdir(parents=True)
        (self.component / "tools" / "hako.py").write_text(FAKE_HAKO)
        (self.component / "config" / "build").mkdir(parents=True)
        (self.component / "config" / "build" / "sensor.yaml").write_text("sensor: true\n")
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.component)], check=True)
        (self.component / ".gitignore").write_text("calls.jsonl\n")
        git(self.component, "add", ".")
        git(self.component, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        self.work = base / "work"
        self.env = mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(self.work)})
        self.env.start()
        # The Foundation Python is this interpreter (its place differs per OS).
        self.python = mock.patch.object(
            recipe, "_foundation_python", lambda foundation, paths: Path(sys.executable)
        )
        self.python.start()
        self.data = v2_data()
        self.install = self.work / "recipes" / "fake-v2" / "install"

    def tearDown(self) -> None:
        self.python.stop()
        self.env.stop()
        self.temporary.cleanup()

    def calls(self) -> list[dict]:
        path = self.component / "calls.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def quiet(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            result = function(*args, **kwargs)
        return result, out.getvalue()

    def test_plan_asks_only_for_source_artifacts_and_shows_the_build(self) -> None:
        plan = recipe.create_recipe_plan(self.recipe_path, self.data)
        (source,) = plan["sources"]
        self.assertEqual(source["action"], "reuse")
        self.assertEqual(
            [item["path"] for item in source["required_artifacts"]],
            ["config/build/sensor.yaml", "tools/hako.py"],
        )
        (build,) = plan["builds"]
        self.assertEqual(build["operations"], ["configure", "build", "install"])
        self.assertEqual(Path(build["install_prefix"]), self.install.resolve())
        _, text = self.quiet(recipe.print_recipe_plan, plan)
        self.assertIn("build Recipe dependency fake-component with tools/hako.py --config config/build/sensor.yaml", text)

    def test_configure_build_install_then_doctor(self) -> None:
        recipe.run_dependency_operation(self.recipe_path, self.data, "configure")
        results = recipe.inspect_local_requirements(self.recipe_path, self.data, check_installed=False)
        self.assertEqual(results[0]["status"], "SATISFIED")
        results = recipe.inspect_local_requirements(self.recipe_path, self.data)
        self.assertEqual(results[0]["status"], "MISSING")
        self.assertIn("installed file:lib/libfake.a", results[0]["missing"])

        self.quiet(recipe.build_recipe, self.recipe_path, self.data)
        code, _ = self.quiet(recipe.install_recipe, self.recipe_path, self.data)
        self.assertEqual(code, 0)

        calls = self.calls()
        self.assertEqual([call["operation"] for call in calls], ["configure", "build", "install"])
        build_dir = self.work.resolve() / "recipes" / "fake-v2" / "build" / "fake-component"
        for call in calls:
            self.assertEqual(Path(call["config"]), self.component.resolve() / "config" / "build" / "sensor.yaml")
            self.assertEqual(Path(call["build_dir"]), build_dir)
            self.assertEqual(Path(call["install_dir"]), self.install.resolve())
            self.assertEqual(Path(call["recipe_install"]), self.install.resolve())
            self.assertEqual(Path(call["foundation_install"]), self.work.resolve() / "foundation" / "install")
            self.assertEqual(Path(call["cwd"]), self.component.resolve())
        self.assertTrue((build_dir / "built.txt").is_file())

        receipt = recipe.read_dependency_receipt(self.install.resolve(), "fake-component")
        self.assertEqual(receipt["revision"], git(self.component, "rev-parse", "HEAD"))
        self.assertFalse(receipt["dirty"])
        self.assertEqual(receipt["operations"], ["configure", "build", "install"])
        results = recipe.inspect_local_requirements(self.recipe_path, self.data)
        self.assertEqual(results[0]["status"], "SATISFIED")
        self.assertIsNone(results[0]["warning"])

    def test_doctor_warns_when_the_checkout_moved_after_install(self) -> None:
        self.quiet(recipe.build_recipe, self.recipe_path, self.data)
        self.quiet(recipe.install_recipe, self.recipe_path, self.data)
        (self.component / "README").write_text("next\n")
        git(self.component, "add", "README")
        git(self.component, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "next")
        (result,) = recipe.inspect_local_requirements(self.recipe_path, self.data)
        self.assertEqual(result["status"], "SATISFIED")
        self.assertIn("run recipe.py build and install again", result["warning"])

    def test_installed_files_without_a_receipt_are_not_enough(self) -> None:
        (self.install / "lib").mkdir(parents=True)
        (self.install / "lib" / "libfake.a").write_text("by hand\n")
        (result,) = recipe.inspect_local_requirements(self.recipe_path, self.data)
        self.assertEqual(result["status"], "MISSING")
        self.assertTrue(any(item.startswith("install receipt") for item in result["missing"]))

    def test_failed_operation_stops_with_its_exit_code(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_HAKO_FAIL": "build"}):
            with self.assertRaisesRegex(recipe.RecipeGuideError, "hako.py build failed: exit=3"):
                self.quiet(recipe.build_recipe, self.recipe_path, self.data)
        self.assertFalse((self.install / recipe.RECIPE_RECEIPT_DIR).exists())

    def test_operations_not_declared_are_not_run(self) -> None:
        data = v2_data(operations=["build", "install"])
        recipe.run_dependency_operation(self.recipe_path, data, "configure")
        self.assertEqual(self.calls(), [])

    def test_consumer_configures_after_the_producer_installs_into_the_shared_prefix(self) -> None:
        requirements = self.data["recipe_local_requirements"]
        producer = requirements["fake-component"]
        del producer["build"]["config"]
        producer["build"]["recipe_config"] = "recipes/manifest.json"
        (self.recipe_path.parent / "manifest.json").write_text(json.dumps({
            "source": "${DEPENDENCY:fake-component}",
            "toolchain": "${ENV:TEST_OPTIONAL_TOOLCHAIN:-}",
        }))
        requirements["consumer"] = {
            **producer,
            "enabled_if_env": "TEST_OPTIONAL_TOOLCHAIN",
            "build": {
                "contract": "hako_cli",
                "requires_installed": ["fake-component"],
            },
        }
        with mock.patch.dict(os.environ, {"TEST_OPTIONAL_TOOLCHAIN": ""}):
            plan = recipe.create_recipe_plan(self.recipe_path, self.data)
            self.assertEqual([build["id"] for build in plan["builds"]], ["fake-component"])
            recipe.run_dependency_operation(self.recipe_path, self.data, "configure")
            manifest = Path(self.calls()[0]["config"])
            self.assertEqual(json.loads(manifest.read_text()), {
                "source": str(self.component.resolve()),
                "toolchain": None,
            })
            recipe.build_recipe(self.recipe_path, self.data)
            self.assertEqual([call["operation"] for call in self.calls()], ["configure", "build"])

        with mock.patch.dict(os.environ, {"TEST_OPTIONAL_TOOLCHAIN": '/tool "path"'}):
            recipe.run_dependency_operation(self.recipe_path, self.data, "configure")
            recipe.build_recipe(self.recipe_path, self.data)
            recipe.install_recipe(self.recipe_path, self.data)
            self.assertEqual(json.loads(manifest.read_text())["toolchain"], '/tool "path"')
            self.assertEqual(
                [(Path(call["build_dir"]).name, call["operation"]) for call in self.calls()[2:]],
                [
                    ("fake-component", "configure"),
                    ("fake-component", "build"),
                    ("fake-component", "install"),
                    ("consumer", "configure"),
                    ("consumer", "build"),
                    ("fake-component", "install"),
                    ("consumer", "install"),
                ],
            )
            self.assertTrue(all(Path(call["install_dir"]) == self.install.resolve() for call in self.calls()))

    def test_recipe_install_placeholder(self) -> None:
        context, _ = recipe._runtime_context(self.recipe_path, self.data)
        self.assertEqual(Path(context["RECIPE_INSTALL"]), self.install.resolve())


if __name__ == "__main__":
    unittest.main()
