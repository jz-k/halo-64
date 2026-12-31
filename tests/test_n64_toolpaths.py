"""tools/n64/toolpaths.py: a tool that does not start, or fails, is named with its own words; files that Windows refuses."""

import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.n64 import rombuilder, toolpaths


class RunTests(unittest.TestCase):
    def test_a_tool_that_does_not_start_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(FileNotFoundError, r"mksprite\.exe did not start"):
                toolpaths.run([str(Path(folder) / "mksprite.exe"), "-o", "out"], check=True, capture_output=True)

    def test_a_failing_tool_s_words_are_in_the_log(self):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), self.assertRaises(subprocess.CalledProcessError):
            toolpaths.run([sys.executable, "-c", "import sys; sys.exit('cannot open C:/???/a.png')"], check=True,
                          capture_output=True)
        self.assertIn(f"{Path(sys.executable).name} said: cannot open C:/???/a.png", log.getvalue())

    def test_a_failure_that_is_not_checked_is_the_caller_s(self):
        self.assertEqual(toolpaths.run([sys.executable, "-c", "raise SystemExit(3)"], capture_output=True).returncode, 3)


class Windows:
    """os.replace, os.unlink and os.rmdir as Windows has them: a file that is
    open or read-only is refused. The open ones are closed after so many tries"""

    def __init__(self, tries=2):
        self.held, self.tries, self.refused = set(), tries, 0
        real = {name: getattr(os, name) for name in ("replace", "unlink", "rmdir")}

        def look(path):
            path = Path(path)
            if path.name in self.held:
                self.refused += 1
                if self.refused >= self.tries:
                    self.held.clear()
                raise PermissionError(13, "Access is denied", str(path))
            if path.is_file() and not path.stat().st_mode & stat.S_IWUSR:
                raise PermissionError(13, "Access is denied", str(path))

        def act(name):
            def refuse(*paths, **options):
                for path in paths:
                    look(path)
                return real[name](*paths, **options)
            return refuse
        self.patches = [patch.object(os, name, act(name)) for name in real]
        # (and the way of rmtree that Windows has: by paths, not by folders held open)
        self.patches += [patch.object(shutil, "_use_fd_functions", False), patch.object(toolpaths, "WINDOWS", True),
                         patch.object(toolpaths.time, "sleep")]

    def __enter__(self):
        for each in self.patches:
            each.start()
        return self

    def __exit__(self, *_):
        for each in reversed(self.patches):
            each.stop()


class RefusedFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, name, data=b"x", mode=0o644):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def test_a_scanner_s_moment_does_not_end_a_converter(self):
        # (a temporary folder's end, as level_horizon.py's and compress_map.py's)
        def step():
            with tempfile.TemporaryDirectory(dir=self.root) as work:
                (Path(work) / "mesh").write_bytes(b"made")
            return Path(work)
        with Windows() as system:
            system.held.add("mesh")
            with self.assertRaises(PermissionError):
                step()
        with Windows() as system, toolpaths.patient_files():
            system.held.add("mesh")
            self.assertFalse(step().exists())
            system.held.add("map")
            os.replace(self.file("new", b"new"), self.file("map"))
            self.assertEqual((self.root / "map").read_bytes(), b"new")

    def test_the_read_only_mark_goes_before_a_file_is_replaced_or_deleted(self):
        with Windows(), toolpaths.patient_files():
            self.file("old", mode=0o444).unlink()
            self.file("new", b"new").replace(self.file("map", mode=0o444))
        self.assertEqual([p.name for p in self.root.iterdir()], ["map"])

    def test_a_work_folder_goes_with_its_read_only_files(self):
        with Windows():
            for name, remove, stays in (("inputs-1", lambda folder: shutil.rmtree(folder, ignore_errors=True), True),
                                        ("inputs-2", rombuilder.remove, False)):
                (self.root / name / "xbox").mkdir(parents=True)
                self.file(f"{name}/xbox/a30.map", mode=0o444)
                remove(self.root / name)
                self.assertEqual((self.root / name).exists(), stays)

    def test_a_file_that_stays_refused_is_named(self):
        with Windows(tries=100) as system, toolpaths.patient_files(), self.assertRaisesRegex(PermissionError, "mesh"):
            system.held.add("mesh")
            self.file("mesh").unlink()

    def test_the_system_s_functions_come_back(self):
        before = os.replace, os.unlink, os.rmdir
        with patch.object(toolpaths, "WINDOWS", True), toolpaths.patient_files():
            self.assertNotIn(os.unlink, before)
        self.assertEqual((os.replace, os.unlink, os.rmdir), before)
        with patch.object(toolpaths, "WINDOWS", False), toolpaths.patient_files():
            self.assertEqual((os.replace, os.unlink, os.rmdir), before)

    def test_a_shared_file_that_is_there_needs_no_wait(self):
        with Windows(tries=100) as system, toolpaths.patient_files():
            system.held.add("shared")
            toolpaths.replace_shared(self.file("made"), self.file("shared"))
            self.assertEqual(system.refused, 1)
        self.assertFalse((self.root / "made").exists())


if __name__ == "__main__":
    unittest.main()
