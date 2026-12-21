from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import propose


class ProposalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "robot.yaml"
        self.source = ("id: robot\r\nfoundation_requirements:\r\n"
                       "  hakoniwa-core-pro:\r\n    source:\r\n      revision: " + "a"*40 +
                       " # core\r\n  hakoniwa-pdu-endpoint: {source: {revision: '" + "c"*40 +
                       "'}}\r\n").encode()
        self.path.write_bytes(self.source)
        self.rows = [dict(kind="foundation", component=name, ref="refs/heads/main",
                          status="update_available", pin_file=str(self.path),
                          current_sha=old*40, candidate_sha=new*40)
                     for name, old, new in (("hakoniwa-core-pro", "a", "b"),
                                            ("hakoniwa-pdu-endpoint", "c", "d"))]
        tool = Path(__file__).resolve().parents[2] / "tools/recipe.py"
        for context in (patch.object(propose, "RECIPE", self.path),
                        patch.object(propose, "TOOL", str(tool)),
                        patch.object(propose, "inspect_pins", return_value=self.rows)):
            context.start()
            self.addCleanup(context.stop)

    def test_preview_and_hold(self):
        propose.propose()
        self.assertEqual(self.path.read_bytes(), self.source)
        propose.propose(write=True)
        self.assertEqual(self.path.read_bytes(), self.source.replace(b"a"*40, b"b"*40))

    @patch.dict(propose.HOLDS, clear=True)
    def test_two_pins(self):
        propose.propose(write=True)
        self.assertEqual(self.path.read_bytes(),
                         self.source.replace(b"a"*40, b"b"*40).replace(b"c"*40, b"d"*40))

    @patch.dict(propose.HOLDS, clear=True)
    def test_second_pin_failure_discards_first_edit(self):
        self.rows[1]["current_sha"] = "e"*40
        with self.assertRaises(subprocess.CalledProcessError):
            propose.propose(write=True)
        self.assertEqual(self.path.read_bytes(), self.source)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_integer_candidate(self):
        self.rows[0]["candidate_sha"] = "1"*40
        with self.assertRaises(subprocess.CalledProcessError):
            propose.propose(write=True)
        self.assertEqual(self.path.read_bytes(), self.source)

    def test_case_insensitive_ambiguity(self):
        data = self.source.replace(b"a"*40, b"A"*40) + b"other:\n  revision: " + b"a"*40
        self.path.write_bytes(data)
        with self.assertRaises(subprocess.CalledProcessError):
            propose.propose(write=True)
        self.assertEqual(self.path.read_bytes(), data)

    def test_reject_unresolved_or_external_pins(self):
        for changes in (dict(status="missing_ref"), dict(pin_file="other.yaml"),
                        dict(candidate_sha="main"), dict(ref="refs/heads/dev")):
            with self.assertRaises(SystemExit):
                list(propose.changes([dict(self.rows[0], **changes)]))

    def test_noop(self):
        self.rows[0].update(status="unchanged", candidate_sha="a"*40)
        with patch.object(propose.subprocess, "run") as run:
            propose.propose(write=True)
            run.assert_not_called()
