#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

WORKSPACE_SCRIPT = Path(__file__).with_name("workspace.py")
SPEC = importlib.util.spec_from_file_location("business_pack_workspace", WORKSPACE_SCRIPT)
assert SPEC is not None and SPEC.loader is not None
workspace = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = workspace
SPEC.loader.exec_module(workspace)

BOOTSTRAP_SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "foundation"
    / "python"
    / "hakoniwa_workspace_bootstrap.py"
)
BOOTSTRAP_SPEC = importlib.util.spec_from_file_location(
    "business_pack_workspace_bootstrap",
    BOOTSTRAP_SCRIPT,
)
assert BOOTSTRAP_SPEC is not None and BOOTSTRAP_SPEC.loader is not None
bootstrap = importlib.util.module_from_spec(BOOTSTRAP_SPEC)
BOOTSTRAP_SPEC.loader.exec_module(bootstrap)


class WorkspaceEnvironmentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "business-pack"
        self.root.mkdir(parents=True)
        bootstrap_source = self.root / "foundation" / "python"
        bootstrap_source.mkdir(parents=True)
        shutil.copyfile(
            BOOTSTRAP_SCRIPT,
            bootstrap_source / "hakoniwa_workspace_bootstrap.py",
        )
        self.paths = workspace.resolve_workspace(self.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_layout_stays_under_business_pack_work(self) -> None:
        self.assertEqual(
            self.paths.foundation_root,
            self.root.resolve() / "work" / "foundation",
        )
        for path in (
            self.paths.install_prefix,
            self.paths.foundation_python_root,
            self.paths.foundation_config,
            self.paths.activate_posix,
            self.paths.activate_powershell,
        ):
            self.assertTrue(path.is_relative_to(self.root.resolve() / "work"))

    def test_workdir_precedence_and_relative_resolution(self) -> None:
        explicit = Path(self.temporary.name) / "explicit"
        with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(Path(self.temporary.name) / "env")}, clear=False):
            self.assertEqual(workspace.resolve_workspace(self.root).work_root, (Path(self.temporary.name) / "env").resolve())
            self.assertEqual(workspace.resolve_workspace(self.root, explicit).work_root, explicit.resolve())
        self.assertEqual(
            workspace.resolve_workspace(self.root, Path("relative-work")).work_root,
            (Path.cwd() / "relative-work").resolve(),
        )

    def test_enter_parser_accepts_workdir(self) -> None:
        args = workspace.create_parser().parse_args(["enter", "--workdir", "custom"])
        self.assertEqual(args.workdir, Path("custom"))

    def test_environment_removes_ambient_python_discovery(self) -> None:
        base = {
            "PATH": os.pathsep.join(("/legacy/bin", "/another/bin")),
            "PYTHONPATH": "/legacy/hakopy",
            "PYTHONHOME": "/legacy/python",
            "HOME": "/home/test",
        }

        env = workspace.build_environment(self.paths, base)

        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("PYTHONHOME", env)
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        self.assertEqual(env["HAKONIWA_WORKSPACE_ACTIVE"], "1")
        self.assertEqual(env["HAKONIWA_WORKSPACE_ROOT"], str(self.root.resolve()))
        self.assertEqual(env["HAKONIWA_WORK_DIR"], str(self.paths.work_root))
        self.assertEqual(env["HAKONIWA_HOME"], str(self.paths.install_prefix))
        self.assertEqual(
            env["HAKO_PDU_ENDPOINT_RUNTIME_DIRS"],
            str(self.paths.foundation_bin),
        )
        self.assertEqual(env["VIRTUAL_ENV"], str(self.paths.foundation_python_root))
        path_entries = env["PATH"].split(os.pathsep)
        self.assertEqual(path_entries[0], str(self.paths.foundation_python_bin))
        self.assertEqual(path_entries[1], str(self.paths.foundation_bin))
        self.assertEqual(path_entries.count(str(self.paths.foundation_bin)), 1)
        self.assertEqual(env["HOME"], "/home/test")

    def test_prepare_generates_both_activation_surfaces(self) -> None:
        posix, powershell = workspace.prepare(self.paths)

        self.assertTrue(posix.is_file())
        self.assertTrue(powershell.is_file())
        posix_text = posix.read_text(encoding="utf-8")
        powershell_text = powershell.read_text(encoding="utf-8")
        self.assertIn("unset PYTHONPATH", posix_text)
        self.assertIn("unset PYTHONHOME", posix_text)
        self.assertIn("deactivate_hakoniwa", posix_text)
        self.assertIn(str(self.paths.foundation_python_bin), posix_text)
        self.assertIn("HAKO_PDU_ENDPOINT_RUNTIME_DIRS", posix_text)
        self.assertIn("Remove-Item Env:\\PYTHONPATH", powershell_text)
        self.assertIn("Remove-Item Env:\\PYTHONHOME", powershell_text)
        self.assertIn("Exit-HakoniwaWorkspace", powershell_text)
        self.assertIn(str(self.paths.foundation_python_bin), powershell_text)
        self.assertIn("HAKO_PDU_ENDPOINT_RUNTIME_DIRS", powershell_text)

    def test_prepare_installs_foundation_python_bootstrap_pth(self) -> None:
        venv.EnvBuilder(with_pip=False).create(self.paths.foundation_python_root)
        site_packages_dirs = workspace._foundation_site_package_dirs(self.paths)
        self.assertEqual(len(site_packages_dirs), 1)
        site_packages = site_packages_dirs[0]

        workspace.prepare(self.paths)

        pth_path = site_packages / "hakoniwa_workspace_bootstrap.pth"
        self.assertTrue(pth_path.is_file())
        self.assertTrue((site_packages / "hakoniwa_workspace_bootstrap.py").is_file())
        self.assertEqual(
            pth_path.read_text(encoding="utf-8"),
            "import hakoniwa_workspace_bootstrap\n",
        )

    def test_windows_site_packages_layout_is_detected(self) -> None:
        site_packages = self.paths.foundation_python_root / "Lib" / "site-packages"
        site_packages.mkdir(parents=True)

        self.assertEqual(
            workspace._foundation_site_package_dirs(self.paths, windows=True),
            [site_packages],
        )

    def test_posix_bootstrap_is_installed_in_versioned_site_packages(self) -> None:
        site_packages = (
            self.paths.foundation_python_root
            / "lib"
            / "python3.12"
            / "site-packages"
        )
        site_packages.mkdir(parents=True)

        installed = workspace.install_workspace_python_bootstrap(
            self.paths.business_pack_root,
            self.paths.foundation_python_root,
            windows=False,
        )

        pth_path = site_packages / "hakoniwa_workspace_bootstrap.pth"
        self.assertEqual(installed, [pth_path])
        self.assertEqual(
            pth_path.read_text(encoding="utf-8"),
            "import hakoniwa_workspace_bootstrap\n",
        )

    @unittest.skipUnless(
        os.name != "nt" and shutil.which("bash"),
        "POSIX bash is required",
    )
    def test_posix_activation_restores_previous_environment(self) -> None:
        workspace.prepare(self.paths)
        command = f"""
set -eu
export PYTHONPATH=/legacy/hakopy
export PYTHONHOME=/legacy/python
export HAKO_CONFIG_PATH=/legacy/config.json
export HAKO_PDU_ENDPOINT_RUNTIME_DIRS=/legacy/runtime
. {self.paths.activate_posix}
[ -z "${{PYTHONPATH+x}}" ]
[ -z "${{PYTHONHOME+x}}" ]
[ "$HAKONIWA_WORKSPACE_ACTIVE" = 1 ]
[ "$HAKO_CONFIG_PATH" = "{self.paths.foundation_config}" ]
[ "$HAKO_PDU_ENDPOINT_RUNTIME_DIRS" = "{self.paths.foundation_bin}" ]
deactivate_hakoniwa
[ "$PYTHONPATH" = /legacy/hakopy ]
[ "$PYTHONHOME" = /legacy/python ]
[ "$HAKO_CONFIG_PATH" = /legacy/config.json ]
[ "$HAKO_PDU_ENDPOINT_RUNTIME_DIRS" = /legacy/runtime ]
[ -z "${{HAKONIWA_WORKSPACE_ACTIVE+x}}" ]
"""
        result = subprocess.run(
            ["bash", "-c", command],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(
        os.name != "nt" and shutil.which("bash"),
        "POSIX bash is required",
    )
    def test_posix_activation_does_not_add_empty_library_path_entry(self) -> None:
        with mock.patch.object(workspace.platform, "system", return_value="Linux"):
            workspace.prepare(self.paths)
        command = f"""
set -eu
unset LD_LIBRARY_PATH
. {self.paths.activate_posix} >/dev/null
[ "$LD_LIBRARY_PATH" = "{self.paths.foundation_lib}" ]
"""
        result = subprocess.run(
            ["bash", "-c", command],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_snapshot_validation_accepts_workspace_owned_modules(self) -> None:
        snapshot = {
            "executable": str(self.paths.foundation_python),
            "prefix": str(self.paths.foundation_python_root),
            "modules": {
                "hakopy": str(self.paths.foundation_core_python / "hakopy.so"),
                "hakoniwa_pdu": {
                    "file": None,
                    "search_locations": [
                        str(
                            self.paths.foundation_python_root
                            / "lib"
                            / "python3.12"
                            / "site-packages"
                            / "hakoniwa_pdu"
                        )
                    ],
                },
                "hakoniwa_pdu_endpoint": str(
                    self.paths.foundation_python_root
                    / "lib"
                    / "python3.12"
                    / "site-packages"
                    / "hakoniwa_pdu_endpoint"
                    / "__init__.py"
                ),
            },
            "errors": {},
        }

        self.assertEqual(workspace.validate_snapshot(snapshot, self.paths), [])

    @unittest.skipUnless(os.name != "nt", "POSIX venv symlink behavior")
    def test_snapshot_validation_accepts_venv_python_symlink(self) -> None:
        system_python = self.root.parent / "python3.12"
        system_python.write_text("", encoding="utf-8")
        self.paths.foundation_python.parent.mkdir(parents=True)
        self.paths.foundation_python.symlink_to(system_python)
        snapshot = {
            "executable": str(self.paths.foundation_python),
            "prefix": str(self.paths.foundation_python_root),
            "modules": {
                "hakopy": str(self.paths.foundation_core_python / "hakopy.so"),
                "hakoniwa_pdu": str(
                    self.paths.foundation_python_root / "site-packages" / "hakoniwa_pdu"
                ),
                "hakoniwa_pdu_endpoint": str(
                    self.paths.foundation_python_root
                    / "site-packages"
                    / "hakoniwa_pdu_endpoint"
                ),
            },
            "errors": {},
        }

        self.assertEqual(workspace.validate_snapshot(snapshot, self.paths), [])

    def test_runtime_snapshot_with_real_venv_and_namespace_package(self) -> None:
        venv.EnvBuilder(with_pip=False).create(self.paths.foundation_python_root)
        self.paths.foundation_bin.mkdir(parents=True)
        site_packages_dirs = workspace._foundation_site_package_dirs(self.paths)
        self.assertEqual(len(site_packages_dirs), 1)
        site_packages = site_packages_dirs[0]
        (site_packages / "hakopy.py").write_text(
            "VALUE = 'foundation'\n",
            encoding="utf-8",
        )
        (site_packages / "hakoniwa_pdu").mkdir()
        endpoint_package = site_packages / "hakoniwa_pdu_endpoint"
        endpoint_package.mkdir()
        (endpoint_package / "__init__.py").write_text(
            "VALUE = 'foundation'\n",
            encoding="utf-8",
        )
        workspace.prepare(self.paths)

        snapshot = workspace.runtime_snapshot(self.paths)

        self.assertEqual(workspace.validate_snapshot(snapshot, self.paths), [])
        pdu_info = snapshot["modules"]["hakoniwa_pdu"]
        self.assertIsNone(pdu_info["file"])
        self.assertEqual(
            pdu_info["search_locations"],
            [str(site_packages / "hakoniwa_pdu")],
        )

    def test_snapshot_validation_rejects_shadowed_hakopy(self) -> None:
        snapshot = {
            "executable": str(self.paths.foundation_python),
            "prefix": str(self.paths.foundation_python_root),
            "modules": {
                "hakopy": str(self.root.parent / "legacy" / "hakopy.pyd"),
                "hakoniwa_pdu": str(
                    self.paths.foundation_python_root / "site-packages" / "hakoniwa_pdu.py"
                ),
                "hakoniwa_pdu_endpoint": str(
                    self.paths.foundation_python_root
                    / "site-packages"
                    / "hakoniwa_pdu_endpoint.py"
                ),
            },
            "errors": {},
        }

        errors = workspace.validate_snapshot(snapshot, self.paths)
        self.assertTrue(any("hakopy resolved outside" in error for error in errors))

    def test_doctor_warns_when_multiple_hakopy_extensions_are_visible(self) -> None:
        snapshot = {
            "executable": str(self.paths.foundation_python),
            "prefix": str(self.paths.foundation_python_root),
            "modules": {},
            "errors": {},
            "hakopy_artifacts": [
                str(self.paths.foundation_core_python / "hakopy.abi3.so"),
                str(self.paths.foundation_core_python / "hakopy.so"),
            ],
        }
        stderr = io.StringIO()
        with mock.patch.object(
            workspace, "runtime_snapshot", return_value=snapshot
        ), mock.patch.object(
            workspace, "validate_snapshot", return_value=[]
        ), redirect_stderr(stderr):
            result = workspace.doctor(self.paths)

        self.assertEqual(result, 0)
        self.assertIn("multiple hakopy extensions", stderr.getvalue())

    def test_interactive_shell_commands_disable_profiles(self) -> None:
        self.assertEqual(
            workspace._interactive_shell_command("/bin/bash"),
            ["/bin/bash", "--noprofile", "--norc", "-i"],
        )
        self.assertEqual(
            workspace._interactive_shell_command("/bin/zsh"),
            ["/bin/zsh", "-f", "-i"],
        )
        self.assertEqual(
            workspace._interactive_shell_command("pwsh.exe"),
            [
                "pwsh.exe",
                "-NoLogo",
                "-NoProfile",
                "-NoExit",
                "-Command",
                "function global:prompt { '(hako) PS ' + (Get-Location) + '> ' }",
            ],
        )
        self.assertEqual(
            workspace._interactive_shell_command("cmd.exe"),
            ["cmd.exe", "/d", "/k", "prompt (hako) $P$G"],
        )

    def test_windows_bootstrap_registers_foundation_dll_directory(self) -> None:
        self.paths.foundation_bin.mkdir(parents=True)
        calls: list[str] = []
        handles: list[object] = []

        def _add_directory(path: str) -> object:
            calls.append(path)
            handle = object()
            handles.append(handle)
            return handle

        registered = bootstrap.activate(
            {
                "HAKONIWA_WORKSPACE_ACTIVE": "1",
                "HAKONIWA_HOME": str(self.paths.install_prefix),
                "HAKO_PDU_ENDPOINT_RUNTIME_DIRS": str(self.paths.foundation_bin),
            },
            platform_name="win32",
            add_directory=_add_directory,
        )

        self.assertEqual(registered, [str(self.paths.foundation_bin.resolve())])
        self.assertEqual(calls, registered)
        self.assertEqual(len(handles), 1)

    def test_windows_bootstrap_is_inactive_outside_workspace(self) -> None:
        self.paths.foundation_bin.mkdir(parents=True)
        calls: list[str] = []

        registered = bootstrap.activate(
            {
                "HAKONIWA_HOME": str(self.paths.install_prefix),
                "HAKO_PDU_ENDPOINT_RUNTIME_DIRS": str(self.paths.foundation_bin),
            },
            platform_name="win32",
            add_directory=lambda path: calls.append(path),
        )

        self.assertEqual(registered, [])
        self.assertEqual(calls, [])

    def test_bootstrap_is_inactive_on_linux_and_macos(self) -> None:
        self.paths.foundation_bin.mkdir(parents=True)
        environment = {
            "HAKONIWA_WORKSPACE_ACTIVE": "1",
            "HAKONIWA_HOME": str(self.paths.install_prefix),
            "HAKO_PDU_ENDPOINT_RUNTIME_DIRS": str(self.paths.foundation_bin),
        }
        for platform_name in ("linux", "darwin"):
            with self.subTest(platform_name=platform_name):
                calls: list[str] = []
                registered = bootstrap.activate(
                    environment,
                    platform_name=platform_name,
                    add_directory=lambda path: calls.append(path),
                )
                self.assertEqual(registered, [])
                self.assertEqual(calls, [])

    @unittest.skipUnless(
        os.name == "nt" and hasattr(os, "add_dll_directory"),
        "native Windows DLL directories are required",
    )
    def test_windows_bootstrap_uses_native_add_dll_directory(self) -> None:
        self.paths.foundation_bin.mkdir(parents=True)
        previous_count = len(bootstrap._DLL_DIRECTORY_HANDLES)

        registered = bootstrap.activate(
            {
                "HAKONIWA_WORKSPACE_ACTIVE": "1",
                "HAKONIWA_HOME": str(self.paths.install_prefix),
                "HAKO_PDU_ENDPOINT_RUNTIME_DIRS": str(self.paths.foundation_bin),
            },
        )

        self.assertEqual(registered, [str(self.paths.foundation_bin.resolve())])
        handles = bootstrap._DLL_DIRECTORY_HANDLES[previous_count:]
        self.assertEqual(len(handles), 1)
        for handle in handles:
            handle.close()
        del bootstrap._DLL_DIRECTORY_HANDLES[previous_count:]

    @unittest.skipUnless(
        os.name == "nt" and (shutil.which("pwsh") or shutil.which("powershell.exe")),
        "PowerShell on Windows is required",
    )
    def test_powershell_activation_restores_previous_environment(self) -> None:
        workspace.prepare(self.paths)
        powershell = shutil.which("pwsh") or shutil.which("powershell.exe")
        activation = str(self.paths.activate_powershell).replace("'", "''")
        expected_runtime = str(self.paths.foundation_bin).replace("'", "''")
        script = f"""
$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = '/legacy/hakopy'
$env:PYTHONHOME = '/legacy/python'
$env:HAKO_PDU_ENDPOINT_RUNTIME_DIRS = '/legacy/runtime'
. '{activation}'
if (Test-Path Env:\\PYTHONPATH) {{ exit 11 }}
if (Test-Path Env:\\PYTHONHOME) {{ exit 12 }}
if ($env:HAKONIWA_WORKSPACE_ACTIVE -ne '1') {{ exit 13 }}
if ($env:HAKO_PDU_ENDPOINT_RUNTIME_DIRS -ne '{expected_runtime}') {{ exit 14 }}
Exit-HakoniwaWorkspace
if ($env:PYTHONPATH -ne '/legacy/hakopy') {{ exit 15 }}
if ($env:PYTHONHOME -ne '/legacy/python') {{ exit 16 }}
if ($env:HAKO_PDU_ENDPOINT_RUNTIME_DIRS -ne '/legacy/runtime') {{ exit 17 }}
if (Test-Path Env:\\HAKONIWA_WORKSPACE_ACTIVE) {{ exit 18 }}
"""
        env = dict(os.environ)
        env.pop("HAKONIWA_WORKSPACE_ACTIVE", None)
        result = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-Command", script],
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(
        os.name != "nt" and shutil.which("zsh"),
        "POSIX zsh is required",
    )
    def test_zsh_workspace_entry_does_not_load_polluting_zshrc(self) -> None:
        config_home = self.root / "zsh"
        config_home.mkdir()
        (config_home / ".zshrc").write_text(
            "export PYTHONPATH=/legacy/hakopy\n",
            encoding="utf-8",
        )
        env = workspace.build_environment(
            self.paths,
            {
                "PATH": os.environ.get("PATH", ""),
                "SHELL": shutil.which("zsh") or "zsh",
                "ZDOTDIR": str(config_home),
            },
        )
        command = [
            *workspace._interactive_shell_command(env["SHELL"]),
            "-c",
            "test -z \"${PYTHONPATH+x}\"",
        ]

        result = subprocess.run(
            command,
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_command_does_not_inherit_pythonpath(self) -> None:
        script = "import os, sys; sys.exit(0 if 'PYTHONPATH' not in os.environ else 9)"
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/legacy"}, clear=False):
            result = workspace.run_command(
                self.paths,
                [sys.executable, "-c", script],
            )
        self.assertEqual(result, 0)

    def test_run_command_defaults_to_business_pack_root(self) -> None:
        with mock.patch.object(workspace, "prepare"), \
                mock.patch.object(workspace, "reconcile_runtime"), \
                mock.patch.object(workspace, "build_environment", return_value={}), \
                mock.patch.object(workspace.subprocess, "run",
                                  return_value=mock.Mock(returncode=0)) as run:
            result = workspace.run_command(
                self.paths,
                ["--", "./bin/check", "--version"],
            )

        self.assertEqual(result, 0)
        self.assertEqual(
            run.call_args.args[0],
            ["./bin/check", "--version"],
        )
        self.assertEqual(run.call_args.kwargs["cwd"], self.paths.business_pack_root)

    def test_run_command_uses_requested_working_directory(self) -> None:
        command_root = Path(self.temporary.name) / "component repo"
        command_root.mkdir()
        parsed = workspace.create_parser().parse_args(
            ["run", "--cwd", str(command_root), "--", "python", "assets/check.py"]
        )
        with mock.patch.object(workspace, "prepare"), \
                mock.patch.object(workspace, "reconcile_runtime"), \
                mock.patch.object(workspace, "build_environment", return_value={}), \
                mock.patch.object(workspace.subprocess, "run",
                                  return_value=mock.Mock(returncode=0)) as run:
            result = workspace.run_command(
                self.paths,
                parsed.args,
                cwd=parsed.cwd,
            )

        self.assertEqual(result, 0)
        self.assertEqual(run.call_args.args[0], ["python", "assets/check.py"])
        self.assertEqual(run.call_args.kwargs["cwd"], command_root.resolve())

    @unittest.skipIf(os.name == "nt", "POSIX command path handling is required")
    def test_run_command_keeps_relative_executable_for_requested_cwd_on_posix(self) -> None:
        command_root = Path(self.temporary.name) / "component repo"
        command_root.mkdir()
        with mock.patch.object(workspace, "prepare"), \
                mock.patch.object(workspace, "reconcile_runtime"), \
                mock.patch.object(workspace, "build_environment", return_value={}), \
                mock.patch.object(workspace.subprocess, "run",
                                  return_value=mock.Mock(returncode=0)) as run:
            result = workspace.run_command(
                self.paths,
                ["--", "./bin/check", "--version"],
                cwd=command_root,
            )

        self.assertEqual(result, 0)
        self.assertEqual(
            run.call_args.args[0],
            ["./bin/check", "--version"],
        )
        self.assertEqual(run.call_args.kwargs["cwd"], command_root.resolve())

    @unittest.skipIf(os.name == "nt", "POSIX executable path resolution is required")
    def test_run_command_preserves_symlink_parent_resolution_on_posix(self) -> None:
        command_root = Path(self.temporary.name) / "component"
        release_tools = command_root / "release/tools"
        release_tools.mkdir(parents=True)
        (command_root / "current").symlink_to(Path("release/tools"), target_is_directory=True)
        expected = command_root / "release/check"
        expected.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        expected.chmod(0o755)
        wrong = command_root / "check"
        wrong.write_text("#!/bin/sh\nexit 19\n", encoding="utf-8")
        wrong.chmod(0o755)

        with mock.patch.object(workspace, "prepare"), \
                mock.patch.object(workspace, "reconcile_runtime"), \
                mock.patch.object(workspace, "build_environment", return_value=dict(os.environ)):
            result = workspace.run_command(
                self.paths,
                ["--", "./current/../check"],
                cwd=command_root,
            )

        self.assertEqual(result, 0)

    def test_run_command_rejects_missing_working_directory(self) -> None:
        missing = Path(self.temporary.name) / "missing component"
        with mock.patch.object(workspace, "prepare") as prepare:
            with self.assertRaisesRegex(
                workspace.WorkspaceError,
                "run working directory does not exist",
            ):
                workspace.run_command(
                    self.paths,
                    ["--", "python", "-V"],
                    cwd=missing,
                )

        prepare.assert_not_called()

    def test_run_cli_reports_missing_working_directory(self) -> None:
        missing = Path(self.temporary.name) / "missing component"
        stderr = io.StringIO()

        with redirect_stderr(stderr):
            result = workspace.main(
                [
                    "--root",
                    str(self.root),
                    "run",
                    "--cwd",
                    str(missing),
                    "--",
                    "python",
                    "-V",
                ]
            )

        self.assertEqual(result, 2)
        self.assertIn("run working directory does not exist", stderr.getvalue())


class WindowsBareCommandTest(unittest.TestCase):
    """#242: a bare command comes from the Workspace PATH, never from the caller's folder."""

    def _exe(self, folder: Path, name: str) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(b"MZ")
        return path

    def test_stray_python_in_the_caller_folder_does_not_win(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stray = self._exe(root / "caller", "python.exe")
            foundation = self._exe(root / "foundation" / "Scripts", "python.exe")
            previous = os.getcwd()
            os.chdir(stray.parent)
            try:
                found = workspace.resolve_bare_command("python", str(foundation.parent), ".COM;.EXE;.BAT;.CMD")
            finally:
                os.chdir(previous)
            self.assertEqual(Path(found), foundation)

    def test_a_command_only_on_the_workspace_path_resolves_with_pathext(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / "empty", root / "tools"
            first.mkdir()
            tool = self._exe(second, "hako-cmd.CMD")
            search = ";".join([str(first), "", str(second)])
            for name in ("hako-cmd", "hako-cmd.CMD"):
                with self.subTest(name=name):
                    found = workspace.resolve_bare_command(name, search, ".EXE;.CMD")
                    self.assertEqual(Path(found), tool)

    def test_explicit_paths_and_unknown_commands_are_left_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = self._exe(root / "bin", "python.exe")
            search = str(python.parent)
            for name in (str(python), "bin/python.exe", "bin\\python.exe", ".\\python.exe", "nope"):
                with self.subTest(name=name):
                    self.assertIsNone(workspace.resolve_bare_command(name, search, ".EXE"))

    def test_relative_windows_executable_is_resolved_from_requested_cwd(self):
        cwd = r"C:\component repo"

        for command in (r".\bin\check.exe", "./bin/check.exe"):
            with self.subTest(command=command):
                self.assertEqual(
                    workspace.resolve_run_command_path(
                        command,
                        cwd,
                        windows=True,
                    ),
                    r"C:\component repo\bin\check.exe",
                )

    def test_drive_less_rooted_windows_executable_takes_the_cwd_drive(self):
        cases = (
            (r"D:\component", r"\bin\check.exe", r"D:\bin\check.exe"),
            (r"D:\component", "/bin/check.exe", r"D:\bin\check.exe"),
            (r"\\server\share\component", r"\bin\check.exe", r"\\server\share\bin\check.exe"),
        )
        for cwd, command, expected in cases:
            with self.subTest(cwd=cwd, command=command):
                self.assertEqual(
                    workspace.resolve_run_command_path(command, cwd, windows=True),
                    expected,
                )

    def test_bare_and_absolute_windows_commands_are_unchanged(self):
        cwd = r"C:\component repo"

        for command in ("python", r"C:\tools\check.exe"):
            with self.subTest(command=command):
                self.assertEqual(
                    workspace.resolve_run_command_path(
                        command,
                        cwd,
                        windows=True,
                    ),
                    command,
                )

    def test_run_command_on_windows_uses_the_workspace_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            foundation = self._exe(root / "foundation", "python.exe")
            paths = workspace.resolve_workspace(root / "bp", root / "work")
            env = {"PATH": str(foundation.parent), "PATHEXT": ".EXE"}
            calls = []
            with mock.patch.object(workspace, "prepare"), \
                    mock.patch.object(workspace, "reconcile_runtime"), \
                    mock.patch.object(workspace, "build_environment", return_value=env), \
                    mock.patch.object(workspace.os, "name", "nt"), \
                    mock.patch.object(workspace.subprocess, "run",
                                      side_effect=lambda values, **_: calls.append(values) or mock.Mock(returncode=0)):
                self.assertEqual(workspace.run_command(paths, ["--", "python", "-V"]), 0)
            self.assertEqual(calls, [[str(foundation), "-V"]])

    def test_run_command_on_windows_resolves_requested_relative_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command_root = root / "component repo"
            command_root.mkdir()
            paths = workspace.resolve_workspace(root / "bp", root / "work")
            calls = []
            with mock.patch.object(workspace, "prepare"), \
                    mock.patch.object(workspace, "reconcile_runtime"), \
                    mock.patch.object(workspace, "build_environment", return_value={}), \
                    mock.patch.object(workspace.os, "name", "nt"), \
                    mock.patch.object(workspace.subprocess, "run",
                                      side_effect=lambda values, **_: calls.append(values) or mock.Mock(returncode=0)):
                self.assertEqual(
                    workspace.run_command(
                        paths,
                        ["--", r".\bin\check.exe", "--version"],
                        cwd=command_root,
                    ),
                    0,
                )

            self.assertEqual(
                calls,
                [[
                    workspace.resolve_run_command_path(
                        r".\bin\check.exe",
                        command_root.resolve(),
                        windows=True,
                    ),
                    "--version",
                ]],
            )


class LegacyWorkspaceSwitchTest(unittest.TestCase):
    def test_switch_removes_old_foundation_but_preserves_other_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            old = root / "old" / "foundation" / "install"
            other = root / "install-extra"
            for system in ("Linux", "Darwin"):
                for with_workdir in (False, True):
                    with self.subTest(system=system, with_workdir=with_workdir):
                        base = {
                            "HAKONIWA_HOME": str(old),
                            "PATH": os.pathsep.join(map(str, (old / "python/bin", old / "bin", other / "bin"))),
                            "LD_LIBRARY_PATH": os.pathsep.join(map(str, (old / "lib", other / "lib"))),
                            "DYLD_LIBRARY_PATH": os.pathsep.join(map(str, (old / "lib", other / "lib"))),
                            "PYTHONHOME": "stale",
                            "PYTHONPATH": "stale",
                        }
                        if with_workdir:
                            base["HAKONIWA_WORK_DIR"] = str(root / "old")
                        original = dict(base)
                        paths = workspace.resolve_workspace(root / "bp", root / "new")
                        with mock.patch.object(workspace.platform, "system", return_value=system):
                            env = workspace.build_environment(paths, base=base)
                        self.assertEqual(base, original)
                        self.assertNotIn("PYTHONHOME", env)
                        self.assertNotIn("PYTHONPATH", env)
                        self.assertEqual(env["VIRTUAL_ENV"], str(paths.foundation_python_root))
                        self.assertEqual(env["PATH"].split(os.pathsep), [
                            str(paths.foundation_python_bin), str(paths.foundation_bin), str(other / "bin")])
                        for variable in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
                            expected = [str(other / "lib")]
                            if variable == ("LD_LIBRARY_PATH" if system == "Linux" else "DYLD_LIBRARY_PATH"):
                                expected.insert(0, str(paths.foundation_lib))
                            self.assertEqual(env[variable].split(os.pathsep), expected)

    @unittest.skipUnless(os.name != "nt", "POSIX symlink fixture")
    def test_home_symlink_is_removed_without_workdir(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            old = root / "old"
            old.mkdir()
            alias = root / "alias"
            alias.symlink_to(old, target_is_directory=True)
            paths = workspace.resolve_workspace(root / "bp", root / "new")
            env = workspace.build_environment(paths, base={
                "HAKONIWA_HOME": str(alias),
                "PATH": str(old / "python/bin"),
            })
            self.assertNotIn(str(old / "python/bin"), env["PATH"].split(os.pathsep))

    def test_clean_environment_preserves_unrelated_paths(self):
        paths = workspace.resolve_workspace(Path("/tmp/bp"), Path("/tmp/new-work"))
        env = workspace.build_environment(paths, base={"PATH": "/usr/bin"})
        self.assertIn("/usr/bin", env["PATH"].split(os.pathsep))


# foundation_lib/runtime_upgrade.py: the runtime directory across a Core upgrade
# (hakoniwa-core-cpp#62: a legacy flock.bin stops every master start of the new Core).
import json  # noqa: E402

RUNTIME_UPGRADE = workspace.runtime_upgrade
NEW = {"hako_cmd": "1.1.0", "layout": "2"}
OLD = {"hako_cmd": "1.0.1", "layout": "2"}


class RuntimeUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.work = root / "work"
        self.mmap = self.work / "foundation/runtime/mmap"
        self.mmap.mkdir(parents=True)
        self.config = self.work / "foundation/config/cpp_core_config.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text(json.dumps({"core_mmap_path": str(self.mmap)}), encoding="utf-8")
        self.hako_cmd = root / "hako-cmd"
        self.hako_cmd.write_text("", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def files(self, legacy=True):
        for name in ("mmap-0xff.bin", "mmap-0x100.bin", "pdu_init.lock", "pro_init.lock"):
            (self.mmap / name).write_bytes(b"x")
        (self.mmap / "flock.bin").write_bytes(b"\0" * (4096 if legacy else 64))
        (self.mmap / "notes.txt").write_text("keep", encoding="utf-8")

    def run_check(self, core, report=None):
        with mock.patch.object(RUNTIME_UPGRADE, "installed_core", return_value=core):
            check = RUNTIME_UPGRADE.inspect(self.config, self.hako_cmd, self.work)
        return check, RUNTIME_UPGRADE.reconcile(check, report=report or (lambda text: None))

    def session(self, state="RUNNING", pid=None):
        path = self.work / "recipes/urban-car-rc/runtime/launcher-session.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"state": state, "pid": pid or os.getpid()}), encoding="utf-8")

    def test_legacy_files_after_the_upgrade_are_moved_aside_and_the_directory_stamped(self):
        self.files(legacy=True)
        check, outcome = self.run_check(NEW)
        self.assertEqual(outcome, "moved")
        self.assertEqual(sorted(p.name for p in self.mmap.iterdir()), [".hakoniwa-runtime.json", "notes.txt"])
        backups = list(self.mmap.parent.glob("mmap-upgrade-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(len(list(backups[0].iterdir())), 5)  # kept as evidence
        self.assertEqual(json.loads((self.mmap / ".hakoniwa-runtime.json").read_text())["hako_cmd"], "1.1.0")

    def test_a_running_session_keeps_the_files_and_warns(self):
        self.files(legacy=True)
        self.session("RUNNING")
        messages = []
        _check, outcome = self.run_check(NEW, report=messages.append)
        self.assertEqual(outcome, "in-use")
        self.assertTrue((self.mmap / "flock.bin").is_file())
        self.assertIn("Stop it", messages[0])

    def test_a_finished_session_does_not_hold_the_upgrade(self):
        self.files(legacy=True)
        self.session("TERMINATED")
        self.assertEqual(self.run_check(NEW)[1], "moved")

    def test_files_of_the_installed_core_are_stamped_not_moved(self):
        self.files(legacy=True)          # the old Core itself: its own 4096-byte flock.bin
        self.assertEqual(self.run_check(OLD)[1], "stamped")
        self.assertEqual(self.run_check(OLD)[1], "ok")
        self.assertTrue((self.mmap / "flock.bin").is_file())

    def test_a_core_change_after_the_stamp_moves_the_files(self):
        self.files(legacy=False)
        self.run_check(NEW)
        self.assertEqual(self.run_check({"hako_cmd": "1.2.0", "layout": "3"})[1], "moved")

    def test_no_foundation_core_yet_is_skipped(self):
        self.files(legacy=True)
        self.assertEqual(self.run_check(None)[1], "skipped")
        self.assertTrue((self.mmap / "flock.bin").is_file())

    def test_only_the_newest_backups_are_kept(self):
        for i in range(5):
            (self.mmap.parent / f"mmap-upgrade-2026010{i}-000000").mkdir()
        self.files(legacy=True)
        self.run_check(NEW)
        self.assertEqual(len(list(self.mmap.parent.glob("mmap-upgrade-*"))), RUNTIME_UPGRADE.BACKUPS_KEPT)

    def test_hako_cmd_version_is_read(self):
        output = "hako-cmd version 1.1.0\nHAKO_SHM_MAGIC=0x48414b4f\nHAKO_SHM_LAYOUT_VERSION=2\n"
        with mock.patch.object(RUNTIME_UPGRADE.subprocess, "run",
                               return_value=mock.Mock(stdout=output, returncode=0)):
            self.assertEqual(RUNTIME_UPGRADE.installed_core(self.hako_cmd), {"hako_cmd": "1.1.0", "layout": "2"})


if __name__ == "__main__":
    unittest.main()
