import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

import foundation  # noqa: E402


class FoundationTimingTest(unittest.TestCase):
    def test_disabled_by_default(self):
        with mock.patch.dict(os.environ, {"HAKO_FOUNDATION_TIMING_REPORT": ""}), \
                mock.patch.object(subprocess, "run") as run, \
                mock.patch.object(foundation.time, "monotonic") as clock:
            result = foundation._run_component_command("core", "build", ["cmd"], Path("."))
            self.assertIs(result, run.return_value)
            clock.assert_not_called()

    def test_report_appends_elapsed_time_even_on_failure(self):
        with tempfile.TemporaryDirectory() as root:
            report = Path(root) / "summary.md"
            with mock.patch.dict(os.environ, {"HAKO_FOUNDATION_TIMING_REPORT": str(report)}), \
                    mock.patch.object(foundation.time, "monotonic", side_effect=[1, 2.25, 3, 4]), \
                    mock.patch.object(subprocess, "run", side_effect=[
                        subprocess.CompletedProcess(["cmd"], 7), FileNotFoundError("missing")
                    ]):
                result = foundation._run_component_command("core", "build", ["cmd"], Path(root))
                self.assertEqual(result.returncode, 7)
                with self.assertRaises(FileNotFoundError):
                    foundation._run_component_command("pdu", "install", ["cmd"], Path(root))
            self.assertEqual(report.read_text(encoding="utf-8").splitlines(), [
                "| core | build | 1.25 | 7 |", "| pdu | install | 1.00 | error |"
            ])

    def test_report_failure_preserves_command_status(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.dict(os.environ, {"HAKO_FOUNDATION_TIMING_REPORT": root}), \
                mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            result = foundation._run_component_command("core", "doctor", ["cmd"], Path(root))
            self.assertEqual(result.returncode, 0)
