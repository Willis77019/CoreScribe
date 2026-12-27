#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Segment Stitcher   (Workflow Step 1 - core box photos -> core strips)
=============================================================================
Description:
    Cuts the core segments (the rows/columns of core in a core box) out of
    each core box photo, straightens each one into a rectangle, and stacks
    them end to end into a continuous vertical strip, shallowest at the top.
    Each strip is named with its depths as it is saved, ready for Step 2.

    Getting the photos in: if the project's CoreBoxPhotos folder has no
    photos yet, the program asks you to select them (anywhere on the
    computer) and copies them into CoreBoxPhotos; the originals stay where
    they are. Otherwise it asks for the photo folder as usual.

    Two ways to mark segments (buttons at the top right; the choice is
    remembered for the project):
      Point select - for the general case (skewed photos, core not square
        in the box): click corners and edge points, each segment is warped
        into a rectangle and all are scaled to a common width.
      Box select - for well orthorectified photos with neatly placed core:
        drag an upright box around each segment. Boxes are cut out exactly
        as drawn (no warping or scaling) and stacked; narrower ones are
        padded with black on the right so the strip has one pixel width.
        Drag a box's edge or corner to resize it, inside it to move it.

    Outlining a segment (Point select) - click its corners and edge:
      1. the two TOP corners (either order),
      2. optional: any number of points down ONE long edge (left or right)
         where the core bends or the photo is distorted,
      3. the two BOTTOM corners (either order),
      then right-click (or Enter) to finish the segment.

    How each segment is straightened:
      - 4 points (square or skewed/keystoned photo): a perspective
        correction maps the four corners onto a rectangle. Its width is the
        average of the top and bottom widths, its length the average of the
        two sides.
      - more than 4 points (bent or warped core): a smooth curve is drawn
        through the traced edge; the other edge follows it, with the core
        width changing evenly from the top width to the bottom width. The
        core is unrolled along that curve into a rectangle.

    Stripes and gaps:
      A stripe is one continuous depth interval (one saved strip). Usually
      a box is one stripe: outline every segment, then press S. If a box
      has missing core inside it, outline the segments down to the gap,
      press S and "Save, stay on this photo" to save that stripe
      (e.g. box02a), then outline the rest and
      press S again (box02b) with its own top and base depths.

    Naming as you go:
      Pressing S shows the straightened segments and asks for the strip
      name, top depth and base depth. The base name (e.g. "R168a") is
      remembered, the box number comes from the photo name, and the top is
      filled in from the previous strip's base. If the photo is named
      <prefix>_<top>_<bottom> (e.g. X_4-01_2310.00_2311.18.jpg, top above
      bottom), the name, top and base are filled in from it instead
      (for a second stripe from the box, only the base). The name is checked
      against the strips already saved (overlaps, gaps, scale) before the
      file is written. The depth unit (ft or m) is the project's, set in
      00-Startup.py.

Prerequisites:
    pip install opencv-python Pillow numpy

Keys and mouse:
    Point select / Box select buttons   choose how segments are marked
    Box select: drag = new box; drag an edge/corner = resize; inside = move
    Left click       add a point (or drag an existing point to move it)
    Right click/Enter  finish the current segment (needs 4+ points)
    Backspace        remove the last point (reopens the last segment)
    S                save the stripe (name + depths), go to the next photo
                     ("Save, stay on this photo" for a second stripe in a box)
    R                repeat the outlines used on the previous photo
    N / Space        next photo        B   previous photo
    L                magnifier on/off  Esc quit

Output:
    <project>/CorePhotoStrips/<name>_<top>_<base>.jpg, e.g.
    R168a-box02a_1156.4_1158.6.jpg, plus strip_log.json (the outlines and
    depths of every strip saved, used to show saved outlines and to resume).
