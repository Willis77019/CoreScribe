# coding: utf-8
"""
=============================================================================
Core Loader   (helper - not run on its own)
=============================================================================
Description:
    The workflow scripts carry step numbers in their file names
    (e.g. "03-CoreTileComposite.py") so they sort in order in the folder.
    Python cannot "import" a name that starts with a number or contains a
    hyphen, so the scripts use this helper to load each other instead:

        from core_loader import load
        composite = load("CoreTileComposite")

    load() finds the file ending in "CoreTileComposite.py" in this folder,
    whatever number is in front of it, so you can renumber the scripts
    freely. Each script is loaded only once and then shared.

    Compiled program (.exe built by ../build_exe.py with Nuitka):
    there are no .py files then. The build copies each script in under a
    plain module name (FROZEN_PREFIX + short name, e.g. wcp_CoreTileComposite)
    and writes core_build_info.py with the original file names, so load(),
    step_files() and script_file() work the same way in both cases.
    APP_DIR is the folder of the scripts (development) or of the compiled files.
    HOME_DIR is the folder above it, which the user sees: it holds the .env key
    file and, in the compiled program, CoreScribe.exe (the small launcher).
=============================================================================
"""

import os
import sys
import glob
import importlib
import importlib.util

# Nuitka marks compiled modules with __compiled__; PyInstaller & co. set sys.frozen
FROZEN = "__compiled__" in globals() or bool(getattr(sys, "frozen", False))
FROZEN_PREFIX = "wcp_"

def _exe_path():
    """Full path of the running .exe, asked from Windows (in a Nuitka build sys.executable
    names a python.exe that does not exist), with short 8.3 folder names expanded."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetModuleFileNameW(None, buf, len(buf)):
            return os.path.realpath(buf.value)
    except Exception:
        pass
    return os.path.realpath(sys.argv[0] if FROZEN else sys.executable)


EXE_PATH = _exe_path() if FROZEN else sys.executable      # the program to start a step with
APP_DIR = (os.path.dirname(EXE_PATH) if FROZEN
           else os.path.dirname(os.path.abspath(__file__)))
HOME_DIR = os.path.dirname(APP_DIR)
if FROZEN and not os.path.exists(os.path.join(HOME_DIR, "CoreScribe.exe")):
    HOME_DIR = APP_DIR                                    # the files folder is used without the launcher
HERE = APP_DIR


def step_files():
    """{short name: file name} of every numbered script, e.g. {'CoreTileReviewer': '05-CoreTileReviewer.py'}."""
    if FROZEN:
        import core_build_info
        return dict(core_build_info.STEP_FILES)
    out = {}
    for p in sorted(glob.glob(os.path.join(HERE, "*-*.py"))):
        base = os.path.basename(p)
        out[base.split("-", 1)[1][:-3]] = base
    return out


def script_file(short_name):
    """Development: full path of the script. Compiled: its original file name. None if there is none."""
    name = step_files().get(short_name)
    if name is None:
        return None
    return name if FROZEN else os.path.join(HERE, name)


def load(short_name):
    """Load the workflow script whose file name ends in '<short_name>.py'."""
    if short_name in sys.modules:                       # already loaded: share it
        return sys.modules[short_name]
    if FROZEN:
        module = importlib.import_module(FROZEN_PREFIX + short_name)
        sys.modules[short_name] = module
        return module
    matches = [p for p in glob.glob(os.path.join(HERE, f"*{short_name}.py"))
               if os.path.basename(p) in (f"{short_name}.py",) or
               os.path.basename(p).split("-", 1)[-1] == f"{short_name}.py"]
    if not matches:
        raise ImportError(f"Cannot find a script named like '00-{short_name}.py' in {HERE}")
    if len(matches) > 1:
        raise ImportError(f"More than one file matches {short_name}.py: "
                          + ", ".join(os.path.basename(m) for m in matches))
    spec = importlib.util.spec_from_file_location(short_name, matches[0])
    module = importlib.util.module_from_spec(spec)
    sys.modules[short_name] = module                    # register before running (shared copy)
    spec.loader.exec_module(module)
    return module
