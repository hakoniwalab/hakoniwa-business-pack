#!/usr/bin/env python3
"""Check the athrill-stm32-build Recipe pins against athrill-target-stm32 versions.txt.

The Foundation Catalog pins athrill-target-stm32 to one commit. That commit's
versions.txt names the athrill, athrill-arm-common, athrill-device and sljit
commits it is built and released with. The Recipe pins the same four sibling
repositories itself, so the two must agree:

    python recipes/tools/check_athrill_stm32_pins.py
    python recipes/tools/check_athrill_stm32_pins.py --versions-file ../athrill-target-stm32/versions.txt

Without --versions-file, versions.txt is read from GitHub at the Catalog commit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "catalog" / "foundation-components.json"
RECIPE = ROOT / "recipes" / "examples" / "athrill-stm32-build.yaml"
COMPONENT = "athrill-target-stm32"
SIBLINGS = ("athrill", "athrill-arm-common", "athrill-device", "sljit")
FULL_SHA = re.compile(r"[0-9a-f]{40}")
RAW_URL = "https://raw.githubusercontent.com/hakoniwalab/athrill-target-stm32/{rev}/versions.txt"

# "url: https://github.com/<owner>/<name>.git" followed by "revision: <sha>"
LOCAL_PIN = re.compile(r"url:\s*https://github\.com/[^/\s]+/([^/\s]+?)\.git\s*\n\s*revision:\s*(\S+)")
# source_artifacts: "repository: <owner>/<name>", "path: ...", "revision: <sha>"
ARTIFACT_PIN = re.compile(r"repository:\s*[^/\s]+/(\S+)\s*\n\s*path:.*\n\s*revision:\s*(\S+)")


def parse_versions(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) >= 2:
            result[fields[0]] = fields[1]
    return result


def recipe_pins(text: str) -> list[tuple[str, str, str]]:
    """(section, repository name, revision) for every sibling pin in the Recipe."""
    pins = [("recipe_local_requirements", name, rev) for name, rev in LOCAL_PIN.findall(text)]
    pins += [("source_artifacts", name, rev) for name, rev in ARTIFACT_PIN.findall(text)]
    return [pin for pin in pins if pin[1] in SIBLINGS]


def check(catalog_revision: str | None, versions: dict[str, str], recipe_text: str) -> list[str]:
    errors = []
    if not catalog_revision or not FULL_SHA.fullmatch(catalog_revision):
        errors.append(f"Catalog {COMPONENT} revision must be a full commit SHA, got {catalog_revision!r}")
    pins = recipe_pins(recipe_text)
    for name in SIBLINGS:
        expected = versions.get(name)
        if expected is None:
            errors.append(f"versions.txt has no {name} line")
            continue
        found = [pin for pin in pins if pin[1] == name]
        if not found:
            errors.append(f"Recipe does not pin {name}")
        for section, _, rev in found:
            if rev != expected:
                errors.append(f"{section} {name}: Recipe {rev}, versions.txt {expected}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--versions-file", type=Path, help="read versions.txt from this file instead of GitHub")
    args = parser.parse_args()

    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    revision = catalog["components"][COMPONENT].get("revision")
    if args.versions_file:
        versions_text = args.versions_file.read_text(encoding="utf-8")
    elif revision and FULL_SHA.fullmatch(revision):
        with urllib.request.urlopen(RAW_URL.format(rev=revision), timeout=30) as response:
            versions_text = response.read().decode("utf-8")
    else:
        versions_text = ""
    errors = check(revision, parse_versions(versions_text), RECIPE.read_text(encoding="utf-8"))
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        print("Align the Recipe pins with versions.txt of the Catalog commit (or move both together).", file=sys.stderr)
        return 1
    print(f"OK: athrill-stm32-build pins match {COMPONENT} {revision} versions.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
