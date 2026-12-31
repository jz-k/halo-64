"""Where the converters find libdragon's tools (mksprite, audioconv64, ...):
in N64_TOOLS, a folder of them (the ROM builder's, tools/n64/rombuilder.py),
else in $N64_INST/bin (the toolchain's), else ~/n64/toolchain/bin. On
Windows they are .exe files, and run() gives them paths with forward
slashes: mksprite names its output after its input's part past the last
/, and with backslashes wrote to "<folder>/C:/<the whole input path>"."""

import contextlib
import functools
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"


def tool(name):
    """the path of one of libdragon's tools"""
    folder = os.environ.get("N64_TOOLS")
    if folder:
        base = Path(folder)
    else:
        base = Path(os.environ.get("N64_INST", Path.home() / "n64" / "toolchain")) / "bin"
    return str(base / (name + ".exe" if sys.platform == "win32" else name))


def run(command, **options):
    """subprocess.run for a tool's command, its paths with forward
    slashes on Windows, and no console window of its own (the ROM
    builder's window has no console: each tool's run made one -- a flash
    on the screen, slow, and now and then one failed to start,
    0xC0000142). A tool that does not start or fails is named, with what it
    said: neither Windows' own words nor subprocess's have both"""
    if sys.platform == "win32":
        command = [part.replace("\\", "/") if isinstance(part, str) else part for part in command]
        options.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
        options.setdefault("stdin", subprocess.DEVNULL)
    try:
        return subprocess.run(command, **options)
    except OSError as error:
        raise OSError(error.errno, f"{command[0]} did not start: {error}") from error
    except subprocess.CalledProcessError as error:
        said = b"\n".join(part for part in (error.stdout, error.stderr) if part)
        print(f"{Path(str(command[0])).name} said: {said.decode('utf-8', 'replace').strip()[-1500:]}")
        raise


def replace_shared(made, shared):
    """moves a made file to its place in a folder the maps' conversions
    share, named by its contents (sounds.py's cache, level.py share_file).
    Two conversions at once may make the same file; each replaces it
    whole. Windows refuses to replace a file that is open (the other
    conversion's, or a virus scanner's: the ROM builder stopped with
    "Access is denied"): one already there is the same file and is kept,
    and one not there yet is tried again"""
    # (not patient()'s: a file already there needs no wait)
    replace = getattr(os.replace, "__wrapped__", os.replace)
    for attempt in range(20):
        try:
            replace(made, shared)
            return
        except PermissionError:
            if Path(shared).exists():
                Path(made).unlink(missing_ok=True)
                return
            if attempt == 19:
                raise
            time.sleep(0.25)


def writable(path):
    """takes the read-only mark from a file: with it Windows neither deletes
    nor replaces the file (the other systems do)"""
    with contextlib.suppress(OSError):
        mode = os.lstat(path).st_mode
        if stat.S_ISREG(mode) and not mode & stat.S_IWUSR:
            os.chmod(path, stat.S_IMODE(mode) | stat.S_IWUSR)


def patient(act):
    """os.replace, os.unlink or os.rmdir, tried again for fifteen seconds. A
    virus scanner has a new file open for a moment (ten seconds, when it asks
    its maker), and Windows says "Access is denied" (of a folder, that it is
    not empty): one such moment in the thousands of files of a build ended it"""
    @functools.wraps(act)
    def again(*paths, **options):
        for attempt in range(60):
            try:
                return act(*paths, **options)
            except OSError as error:
                if attempt == 59 or not (isinstance(error, PermissionError) or getattr(error, "winerror", None) == 145):
                    raise
                for path in paths:
                    writable(path)
                time.sleep(0.25)
    return again


@contextlib.contextmanager
def patient_files():
    """a converter's work, with patience on Windows (pathlib, shutil and
    tempfile use these three, too)"""
    names = ("replace", "unlink", "rmdir") if WINDOWS else ()
    before = {name: getattr(os, name) for name in names}
    for name in names:
        setattr(os, name, patient(before[name]))
    try:
        yield
    finally:
        for name in names:
            setattr(os, name, before[name])
