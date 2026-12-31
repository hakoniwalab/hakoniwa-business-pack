#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

SCRIPT = Path(__file__).with_name("recipe.py")
SPEC = importlib.util.spec_from_file_location("business_pack_recipe_guide", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
guide = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guide)


class RecipeGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.business_pack_root = SCRIPT.resolve().parents[1]
        cls.recipe_dir = cls.business_pack_root / "recipes" / "examples"

    @staticmethod
    def python_only_recipe_data(
        recipe_id: str,
        requirements: str,
    ) -> dict:
        return {
            "id": recipe_id,
            "foundation_contract": {
                "mode": "required",
                "reason": "Uses Foundation Python.",
            },
            "foundation_requirements": {},
            "execution_environment": {
                "workspace": {"mode": "managed"},
                "hakoniwa": {"install_prefix": "work/foundation/install"},
            },
            "runtime_dependencies": {
                "python": {
                    "interpreter": "work/foundation/install/python",
                    "requirements": requirements,
                }
            },
        }

    def test_all_recipes_are_loadable_by_the_generic_guide(self) -> None:
        paths = sorted(self.recipe_dir.glob("*.yaml"))
        self.assertGreater(len(paths), 0)
        for path in paths:
            with self.subTest(recipe=path.name):
                data = guide.load_recipe(path)
                self.assertEqual(data["id"], path.stem)
                self.assertIn("demo", data)

    def test_drone_performance_guides_cover_linux_preparation_and_temporal_run(self) -> None:
        recipe_a = self.recipe_dir / "drone-fleet-single-process-scaling.yaml"
        data_a = guide.load_recipe(recipe_a)
        commands_a = [item.command for item in guide._command_items(data_a, recipe_a)]
        self.assertIn(
            "python tools/recipe/drone_fleet_single_host.py prepare-native",
            commands_a,
        )
        self.assertIn(
            "python tools/recipe/drone_fleet_performance_a.py run", commands_a
        )
        self.assertIn(
            "python tools/recipe/drone_fleet_performance.py stop", commands_a
        )

        recipe_b = self.recipe_dir / "drone-fleet-multi-process-scaling.yaml"
        data_b = guide.load_recipe(recipe_b)
        commands_b = [item.command for item in guide._command_items(data_b, recipe_b)]
        self.assertIn(
            "python tools/recipe/drone_fleet_single_host.py prepare-native",
            commands_b,
        )
        self.assertIn(
            "python tools/recipe/drone_fleet_performance_b.py run", commands_b
        )
        self.assertIn(
            "python tools/recipe/drone_fleet_temporal_b.py run", commands_b
        )
        self.assertIn(
            "python tools/recipe/drone_fleet_performance_b.py stop", commands_b
        )

    def test_top_level_tools_are_repository_wide_contracts(self) -> None:
        expected = {
            "catalog_doctor.rb",
            "docker-mac.bash",
            "doctor-mac.bash",
            "doctor.bash",
            "foundation.py",
            "native_runtime.py",
            "native_runtime_platforms.py",
            "mujoco_model_compiler.py",
            "mujoco_sdk.py",
            "portable_package_profiles.py",
            "package_portable_workspace.py",
            "portable_workspace_runtime.py",
            "recipe.py",
            "recipe_portal.py",
            "result_layout.py",
            "test_foundation.py",
            "test_mujoco_model_compiler.py",
            "test_recipe_guide.py",
            "test_workspace.py",
            "test_workspace_enter.py",
            "test_workspace_guard.py",
            "workspace.py",
            "workspace_guard.py",
            "workspace_test_isolation.py",
            "workdir.py",
        }
        tools_dir = self.business_pack_root / "tools"
        actual = {path.name for path in tools_dir.iterdir() if path.is_file()}
        self.assertEqual(actual, expected)

    def test_guide_generates_workspace_index_from_recipe_yaml(self) -> None:
        recipe_path = (
            self.recipe_dir / "drone-single-mujoco-shibuya-map-gamepad.yaml"
        )
        data = guide.load_recipe(recipe_path)
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            with mock.patch.object(guide, "root", return_value=temporary_root):
                output = guide.write_guide(recipe_path, data)

            expected = (
                temporary_root.resolve()
                / "work"
                / "recipes"
                / data["id"]
                / "index.html"
            )
            self.assertEqual(output, expected)
            content = output.read_text(encoding="utf-8")
            self.assertIn(data["title"], content)
            self.assertIn("Foundation MISSING", content)
            self.assertIn("hakoniwa-core-pro", content)
            self.assertIn("drone_shibuya_gamepad.py configure", content)
            self.assertIn("drone_shibuya_gamepad.py start", content)
            self.assertIn("drone_shibuya_gamepad.py stop", content)
            self.assertIn("必要な許可", content)
            self.assertIn("これだけではDemo Readyではありません", content)
            self.assertIn("127.0.0.1:8000", content)
            self.assertIn("startの復帰後もDemoは継続します", content)
            self.assertIn("does not execute local commands", content)
            self.assertIn("python tools/workspace.py enter", content)
            self.assertIn("data-copy=\"exit\"", content)
            self.assertIn("python tools/recipe.py doctor", content)
            self.assertIn("python tools/recipe.py plan", content)
            self.assertIn("python tools/recipe.py configure", content)
            self.assertNotIn("python3.12 tools/foundation.py", content)
            self.assertLess(
                content.index("python tools/workspace.py enter"),
                content.index("python tools/recipe/drone_shibuya_gamepad.py configure"),
            )
            self.assertLess(
                content.index("python tools/recipe/drone_shibuya_gamepad.py stop"),
                content.index("data-copy=\"exit\""),
            )

    def test_guide_command_deduplicates_prerequisite_and_demo_operations(self) -> None:
        data = guide.load_recipe(
            self.recipe_dir / "drone-single-mujoco-shibuya-map-gamepad.yaml"
        )
        recipe_path = (
            self.recipe_dir / "drone-single-mujoco-shibuya-map-gamepad.yaml"
        )
        commands = guide._command_items(data, recipe_path)
        values = [item.command for item in commands]
        self.assertEqual(len(values), len(set(values)))
        self.assertEqual(
            sum(
                value.startswith(
                    "python tools/recipe/drone_shibuya_gamepad.py configure"
                )
                for value in values
            ),
            1,
        )
        self.assertTrue(any("recipe.py doctor" in value for value in values))
        self.assertTrue(any("recipe.py plan" in value for value in values))
        self.assertTrue(any("recipe.py configure" in value for value in values))
        self.assertTrue(all(not value.startswith("python3.12 ") for value in values))

    def test_cli_contract_requires_only_recipe_to_generate_a_guide(self) -> None:
        help_text = guide.parser().format_help()
        self.assertIn("guide", help_text)
        self.assertIn("doctor", help_text)
        self.assertIn("plan", help_text)
        self.assertIn("configure", help_text)
        self.assertIn("--recipe", help_text)
        self.assertIn("--foundation-requirements", help_text)
        self.assertIn("--open", help_text)
        # build and install run the hako.py builds of version 2 Recipe
        # dependencies (docs/recipe-local-component-build-ja.md); Foundation
        # builds still go only through configure.
        self.assertIn("build", help_text)
        self.assertIn("install", help_text)

    def test_execution_context_preserves_interpreters_and_terminal_specific_steps(self) -> None:
        host = {
            "location": "host",
            "terminal": "host-hako",
            "cwd": "Business Pack root",
            "environment": "Foundation Workspace (hako)",
        }
        container = {
            **host,
            "location": "container",
            "terminal": "docker-ros-bridge",
            "cwd": "/workspace/hakoniwa-robot-arm",
            "environment": "ROS workspace",
        }
        data = {
            "demo": {
                "prerequisites": [
                    {"command": "python3.12 doctor.py", "execution_context": host},
                ],
                "steps": [
                    {"command": "python3.12 doctor.py", "execution_context": host},
                    {"command": "python3.12 doctor.py", "execution_context": container},
                    {"command": "python3 legacy.py"},
                    {"command": "python3 legacy.py"},
                    {"command": "/usr/bin/python3 ros.py", "execution_context": container},
                ],
            }
        }
        commands = guide._command_items(data, self.recipe_dir / "context-test.yaml")
        self.assertEqual(
            [item.command for item in commands],
            [
                "python3.12 doctor.py",
                "python3.12 doctor.py",
                "python3.12 doctor.py",
                "python legacy.py",
                "/usr/bin/python3 ros.py",
            ],
        )
        self.assertEqual(commands[0].execution_context.terminal, "host-hako")
        self.assertEqual(commands[2].execution_context.terminal, "docker-ros-bridge")
        self.assertIsNone(commands[3].execution_context)
        self.assertFalse(commands[0].execution_context.shell_transition)

    def test_execution_context_does_not_hide_a_container_foundation_doctor(self) -> None:
        data = {
            "foundation_requirements": {},
            "demo": {
                "steps": [{
                    "command": "python3.12 tools/foundation.py doctor",
                    "execution_context": {
                        "location": "container",
                        "terminal": "container-hako",
                        "cwd": "/workspace/hakoniwa-business-pack",
                        "environment": "Container Foundation",
                    },
                }],
            },
        }
        commands = guide._command_items(data, self.recipe_dir / "context-test.yaml")
        self.assertEqual(len(commands), 4)
        self.assertEqual(commands[-1].command, "python3.12 tools/foundation.py doctor")

    def test_execution_context_rejects_malformed_metadata(self) -> None:
        valid = {
            "location": "host",
            "terminal": "host-hako",
            "cwd": "Business Pack root",
            "environment": "Foundation",
        }
        invalid = [
            None, {}, [], "host",
            {**valid, "location": "remote"},
            {**valid, "terminal": " "},
            {**valid, "cwd": 42},
            {key: value for key, value in valid.items() if key != "environment"},
            {**valid, "shell_transition": "false"},
            {**valid, "shell_transition": 1},
            {**valid, "working_directory": "."},
        ]
        for section in ("prerequisites", "steps"):
            for value in invalid:
                with self.subTest(section=section, context=value):
                    data = {"demo": {section: [{
                        "command": "echo test", "execution_context": value,
                    }]}}
                    with self.assertRaisesRegex(
                        guide.RecipeGuideError, rf"demo\.{section}\[0\]\.execution_context"
                    ):
                        guide._command_items(data, self.recipe_dir / "context-test.yaml")

    def test_guide_renders_context_and_shell_boundary_without_executing_steps(self) -> None:
        recipe_path = self.recipe_dir / "context-test.yaml"
        data = {
            "id": "context-test",
            "demo": {
                "steps": [
                    {
                        "command": "docker exec -it ros bash",
                        "expected": "Wait for the Container prompt.",
                        "execution_context": {
                            "location": "host",
                            "terminal": "host-attach",
                            "cwd": "/host/robot-arm",
                            "environment": "Normal Host shell <not Foundation>",
                            "shell_transition": True,
                        },
                    },
                    {
                        "command": "/usr/bin/python3 ros.py",
                        "expected": "ROS imports succeed.",
                        "execution_context": {
                            "location": "container",
                            "terminal": "docker-ros-bridge",
                            "cwd": "/workspace/robot-arm",
                            "environment": "ROS workspace",
                        },
                    },
                ],
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(guide, "root", return_value=Path(temporary)):
                with mock.patch.object(guide.subprocess, "run") as run:
                    output = guide.write_guide(recipe_path, data)
                    run.assert_not_called()
                    content = output.read_text(encoding="utf-8")
        for value in (
            "host-attach", "docker-ros-bridge", "/host/robot-arm",
            "/workspace/robot-arm", "ROS workspace", "ROS imports succeed.",
            "Normal Host shell &lt;not Foundation&gt;",
            "切替後のプロンプトを確認",
            'data-copy="/usr/bin/python3 ros.py"',
        ):
            self.assertIn(value, content)
        self.assertNotIn("Normal Host shell <not Foundation>", content)
        self.assertLess(
            content.index('data-copy="docker exec -it ros bash"'),
            content.index('data-copy="/usr/bin/python3 ros.py"'),
        )

    def test_unannotated_commands_keep_legacy_portal_rendering(self) -> None:
        commands = guide._command_items(
            {"demo": {"steps": [{"command": "python3.12 legacy.py"}]}},
            self.recipe_dir / "legacy.yaml",
        )
        from recipe_portal import _render_commands, _workspace_commands

        rendered = _render_commands(_workspace_commands(commands))
        self.assertIn('data-copy="python legacy.py"', rendered)
        self.assertIn('data-copy="python tools/workspace.py enter"', rendered)
        self.assertIn('data-copy="exit"', rendered)
        self.assertNotIn('<dl class="command-context">', rendered)
        self.assertNotIn('class="shell-transition"', rendered)

    def test_managed_plan_warns_about_workspace_and_continues(self) -> None:
        recipe_path = self.recipe_dir / "drone-fleet-single-host.yaml"
        plan = {
            "foundation": None,
            "sources": [],
            "python_requirements": None,
            "runtime": None,
        }
        with mock.patch.object(guide, "warn_if_workspace_invalid") as warning:
            with mock.patch.object(guide, "load_recipe", return_value={"id": "test"}):
                with mock.patch.object(guide, "create_recipe_plan", return_value=plan):
                    with mock.patch.object(guide, "print_recipe_plan"):
                        result = guide.main(["plan", "--recipe", str(recipe_path)])

        self.assertEqual(result, 0)
        warning.assert_called_once_with(guide.root())

    def test_guide_generation_does_not_warn_about_workspace(self) -> None:
        recipe_path = self.recipe_dir / "drone-fleet-single-host.yaml"
        with mock.patch.object(guide, "warn_if_workspace_invalid") as warning:
            with mock.patch.object(guide, "load_recipe", return_value={"id": "test"}):
                with mock.patch.object(
                    guide, "write_guide", return_value=Path("/tmp/recipe-guide.html")
                ):
                    result = guide.main(["guide", "--recipe", str(recipe_path)])

        self.assertEqual(result, 0)
        warning.assert_not_called()

    def test_unversioned_local_requirements_remain_documentation_only(self) -> None:
        data = {
            "recipe_local_requirements": {
                "legacy-component": {"role": "human-readable provenance"}
            }
        }
        self.assertEqual(guide.validate_local_requirements(data), {})

    def test_versioned_local_requirement_inspects_declared_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            dependency = repository.parent / "viewer"
            dependency.mkdir()
            (dependency / "index.html").write_text("viewer", encoding="utf-8")
            recipe_path = repository / "recipes" / "demo.yaml"
            data = {
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "viewer": {
                        "root": {
                            "default_path": "../viewer",
                            "override_env": "HAKO_TEST_VIEWER_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {
                            "type": "git",
                            "url": "https://example.invalid/viewer.git",
                        },
                        "required_artifacts": [
                            {"path": "index.html", "kind": "file"}
                        ],
                    }
                },
            }
            result = guide.inspect_local_requirements(recipe_path, data, {})
            self.assertEqual(result[0]["status"], "SATISFIED")

    def test_native_platform_placeholders_resolve_for_local_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            dependency = repository.parent / "runtime"
            binary = dependency / "bin" / "linux-simulator"
            binary.parent.mkdir(parents=True)
            binary.write_text("runtime", encoding="utf-8")
            binary.chmod(0o755)
            recipe_path = repository / "recipes" / "demo.yaml"
            data = {
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "runtime": {
                        "root": {
                            "default_path": "../runtime",
                            "override_env": "HAKO_TEST_RUNTIME_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {"type": "local"},
                        "required_artifacts": [
                            {
                                "path": "bin/${NATIVE_BIN_PREFIX}-simulator${NATIVE_EXECUTABLE_SUFFIX}",
                                "kind": "executable",
                            }
                        ],
                    }
                },
            }
            with mock.patch.object(guide.sys, "platform", "linux"):
                result = guide.inspect_local_requirements(recipe_path, data, {})
            self.assertEqual(result[0]["status"], "SATISFIED")

    def test_native_platform_placeholders_expand_in_recipe_runtime(self) -> None:
        data = {
            "id": "demo",
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {
                    "DEMO_BIN": "${RECIPE_REPOSITORY}/bin/${NATIVE_BIN_PREFIX}-demo${NATIVE_EXECUTABLE_SUFFIX}",
                    "DEMO_INPUT": "${WORK_DIR}/inputs/demo.bin",
                },
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        paths = SimpleNamespace(recipe_root=PurePosixPath("/tmp/recipe-runtime"))
        foundation = SimpleNamespace(
            resolve_workspace=lambda _root, _recipe_id: paths,
            foundation_python_executable=lambda _value: PurePosixPath("/foundation/bin/python"),
        )
        paths.work_root = PurePosixPath("/selected-work")
        paths.foundation_root = PurePosixPath("/foundation")
        paths.install_prefix = PurePosixPath("/foundation/install")
        paths.foundation_python = PurePosixPath("/foundation/python")
        with mock.patch.object(guide.sys, "platform", "linux"), mock.patch.object(
            guide, "load_foundation_module", return_value=foundation
        ), mock.patch.object(
            guide, "recipe_repository_root", return_value=PurePosixPath("/recipe")
        ):
            variables, _ = guide.resolve_recipe_environment(Path("demo.yaml"), data)
        self.assertEqual(variables["DEMO_BIN"], "/recipe/bin/linux-demo")
        self.assertEqual(variables["DEMO_INPUT"], "/selected-work/inputs/demo.bin")

    def test_native_shared_library_suffix_per_platform(self) -> None:
        for platform, suffix in (("darwin", ".dylib"), ("linux", ".so"), ("win32", ".dll")):
            with mock.patch.object(guide.sys, "platform", platform):
                context = guide.native_platform_context()
            self.assertEqual(context["NATIVE_SHARED_LIBRARY_SUFFIX"], suffix, platform)

    def test_update_revision_preserves_bytes_and_previews_offline(self):
        old, new = "A" * 40, "b" * 40
        for section in (
            f"\n  hakoniwa-core-pro:\n    source:\n      revision: '{old}' # pin",
            f' {{hakoniwa-core-pro: {{source: {{revision: "{old}"}}}}}} # pin',
        ):
            with self.subTest(section=section), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "robot.yaml"
                original = ("id: robot\n# 固定版\nfoundation_requirements:" + section + "\n")
                content = original.replace("\n", "\r\n").encode()
                path.write_bytes(content)
                args = ["update-revision", "--recipe", str(path), "--foundation",
                        "hakoniwa-core-pro", old.lower(), new]
                with mock.patch.object(guide, "branch_head") as lookup:
                    self.assertEqual(guide.main(args), 0)
                    self.assertEqual(path.read_bytes(), content)
                    self.assertEqual(guide.main([*args, "--write"]), 0)
                    self.assertEqual(path.read_bytes(), content.replace(old.encode(), new.encode()))
                    lookup.assert_not_called()
                with mock.patch.object(Path, "replace") as replace:
                    self.assertEqual(guide.main([*args[:-2], new, new, "--write"]), 0)
                    replace.assert_not_called()
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_update_revision_rejects_invalid_or_ambiguous_edits(self):
        old, new = "a" * 40, "b" * 40
        with tempfile.TemporaryDirectory() as tmp, mock.patch("sys.stderr", io.StringIO()):
            path = Path(tmp) / "robot.yaml"
            recipe = "id: robot\nfoundation_requirements:\n  hakoniwa-core-pro:\n    source:\n      revision: "
            args = ["update-revision", "--recipe", str(path), "--write", "--foundation"]
            for text, component, expected, replacement in (
                (recipe + old, "missing", old, new),
                (recipe + old, "hakoniwa-core-pro", new, old),
                (recipe + old, "hakoniwa-core-pro", old, "main"),
                (recipe + old.upper() + "\n# " + old, "hakoniwa-core-pro", old, new),
                (recipe + old + "\n      revision: " + old, "hakoniwa-core-pro", old, new),
                (recipe + old, "hakoniwa-core-pro", old, "1" * 40),  # YAML integer
            ):
                with self.subTest(text=text, component=component, replacement=replacement):
                    path.write_bytes(text.encode())
                    self.assertEqual(guide.main([*args, component, expected, replacement]), 2)
                    self.assertEqual(path.read_bytes(), text.encode())
                    self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(guide.main(["outdated", "--recipe", str(path), "--write"]), 2)

    def test_update_revision_preserves_concurrent_edit(self):
        old = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            # update_revision() resolves the path, and TEMP can be an 8.3 name on Windows.
            path = Path(tmp).resolve() / "robot.yaml"
            path.write_text("id: robot\nfoundation_requirements:\n  hakoniwa-core-pro:\n"
                            f"    source:\n      revision: {old}\n")
            load = guide.load_recipe

            def concurrent_edit(file):
                if file != path:
                    path.write_text("# work in progress")
                return load(file)

            with mock.patch.object(guide, "load_recipe", side_effect=concurrent_edit):
                with self.assertRaisesRegex(guide.RecipeGuideError, "changed during"):
                    guide.update_revision(path, ["hakoniwa-core-pro", old, "b" * 40], True)
            self.assertEqual(path.read_text(), "# work in progress")

    def test_outdated_reads_selected_branches_without_touching_worktree(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args], text=True).strip()

            git("init", "-q", "-b", "main")
            for branch in ("main", "jazzy"):
                if branch != "main":
                    git("checkout", "-qb", branch)
                git("-c", "user.email=test@example.org", "-c", "user.name=test",
                    "commit", "-qm", branch, "--allow-empty")
            path = repo / "test.yaml"
            path.write_text("id: demo\n")
            pin = git("rev-parse", "main")
            before = git("status", "--porcelain")
            data = {
                "id": "demo",
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    name: {
                        "root": {"default_path": "../demo", "override_env": "DEMO_ROOT",
                                 "relative_to": "recipe_repository"},
                        "source": {"type": "git", "url": "https://example.invalid/demo", "revision": pin},
                        "required_artifacts": [{"kind": "file", "path": "demo"}],
                    } for name in ("model", "ros", "missing", "unknown", "failed")
                },
            }
            real_run = subprocess.run
            def local_remote(args, **kwargs):
                if args[:2] == ["git", "ls-remote"]:
                    kwargs["env"]["GIT_ALLOW_PROTOCOL"] = "file"
                    args[-2] = tmp if args[-1] != "refs/heads/broken" else tmp + "/absent"
                return real_run(args, **kwargs)

            with mock.patch.object(guide, "branch_head") as lookup, mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(guide.outdated(path, data, None, []), 0)
                lookup.assert_not_called()
                with self.assertRaises(guide.RecipeGuideError):
                    guide.outdated(path, data, None, ["local/model=bad*"])
            with mock.patch("subprocess.run", side_effect=local_remote), mock.patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(guide.outdated(path, data, None, [
                    "local/model=main", "local/ros=jazzy", "local/missing=none", "local/failed=broken",
                ]), 1)
            rows = json.loads(out.getvalue())["pins"]
            self.assertEqual([r["status"] for r in rows], [
                "unchanged", "update_available", "missing_ref", "unknown_tracking", "lookup_failed",
            ])
            self.assertEqual(rows[1]["candidate_sha"], git("rev-parse", "jazzy"))
            self.assertEqual(rows[1]["pin_file"], str(path))
            self.assertEqual(before, git("status", "--porcelain"))
            self.assertEqual(path.read_text(), "id: demo\n")

    def test_recipe_plan_clones_only_missing_default_git_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            recipe_path = repository / "recipes" / "demo.yaml"
            data = {
                "id": "demo",
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "viewer": {
                        "root": {
                            "default_path": "../viewer",
                            "override_env": "HAKO_TEST_VIEWER_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {
                            "type": "git",
                            "url": "https://example.invalid/viewer.git",
                            "revision": "main",
                        },
                        "required_artifacts": [
                            {"path": "index.html", "kind": "file"}
                        ],
                    }
                },
            }
            with mock.patch.dict(guide.os.environ, {}, clear=True):
                plan = guide.create_recipe_plan(recipe_path, data)
            self.assertEqual(plan["sources"][0]["kind"], "recipe")
            self.assertEqual(plan["sources"][0]["action"], "clone")
            self.assertEqual(plan["sources"][0]["revision"], "main")

    def test_recipe_plan_does_not_clone_into_missing_override_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            recipe_path = repository / "recipes" / "demo.yaml"
            selected = Path(temporary) / "operator-selected-viewer"
            data = {
                "id": "demo",
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "viewer": {
                        "root": {
                            "default_path": "../viewer",
                            "override_env": "HAKO_TEST_VIEWER_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {
                            "type": "git",
                            "url": "https://example.invalid/viewer.git",
                        },
                        "required_artifacts": [
                            {"path": "index.html", "kind": "file"}
                        ],
                    }
                },
            }
            with mock.patch.dict(
                guide.os.environ,
                {"HAKO_TEST_VIEWER_ROOT": str(selected)},
                clear=True,
            ):
                plan = guide.create_recipe_plan(recipe_path, data)
            self.assertEqual(
                plan["sources"][0]["action"], "provide-overridden-path"
            )

    def test_recipe_plan_reports_existing_dependency_as_reused(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            dependency = repository.parent / "viewer"
            dependency.mkdir()
            (dependency / "index.html").write_text("viewer", encoding="utf-8")
            recipe_path = repository / "recipes" / "demo.yaml"
            data = {
                "id": "demo",
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "viewer": {
                        "root": {
                            "default_path": "../viewer",
                            "override_env": "HAKO_TEST_VIEWER_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {
                            "type": "git",
                            "url": "https://example.invalid/viewer.git",
                        },
                        "required_artifacts": [
                            {"path": "index.html", "kind": "file"}
                        ],
                    }
                },
            }

            plan = guide.create_recipe_plan(recipe_path, data)

        source = plan["sources"][0]
        self.assertEqual(source["kind"], "recipe")
        self.assertEqual(source["action"], "reuse")
        self.assertEqual(source["provenance"]["mode"], "existing-checkout")
        self.assertEqual(source["provenance"]["reproducibility"], "unpinned")

    def test_recipe_plan_rejects_invalid_existing_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes").mkdir()
            (repository.parent / "viewer").mkdir()
            recipe_path = repository / "recipes" / "demo.yaml"
            data = {
                "id": "demo",
                "recipe_local_requirements_schema_version": 1,
                "recipe_local_requirements": {
                    "viewer": {
                        "root": {
                            "default_path": "../viewer",
                            "override_env": "HAKO_TEST_VIEWER_ROOT",
                            "relative_to": "recipe_repository",
                        },
                        "source": {
                            "type": "git",
                            "url": "https://example.invalid/viewer.git",
                        },
                        "required_artifacts": [
                            {"path": "index.html", "kind": "file"}
                        ],
                    }
                },
            }

            with self.assertRaisesRegex(
                guide.RecipeGuideError, "existing recipe source is invalid"
            ):
                guide.create_recipe_plan(recipe_path, data)

    def test_standalone_build_and_update_keep_athrill_override(self):
        from foundation_lib import update

        path = self.recipe_dir / "athrill-v850e2m-build.yaml"
        foundation = guide.load_foundation_module()
        catalog = foundation.load_build_catalog(guide.root() / "catalog/foundation-components.json")
        with tempfile.TemporaryDirectory() as tmp:
            isolated = Path(tmp).resolve()
            local = isolated.parent / "custom-athrill"
            paths = foundation.resolve_workspace(isolated, "test")
            with mock.patch.dict(guide.os.environ, {
                "HAKONIWA_FOUNDATION_SOURCE_ROOT": str(isolated),
                "ATHRILL_ROOT": str(local),
            }), mock.patch.object(update, "source_revision", return_value="a" * 40), \
                 mock.patch.object(update, "has_tracked_changes", return_value=False):
                build = foundation.create_build_plan(path, paths.install_prefix, catalog, guide.root())
                upgrade = update.make_update_plan(foundation, path, paths, catalog, set())
                for plan in (build, upgrade):
                    self.assertEqual(plan["local_sources"]["ATHRILL_ROOT"], str(local))

    def test_relocated_stm32_uses_local_dependencies_and_runtime_assets(self):
        path = self.recipe_dir / "athrill-pixhawk-px4-hakoniwa-x500.yaml"
        data = guide.load_recipe(path)
        foundation = guide.load_foundation_module()
        with tempfile.TemporaryDirectory() as tmp:
            isolated = Path(tmp).resolve()
            device = isolated.parent / "device-override"
            source = isolated / "athrill-target-stm32"
            with mock.patch.dict(guide.os.environ, {
                "HAKONIWA_FOUNDATION_SOURCE_ROOT": str(isolated),
                "ATHRILL_DEVICE_ROOT": str(device),
            }), mock.patch.object(guide, "load_foundation_module", return_value=foundation):
                env, paths = guide.resolve_recipe_environment(path, data)
                core = isolated / "hakoniwa-core-pro"
                self.assertEqual(Path(env["HAKO_CORE_SOURCE"]), core)
                self.assertEqual(Path(env["ATHRILL_TARGET_ROOT"]), source)
                self.assertEqual(Path(env["ATHRILL_DEVICE_ROOT"]), device)
                satisfied = {"actions": [], "blocked": [], "status": "SATISFIED"}
                with mock.patch.object(foundation, "create_build_plan", return_value=satisfied):
                    plan = guide.create_recipe_plan(path, data)
                    self.assertTrue(any(row["target"] == str(source) for row in plan["sources"]))
                    self.assertTrue(any(row["target"] == str(core) for row in plan["sources"]))
                    self.assertEqual(satisfied["actions"], [])
                local = guide.manifest_local_sources(path, data)
                paths = foundation.resolve_workspace(isolated, "test")
                manifest = foundation.write_component_manifest(
                    "athrill-target-stm32", source, paths, local_sources=local
                )
                content = manifest.read_text()
                for name in ("ATHRILL_ROOT", "ATHRILL_ARM_COMMON_ROOT", "ATHRILL_DEVICE_ROOT", "SLJIT_ROOT"):
                    self.assertIn(json.dumps(local[name]), content)

    ATHRILL_MANIFEST_CASES = (
        ("athrill-stm32-build.yaml", "athrill-target-stm32"),
        ("athrill-armv8a-build.yaml", "athrill-target-armv8a"),
        ("athrill-esp32c3-build.yaml", "athrill-target-riscv"),
        ("athrill-esp32s3-build.yaml", "athrill-target-xtensa"),
        ("athrill-pixhawk-px4-hakoniwa-x500.yaml", "athrill-target-stm32"),
        ("athrill-v850e2m-build.yaml", "athrill-target-v850e2m"),
        ("athrill-v850e2m-baremetal-hello.yaml", "athrill-target-v850e2m"),
        ("athrill-device-core-pro-build.yaml", "athrill-device"),
    )
    ATHRILL_INPUT_ENVS = (
        "HAKONIWA_FOUNDATION_SOURCE_ROOT", "ATHRILL_ROOT", "ATHRILL_ARM_COMMON_ROOT",
        "ATHRILL_DEVICE_ROOT", "SLJIT_ROOT", "LIBYAML_ROOT",
    )

    def _athrill_manifest(self, recipe: str, component: str, workspace: Path, local) -> str:
        foundation = guide.load_foundation_module()
        catalog = foundation.load_build_catalog(guide.root() / "catalog/foundation-components.json")
        source = (guide.root() / catalog[component]["source"]).resolve()
        paths = foundation.resolve_workspace(workspace, "test")
        return foundation.write_component_manifest(
            component, source, paths, local_sources=local
        ).read_text()

    def test_athrill_manifests_unchanged_without_source_root(self):
        environ = {name: value for name, value in guide.os.environ.items() if name not in self.ATHRILL_INPUT_ENVS}
        for recipe, component in self.ATHRILL_MANIFEST_CASES:
            with self.subTest(recipe=recipe), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(guide.os.environ, environ, clear=True):
                path = self.recipe_dir / recipe
                local = guide.manifest_local_sources(path, guide.load_recipe(path))
                workspace = Path(tmp).resolve()
                self.assertEqual(
                    self._athrill_manifest(recipe, component, workspace, local),
                    self._athrill_manifest(recipe, component, workspace, None),
                )

    def test_athrill_manifest_honours_override_without_source_root(self):
        environ = {name: value for name, value in guide.os.environ.items() if name not in self.ATHRILL_INPUT_ENVS}
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp).resolve() / "athrill-override"
            environ["ATHRILL_ROOT"] = str(override)
            for recipe, component in self.ATHRILL_MANIFEST_CASES:
                with self.subTest(recipe=recipe), mock.patch.dict(guide.os.environ, environ, clear=True):
                    path = self.recipe_dir / recipe
                    local = guide.manifest_local_sources(path, guide.load_recipe(path))
                    content = self._athrill_manifest(recipe, component, Path(tmp).resolve(), local)
                    self.assertIn(f"athrill_root: {json.dumps(str(override))}", content)

    def test_standalone_plan_carries_override_without_source_root(self):
        foundation = guide.load_foundation_module()
        catalog = foundation.load_build_catalog(guide.root() / "catalog/foundation-components.json")
        environ = {name: value for name, value in guide.os.environ.items() if name not in self.ATHRILL_INPUT_ENVS}
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp).resolve() / "sljit-override"
            environ["SLJIT_ROOT"] = str(override)
            with mock.patch.dict(guide.os.environ, environ, clear=True):
                plan = foundation.create_build_plan(
                    self.recipe_dir / "athrill-stm32-build.yaml",
                    Path(tmp).resolve() / "foundation/install", catalog, guide.root(),
                )
        self.assertEqual(plan["local_sources"]["SLJIT_ROOT"], str(override))

    def test_isolated_athrill_manifest_rejects_undeclared_input(self):
        foundation = guide.load_foundation_module()
        with tempfile.TemporaryDirectory() as tmp:
            isolated = Path(tmp).resolve()
            source = isolated / "athrill-target-stm32"
            paths = foundation.resolve_workspace(isolated, "test")
            local = {"ATHRILL_ROOT": str(isolated / "a"), "ATHRILL_ARM_COMMON_ROOT": str(isolated / "b"),
                     "ATHRILL_DEVICE_ROOT": str(isolated / "c")}
            with mock.patch.dict(guide.os.environ, {"HAKONIWA_FOUNDATION_SOURCE_ROOT": str(isolated)}):
                with self.assertRaisesRegex(foundation.FoundationError, "SLJIT_ROOT"):
                    foundation.write_component_manifest(
                        "athrill-target-stm32", source, paths, local_sources=local
                    )

    def test_foundation_and_recipe_sources_share_one_plan_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            business_root = Path(temporary) / "hakoniwa-business-pack"
            (business_root / ".git").mkdir(parents=True)
            recipes = business_root / "recipes"
            recipes.mkdir()
            recipe_path = recipes / "demo.yaml"
            foundation_source = business_root.parent / "hakoniwa-core-pro"
            paths = SimpleNamespace(install_prefix=business_root / "work/foundation/install")
            components = {
                "hakoniwa-core-pro": {
                    "repository": "https://example.invalid/core.git",
                    "revision": "v1.0.0",
                }
            }
            foundation_plan = {
                "status": "NEEDS_BUILD",
                "blocked": [],
                "actions": [
                    {
                        "component": "hakoniwa-core-pro",
                        "source": str(foundation_source),
                        "operations": ["doctor", "build", "install"],
                        "reason": "MISSING",
                    }
                ],
            }
            foundation = SimpleNamespace(
                resolve_workspace=lambda _root, _recipe_id: paths,
                load_build_catalog=lambda _path: components,
                create_build_plan=lambda *_args: foundation_plan,
            )
            data = {"id": "demo", "foundation_requirements": {"hakoniwa-core-pro": {}}}

            with mock.patch.object(guide, "root", return_value=business_root):
                with mock.patch.object(
                    guide, "load_foundation_module", return_value=foundation
                ):
                    plan = guide.create_recipe_plan(recipe_path, data)
                    foundation_plan["actions"][0]["requirements"] = {"source": {"revision": "a" * 40}}
                    pinned = guide.create_recipe_plan(recipe_path, data)
                    self.assertEqual(pinned["sources"][0]["revision"], "a" * 40)
                    del foundation_plan["actions"][0]["requirements"]
                    hako = foundation_source / "tools" / "hako.py"
                    hako.parent.mkdir(parents=True)
                    hako.write_text("# test\n", encoding="utf-8")
                    reused_plan = guide.create_recipe_plan(recipe_path, data)

        source = plan["sources"][0]
        self.assertEqual(source["id"], "hakoniwa-core-pro")
        self.assertEqual(source["kind"], "foundation")
        self.assertEqual(source["action"], "clone")
        self.assertEqual(source["repository"], "https://example.invalid/core.git")
        self.assertEqual(source["revision"], "v1.0.0")
        self.assertEqual(
            source["required_artifacts"],
            [{"path": "tools/hako.py", "kind": "file"}],
        )
        self.assertEqual(reused_plan["sources"][0]["action"], "reuse")

    def test_foundation_source_requires_repository_metadata_before_clone(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            business_root = Path(temporary) / "hakoniwa-business-pack"
            (business_root / ".git").mkdir(parents=True)
            recipes = business_root / "recipes"
            recipes.mkdir()
            recipe_path = recipes / "demo.yaml"
            paths = SimpleNamespace(install_prefix=business_root / "work/foundation/install")
            foundation_plan = {
                "status": "NEEDS_BUILD",
                "blocked": [],
                "actions": [
                    {
                        "component": "hakoniwa-core-pro",
                        "source": str(business_root.parent / "hakoniwa-core-pro"),
                        "operations": ["build"],
                        "reason": "MISSING",
                    }
                ],
            }
            foundation = SimpleNamespace(
                resolve_workspace=lambda _root, _recipe_id: paths,
                load_build_catalog=lambda _path: {"hakoniwa-core-pro": {}},
                create_build_plan=lambda *_args: foundation_plan,
            )

            with mock.patch.object(guide, "root", return_value=business_root):
                with mock.patch.object(
                    guide, "load_foundation_module", return_value=foundation
                ):
                    with self.assertRaisesRegex(
                        guide.RecipeGuideError, "has no repository URL"
                    ):
                        guide.create_recipe_plan(
                            recipe_path,
                            {"id": "demo", "foundation_requirements": {"hakoniwa-core-pro": {}}},
                        )

    def test_recipe_plan_uses_generated_foundation_requirements(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            business_root = Path(temporary) / "hakoniwa-business-pack"
            (business_root / ".git").mkdir(parents=True)
            recipes = business_root / "recipes"
            recipes.mkdir()
            recipe_path = recipes / "demo.yaml"
            generated = business_root / "work/recipes/demo/config/foundation-requirements.yaml"
            paths = SimpleNamespace(
                install_prefix=business_root / "work/foundation/install"
            )
            create_build_plan = mock.Mock(
                return_value={
                    "status": "SATISFIED",
                    "blocked": [],
                    "actions": [],
                }
            )
            foundation = SimpleNamespace(
                resolve_workspace=lambda _root, _recipe_id: paths,
                load_build_catalog=lambda _path: {},
                create_build_plan=create_build_plan,
            )

            with mock.patch.object(guide, "root", return_value=business_root):
                with mock.patch.object(
                    guide, "load_foundation_module", return_value=foundation
                ):
                    plan = guide.create_recipe_plan(
                        recipe_path,
                        {"id": "demo", "foundation_requirements": {"static": {}}},
                        generated,
                    )

        self.assertEqual(create_build_plan.call_args.args[0], generated.resolve())
        self.assertEqual(plan["foundation_requirements"], str(generated.resolve()))

    def test_configure_reuses_generated_requirements_for_build_and_doctor(self) -> None:
        recipe_path = self.recipe_dir / "drone-fleet-single-host.yaml"
        generated = Path("/tmp/generated-foundation-requirements.yaml")
        paths = SimpleNamespace(
            install_prefix=Path("/foundation/install"),
            foundation_python=Path("/foundation/python"),
            recipe_root=Path("/recipe-work"),
        )
        build_plan = {"blocked": [], "actions": []}
        foundation = SimpleNamespace(
            resolve_workspace=mock.Mock(return_value=paths),
            load_build_catalog=mock.Mock(return_value={}),
            create_build_plan=mock.Mock(return_value=build_plan),
            execute_build_plan=mock.Mock(),
        )
        source_plan = {
            "foundation": build_plan,
            "foundation_requirements": str(generated),
            "sources": [],
            "python_requirements": None,
            "runtime": None,
        }

        with mock.patch.object(
            guide, "create_recipe_plan", return_value=source_plan
        ) as create_plan:
            with mock.patch.object(guide, "print_recipe_plan"):
                with mock.patch.object(guide, "materialize_sources"):
                    with mock.patch.object(
                        guide, "load_foundation_module", return_value=foundation
                    ):
                        with mock.patch.object(
                            guide, "materialize_recipe_runtime", return_value=None
                        ):
                            with mock.patch.object(
                                guide, "doctor_recipe", return_value=0
                            ) as doctor:
                                result = guide.configure_recipe(
                                    recipe_path,
                                    {"id": "drone-fleet-single-host"},
                                    generated,
                                )

        self.assertEqual(result, 0)
        create_plan.assert_called_once_with(
            recipe_path, {"id": "drone-fleet-single-host"}, generated
        )
        self.assertEqual(
            foundation.create_build_plan.call_args.args[0], generated.resolve()
        )
        doctor.assert_called_once_with(
            recipe_path,
            {"id": "drone-fleet-single-host"},
            generated,
            check_installed=False,
        )

    def test_doctor_inspects_generated_foundation_requirements(self) -> None:
        recipe_path = self.recipe_dir / "drone-fleet-single-host.yaml"
        generated = Path("/tmp/generated-foundation-requirements.yaml")
        paths = SimpleNamespace(install_prefix=Path("/foundation/install"))
        inspection = {"status": "SATISFIED", "components": [], "runtime": {}}
        foundation = SimpleNamespace(
            resolve_workspace=mock.Mock(return_value=paths),
            inspect_foundation=mock.Mock(return_value=inspection),
            print_inspection=mock.Mock(),
        )

        with mock.patch.object(
            guide, "load_foundation_module", return_value=foundation
        ):
            with mock.patch.object(guide, "inspect_local_requirements", return_value=[]):
                with mock.patch.object(
                    guide,
                    "inspect_recipe_runtime",
                    return_value={
                        "status": "NOT_DECLARED",
                        "launcher": "",
                        "reasons": [],
                    },
                ):
                    result = guide.doctor_recipe(
                        recipe_path,
                        {"id": "drone-fleet-single-host"},
                        generated,
                    )

        self.assertEqual(result, 0)
        self.assertEqual(
            foundation.inspect_foundation.call_args.args[0], generated.resolve()
        )

    def test_python_only_recipe_plan_has_no_component_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            business_root = base / "hakoniwa-business-pack"
            repository = base / "python-only-recipe"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes" / "requirements").mkdir(parents=True)
            recipe_path = repository / "recipes" / "demo.yaml"
            requirements = repository / "recipes" / "requirements" / "demo.txt"
            requirements.write_text("example-package==1.0.0\n", encoding="utf-8")
            paths = SimpleNamespace(
                install_prefix=business_root / "work" / "foundation" / "install"
            )
            foundation_plan = {
                "status": "SATISFIED",
                "blocked": [],
                "actions": [],
            }
            create_build_plan = mock.Mock(return_value=foundation_plan)
            foundation = SimpleNamespace(
                resolve_workspace=lambda _root, _recipe_id: paths,
                load_build_catalog=lambda _path: {},
                create_build_plan=create_build_plan,
            )
            data = self.python_only_recipe_data(
                "demo", "recipes/requirements/demo.txt"
            )

            with mock.patch.object(guide, "root", return_value=business_root):
                with mock.patch.object(
                    guide, "load_foundation_module", return_value=foundation
                ):
                    plan = guide.create_recipe_plan(recipe_path, data)

        self.assertEqual(plan["foundation"], foundation_plan)
        self.assertEqual(plan["sources"], [])
        self.assertEqual(plan["python_requirements"], str(requirements.resolve()))
        self.assertEqual(create_build_plan.call_args.args[0], recipe_path)

    def test_python_only_recipe_doctor_inspects_foundation_python(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "python-only-recipe"
            (repository / ".git").mkdir(parents=True)
            requirements = repository / "recipes/requirements/python-only.txt"
            requirements.parent.mkdir(parents=True)
            requirements.write_text("example-package==1.0.0\n", encoding="utf-8")
            recipe_path = repository / "recipes/python-only.yaml"
            paths = SimpleNamespace(install_prefix=Path("/foundation/install"))
            inspection = {
                "status": "SATISFIED",
                "components": [],
                "runtime": {"python": {"status": "SATISFIED"}},
            }
            foundation = SimpleNamespace(
                resolve_workspace=mock.Mock(return_value=paths),
                inspect_foundation=mock.Mock(return_value=inspection),
                print_inspection=mock.Mock(),
            )
            data = self.python_only_recipe_data(
                "python-only", "recipes/requirements/python-only.txt"
            )

            with mock.patch.object(
                guide, "load_foundation_module", return_value=foundation
            ):
                result = guide.doctor_recipe(recipe_path, data)

        self.assertEqual(result, 0)
        foundation.inspect_foundation.assert_called_once_with(
            recipe_path, paths.install_prefix, validate_core_config=True
        )

    def test_python_only_recipe_configure_installs_requirements_without_components(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            business_root = base / "hakoniwa-business-pack"
            repository = base / "python-only-recipe"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes" / "requirements").mkdir(parents=True)
            recipe_path = repository / "recipes" / "demo.yaml"
            requirements = repository / "recipes" / "requirements" / "demo.txt"
            requirements.write_text("example-package==1.0.0\n", encoding="utf-8")
            python = business_root / "work" / "foundation" / "install" / "python" / "bin" / "python"
            paths = SimpleNamespace(
                install_prefix=business_root / "work" / "foundation" / "install",
                foundation_python=python.parent.parent,
                recipe_root=business_root / "work" / "recipes" / "demo",
            )
            foundation_plan = {
                "status": "SATISFIED",
                "blocked": [],
                "actions": [],
            }
            inspection = {
                "status": "SATISFIED",
                "components": [],
                "runtime": {"python": {"status": "SATISFIED"}},
            }
            foundation = SimpleNamespace(
                resolve_workspace=mock.Mock(return_value=paths),
                load_build_catalog=mock.Mock(return_value={}),
                create_build_plan=mock.Mock(return_value=foundation_plan),
                execute_build_plan=mock.Mock(),
                foundation_python_executable=mock.Mock(return_value=python),
                inspect_foundation=mock.Mock(return_value=inspection),
                print_inspection=mock.Mock(),
            )
            data = self.python_only_recipe_data(
                "demo", "recipes/requirements/demo.txt"
            )
            completed = mock.Mock(returncode=0)

            with mock.patch.object(guide, "root", return_value=business_root):
                with mock.patch.object(
                    guide, "load_foundation_module", return_value=foundation
                ):
                    with mock.patch.object(
                        guide.subprocess, "run", return_value=completed
                    ) as run:
                        result = guide.configure_recipe(recipe_path, data)

        self.assertEqual(result, 0)
        self.assertEqual(foundation.create_build_plan.call_count, 2)
        foundation.execute_build_plan.assert_called_once_with(foundation_plan, paths)
        run.assert_called_once_with(
            [str(python), "-m", "pip", "install", "-r", str(requirements.resolve())],
            cwd=repository.resolve(),
            check=False,
        )

    def test_incomplete_python_only_recipe_blocks_commands_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            business_root = Path(temporary) / "hakoniwa-business-pack"
            (business_root / ".git").mkdir(parents=True)
            recipe_path = business_root / "demo.yaml"
            recipe_path.write_text(
                "id: demo\nfoundation_requirements: {}\n",
                encoding="utf-8",
            )
            data = {"id": "demo", "foundation_requirements": {}}

            for command in ("doctor", "plan", "configure"):
                with self.subTest(command=command):
                    stderr = io.StringIO()
                    with mock.patch.object(guide, "root", return_value=business_root):
                        with mock.patch.object(guide, "load_recipe", return_value=data):
                            with mock.patch.object(guide, "warn_if_workspace_invalid"):
                                with mock.patch.object(guide.sys, "stderr", stderr):
                                    result = guide.main(
                                        [command, "--recipe", str(recipe_path)]
                                    )

                    self.assertEqual(result, 2)
                    self.assertIn("foundation_contract", stderr.getvalue())
                    self.assertIn("workspace.mode must be managed", stderr.getvalue())
                    self.assertFalse((business_root / "work").exists())

    def test_required_contract_without_foundation_requirements_blocks_commands(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            business_root = Path(temporary) / "hakoniwa-business-pack"
            (business_root / ".git").mkdir(parents=True)
            (business_root / "requirements.txt").write_text(
                "example-package==1.0.0\n", encoding="utf-8"
            )
            recipe_path = business_root / "demo.yaml"
            recipe_path.write_text("id: demo\n", encoding="utf-8")
            data = self.python_only_recipe_data("demo", "requirements.txt")
            del data["foundation_requirements"]

            for command in ("doctor", "plan", "configure"):
                with self.subTest(command=command):
                    stderr = io.StringIO()
                    with mock.patch.object(guide, "root", return_value=business_root):
                        with mock.patch.object(guide, "load_recipe", return_value=data):
                            with mock.patch.object(guide, "warn_if_workspace_invalid"):
                                with mock.patch.object(guide.sys, "stderr", stderr):
                                    result = guide.main(
                                        [command, "--recipe", str(recipe_path)]
                                    )

                    self.assertEqual(result, 2)
                    self.assertIn("foundation_requirements is missing", stderr.getvalue())
                    self.assertFalse((business_root / "work").exists())

    def test_python_only_recipe_rejects_core_runtime_signals(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "python-only-recipe"
            (repository / ".git").mkdir(parents=True)
            requirements = repository / "requirements.txt"
            requirements.write_text("example-package==1.0.0\n", encoding="utf-8")
            recipe_path = repository / "demo.yaml"
            data = self.python_only_recipe_data("demo", "requirements.txt")
            data["execution_environment"].update(
                {
                    "shared_memory": {"required": True},
                    "python": {"hakopy_available": "required-for-runtime"},
                }
            )
            data["execution_environment"]["hakoniwa"][
                "hako_cmd_access"
            ] = "required"

            with self.assertRaisesRegex(
                guide.RecipeGuideError,
                "Foundation-Python-only Recipe conflicts with Core runtime signals",
            ) as raised:
                guide._foundation_requirements_input(recipe_path, data)

        message = str(raised.exception)
        self.assertIn("shared_memory.required", message)
        self.assertIn("python.hakopy_available", message)
        self.assertIn("hakoniwa.hako_cmd_access", message)

    def test_python_only_recipe_requires_existing_requirements_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "python-only-recipe"
            (repository / ".git").mkdir(parents=True)
            recipe_path = repository / "demo.yaml"
            data = self.python_only_recipe_data("demo", "requirements.txt")

            with self.assertRaisesRegex(
                guide.RecipeGuideError,
                "runtime_dependencies.python.requirements file not found",
            ):
                guide._foundation_requirements_input(recipe_path, data)

    def test_automatic_source_rejects_target_outside_declared_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            with self.assertRaisesRegex(
                guide.RecipeGuideError, "outside the declared sibling boundary"
            ):
                guide._resolve_source_requirement(
                    source_id="viewer",
                    kind="recipe",
                    target=base / "nested" / "viewer",
                    source_type="git",
                    repository="https://example.invalid/viewer.git",
                    revision=None,
                    required_artifacts=[],
                    clone_boundary=base,
                )

    def test_materialize_sources_uses_one_clone_policy_for_both_kinds(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            sources = [
                {
                    "id": "core",
                    "kind": "foundation",
                    "action": "clone",
                    "target": str(base / "core"),
                    "repository": "https://example.invalid/core.git",
                    "revision": None,
                    "required_artifacts": [],
                },
                {
                    "id": "viewer",
                    "kind": "recipe",
                    "action": "clone",
                    "target": str(base / "viewer"),
                    "repository": "https://example.invalid/viewer.git",
                    "revision": "v1.0.0",
                    "required_artifacts": [],
                },
            ]
            reused = base / "existing"
            reused.mkdir()
            sources.append(
                {
                    "id": "existing",
                    "kind": "recipe",
                    "action": "reuse",
                    "target": str(reused),
                    "repository": "https://example.invalid/existing.git",
                    "revision": None,
                    "required_artifacts": [],
                }
            )

            def materialize(_url: str, target: Path, *, revision: str | None = None) -> None:
                target.mkdir()

            with mock.patch.object(
                guide, "_clone_repository", side_effect=materialize
            ) as clone:
                guide.materialize_sources(sources)

        self.assertEqual(clone.call_count, 2)
        self.assertEqual(clone.call_args_list[0].kwargs["revision"], None)
        self.assertEqual(clone.call_args_list[1].kwargs["revision"], "v1.0.0")

    def test_unresolved_source_blocks_all_clones_before_side_effects(self) -> None:
        sources = [
            {
                "id": "core",
                "kind": "foundation",
                "action": "clone",
                "target": "/tmp/core",
                "repository": "https://example.invalid/core.git",
                "revision": None,
                "required_artifacts": [],
            },
            {
                "id": "private-input",
                "kind": "recipe",
                "action": "provide-local",
                "target": "/tmp/private-input",
                "repository": None,
                "revision": None,
                "required_artifacts": [],
            },
        ]

        with mock.patch.object(guide, "_clone_repository") as clone:
            with self.assertRaisesRegex(
                guide.RecipeGuideError, "cannot be materialized automatically"
            ):
                guide.materialize_sources(sources)

        clone.assert_not_called()

    def test_recipe_runtime_rejects_secret_like_environment_variables(self) -> None:
        data = {
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {"SERVICE_TOKEN": "must-not-be-persisted"},
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        with self.assertRaisesRegex(guide.RecipeGuideError, "must not persist"):
            guide.validate_recipe_runtime(data)

    def test_materialize_recipe_runtime_generates_environment_activation_and_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "recipe-repository"
            (repository / ".git").mkdir(parents=True)
            (repository / "recipes" / "launcher").mkdir(parents=True)
            recipe_path = repository / "recipes" / "demo.yaml"
            template = repository / "recipes" / "launcher" / "demo.json"
            template.write_text('{"version":"0.1","assets":[]}', encoding="utf-8")
            workspace = Path(temporary) / "work" / "recipes" / "demo"
            paths = SimpleNamespace(recipe_root=workspace)
            data = {
                "id": "demo",
                "recipe_runtime_schema_version": 1,
                "recipe_runtime": {
                    "environment": {"DEMO_ROOT": "${RECIPE_REPOSITORY}"},
                    "launcher": {
                        "template": "recipes/launcher/demo.json",
                        "output": "config/launcher.json",
                        "mode": "immediate",
                    },
                },
            }
            with mock.patch.object(
                guide,
                "resolve_recipe_environment",
                return_value=({"DEMO_ROOT": str(repository)}, paths),
            ):
                payload = guide.materialize_recipe_runtime(recipe_path, data)
            self.assertIsNotNone(payload)
            environment = json.loads(
                (workspace / "environment.json").read_text(encoding="utf-8")
            )
            self.assertEqual(environment["variables"]["DEMO_ROOT"], str(repository))
            self.assertTrue((workspace / "activate").is_file())
            self.assertTrue((workspace / "Activate.ps1").is_file())
            self.assertEqual(
                (workspace / "config" / "launcher.json").read_text(encoding="utf-8"),
                template.read_text(encoding="utf-8"),
            )

    def test_recipe_repository_root_supports_gitless_portable_package(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "portable-business-pack"
            recipe_path = repository / "recipes" / "examples" / "demo.yaml"
            recipe_path.parent.mkdir(parents=True)
            recipe_path.write_text("id: demo\n", encoding="utf-8")
            with mock.patch.object(guide, "root", return_value=repository):
                self.assertEqual(
                    guide.recipe_repository_root(recipe_path), repository.resolve()
                )

    def test_recipe_repository_root_supports_portable_sibling_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary) / "portable-recipe-repository"
            recipe_path = repository / "recipes/usecases/demo.yaml"
            recipe_path.parent.mkdir(parents=True)
            recipe_path.write_text("id: demo\n", encoding="utf-8")
            (repository / ".hakoniwa-repository-root").write_text(
                "portable repository root\n", encoding="utf-8"
            )
            self.assertEqual(
                guide.recipe_repository_root(recipe_path), repository.resolve()
            )

    def test_extending_recipe_takes_the_base_sections_and_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base_repository = Path(temporary) / "base-repository"
            extending_repository = Path(temporary) / "extending-repository"
            base = base_repository / "recipes/usecases/base-run.yaml"
            extending = extending_repository / "recipes/variant-run.yaml"
            for repository in (base_repository, extending_repository):
                (repository / "recipes/usecases").mkdir(parents=True)
                (repository / ".hakoniwa-repository-root").write_text("root\n", encoding="utf-8")
            base.write_text(
                "id: base-run\ntitle: Base\nurban_mobility:\n  use_case: car-rc\n", encoding="utf-8"
            )
            extending.write_text(
                "id: variant-run\n"
                "extends: ../../base-repository/recipes/usecases/base-run.yaml\n"
                "variant:\n  camera: false\n",
                encoding="utf-8",
            )
            data = guide.load_recipe(extending)
            self.assertEqual(data["id"], "variant-run")
            self.assertEqual(data["title"], "Base")
            self.assertEqual(data["urban_mobility"], {"use_case": "car-rc"})
            self.assertEqual(data["variant"], {"camera": False})
            self.assertEqual(Path(data["extends"]).resolve(), base.resolve())
            self.assertEqual(guide.extended_recipe(extending).resolve(), base.resolve())
            self.assertIsNone(guide.extended_recipe(base))
            self.assertEqual(
                guide.recipe_repository_root(extending), base_repository.resolve()
            )
            self.assertEqual(
                guide.recipe_section_file(extending, "urban_mobility").resolve(), base.resolve()
            )
            self.assertEqual(guide.recipe_section_file(extending, "variant"), extending)

    def test_launcher_environment_substitution_escapes_windows_paths(self) -> None:
        substituted = guide._substitute_launcher_environment(
            '{"cwd":"${RECIPE_REPOSITORY}"}',
            {"RECIPE_REPOSITORY": r"C:\project\hakoniwa-business-pack"},
        )
        self.assertEqual(
            json.loads(substituted)["cwd"],
            r"C:\project\hakoniwa-business-pack",
        )

    def test_launch_recipe_uses_foundation_python_and_composed_environment(self) -> None:
        data = {
            "id": "demo",
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {"DEMO_ROOT": "${RECIPE_REPOSITORY}"},
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        paths = SimpleNamespace(
            recipe_root=Path("/tmp/recipe-runtime"),
            foundation_python=Path("/tmp/foundation-python"),
        )
        foundation = SimpleNamespace(
            foundation_python_executable=lambda value: Path("/foundation/bin/python")
        )
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch.object(
            guide,
            "inspect_recipe_runtime",
            return_value={"status": "SATISFIED", "reasons": []},
        ), mock.patch.object(
            guide,
            "resolve_recipe_environment",
            return_value=({"DEMO_ROOT": "/demo"}, paths),
        ), mock.patch.object(
            guide, "load_foundation_module", return_value=foundation
        ), mock.patch.object(
            guide,
            "_launcher_environment",
            return_value={"HAKONIWA_WORKSPACE_ACTIVE": "1", "DEMO_ROOT": "/demo"},
        ), mock.patch.object(
            guide, "recipe_repository_root", return_value=Path("/recipe")
        ), mock.patch.object(guide.subprocess, "Popen", return_value=process) as popen:
            self.assertEqual(guide.launch_recipe(Path("demo.yaml"), data), 0)
        command = popen.call_args.args[0]
        self.assertEqual(command[0], str(Path("/foundation/bin/python")))
        self.assertIn("hakoniwa_pdu.apps.launcher.hako_launcher", command)
        self.assertEqual(popen.call_args.kwargs["env"]["DEMO_ROOT"], "/demo")

    def test_launch_recipe_waits_for_launcher_after_keyboard_interrupt(self) -> None:
        data = {
            "id": "demo",
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {"DEMO_ROOT": "${RECIPE_REPOSITORY}"},
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        paths = SimpleNamespace(
            recipe_root=Path("/tmp/recipe-runtime"),
            foundation_python=Path("/tmp/foundation-python"),
        )
        foundation = SimpleNamespace(
            foundation_python_executable=lambda value: Path("/foundation/bin/python")
        )
        process = mock.Mock()
        process.wait.side_effect = [KeyboardInterrupt(), 0]
        with mock.patch.object(
            guide,
            "inspect_recipe_runtime",
            return_value={"status": "SATISFIED", "reasons": []},
        ), mock.patch.object(
            guide,
            "resolve_recipe_environment",
            return_value=({"DEMO_ROOT": "/demo"}, paths),
        ), mock.patch.object(
            guide, "load_foundation_module", return_value=foundation
        ), mock.patch.object(
            guide, "_launcher_environment", return_value={}
        ), mock.patch.object(
            guide, "recipe_repository_root", return_value=Path("/recipe")
        ), mock.patch.object(guide.subprocess, "Popen", return_value=process):
            self.assertEqual(guide.launch_recipe(Path("demo.yaml"), data), 0)
        process.wait.assert_has_calls([mock.call(), mock.call(timeout=10)])

    def test_launch_workflow_prepares_a_distinct_session_for_stock_launcher(self) -> None:
        workflow = {
            "prepare_launch": ["fixture-preparer", "${RECIPE_SESSION}"],
            "session_environment": {
                "RUN_DIRECTORY": "${RECIPE_SESSION}",
                "HAKO_CONFIG_PATH": "${RECIPE_SESSION}/core.json",
            },
        }
        data = {
            "id": "demo",
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {"DEMO_ROOT": "${RECIPE_REPOSITORY}"},
                "workflow": workflow,
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        recipe = Path("demo.yaml")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = SimpleNamespace(recipe_root=root)
            python = root / "python/bin/python"
            process = mock.Mock()
            process.wait.return_value = 0
            with mock.patch.object(
                guide, "inspect_recipe_runtime", return_value={"status": "SATISFIED"}
            ) as inspect, mock.patch.object(
                guide, "resolve_recipe_environment", return_value=({"DEMO_ROOT": "/demo"}, paths)
            ), mock.patch.object(
                guide, "_foundation_python", return_value=python
            ), mock.patch.object(
                guide, "_prepare_launch"
            ) as prepare, mock.patch.object(
                guide, "_launcher_environment", side_effect=lambda _path, _data, variables: variables
            ), mock.patch.object(
                guide, "recipe_repository_root", return_value=root
            ), mock.patch.object(guide.subprocess, "Popen", return_value=process) as popen:
                self.assertEqual(guide.launch_recipe(recipe, data), 0)
                self.assertEqual(guide.launch_recipe(recipe, data), 0)

            first, second = (call.args[3] for call in prepare.call_args_list)
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, root / "runs")
            for call, session in zip(popen.call_args_list, (first, second)):
                self.assertEqual(call.args[0][:3], [
                    str(python), "-m", "hakoniwa_pdu.apps.launcher.hako_launcher",
                ])
                self.assertEqual(call.kwargs["env"]["RUN_DIRECTORY"], str(session))
                self.assertEqual(Path(call.kwargs["env"]["HAKO_CONFIG_PATH"]), session / "core.json")
                inspect.assert_any_call(recipe, data, session=session)

    def test_qemu_launcher_is_unavailable_without_rx_rust(self) -> None:
        path = self.recipe_dir / "qemu-rx-hakoniwa.yaml"
        data = guide.load_recipe(path)
        with mock.patch.dict(guide.os.environ, {"RX_TOOLCHAIN": ""}), mock.patch.object(
            guide, "_prepare_launch"
        ) as prepare, mock.patch.object(guide.subprocess, "Popen") as popen:
            self.assertEqual(guide.launch_recipe(path, data), 0)
        prepare.assert_not_called()
        popen.assert_not_called()

    def test_qemu_launcher_uses_recipe_path_and_library_on_both_platforms(self) -> None:
        path = self.recipe_dir / "qemu-rx-hakoniwa.yaml"
        data = guide.load_recipe(path)
        for platform, library_path in (("darwin", "DYLD_LIBRARY_PATH"), ("linux", "LD_LIBRARY_PATH")):
            env = {"PATH": "/foundation/bin", library_path: "/foundation/lib"}
            workspace = SimpleNamespace(
                resolve_workspace=lambda root: None,
                build_environment=lambda paths: dict(env),
            )
            with self.subTest(platform=platform), mock.patch.object(
                guide.sys, "platform", platform
            ), mock.patch.object(guide.os, "pathsep", ":"), mock.patch.object(
                guide, "load_workspace_module", return_value=workspace
            ), mock.patch.object(
                guide, "_runtime_context", return_value=({"RECIPE_INSTALL": "/recipe/install"}, None)
            ):
                result = guide._launcher_environment(path, data, {})
            self.assertEqual(result["PATH"], "/recipe/install/bin:/foundation/bin")
            self.assertEqual(result[library_path], "/recipe/install/lib:/foundation/lib")

    def test_posix_cli_runs_launcher_in_its_foreground_process(self) -> None:
        data = {
            "id": "demo",
            "recipe_runtime_schema_version": 1,
            "recipe_runtime": {
                "environment": {"DEMO_ROOT": "${RECIPE_REPOSITORY}"},
                "launcher": {
                    "template": "recipes/launcher/demo.json",
                    "output": "config/launcher.json",
                    "mode": "immediate",
                },
            },
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = SimpleNamespace(recipe_root=root)
            python = Path("/foundation/bin/python")
            previous = Path.cwd()
            with mock.patch.object(
                guide, "inspect_recipe_runtime", return_value={"status": "SATISFIED"}
            ), mock.patch.object(
                guide, "resolve_recipe_environment", return_value=({}, paths)
            ), mock.patch.object(
                guide, "_foundation_python", return_value=python
            ), mock.patch.object(
                guide, "_launcher_environment", return_value={"DEMO_ROOT": "/demo"}
            ), mock.patch.object(
                guide, "recipe_repository_root", return_value=root
            ), mock.patch.object(
                guide.os, "execvpe", side_effect=OSError("exec failed")
            ) as execvpe, mock.patch.object(guide.subprocess, "Popen") as popen:
                with self.assertRaisesRegex(OSError, "exec failed"):
                    guide.launch_recipe(Path("demo.yaml"), data, replace_process=True)
            popen.assert_not_called()
            self.assertEqual(execvpe.call_args.args[0], str(python))
            self.assertEqual(execvpe.call_args.args[2], {"DEMO_ROOT": "/demo"})
            self.assertEqual(Path.cwd(), previous)

    def test_git_clone_can_limit_or_skip_submodules(self) -> None:
        completed = SimpleNamespace(returncode=0)
        with tempfile.TemporaryDirectory() as temporary, mock.patch.object(
            guide.subprocess, "run", return_value=completed
        ) as run:
            target = Path(temporary) / "dependency"
            guide._clone_repository("https://example.invalid/demo.git", target, submodules=[])
            self.assertEqual(run.call_count, 1)
            self.assertNotIn("--recurse-submodules", run.call_args.args[0])
            run.reset_mock()
            guide._clone_repository(
                "https://example.invalid/demo.git", target,
                revision="a" * 40, submodules=["thirdparty/needed"],
            )
            self.assertEqual(
                run.call_args.args[0],
                ["git", "-C", str(target), "submodule", "update", "--init", "--recursive",
                 "--", "thirdparty/needed"],
            )

    def test_dynamic_experiment_guide_uses_declared_foundation_order(self) -> None:
        recipe_path = self.recipe_dir / "drone-fleet-single-host.yaml"
        data = guide.load_recipe(recipe_path)
        commands = [item.command for item in guide._command_items(data, recipe_path)]
        prepare_native = (
            "python tools/recipe/drone_fleet_single_host.py prepare-native"
        )
        prepare_viewer = (
            "python tools/recipe/drone_fleet_single_host.py prepare-viewer"
        )
        configure = "python tools/recipe/drone_fleet_single_host.py configure"
        generated_doctor = (
            "python tools/foundation.py doctor --recipe "
            "work/recipes/drone-fleet-single-host/config/foundation-requirements.yaml"
        )
        self.assertIn(prepare_native, commands)
        self.assertIn(prepare_viewer, commands)
        self.assertIn(configure, commands)
        self.assertIn(generated_doctor, commands)
        self.assertLess(commands.index(prepare_native), commands.index(configure))
        self.assertLess(commands.index(prepare_viewer), commands.index(configure))
        self.assertLess(commands.index(configure), commands.index(generated_doctor))
        self.assertNotIn(
            "python tools/foundation.py doctor --recipe "
            "recipes/examples/drone-fleet-single-host.yaml",
            commands,
        )
        configuration = guide._configuration_items(data)
        rendered = "\n".join(f"{item.label}: {item.value}" for item in configuration)
        self.assertIn("drones_per_process", rendered)
        self.assertIn("drone_count=200", rendered)
        self.assertIn("one extra drone to each final process", rendered)

    def test_managed_git_clone_is_recursive(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "dependency"
            completed = mock.Mock(returncode=0)
            with mock.patch.object(guide.subprocess, "run", return_value=completed) as run:
                guide._clone_repository(
                    "https://example.invalid/dependency.git",
                    target,
                    revision="v1.0.0",
                )
            run.assert_called_once_with(
                [
                    "git",
                    "clone",
                    "--recurse-submodules",
                    "--branch",
                    "v1.0.0",
                    "--single-branch",
                    "https://example.invalid/dependency.git",
                    str(target),
                ],
                cwd=target.parent,
                check=False,
            )

    def test_readiness_and_background_handoff_are_rendered_as_notes(self) -> None:
        notes = guide._agency_notes(
            {
                "demo": {
                    "readiness": {
                        "lifecycle_state": {
                            "required": "RUNNING",
                            "sufficient": False,
                        },
                        "checks": [
                            {
                                "id": "http",
                                "target": "127.0.0.1:8000",
                                "expected": "TCP connection succeeds.",
                            }
                        ],
                        "operator_handoff": {
                            "background": True,
                            "next_actions": ["open-viewer", "status", "stop"],
                        },
                    }
                }
            }
        )

        content = "\n".join(notes)
        self.assertIn("これだけではDemo Readyではありません", content)
        self.assertIn("127.0.0.1:8000", content)
        self.assertIn("startの復帰後もDemoは継続します", content)
        self.assertIn("open-viewer, status, stop", content)


if __name__ == "__main__":
    unittest.main()
