# coding: utf-8
"""
=============================================================================
Core UI helpers   (helper - not run on its own)
=============================================================================
Description:
    Small pieces shared by all the workflow steps:

    show_splash(...)  The opening "splash screen" of every step: a picture
                      plus a description of what the step does. Start goes
                      on into the program, Cancel quits it.
                      Pictures go in the SplashImages folder next to the
                      scripts, named after the script without its number,
                      e.g. SplashImages/CoreTileReviewer.png (or .jpg).
                      Until a picture is there, a grey placeholder says
                      which file name to use.

    start_dir(sub)    The folder a step's folder dialog opens in: the
                      current project's subfolder (e.g. CorePhotoTiles), so
                      you only need to click "Select Folder". The project
                      is the one chosen in 00-Startup.py.

    depth_unit()      The project's depth unit, 'ft' or 'm' (set in
                      00-Startup.py). default_tile_length() is 0.5 ft or
                      0.2 m to match.

    The current project is remembered in startup_settings.json next to the
    scripts (written by 00-Startup.py). Settings that belong to one project
    (depth unit, strip base name) are kept in project_settings.json in the
    project folder.
=============================================================================
"""

import os
import json

import core_loader

# Development: the scripts' folder. Compiled .exe: the folder of the .exe (settings, the
# usage log and the pictures sit next to it).
HERE = core_loader.APP_DIR
# The Gemini key file: CoreInterpretation\.env (one level above the scripts) in development,
# next to the .exe when compiled.
ENV_FILE = os.path.join(core_loader.HOME_DIR, ".env")
SETTINGS_FILE = os.path.join(HERE, "startup_settings.json")
SPLASH_FOLDER = os.path.join(HERE, "SplashImages")
SPLASH_MAX_IMAGE = (520, 520)     # largest picture size on the splash screen (pixels)

# The project folders every step expects (created by 00-Startup.py)
PROJECT_SUBFOLDERS = ["CoreBoxPhotos", "CorePhotoStrips", "CorePhotoTiles", "CorePhotoJSON", "OutPutTiles"]


# ---------- current project ----------
def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    """Update (merge) the shared settings; keys not given are kept."""
    merged = load_settings()
    merged.update(settings)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2)


# ---------- Gemini model choice (shared by all projects; set on the Startup window) ----------
DEFAULT_GEMINI = {
    "model": "gemini-4-hydrogen",          # main model
    "fallback": "gemini-3.5-flash-lite",   # used when the main model's daily free quota is gone
    "on_daily_quota": "ask",               # 'ask' | 'switch' | 'stop'
    "thinking_level": "default",           # 'default' (the model's own) | minimal | low | medium | high
    "temperature": 0.4,                    # 0 = most literal; 0.3-0.5 helps visual pattern matching
    "key_mode": "free",                    # 'free' | 'free_then_paid' | 'paid'  (which API key to use)
}
KEY_MODE_TEXT = {
    "free": "free key only (offer the paid key when the free quota runs out)",
    "free_then_paid": "free key until its daily quota runs out, then the paid key automatically",
    "paid": "paid key all the time (billed)",
}
KEY_MODE_SHORT = {"free": "free", "free_then_paid": "free, then paid", "paid": "PAID (billed)"}
TEMPERATURE_RANGE = (0.0, 2.0)
QUOTA_POLICY_TEXT = {
    "ask": "ask me before switching to the fallback",
    "switch": "switch to the fallback automatically",
    "stop": "never switch - stop and wait for tomorrow",
}
THINKING_LEVELS = ("default", "minimal", "low", "medium", "high", "xhigh")


def gemini_settings():
    g = dict(DEFAULT_GEMINI)
    g.update({k: v for k, v in load_settings().get("gemini", {}).items() if v is not None})
    if g["on_daily_quota"] not in QUOTA_POLICY_TEXT:
        g["on_daily_quota"] = "ask"
    if g["key_mode"] not in KEY_MODE_TEXT:
        g["key_mode"] = "free"
    if g["thinking_level"] not in THINKING_LEVELS:
        g["thinking_level"] = "default"
    try:
        t = float(g["temperature"])
        g["temperature"] = t if TEMPERATURE_RANGE[0] <= t <= TEMPERATURE_RANGE[1] else DEFAULT_GEMINI["temperature"]
    except (TypeError, ValueError):
        g["temperature"] = DEFAULT_GEMINI["temperature"]
    return g


