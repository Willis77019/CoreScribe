# coding: utf-8
"""
=============================================================================
Build the Windows program (CoreScribe.exe) with Nuitka
=============================================================================
Run with the project's own virtual environment (not Conda):

    .venv\\Scripts\\python.exe build_exe.py              test build, console window kept
    .venv\\Scripts\\python.exe build_exe.py --no-console  final build: no console window,
                                                         errors go to CoreScribe.err.txt
    add --zip to also make dist\\CoreScribe.zip to share

What it does:
    1. Copies WorkingCodeParts into _build\\stage under names Python can
       import (05-CoreTileReviewer.py -> wcp_CoreTileReviewer.py), writes
       core_build_info.py (the original file names, for step numbers) and a
       small launcher, CoreScribe.py:
           CoreScribe.exe                   -> Startup window
           CoreScribe.exe --step <Name>     -> that step (the Startup
                                                       window's Run buttons do this)
    2. Compiles it with Nuitka (standalone folder, not one-file, so settings
       and the usage log are kept next to the .exe).
    3. Puts the result in dist\\CoreScribe, laid out so a new user sees only
       what they need:
           CoreScribe.exe      small launcher (launcher.c), the file to double-click
           README.txt, .env.example, LICENSE.txt, the user manual (.docx)
           CoreScribe_files\\  the program itself (CoreScribe_main.exe), its
                               libraries, splash pictures and Background starters

Never copied: your .env (Gemini key), startup_settings.json, gemini_usage.csv.
Each user puts their own GEMINI_API_KEY in a .env file next to CoreScribe.exe.
The first build downloads a C compiler (MinGW64) into Nuitka's cache and takes
a while (10-30 min); later builds reuse it.
=============================================================================
"""

import os
import sys
import glob
import shutil
import argparse
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "WorkingCodeParts")
BUILD = os.path.join(ROOT, "_build")
STAGE = os.path.join(BUILD, "stage")
OUT = os.path.join(BUILD, "nuitka")
DIST = os.path.join(ROOT, "dist", "CoreScribe")
APP = "CoreScribe"
FILES = "CoreScribe_files"          # these two names are also in launcher.c
MAIN = "CoreScribe_main"
VERSION = "1.1.0"
KEEP = (".env", f"{FILES}/startup_settings.json", f"{FILES}/gemini_usage.csv")   # your own files in dist
PREFIX = "wcp_"                     # must match core_loader.FROZEN_PREFIX

LAUNCHER = '''# coding: utf-8
"""Entry point of the compiled program (written by build_exe.py - edit that, not this)."""
import os
import sys
import traceback

import core_loader


def selftest():
    """CoreScribe.exe --selftest : check the bundled libraries work (no Gemini call)."""
    import tempfile
    out = tempfile.mkdtemp(prefix="core_selftest_")
    for short in core_loader.step_files():
        core_loader.load(short)
        print("loaded step", short)
    import numpy as np, cv2
    w = cv2.VideoWriter(os.path.join(out, "t.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 64))
    for i in range(10):
        w.write(np.full((64, 64, 3), i * 20, np.uint8))
    w.release()
    print("mp4 bytes", os.path.getsize(os.path.join(out, "t.mp4")))
    from PIL import Image, ImageFont
    Image.new("RGB", (200, 300), "white").save(os.path.join(out, "t.pdf"), "PDF", save_all=True,
                                                append_images=[Image.new("RGB", (200, 300))])
    print("pdf bytes", os.path.getsize(os.path.join(out, "t.pdf")),
          "font", ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 12).getname())
    import tkinter as tk, matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    r = tk.Tk()
    fig = Figure(figsize=(3, 2))
    fig.add_subplot(111).pie([1, 2, 3])
    FigureCanvasTkAgg(fig, master=r).draw()
    r.update()
    r.destroy()
    print("matplotlib TkAgg ok")
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(os.path.join(out, "v.pdf")) as pdf:
        f2 = Figure(figsize=(2, 2))
        f2.add_subplot(111).plot([0, 1], [0, 1])
        pdf.savefig(f2)
    print("vector pdf bytes", os.path.getsize(os.path.join(out, "v.pdf")))
    import core_export, core_welllogs
    print("helpers", core_export.__name__, core_welllogs.__name__)
    from google import genai
    from google.genai import types
    interp = core_loader.load("CoreTileInterpreter")
    print("genai", genai.__version__, "types", len(dir(types)), "env file", interp.ENV_FILE,
          "exists" if os.path.exists(interp.ENV_FILE) else "MISSING")
    print("SELFTEST OK")


def main():
    args = sys.argv[1:]
    if args[:1] == ["--selftest"]:
        return selftest()
    name = "Startup"
    if len(args) >= 2 and args[0] == "--step":
        name = args[1]
        sys.argv = [sys.argv[0]] + args[2:]
    os.environ["CORE_STEP"] = os.path.splitext(core_loader.step_files().get(name, name))[0]
    try:
        core_loader.load(name).main()
    except Exception:
        text = traceback.format_exc()
        try:
            with open(os.path.join(core_loader.HOME_DIR, "error_log.txt"), "a", encoding="utf-8") as f:
                f.write(f"--- {name} ---\\n{text}\\n")
        except OSError:
            pass
        try:
            from tkinter import Tk, messagebox
            r = Tk()
            r.withdraw()
            messagebox.showerror("Core Interpretation - error",
                                 f"{name} stopped with an error:\\n\\n{text[-1500:]}\\n"
                                 "(also written to error_log.txt next to CoreScribe.exe)")
            r.destroy()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
'''

