#!/usr/bin/env python3
"""Tests for check_athrill_stm32_pins.py (no network)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_athrill_stm32_pins as pins  # noqa: E402

SHA = "d14c5dcde04f8275fff5cdaa217596d26bd54093"
A = "a" * 40
B = "b" * 40
VERSIONS = f"""# comment
athrill-target-stm32 v0.5.0
athrill {A}
athrill-arm-common {B}
athrill-device {A}
sljit {B}
"""


def recipe(athrill_rev: str = A) -> str:
    parts = []
    for name, owner, rev in (("athrill", "toppers", athrill_rev), ("athrill-arm-common", "hakoniwalab", B),
                             ("athrill-device", "hakoniwalab", A), ("sljit", "zherczeg", B)):
        parts.append(f"    source:\n      type: git\n      url: https://github.com/{owner}/{name}.git\n"
                     f"      revision: {rev}\n")
        parts.append(f"  - repository: {owner}/{name}\n    path: x\n    revision: {rev}\n")
    return "".join(parts)


class CheckPinsTests(unittest.TestCase):
    def test_matching_pins_pass(self):
        self.assertEqual(pins.check(SHA, pins.parse_versions(VERSIONS), recipe()), [])

    def test_mismatch_is_reported_in_both_sections(self):
        errors = pins.check(SHA, pins.parse_versions(VERSIONS), recipe(athrill_rev=B))
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("athrill:" in e for e in errors))

    def test_catalog_revision_must_be_full_sha(self):
        errors = pins.check("main", pins.parse_versions(VERSIONS), recipe())
        self.assertIn("full commit SHA", errors[0])

    def test_missing_sibling_in_recipe(self):
        text = recipe().replace("sljit", "other")
        self.assertIn("Recipe does not pin sljit", pins.check(SHA, pins.parse_versions(VERSIONS), text))

    def test_current_repository_files_parse(self):
        text = pins.RECIPE.read_text(encoding="utf-8")
        found = {name for _, name, _ in pins.recipe_pins(text)}
        self.assertEqual(found, set(pins.SIBLINGS))


if __name__ == "__main__":
    unittest.main()
