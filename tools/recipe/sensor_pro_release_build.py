#!/usr/bin/env python3
"""Operate the Hakoniwa Sensor PRO release-build Recipe (recipes/examples/sensor-pro-release-build.yaml).

    python tools/recipe/sensor_pro_release_build.py configure   # Foundation, pinned sources, MuJoCo (hako.py configure)
    python tools/recipe/sensor_pro_release_build.py doctor
    python tools/recipe/sensor_pro_release_build.py build       # the binary set (hako.py build)
    python tools/recipe/sensor_pro_release_build.py install     # into the Recipe install prefix, receipt (hako.py install)
    python tools/recipe/sensor_pro_release_build.py test        # the release tests on it; records them in the sensor-pro checkout
    python tools/recipe/sensor_pro_release_build.py smoke       # the installed plugin and implementation library load
    python tools/recipe/sensor_pro_release_build.py package     # the release archive and its .sha256

configure, build and install are the Business Pack Recipe flow (tools/recipe.py), which calls the
component's tools/hako.py. test, smoke and package call the same tools/hako.py with the Recipe's
build tree and install prefix. For maintainers: the implementation is a private repository.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from workdir import foundation_install, recipe_root  # noqa: E402
RECIPE_ID = "sensor-pro-release-build"
RECIPE = ROOT / "recipes/examples" / f"{RECIPE_ID}.yaml"
WORK = recipe_root(ROOT, RECIPE_ID)
BUILD = WORK / "build/hakoniwa-sensor-pro"
INSTALL = WORK / "install"
FOUNDATION = foundation_install(ROOT)
VERSION = "1.2.0"


class RecipeError(RuntimeError):
    pass


def enter_workspace_if_needed() -> int | None:
    """Re-run this command through the managed non-interactive Workspace."""
    if os.environ.get("HAKONIWA_WORKSPACE_ACTIVE") == "1":
        return None
    command = [sys.executable, str(ROOT / "tools/workspace.py"), "run", "--",
               sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]]
    return run(command)


def run(command: list, *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> int:
    print(">", subprocess.list2cmdline([str(c) for c in command]), flush=True)
    return subprocess.run([str(c) for c in command], cwd=cwd, env=env, check=False).returncode


def sensor_pro() -> Path:
    root = Path(os.environ.get("HAKONIWA_SENSOR_PRO_ROOT", ROOT.parent / "hakoniwa-sensor-pro")).resolve()
    if not (root / "tools/hako.py").is_file():
        raise RecipeError(f"hakoniwa-sensor-pro is missing at {root}; run configure first")
    return root


def hako(operation: str, *extra: str) -> int:
    """The component's tools/hako.py with this Recipe's build tree, install prefix and Foundation."""
    env = os.environ.copy()
    env.update({"HAKONIWA_RECIPE_ID": RECIPE_ID, "HAKONIWA_RECIPE_INSTALL": str(INSTALL),
                "HAKONIWA_FOUNDATION_INSTALL": str(FOUNDATION)})
    return run([sys.executable, "tools/hako.py", operation, "--build-dir", BUILD, "--install-dir", INSTALL, *extra],
               cwd=sensor_pro(), env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description="Operate the Hakoniwa Sensor PRO release-build Recipe")
    parser.add_argument("command", choices=("configure", "doctor", "build", "install", "test", "smoke", "package"))
    parser.add_argument("--exclude", help="test: ctest -E regular expression of tests not to run (recorded)")
    args = parser.parse_args()
    if args.command in ("configure", "doctor", "build", "install"):
        return run([sys.executable, ROOT / "tools/recipe.py", args.command, "--recipe", RECIPE])
    if args.command == "test":
        return hako("test", "--update-repository", *(["--exclude", args.exclude] if args.exclude else []))
    if args.command == "smoke":
        return hako("smoke")
    return hako("package", "--version", VERSION)


if __name__ == "__main__":
    try:
        workspace_rc = enter_workspace_if_needed()
        if workspace_rc is not None:
            raise SystemExit(workspace_rc)
        raise SystemExit(main())
    except RecipeError as exc:
        print(f"[NG] {exc}", file=sys.stderr)
        raise SystemExit(1)
