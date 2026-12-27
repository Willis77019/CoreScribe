#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Startup   (Workflow home window - start here)
=============================================================================
Description:
    The home window of the AI core-photo interpretation workflow.

    - Landing page first: the CoreScribe banner, a start button, the feature
      list, author and licence (pictures in SplashImages:
      CoreScribeSplash_TopPage.jpeg and Start.png). Click the start button
      (or press Enter / Space) to open the workflow window below.

    - Project: enter a project name (e.g. the well) and where it lives.
      "Create / check project" makes the project folder and any missing
      subfolders (CoreBoxPhotos, CorePhotoStrips, CorePhotoTiles,
      CorePhotoJSON, OutPutTiles) and a Background.txt for Gemini, either
      copied from another project or from a starter template with [EDIT]
      marks for your formation: Background_starter.txt (clastic) or
      Background_starter_carbonate.txt (carbonate & evaporite).
    - Depth unit (ft or m) is kept per project in project_settings.json.
      With meters, tiles default to 0.2 m instead of 0.5 ft.
    - AI icon (bottom right of the Project box) opens a menu: edit
      Background.txt, Gemini models (choose the main and fallback models,
      list the models your key can use, and what to do when the daily quota
      runs out) and Gemini usage today / this month.
      The project is remembered for next time.
    - Steps: each step has a short description, a Run button and a link
      to its program file (opens it in VS Code, or Notepad).
      Each step opens with its own splash screen, and its folder dialogs
      open in this project's folders.

Usage:
    python 00-Startup.py
