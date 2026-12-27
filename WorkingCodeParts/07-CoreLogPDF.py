#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Log PDF   (Workflow Step 4a - print output)
=============================================================================
Description:
    Stacks the interpreted output tiles (rows drawn by 06-CoreTileRenderer.py
    from the saved records in CorePhotoJSON) into a continuous stripe, shallow
    at the top, and lays the stripe out on printable pages as a multi-page PDF.

    - Paper: Letter, Legal, Tabloid (11x17), A4 or A3, or Custom (any width x
      height in inches, e.g. 11 x 34 for a plotter); portrait or landscape.
    - Reduction: you choose the stripe width on paper (inches). If the stripe
      is narrow enough, several stripe columns are placed side by side on a
      page (read column 1 top-to-bottom, then column 2, ...).
    - Gap banners: wherever the depths of neighbouring saved tiles do not join,
      a grey banner is inserted, e.g. "Gap of 15.3 feet (1158.60 - 1173.90)".
      If the missing interval has tiles that are not interpreted yet, the
      banner says "Not yet interpreted" instead.
    - A row is moved to the next column/page if it does not fit; a row
      taller than a whole column is split.
    - Everything is aligned to the left margin. Each page has a header (your
      title + the depth range on the page) and a page number.
    - The CoreScribe logo (SplashImages/CoreScribe_LOGO.png) is in the lower
      left corner of each page: 1 inch tall where there is room under the
      tiles, shrinking to 1/2 inch (in the bottom margin) where they fill the page.

    build_sequence() is shared with the movie script (Step 4b).

Prerequisites:
    pip install Pillow opencv-python numpy

Usage:
    Run the script, select the tiles folder (contains tile_manifest.csv),
    fill in the print settings. The PDF is saved in the project folder.
