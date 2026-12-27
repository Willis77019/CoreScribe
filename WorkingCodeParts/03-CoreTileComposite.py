#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Tile Composite Builder   (Workflow Step 3a)
=============================================================================
Description:
    Builds the image that is sent to the AI for each tile: three tiles
    stacked top-to-bottom, with a label column on the left:

        ABOVE   (shallower context)
        TARGET  (the tile being logged - yellow border)
        BELOW   (deeper context)

    The order comes from tile_manifest.csv (written by 02-CorePhotoTiler.py).
    A neighbour is only shown if it is depth-continuous with the target
    (its bottom depth = target top depth, or its top depth = target bottom
    depth). Across a depth gap, or at the top/bottom of the core, a grey
    "NO TILE" panel is shown instead, so the AI never mistakes a gap for a
    geological contact. Tiles from the next box ARE used as neighbours when
    the depths are continuous.

    Step 3 imports build_composite() and creates composites on the fly.
    Running this file directly writes every composite to a preview folder
    so the layout can be checked by eye.

Prerequisites:
    pip install opencv-python numpy

Usage (preview):
    1. Run the script and select the tiles folder (contains tile_manifest.csv).
    2. Composites are written to <tiles folder>/_composite_preview/
       A progress window shows the tile count; its Stop button ends the run early.
=============================================================================
"""

import os
import core_ui
import csv
import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox

# ==========================================
# --- LAYOUT SETTINGS ---
# ==========================================
LABEL_WIDTH = 250            # width of the left label column (px)
TITLE_FONT_SCALE = 0.9      # size of "ABOVE" / "TARGET" / "BELOW"
DETAIL_FONT_SCALE = 0.7     # size of the depth and "(log this)" / "(context)" lines
DETAIL_LINE_STEP = 30       # vertical spacing between detail lines (px)
PAD = 10                     # outer margin (px)
GAP = 14                     # vertical space between the three panels (px)
TARGET_BORDER = 6            # thickness of the yellow frame round the TARGET tile
MISSING_PANEL_HEIGHT = 140   # height of the grey "NO TILE" panel
DEPTH_MATCH_TOL = 0.01       # depths closer than this count as continuous
FONT = cv2.FONT_HERSHEY_SIMPLEX

BG = (35, 35, 35)            # colours are BGR (OpenCV order)
WHITE = (235, 235, 235)
GREY = (90, 90, 90)
YELLOW = (0, 230, 255)
PREVIEW_FOLDER_NAME = "_composite_preview"
# ==========================================


def load_manifest(tiles_dir):
    """Read tile_manifest.csv, add numeric depths, and sort shallowest first."""
    with open(os.path.join(tiles_dir, "tile_manifest.csv"), newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r['top'] = float(r['depth_top'])
        r['bot'] = float(r['depth_bottom'])
    rows.sort(key=lambda r: r['top'])
    return rows


def neighbours(rows, i):
    """Return (above_row, below_row, above_reason, below_reason). A row is None if not continuous."""
    t = rows[i]
    above = rows[i - 1] if i > 0 else None
    below = rows[i + 1] if i + 1 < len(rows) else None
    above_reason = below_reason = ""
    if above is None:
        above_reason = "top of core set"
    elif abs(above['bot'] - t['top']) > DEPTH_MATCH_TOL:
        above_reason = f"depth gap|{above['bot']:.2f}-{t['top']:.2f}"
        above = None
    if below is None:
        below_reason = "base of core set"
    elif abs(below['top'] - t['bot']) > DEPTH_MATCH_TOL:
        below_reason = f"depth gap|{t['bot']:.2f}-{below['top']:.2f}"
        below = None
    return above, below, above_reason, below_reason


def _put_lines(img, lines, x, y, colour, scale=0.6, thick=1, step=26):
    for k, line in enumerate(lines):
        cv2.putText(img, line, (x, y + k * step), FONT, scale, colour, thick, cv2.LINE_AA)


def build_composite(rows, i, tiles_dir):
    """Return the ABOVE/TARGET/BELOW composite image (numpy BGR) for rows[i]."""
    target = rows[i]
    above, below, above_reason, below_reason = neighbours(rows, i)

    panels = []   # (role, row_or_None, image_or_None, reason)
    for role, row, reason in (("ABOVE", above, above_reason),
                              ("TARGET", target, ""),
                              ("BELOW", below, below_reason)):
        img = cv2.imread(os.path.join(tiles_dir, row['tile_file'])) if row else None
        panels.append((role, row, img, reason))

    core_w = max(p[2].shape[1] for p in panels if p[2] is not None)
    heights = [p[2].shape[0] if p[2] is not None else MISSING_PANEL_HEIGHT for p in panels]
    W = PAD + LABEL_WIDTH + core_w + 2 * TARGET_BORDER + PAD
    H = PAD + sum(heights) + 2 * GAP + 2 * TARGET_BORDER + PAD
    canvas = np.full((H, W, 3), BG, dtype=np.uint8)

    x_core = PAD + LABEL_WIDTH + TARGET_BORDER
    y = PAD
    for (role, row, img, reason), h in zip(panels, heights):
        is_target = role == "TARGET"
        if is_target:
            y += TARGET_BORDER
        colour = YELLOW if is_target else WHITE

        if img is not None:
            x = x_core + (core_w - img.shape[1]) // 2      # centre narrower tiles
            canvas[y:y + h, x:x + img.shape[1]] = img
            if is_target:
                cv2.rectangle(canvas, (x - TARGET_BORDER // 2 - 1, y - TARGET_BORDER // 2 - 1),
                              (x + img.shape[1] + TARGET_BORDER // 2, y + h + TARGET_BORDER // 2),
                              YELLOW, TARGET_BORDER)
            depth_text = f"{row['top']:.2f}-{row['bot']:.2f}"
            label = [role, depth_text] + (["(log this)"] if is_target else ["(context)"])
        else:
            cv2.rectangle(canvas, (x_core, y), (x_core + core_w, y + h), GREY, -1)
            _put_lines(canvas, ["NO TILE"], x_core + 10, y + h // 2, WHITE, 0.6, 1)
            label = [role, "none:"] + reason.split("|")   # "|" marks a line break

        _put_lines(canvas, label[:1], PAD + 5, y + 30, colour, TITLE_FONT_SCALE, 2)
        _put_lines(canvas, label[1:], PAD + 5, y + 66, colour, DETAIL_FONT_SCALE, 1, DETAIL_LINE_STEP)
        y += h + GAP + (TARGET_BORDER if is_target else 0)
    return canvas


def write_previews(rows, tiles_dir, out_dir, progress=None):
    """Write the composite of every tile to out_dir. progress: optional core_ui.ProgressWindow
    (shows the tile, can stop the run). Returns the number written."""
    os.makedirs(out_dir, exist_ok=True)
    for i, r in enumerate(rows):
        if progress:
            progress.update(i, len(rows), r['tile_file'])
            if progress.stopped:
                return i
        comp = build_composite(rows, i, tiles_dir)
        name = os.path.splitext(r['tile_file'])[0] + "_composite.jpg"
        cv2.imwrite(os.path.join(out_dir, name), comp, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if i % 25 == 0:
            print(f"  {i + 1}/{len(rows)}")
    if progress:
        progress.update(len(rows), len(rows), "Finished")
    return len(rows)


SPLASH_TITLE = "Context pictures (test tool)"
SPLASH_TEXT = """
This is a helper that Step 5 uses automatically; run it alone only to look at what Gemini will be shown.