=============================================================================
"""

import os
import sys
import glob
import shutil
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox

import core_ui
import core_loader

HERE = core_loader.APP_DIR          # scripts' folder, or the .exe's folder when compiled
ENV_FILE = core_ui.ENV_FILE
BACKGROUND_STARTERS = {                     # key -> starter template for a new Background.txt
    "clastic": os.path.join(HERE, "Background_starter.txt"),
    "carbonate": os.path.join(HERE, "Background_starter_carbonate.txt"),
}

# (file name ending, title, short description, helper?)
STEPS = [
    ("CoreSegmentStitcher", "Core box photos -> named core strips",
     "Outline each core segment (4 corners, or extra edge points for bent core); segments are straightened "
     "and stacked into one strip per continuous interval.\n Name and depths are entered and checked as each strip "
     "is saved (a gap inside a box = two strips, e.g. box02a / box02b).", False),
    ("CorePhotoTiler", "Core strips -> short depth tiles (0.5 ft / 0.2 m)",
     "Checks photo strip name for evidence of discontinuities and depth typos (CorePhotoTiles), \n "
     "then cuts the strips into depth-named tiles with a manifest that keeps them in order.", False),
    ("CoreTileComposite", "Context pictures",
     "Builds images that combine each tile with the one above and below to provide AI call with context\n", True),
    ("CoreTileInterpreter", "Gemini call",
     "Sends one tile, its context picture and Background.txt to Gemini and shows the raw answer.\n", True),
    ("CoreTileReviewer", "Interpret & review tiles  (main step): ",
     "Gemini interprets each tile, user reviews and modifies, then has the option to \n Save, Resend to Gemini with comments, or Skip. "
     "Stop any time - It restarts at the first unsaved tile.\n Or 'Run unsupervised': Gemini interprets and saves "
     "every remaining tile with no review (marked 'not reviewed' for later checking).", False),
    ("CoreTileRenderer", "Build finished tiles",
     "Build finished tile with core photo and AI output in format for final output.", False),
    ("CoreLogPDF", "Print log (PDF)",
     "Compiles a continuous log for printed (.pdf) output in chosen page format.", False),
    ("CoreLogMovie", "Scrolling movie (MP4)",
     "Compiles a continuous log in video format for viewing in VLC Media Player app or similar.", False),
    ("CoreSummary", "Core summary (facies and analytics)",
     "Chat files: all tile records + a ready prompt, to paste into any AI chat (Claude, Gemini ...).\n "
     "Facies: Gemini proposes facies and a tile-by-tile list; you edit and resend, pick colours, then view a "
     "facies log.\n Analytics: facies/BI/process logs, ichnological diversity and sand trends, Markov "
     "transitions, entropy & Lempel-Ziv, all for any depth interval.", False),
]


# ----- landing page (shown first; the start button opens the workflow window) -----
SPLASH_DIR = os.path.join(HERE, "SplashImages")
LANDING_BANNER = os.path.join(SPLASH_DIR, "CoreScribeSplash_TopPage.jpeg")
LANDING_START = os.path.join(SPLASH_DIR, "Start.png")
LANDING_TITLE = "CoreScribe: Accelerate Core Description with AI."
LANDING_BULLETS = (
    "Document sedimentology and Ichnology in a structured format.",
    "Collect comprehensive written records with full editorial control.",
    "Rapidly test different facies assignment scenarios.",
    "Plot Facies logs, proportion statistics, and stratigraphic trends.",
    "Plot Ichnological diversity and genera occurrence patterns.",
    "Print comprehensive records to .pdf or video files.",
    "Import well logs and petrophysical data to quantify reservoir properties.",
    "Export records optimized for AI chat-based data interrogation.",
)
LANDING_AUTHOR = "Developed by Brian J. Willis: Willis Geoscience, Longmont CO, 80503."
LANDING_LINK = "www.linkedin.com/in/brian-willis-98488434"
LANDING_LICENSE = ("GNU General Public License v3",
                   ": Anyone can freely run, study, modify, and share provided that any distributed copies or "
                   "derivative works keep the original copyright notices and release their full source code under "
                   "the exact same license.")
BANNER_W, START_W = 640, 190            # display widths in pixels (scaled down on small screens)


class LandingPage:
    """Front page: banner, start button, feature list, author and licence. Clicking the start button
    (or pressing Enter / Space) clears it and calls on_start()."""
    def __init__(self, root, on_start):
        self.root, self.on_start = root, on_start
        root.title("CoreScribe")
        bg = "white"
        root.configure(bg=bg)
        scale = min(1.0, (root.winfo_screenwidth() - 60) / (BANNER_W + START_W + 60),
                    (root.winfo_screenheight() - 120) / 640)
        self.frame = f = tk.Frame(root, bg=bg, padx=int(24 * scale), pady=int(16 * scale))
        f.pack(fill="both", expand=True)

        top = tk.Frame(f, bg=bg)
        top.pack(fill="x")
        self.banner = self.load_image(LANDING_BANNER, int(BANNER_W * scale), trim=True)
        if self.banner:
            tk.Label(top, image=self.banner, bg=bg).pack(side=tk.LEFT, anchor="s")
        else:
            tk.Label(top, text="CoreScribe", font=("Arial", 40, "bold"), bg=bg).pack(side=tk.LEFT, anchor="s")
        self.start_img = self.load_image(LANDING_START, int(START_W * scale), trim=True)
        self.start_dim = self.load_image(LANDING_START, int(START_W * scale), trim=True, dim=True)
        if self.start_img:
            btn = tk.Label(top, image=self.start_img, bg=bg, cursor="hand2")
            btn.bind("<ButtonPress-1>", lambda e: btn.config(image=self.start_dim or self.start_img))
            btn.bind("<ButtonRelease-1>", lambda e: self.start())
        else:
            btn = tk.Button(top, text="Start", font=("Arial", 16, "bold"), fg="white", bg="#c62828",
                            width=8, command=self.start)
        btn.pack(side=tk.RIGHT, padx=(int(20 * scale), 0))

        size = lambda n: max(8, round(n * scale))
        tk.Label(f, text=LANDING_TITLE, font=("Calibri", size(15), "bold"), bg=bg, anchor="w"
                 ).pack(fill="x", pady=(int(12 * scale), 2))
        for b in LANDING_BULLETS:
            tk.Label(f, text="\u2022   " + b, font=("Calibri", size(14)), bg=bg, anchor="w", justify="left"
                     ).pack(fill="x", padx=(int(26 * scale), 0))
        foot = tk.Frame(f, bg=bg)
        foot.pack(fill="x", padx=(int(26 * scale), 0), pady=(int(14 * scale), 0))
        tk.Label(foot, text=LANDING_AUTHOR, font=("Calibri", size(11)), bg=bg, anchor="w").pack(fill="x")
        link = tk.Label(foot, text=LANDING_LINK, font=("Calibri", size(11), "underline"), fg="#0563c1", bg=bg,
                        anchor="w", cursor="hand2")
        link.pack(fill="x")
        link.bind("<Button-1>", lambda e: __import__("webbrowser").open("https://" + LANDING_LINK))
        lic = tk.Text(foot, font=("Calibri", size(10)), bg=bg, relief="flat", wrap="word", height=2, width=1,
                      highlightthickness=0, borderwidth=0, cursor="arrow")
        lic.tag_configure("b", font=("Calibri", size(10), "bold"))
        lic.insert("1.0", LANDING_LICENSE[0], "b")
        lic.insert("end", LANDING_LICENSE[1])
        lic.config(state="disabled")
        lic.pack(fill="x")

        root.bind("<Return>", lambda e: self.start())
        root.bind("<space>", lambda e: self.start())
        root.update_idletasks()              # the licence (2 lines) wraps to the banner row's width
        w, h = f.winfo_reqwidth(), f.winfo_reqheight()
        root.geometry(f"+{max(0, (root.winfo_screenwidth() - w) // 2)}+"
                      f"{max(0, (root.winfo_screenheight() - h) // 2 - 30)}")

    @staticmethod
    def load_image(path, width, trim=False, dim=False):
        """The picture as a Tk image `width` pixels wide (None if it cannot be loaded). trim: cut away the
        white or transparent margins; dim: a slightly darker copy (the pressed start button)."""
        try:
            from PIL import Image, ImageTk, ImageOps, ImageEnhance
            img = Image.open(path).convert("RGBA")
            if trim:
                alpha = img.getchannel("A").point(lambda v: 255 if v > 10 else 0)
                ink = ImageOps.invert(img.convert("L")).point(lambda v: 255 if v > 12 else 0)
                from PIL import ImageChops
                box = ImageChops.multiply(alpha, ink).getbbox()
                if box:
                    img = img.crop(box)
            img = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
            if dim:
                rgb = ImageEnhance.Brightness(img.convert("RGB")).enhance(0.8)
                rgb.putalpha(img.getchannel("A"))
                img = rgb
            flat = Image.new("RGBA", img.size, (255, 255, 255, 255))   # Tk shows soft edges best on the page colour
            flat.alpha_composite(img)
            return ImageTk.PhotoImage(flat.convert("RGB"))
        except Exception as e:
            print(f"  landing page: could not load {os.path.basename(path)}: {e}")
            return None

    def start(self):
        if self.frame is None:
            return
        for k in ("<Return>", "<space>"):
            self.root.unbind(k)
        self.frame.destroy()
        self.frame = None
        self.root.configure(bg="SystemButtonFace")
        self.on_start()


def script_path(name):
    """The file in this folder ending in '-<name>.py' (any step number); compiled: its file name."""
    return core_loader.script_file(name)


def write_starter_background(dest, unit, kind="clastic"):
    """Copy a Background starter (kind: 'clastic' or 'carbonate'); for meter
    projects, swap the half-foot wording for 20 cm."""
    with open(BACKGROUND_STARTERS[kind], encoding="utf-8") as f:
        text = f.read()
    if unit == "m":
        for a, b in (("152 mm (half-foot)", "200 mm (20 cm)"),
                     ("0.5-foot (half-foot)", "0.2-meter (20 cm)"), ("half-foot", "20 cm"),
                     ("0.5-foot", "0.2-meter")):
            text = text.replace(a, b)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(text)


def open_in_editor(path):
    """Open a program file for reading: VS Code if available, else Notepad."""
    code = shutil.which("code")
    if code:
        subprocess.Popen([code, path])
    else:
        subprocess.Popen(["notepad.exe", path])


class StartupApp:
    def __init__(self, root):
        self.root = root
        root.title("CoreScribe: AI Core-Photo Interpretation Workflow")
        settings = core_ui.load_settings()
        self.name = tk.StringVar(value=settings.get("project_name", ""))
        self.parent = tk.StringVar(value=settings.get("parent_dir", os.path.dirname(
            core_loader.HOME_DIR if core_loader.FROZEN else HERE)))
        self.unit = tk.StringVar(value="ft")
        self.status = tk.StringVar(value="")
        self.path_text = tk.StringVar(value="")
        self.name.trace_add("write", self.refresh)
        self.parent.trace_add("write", self.refresh)

        # Everything sits in a scrollable area, so the window also works on short laptop screens
        self.canvas = tk.Canvas(root, highlightthickness=0)
        self.vbar = tk.Scrollbar(root, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side=tk.LEFT, fill="both", expand=True)
        body = tk.Frame(self.canvas)
        self.body_id = self.canvas.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda e: self.update_scroll())
        self.canvas.bind("<Configure>", lambda e: (
            self.canvas.itemconfigure(self.body_id, width=max(e.width, body.winfo_reqwidth())),
            self.update_scroll()))
        root.bind_all("<MouseWheel>", self.on_wheel)
        self.body = body

        tk.Label(body, text="CoreScribe: AI Core-Photo Interpretation Workflow", font=("Arial", 17, "bold")
                 ).pack(anchor="w", padx=16, pady=(12, 0))
        tk.Label(body, text="Sedimentary facies, fossils & ichnology from core photos, with Gemini and you in the loop",
                 fg="#555555").pack(anchor="w", padx=16)

        # ----- project -----
        pf = tk.LabelFrame(body, text=" Project ", font=("Arial", 11, "bold"), padx=10, pady=6)
        pf.pack(fill="x", padx=16, pady=10)
        tk.Label(pf, text="Project name").grid(row=0, column=0, sticky="w")
        tk.Entry(pf, textvariable=self.name, width=30).grid(row=0, column=1, sticky="w", padx=6)
        uf = tk.Frame(pf)
        uf.grid(row=0, column=3, sticky="w", padx=(12, 0))
        tk.Label(uf, text="Depth unit").pack(side=tk.LEFT)
        tk.OptionMenu(uf, self.unit, "ft", "m", command=lambda *_: self.save_unit()).pack(side=tk.LEFT, padx=4)
        tk.Label(pf, text="Location (parent folder)").grid(row=1, column=0, sticky="w")
        tk.Entry(pf, textvariable=self.parent, width=60).grid(row=1, column=1, sticky="w", padx=6)
        tk.Button(pf, text="Browse...", command=self.browse).grid(row=1, column=2, padx=4)
        tk.Label(pf, text="Project folder").grid(row=2, column=0, sticky="w")
        link = tk.Label(pf, textvariable=self.path_text, fg="blue", cursor="hand2", font=("Arial", 10, "underline"))
        link.grid(row=2, column=1, columnspan=2, sticky="w", padx=6)
        link.bind("<Button-1>", lambda e: self.open_project_folder())
        tk.Button(pf, text="Create / check project", font=("Arial", 10, "bold"),
                  command=self.create_project).grid(row=0, column=2, padx=4)
        tk.Label(pf, textvariable=self.status, justify="left", font=("Consolas", 9)
                 ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))
        # bottom right: "Edit background" button, then the AI icon (menu with Background.txt, Gemini models and usage)
        corner = tk.Frame(pf)
        corner.grid(row=3, column=3, sticky="se")
        tk.Button(corner, text="Edit background", command=self.open_background
                  ).pack(side=tk.LEFT, padx=(0, 8), anchor="s")
        self.ai_icon = self.load_icon(os.path.join(HERE, "SplashImages", "AI icon.png"), 44)
        if self.ai_icon:
            ai_btn = tk.Label(corner, image=self.ai_icon, cursor="hand2")
        else:
            ai_btn = tk.Label(corner, text=" AI ▾ ", font=("Arial", 11, "bold"), fg="white", bg="#3a5fcd",
                              cursor="hand2")
        ai_btn.pack(side=tk.LEFT, anchor="s")
        ai_btn.bind("<Button-1>", lambda e: (self.hide_tip(), self.show_ai_menu(e.widget)))
        self.add_tooltip(ai_btn, "Background edit & Gemini settings")
        pf.grid_columnconfigure(3, weight=1)

        # ----- steps -----
        sf = tk.LabelFrame(body, text=" Workflow steps ", font=("Arial", 11, "bold"), padx=10, pady=6)
        sf.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        r = 0
        for name, title, desc, helper in STEPS:
            path = script_path(name)
            fname = os.path.basename(path) if path else f"{name}.py  (NOT FOUND)"
            num = core_ui.step_names(path)[0].replace("Step ", "") if path else "?"
            colour = "#777777" if helper else "black"
            tk.Button(sf, text=f"Run {num}", width=7, state="normal" if path else "disabled",
                      command=lambda p=path, n=name: self.run(p, n)).grid(row=r, column=0, rowspan=2, sticky="n", pady=4)
            tk.Label(sf, text=title, font=("Arial", 11, "bold"), fg=colour
                     ).grid(row=r, column=1, sticky="w", padx=8, pady=(4, 0))
            if not core_loader.FROZEN:           # the compiled program has no code files to open
                fl = tk.Label(sf, text=fname, fg="blue", cursor="hand2", font=("Arial", 9, "underline"))
                fl.grid(row=r, column=2, sticky="e", padx=6, pady=(4, 0))
                if path:
                    fl.bind("<Button-1>", lambda e, p=path: open_in_editor(p))
            if helper:
                desc += "  (Runs automatically inside the review step - run alone only to test.)"
            tk.Label(sf, text=desc, wraplength=720, justify="left", fg=colour
                     ).grid(row=r + 1, column=1, columnspan=2, sticky="w", padx=8, pady=(0, 6))
            r += 2
        sf.grid_columnconfigure(1, weight=1)
        tk.Label(body, text="Typical order:  stitch -> tile -> interpret & review (repeat until done) -> PDF and/or movie.\n"
                            + ("Each step starts with a splash screen." if core_loader.FROZEN else
                               "Blue file names open the program code; each step starts with a splash screen."),
                 fg="#555555", justify="left").pack(anchor="w", padx=16, pady=(0, 10))
        self.refresh()
        self.fit_to_screen()

    # ----- scrolling -----
    def fit_to_screen(self):
        """Open at full size if it fits, otherwise as tall as the screen allows (then scroll)."""
        self.root.update_idletasks()
        w = self.body.winfo_reqwidth() + self.vbar.winfo_reqwidth()
        h = self.body.winfo_reqheight()
        max_h = self.root.winfo_screenheight() - 90          # room for the taskbar and title bar
        self.root.geometry(f"{min(w, self.root.winfo_screenwidth() - 20)}x{min(h, max_h)}+10+10")

    def update_scroll(self):
        """Show the scrollbar only when the content is taller than the window."""
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        needed = self.body.winfo_reqheight() > self.canvas.winfo_height() + 1
        if needed and not self.vbar.winfo_ismapped():
            self.vbar.pack(side=tk.RIGHT, fill="y", before=self.canvas)
        elif not needed and self.vbar.winfo_ismapped():
            self.vbar.pack_forget()
            self.canvas.yview_moveto(0)

    def on_wheel(self, event):
        if self.vbar.winfo_ismapped():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")

    # ----- project helpers -----
    def project_path(self):
        name, parent = self.name.get().strip(), self.parent.get().strip()
        return os.path.normpath(os.path.join(parent, name)) if name and parent else ""

    def browse(self):
        d = filedialog.askdirectory(title="Folder that holds (or will hold) the project folder",
                                    initialdir=self.parent.get() or HERE)
        if d:
            self.parent.set(os.path.normpath(d))

    def refresh(self, *_):
        p = self.project_path()
        self.path_text.set(p or "(enter a name and a location)")
        if not p:
            self.status.set("")
            return
        if not os.path.isdir(p):
            self.status.set("New project - press 'Create / check project' to make its folders.")
            return
        if os.path.exists(os.path.join(p, core_ui.PROJECT_SETTINGS_FILE)):
            self.unit.set(core_ui.depth_unit(p))
        lines = []
        for sub in core_ui.PROJECT_SUBFOLDERS:
            d = os.path.join(p, sub)
            if not os.path.isdir(d):
                lines.append(f"  missing  {sub}")
                continue
            if sub == "CorePhotoTiles":
                n = len(glob.glob(os.path.join(d, "*.jpg")))
                extra = f"{n} tiles" + ("" if os.path.exists(os.path.join(d, "tile_manifest.csv")) else ", no manifest")
            elif sub == "CorePhotoJSON":
                extra = f"{len(glob.glob(os.path.join(d, '*.json')))} saved records"
            else:
                extra = f"{len(os.listdir(d))} files"
            lines.append(f"  ok       {sub:<16} {extra}")
        bg = os.path.exists(os.path.join(p, "Background.txt"))
        lines.append(f"  {'ok      ' if bg else 'missing '} Background.txt")
        lines.append(f"  {'ok      ' if os.path.exists(ENV_FILE) else 'missing '} Gemini key file (.env in "
                     f"{os.path.basename(os.path.dirname(ENV_FILE))})")
        self.status.set("\n".join(lines))

    def create_project(self):
        p = self.project_path()
        if not p:
            messagebox.showwarning("Project", "Enter a project name and a location first.")
            return
        for sub in core_ui.PROJECT_SUBFOLDERS:
            os.makedirs(os.path.join(p, sub), exist_ok=True)
        bg = os.path.join(p, "Background.txt")
        if not os.path.exists(bg):
            kind = self.ask_choice(
                "Background.txt",
                "This project has no Background.txt (Gemini's standing instructions).\n"
                "Start from a template (then edit the [EDIT] lines for your formation), "
                "or copy one from another project.",
                [("clastic", "Clastic template (sandstone, mudstone, coal ...)"),
                 ("carbonate", "Carbonate & evaporite template (limestone, dolomite, anhydrite, salt ...)"),
                 ("copy", "Copy a Background.txt from another project ...")])
            src = None
            if kind == "copy":
                src = filedialog.askopenfilename(title="Pick a Background.txt to copy",
                                                 initialdir=self.parent.get(), filetypes=[("Text", "*.txt")])
            if src:
                shutil.copy(src, bg)
            else:
                write_starter_background(bg, self.unit.get(), kind if kind in BACKGROUND_STARTERS else "clastic")
                core_ui.edit_text_file(bg, parent=self.root)
        core_ui.save_settings({"project_name": self.name.get().strip(),
                               "parent_dir": self.parent.get().strip(), "project_dir": p})
        self.save_unit()
        self.refresh()

    def ask_choice(self, title, text, options):
        """Dialog with one button per (key, label); returns the chosen key (None if closed)."""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.attributes('-topmost', True)
        win.resizable(False, False)
        tk.Label(win, text=text, justify="left", wraplength=520, font=("Arial", 11)).pack(padx=16, pady=(14, 8))
        answer = {'key': None}

        def pick(key):
            answer['key'] = key
            win.destroy()
        for key, label in options:
            tk.Button(win, text=label, font=("Arial", 11), anchor="w", width=60,
                      command=lambda k=key: pick(k)).pack(padx=16, pady=3)
        tk.Frame(win, height=10).pack()
        win.grab_set()
        self.root.wait_window(win)
        return answer['key']

    def save_unit(self):
        """Remember the depth unit in the project folder (if it exists)."""
        p = self.project_path()
        if not (p and os.path.isdir(p)):
            return
        old = core_ui.load_project_settings(p).get("depth_unit")
        new = self.unit.get()
        if old and old != new and glob.glob(os.path.join(p, "CorePhotoTiles", "*.jpg")):
            if not messagebox.askyesno("Depth unit", f"This project already has tiles cut in {old}.\n"
                                       f"Change the project's depth unit to {new}?"):
                self.unit.set(old)
                return
        core_ui.set_project_setting("depth_unit", new, project=p)

    def open_project_folder(self):
        p = self.project_path()
        if p and os.path.isdir(p):
            os.startfile(p)

    @staticmethod
    def load_icon(path, size):
        """The icon as a Tk image, size x size pixels (None if it cannot be loaded)."""
        try:
            from PIL import Image, ImageTk
            img = Image.open(path).convert("RGBA")
            img.thumbnail((size, size), Image.LANCZOS)
            return ImageTk.PhotoImage(img)
        except Exception:
            return None

    def add_tooltip(self, widget, text, delay=400):
        """Show a small note beside the widget while the mouse rests on it."""
        self.tip = None
        self.tip_job = None

        def show():
            self.tip_job = None
            self.tip = tk.Toplevel(widget)
            self.tip.wm_overrideredirect(True)
            self.tip.attributes('-topmost', True)
            tk.Label(self.tip, text=text, bg="#ffffe0", relief="solid", borderwidth=1,
                     font=("Arial", 9), padx=6, pady=2).pack()
            self.tip.update_idletasks()
            x = widget.winfo_rootx() - self.tip.winfo_reqwidth() - 6     # left of the icon (it sits at the right edge)
            y = widget.winfo_rooty() + (widget.winfo_height() - self.tip.winfo_reqheight()) // 2
            self.tip.wm_geometry(f"+{max(x, 0)}+{y}")

        def enter(_):
            self.hide_tip()
            self.tip_job = widget.after(delay, show)
        widget.bind("<Enter>", enter, add="+")
        widget.bind("<Leave>", lambda e: self.hide_tip(), add="+")

    def hide_tip(self):
        if getattr(self, "tip_job", None):
            self.root.after_cancel(self.tip_job)
            self.tip_job = None
        if getattr(self, "tip", None):
            self.tip.destroy()
            self.tip = None

    def show_ai_menu(self, widget):
        """Pop up the Background / Gemini menu under the AI icon (built fresh so usage is current)."""
        g = core_ui.gemini_settings()
        (_, today), _, (_, month), _ = core_ui.usage_periods()
        menu = tk.Menu(self.root, tearoff=0, font=("Arial", 10))
        menu.add_command(label="Edit Background.txt  (Gemini's standing instructions)",
                         command=self.open_background)
        menu.add_separator()
        menu.add_command(label=f"Gemini models:  main {g['model']},  fallback {g['fallback'] or '(none)'},  "
                               f"thinking {g['thinking_level']},  temperature {g['temperature']:g}  ...",
                         command=self.open_models)
        menu.add_command(label=f"    daily quota used up: {core_ui.QUOTA_POLICY_TEXT[g['on_daily_quota']]}",
                         command=self.open_models)
        menu.add_command(label=f"    API key: {core_ui.KEY_MODE_SHORT[g['key_mode']]}", command=self.open_models)
        menu.add_separator()
        menu.add_command(label=f"Gemini usage today: {core_ui.usage_line(today)}", command=self.open_models)
        menu.add_command(label=f"    this month: {core_ui.usage_line(month)}  (est. paid-tier cost)",
                         command=self.open_models)
        x, y = widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height()
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def open_models(self):
        try:
            from core_loader import load
            interpreter = load("CoreTileInterpreter")
        except Exception as e:
            messagebox.showerror("Gemini models", f"Could not load the Gemini tools:\n{e}")
            return
        interpreter.model_settings_dialog(self.root)

    def open_background(self):
        bg = os.path.join(self.project_path(), "Background.txt")
        if os.path.exists(bg):
            core_ui.edit_text_file(bg, parent=self.root)
        else:
            messagebox.showinfo("Background.txt", "No Background.txt yet - press 'Create / check project'.")

    # ----- running steps -----
    def run(self, path, name):
        p = self.project_path()
        if not (p and os.path.isdir(p)):
            if not messagebox.askyesno("No project", "No project folder is set up yet.\nRun the step anyway?"):
                return
        else:
            core_ui.save_settings({"project_name": self.name.get().strip(),
                                   "parent_dir": self.parent.get().strip(), "project_dir": p})
        env = dict(os.environ, CORE_PROJECT_DIR=p if p and os.path.isdir(p) else "")
        # The step runs on its own: this window stays open (messages appear in the console).
        if core_loader.FROZEN:     # compiled: start this same .exe again, told which step to run
            subprocess.Popen([core_loader.EXE_PATH, "--step", name], cwd=HERE, env=env)
        else:                      # same Python as this window, from this folder so the scripts find each other
            subprocess.Popen([sys.executable, path], cwd=HERE, env=env)
        self.root.after(3000, self.refresh)


def main():
    # Every start of the program begins on the free key: a 'paid' or 'free, then paid' choice
    # (Gemini models window) lasts only until the program is closed.
    if core_ui.gemini_settings()["key_mode"] != "free":
        core_ui.save_gemini_settings({"key_mode": "free"})
    root = tk.Tk()
    LandingPage(root, lambda: StartupApp(root))
    root.mainloop()


if __name__ == "__main__":
    main()
