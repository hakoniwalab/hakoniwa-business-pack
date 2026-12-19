"""One consumer group with a single, directly owned Recipe. Preview by default."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

RECIPE = Path("recipes/robot.yaml")
TRACK = {"hakoniwa-core-pro": "main", "hakoniwa-pdu-endpoint": "main"}
HOLDS = {"hakoniwa-pdu-endpoint": "waiting for compatibility tests"}


def inspect_pins(tracks):
    args = [sys.executable, "-I", ".business-pack/tools/recipe.py", "outdated",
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


def propose(rows, original):
    updated = original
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
        if old == new:
            continue
        # Only support unique, unquoted, single-line revision values.
        pattern = rb"(?m)^([ ]+revision: +)" + old.encode() + rb"(?=[ ]*\r?$)"
        if original.lower().count(old.encode()) != 1 or updated.lower().count(old.encode()) != 1:
            sys.exit(f"Ambiguous pin for {name}")
        updated, count = re.subn(pattern, lambda m: m[1] + new.encode(), updated)
        if count != 1:
            sys.exit(f"Unsupported pin syntax for {name}")
    return updated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    options = parser.parse_args()
    tracks = {k: v for k, v in TRACK.items() if k not in HOLDS}
    if RECIPE.resolve() != RECIPE.absolute():
        sys.exit("Refusing redirected Recipe")
    before = RECIPE.read_bytes()
    after = propose(inspect_pins(tracks), before)
    if options.write and before != after:
        if RECIPE.read_bytes() != before:
            sys.exit("Recipe changed during planning")
        RECIPE.write_bytes(after)
