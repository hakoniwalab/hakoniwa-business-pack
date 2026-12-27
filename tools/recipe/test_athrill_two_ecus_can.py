"""Offline tests for the two-ECU recipe."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workspace_test_isolation import isolate_from_active_workspace  # noqa: E402

isolate_from_active_workspace()

sys.path.insert(0, str(Path(__file__).resolve().parent))
import athrill_two_ecus_can as recipe


class RecipeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        work = Path(temp.name).resolve()
        names = ("gcc", "cfg", "busybox")
        archives = {name: ("https://example.invalid/" + name, 3, hashlib.sha256(b"abc").hexdigest(), "GPL")
                    for name in names}
        paths = patch.multiple(recipe, WORK=work, BUILD=work / "build", PARTS=work / "parts",
                               DOWNLOADS=work / "downloads", RUNS=work / "runs",
                               ARCHIVES=archives, GCC="gcc", CFG="cfg", BUSYBOX="busybox")
        paths.start()
        self.addCleanup(paths.stop)
        recipe.BUILD.mkdir()
        recipe.PARTS.mkdir()
        output = redirect_stdout(io.StringIO())
        self.output = output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_fetch_rejects_bad_downloads_and_cache(self):
        for data, error in ((b"ab", "bytes"), (b"xyz", "SHA-256")):
            with self.subTest(error=error), patch("urllib.request.urlretrieve",
                                                   side_effect=lambda url, path: path.write_bytes(data)):
                with self.assertRaisesRegex(ValueError, error):
                    recipe.fetch()
                self.assertEqual(list(recipe.DOWNLOADS.iterdir()), [])
                (recipe.DOWNLOADS / recipe.GCC).write_bytes(data)
                with self.assertRaisesRegex(ValueError, error):
                    recipe.build_ecus()
                (recipe.DOWNLOADS / recipe.GCC).unlink()

    def test_fetch_twice(self):
        def download(url, path):
            for name in (*recipe.ARCHIVES, "linux.git"):
                self.assertIn(name, self.output.getvalue())
            path.write_bytes(b"abc")

        def git(*args, **kwargs):
            if "init" in args:
                args[-1].mkdir()
            return Mock(stdout=recipe.LINUX_COMMIT + "\n")

        with patch("urllib.request.urlretrieve", side_effect=download) as http, \
                patch.object(recipe, "command", side_effect=git) as command:
            recipe.fetch()
            self.assertEqual(http.call_count, 3)
            self.assertIn(("git", "--git-dir", command.call_args_list[0].args[-1],
                           "fetch", "--depth", "1", recipe.LINUX_URL, recipe.LINUX_COMMIT),
                          [call.args for call in command.call_args_list])
            http.reset_mock()
            command.reset_mock()
            recipe.fetch()
            http.assert_not_called()
            self.assertEqual(command.call_count, 1)
            self.assertIn("rev-parse", command.call_args.args)
            command.side_effect = None
            command.return_value = Mock(stdout="wrong")
            with self.assertRaisesRegex(ValueError, "Linux commit"):
                recipe.fetch()

    def test_doctor_reports_all_failures(self):
        with patch.dict(os.environ, CC="cc", CXX="c++"), patch("shutil.which", return_value=None), \
                patch("shutil.disk_usage", return_value=Mock(free=0)), \
                patch("socket.socket") as sock, patch("subprocess.run", side_effect=FileNotFoundError):
            sock.return_value.__enter__.return_value.bind.side_effect = OSError("busy")
            self.assertEqual(recipe.doctor(), 1)
        for label in ("git", "cmake", "cc", "c++", "disk space", "port 5987", "Docker",
                      "Docker linux/arm64", "Docker linux/amd64", "Docker disk space"):
            self.assertIn("NG " + label, self.output.getvalue())

    def test_doctor_checks_both_platforms(self):
        disk = "Filesystem 1024-blocks Used Available Capacity Mounted on\noverlay 20000000 10000000 10000000 50% /\n"
        results = [Mock(returncode=0), Mock(returncode=1), Mock(returncode=0, stdout=disk)]
        with patch("shutil.which", return_value="ok"), patch("shutil.disk_usage", return_value=Mock(free=10**10)), \
                patch("socket.socket"), patch("subprocess.run", side_effect=results) as run:
            self.assertEqual(recipe.doctor(), 1)
        self.assertIn("NG Docker linux/arm64", self.output.getvalue())
        self.assertIn("OK Docker linux/amd64", self.output.getvalue())
        self.assertIn("OK Docker disk space", self.output.getvalue())
        self.assertEqual([call.args[0][4] for call in run.call_args_list[1:]], ["linux/arm64", "linux/amd64"])
        self.assertEqual(run.call_args_list[2].args[0][-3:], ("df", "-Pk", "/"))

    def test_doctor_checks_container_space_and_platform_digests(self):
        for blocks, expected in ((9765625, 0), (9765624, 1), ("bad", 1)):
            with self.subTest(blocks=blocks):
                self.output.seek(0)
                self.output.truncate()
                disk = f"Filesystem 1024-blocks Used Available Capacity Mounted on\noverlay 20000000 1 {blocks} 50% /\n"
                results = [Mock(returncode=0), Mock(returncode=0, stdout=disk), Mock(returncode=0, stdout="")]
                with patch("shutil.which", return_value="ok"), patch("shutil.disk_usage", return_value=Mock(free=10**10)), \
                        patch("socket.socket"), patch("subprocess.run", side_effect=results) as run:
                    self.assertEqual(recipe.doctor(), expected)
                arm, amd = [call.args[0] for call in run.call_args_list[1:]]
                self.assertEqual(arm[5:], ("ubuntu@sha256:90aa95dc2dc1c90f4757324b71c82f19bcafc69e46b22ac44fa3aeef7541a563",
                                          "df", "-Pk", "/"))
                self.assertEqual(amd[5], "ubuntu@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a")
                self.assertEqual(amd[6:], ("df", "-Pk", "/") if blocks == "bad" else ("true",))
                if blocks == 9765624:
                    self.assertIn("NG Docker disk space", self.output.getvalue())
                    self.assertIn("Docker Desktop", self.output.getvalue())
                    self.assertIn("build cache", self.output.getvalue())
                    self.assertIn("invalid signature", self.output.getvalue())

    def test_build_rh850_only(self):
        with patch.object(sys, "argv", ["recipe", "build", "rh850"]), \
                patch.object(recipe, "source", side_effect=lambda name: recipe.WORK / name) as source, \
                patch.object(recipe, "command") as command, patch("shutil.copy2") as copy:
            self.assertEqual(recipe.main(), 0)
        self.assertEqual({call.args[0] for call in source.call_args_list},
                         {"athrill", "athrill-device", "sljit", "athrill-target-rh850f1x"})
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args.args[-2:], ("--target", "athrill3"))
        copy.assert_called_once_with(recipe.BUILD / "rh850/athrill3", recipe.PARTS)

    def test_athrill(self):
        with patch.object(recipe, "source", side_effect=lambda name: recipe.WORK / name), \
                patch.object(recipe, "command") as command, patch("shutil.copy2") as copy:
            recipe.build_athrill()
        rh, build_rh, arm, build_arm = [call.args for call in command.call_args_list]
        self.assertEqual(rh[:5], ("cmake", "-S", recipe.WORK / "athrill-target-rh850f1x", "-B", recipe.BUILD / "rh850"))
        self.assertIn("-DRH850_ENABLE_DEVICE_BUS_CAN=ON", rh)
        self.assertIn("-DATHRILL_ENABLE_MROS=OFF", rh)
        self.assertEqual(build_rh[-2:], ("--target", "athrill3"))
        self.assertEqual(arm[:5], ("cmake", "-S", recipe.WORK / "athrill-target-armv8a", "-B", recipe.BUILD / "armv8a"))
        for option in ("ATHRILL_BUILD_CPU_MODULE", "ATHRILL_ENABLE_JIT", "ATHRILL_DEVICE_BUILD_BUS"):
            self.assertIn(f"-D{option}=ON", arm)
        self.assertIn(f"-DATHRILL_DEVICE_YAML_SOURCE_DIR={recipe.WORK / 'libyaml'}", arm)
        for config in (rh, arm):
            self.assertIn("-DATHRILL_ENABLE_MULTI_INSTANCE=ON", config)
            self.assertIn("-DBUILD_TESTING=OFF", config)
        self.assertEqual(build_arm[-3:], ("--target", "athrill-cpu-armv8a", "athrill_device_bus"))
        self.assertEqual([call.args[0].name for call in copy.call_args_list],
                         ["athrill3", "athrill-cpu-armv8a.so", "athrill_device_bus.so"])

    def test_schema_selection(self):
        schema = recipe.DOWNLOADS / "schema"
        schema.mkdir(parents=True)
        for name in (recipe.GCC, recipe.CFG):
            (recipe.DOWNLOADS / name).write_bytes(b"abc")
        with patch.object(recipe, "source", return_value=recipe.WORK), patch.object(recipe, "command") as command:
            with self.assertRaisesRegex(FileNotFoundError, "STRICT.xsd"):
                recipe.build_ecus()
            command.assert_not_called()
            for name in ("AUTOSAR_4-0-3_STRICT.xsd", "xml.xsd"):
                (schema / name).touch()
            recipe.build_ecus()
            self.assertIn(f"{schema}:/schema:ro", command.call_args.args)
            self.assertIn("official AUTOSAR", self.output.getvalue())

    @unittest.skipIf(os.name == "nt", "the demo and its shell scripts are for macOS and Linux")
    def test_docker_builds(self):
        recipe.DOWNLOADS.mkdir()
        for name in recipe.ARCHIVES:
            (recipe.DOWNLOADS / name).write_bytes(b"abc")
        repo = recipe.WORK / "source"
        repo.mkdir()
        tools = repo / "tools"
        tools.mkdir()
        (tools / "generate_test_dtb.py").write_text("""