def save_gemini_settings(g):
    merged = load_settings().get("gemini", {})
    merged.update(g)
    save_settings({"gemini": merged})


# ---------- Gemini token usage and estimated cost ----------
# Every successful Gemini call adds one line to this CSV (open it in Excel if you like).
USAGE_FILE = os.path.join(HERE, "gemini_usage.csv")
USAGE_FIELDS = ["time", "model", "project", "step", "input_tokens", "cached_tokens",
                "output_tokens", "thinking_tokens"]
# Paid-tier prices in US$ per 1 million tokens. Edit them in the Gemini models window
# (saved in startup_settings.json); models without a price show cost as "?".
DEFAULT_PRICES = {
    "gemini-4-hydrogen": {"input": 1.50, "cached": 0.075, "output": 7.50},
}


def model_prices():
    prices = {k: dict(v) for k, v in DEFAULT_PRICES.items()}
    prices.update(load_settings().get("gemini", {}).get("prices", {}))
    return prices


def record_usage(model, response):
    """Append the token counts of one Gemini answer to USAGE_FILE. Never raises."""
    try:
        import csv, sys, datetime
        u = getattr(response, "usage_metadata", None)
        if u is None:
            return
        n = lambda name: int(getattr(u, name, 0) or 0)
        # e.g. "05-CoreTileReviewer" (the compiled program sets CORE_STEP, as argv[0] is the .exe)
        step = os.environ.get("CORE_STEP") or os.path.splitext(os.path.basename(sys.argv[0] or ""))[0]
        row = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "model": model,
               "project": os.path.basename(project_dir()), "step": step,
               "input_tokens": n("prompt_token_count"), "cached_tokens": n("cached_content_token_count"),
               "output_tokens": n("candidates_token_count"), "thinking_tokens": n("thoughts_token_count")}
        new = not os.path.exists(USAGE_FILE)
        with open(USAGE_FILE, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=USAGE_FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)
    except Exception as e:                       # usage logging must never stop the work
        print(f"  (could not log Gemini usage: {e})")


BATCH_SUFFIX = " (batch)"       # usage rows of batch jobs: model name + this suffix
BATCH_DISCOUNT = 0.5            # batch jobs cost this fraction of the normal price


def call_cost(row, prices=None):
    """Estimated paid-tier US$ for one usage row, or None if the model has no price."""
    model, factor = row["model"], 1.0
    if model.endswith(BATCH_SUFFIX):
        model, factor = model[:-len(BATCH_SUFFIX)], BATCH_DISCOUNT
    p = (prices or model_prices()).get(model)
    if not p:
        return None
    inp, cached = int(row["input_tokens"]), int(row["cached_tokens"])
    out = int(row["output_tokens"]) + int(row["thinking_tokens"])   # thinking is billed as output
    return factor * (max(0, inp - cached) * p.get("input", 0) + cached * p.get("cached", 0)
                     + out * p.get("output", 0)) / 1_000_000


def usage_summary(since=None):
    """Totals per model since a datetime (None = all). Returns
    {model: {'calls','input','cached','output','cost' (None if unpriced)}}."""
    import csv, datetime
    out = {}
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except OSError:
        return out
    prices = model_prices()
    for r in rows:
        try:
            if since and datetime.datetime.fromisoformat(r["time"]) < since:
                continue
            s = out.setdefault(r["model"], {"calls": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0})
            s["calls"] += 1
            s["input"] += int(r["input_tokens"])
            s["cached"] += int(r["cached_tokens"])
            s["output"] += int(r["output_tokens"]) + int(r["thinking_tokens"])
            c = call_cost(r, prices)
            s["cost"] = None if c is None or s["cost"] is None else s["cost"] + c
        except (KeyError, ValueError):
            continue
    return out


def usage_periods():
    """[(label, since datetime or None)] used by the usage displays."""
    import datetime
    now = datetime.datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [("Today", today), ("Last 7 days", today - datetime.timedelta(days=6)),
            ("This month", today.replace(day=1)), ("All time", None)]


def fmt_cost(c):
    """US$ with enough decimals that small amounts do not show as 0.00."""
    return f"{c:.2f}" if c >= 1 or c == 0 else f"{c:.3f}" if c >= 0.001 else "<0.001"


