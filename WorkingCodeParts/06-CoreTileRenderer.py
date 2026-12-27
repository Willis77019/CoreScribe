#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Tile Renderer   (Workflow Step 3d - Output template)
=============================================================================
Description:
    Turns each saved tile record (CorePhotoJSON/*.json, written by
    05-CoreTileReviewer.py) into a finished "output tile" picture laid out like
    OutputTile_tempolate.jpg, as one ROW of a continuous stripe:

        [depth] [ core tile ] [ yellow: Lithology & Physical ] [ green: Summary             ]
        [labels][           ] [   Sedimentary Structures+BI, ] [   Depositional Environment ]
        [      ][           ] [   Ichnology                   ] [   Interpretation, Surfaces ]

    Facies / E-facies (set in the reviewer's final inspection, after Step 9)
    are drawn on one line under the Depositional Environment heading; not
    drawn when blank, so earlier tiles keep their layout.

    Rows are made to stack top-to-bottom with no gaps (Step 4: PDF / movie):
      - no top/bottom margins; every row has the same width and column positions
      - left depth column: tick + depth at the top of the core (and at the
        base of the last tile of a continuous run), with the box/tile id
      - provenance (model, edited by user, date) in small grey text at the
        bottom of the green panel

    Scale: every tile is drawn at the same pixels-per-foot, so a 0.5 ft tile
    is IMAGE_HEIGHT tall. Each row is exactly as tall as its core image, so
    the depth scale is the same all the way down the stripe; the text panels
    are squashed to that height (text shrinks as far as needed to fit).

    Text size is chosen automatically: it starts at the normal size and
    shrinks a little at a time until the longest panel fits.

    Output file names keep the depth ending ("..._1149.30_1149.50.jpg") so
    CoreSegment2Video.py can read the depths.

    05-CoreTileReviewer.py calls render_and_save() on every Save, so output tiles
    appear as you work. Running this file directly re-renders ALL saved
    records (e.g. after changing the layout settings below).

Prerequisites:
    pip install Pillow

Usage:
    Run the script and select the tiles folder (contains tile_manifest.csv).
    Records are read from the sibling folder CorePhotoJSON and pictures are
    written to the sibling folder OutPutTiles.
=============================================================================
"""

import os
import core_ui
import glob
import json
from PIL import Image, ImageDraw, ImageFont

from core_loader import load
composite = load("CoreTileComposite")

# ==========================================
# --- LAYOUT SETTINGS (pixels) ---
# ==========================================
JSON_FOLDER_NAME = "CorePhotoJSON"
OUTPUT_FOLDER_NAME = "OutPutTiles"
NOMINAL_TILE_LENGTH = core_ui.default_tile_length()   # depth drawn IMAGE_HEIGHT tall (0.5 ft or 0.2 m)
IMAGE_HEIGHT = 1600         # height of a nominal (0.5 ft / 0.2 m) tile and of the text panels
PANEL_WIDTH = 1050          # width of each coloured text panel
SIDE_MARGIN = 30            # white margin at the left and right edges (no top/bottom margin)
DEPTH_COL_WIDTH = 260       # depth labels column, left of the core
CORE_COL_WIDTH = 1000       # core image column (images are centred; wider ones are shrunk to fit)
GAP = 40                    # space between columns
PANEL_PAD = 30              # space inside the panel border
PROVENANCE_HEIGHT = 40      # room at the bottom of the green panel for the small provenance line
BODY_SIZE = 40              # normal body text size (shrinks automatically to fit)
HEAD_SIZE = 42              # normal heading size
MIN_SCALE = 0.1             # smallest text, as a fraction of normal (short tiles get small text)
JPEG_QUALITY = 92
DPI = 400                   # stored in the JPEG for printing

YELLOW = (250, 253, 217)
GREEN = (207, 253, 235)
BORDER = (40, 40, 40)
TEXT = (15, 15, 15)
GREY = (110, 110, 110)
FONT_FILES = {               # Windows fonts; PIL default is used if missing
    'body': "C:/Windows/Fonts/times.ttf",
    'head': "C:/Windows/Fonts/arialbd.ttf",
    'depth': "C:/Windows/Fonts/arialbd.ttf",
    'small': "C:/Windows/Fonts/arial.ttf",
}
# ==========================================

BULLET = "\u2022 "
_font_cache = {}


def font(kind, size):
    key = (kind, int(size))
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(FONT_FILES[kind], int(size))
        except OSError:
            _font_cache[key] = ImageFont.load_default()
    return _font_cache[key]


# ---------- text layout ----------
# A panel is a list of blocks:
#   ('head', text)                    bold heading on its own line
#   ('para', [(text, kind), ...])     paragraph; runs may mix bold and body (e.g. "Summary:" + text)
#   ('bullet', text)                  bullet with hanging indent
#   ('space', fraction_of_line)       vertical gap

def layout(blocks, width, scale):
    """Return (draw_ops, total_height). draw_ops = [(x, y, text, font)]."""
    body = font('body', BODY_SIZE * scale)
    head_size = HEAD_SIZE * scale
    line_h = BODY_SIZE * scale * 1.22
    measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    ops, y = [], 0.0

    def flow(runs, indent_first, indent_rest):
        nonlocal y
        words = [(w, k) for text, k in runs for w in text.split()]
        x = indent_first
        line_has_words = False
        for word, kind in words:
            f = font('head', head_size * 0.95) if kind == 'bold' else body
            w = measure.textlength(word, font=f)
            space = measure.textlength(" ", font=f)
            if line_has_words and x + space + w > width:
                y += line_h
                x = indent_rest
                line_has_words = False
            if line_has_words:
                x += space
            ops.append((x, y, word, f))
            x += w
            line_has_words = True
        y += line_h

    for kind, content in blocks:
        if kind == 'head':
            ops.append((0, y, content, font('head', head_size)))
            y += head_size * 1.3
        elif kind == 'para':
            flow(content, 0, 0)
        elif kind == 'bullet':
            indent = measure.textlength(BULLET, font=body)
            ops.append((0, y, BULLET.strip(), body))
            flow([(content, 'body')], indent, indent)
        elif kind == 'space':
            y += line_h * content
    return ops, y


def panel_blocks(record):
    """Text blocks for the yellow and green panels."""
    status = record.get('status')
    fin = record.get('final') or {}
    if status == 'skipped':
        return [], [('para', [("Not interpreted", 'bold'), ("(tile skipped during review).", 'body')])]
    if status == 'empty':
        return [], [('para', [("Summary:", 'bold'), ("EMPTY - no core in this interval.", 'body')])]

    yellow = [('head', "Lithology & Physical Sedimentary Structures")]
    # Process code (added 2026-12-16): not drawn when blank or "n/a" (older records, or no F/W/T process readable)
    # Sand % and biofacies (added 2026-12-17) share those lines, so the layout gains no extra lines.
    line = []
    if fin.get('dominant_lithology') and fin['dominant_lithology'].strip().lower() not in ("n/a", "na"):
        line.append(f"Lithology: {fin['dominant_lithology']}")          # added 2026-12-17b
    if fin.get('grain_size'):                                            # added 2026-12-21
        rng = (f" ({fin.get('grain_size_finest') or '?'} - {fin.get('grain_size_coarsest') or '?'})"
               if fin.get('grain_size_finest') or fin.get('grain_size_coarsest') else "")
        line.append(f"Grain size: {fin['grain_size']}{rng}")
    if fin.get('sand_percent') is not None:
        line.append(f"Sand: {fin['sand_percent']}%")
    if fin.get('ainsworth_code') and fin['ainsworth_code'].strip().lower() not in ("n/a", "na"):
        line.append(f"Process Code: {fin['ainsworth_code']}")
    if line:
        yellow.append(('bullet', "    ".join(line)))
    line = []
    if fin.get('bioturbation_index'):
        line.append(f"Bioturbation Index: {fin['bioturbation_index']}")
    if fin.get('biofacies') and fin['biofacies'].strip().lower() not in ("n/a", "na"):
        line.append(f"Biofacies: {fin['biofacies']}")
    if line:
        yellow.append(('bullet', "    ".join(line)))
    yellow += [('bullet', s) for s in fin.get('lithology_structures', [])]
    # Fossils & Grains and Diagenesis are drawn only when they have text, so clastic
    # rows (where they are normally empty) keep the original layout.
    if fin.get('biota'):
        yellow += [('space', 0.6), ('head', "Fossils & Grains")]
        yellow += [('bullet', s) for s in fin['biota']]
    yellow += [('space', 0.6), ('head', "Ichnology")]
    yellow += [('bullet', s) for s in fin.get('ichnology', [])]

    green = [('para', [("Summary:", 'bold'), (fin.get('summary', ''), 'body')]),
             ('space', 0.6), ('head', "Depositional Environment Interpretation")]
    # Facies / e-facies (added 2026-12-22): set in the final inspection after Step 9; not drawn when blank
    line = []
    for key, label in (('facies', "Facies"), ('e_facies', "E-facies")):
        if fin.get(key):
            name = fin.get(f"{key}_name")
            line.append(f"{label}: {fin[key]}" + (f" ({name})" if name else ""))
    if line:
        green.append(('bullet', "    ".join(line)))
    green += [('bullet', s) for s in fin.get('depositional_environment', [])]
    if fin.get('diagenesis'):
        green += [('space', 0.6), ('head', "Diagenesis & Porosity")]
        green += [('bullet', s) for s in fin['diagenesis']]
    surfaces = fin.get('candidate_surfaces') or []
    if surfaces:
        green += [('space', 0.6), ('head', "Candidate Surfaces")]
        green += [('bullet', s if isinstance(s, str) else str(s)) for s in surfaces]
    return yellow, green


def fit_scale(panels, width, height):
    """Largest text scale (1.0 down to MIN_SCALE) at which every panel fits."""
    scale = 1.0
    while scale > MIN_SCALE:
        if all(layout(b, width, scale)[1] <= height for b in panels):
            return scale
        scale *= 0.95                       # 5% smaller each try
    return MIN_SCALE


_manifest_cache = {}


def run_position(record, tiles_dir):
    """(top_of_run, base_of_run): is the depth-continuous tile above / below missing?"""
    if tiles_dir not in _manifest_cache:
        rows = composite.load_manifest(tiles_dir)
        _manifest_cache[tiles_dir] = (rows, {r['tile_file']: k for k, r in enumerate(rows)})
    rows, index = _manifest_cache[tiles_dir]
    if record['tile_file'] not in index:
        return True, True
    above, below, _, _ = composite.neighbours(rows, index[record['tile_file']])
    return above is None, below is None


def row_width():
    return SIDE_MARGIN + DEPTH_COL_WIDTH + CORE_COL_WIDTH + GAP + PANEL_WIDTH + GAP + PANEL_WIDTH + SIDE_MARGIN


def render_record(record, tiles_dir):
    """Build the output-tile row (PIL Image) for one saved record."""
    tile = Image.open(os.path.join(tiles_dir, record['tile_file'])).convert("RGB")
    span = record['depth_bottom'] - record['depth_top']
    img_h = max(1, round(IMAGE_HEIGHT * span / NOMINAL_TILE_LENGTH))
    img_w = max(1, round(tile.width * img_h / tile.height))
    if img_w > CORE_COL_WIDTH:                       # unusually wide core: shrink to fit the column
        img_h = round(img_h * CORE_COL_WIDTH / img_w)
        img_w = CORE_COL_WIDTH
    tile = tile.resize((img_w, img_h), Image.Resampling.LANCZOS)

    top_of_run, base_of_run = run_position(record, tiles_dir)
    H = img_h                                         # row is exactly as tall as the core image
    page = Image.new("RGB", (row_width(), H), "white")
    draw = ImageDraw.Draw(page)

    x_core = SIDE_MARGIN + DEPTH_COL_WIDTH
    y_img = 0
    page.paste(tile, (x_core + (CORE_COL_WIDTH - img_w) // 2, y_img))

    # Depth column: tick + label at the core top; also at the base of a run
    x_tick = SIDE_MARGIN + DEPTH_COL_WIDTH - 10
    f_depth, f_id = font('depth', 44), font('small', 28)
    strip = record.get('strip_name', '')
    tile_id = os.path.splitext(record['tile_file'])[0][len(strip) + 1:].split('_')[0]   # e.g. "T02"
    draw.line([(x_tick - 60, y_img + 1), (x_tick, y_img + 1)], fill=TEXT, width=4)
    draw.text((SIDE_MARGIN, y_img + 10), f"{record['depth_top']:.2f}", font=f_depth, fill=TEXT)
    draw.text((SIDE_MARGIN, y_img + 62), f"{strip.split('-')[-1]} {tile_id}", font=f_id, fill=GREY)
    if base_of_run:
        y_base = y_img + img_h - 2
        draw.line([(x_tick - 60, y_base), (x_tick, y_base)], fill=TEXT, width=4)
        draw.text((SIDE_MARGIN, y_base - 56), f"{record['depth_bottom']:.2f}", font=f_depth, fill=TEXT)

    # Text panels (full row height, so panels join up when rows are stacked)
    x_yellow = x_core + CORE_COL_WIDTH + GAP
    x_green = x_yellow + PANEL_WIDTH + GAP
    inner_w = PANEL_WIDTH - 2 * PANEL_PAD
    inner_h = H - 2 * PANEL_PAD - PROVENANCE_HEIGHT
    yellow, green = panel_blocks(record)
    scale = fit_scale([yellow, green], inner_w, inner_h)
    for x0, colour, blocks in ((x_yellow, YELLOW, yellow), (x_green, GREEN, green)):
        draw.rectangle([x0, 0, x0 + PANEL_WIDTH, H - 1], fill=colour, outline=BORDER, width=2)
        ops, _ = layout(blocks, inner_w, scale)
        for x, y, text, f in ops:
            draw.text((x0 + PANEL_PAD + x, PANEL_PAD + y), text, font=f, fill=TEXT)

    # Provenance, small grey line at the bottom of the green panel
    edited = "edited by user" if record.get('edited_by_user') else "AI text unchanged"
    if record.get('reviewed') is False:
        edited = "unsupervised - not reviewed"
    prov = (f"{record.get('model', '?')}  |  {edited}  |  {str(record.get('saved_at', '?'))[:10]}"
            f"  |  {len(record.get('redo_history', []))} attempt(s)")
    if record.get('status') == 'skipped':
        prov = f"skipped during review  |  {str(record.get('saved_at', '?'))[:10]}"
    draw.text((x_green + PANEL_PAD, H - PANEL_PAD - 26), prov, font=font('small', 24), fill=GREY)
    return page


def render_and_save(record, tiles_dir):
    """Render one record into OutPutTiles (sibling of the tiles folder). Returns the file path."""
    out_dir = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), OUTPUT_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, os.path.splitext(record['tile_file'])[0] + ".jpg")
    render_record(record, tiles_dir).save(path, quality=JPEG_QUALITY, dpi=(DPI, DPI))
    return path


def render_all(tiles_dir, progress=None):
    """Redraw every saved record. progress: optional ProgressWindow (shows the tile, can stop the run).
    Returns (tiles drawn, tiles in all)."""
    json_dir = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), JSON_FOLDER_NAME)
    files = sorted(glob.glob(os.path.join(json_dir, "*.json")))
    done = 0
    for k, f in enumerate(files, 1):
        name = os.path.splitext(os.path.basename(f))[0]
        if progress:
            progress.update(k - 1, len(files), f"Drawing {name}")
            if progress.stopped:
                break
        with open(f, encoding="utf-8") as fh:
            path = render_and_save(json.load(fh), tiles_dir)
        done = k
        print(f"  {k}/{len(files)}  {os.path.basename(path)}")
    if progress and not progress.stopped:
        progress.update(done, len(files), "Finished")
    return done, len(files)


SPLASH_TITLE = "Redraw all log rows"
SPLASH_TEXT = """
This step redraws every finished log row in OutPutTiles from the saved records in CorePhotoJSON.

Step 5 already draws each row when you save it, so you only need this after changing the row layout (fonts, column widths, colours) or after editing records by hand.

Each row has the depth column, the core photo, a yellow panel (lithology, structures, fossils and grains if any, ichnology) and a green panel (summary, environment, diagenesis if any, surfaces), all squeezed to the height of the core photo. Every row uses the same scale (pixels per foot), so rows stack into a continuous log with no breaks.
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    root.attributes('-topmost', False)
    tiles_dir = core_ui.ask_folder("Select tiles folder (contains tile_manifest.csv)", "CorePhotoTiles",
                                   core_ui.TILE_FOLDER_TYPES)
    if not tiles_dir:
        return
    prog = core_ui.ProgressWindow(root, "Build finished tiles", "Drawing the finished log rows (OutPutTiles)")
    n, total = render_all(tiles_dir, prog)
    stopped = prog.stopped
    prog.close()
    out_dir = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), OUTPUT_FOLDER_NAME)
    if stopped:
        messagebox.showinfo("Stopped", f"Stopped after {n} of {total} tiles. Those were written to:\n{out_dir}\n\n"
                                       "Run this step again to redraw them all.")
    else:
        messagebox.showinfo("Done", f"{n} output tiles written to:\n{out_dir}")


if __name__ == "__main__":
    main()