ENV_EXAMPLE = """# Copy this file to a file named  .env  (in this same folder) and paste your key after the = sign.
# Get a free key at https://aistudio.google.com/apikey
GEMINI_API_KEY=paste-your-key-here
# Optional, used only for batch jobs if present (billed):
# GEMINI_PAID_API_KEY=
"""

README = """CoreScribe: AI Core-Photo Interpretation Workflow
=================================================

START HERE

1. If this is still inside the .zip: right-click the .zip, choose
   "Extract All...", and work in the extracted folder.

2. Gemini key (needed for the AI steps): copy ".env.example" in this folder,
   rename the copy to ".env", open it with Notepad and paste your key after
   GEMINI_API_KEY=   Free keys: https://aistudio.google.com/apikey
   Make sure Windows does not name it ".env.txt".

3. Double-click CoreScribe.exe. Windows may say "Windows protected your PC"
   because the program is not signed: choose More info > Run anyway.

4. Enter a project name and the folder it lives in, press
   "Create / check project", then run the steps in order. The user manual
   in this folder (a Word document) explains every step.

GOOD TO KNOW

- Keep CoreScribe.exe and the CoreScribe_files folder together. For the
  desktop, right-click CoreScribe.exe > Send to > Desktop (create shortcut).
- Put this folder somewhere you can write to (e.g. Documents), not in
  Program Files. Settings and the Gemini usage log are kept in CoreScribe_files.
- Keep your .env file to yourself: do not share this folder with the key in it.
- If a step stops with an error, the details are in error_log.txt here.

CoreScribe is free software under the GNU General Public License v3
(LICENSE.txt), without any warranty.
"""


def stage():
    shutil.rmtree(STAGE, ignore_errors=True)
    os.makedirs(STAGE)
    helpers = []
    for p in sorted(glob.glob(os.path.join(SRC, "core_*.py"))):      # core_ui, core_loader, core_welllogs ...
        shutil.copy(p, STAGE)
        helpers.append(os.path.basename(p)[:-3])
    print("Helper modules:", ", ".join(helpers))
    steps = {}
    for p in sorted(glob.glob(os.path.join(SRC, "*-*.py"))):
        base = os.path.basename(p)
        short = base.split("-", 1)[1][:-3]
        steps[short] = base
        shutil.copy(p, os.path.join(STAGE, PREFIX + short + ".py"))
    with open(os.path.join(STAGE, "core_build_info.py"), "w", encoding="utf-8") as f:
        f.write('"""Written by build_exe.py: original file names of the workflow scripts."""\n')
        f.write(f"STEP_FILES = {steps!r}\n")
    with open(os.path.join(STAGE, APP + ".py"), "w", encoding="utf-8") as f:
        f.write(LAUNCHER)
    icon = os.path.join(STAGE, "app.ico")
    try:
        from PIL import Image
        Image.open(os.path.join(SRC, "SplashImages", "AI icon.png")).save(
            icon, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (100, 100)])
    except Exception as e:
        print("No program icon:", e)
        icon = None
    return steps, icon


def nuitka(steps, icon, console):
    cmd = [sys.executable, "-m", "nuitka", "--standalone", "--mingw64", "--assume-yes-for-downloads",
           "--enable-plugin=tk-inter", f"--output-dir={OUT}", f"--output-filename={MAIN}.exe",
           "--include-module=core_build_info",
           # google.genai.types is one enormous generated file: as C it takes >20 min and runs the
           # compiler out of memory, so it goes in as Python bytecode (Google's code, not ours)
           "--noinclude-custom-mode=google.genai.types:bytecode",
           f"--windows-console-mode={'force' if console else 'disable'}",
           f"--include-data-files={os.path.join(SRC, 'Background_starter*.txt')}=./",
           f"--include-data-files={os.path.join(SRC, 'SplashImages', '*.png')}=SplashImages/",
           # pictures used as .jpeg: start page banner, movie title card, Step 8 splash
           *(f"--include-data-files={os.path.join(SRC, 'SplashImages', n)}=SplashImages/"
             for n in ("CoreScribeSplash_TopPage.jpeg", "CoreScribeSplash.jpeg", "CoreLogMovie.jpeg")),
           "--product-name=CoreScribe: AI Core-Photo Interpretation", f"--file-description={APP}",
           f"--product-version={VERSION}", f"--file-version={VERSION}"]
    cmd += [f"--include-module={PREFIX}{s}" for s in steps]
    if icon:
        cmd.append(f"--windows-icon-from-ico={icon}")
    if not console:
        cmd.append("--force-stderr-spec={PROGRAM_DIR}/../CoreScribe.err.txt")
    cmd.append(os.path.join(STAGE, APP + ".py"))
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    subprocess.run(cmd, cwd=STAGE, check=True)