def fmt_tokens(n):
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def usage_line(since):
    """'12 calls, 1.20M tokens, ~$0.85' (cost '+?' when some models have no price)."""
    s = usage_summary(since)
    if not s:
        return "no calls"
    calls = sum(v["calls"] for v in s.values())
    tokens = sum(v["input"] + v["output"] for v in s.values())
    costs = [v["cost"] for v in s.values()]
    known = sum(c for c in costs if c is not None)
    cost = "~$" + fmt_cost(known) + (" + ?" if None in costs else "")
    return f"{calls} calls, {fmt_tokens(tokens)} tokens, {cost}"


def project_dir():
    """The current project folder: set by 00-Startup.py (environment
    variable when it runs a step, otherwise the remembered setting)."""
    d = os.environ.get("CORE_PROJECT_DIR") or load_settings().get("project_dir", "")
    return d if d and os.path.isdir(d) else ""


def start_dir(sub=""):
    """Where a folder dialog should open: project/sub if it exists."""
    p = project_dir()
    if p and sub and os.path.isdir(os.path.join(p, sub)):
        return os.path.join(p, sub)
    return p or None


PHOTO_TYPES = ("Photos", "*.jpg *.jpeg *.png *.tif *.tiff")
TILE_FOLDER_TYPES = ("Tile folder files", "*.csv *.jpg *.jpeg *.png")


def ask_folder(title, sub="", filetypes=None, parent=None):
    """Pick a folder by clicking any file in it. Unlike the Windows folder
    picker (which shows only subfolders), this window shows the files, so you
    can see you are in the right folder. Returns the folder, or "" if cancelled."""
    from tkinter import filedialog
    types = ([filetypes] if filetypes else []) + [("All files", "*.*")]
    f = filedialog.askopenfilename(title=f"{title}  -  click any file in it, then Open",
                                   initialdir=start_dir(sub), filetypes=types, parent=parent)
    return os.path.dirname(f) if f else ""


# ---------- per-project settings (project_settings.json in the project folder) ----------
PROJECT_SETTINGS_FILE = "project_settings.json"

# Depth units: feet or meters. The nominal tile length (Step 2 default, and the
# length drawn at full height by the renderer) follows the unit:
# half a foot, or 20 cm.
UNIT_WORDS = {"ft": "feet", "m": "meters"}
DEFAULT_TILE_LENGTH = {"ft": 0.5, "m": 0.2}


def _project_settings_path(project=None):
    p = project or project_dir()
    return os.path.join(p, PROJECT_SETTINGS_FILE) if p else ""


def load_project_settings(project=None):
    path = _project_settings_path(project)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def set_project_setting(key, value, project=None):
    """Remember one value for the current (or given) project."""
    path = _project_settings_path(project)
    if not path:
        return
    s = load_project_settings(project)
    s[key] = value
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)


def depth_unit(project=None):
    """'ft' or 'm' - chosen in 00-Startup.py; feet if never set."""
    u = load_project_settings(project).get("depth_unit", "ft")
    return u if u in UNIT_WORDS else "ft"


def default_tile_length(unit=None):
    return DEFAULT_TILE_LENGTH[unit or depth_unit()]


# ---------- splash screen ----------
def step_names(script_file):
    """'...\\05-CoreTileReviewer.py' -> ('Step 5', 'CoreTileReviewer').
    The step number comes from the file name, so renumbering needs no code change."""
    base = os.path.splitext(os.path.basename(script_file))[0]
    if base.startswith(core_loader.FROZEN_PREFIX):      # compiled: wcp_CoreTileReviewer -> 05-CoreTileReviewer
        short = base[len(core_loader.FROZEN_PREFIX):]
        base = os.path.splitext(core_loader.step_files().get(short, short))[0]
    if "-" in base:
        num, name = base.split("-", 1)
        return f"Step {num.lstrip('0') or '0'}", name
    return "Workflow step", base