=============================================================================
"""

import os
import core_ui
import glob
import json
import math
import shutil
import tempfile
import datetime
from PIL import Image, ImageDraw

from core_loader import load
composite = load("CoreTileComposite")
renderer = load("CoreTileRenderer")

# ==========================================
# --- SETTINGS ---
# ==========================================
PAPER_SIZES = {               # inches (portrait)
    "Letter": (8.5, 11.0), "Legal": (8.5, 14.0), "Tabloid": (11.0, 17.0),
    "A4": (8.27, 11.69), "A3": (11.69, 16.54),
}
PDF_DPI = 300                 # print resolution of the pages
PAGE_MARGIN_IN = 0.4          # white margin round the page
HEADER_IN = 0.40              # page header height
FOOTER_IN = 0.30              # page number line height
COLUMN_GAP_IN = 0.30          # space between stripe columns
BANNER_IN = 0.35              # height of a gap banner on paper
DEPTH_MATCH_TOL = 0.01        # depths closer than this count as continuous
LOGO_FILE = os.path.join(core_ui.SPLASH_FOLDER, "CoreScribe_LOGO.png")   # lower left of each page
LOGO_MAX_IN = 1.0             # logo height when the page has room under the tiles ...
LOGO_MIN_IN = 0.5             # ... shrinking to this when the tiles fill the page (then it sits in the margin)
LOGO_EDGE_IN = 0.15           # from the bottom edge of the paper to the logo
LOGO_GAP_IN = 0.05            # at least this between the tiles and the logo
BANNER_FILL = (225, 225, 225)
BANNER_TEXT = (150, 0, 0)
# ==========================================

UNIT_WORDS = {"ft": "feet", "m": "meters"}


# ---------- shared with the movie script ----------
def build_sequence(tiles_dir, unit="ft"):
    """Saved records in depth order, with gap banners where depths do not join.
    Returns a list of items:
        {'type': 'row', 'record': {...}}
        {'type': 'gap', 'top': d1, 'bot': d2, 'text': "Gap of 15.3 feet (...)"}"""
    json_dir = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), renderer.JSON_FOLDER_NAME)
    records = []
    for f in glob.glob(os.path.join(json_dir, "*.json")):
        with open(f, encoding="utf-8") as fh:
            records.append(json.load(fh))
    records.sort(key=lambda r: r['depth_top'])
    manifest = composite.load_manifest(tiles_dir)
    word = UNIT_WORDS.get(unit, unit)

    seq = []
    for k, rec in enumerate(records):
        if k > 0:
            prev_bot, top = records[k - 1]['depth_bottom'], rec['depth_top']
            if top - prev_bot > DEPTH_MATCH_TOL:
                waiting = [m for m in manifest
                           if m['top'] >= prev_bot - DEPTH_MATCH_TOL and m['bot'] <= top + DEPTH_MATCH_TOL]
                size = top - prev_bot
                if waiting:
                    text = (f"Not yet interpreted: {prev_bot:.2f} - {top:.2f} {unit} "
                            f"({size:.1f} {word})")
                else:
                    text = f"Gap of {size:.1f} {word} ({prev_bot:.2f} - {top:.2f} {unit})"
                seq.append({'type': 'gap', 'top': prev_bot, 'bot': top, 'text': text})
        seq.append({'type': 'row', 'record': rec})
    return seq


def default_title(tiles_dir, seq=None):
    """Project folder name + well name, e.g. 'CoreIntrpTst01   R168a'."""
    project = os.path.basename(os.path.dirname(os.path.normpath(tiles_dir)))
    seq = seq if seq is not None else build_sequence(tiles_dir)
    return f"{project}   {well_name(seq)}".strip()


def well_name(seq):
    names = [it['record'].get('strip_name', '') for it in seq if it['type'] == 'row']
    return names[0].split('-')[0] if names else ""


# ---------- print settings dialog ----------
def ask_settings(root, default_title=""):
    import tkinter as tk
    win = tk.Toplevel(root)
    win.title("Core log PDF - print settings")
    win.attributes('-topmost', True)
    paper = tk.StringVar(value="Letter")
    custom_w = tk.StringVar(value="11")
    custom_h = tk.StringVar(value="34")
    title = tk.StringVar(value=default_title)
    orient = tk.StringVar(value="Portrait")
    unit = tk.StringVar(value=core_ui.depth_unit())
    width = tk.StringVar(value="")
    info = tk.StringVar(value="")

    def paper_size():
        if paper.get() == "Custom":
            try:
                return max(float(custom_w.get()), 2.0), max(float(custom_h.get()), 2.0)
            except ValueError:
                return 11.0, 34.0
        return PAPER_SIZES[paper.get()]

    def content_width():
        w, h = paper_size()
        if orient.get() == "Landscape":
            w, h = h, w
        return w - 2 * PAGE_MARGIN_IN, h - 2 * PAGE_MARGIN_IN - HEADER_IN - FOOTER_IN

    def update(*_):
        cw, ch = content_width()
        try:
            sw = float(width.get())
        except ValueError:
            sw = cw
        sw = min(max(sw, 0.5), cw)
        cols = max(1, int((cw + COLUMN_GAP_IN) // (sw + COLUMN_GAP_IN)))
        scale = sw * PDF_DPI / renderer.row_width()
        tile_in = renderer.IMAGE_HEIGHT * scale / PDF_DPI
        ft_page = cols * ch / tile_in * renderer.NOMINAL_TILE_LENGTH
        text_pt = renderer.BODY_SIZE * scale / PDF_DPI * 72
        info.set(f"{cols} stripe column(s) per page\n"
                 f"a {renderer.NOMINAL_TILE_LENGTH} {unit.get()} tile is {tile_in:.2f} in tall\n"
                 f"about {ft_page:.1f} {unit.get()} of core per page\n"
                 f"normal text about {text_pt:.1f} pt (smaller on short or wordy tiles)")

    def set_full_width(*_):
        state = "normal" if paper.get() == "Custom" else "disabled"
        for e in (w_entry, h_entry):
            e.config(state=state)
        width.set(f"{content_width()[0]:.2f}")
        update()

    size_frame = tk.Frame(win)
    w_entry = tk.Entry(size_frame, textvariable=custom_w, width=6)
    h_entry = tk.Entry(size_frame, textvariable=custom_h, width=6)
    w_entry.pack(side=tk.LEFT)
    tk.Label(size_frame, text=" wide  x ").pack(side=tk.LEFT)
    h_entry.pack(side=tk.LEFT)
    tk.Label(size_frame, text=" tall (inches, portrait)").pack(side=tk.LEFT)

    rows = [("Title", tk.Entry(win, textvariable=title, width=50)),
            ("Paper size", tk.OptionMenu(win, paper, *PAPER_SIZES, "Custom", command=set_full_width)),
            ("Custom size", size_frame),
            ("Orientation", tk.OptionMenu(win, orient, "Portrait", "Landscape", command=set_full_width)),
            ("Stripe width on paper (inches)", tk.Entry(win, textvariable=width, width=10)),
            ("Depth unit", tk.OptionMenu(win, unit, "ft", "m", command=update))]
    for r, (label, widget) in enumerate(rows):
        tk.Label(win, text=label, anchor="w").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        widget.grid(row=r, column=1, sticky="w", padx=10, pady=4)
    tk.Label(win, textvariable=info, justify="left", fg="blue").grid(row=len(rows), column=0, columnspan=2,
                                                                    sticky="w", padx=10, pady=8)
    width.trace_add("write", update)
    custom_w.trace_add("write", set_full_width)
    custom_h.trace_add("write", set_full_width)
    set_full_width()

    result = {}
    def ok():
        cw, _ = content_width()
        try:
            sw = min(max(float(width.get()), 0.5), cw)
        except ValueError:
            sw = cw
        result.update(paper=paper.get(), size=paper_size(), orient=orient.get(), stripe_in=sw,
                      unit=unit.get(), title=title.get().strip())
        win.destroy()
    buttons = tk.Frame(win)
    buttons.grid(row=len(rows) + 1, column=0, columnspan=2, pady=8)
    tk.Button(buttons, text="Make PDF", width=14, command=ok).pack(side=tk.LEFT, padx=6)
    tk.Button(buttons, text="Cancel", width=14, command=win.destroy).pack(side=tk.LEFT, padx=6)
    win.grab_set()
    root.wait_window(win)
    return result or None


# ---------- page building ----------
def draw_banner(width, height, text):
    banner = Image.new("RGB", (width, height), BANNER_FILL)
    d = ImageDraw.Draw(banner)
    d.rectangle([0, 0, width - 1, height - 1], outline=(60, 60, 60), width=3)
    f = renderer.font('head', int(height * 0.45))
    while d.textlength(text, font=f) > width * 0.95 and f.size > 8:
        f = renderer.font('head', f.size - 2)
    tw = d.textlength(text, font=f)
    d.text(((width - tw) / 2, (height - f.size) / 2 - 2), text, font=f, fill=BANNER_TEXT)
    return banner


def make_pdf(tiles_dir, paper, orient, stripe_in, unit, out_path, progress=print, title=None, window=None):
    """paper: a name from PAPER_SIZES, or a (width, height) tuple in inches (portrait).
    window: optional core_ui.ProgressWindow; if its Stop is pressed, nothing is saved and None is returned."""
    dpi = PDF_DPI
    pw, ph = PAPER_SIZES[paper] if isinstance(paper, str) else paper
    if orient == "Landscape":
        pw, ph = ph, pw
    page_w, page_h = round(pw * dpi), round(ph * dpi)
    margin, header, footer = (round(v * dpi) for v in (PAGE_MARGIN_IN, HEADER_IN, FOOTER_IN))
    col_gap, banner_h = round(COLUMN_GAP_IN * dpi), round(BANNER_IN * dpi)
    content_w = page_w - 2 * margin
    col_top, col_bottom = margin + header, page_h - margin - footer
    col_h = col_bottom - col_top
    stripe_w = min(round(stripe_in * dpi), content_w)
    scale = stripe_w / renderer.row_width()
    n_cols = max(1, (content_w + col_gap) // (stripe_w + col_gap))
    x0 = margin                                       # columns start at the left margin, like the title

    seq = build_sequence(tiles_dir, unit)
    if not seq:
        raise RuntimeError("No saved records found - interpret some tiles first.")
    if not title:
        title = default_title(tiles_dir, seq)

    tmp = tempfile.mkdtemp(prefix="corelog_")
    page_files = []
    state = {'page': None, 'col': 0, 'y': col_top, 'depths': [], 'bottoms': {}}   # bottoms: column -> lowest y used
    try:
        logo = Image.open(LOGO_FILE).convert("RGBA")
    except OSError as e:
        progress(f"  logo not added ({e})")
        logo = None
    logo_cache = {}

    def add_logo(page):
        """The logo in the lower left corner: as tall as fits under the tiles of the columns it
        overlaps, between LOGO_MIN_IN and LOGO_MAX_IN."""
        if logo is None:
            return
        base = page_h - round(LOGO_EDGE_IN * dpi)                     # bottom of the logo
        gap = round(LOGO_GAP_IN * dpi)
        h_min, h = round(LOGO_MIN_IN * dpi), round(LOGO_MAX_IN * dpi)
        while h > h_min:
            w = round(h * logo.width / logo.height)
            under = [y for c, y in state['bottoms'].items() if x0 + c * (stripe_w + col_gap) < x0 + w]
            if not under or max(under) + gap <= base - h:
                break
            h = max(h_min, h - round(0.02 * dpi))
        if h not in logo_cache:
            logo_cache[h] = logo.resize((round(h * logo.width / logo.height), h), Image.Resampling.LANCZOS)
        page.paste(logo_cache[h], (x0, base - h), logo_cache[h])

    def finish_page():
        if state['page'] is None:
            return
        d = ImageDraw.Draw(state['page'])
        depths = state['depths']
        rng = f"{min(depths):.2f} - {max(depths):.2f} {unit}" if depths else ""
        d.text((margin, margin), f"{title}      {rng}", font=renderer.font('head', int(header * 0.5)),
               fill=(0, 0, 0))
        n = len(page_files) + 1
        d.text((page_w - margin - 200, page_h - margin - footer + 10), f"Page {n}",
               font=renderer.font('small', int(footer * 0.5)), fill=(90, 90, 90))
        add_logo(state['page'])
        path = os.path.join(tmp, f"page_{n:04d}.jpg")
        state['page'].save(path, quality=90, dpi=(dpi, dpi))
        page_files.append(path)
        progress(f"  page {n} done ({rng})")
        state['page'] = None

    def new_column():
        if state['page'] is None:
            state['page'] = Image.new("RGB", (page_w, page_h), "white")
            state['col'], state['y'], state['depths'], state['bottoms'] = 0, col_top, [], {}
        else:
            state['col'] += 1
            state['y'] = col_top
            if state['col'] >= n_cols:
                finish_page()
                new_column()

    def place(img, depths):
        """Paste img at the current position, moving on/splitting as needed."""
        h, offset = img.height, 0
        if state['page'] is None:
            new_column()
        if h > col_bottom - state['y'] and h <= col_h and state['y'] > col_top:
            new_column()                                   # fits in a fresh column: move it whole
        while offset < h:
            room = col_bottom - state['y']
            if room <= 0:
                new_column()
                continue
            piece = img.crop((0, offset, img.width, offset + min(room, h - offset)))
            x = x0 + state['col'] * (stripe_w + col_gap)
            state['page'].paste(piece, (x, state['y']))
            state['y'] += piece.height
            state['bottoms'][state['col']] = state['y']
            state['depths'] += depths
            offset += piece.height

    for k, item in enumerate(seq):
        if window:
            what = (f"Tile {os.path.splitext(item['record']['tile_file'])[0]}" if item['type'] == 'row'
                    else "Gap banner")
            window.update(k, len(seq), f"{what}   (page {len(page_files) + 1})")
            if window.stopped:
                shutil.rmtree(tmp, ignore_errors=True)
                return None
        if item['type'] == 'gap':
            place(draw_banner(stripe_w, banner_h, item['text']), [])
        else:
            rec = item['record']
            row = renderer.render_record(rec, tiles_dir)
            row = row.resize((stripe_w, max(1, round(row.height * scale))), Image.Resampling.LANCZOS)
            place(row, [rec['depth_top'], rec['depth_bottom']])
    finish_page()

    # Assemble the PDF from the page images (opened one at a time to save memory)
    if window:
        window.update(len(seq), len(seq), f"Assembling {len(page_files)} page(s) into the PDF ...")
    first = Image.open(page_files[0])
    rest = (Image.open(p) for p in page_files[1:])
    first.save(out_path, "PDF", resolution=dpi, save_all=True, append_images=rest)
    shutil.rmtree(tmp, ignore_errors=True)
    return len(page_files)


SPLASH_TITLE = "Print log (PDF)"
SPLASH_TEXT = """
This step makes a printable core log: the finished rows stacked into one continuous stripe, laid out on paper and saved as a PDF in the project folder.

