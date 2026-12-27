#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Photo Tiler   (Workflow Step 2)
=============================================================================
Description:
    Cuts each extracted core strip (one continuous vertical image per box)
    into small depth-registered tiles, ready to send to the AI one at a time
    for facies / ichnology interpretation (Step 3).

    Tiles are cut on whole-depth boundaries (e.g. every 0.5 ft: 1149.5-1150.0,
    1150.0-1150.5, ...), so tile edges line up with the chalk depth marks.
    Partial tiles at the top/bottom of a strip are kept, but slivers shorter
    than MIN_TILE_FRACTION of a tile are merged into their neighbour.

    Depth -> pixel conversion is linear: the strip is assumed to span its
    top-to-bottom depth evenly (no missing core inside the strip).

Filename check (review screen):
    Before any tiles are cut, every strip is listed with its depths, span,
    and pixels-per-depth-unit, plus any problems found:
      SKIP  - no depths in name, or top = bottom (strips of any length are fine)
      WARN  - pixels-per-unit far from the other strips (depth range likely
              wrong), or depth range overlapping another strip
      gap   - (info only) missing interval above this strip
    Press "Continue" to tile all non-SKIP strips, or "Cancel" to stop,
    fix the filenames, and run again.

Input file naming (required):
    <name>_<depth1>_<depth2>.jpg   or  <name>_<depth1>_<depth2>_.jpg
    e.g. "R168a-box01_1149.3_1156.4_.JPG". Depths may be in either order;
    the smaller is taken as the top.

Output:
    <OUTPUT_FOLDER>/<name>_T01_1149.30_1149.50.jpg   (one file per tile)
    <OUTPUT_FOLDER>/tile_manifest.csv                 (one row per tile)
    A progress window shows the strip and tile count. Its Stop button ends the
    run early; the manifest is then not written, so run the step again.

Prerequisites:
    pip install opencv-python numpy Pillow

Usage:
    1. Run the script. Choose the folder of extracted strips
       (e.g. CoreIntrpTst01/CorePhotoStrips).
    2. Enter the tile length and check its unit (default 0.5 ft or 0.2 m).
       The unit starts as the project's depth unit; changing it here changes
       it for the whole project.
    3. Review the filename check, then Continue or Cancel.
    4. Tiles go to the sibling folder "CorePhotoTiles" (created if missing).
=============================================================================
"""

import os
import core_ui
import re
import csv
import math
import statistics
import cv2
from PIL import Image
import tkinter as tk
from tkinter import messagebox

# ==========================================
# --- SETTINGS ---
# ==========================================
MIN_TILE_LENGTH = 0.05       # shortest tile length accepted (ft or m)
MIN_TILE_FRACTION = 0.25     # end slivers shorter than this x tile length merge into neighbour
PX_PER_UNIT_TOLERANCE = 0.25 # warn if a strip's px/unit differs from the median by more than 25%
OUTPUT_FOLDER_NAME = "CorePhotoTiles"
JPEG_QUALITY = 95
# ==========================================

# name, depth1, depth2, optional trailing separator, extension
DEPTH_PATTERN = re.compile(
    r'^(.*?)[_ -](\d+(?:\.\d+)?)[_ -](\d+(?:\.\d+)?)[_ -]?\.(?:jpg|jpeg|png)$', re.IGNORECASE)
EPS = 1e-6


def parse_strip_name(filename):
    """Return (name, top, bottom) from 'name_d1_d2.jpg', or None if no depths found."""
    m = DEPTH_PATTERN.match(filename)
    if not m:
        return None
    name = m.group(1).replace(" ", "")          # "R168a-box 01" -> "R168a-box01"
    d1, d2 = float(m.group(2)), float(m.group(3))
    return name, min(d1, d2), max(d1, d2)


def check_strips(input_dir):
    """Read every strip's name and image size, and flag problems. Nothing is written."""
    files = sorted(f for f in os.listdir(input_dir)
                   if f.lower().endswith(('.jpg', '.jpeg', '.png')))
    strips = []
    for f in files:
        s = {'file': f, 'name': None, 'top': None, 'bot': None, 'span': None,
             'height': None, 'width': None, 'ppu': None, 'status': 'OK', 'notes': []}
        strips.append(s)

        parsed = parse_strip_name(f)
        if not parsed:
            s['status'] = 'SKIP'
            s['notes'].append("no _top_bottom depths in name")
            continue
        s['name'], s['top'], s['bot'] = parsed
        s['span'] = s['bot'] - s['top']

        try:
            with Image.open(os.path.join(input_dir, f)) as im:   # reads size only, fast
                s['width'], s['height'] = im.size
        except OSError:
            s['status'] = 'SKIP'
            s['notes'].append("cannot read image")
            continue

        if s['span'] <= 0:
            s['status'] = 'SKIP'
            s['notes'].append("top = bottom")
        else:
            s['ppu'] = s['height'] / s['span']

    # Pixels-per-unit should be similar for every strip (same camera, same box size)
    good = [s for s in strips if s['status'] != 'SKIP']
    if len(good) >= 3:
        median_ppu = statistics.median(s['ppu'] for s in good)
        for s in good:
            diff = s['ppu'] / median_ppu - 1
            if abs(diff) > PX_PER_UNIT_TOLERANCE:
                s['status'] = 'WARN'
                s['notes'].append(f"px/unit {diff:+.0%} vs median {median_ppu:.0f}")

    # Overlaps and gaps between depth-sorted strips
    good.sort(key=lambda s: s['top'])
    for a, b in zip(good, good[1:]):
        if b['top'] < a['bot'] - EPS:
            b['status'] = 'WARN'
            b['notes'].append(f"overlaps {a['name']}")
        elif b['top'] > a['bot'] + EPS:
            b['notes'].append(f"gap {b['top'] - a['bot']:.2f} above")
    return strips