def build_launcher(icon, target):
    """Compile launcher.c with the MinGW compiler Nuitka downloaded."""
    cache = os.environ.get("NUITKA_CACHE_DIR") or os.path.join(os.environ["LOCALAPPDATA"], "Nuitka", "Nuitka", "Cache")
    found = sorted(glob.glob(os.path.join(cache, "downloads", "gcc", "**", "mingw64", "bin", "gcc.exe"), recursive=True))
    if not found:
        raise SystemExit(f"No gcc.exe under {cache}: run the full build once so Nuitka downloads it.")
    gcc = found[-1]
    env = dict(os.environ, PATH=os.path.dirname(gcc) + os.pathsep + os.environ["PATH"])
    v = VERSION.replace(".", ",") + ",0"
    with open(os.path.join(STAGE, "launcher.rc"), "w", encoding="ascii") as f:
        if icon:
            f.write('1 ICON "app.ico"\n')
        f.write(f'1 VERSIONINFO FILEVERSION {v} PRODUCTVERSION {v}\nBEGIN\n BLOCK "StringFileInfo"\n BEGIN\n'
                f'  BLOCK "040904b0"\n  BEGIN\n   VALUE "FileDescription", "{APP}"\n   VALUE "ProductName", "{APP}"\n'
                f'   VALUE "FileVersion", "{VERSION}"\n   VALUE "ProductVersion", "{VERSION}"\n  END\n END\n'
                ' BLOCK "VarFileInfo"\n BEGIN\n  VALUE "Translation", 0x409, 1200\n END\nEND\n')
    subprocess.run([os.path.join(os.path.dirname(gcc), "windres.exe"), "launcher.rc", "launcher.res.o"],
                   cwd=STAGE, env=env, check=True)
    subprocess.run([gcc, "-municode", "-mwindows", "-O2", "-s", "-static", "-o", target,
                    os.path.join(ROOT, "launcher.c"), "launcher.res.o"], cwd=STAGE, env=env, check=True)


def finish(make_zip, icon):
    built = os.path.join(OUT, APP + ".dist")
    keep = {}                                    # a rebuild keeps the user's own files in dist
    for name in KEEP:
        p = os.path.join(DIST, name)
        if os.path.exists(p):
            with open(p, "rb") as f:
                keep[name] = f.read()
    shutil.rmtree(DIST, ignore_errors=True)
    shutil.copytree(built, os.path.join(DIST, FILES))
    build_launcher(icon, os.path.join(DIST, APP + ".exe"))
    shutil.copy(os.path.join(ROOT, "LICENSE"), os.path.join(DIST, "LICENSE.txt"))
    manuals = glob.glob(os.path.join(ROOT, "CoreScribe user manual v*.docx"))
    if len(manuals) != 1:
        raise SystemExit(f"Expected one 'CoreScribe user manual v*.docx' in {ROOT}, found {len(manuals)}")
    shutil.copy(manuals[0], DIST)
    with open(os.path.join(DIST, ".env.example"), "w", encoding="utf-8") as f:
        f.write(ENV_EXAMPLE)
    with open(os.path.join(DIST, "README.txt"), "w", encoding="utf-8") as f:
        f.write(README)
    if make_zip:                                 # zipped before your own files are put back
        z = shutil.make_archive(DIST, "zip", os.path.dirname(DIST), os.path.basename(DIST))
        print("Zip to share:", z)
    for name, data in keep.items():
        with open(os.path.join(DIST, name), "wb") as f:
            f.write(data)
    print("Program folder:", DIST)


def main():
    ap = argparse.ArgumentParser(description="Build CoreScribe.exe with Nuitka")
    ap.add_argument("--no-console", action="store_true", help="final build without the console window")
    ap.add_argument("--zip", action="store_true", help="also make dist\\CoreScribe.zip to share")
    a = ap.parse_args()
    steps, icon = stage()
    nuitka(steps, icon, console=not a.no_console)
    finish(a.zip, icon)


if __name__ == "__main__":
    main()