=============================================================================
"""

import os
import re
import json
import shutil
import datetime
import core_ui
import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageTk, ImageDraw
import cv2
import numpy as np

from core_loader import load
tiler = load("CorePhotoTiler")          # shares the strip-name rules of Step 2

# ==========================================
# --- SETTINGS ---
# ==========================================
OUTPUT_FOLDER_NAME = "CorePhotoStrips"  # sibling of the photo folder; Step 2 reads it
LOG_FILE_NAME = "strip_log.json"        # outlines + depths of saved strips
GRAB_TOLERANCE = 9                      # screen pixels: click this close to a point to drag it
EDGE_STEP = 3                           # photo pixels between cross-sections of a bent segment
STACK_WIDTH = "scale"                   # 'scale': segments scaled to a common width (keeps shape)
                                        # 'pad'  : narrower segments padded with black on the right
SIDE_PANEL_WIDTH = 330                  # screen pixels for the panel at the right
LOUPE_SIZE = 300                        # magnifier size (screen pixels)
LOUPE_ZOOM = 2.0                        # magnifier pixels per photo pixel
PREVIEW_HEIGHT = 620                    # height of the segment preview in the save window
PX_PER_UNIT_TOLERANCE = 0.25            # warn if scale differs from saved strips by more than 25%
JPEG_QUALITY = 95
# ==========================================

PHOTO_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.tif', '.tiff')
BAD_NAME_CHARS = set('\\/:*?"<>|')


# ---------------------------------------------------------------------------
# Geometry: clicked points -> straightened segment
# ---------------------------------------------------------------------------
def _norm(v):
    return float(np.hypot(*v))


def _unit(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-9)


def smooth_curve(pts, step):
    """Smooth curve through pts (natural cubic spline, chord-length spaced),
    sampled about every `step` pixels. Handles unevenly spaced clicks well."""
    pts = np.asarray(pts, float)
    c = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    keep = np.concatenate([[True], np.diff(c) > 1e-6])          # drop doubled clicks
    pts, c = pts[keep], c[keep]
    n = max(2, int(c[-1] / step) + 1)
    s = np.linspace(0, c[-1], n)
    if len(pts) == 2:
        return pts[0] + (pts[1] - pts[0]) * (s / c[-1])[:, None]
    # second derivatives M at the knots (natural ends: M = 0)
    h = np.diff(c)
    k = len(pts)
    A = np.zeros((k, k))
    B = np.zeros((k, 2))
    A[0, 0] = A[-1, -1] = 1
    for i in range(1, k - 1):
        A[i, i - 1], A[i, i], A[i, i + 1] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        B[i] = 6 * ((pts[i + 1] - pts[i]) / h[i] - (pts[i] - pts[i - 1]) / h[i - 1])
    M = np.linalg.solve(A, B)
    j = np.clip(np.searchsorted(c, s, side="right") - 1, 0, k - 2)
    t0, t1 = (c[j + 1] - s)[:, None], (s - c[j])[:, None]
    hj = h[j][:, None]
    return (M[j] * t0 ** 3 + M[j + 1] * t1 ** 3) / (6 * hj) \
        + (pts[j] / hj - M[j] * hj / 6) * t0 + (pts[j + 1] / hj - M[j + 1] * hj / 6) * t1


def corners(points):
    """Clicked points -> (TL, TR, middle points, BR, BL). The first two clicks
    are the top corners, the last two the bottom corners, each pair in any order."""
    p = [np.asarray(q, float) for q in points]
    tl, tr = sorted(p[:2], key=lambda q: q[0])
    bl, br = sorted(p[-2:], key=lambda q: q[0])
    return tl, tr, p[2:-2], br, bl


def _dist_to_line(q, a, b):
    d = b - a
    return abs(d[0] * (q - a)[1] - d[1] * (q - a)[0]) / max(_norm(d), 1e-9)


def segment_edges(points, step=EDGE_STEP):
    """Left and right edges of a segment as matching point arrays (M, 2),
    top to bottom: row i of each array is one straight cross-section."""
    tl, tr, mids, br, bl = corners(points)
    if not mids:
        n = max(2, int(max(_norm(bl - tl), _norm(br - tr)) / step) + 1)
        t = np.linspace(0, 1, n)[:, None]
        return tl + (bl - tl) * t, tr + (br - tr) * t

    # Which long edge were the middle points clicked on?
    on_left = sum(_dist_to_line(q, tl, bl) < _dist_to_line(q, tr, br) for q in mids) * 2 > len(mids)
    a_top, a_bot, o_top, o_bot = (tl, bl, tr, br) if on_left else (tr, br, tl, bl)
    axis = (bl + br) / 2 - (tl + tr) / 2
    mids = sorted(mids, key=lambda q: float(np.dot(q - a_top, axis)))   # click order does not matter

    edge = smooth_curve([a_top, *mids, a_bot], step)
    tan = _unit(np.gradient(edge, axis=0))
    v0, v1 = o_top - a_top, o_bot - a_bot                 # cross-section at top and bottom
    rel = lambda t, v: np.arctan2(t[0] * v[1] - t[1] * v[0], t @ v)   # angle from edge to cross-section
    a0, a1 = rel(tan[0], v0), rel(tan[-1], v1)
    da = (a1 - a0 + np.pi) % (2 * np.pi) - np.pi
    cum = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(edge, axis=0), axis=1))])
    f = cum / max(cum[-1], 1e-9)
    ang = a0 + da * f                                     # angle and width change evenly
    width = _norm(v0) + (_norm(v1) - _norm(v0)) * f       # from the top to the bottom
    c, s = np.cos(ang), np.sin(ang)
    across = np.stack([tan[:, 0] * c - tan[:, 1] * s, tan[:, 0] * s + tan[:, 1] * c], axis=1)
    other = edge + across * width[:, None]
    other[0], other[-1] = o_top, o_bot                    # exactly the clicked corners
    return (edge, other) if on_left else (other, edge)


def box_points(x1, y1, x2, y2):
    """Rectangle (Box select) as the 4 points of a segment: TL, TR, BR, BL."""
    x1, x2 = sorted((x1, x2))
    y1, y2 = sorted((y1, y2))
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def is_box(points):
    """True for a Box-select segment: 4 points forming an upright rectangle
    (clicked points are never exactly square to the photo, so this is safe)."""
    return len(points) == 4 and points[0][1] == points[1][1] and points[2][1] == points[3][1] \
        and points[0][0] == points[3][0] and points[1][0] == points[2][0]


def box_rect(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def rectify_segment(img, points):
    """Cut one outlined segment out of the full-resolution photo as a rectangle."""
    if is_box(points):                                    # Box select: a plain crop, no warping
        h, w = img.shape[:2]
        x1, y1, x2, y2 = (int(round(v)) for v in box_rect(points))
        x1, y1 = min(max(x1, 0), w - 2), min(max(y1, 0), h - 2)
        x2, y2 = max(min(x2, w), x1 + 2), max(min(y2, h), y1 + 2)
        return img[y1:y2, x1:x2].copy()
    tl, tr, mids, br, bl = corners(points)
    W = max(2, round((_norm(tr - tl) + _norm(br - bl)) / 2))     # average of top and base widths
    if not mids:
        H = max(2, round((_norm(bl - tl) + _norm(br - tr)) / 2))
        src = np.float32([tl, tr, br, bl])
        dst = np.float32([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]])
        M = cv2.getPerspectiveTransform(src, dst)
        return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    L, R = segment_edges(points)
    mid = (L + R) / 2
    cum = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(mid, axis=0), axis=1))])
    H = max(2, round(cum[-1]))                            # length along the core's centre line
    s = np.linspace(0, cum[-1], H)
    Lx, Ly = np.interp(s, cum, L[:, 0]), np.interp(s, cum, L[:, 1])
    Rx, Ry = np.interp(s, cum, R[:, 0]), np.interp(s, cum, R[:, 1])
    u = np.linspace(0, 1, W)[None, :]
    map_x = (Lx[:, None] + (Rx - Lx)[:, None] * u).astype(np.float32)
    map_y = (Ly[:, None] + (Ry - Ly)[:, None] * u).astype(np.float32)
    return cv2.remap(img, map_x, map_y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def stack_segments(segs, pad=False):
    """Stack straightened segments top to bottom into one strip. pad=True (Box
    select) keeps every segment at its photo size and fills narrower ones with
    black on the right, as the original rectangle stitcher did."""
    if STACK_WIDTH == "scale" and not pad:
        W = int(round(np.median([s.shape[1] for s in segs])))
        out = []
        for s in segs:
            h = max(1, round(s.shape[0] * W / s.shape[1]))
            interp = cv2.INTER_AREA if s.shape[1] > W else cv2.INTER_CUBIC
            out.append(cv2.resize(s, (W, h), interpolation=interp))
    else:
        W = max(s.shape[1] for s in segs)
        out = [np.hstack((s, np.zeros((s.shape[0], W - s.shape[1], 3), np.uint8))) if s.shape[1] < W else s
               for s in segs]
    return cv2.vconcat(out)


# ---------------------------------------------------------------------------
# Files, names and the strip log
# ---------------------------------------------------------------------------
def natural_key(name):
    """'R168box2' sorts before 'R168box10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', name)]