def format_report(strips, output_dir):
    """Text table shown on the review screen (and printed to the console)."""
    lines = [f"{'File':<34}{'Top':>9}{'Bottom':>9}{'Span':>9}{'Height':>8}{'px/unit':>9}  Status",
             "-" * 96]
    for s in strips:
        # Right-aligned number in a fixed-width column, or "-" if missing
        num = lambda v, w, fmt: (" " + format(v, fmt) if v is not None else "-").rjust(w)
        lines.append(f"{s['file'][:33]:<34}{num(s['top'], 9, '.2f')}{num(s['bot'], 9, '.2f')}"
                     f"{num(s['span'], 9, '.2f')}{num(s['height'], 8, 'd')}{num(s['ppu'], 9, '.0f')}  "
                     f"{s['status']:<5}{'; '.join(s['notes'])}")
    n = {k: sum(s['status'] == k for s in strips) for k in ('OK', 'WARN', 'SKIP')}
    lines += ["-" * 96,
              f"{n['OK']} OK   {n['WARN']} WARN (will be tiled)   {n['SKIP']} SKIP (will NOT be tiled)"]
    if os.path.isdir(output_dir):
        existing = [f for f in os.listdir(output_dir) if f.lower().endswith('.jpg')]
        if existing:
            lines.append(f"Note: output folder already holds {len(existing)} .jpg files; "
                         "files with the same name will be overwritten.")
    return "\n".join(lines)


def review_screen(root, report_text, can_continue):
    """Show the check report; return True if the user presses Continue."""
    result = {'go': False}
    win = tk.Toplevel(root)
    win.title("Strip filename check - review before tiling")
    win.attributes('-topmost', True)

    text = tk.Text(win, font=("Consolas", 10), width=110, height=30, wrap="none")
    text.insert("1.0", report_text)
    for tag, colour in (("SKIP", "red"), ("WARN", "darkorange")):
        text.tag_config(tag, foreground=colour)
        start = "1.0"
        while (pos := text.search(f"  {tag} ", start, stopindex="end")):
            text.tag_add(tag, f"{pos} linestart", f"{pos} lineend")
            start = f"{pos} lineend"
    text.config(state="disabled")
    text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

    buttons = tk.Frame(win)
    buttons.pack(pady=(0, 8))

    def finish(go):
        result['go'] = go
        win.destroy()

    tk.Button(buttons, text="Continue - tile OK/WARN strips", width=30,
              state="normal" if can_continue else "disabled",
              command=lambda: finish(True)).pack(side=tk.LEFT, padx=6)
    tk.Button(buttons, text="Cancel - fix names first", width=30,
              command=lambda: finish(False)).pack(side=tk.LEFT, padx=6)
    win.protocol("WM_DELETE_WINDOW", lambda: finish(False))
    root.wait_window(win)
    return result['go']


