"""Recipe helpers place their files under the selected Workspace work directory."""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def load(name: str):
    """Import a helper afresh so module-level paths follow the current environment."""
    spec = importlib.util.spec_from_file_location(f"_workdir_{name}", HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def paths(work: Path) -> dict[str, Path]:
    pixhawk = load("athrill_pixhawk")
    profile = pixhawk.PROFILES["px4-hakoniwa"]
    build = load("sensor_pro_release_build")
    tests = load("sensor_pro_release_tests")
    return {
        "pixhawk workspace": (pixhawk.workspace(profile), work / "recipes" / profile["recipe_id"]),
        "studio work": (load("athrill_studio_px4").WORK, work / "recipes/athrill-studio-px4-motor-fault"),
        "sensor build work": (build.WORK, work / "recipes" / build.RECIPE_ID),
        "sensor build foundation": (build.FOUNDATION, work / "foundation/install"),
        "sensor tests work": (tests.WORK, work / "recipes" / tests.RECIPE_ID),
        "sensor tests foundation": (tests.FOUNDATION, work / "foundation/install"),
    }


class RecipeHelperWorkDirTest(unittest.TestCase):
    def test_default_work_directory_is_unchanged(self) -> None:
        environ = {k: v for k, v in os.environ.items() if k != "HAKONIWA_WORK_DIR"}
        with mock.patch.dict(os.environ, environ, clear=True):
            for label, (actual, expected) in paths((ROOT / "work").resolve()).items():
                with self.subTest(label):
                    self.assertEqual(actual, expected)

    def test_selected_work_directory_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve() / "selected work"
            with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(work)}):
                for label, (actual, expected) in paths(work).items():
                    with self.subTest(label):
                        self.assertEqual(actual, expected)

    def test_pixhawk_firmware_input_follows_work_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            firmware = work / "inputs/px4-v1.17.0/px4_fmu-v5_default.elf"
            firmware.parent.mkdir(parents=True)
            firmware.write_bytes(b"pinned firmware")
            pixhawk = load("athrill_pixhawk")
            profile = dict(pixhawk.PROFILES["px4-hakoniwa"], firmware_sha256=pixhawk.sha256(firmware))
            with mock.patch.dict(os.environ, {"HAKONIWA_WORK_DIR": str(work)}), \
                 mock.patch.object(pixhawk.urllib.request, "urlopen", side_effect=AssertionError("download")):
                self.assertEqual(pixhawk._fetch_firmware(profile), firmware)


if __name__ == "__main__":
    unittest.main()