Settings
- Title for the page headers (project and well by default).
- Paper: Letter, Legal, Tabloid, A4, A3, or Custom (any size, e.g. 11 x 34 inches for a plotter sheet), portrait or landscape.
- Stripe width on paper: a narrower stripe gives more core per page, in several columns side by side. The blue lines show columns per page, feet per page and text size before you commit.
- Depth unit: feet or meters.

Grey banners mark breaks in the log: "Gap of x.x feet" where there is no core, or "Not yet interpreted" where tiles exist but have no saved record yet.
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    tiles_dir = core_ui.ask_folder("Select tiles folder (contains tile_manifest.csv)", "CorePhotoTiles",
                                   core_ui.TILE_FOLDER_TYPES)
    if not tiles_dir:
        return
    s = ask_settings(root, default_title(tiles_dir))
    if not s:
        return
    project_dir = os.path.dirname(os.path.normpath(tiles_dir))
    paper_tag = s['paper'] if s['paper'] != "Custom" else f"{s['size'][0]:g}x{s['size'][1]:g}in"
    name = f"CoreLog_{paper_tag}_{s['orient']}_{s['stripe_in']:.1f}in.pdf"
    out_path = os.path.join(project_dir, name)
    print(f"Building {out_path} ...")
    t0 = datetime.datetime.now()
    win = core_ui.ProgressWindow(root, "Print log (PDF)", f"Building {name}")
    try:
        n = make_pdf(tiles_dir, s['size'], s['orient'], s['stripe_in'], s['unit'], out_path, title=s['title'],
                     window=win)
    finally:
        win.close()
    secs = (datetime.datetime.now() - t0).total_seconds()
    if n is None:
        messagebox.showinfo("Stopped", "PDF stopped - nothing was saved.")
    else:
        messagebox.showinfo("PDF done", f"{n} page(s) saved in {secs:.0f} s:\n{out_path}")


if __name__ == "__main__":
    main()