def show_splash(script_file, title, text):
    """Show the splash screen. Returns True for Start, False for Cancel/close.
    script_file: the calling script's __file__; title: one line; text: the description."""
    import tkinter as tk
    from PIL import Image, ImageTk, ImageDraw, ImageFont
    step, image_name = step_names(script_file)

    root = tk.Tk()
    root.title(f"{step} - {title}")
    root.configure(bg="white")
    root.attributes('-topmost', True)
    root.after(300, lambda: root.attributes('-topmost', False))

    # Picture (or a placeholder that names the file to add)
    img = None
    for ext in (".png", ".jpg", ".jpeg"):
        path = os.path.join(SPLASH_FOLDER, image_name + ext)
        if os.path.exists(path):
            img = Image.open(path).convert("RGB")
            img.thumbnail(SPLASH_MAX_IMAGE, Image.Resampling.LANCZOS)
            break
    if img is None:
        img = Image.new("RGB", (360, 360), (225, 225, 225))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 359, 359], outline=(150, 150, 150), width=3)
        try:
            f = ImageFont.truetype("arial.ttf", 22)
        except OSError:
            f = ImageFont.load_default()
        d.multiline_text((24, 110), f"Graphic to come:\n\nSplashImages\\\n{image_name}.png\n\n"
                         f"(any size; shown up to\n{SPLASH_MAX_IMAGE[0]} x {SPLASH_MAX_IMAGE[1]} pixels)",
                         font=f, fill=(110, 110, 110), spacing=6)
    photo = ImageTk.PhotoImage(img, master=root)

    tk.Label(root, text=step.upper(), font=("Arial", 11, "bold"), fg="#777777", bg="white"
             ).grid(row=0, column=0, columnspan=2, sticky="w", padx=20, pady=(16, 0))
    tk.Label(root, text=title, font=("Arial", 18, "bold"), bg="white"
             ).grid(row=1, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 10))
    pic = tk.Label(root, image=photo, bg="white")
    pic.image = photo
    pic.grid(row=2, column=0, sticky="n", padx=20, pady=6)

    box = tk.Text(root, wrap="word", width=62, height=22, font=("Arial", 11), relief="flat",
                  bg="white", padx=6, pady=4)
    box.insert("1.0", text.strip())
    box.config(state="disabled")
    box.grid(row=2, column=1, sticky="nsew", padx=(0, 20), pady=6)
    root.grid_columnconfigure(1, weight=1)
    root.grid_rowconfigure(2, weight=1)

    answer = {"go": False}
    def start(*_):
        answer["go"] = True
        root.destroy()
    buttons = tk.Frame(root, bg="white")
    buttons.grid(row=3, column=0, columnspan=2, pady=(6, 16))
    go = tk.Button(buttons, text="Start", width=16, font=("Arial", 11, "bold"), command=start)
    go.pack(side=tk.LEFT, padx=8)
    tk.Button(buttons, text="Cancel", width=16, font=("Arial", 11), command=root.destroy).pack(side=tk.LEFT, padx=8)
    root.bind("<Return>", start)
    root.bind("<Escape>", lambda *_: root.destroy())
    go.focus_set()

    root.mainloop()
    return answer["go"]