SPI = LEVEL_HIGH = GPIO = 1
def raspi4_board():
    return {"gpio@fe200000": {}, "spi@fe204000": {"cs-gpios": [], "phandle": [1]}}
def blob(board):
    return b"dtb"
""")
        # Exercise the real Linux wrapper with a local command recorder.
        recorder = recipe.WORK / "docker"
        recorder.write_text("""#!/bin/sh
printf '%s\\n' "$@" >> "$LOG"
printf '%s\\n' END >> "$LOG"
""")
        recorder.chmod(0o755)
        log = recipe.WORK / "commands"
        linux = recipe.BUILD / "linux"
        linux.mkdir()
        (linux / "linux.elf").touch()

        def fake_command(*args, **kwargs):
            if args[0] == "sh":
                subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
            if args[:2] == ("docker", "create"):
                return Mock(stdout="container\n")
            if args[-1] == "/linux/disk.sh":
                mount = next(arg for arg in args if arg.endswith(":/work"))
                (Path(mount[:-6]) / "root.img").touch()

        with patch.dict(os.environ, PATH=f"{recipe.WORK}:{os.environ['PATH']}", LOG=str(log)), \
                patch.object(recipe, "source", return_value=repo), patch.object(recipe, "verify_linux"), \
                patch.object(recipe, "command", side_effect=fake_command) as command:
            recipe.build_ecus()
            recipe.build_linux()
            recipe.build_screen()
        calls = [[str(arg) for arg in call.args] for call in command.call_args_list]
        builds = [args for args in calls if args[:2] == ["docker", "build"]]
        self.assertEqual(len(builds), 5)
        self.assertIn("schema-stand-in.xsd", self.output.getvalue())
        for args, name, platform in zip(builds, ["ecu", "linux", "ros", "linux", "screen"],
                                        ["linux/amd64", None, "linux/arm64", None, "linux/arm64"]):
            self.assertIn(recipe.IMAGES[name], args)
            self.assertIn(str(recipe.EXAMPLE / "docker" / f"{name}.Dockerfile"), args)
            if platform:
                self.assertIn(platform, args)
        self.assertEqual(builds[0][-1], str(recipe.DOWNLOADS))
        self.assertIn(["docker", "export", "container"], calls)
        self.assertIn(["docker", "rm", "container"], calls)
        self.assertTrue((recipe.PARTS / "root.img").is_file())
        runs = [args for args in calls if args[:2] == ["docker", "run"]]
        runs.extend(line.splitlines() for line in log.read_text().split("\nEND\n") if line)
        self.assertEqual([args[-1] for args in runs],
                         ["/ecu/build.sh", "/linux/disk.sh", "/example/linux/build-ros.sh", recipe.LINUX_COMMIT])
        self.assertIn(f"{repo}:/source:ro", runs[0])
        self.assertIn(f"{repo}/test:/test:ro", runs[-1])
        self.assertIn(f"{recipe.VOLUME}:/b", runs[-1])
        for args in runs:
            self.assertIn("none", args)
            for i, arg in enumerate(args):
                if arg == "-v" and not args[i + 1].endswith(":ro"):
                    self.assertIn(args[i + 1].split(":")[1], ("/work", "/parts", "/b"))

    def test_run_failure_stops_picture(self):
        args = argparse.Namespace(seconds=None, runs=1, real_time=True, screen=True)
        with patch("subprocess.Popen") as popen, patch.object(recipe, "command", side_effect=OSError):
            picture = popen.return_value
            picture.poll.return_value = None
            with self.assertRaises(OSError):
                recipe.run(args)
            picture.terminate.assert_called_once()
            picture.wait.assert_called_once()

    def test_run_checks_all_records(self):
        args = argparse.Namespace(seconds=20, runs=2, real_time=False, screen=False)
        with patch.object(recipe, "command") as command:
            recipe.run(args)
        first, second, check = [call.args for call in command.call_args_list]
        self.assertEqual(first[:3], ("sh", recipe.EXAMPLE / "run.sh", recipe.PARTS))
        self.assertEqual(first[-1], "20")
        self.assertNotEqual(first[3], second[3])
        self.assertEqual(check, (sys.executable, recipe.EXAMPLE / "check.py", first[3], second[3]))

    def test_clean_only_own_builds(self):
        recipe.DOWNLOADS.mkdir()
        recipe.RUNS.mkdir()
        images = Mock(stdout="athrill-two-ecus-ecu:latest\nathrill-two-ecus-ecu:other\nunrelated:latest\n")
        volumes = Mock(stdout="athrill-two-ecus-linux\nathrill-two-ecus-linux-other\n")
        with patch.object(recipe, "command", side_effect=[images, None, volumes, None]) as command:
            recipe.clean(False)
        removed = [call.args for call in command.call_args_list if "rm" in call.args]
        self.assertEqual(removed, [("docker", "image", "rm", "athrill-two-ecus-ecu:latest"),
                                   ("docker", "volume", "rm", "athrill-two-ecus-linux")])
        self.assertFalse(recipe.BUILD.exists())
        self.assertFalse(recipe.PARTS.exists())
        self.assertTrue(recipe.DOWNLOADS.is_dir())
        with patch.object(recipe, "command", return_value=Mock(stdout="")):
            recipe.clean(True)
        self.assertFalse(recipe.DOWNLOADS.exists())
        self.assertTrue(recipe.RUNS.is_dir())


if __name__ == "__main__":
    unittest.main()
