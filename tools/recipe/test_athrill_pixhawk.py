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

    def test_windows_drone_archive_is_not_downloaded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "win.zip"
            with self.assertRaisesRegex(recipe.RecipeError, "no longer provides Windows binaries"):
                recipe.require_drone_archive(archive)
            archive.write_bytes(b"already here")
            recipe.require_drone_archive(archive)
            recipe.require_drone_archive(Path(temporary) / "lnx.zip")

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


class MavlinkLinkTests(unittest.TestCase):
    """start --udp: PX4's TELEM1 to Hawkeye and QGroundControl instead of TCP 5760."""

    PROFILES = ("px4-gazebo", "px4-hakoniwa-viewer")

    def parse(self, name: str, *arguments: str) -> list[str]:
        return recipe.parse_start_args(recipe.PROFILES[name], list(arguments))

    def test_tcp_is_the_default_and_udp_has_default_peers(self) -> None:
        for name in self.PROFILES:
            with self.subTest(profile=name):
                self.assertEqual(self.parse(name), [])
                self.assertEqual(self.parse(name, "--udp"), ["127.0.0.1@19410", "127.0.0.1@14550"])
                self.assertEqual(
                    self.parse(name, "--udp", "172.20.0.1@19410", "--udp", "127.0.0.1@14550"),
                    ["172.20.0.1@19410", "127.0.0.1@14550"],
                )

    def test_bad_peers_and_other_profiles_are_refused(self) -> None:
        bad = [["--udp", peer] for peer in ("localhost@19410", "127.0.0.1", "127.0.0.1@0", "127.0.0.1:19410")]
        with mock.patch("sys.stderr"):
            for arguments in bad + [["--udp", "127.0.0.1@19410"] * 9]:
                with self.subTest(arguments=arguments), self.assertRaises(SystemExit):
                    self.parse("px4-gazebo", *arguments)
            for name in ("ardupilot", "px4-hakoniwa"):
                with self.subTest(profile=name), self.assertRaises(SystemExit):
                    self.parse(name, "--udp")

    def test_text_names_the_active_link(self) -> None:
        self.assertIn("TCP 127.0.0.1:5760", recipe.mavlink_text([]))
        self.assertEqual(
            recipe.mavlink_text(list(recipe.DEFAULT_PEERS)),
            "UDP to 127.0.0.1:19410 (Hawkeye), 127.0.0.1:14550 (QGroundControl)",
        )

    def test_staged_config_has_tcp_or_udp_never_both(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "device_config.txt"
            config.write_text("DEVICE_CPU_FREQ 216\nDEVICE_CONFIG_STM32_UART2_TCP_PORT 5760\n")
            original = config.read_text()
            recipe.stage_mavlink_link(Path(temporary), list(recipe.DEFAULT_PEERS))
            self.assertEqual(
                config.read_text().splitlines(),
                [
                    "DEVICE_CPU_FREQ 216",
                    "DEVICE_CONFIG_STM32_UART2_UDP_PEER_1 127.0.0.1@19410",
                    "DEVICE_CONFIG_STM32_UART2_UDP_PEER_2 127.0.0.1@14550",
                ],
            )
            recipe.stage_mavlink_link(Path(temporary), [])
            self.assertEqual(config.read_text(), original)

    def test_start_passes_the_link_and_status_reports_it_until_stop(self) -> None:
        import contextlib
        import io

        for name in self.PROFILES:
            for peers in ([], list(recipe.DEFAULT_PEERS)):
                with self.subTest(profile=name, peers=peers), tempfile.TemporaryDirectory() as temporary:
                    profile = recipe.PROFILES[name]
                    work = Path(temporary)
                    (work / "state").mkdir()
                    for state in ("fram.bin", "sd.img"):
                        (work / "state" / state).touch()
                    environments = []

                    def fake_run(_command, *, env=None, cwd=None):
                        environments.append(env)
                        return 0

                    output = io.StringIO()
                    with mock.patch.object(recipe, "workspace", return_value=work), mock.patch.object(
                        recipe, "load_variables", return_value={"PX4_ELF": "elf", "HAKO_FOUNDATION_INSTALL": "f"}
                    ), mock.patch.object(recipe, "foundation_python", return_value="python"), mock.patch.object(
                        recipe, "generic", return_value=0
                    ), mock.patch.object(recipe, "run", side_effect=fake_run), mock.patch.object(
                        recipe, "verify_sha256"
                    ), mock.patch.object(recipe, "ensure_runtime_state_links"), mock.patch.object(
                        recipe, "inproc_device_path", return_value=work / "device"
                    ), mock.patch.object(Path, "is_file", return_value=True), mock.patch.dict(
                        os.environ, {recipe.UDP_PEERS_ENV: "left over"}
                    ), contextlib.redirect_stdout(output):
                        self.assertEqual(recipe.start(profile, peers), 0)
                        self.assertEqual(recipe.status(profile), 0)
                        self.assertEqual(recipe.stop(profile), 0)
                    self.assertEqual(environments[0].get(recipe.UDP_PEERS_ENV), " ".join(peers) or None)
                    self.assertEqual(output.getvalue().count(f"MAVLink: {recipe.mavlink_text(peers)}"), 2)
                    self.assertIn("http://127.0.0.1:8000/", output.getvalue())
                    self.assertFalse((work / "runtime/mavlink.json").exists())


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


class FlightSdResetTest(unittest.TestCase):
    """A repeat flight must not reuse an SD image whose ULog name it would overwrite."""

    def setUp(self) -> None:
        self.profile = recipe.PROFILES["px4-hakoniwa"]
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name)
        self.state = self.work / "state"
        self.state.mkdir()
        self.variables = {"ATHRILL_TARGET_ROOT": str(self.work / "target")}
        self.patches = [
            mock.patch.object(recipe, "workspace", return_value=self.work),
            mock.patch.object(recipe, "foundation_python", return_value="python"),
            mock.patch.object(recipe, "runtime_env", return_value={}),
            mock.patch.object(recipe, "run", side_effect=self._extract),
            mock.patch.object(recipe, "active_sessions", side_effect=lambda _work: list(self.active)),
        ]
        self.active: list[Path] = []
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    @staticmethod
    def _extract(command, **_kwargs) -> int:
        Path(command[-1]).write_bytes(b"ulog " + str(command[-2]).encode())
        return 0

    def test_start_reset_keeps_earlier_ulog_and_restores_first_boot_image(self) -> None:
        (self.state / recipe.FIRST_BOOT_SD).write_bytes(b"first boot")
        (self.state / "sd.img").write_bytes(b"after a flight")
        with mock.patch.object(recipe, "list_ulogs", return_value=["log/2026-11-04/00_00_28.ulg"]):
            recipe.reset_flight_sd(self.profile, self.variables)
        self.assertEqual((self.state / "sd.img").read_bytes(), b"first boot")
        kept = list((self.work / "logs/previous").glob("*/log_2026-11-04_00_00_28.ulg"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_bytes(), b"ulog log/2026-11-04/00_00_28.ulg")

    def test_repeat_resets_never_overwrite_kept_logs(self) -> None:
        (self.state / recipe.FIRST_BOOT_SD).write_bytes(b"first boot")
        with mock.patch.object(recipe, "list_ulogs", return_value=["log/a.ulg"]), \
             mock.patch.object(recipe.time, "strftime", return_value="20261219-120000"):
            for _ in range(2):
                (self.state / "sd.img").write_bytes(b"after a flight")
                recipe.reset_flight_sd(self.profile, self.variables)
        folders = sorted(path.name for path in (self.work / "logs/previous").iterdir())
        self.assertEqual(folders, ["20261219-120000", "20261219-120000-2"])

    def test_clean_image_without_logs_archives_nothing(self) -> None:
        (self.state / recipe.FIRST_BOOT_SD).write_bytes(b"first boot")
        (self.state / "sd.img").write_bytes(b"first boot")
        with mock.patch.object(recipe, "list_ulogs", return_value=[]):
            recipe.reset_flight_sd(self.profile, self.variables)
        self.assertFalse((self.work / "logs/previous").exists())

    def _running(self) -> None:
        session = self.work / "runtime/launcher-session.json"
        session.parent.mkdir(parents=True, exist_ok=True)
        session.write_text("{}")
        self.active = [session]

    def _snapshot(self) -> dict[str, bytes]:
        return {str(path.relative_to(self.work)): path.read_bytes()
                for path in sorted(self.work.rglob("*")) if path.is_file()}

    def test_start_while_running_leaves_image_and_ulogs_untouched(self) -> None:
        (self.state / recipe.FIRST_BOOT_SD).write_bytes(b"first boot")
        (self.state / "sd.img").write_bytes(b"in use by Athrill")
        self._running()
        before = self._snapshot()
        with mock.patch.object(recipe, "list_ulogs", side_effect=AssertionError("listed")):
            with self.assertRaisesRegex(recipe.RecipeError, "is running .*stop it before start"):
                recipe.reset_flight_sd(self.profile, self.variables)
        self.assertEqual(self._snapshot(), before)

    def test_prepare_while_running_leaves_old_state_untouched(self) -> None:
        (self.state / "fram.bin").write_bytes(b"fram")
        (self.state / "sd.img").write_bytes(b"in use, with a flight log")
        self._running()
        before = self._snapshot()
        with mock.patch.object(recipe, "list_ulogs", side_effect=AssertionError("listed")):
            with self.assertRaisesRegex(recipe.RecipeError, "is running .*stop it before prepare"):
                recipe.reuse_first_boot_state(self.profile, self.variables)
        self.assertEqual(self._snapshot(), before)

    def test_prepare_while_running_reuses_ready_state_without_change(self) -> None:
        for name, data in (("fram.bin", b"fram"), ("sd.img", b"in use"), (recipe.FIRST_BOOT_SD, b"first boot")):
            (self.state / name).write_bytes(data)
        self._running()
        before = self._snapshot()
        self.assertTrue(recipe.reuse_first_boot_state(self.profile, self.variables))
        self.assertEqual(self._snapshot(), before)

    def _prepare_touches_nothing(self) -> mock.MagicMock:
        self.variables["ATHRILL_DEVICE_ROOT"] = str(self.work / "device")
        untouched = mock.MagicMock(side_effect=AssertionError("file operation while running"))
        with mock.patch.object(recipe, "stage_px4_run_kit", untouched), \
             mock.patch.object(recipe, "write_runtime_extra", untouched), \
             mock.patch.object(recipe, "ensure_runtime_state_links", untouched), \
             mock.patch.object(recipe, "verify_sha256", untouched), \
             mock.patch.object(recipe, "list_ulogs", untouched):
            self.result = recipe.prepare_hakoniwa_link(self.profile, self.variables)
        return untouched

    def test_prepare_while_running_with_ready_state_returns_before_any_file_operation(self) -> None:
        for name, data in (("fram.bin", b"fram"), ("sd.img", b"in use"), (recipe.FIRST_BOOT_SD, b"first boot")):
            (self.state / name).write_bytes(data)
        self._running()
        before = self._snapshot()
        untouched = self._prepare_touches_nothing()
        self.assertEqual(self.result, 0)
        untouched.assert_not_called()
        self.assertEqual(self._snapshot(), before)

    def test_prepare_while_running_without_ready_state_refuses_before_any_file_operation(self) -> None:
        (self.state / "fram.bin").write_bytes(b"fram")
        (self.state / "sd.img").write_bytes(b"in use, no first-boot copy")
        self._running()
        before = self._snapshot()
        with self.assertRaisesRegex(recipe.RecipeError, "stop it before prepare"):
            self._prepare_touches_nothing()
        self.assertEqual(self._snapshot(), before)

    def test_staging_never_writes_source_state_files_through_the_links(self) -> None:
        target = self.work / "target"
        source = target / "examples/px4-hakoniwa"
        source.mkdir(parents=True)
        (source / "run.sh").write_text("new run.sh")
        for name in recipe.RUN_KIT_STATE_FILES:
            (source / name).write_bytes(b"stale source " + name.encode())
        (target / "examples/boards.sh").write_text("boards")
        (target / "examples/px4-sih").mkdir()
        (target / "docs/px4").mkdir(parents=True)
        run_dir = self.work / "run-kit/examples/px4-hakoniwa"
        run_dir.mkdir(parents=True)
        for name in ("fram.bin", "sd.img"):
            (self.state / name).write_bytes(b"prepared " + name.encode())
            os.link(self.state / name, run_dir / name)
        self.assertEqual(recipe.stage_px4_run_kit(self.profile, target), run_dir)
        self.assertEqual((run_dir / "run.sh").read_text(), "new run.sh")
        for name in ("fram.bin", "sd.img"):
            self.assertEqual((self.state / name).read_bytes(), b"prepared " + name.encode())
        self.assertFalse((run_dir / "sd.img.blank").exists())

    def test_other_running_recipe_does_not_block(self) -> None:
        (self.state / recipe.FIRST_BOOT_SD).write_bytes(b"first boot")
        (self.state / "sd.img").write_bytes(b"after a flight")
        self.active = [self.work / "elsewhere/runtime/launcher-session.json"]
        with mock.patch.object(recipe, "list_ulogs", return_value=[]):
            recipe.reset_flight_sd(self.profile, self.variables)
        self.assertEqual((self.state / "sd.img").read_bytes(), b"first boot")

    def test_stopped_prepare_snapshots_clean_old_state(self) -> None:
        (self.state / "fram.bin").write_bytes(b"fram")
        (self.state / "sd.img").write_bytes(b"first boot, no flight")
        with mock.patch.object(recipe, "list_ulogs", return_value=[]):
            self.assertTrue(recipe.reuse_first_boot_state(self.profile, self.variables))
        self.assertEqual((self.state / recipe.FIRST_BOOT_SD).read_bytes(), b"first boot, no flight")

    def test_stopped_prepare_keeps_logs_and_boots_afresh(self) -> None:
        (self.state / "fram.bin").write_bytes(b"fram")
        (self.state / "sd.img").write_bytes(b"with a flight log")
        with mock.patch.object(recipe, "list_ulogs", return_value=["log/a.ulg"]):
            self.assertFalse(recipe.reuse_first_boot_state(self.profile, self.variables))
        self.assertFalse((self.state / "sd.img").exists())
        self.assertEqual(len(list((self.work / "logs/previous").glob("*/log_a.ulg"))), 1)

    def test_missing_first_boot_image_asks_for_prepare(self) -> None:
        (self.state / "sd.img").write_bytes(b"after a flight")
        with self.assertRaisesRegex(recipe.RecipeError, "run prepare before start"):
            recipe.reset_flight_sd(self.profile, self.variables)


if __name__ == "__main__":
    unittest.main()
