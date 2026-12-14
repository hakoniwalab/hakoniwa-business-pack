from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.append(str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()


SCRIPT = Path(__file__).with_name("athrill_pixhawk.py")
SPEC = importlib.util.spec_from_file_location("athrill_pixhawk_recipe", SCRIPT)
assert SPEC and SPEC.loader
recipe = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = recipe
SPEC.loader.exec_module(recipe)


class AthrillPixhawkRecipeTest(unittest.TestCase):
    def test_host_release_selects_all_supported_archives(self) -> None:
        self.assertEqual(recipe.host_release("Darwin", "arm64")["archive"], "mac.zip")
        self.assertEqual(recipe.host_release("Linux", "x86_64")["archive"], "lnx.zip")
        self.assertEqual(recipe.host_release("Windows", "AMD64")["archive"], "win.zip")
        with self.assertRaisesRegex(recipe.RecipeError, "unsupported host"):
            recipe.host_release("Linux", "aarch64")

    def test_sha256_check_accepts_match_and_rejects_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "archive.zip"
            path.write_bytes(b"published bytes")
            expected = hashlib.sha256(b"published bytes").hexdigest()
            recipe.verify_sha256(path, expected)
            with self.assertRaisesRegex(recipe.RecipeError, "SHA-256 mismatch"):
                recipe.verify_sha256(path, "0" * 64)

    def test_archive_service_selection_is_platform_specific(self) -> None:
        cases = {
            "Darwin": "mac/mac-main_hako_aircraft_service_px4",
            "Linux": "lnx/linux-main_hako_aircraft_service_px4",
            "Windows": "win/win-main_hako_aircraft_service_px4.exe",
        }
        for system, member in cases.items():
            with self.subTest(system=system), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                archive = root / "host.zip"
                info = zipfile.ZipInfo(member)
                info.external_attr = 0o755 << 16
                with zipfile.ZipFile(archive, "w") as output:
                    output.writestr(info, b"binary")
                    output.writestr("README.txt", b"release")
                service = recipe.extract_drone_archive(
                    archive, root / "drone-core-bin", system=system
                )
                self.assertEqual(service.relative_to(root / "drone-core-bin").as_posix(), member)
                if system != "Windows":
                    self.assertTrue(os.access(service, os.X_OK))

    def test_windows_sh_discovery_checks_both_git_directories(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            program_files = Path(temporary) / "Program Files"
            shell = program_files / "Git/usr/bin/sh.exe"
            shell.parent.mkdir(parents=True)
            shell.touch()
            found = recipe.find_windows_sh(
                {"ProgramFiles": str(program_files), "PATH": ""}
            )
            self.assertEqual(found, shell)

    def test_windows_shell_command_uses_git_sh_paths(self) -> None:
        with mock.patch.object(recipe.platform, "system", return_value="Windows"), mock.patch.object(
            recipe, "find_windows_sh", return_value=Path(r"C:\Program Files\Git\bin\sh.exe")
        ):
            command = recipe.shell_command(
                Path(r"C:\work tree\run.sh"),
                [Path(r"C:\work tree\firmware.elf")],
            )
        self.assertEqual(command[0], r"C:\Program Files\Git\bin\sh.exe")
        self.assertEqual(command[1:], ["C:/work tree/run.sh", "C:/work tree/firmware.elf"])

    def test_retry_loop_stops_after_fake_runner_succeeds(self) -> None:
        results = iter([1, 1, 0])
        clock = iter([0.0, 1.0, 2.0])
        sleeps: list[float] = []
        rc = recipe.retry_until_success(
            lambda: next(results),
            timeout_seconds=10,
            interval_seconds=0.5,
            monotonic=lambda: next(clock),
            sleeper=sleeps.append,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(sleeps, [0.5, 0.5])

    def test_retry_loop_returns_last_failure_at_timeout(self) -> None:
        with mock.patch("builtins.print"):
            rc = recipe.retry_until_success(
                lambda: 7,
                timeout_seconds=3,
                interval_seconds=1,
                monotonic=iter([0.0, 1.0, 3.0]).__next__,
                sleeper=lambda _seconds: None,
            )
        self.assertEqual(rc, 7)


class HakoniwaViewerProfileTests(unittest.TestCase):
    """px4-hakoniwa-viewer: the Gazebo profile's counterpart with the x500 in process."""

    def setUp(self) -> None:
        self.profile = recipe.PROFILES["px4-hakoniwa-viewer"]
        self.gazebo = recipe.PROFILES["px4-gazebo"]

    def test_same_firmware_and_viewer_as_gazebo(self) -> None:
        for key in ("firmware", "firmware_url", "firmware_sha256", "viewer"):
            self.assertEqual(self.profile[key], self.gazebo[key], key)
        self.assertNotIn("scenario", self.profile)
        self.assertTrue(self.profile["recipe"].is_file())
        self.assertTrue(self.profile["extra"].is_file())

    def test_extra_config_has_jit_tick_skip_and_pose_publication(self) -> None:
        lines = self.profile["extra"].read_text(encoding="utf-8").splitlines()
        self.assertIn("DEVICE_CONFIG_STM32_JIT 1", lines)
        self.assertIn("DEVICE_CONFIG_DEVICE_TICK_SKIP 1", lines)
        self.assertIn("HAKO_SENSOR_DEVICE_PUBLISH_ASSET athrill", lines)

    def test_launcher_runs_athrill_as_the_hakoniwa_conductor_with_pacer_and_viewer(self) -> None:
        import json

        launcher = json.loads(
            (recipe.ROOT / "recipes/launcher/athrill-pixhawk-px4-hakoniwa-x500-viewer.json").read_text(
                encoding="utf-8"
            )
        )
        gazebo = json.loads(
            (recipe.ROOT / "recipes/launcher/athrill-pixhawk-px4-gazebo-x500-viewer.json").read_text(
                encoding="utf-8"
            )
        )
        names = [asset["name"] for asset in launcher["assets"]]
        self.assertEqual(names, [asset["name"] for asset in gazebo["assets"]])
        athrill = launcher["assets"][0]
        self.assertEqual(athrill["args"][-3:], ["asset", "px4-hakoniwa-viewer", "athrill"])
        self.assertEqual(
            athrill["env"]["set"]["ATHRILL_OPTIONS"],
            gazebo["assets"][0]["env"]["set"]["ATHRILL_OPTIONS"],
        )
        self.assertEqual(launcher["assets"][1:], gazebo["assets"][1:])
        self.assertIn("--disable-real-sleep", launcher["assets"][2]["args"])

    def test_inproc_host_is_macos_arm64_or_linux_x86_64(self) -> None:
        recipe.require_inproc_host("Darwin", "arm64")
        recipe.require_inproc_host("Linux", "x86_64")
        with self.assertRaisesRegex(recipe.RecipeError, "macOS arm64 or Linux x86_64"):
            recipe.require_inproc_host("Windows", "AMD64")

    def test_runtime_paths_are_in_the_recipe_workspace(self) -> None:
        work = recipe.workspace(self.profile)
        with mock.patch.object(recipe.platform, "system", return_value="Linux"), mock.patch.object(
            recipe.platform, "machine", return_value="x86_64"
        ):
            self.assertEqual(
                recipe.inproc_device_path(self.profile),
                work / "build-inproc/libhako_sensor_device_inproc_motor.so",
            )
            self.assertEqual(recipe.runtime_athrill3(self.profile, {}), work / "build-athrill3/athrill3")
        self.assertEqual(
            recipe.airframe_path(self.profile), work / "drone-core-bin/config/drone/x500-athrill-px4"
        )

    def test_athrill3_launcher_puts_athrill_options_first(self) -> None:
        import shlex

        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary) / "w s"
            with mock.patch.object(recipe, "workspace", return_value=work):
                launcher = recipe.write_athrill3_launcher(self.profile)
            text = launcher.read_text(encoding="utf-8")
            if os.name != "nt":
                self.assertTrue(os.access(launcher, os.X_OK))
            athrill3 = shlex.quote(str(work / "build-athrill3" / "athrill3"))
            self.assertIn(f"exec {athrill3} ${{ATHRILL_OPTIONS:-}} \"$@\"\n", text)

    def test_stage_inproc_drone_links_headers_and_copies_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            checkout = Path(temporary) / "checkout"
            for name in ("include/aircraft", "thirdparty/glm", "config/drone/x500-athrill-px4"):
                (checkout / name).mkdir(parents=True)
            (checkout / "config/drone/x500-athrill-px4/drone_config_0.json").write_text("{}")
            root = Path(temporary) / "drone-core-bin"
            (root / "mac").mkdir(parents=True)
            for _ in range(2):  # a second fetch replaces what the first staged
                recipe.stage_inproc_drone(root, checkout)
            self.assertTrue((root / "include").is_symlink())
            self.assertTrue((root / "thirdparty/glm").is_dir())
            self.assertFalse((root / "config").is_symlink())
            self.assertTrue((root / "config/drone/x500-athrill-px4/drone_config_0.json").is_file())


class UlogListingTests(unittest.TestCase):
    def test_parse_ulog_listing_takes_only_ulog_paths(self):
        text = (
            "2026-11-04 00:00:20       3624 X500.SH\n"
            "2026-11-04 00:00:28    2101981 log/2026-11-04/00_00_28.ulg\n"
            "2026-11-04 00:00:31      12000 log/2026-11-04/00_00_31.ULG\n"
        )
        self.assertEqual(
            recipe.parse_ulog_listing(text),
            ["log/2026-11-04/00_00_28.ulg", "log/2026-11-04/00_00_31.ULG"],
        )


if __name__ == "__main__":
    unittest.main()