def has_photos(folder):
    """True if the folder exists and holds at least one photo."""
    return os.path.isdir(folder) and any(f.lower().endswith(PHOTO_EXTENSIONS) for f in os.listdir(folder))


def read_image(path):
    img = cv2.imread(path)
    if img is None:                                       # non-ASCII path on Windows
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    return img


def write_jpeg(path, img):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise OSError("JPEG encoding failed")
    buf.tofile(path)


def fmt_depth(v):
    """1149.30 -> '1149.3', 1150.0 -> '1150'."""
    return f"{v:.2f}".rstrip("0").rstrip(".")


def box_number(photo_path, index):
    stem = os.path.splitext(os.path.basename(photo_path))[0]
    m = re.search(r'box[-_ ]?(\d+)', stem, re.IGNORECASE)
    return int(m.group(1)) if m else index + 1


def guess_prefix(photo_path):
    """'R168box1.JPG' -> 'R168' (used only until you type your own base name)."""
    stem = os.path.splitext(os.path.basename(photo_path))[0]
    return re.sub(r'[-_ ]?box[-_ ]?\d+[a-z]?$', '', stem, flags=re.IGNORECASE) or stem


PHOTO_DEPTH_PATTERN = re.compile(r'^(.+)_(\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)$')


def photo_depths(photo_path):
    """'X_4-01_2310.00_2311.18.jpg' -> ('X_4-01', '2310.00', '2311.18').
    None unless the photo is named <prefix>_<top>_<bottom> with top above bottom
    (an old <prefix>_<bottom>_<top> name gives None: nothing is filled in)."""
    stem = os.path.splitext(os.path.basename(photo_path))[0]
    m = PHOTO_DEPTH_PATTERN.match(stem)
    if not m or float(m.group(2)) >= float(m.group(3)):
        return None
    return m.group(1), m.group(2), m.group(3)


def split_box_name(name):
    """'R168a-box02b' -> ('R168a', 'b');  names without '-boxNN' -> (None, '')."""
    m = re.match(r'^(.*?)-?box\d+([a-z]?)$', name, re.IGNORECASE)
    return (m.group(1), m.group(2).lower()) if m else (None, "")


class StripLog:
    """strip_log.json: one entry per saved strip (file, photo, outlines, depths)."""
    def __init__(self, folder):
        self.path = os.path.join(folder, LOG_FILE_NAME)
        try:
            with open(self.path, encoding="utf-8") as f:
                self.entries = json.load(f).get("strips", [])
        except (OSError, ValueError):
            self.entries = []

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"strips": self.entries}, f, indent=1)

    def for_photo(self, photo):
        return [e for e in self.entries if e["photo"] == os.path.basename(photo)]

    def add(self, entry):
        self.entries = [e for e in self.entries if e["file"] != entry["file"]]   # overwritten file
        self.entries.append(entry)
        self.save()


def existing_strips(folder):
    """Depth-named strips already in the output folder: name, top, bot, height."""
    out = []
    for f in sorted(os.listdir(folder)):
        parsed = tiler.parse_strip_name(f)
        if not parsed:
            continue
        try:
            with Image.open(os.path.join(folder, f)) as im:
                h = im.size[1]
        except OSError:
            continue
        name, top, bot = parsed
        out.append({"file": f, "name": name, "top": top, "bot": bot, "height": h})
    return out


