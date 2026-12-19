import unittest

import propose


class ProposalTest(unittest.TestCase):
    def setUp(self):
        self.row = dict(kind="foundation", component="hakoniwa-core-pro",
                        ref="refs/heads/main", status="update_available",
                        pin_file=str(propose.RECIPE.absolute()),
                        current_sha="a" * 40, candidate_sha="b" * 40)
        self.content = b"  revision: " + b"a" * 40 + b"\r\n"

    def test_update_preserves_crlf_and_skips_hold(self):
        self.assertEqual(propose.propose([self.row], self.content),
                         self.content.replace(b"a" * 40, b"b" * 40))

    def test_reject_ambiguous_or_stale_input(self):
        for data in (self.content * 2, b"  revision: main\n"):
            with self.assertRaises(SystemExit):
                propose.propose([self.row], data)

    def test_uppercase_foundation_and_lowercase_local_pin_are_ambiguous(self):
        source = (b"foundation_requirements:\n  hakoniwa-core-pro:\n    source:\n"
                  b"      revision: " + b"A" * 40 + b"\n"
                  b"recipe_local_requirements:\n  model:\n    source:\n"
                  b"      revision: " + b"a" * 40 + b"\n")
        with self.assertRaisesRegex(SystemExit, "Ambiguous pin"):
            propose.propose([self.row], source)

    def test_reject_unresolved_and_external_pins(self):
        for changes in (dict(status="missing_ref"), dict(pin_file="other.yaml"),
                        dict(candidate_sha="main"), dict(ref="refs/heads/dev")):
            with self.assertRaises(SystemExit):
                propose.propose([dict(self.row, **changes)], self.content)

    def test_noop(self):
        row = dict(self.row, status="unchanged", candidate_sha="a" * 40)
        self.assertEqual(propose.propose([row], self.content), self.content)
