"""One consumer group with a single, directly owned Recipe. Preview by default."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import shutil
import tempfile

TOOL = ".business-pack/tools/recipe.py"

RECIPE = Path("recipes/robot.yaml")
TRACK = {"hakoniwa-core-pro": "main", "hakoniwa-pdu-endpoint": "main"}
HOLDS = {"hakoniwa-pdu-endpoint": "waiting for compatibility tests"}


def inspect_pins(tracks):
    args = [sys.executable, "-I", TOOL, "outdated",
            "--recipe", str(RECIPE)]
    for name, branch in tracks.items():
        args.extend(["--track", f"foundation/{name}={branch}"])
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        sys.exit(result.stderr or result.stdout or "Recipe lookup failed")
    report = json.loads(result.stdout)
    if report["schema_version"] != 1:
        sys.exit("Unsupported outdated schema")
    return report["pins"]


def changes(rows):
    for name, branch in TRACK.items():
        if name in HOLDS:
            print(name, "held", HOLDS[name])
            continue
        row, = [p for p in rows if p["kind"] == "foundation" and p["component"] == name]
        old, new = row["current_sha"], row["candidate_sha"]
        if (Path(row["pin_file"]).resolve() != RECIPE.resolve()
                or row["ref"] != f"refs/heads/{branch}"
                or row["status"] not in ("unchanged", "update_available")
                or not all(re.fullmatch("[0-9a-f]{40}", sha or "") for sha in (old, new))
                or any(p["kind"] == "catalog" and p["component"] == name for p in rows)):
            sys.exit(f"Check the source and pin ownership for {name}")
        print(name, row["status"], old, new)
        if old != new:
            yield name, old, new


def propose(write=False):
    if (RECIPE.resolve() != RECIPE.absolute() or not RECIPE.is_file()
            or RECIPE.stat().st_nlink != 1):
        sys.exit("Expected a regular, unlinked Recipe")
    before = RECIPE.read_bytes()
    tracks = {k: v for k, v in TRACK.items() if k not in HOLDS}
    edits = list(changes(inspect_pins(tracks)))
    if not edits:
        return

    # Preserve the filename for Recipe ID validation. Even preview checks
    # the whole batch, including interactions between successive edits.
    with tempfile.TemporaryDirectory(dir=RECIPE.parent if write else None) as tmp:
        staged = Path(tmp) / RECIPE.name
        staged.write_bytes(before)
        for name, old, new in edits:
            subprocess.run([sys.executable, "-I", TOOL, "update-revision",
                            "--recipe", str(staged), "--foundation", name, old, new,
                            "--write"], check=True)
        if write:
            shutil.copymode(RECIPE, staged)
            if RECIPE.resolve() != RECIPE.absolute() or RECIPE.read_bytes() != before:
                sys.exit("Recipe changed during planning")
            staged.replace(RECIPE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    propose(parser.parse_args().write)