def tile_boundaries(top, bot, tile_len):
    """Depths where the strip is cut: the strip ends plus every whole multiple of tile_len between them."""
    cuts = [top]
    k = math.floor(top / tile_len + EPS) + 1
    while k * tile_len < bot - EPS:
        cuts.append(round(k * tile_len, 4))
        k += 1
    cuts.append(bot)

    # Merge a too-short first or last piece into its neighbour
    min_len = MIN_TILE_FRACTION * tile_len
    if len(cuts) > 2 and cuts[1] - cuts[0] < min_len:
        cuts.pop(1)
    if len(cuts) > 2 and cuts[-1] - cuts[-2] < min_len:
        cuts.pop(-2)
    return cuts


def cut_tiles(input_dir, output_dir, strips, tile_len, progress=None):
    """Cut tiles for every strip not marked SKIP and write the manifest.
    progress: optional core_ui.ProgressWindow (shows the strip and tile, can stop the run).
    Returns (manifest rows, tiles planned, finished). If stopped, finished is False and
    any earlier manifest is left as it was."""
    os.makedirs(output_dir, exist_ok=True)
    jobs = [(s, tile_boundaries(s['top'], s['bot'], tile_len))
            for s in sorted((s for s in strips if s['status'] != 'SKIP'), key=lambda s: s['top'])]
    total = sum(len(cuts) - 1 for _, cuts in jobs)
    rows = []
    done = 0                                     # tiles dealt with, including those of unreadable strips
    for n, (s, cuts) in enumerate(jobs, start=1):
        label = f"Strip {n} of {len(jobs)}: {s['file']}"
        if progress:
            progress.update(done, total, label)
            if progress.stopped:
                return rows, total, False
        img = cv2.imread(os.path.join(input_dir, s['file']))
        if img is None:
            print(f"  could not read {s['file']} - skipped")
            done += len(cuts) - 1
            continue
        for i, (d_top, d_bot) in enumerate(zip(cuts, cuts[1:]), start=1):
            y1 = round((d_top - s['top']) * s['ppu'])
            y2 = round((d_bot - s['top']) * s['ppu'])
            tile_name = f"{s['name']}_T{i:02d}_{d_top:.2f}_{d_bot:.2f}.jpg"
            cv2.imwrite(os.path.join(output_dir, tile_name), img[y1:y2],
                        [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            rows.append({
                'tile_file': tile_name, 'source_strip': s['file'], 'strip_name': s['name'],
                'tile_index': i, 'depth_top': f"{d_top:.2f}", 'depth_bottom': f"{d_bot:.2f}",
                'px_top': y1, 'px_bottom': y2, 'width_px': s['width'], 'height_px': y2 - y1,
                'check_status': s['status'],
            })
            done += 1
            if progress:
                progress.update(done, total, label)
                if progress.stopped and done < total:
                    return rows, total, False
        print(f"  {s['file']}: {len(cuts) - 1} tiles")

    # Manifest: one row per tile, shallowest first (feeds Step 3)
    if rows:
        with open(os.path.join(output_dir, "tile_manifest.csv"), "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    return rows, total, True


SPLASH_TITLE = "Core strips -> short depth tiles"
SPLASH_TEXT = """
This step cuts each depth-named core strip into short, depth-registered tiles (0.5 ft by default, or 20 cm when the project's depth unit is meters). Each tile is one interpretation unit for Gemini in Step 5.

How it works
- Pick the CorePhotoStrips folder, then the tile length and its unit (ft or m). The unit must match the depths in the strip names; changing it here changes the project's depth unit.
- First a check report lists every strip: its depth span, its pixels per depth unit, and any gaps or overlaps with its neighbours. Unusual values usually mean a typing mistake in a file name (e.g. 1158.6 typed as 1185.6). Cancel to fix names, or Continue.
- The strips are then cut into tiles named with their own depths (e.g. R168a-box01_T03_1150.00_1150.50.jpg) in CorePhotoTiles, together with tile_manifest.csv, the list that keeps the tiles in depth order for the later steps.

Tile boundaries fall on whole multiples of the tile length (1150.0, 1150.5 ...), so tiles from different strips line up; very short end pieces are merged into the tile next to them.
"""


def ask_tile_length(root, unit):
    """Ask for the tile length and its unit, starting from the project's unit.
    Returns (length, unit), or None if cancelled."""
    result = {'value': None}
    win = tk.Toplevel(root)
    win.title("Tile length")
    win.attributes('-topmost', True)
    win.resizable(False, False)
    length = tk.StringVar(value=f"{core_ui.default_tile_length(unit):g}")
    unit_var = tk.StringVar(value=unit)
    shown = {'unit': unit}

    def unit_changed(*_):
        # Swap in the new unit's default, unless another length was typed
        if length.get().strip() == f"{core_ui.default_tile_length(shown['unit']):g}":
            length.set(f"{core_ui.default_tile_length(unit_var.get()):g}")
        shown['unit'] = unit_var.get()

    row = tk.Frame(win)
    row.pack(padx=16, pady=(14, 4))
    tk.Label(row, text="Tile length:").pack(side=tk.LEFT)
    entry = tk.Entry(row, textvariable=length, width=8)
    entry.pack(side=tk.LEFT, padx=6)
    tk.OptionMenu(row, unit_var, *core_ui.UNIT_WORDS, command=unit_changed).pack(side=tk.LEFT)
    tk.Label(win, text="Use the unit of the depths in the strip names.\n"
                       "Changing it here changes the project's depth unit.",
             fg="#555555", justify="left").pack(padx=16, pady=4)

    def ok(*_):
        try:
            value = float(length.get())
        except ValueError:
            value = 0
        if not (MIN_TILE_LENGTH <= value < math.inf):
            messagebox.showwarning("Tile length", f"Enter a number of at least {MIN_TILE_LENGTH}.", parent=win)
            return
        result['value'] = (value, unit_var.get())
        win.destroy()

    buttons = tk.Frame(win)
    buttons.pack(pady=(4, 12))
    tk.Button(buttons, text="OK", width=10, command=ok).pack(side=tk.LEFT, padx=6)
    tk.Button(buttons, text="Cancel", width=10, command=win.destroy).pack(side=tk.LEFT, padx=6)
    win.bind("<Return>", ok)
    win.bind("<Escape>", lambda e: win.destroy())
    entry.focus_force()
    entry.select_range(0, tk.END)
    root.wait_window(win)
    return result['value']


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    root.attributes('-topmost', False)

    input_dir = core_ui.ask_folder("Select folder of extracted core strips", "CorePhotoStrips",
                                   core_ui.PHOTO_TYPES)
    if not input_dir:
        return
    old_unit = core_ui.depth_unit()
    answer = ask_tile_length(root, old_unit)
    if not answer:
        return
    tile_len, unit = answer
    output_dir = os.path.join(os.path.dirname(os.path.normpath(input_dir)), OUTPUT_FOLDER_NAME)

    # --- Step A: check names and show the review screen ---
    strips = check_strips(input_dir)
    report = format_report(strips, output_dir)
    print(report)
    can_continue = any(s['status'] != 'SKIP' for s in strips)
    if not review_screen(root, report, can_continue):
        print("Cancelled - no tiles written.")
        return

    # --- Step B: cut the tiles ---
    print(f"\nTiling {input_dir}\n   ->  {output_dir}")
    prog = core_ui.ProgressWindow(root, "Cut tiles", "Cutting the core strips into tiles (CorePhotoTiles)")
    try:
        rows, total, finished = cut_tiles(input_dir, output_dir, strips, tile_len, prog)
    finally:
        prog.close()
    if not finished:
        print(f"Stopped after {len(rows)} of {total} tiles - manifest not written.")
        messagebox.showinfo("Stopped", f"Stopped after {len(rows)} of {total} tiles. Those were saved to:\n{output_dir}\n\n"
                                       "The tile list (tile_manifest.csv) was not updated. "
                                       "Run this step again to cut all the tiles.")
        return
    if unit != old_unit:
        core_ui.set_project_setting("depth_unit", unit)      # the later steps read it from here
    messagebox.showinfo("Tiling complete", f"{len(rows)} tiles saved to:\n{output_dir}")


if __name__ == "__main__":
    main()
