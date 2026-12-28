"""The Foundation Python must start even when it is created through a link."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

from foundation_lib import runtime  # noqa: E402


BASE_PYTHON = Path(getattr(sys, "_base_executable", sys.executable))


@unittest.skipIf(sys.platform == "win32", "Windows needs a privilege to make links")
class FoundationPythonLinkTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.link = self.root / "python3"
        self.link.symlink_to(BASE_PYTHON.resolve())

    def test_a_python_that_is_not_a_link_is_used_without_a_trial(self) -> None:
        real = BASE_PYTHON.resolve()
        with mock.patch.object(runtime.subprocess, "run") as run:
            self.assertEqual(runtime.python_for_venv(real), real)
        run.assert_not_called()

    def test_a_link_that_works_is_kept(self) -> None:
        with (
            mock.patch.object(
                runtime.subprocess, "run",
                return_value=subprocess.CompletedProcess([], 0),
            ),
            mock.patch.object(runtime, "probe_python", return_value={}),
        ):
            self.assertEqual(runtime.python_for_venv(self.link), self.link)

    def test_a_link_whose_venv_cannot_start_is_replaced_by_its_target(self) -> None:
        with (
            mock.patch.object(
                runtime.subprocess, "run",
                return_value=subprocess.CompletedProcess([], 0),
            ),
            mock.patch.object(
                runtime, "probe_python", side_effect=runtime.FoundationError("encodings")
            ),
        ):
            self.assertEqual(runtime.python_for_venv(self.link), self.link.resolve())

    def test_foundation_python_created_through_a_link_starts(self) -> None:
        paths = SimpleNamespace(foundation_python=self.root / "foundation-python")
        with mock.patch.object(runtime.sys, "executable", str(self.link)):
            executable, selected = runtime.ensure_foundation_python(paths, Path("r.yaml"))
        self.assertTrue(executable.is_file())
        self.assertEqual(selected["major"], 3)

    def test_a_foundation_python_that_cannot_start_says_to_move_it_aside(self) -> None:
        python_root = self.root / "foundation-python"
        broken = python_root / "bin" / "python"
        broken.parent.mkdir(parents=True)
        broken.write_text("#!/bin/sh\necho encodings >&2\nexit 1\n", encoding="utf-8")
        broken.chmod(0o755)
        paths = SimpleNamespace(foundation_python=python_root)
        with self.assertRaises(runtime.FoundationError) as raised:
            runtime.ensure_foundation_python(paths, Path("r.yaml"))
        self.assertIn(f"move {python_root} aside", str(raised.exception))
        self.assertNotIn("Re-run with", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