# ---------------------------------------------------------------------------
# Save window: preview + name + depths + checks
# ---------------------------------------------------------------------------
class SaveStripeDialog:
    """Shows the straightened segments and asks for the strip name and depths.
    result: None (Back) or dict(name, top, base, file, rename)."""

    def __init__(self, root, segs, strip_height, defaults, unit, out_dir, rename_from=None):
        self.result = None
        self.unit = unit
        self.out_dir = out_dir
        self.strip_height = strip_height
        self.rename_from = rename_from
        self.others = existing_strips(out_dir)
        ppus = [s["height"] / (s["bot"] - s["top"]) for s in self.others if s["bot"] > s["top"]]
        self.median_ppu = float(np.median(ppus)) if ppus else None

        win = self.win = tk.Toplevel(root)
        win.title("Save stripe - check the straightened segments, then name the strip")
        win.transient(root)
        win.grab_set()

        # Preview: the straightened segments side by side, in stacking order
        h = PREVIEW_HEIGHT
        thumbs = [cv2.resize(s, (max(1, round(s.shape[1] * h / s.shape[0])), h), interpolation=cv2.INTER_AREA)
                  for s in segs]
        gap = np.full((h, 12, 3), 255, np.uint8)
        row, starts, x = [], [], 0
        for t in thumbs:
            if row:
                row.append(gap)
                x += gap.shape[1]
            starts.append(x)
            row.append(t)
            x += t.shape[1]
        prev = Image.fromarray(cv2.cvtColor(cv2.hconcat(row), cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(prev)
        for i, x in enumerate(starts):                    # segment numbers
            d.rectangle([x + 2, 2, x + 24, 24], fill=(255, 220, 0))
            d.text((x + 9, 7), str(i + 1), fill=(0, 0, 0))
        if prev.width > 900:
            prev = prev.resize((900, round(prev.height * 900 / prev.width)), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(prev, master=win)
        left = tk.Frame(win)
        left.pack(side=tk.LEFT, padx=10, pady=10, anchor="n")
        tk.Label(left, text="Straightened segments (1 = top of strip)", font=("Arial", 10, "bold")
                 ).pack(anchor="w")
        tk.Label(left, image=self.photo, relief="solid", bd=1).pack()

        # Form
        form = tk.Frame(win)
        form.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 14), pady=10)
        self.name = tk.StringVar(value=defaults["name"])
        self.top = tk.StringVar(value=defaults["top"])
        self.base = tk.StringVar(value=defaults["base"])
        self.do_rename = tk.BooleanVar(value=rename_from is not None)
        r = 0
        tk.Label(form, text="Strip name").grid(row=r, column=0, sticky="w")
        name_entry = tk.Entry(form, textvariable=self.name, width=28, font=("Arial", 11))
        name_entry.grid(row=r, column=1, columnspan=2, sticky="w", pady=3)
        r += 1
        tk.Label(form, text=f"Top depth ({unit})").grid(row=r, column=0, sticky="w")
        top_entry = tk.Entry(form, textvariable=self.top, width=12, font=("Arial", 11))
        top_entry.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        tk.Label(form, text=f"Base depth ({unit})").grid(row=r, column=0, sticky="w")
        base_entry = tk.Entry(form, textvariable=self.base, width=12, font=("Arial", 11))
        base_entry.grid(row=r, column=1, sticky="w", pady=3)
        r += 1
        if self.median_ppu:
            est = strip_height / self.median_ppu
            tk.Label(form, text=f"Length from the photo: about {est:.1f} {unit}\n"
                                f"(at the scale of the strips already saved)", fg="#555555", justify="left"
                     ).grid(row=r, column=0, columnspan=3, sticky="w", pady=(2, 6))
            r += 1
        if rename_from:
            tk.Checkbutton(form, variable=self.do_rename, command=self.check, justify="left",
                           text=f"Also rename the earlier strip from this box\n"
                                f"{rename_from['file']}\n-> {rename_from['new_file']}"
                           ).grid(row=r, column=0, columnspan=3, sticky="w", pady=4)
            r += 1
        tk.Label(form, text="File name:").grid(row=r, column=0, sticky="nw", pady=(8, 0))
        self.file_label = tk.Label(form, text="", font=("Consolas", 10), fg="blue", justify="left")
        self.file_label.grid(row=r, column=1, columnspan=2, sticky="w", pady=(8, 0))
        r += 1
        self.msg = tk.Text(form, width=52, height=12, font=("Consolas", 9), wrap="word", relief="flat",
                           bg=win.cget("bg"))
        self.msg.grid(row=r, column=0, columnspan=3, sticky="nw", pady=6)
        for tag, colour in (("err", "red"), ("warn", "darkorange"), ("ok", "darkgreen"), ("info", "#444444")):
            self.msg.tag_config(tag, foreground=colour)
        r += 1
        btns = tk.Frame(form)
        btns.grid(row=r, column=0, columnspan=3, pady=8, sticky="w")
        self.save_btn = tk.Button(btns, text="Save strip, next photo  [Enter]", width=26,
                                  font=("Arial", 10, "bold"), command=self.ok)
        self.save_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stay_btn = tk.Button(btns, text="Save, stay on this photo", width=22,
                                  command=lambda: self.ok(stay=True))
        self.stay_btn.pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(btns, text="Back to editing  [Esc]", width=20, command=win.destroy).pack(side=tk.LEFT)

        for v in (self.name, self.top, self.base):
            v.trace_add("write", lambda *_: self.check())
        win.bind("<Return>", lambda e: self.ok())
        win.bind("<Escape>", lambda e: win.destroy())
        self.check()
        (base_entry if defaults["top"] and not defaults["base"] else top_entry if not defaults["top"]
         else name_entry).focus_set()
        win.update_idletasks()
        win.geometry(f"+{max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)}+20")
        root.wait_window(win)

    def check(self):
        """Validate the entries; show errors (block saving) and warnings."""
        msgs, self.valid = [], None
        name = self.name.get().strip()
        top = base = None
        if not name:
            msgs.append(("err", "Enter a strip name."))
        elif BAD_NAME_CHARS & set(name):
            msgs.append(("err", 'A name cannot contain \\ / : * ? " < > |'))
        try:
            top = float(self.top.get())
        except ValueError:
            msgs.append(("err", "Top depth must be a number."))
        try:
            base = float(self.base.get())
        except ValueError:
            msgs.append(("err", "Base depth must be a number."))
        fname = ""
        if top is not None and base is not None:
            if base <= top:
                msgs.append(("err", "Base must be deeper (larger) than top."))
            elif name:
                fname = f"{name}_{fmt_depth(top)}_{fmt_depth(base)}.jpg"
                parsed = tiler.parse_strip_name(fname)
                if not parsed or parsed[0] != name.replace(" ", "") or \
                        abs(parsed[1] - top) > 1e-6 or abs(parsed[2] - base) > 1e-6:
                    msgs.append(("err", "Step 2 would misread this name. Avoid ending the name "
                                        "with '_<number>'."))
        self.file_label.config(text=fname or "-")

        if fname and not any(k == "err" for k, _ in msgs):
            span = base - top
            ppu = self.strip_height / span
            line = f"Span {span:.2f} {self.unit},  {ppu:.0f} px per {self.unit}"
            if self.median_ppu:
                diff = ppu / self.median_ppu - 1
                line += f" ({diff:+.0%} vs saved strips)"
                if abs(diff) > PX_PER_UNIT_TOLERANCE:
                    msgs.append(("warn", "Scale is far from the other strips: check the depths."))
            msgs.append(("info", line))
            for s in self.others:
                if s["file"].lower() == fname.lower():
                    msgs.append(("warn", f"{fname} exists and will be replaced."))
                elif top < s["bot"] - 1e-6 and base > s["top"] + 1e-6:
                    msgs.append(("warn", f"Overlaps {s['file']} ({fmt_depth(s['top'])}-{fmt_depth(s['bot'])})."))
            above = [s for s in self.others if s["bot"] <= top + 1e-6]
            if above:
                a = max(above, key=lambda s: s["bot"])
                g = top - a["bot"]
                msgs.append(("info", f"Gap of {g:.2f} {self.unit} below {a['file']}." if g > 1e-6
                             else f"Continues from {a['file']}."))
            if self.rename_from and self.do_rename.get() and \
                    os.path.exists(os.path.join(self.out_dir, self.rename_from["new_file"])):
                msgs.append(("err", f"Cannot rename: {self.rename_from['new_file']} already exists."))
            if not any(k == "err" for k, _ in msgs):
                self.valid = {"name": name, "top": top, "base": base, "file": fname}
        if self.valid and not any(k == "warn" for k, _ in msgs):
            msgs.insert(0, ("ok", "Name and depths look fine."))

        self.msg.config(state="normal")
        self.msg.delete("1.0", "end")
        for kind, text in msgs:
            self.msg.insert("end", ("ERROR  " if kind == "err" else "WARN   " if kind == "warn" else "")
                            + text + "\n", kind)
        self.msg.config(state="disabled")
        for b in (self.save_btn, self.stay_btn):
            b.config(state="normal" if self.valid else "disabled")

    def ok(self, stay=False):
        self.check()
        if not self.valid:
            return
        self.result = dict(self.valid, rename=bool(self.rename_from and self.do_rename.get()), stay=stay)
        self.win.destroy()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
HELP_BOX = """Box select (well-squared photos)
  drag on the photo = draw a box
  around one segment
  drag a box edge/corner = resize
  drag inside a box      = move it
  Boxes are cut out as drawn (no
  warping) and stacked in the order
  drawn; narrower ones are padded
  with black so the strip has one
  width.

Backspace  remove the last box
S        save ALL boxes drawn since
         the last save as ONE strip
         file, then go to next photo
R        repeat previous photo's boxes
N/Space  next photo     B  previous
L        magnifier      Esc  quit

Gap partway down column 3: box 1, 2
and column 3 down to the gap, S and
"Save, stay on this photo"; then box
column 3 below the gap and 4, S."""

HELP_TEXT = """Outline a segment
  click the 2 TOP corners
  (optional) click points down ONE long
      edge where the core bends
  click the 2 BOTTOM corners
  Right-click / Enter = finish segment

Left-drag a point    move it
Backspace            undo last point
S        save ALL segments outlined since
         the last save as ONE strip file
         (one name + top/base entry), then
         go to the next photo
R        repeat previous photo's outlines
N/Space  next photo     B  previous
L        magnifier      Esc  quit

Continuous box: outline every column,
then S once.
Gap partway down column 3: outline 1, 2
and column 3 down to the gap, S and
"Save, stay on this photo"; then outline
column 3 below the gap and 4, S."""


class CoreStitcherApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Core Segment Stitcher")
        self.unit = core_ui.depth_unit()
        self.image_paths = []
        self.idx = 0
        self.img = None                 # full-resolution photo (BGR) - cuts are made from this
        self.pil_full = None            # same photo for the magnifier
        self.scale = 1.0                # screen pixels per photo pixel
        self.segments = []              # finished segments of the current stripe (photo coords)
        self.current = []               # points of the segment being outlined
        self.drag = None                # (point list, index) being dragged
        self.loupe_on = True
        self.prefix = None              # remembered base name, e.g. "R168a"
        self.mode = "point"             # 'point' (warp to fit) or 'box' (plain rectangles)
        self.box_drag = None            # Box select: the box being drawn/moved/resized

        self.canvas = tk.Canvas(root, cursor="crosshair", bg="#303030", highlightthickness=0)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        side = tk.Frame(root, width=SIDE_PANEL_WIDTH)
        side.pack(side=tk.RIGHT, fill=tk.Y)
        side.pack_propagate(False)
        modes = tk.Frame(side)
        modes.pack(fill=tk.X, padx=8, pady=(8, 0))
        self.mode_btns = {}
        for m, text in (("point", "Point select"), ("box", "Box select")):
            b = tk.Button(modes, text=text, font=("Arial", 10, "bold"), takefocus=0,
                          command=lambda m=m: self.set_mode(m))
            b.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
            self.mode_btns[m] = b
        self.loupe = tk.Label(side, bg="black", width=LOUPE_SIZE, height=LOUPE_SIZE)
        self.loupe.pack(padx=8, pady=8)
        self.status = tk.Label(side, justify="left", anchor="w", font=("Consolas", 9), wraplength=SIDE_PANEL_WIDTH - 16)
        self.status.pack(fill=tk.X, padx=8)
        self.help = tk.Label(side, text=HELP_TEXT, justify="left", anchor="w", font=("Consolas", 9), fg="#333333")
        self.help.pack(fill=tk.X, padx=8, pady=(10, 0), side=tk.BOTTOM)
        self.show_mode()

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<ButtonPress-3>", lambda e: self.finish_segment())
        root.bind("<Return>", lambda e: self.finish_segment())
        root.bind("<BackSpace>", self.undo)
        for key, fn in (("s", self.save_and_next), ("r", self.repeat_previous), ("n", lambda: self.go(1)),
                        ("b", lambda: self.go(-1)), ("l", self.toggle_loupe)):
            root.bind(key, lambda e, fn=fn: fn())
            root.bind(key.upper(), lambda e, fn=fn: fn())
        root.bind("<space>", lambda e: self.go(1))
        root.bind("<Escape>", lambda e: self.quit_app())
        root.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.root.after(100, self.init_workflow)

    # ----- start -----
    def init_workflow(self):
        project = core_ui.project_dir()
        box_folder = os.path.join(project, "CoreBoxPhotos") if project else ""
        if box_folder and not has_photos(box_folder):     # new project: fetch the photos first
            folder = self.import_photos(box_folder)
        else:
            folder = core_ui.ask_folder("Select the folder of core box photos", "CoreBoxPhotos",
                                        core_ui.PHOTO_TYPES)
        if not folder:
            self.root.destroy()
            return
        self.image_paths = sorted((os.path.join(folder, f) for f in os.listdir(folder)
                                   if f.lower().endswith(PHOTO_EXTENSIONS)),
                                  key=lambda p: natural_key(os.path.basename(p)))
        if not self.image_paths:
            messagebox.showerror("Error", "No photos found in the selected folder.")
            self.root.destroy()
            return
        self.out_dir = os.path.join(os.path.dirname(os.path.normpath(folder)), OUTPUT_FOLDER_NAME)
        os.makedirs(self.out_dir, exist_ok=True)
        self.log = StripLog(self.out_dir)
        settings = core_ui.load_project_settings()
        self.prefix = settings.get("strip_base_name")
        if settings.get("stitch_mode") in ("point", "box"):
            self.mode = settings["stitch_mode"]
            self.show_mode()
        done = {e["photo"] for e in self.log.entries}
        self.idx = next((i for i, p in enumerate(self.image_paths) if os.path.basename(p) not in done), 0)
        print(f"Photos: {folder}\nStrips: {self.out_dir}\nDepth unit: {self.unit}")
        self.load_image()

    def import_photos(self, box_folder):
        """New project with no photos yet: the user selects them and they are copied into
        box_folder. Returns box_folder, or "" if cancelled or nothing could be copied."""
        if not messagebox.askokcancel(
                "Add core box photos",
                "This project has no core box photos yet.\n\n"
                "In the next window, go to the folder where your photos are and select ALL the photos "
                "for this core (Ctrl+A selects everything; Ctrl+click or Shift+click selects several), "
                "then click Open.\n\n"
                "They will be copied into this project. Your original photos are not changed."):
            return ""
        photos = filedialog.askopenfilenames(title="Select ALL the core box photos (Ctrl+A), then Open",
                                             initialdir=os.path.expanduser("~"),
                                             filetypes=[core_ui.PHOTO_TYPES])
        photos = [p for p in photos if p.lower().endswith(PHOTO_EXTENSIONS)]
        if not photos:
            return ""
        failed = []
        for i, src in enumerate(photos, start=1):
            name = os.path.basename(src)
            self.status.config(text=f"Copying photo {i} of {len(photos)}\n{name}")
            self.root.update_idletasks()
            dst = os.path.join(box_folder, name)
            try:
                os.makedirs(box_folder, exist_ok=True)
                shutil.copy2(src, dst)
            except OSError as e:
                failed.append(f"{name}: {e.strerror or e}")
                try:
                    os.remove(dst)                        # no half-copied photo left behind
                except OSError:
                    pass
        if failed:
            more = f"\n... and {len(failed) - 10} more" if len(failed) > 10 else ""
            messagebox.showwarning(
                "Some photos were not copied",
                f"{len(failed)} of {len(photos)} photos could not be copied:\n\n" + "\n".join(failed[:10]) + more
                + f"\n\nYou can copy them yourself into:\n{box_folder}")
        print(f"Copied {len(photos) - len(failed)} photos into {box_folder}")
        return box_folder if len(failed) < len(photos) else ""

    def load_image(self):
        path = self.image_paths[self.idx]
        self.img = read_image(path)
        if self.img is None:
            messagebox.showerror("Error", f"Cannot read {path}")
            return
        self.pil_full = Image.fromarray(cv2.cvtColor(self.img, cv2.COLOR_BGR2RGB))
        self.root.update_idletasks()
        cw = max(self.canvas.winfo_width(), 400)
        ch = max(self.canvas.winfo_height(), 400)
        h, w = self.img.shape[:2]
        self.scale = min(cw / w, ch / h)
        disp = self.pil_full.resize((max(1, int(w * self.scale)), max(1, int(h * self.scale))),
                                    Image.Resampling.LANCZOS)
        self.tk_image = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=self.tk_image)
        self.segments, self.current, self.drag, self.box_drag = [], [], None, None
        self.root.title(f"Core Segment Stitcher  ({self.idx + 1}/{len(self.image_paths)})  "
                        f"{os.path.basename(path)}")
        self.redraw()

    # ----- drawing -----
    def to_screen(self, p):
        return p[0] * self.scale, p[1] * self.scale

    def redraw(self):
        c = self.canvas
        c.delete("ov")
        # Strips already saved from this photo (green, with their file names)
        for e in self.log.for_photo(self.image_paths[self.idx]):
            for pts in e["segments"]:
                self.draw_outline(pts, "#40d040", dash=(4, 3))
            p0 = self.to_screen(e["segments"][0][0])
            c.create_text(p0[0] + 4, p0[1] - 4, anchor="sw", text=os.path.splitext(e["file"])[0],
                          fill="#40d040", font=("Arial", 9, "bold"), tags="ov")
        # Finished segments of the current stripe (yellow, numbered)
        for i, pts in enumerate(self.segments):
            self.draw_outline(pts, "yellow")
            tl = self.to_screen(corners(pts)[0])
            c.create_text(tl[0] + 10, tl[1] + 12, text=str(i + 1), fill="yellow",
                          font=("Arial", 15, "bold"), tags="ov")
            self.draw_points(pts, "yellow")
        # Segment being outlined (blue line through the clicks)
        if self.current:
            sp = [self.to_screen(p) for p in self.current]
            if len(sp) > 1:
                c.create_line(*[v for p in sp for v in p], fill="#2060ff", width=3, tags="ov")
            self.draw_points(self.current, "white", last="red")
        self.update_status()

    def draw_outline(self, pts, colour, dash=None):
        L, R = segment_edges(pts, step=EDGE_STEP / self.scale * 2)
        poly = np.vstack([L, R[::-1]]) * self.scale
        self.canvas.create_polygon(*poly.ravel(), outline=colour, fill="", width=2, dash=dash, tags="ov")

    def draw_points(self, pts, colour, last=None):
        for j, p in enumerate(pts):
            x, y = self.to_screen(p)
            fill = last if (last and j == len(pts) - 1) else colour
            self.canvas.create_rectangle(x - 4, y - 4, x + 4, y + 4, fill=fill, outline="black", tags="ov")

    def update_status(self):
        path = self.image_paths[self.idx]
        saved = self.log.for_photo(path)
        lines = [f"Photo {self.idx + 1} of {len(self.image_paths)}",
                 f"  {os.path.basename(path)}",
                 f"Depth unit: {self.unit}",
                 "Mode: " + ("Box select (no warping)" if self.mode == "box" else "Point select (warp to fit)"),
                 "",
                 f"Next file: {len(self.segments)} segment(s) outlined",
                 "  (S joins them into one strip" + (",\n   padded with black)" if self.pad_stripe() else ")")]
        if self.current:
            n = len(self.current)
            lines.append(f"Outlining: {n} point(s)" + ("  (right-click to finish)" if n >= 4 else ""))
        lines.append("")
        lines.append("Saved from this photo:" if saved else "Nothing saved from this photo yet.")
        lines += [f"  {e['file']}" for e in saved]
        self.status.config(text="\n".join(lines))

    def toggle_loupe(self):
        self.loupe_on = not self.loupe_on
        if not self.loupe_on:
            self.loupe.config(image="")

    def on_motion(self, event):
        if not self.loupe_on or self.pil_full is None:
            return
        cx, cy = event.x / self.scale, event.y / self.scale
        half = LOUPE_SIZE / (2 * LOUPE_ZOOM)
        crop = self.pil_full.crop((round(cx - half), round(cy - half), round(cx + half), round(cy + half)))
        crop = crop.resize((LOUPE_SIZE, LOUPE_SIZE), Image.Resampling.BILINEAR)
        d = ImageDraw.Draw(crop)
        z = LOUPE_SIZE / (2 * half)
        for pts, col in [(p, "yellow") for p in self.segments] + [(self.current, "white")]:
            for p in pts:
                x, y = (p[0] - cx + half) * z, (p[1] - cy + half) * z
                d.rectangle([x - 4, y - 4, x + 4, y + 4], outline=col, width=2)
        m = LOUPE_SIZE // 2
        d.line([m - 18, m, m + 18, m], fill="red")
        d.line([m, m - 18, m, m + 18], fill="red")
        self.loupe_img = ImageTk.PhotoImage(crop)
        self.loupe.config(image=self.loupe_img)

    # ----- mode -----
    def show_mode(self):
        for m, b in self.mode_btns.items():
            on = m == self.mode
            b.config(relief="sunken" if on else "raised", bg="#ffe066" if on else "SystemButtonFace")
        self.help.config(text=HELP_BOX if self.mode == "box" else HELP_TEXT)

    def set_mode(self, mode):
        if mode == self.mode:
            return
        if self.current and not self.finish_segment():     # half-clicked segment: finish or keep pointing
            return
        self.mode = mode
        self.drag = self.box_drag = None
        self.show_mode()
        core_ui.set_project_setting("stitch_mode", mode)
        if self.image_paths:
            self.redraw()

    def pad_stripe(self):
        """Box-select stripes are stacked without warping (black padding)."""
        return bool(self.segments) and all(is_box(p) for p in self.segments)

    # ----- Box select -----
    def photo_xy(self, event):
        h, w = self.img.shape[:2]
        return min(max(event.x / self.scale, 0), w - 1), min(max(event.y / self.scale, 0), h - 1)

    def hit_box(self, x, y):
        """(segment index, what) for the box under screen point x, y: what is
        'move' or a set of the edges to drag ('l', 'r', 't', 'b')."""
        tol = GRAB_TOLERANCE
        for i in range(len(self.segments) - 1, -1, -1):
            if not is_box(self.segments[i]):
                continue
            x1, y1, x2, y2 = (v * self.scale for v in box_rect(self.segments[i]))
            if not (x1 - tol <= x <= x2 + tol and y1 - tol <= y <= y2 + tol):
                continue
            edges = {e for e, near in (("l", abs(x - x1) <= tol), ("r", abs(x - x2) <= tol),
                                       ("t", abs(y - y1) <= tol), ("b", abs(y - y2) <= tol)) if near}
            if edges:
                return i, edges
            if x1 < x < x2 and y1 < y < y2:
                return i, "move"
        return None

    def box_press(self, event):
        p = self.photo_xy(event)
        hit = self.hit_box(event.x, event.y)
        if hit:
            i, what = hit
        else:                                   # empty photo: start a new box at this corner
            self.segments.append(box_points(p[0], p[1], p[0], p[1]))
            i, what = len(self.segments) - 1, {"r", "b"}
        self.box_drag = {"i": i, "what": what, "start": p, "rect": box_rect(self.segments[i]), "new": not hit}
        self.redraw()

    def box_move(self, event):
        d = self.box_drag
        px, py = self.photo_xy(event)
        dx, dy = px - d["start"][0], py - d["start"][1]
        x1, y1, x2, y2 = d["rect"]
        h, w = self.img.shape[:2]
        if d["what"] == "move":
            dx = min(max(dx, -x1), w - 1 - x2)
            dy = min(max(dy, -y1), h - 1 - y2)
            x1, x2, y1, y2 = x1 + dx, x2 + dx, y1 + dy, y2 + dy
        else:
            if "l" in d["what"]: x1 = px
            if "r" in d["what"]: x2 = px
            if "t" in d["what"]: y1 = py
            if "b" in d["what"]: y2 = py
        self.segments[d["i"]] = box_points(x1, y1, x2, y2)
        self.redraw()

    def box_release(self):
        d, self.box_drag = self.box_drag, None
        x1, y1, x2, y2 = box_rect(self.segments[d["i"]])
        if min(x2 - x1, y2 - y1) * self.scale < 6:          # a click, not a drag: no box
            if d["new"]:
                self.segments.pop(d["i"])
        self.redraw()

    # ----- editing -----
    def on_release(self, event):
        self.drag = None
        if self.box_drag:
            self.box_release()

    def hit_point(self, x, y):
        for pts in [self.current] + self.segments[::-1]:
            for j, p in enumerate(pts):
                sx, sy = self.to_screen(p)
                if abs(sx - x) <= GRAB_TOLERANCE and abs(sy - y) <= GRAB_TOLERANCE:
                    return pts, j
        return None

    def on_press(self, event):
        if self.img is None:
            return
        if self.mode == "box":
            self.box_press(event)
            return
        self.drag = self.hit_point(event.x, event.y)
        if self.drag is None:
            h, w = self.img.shape[:2]
            x = min(max(event.x / self.scale, 0), w - 1)
            y = min(max(event.y / self.scale, 0), h - 1)
            self.current.append([x, y])
        self.redraw()

    def on_drag(self, event):
        if self.box_drag:
            self.box_move(event)
            self.on_motion(event)
            return
        if self.drag is None:
            return
        pts, j = self.drag
        h, w = self.img.shape[:2]
        pts[j] = [min(max(event.x / self.scale, 0), w - 1), min(max(event.y / self.scale, 0), h - 1)]
        self.redraw()
        self.on_motion(event)

    def finish_segment(self):
        if not self.current:
            return True
        if len(self.current) < 4:
            messagebox.showwarning("Segment", "A segment needs at least 4 points: the two top corners, "
                                              "(optional edge points), then the two bottom corners.")
            return False
        self.segments.append(self.current)
        self.current = []
        self.redraw()
        return True

    def undo(self, event=None):
        if self.box_drag:
            return
        if self.current:
            self.current.pop()
        elif self.segments and is_box(self.segments[-1]):
            self.segments.pop()                    # a box is removed whole
        elif self.segments:
            self.current = self.segments.pop()     # reopen the last segment
        self.redraw()

    def repeat_previous(self):
        if self.idx == 0:
            return
        prev = self.log.for_photo(self.image_paths[self.idx - 1])
        if not prev:
            messagebox.showinfo("Repeat outlines", "Nothing was saved from the previous photo.")
            return
        if (self.segments or self.current) and not messagebox.askyesno(
                "Repeat outlines", "Replace the outlines on this photo with the previous photo's?"):
            return
        h, w = self.img.shape[:2]
        self.segments = [[[min(x, w - 1), min(y, h - 1)] for x, y in pts] for e in prev for pts in e["segments"]]
        self.current = []
        self.redraw()

    # ----- saving -----
    def default_name(self):
        path = self.image_paths[self.idx]
        prefix = self.prefix or guess_prefix(path)
        name = f"{prefix}-box{box_number(path, self.idx):02d}"
        rename_from = None
        saved = self.log.for_photo(path)
        parsed = tiler.parse_strip_name(saved[-1]["file"]) if saved else None
        if parsed:                      # a second stripe from this box: box02 -> box02a + box02b
            last_file, (last_name, top, bot) = saved[-1]["file"], parsed
            _, letter = split_box_name(last_name)
            if letter:
                name = last_name[:-1] + chr(ord(letter) + 1)
            else:
                name = last_name + "b"
                if os.path.exists(os.path.join(self.out_dir, last_file)):
                    ext = os.path.splitext(last_file)[1]
                    rename_from = {"file": last_file,
                                   "new_file": f"{last_name}a_{fmt_depth(top)}_{fmt_depth(bot)}{ext}"}
        return name, rename_from

    def save_stripe(self):
        if not self.finish_segment():
            return False
        if not self.segments:
            messagebox.showinfo("Save stripe", "Outline at least one segment first.")
            return False
        self.root.config(cursor="watch")
        self.root.update()
        segs = [rectify_segment(self.img, pts) for pts in self.segments]
        pad = self.pad_stripe()
        strip = stack_segments(segs, pad=pad)
        self.root.config(cursor="")
        name, rename_from = self.default_name()
        top = fmt_depth(self.log.entries[-1]["base"]) if self.log.entries else ""
        base = ""
        photo = photo_depths(self.image_paths[self.idx])
        if photo:                       # photo named <prefix>_<top>_<bottom>: fill in from it
            base = photo[2]
            if not self.log.for_photo(self.image_paths[self.idx]):     # first stripe of this box
                name, top = photo[0], photo[1]
        dlg = SaveStripeDialog(self.root, segs, strip.shape[0],
                               {"name": name, "top": top, "base": base},
                               self.unit, self.out_dir, rename_from)
        res = dlg.result
        if not res:
            return False

        if res["rename"]:
            os.replace(os.path.join(self.out_dir, rename_from["file"]),
                       os.path.join(self.out_dir, rename_from["new_file"]))
            for e in self.log.entries:
                if e["file"] == rename_from["file"]:
                    e["file"] = rename_from["new_file"]
            self.log.save()
        out_path = os.path.join(self.out_dir, res["file"])
        write_jpeg(out_path, strip)
        self.log.add({"file": res["file"], "photo": os.path.basename(self.image_paths[self.idx]),
                      "top": res["top"], "base": res["base"], "unit": self.unit,
                      "mode": "box" if pad else "point",
                      "segments": [[[round(x, 1), round(y, 1)] for x, y in pts] for pts in self.segments],
                      "saved": datetime.datetime.now().isoformat(timespec="seconds")})
        prefix, _ = split_box_name(res["name"])
        if prefix and prefix != self.prefix:
            self.prefix = prefix
            core_ui.set_project_setting("strip_base_name", prefix)
        print(f"  saved {res['file']}  ({strip.shape[1]} x {strip.shape[0]} px, {len(segs)} segments)")
        self.segments, self.current = [], []
        self.redraw()
        self.stay_after_save = res["stay"]
        return True

    def save_and_next(self):
        """S key: save the stripe, then go to the next photo unless 'stay' was chosen."""
        if self.save_stripe() and not self.stay_after_save:
            self.go(1)

    def ok_to_leave(self):
        """Unsaved outlines? Offer to save them first. False = stay on this photo."""
        if not (self.segments or self.current):
            return True
        ans = messagebox.askyesnocancel("Unsaved stripe",
                                        "This photo has outlined segments that are not saved.\n\n"
                                        "Yes: save them as a strip now\nNo: discard them\nCancel: stay here")
        if ans is None:
            return False
        return self.save_stripe() if ans else True

    def go(self, step):
        new = self.idx + step
        if not (0 <= new < len(self.image_paths)):
            if step > 0 and self.ok_to_leave():
                if messagebox.askyesno("Last photo", "That was the last photo. Close the stitcher?"):
                    self.root.destroy()
            return
        if self.ok_to_leave():
            self.idx = new
            self.load_image()

    def quit_app(self):
        if self.image_paths and not self.ok_to_leave():
            return
        self.root.destroy()