# ---------- progress window for long jobs ----------
class ProgressWindow:
    """A small window for long jobs: what is being done, 'k of n', a bar and a Stop button.
    Call update(done, total, text) from the loop (same thread); it keeps the window alive.
    .stopped turns True when the user presses Stop or closes the window; close() removes it."""

    def __init__(self, parent, title, heading=""):
        import tkinter as tk
        from tkinter import ttk
        self.stopped = False
        self.win = w = tk.Toplevel(parent)
        w.title(title)
        w.resizable(False, False)
        w.attributes('-topmost', True)
        w.protocol("WM_DELETE_WINDOW", self.stop)
        if heading:
            tk.Label(w, text=heading, font=("Arial", 11, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        self.text = tk.Label(w, text="Starting ...", anchor="w", width=60, font=("Consolas", 10))
        self.text.pack(anchor="w", padx=14, pady=2)
        self.bar = ttk.Progressbar(w, length=440, mode="determinate")
        self.bar.pack(padx=14, pady=4)
        self.count = tk.Label(w, text="", fg="#555555")
        self.count.pack(anchor="w", padx=14)
        self.stop_btn = tk.Button(w, text="Stop", width=10, command=self.stop)
        self.stop_btn.pack(pady=(4, 12))
        w.update()

    def stop(self):
        self.stopped = True
        try:
            self.stop_btn.config(state="disabled", text="Stopping ...")
        except Exception:
            pass

    def update(self, done, total, text=""):
        try:
            self.text.config(text=text)
            self.bar.config(maximum=max(total, 1), value=done)
            self.count.config(text=f"{done} of {total}")
            self.win.update()
        except Exception:               # window already gone
            self.stopped = True

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass


# ---------- simple text editor (Background.txt) ----------
def edit_text_file(path, parent=None, title=None, highlight="[EDIT]"):
    """A plain editor window for a text file such as Background.txt: Save (Ctrl+S), Find (Ctrl+F),
    Undo (Ctrl+Z). Lines with the `highlight` mark (the [EDIT] lines of a starter template) are
    shaded. Returns the window; with no parent it runs on its own until closed."""
    import tkinter as tk
    from tkinter import messagebox, simpledialog

    own_root = parent is None
    win = tk.Tk() if own_root else tk.Toplevel(parent)
    name = title or os.path.basename(path)
    win.geometry("900x700")
    with open(path, encoding="utf-8", errors="replace") as f:
        original = f.read()

    bar = tk.Frame(win)
    bar.pack(fill=tk.X, padx=8, pady=(8, 4))
    status = tk.Label(bar, text="", fg="#555555", anchor="w")
    frame = tk.Frame(win)
    frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
    text = tk.Text(frame, wrap="word", undo=True, font=("Consolas", 11), padx=6, pady=4)
    sb = tk.Scrollbar(frame, command=text.yview)
    text.configure(yscrollcommand=sb.set)
    sb.pack(side=tk.RIGHT, fill=tk.Y)
    text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    text.insert("1.0", original)
    text.edit_reset()
    text.edit_modified(False)
    text.tag_configure("mark", background="#fff3b0")
    text.tag_configure("found", background="#9fd3ff")

    def shade():
        text.tag_remove("mark", "1.0", tk.END)
        if not highlight:
            return
        start = "1.0"
        while True:
            pos = text.search(highlight, start, stopindex=tk.END)
            if not pos:
                break
            text.tag_add("mark", f"{pos} linestart", f"{pos} lineend")
            start = f"{pos} lineend"

    def changed(*_):
        if text.edit_modified():
            win.title(f"*{name} - {path}")
            status.config(text="Unsaved changes")
        shade()

    def save(*_):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.get("1.0", "end-1c"))
        text.edit_modified(False)
        win.title(f"{name} - {path}")
        status.config(text="Saved")
        return "break"

    def close(*_):
        if text.edit_modified():
            ans = messagebox.askyesnocancel(name, "Save your changes before closing?", parent=win)
            if ans is None:
                return
            if ans:
                save()
        win.destroy()

    last = {"word": ""}

    def find(*_):
        word = simpledialog.askstring("Find", "Find text:", initialvalue=last["word"], parent=win)
        if word:
            last["word"] = word
            find_next()
        return "break"

    def find_next(*_):
        word = last["word"]
        if not word:
            return find()
        text.tag_remove("found", "1.0", tk.END)
        pos = text.search(word, text.index("insert +1c"), nocase=True, stopindex=tk.END) or \
            text.search(word, "1.0", nocase=True, stopindex=tk.END)
        if pos:
            end = f"{pos}+{len(word)}c"
            text.tag_add("found", pos, end)
            text.mark_set("insert", pos)
            text.see(pos)
            status.config(text="")
        else:
            status.config(text=f"'{word}' not found")
        return "break"

    tk.Button(bar, text="Save", width=10, command=save).pack(side=tk.LEFT)
    tk.Button(bar, text="Save and close", width=14, command=lambda: (save(), win.destroy())
              ).pack(side=tk.LEFT, padx=6)
    tk.Button(bar, text="Find...", width=10, command=find).pack(side=tk.LEFT)
    tk.Button(bar, text="Close", width=10, command=close).pack(side=tk.LEFT, padx=6)
    status.pack(side=tk.LEFT, padx=12, fill=tk.X, expand=True)
    if highlight:
        tk.Label(bar, text=f"Shaded lines contain {highlight}", fg="#777777").pack(side=tk.RIGHT)

    text.bind("<<Modified>>", changed)
    text.bind("<KeyRelease>", lambda e: shade())       # <<Modified>> fires only once until saved
    for key, fn in (("<Control-s>", save), ("<Control-S>", save), ("<Control-f>", find),
                    ("<Control-F>", find), ("<F3>", find_next)):
        win.bind(key, fn)
    win.protocol("WM_DELETE_WINDOW", close)
    win.title(f"{name} - {path}")
    shade()
    text.focus_set()
    if own_root:
        win.mainloop()
    return win
