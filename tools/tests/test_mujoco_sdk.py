"""tools/mujoco_sdk.py: the shared MuJoCo of a Workspace and the Python package change."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

import mujoco_sdk  # noqa: E402

# tools/recipe.py, not the folder tools/recipe/ of the same name.
SPEC = importlib.util.spec_from_file_location("recipe_tool", Path(mujoco_sdk.__file__).with_name("recipe.py"))
recipe = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = recipe
SPEC.loader.exec_module(recipe)

LINUX = ("include/mujoco/mujoco.h", "include/SDL2/SDL.h", "lib/libmujoco.so.9.0.0", "lib/libmujoco_filament.so",
         "lib/libother.a", "bin/assets/pbr.filamat", "bin/simulate", "model/mug/mug.obj", "wasm/a.wasm", "LICENSE")
WINDOWS = ("include\\mujoco\\mujoco.h", "lib\\mujoco.lib", "lib\\mujoco_filament.lib", "bin\\mujoco.dll",
           "bin\\mujoco_filament.dll", "bin\\mujoco_studio.exe", "bin\\assets\\pbr.filamat", "LICENSE")


def files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()} - {mujoco_sdk.RECEIPT}


class InstallTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.linux = self.root / "linux.tar.gz"
        with tarfile.open(self.linux, "w:gz") as stream:
            for name in LINUX:
                info = tarfile.TarInfo("mujoco-9.0.0/" + name)
                info.size = 1
                stream.addfile(info, io.BytesIO(b"x"))
        self.windows = self.root / "windows.zip"
        with zipfile.ZipFile(self.windows, "w") as stream:
            for name in WINDOWS:
                stream.writestr(name, "x")
        releases = self.root / "releases.json"
        releases.write_text(json.dumps({
            "source": self.root.as_uri() + "/{file}",
            "releases": {"9.0.0": {
                "linux-x86_64": {"file": "linux.tar.gz", "sha256": mujoco_sdk._sha256(self.linux)},
                "windows-x86_64": {"file": "windows.zip", "sha256": mujoco_sdk._sha256(self.windows)},
                "linux-aarch64": {"file": "linux.tar.gz", "sha256": "0" * 64}}}}), encoding="utf-8")
        patch = mock.patch.object(mujoco_sdk, "RELEASES", releases)
        patch.start()
        self.addCleanup(patch.stop)
        self.work = self.root / "work"

    def test_physics_has_no_camera_or_unused_files(self):
        sdk = mujoco_sdk.install("9.0.0", self.work, host="linux-x86_64")
        self.assertEqual(sdk, self.work / "foundation/mujoco/mujoco-9.0.0")
        self.assertEqual(files(sdk), {"include/mujoco/mujoco.h", "lib/libmujoco.so.9.0.0", "LICENSE"})
        self.assertEqual(mujoco_sdk.installed_purposes(sdk), ("physics",))

    def test_camera_is_added_to_a_physics_copy_without_a_second_download(self):
        mujoco_sdk.install("9.0.0", self.work, host="windows-x86_64")
        with mock.patch.object(mujoco_sdk.urllib.request, "urlopen", side_effect=AssertionError("downloaded again")):
            sdk = mujoco_sdk.install("9.0.0", self.work, ("camera",), host="windows-x86_64")
            self.assertEqual(files(sdk), {
                "include/mujoco/mujoco.h", "lib/mujoco.lib", "lib/mujoco_filament.lib", "bin/mujoco.dll",
                "bin/mujoco_filament.dll", "bin/assets/pbr.filamat", "LICENSE"})
            # Asking for less keeps what is there.
            mujoco_sdk.install("9.0.0", self.work, host="windows-x86_64")
        self.assertEqual(mujoco_sdk.installed_purposes(sdk), ("physics", "camera"))

    def test_an_archive_with_another_checksum_is_refused_and_leaves_nothing(self):
        with self.assertRaisesRegex(mujoco_sdk.MujocoSdkError, "SHA-256"):
            mujoco_sdk.install("9.0.0", self.work, host="linux-aarch64")
        self.assertEqual(files(self.work), set())

    def test_unknown_version_and_platform_are_named(self):
        with self.assertRaisesRegex(mujoco_sdk.MujocoSdkError, "8.0.0 is not in"):
            mujoco_sdk.install("8.0.0", self.work, host="linux-x86_64")
        with self.assertRaisesRegex(mujoco_sdk.MujocoSdkError, "no release for macos-x86_64"):
            mujoco_sdk.install("9.0.0", self.work, host="macos-x86_64")


class ReleaseTableTest(unittest.TestCase):
    def test_macos_archive_name_changed_with_4_2_0(self):
        self.assertEqual(mujoco_sdk.release_archive("3.16.0", "macos-arm64")[0], "mujoco-3.16.0-macos-universal2.dmg")
        self.assertEqual(mujoco_sdk.release_archive("4.2.0", "macos-arm64")[0], "mujoco-4.2.0-macos-arm64.dmg")

    def test_host_names(self):
        for system, machine, expected in (("Darwin", "arm64", "macos-arm64"), ("Linux", "aarch64", "linux-aarch64"),
                                          ("Windows", "AMD64", "windows-x86_64")):
            self.assertEqual(mujoco_sdk.host_platform(system, machine), expected)


class PythonPackageTest(unittest.TestCase):
    def remove(self, requirement: str, installed: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "requirements.txt"
            path.write_text(f"numpy>=2\n{requirement}\n", encoding="utf-8")
            result = mock.Mock(stdout=json.dumps(installed))
            with mock.patch.object(mujoco_sdk.subprocess, "run", return_value=result):
                return mujoco_sdk.python_packages_to_remove(Path("python"), path)

    def test_only_a_change_of_package_or_version_removes(self):
        old, new = {"mujoco": "3.16.0"}, {"mujoco-core": "4.2.0"}
        self.assertEqual(self.remove("mujoco-core==4.2.0  # pin", old), ["mujoco"])
        self.assertEqual(self.remove("mujoco==3.16.0", new), ["mujoco-core"])
        self.assertEqual(self.remove("mujoco-core==4.2.0", new), [])
        self.assertEqual(self.remove("mujoco-core==4.2.0", {}), [])
        self.assertEqual(self.remove("scipy", old), [])

    def test_pygame_and_pygame_ce_replace_each_other(self):
        old, new = {"pygame": "2.6.1"}, {"pygame-ce": "2.5.8"}
        self.assertEqual(self.remove("pygame-ce==2.5.8", old), ["pygame"])
        self.assertEqual(self.remove("pygame==2.6.1", new), ["pygame-ce"])
        self.assertEqual(self.remove("pygame-ce==2.5.8", new), [])
        self.assertEqual(self.remove("pygame-ce==2.5.8", {**old, **new}), ["pygame", "pygame-ce"])

    def test_a_family_that_is_right_stays(self):
        both = "mujoco-core==4.2.0\npygame-ce==2.5.8"
        self.assertEqual(self.remove(both, {"mujoco-core": "4.2.0", "pygame": "2.6.1"}), ["pygame"])
        self.assertEqual(self.remove(both, {"mujoco": "3.16.0", "pygame-ce": "2.5.8"}), ["mujoco"])


class RecipeTest(unittest.TestCase):
    def test_the_recipe_names_the_version_file_and_the_purposes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "app"
            path = root / "recipes/app.yaml"
            with mock.patch.object(recipe, "recipe_repository_root", return_value=root):
                def declared(value):
                    return recipe.recipe_mujoco(path, {"runtime_dependencies": {"mujoco": value}})

                version_file = "../robots/MUJOCO_VERSION.txt"
                self.assertEqual(declared({"version_file": version_file}),
                                 (root.parent / "robots/MUJOCO_VERSION.txt", ("physics",)))
                self.assertIsNone(recipe.recipe_mujoco(path, {}))
                for wrong in ({}, {"version_file": "/MUJOCO_VERSION.txt"},
                              {"version_file": version_file, "purposes": ["viewer"]}):
                    with self.assertRaises(recipe.RecipeGuideError):
                        declared(wrong)


if __name__ == "__main__":
    unittest.main()