For each tile it builds a three-panel picture: the tile ABOVE (shallower), the TARGET tile (framed in yellow - the one being logged) and the tile BELOW (deeper). The neighbours let Gemini judge contacts and trends that cross tile edges.

A grey "NO TILE" panel is shown where there is no continuous core next to the target (a depth gap, or the end of the core), with the reason written beside it.

Run alone, it writes all the pictures into a _composite_preview folder inside CorePhotoTiles so you can page through them.
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    root.attributes('-topmost', False)

    tiles_dir = core_ui.ask_folder("Select tiles folder (contains tile_manifest.csv)", "CorePhotoTiles",
                                   core_ui.TILE_FOLDER_TYPES)
    if not tiles_dir:
        return
    if not os.path.exists(os.path.join(tiles_dir, "tile_manifest.csv")):
        messagebox.showerror("Error", "No tile_manifest.csv in that folder. Run 02-CorePhotoTiler.py first.")
        return

    rows = load_manifest(tiles_dir)
    out_dir = os.path.join(tiles_dir, PREVIEW_FOLDER_NAME)
    prog = core_ui.ProgressWindow(root, "Context pictures", "Building the context pictures (_composite_preview)")
    try:
        n = write_previews(rows, tiles_dir, out_dir, prog)
    finally:
        prog.close()
    if n < len(rows):
        messagebox.showinfo("Stopped", f"Stopped after {n} of {len(rows)} composites. Those were written to:\n{out_dir}\n\n"
                                       "Run this step again to build them all.")
        return
    messagebox.showinfo("Done", f"{len(rows)} composites written to:\n{out_dir}")


if __name__ == "__main__":
    main()