SPLASH_TITLE = "Core box photos -> named core strips"
SPLASH_TEXT = """
This step turns photographs of core boxes into continuous, depth-named core strips: one long straight image per continuous interval, shallowest core at the top.

Outline each row of core
- Click the two top corners, then (if the core bends or the photo is distorted) as many points as you like down one long edge, then the two bottom corners. Right-click to finish the segment.
- Four points correct a square or skewed photo; more points unroll bent core along the curve you traced. Drag any point to adjust it; a magnifier at the right helps place them.
- Outline the segments in depth order: segment 1 is the top of the strip.

Or use Box select (button at the top right)
- For well orthorectified photos with neatly placed core: drag an upright box around each segment, in depth order. Boxes are cut out exactly as drawn, with no warping or scaling, and narrower ones are padded with black so the strip has one width. Drag an edge or corner to resize a box, or inside it to move it.

Save and name as you go
- Press S (saving then moves straight on to the next photo): the straightened segments are shown with a form for the strip name and its top and base depths. The base name is remembered, the box number comes from the photo name and the top depth from the previous strip. If the photo is named prefix_top_bottom (e.g. X_4-01_2310.00_2311.18.jpg), the name and both depths are filled in from it. Overlaps, gaps and odd scales are flagged before saving.
- Everything outlined since the last save goes into ONE file, so a continuous box needs only one name and one top/base entry.
- A gap inside a box, e.g. partway down column 3: outline columns 1, 2 and column 3 down to the gap, press S and choose "Save, stay on this photo"; then outline column 3 below the gap and column 4, press S again (box02a, box02b).
- N for the next photo, R to reuse the previous photo's outlines.

Strips go straight into the project's CorePhotoStrips folder, ready for Step 2. Depths are in the project's unit (set on the Startup window).
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    root = tk.Tk()
    root.attributes('-topmost', True)
    root.attributes('-topmost', False)
    root.state('zoomed')
    app = CoreStitcherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
