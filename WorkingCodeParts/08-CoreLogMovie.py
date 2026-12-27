#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Log Movie   (Workflow Step 4b - scrolling movie output)
=============================================================================
Description:
    Stacks the interpreted output rows (drawn by 06-CoreTileRenderer.py from the
    saved records in CorePhotoJSON) into one continuous stripe and scrolls a
    landscape video window along it, like CoreSegment2Video.py does for the
    raw core strips.

    - Each row is scaled to the full video width, so the text panels stay
      readable (1080p or 4K recommended).
    - Speed is set as "seconds per 0.5 ft tile", i.e. reading time per tile.
      The total movie length is shown before you start.
    - Gap banners (shared with the PDF script): "Gap of 15.3 feet (...)" or
      "Not yet interpreted: ..." where the saved depths do not join.
    - Opens with a short title card (title and depth range above the
      CoreScribe splash picture, SplashImages/CoreScribeSplash.jpeg), and
      holds still for a moment at the end.
    - Direction: deep to shallow (up hole, default) or shallow to deep.

    Architecture: every row is rendered once, scaled, and saved to a temp
    folder; frames are then built by cropping only the rows in view (a few
    are kept in memory), so long cores never need huge amounts of RAM.

Prerequisites:
    pip install Pillow opencv-python numpy

Usage:
    Run the script, select the tiles folder (contains tile_manifest.csv),
    fill in the movie settings. The MP4 is saved in the project folder.
=============================================================================
"""

import os
import core_ui
import shutil
import tempfile
import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw

from core_loader import load
renderer = load("CoreTileRenderer")
pdf = load("CoreLogPDF")

# ==========================================
# --- SETTINGS ---
# ==========================================
RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "4K": (3840, 2160)}
FPS = 30                      # frames per second
BANNER_FRACTION = 0.20        # gap banner height as a fraction of the screen height
TITLE_SECONDS = 3             # title card at the start
END_HOLD_SECONDS = 2          # hold still on the last view
CACHE_ROWS = 6                # scaled rows kept in memory while rendering
BACKGROUND = (255, 255, 255)  # colour shown above/below the stripe
TITLE_IMAGE = os.path.join(core_ui.SPLASH_FOLDER, "CoreScribeSplash.jpeg")   # on the title card, under the titles
# ==========================================


def frame_scale(width):
    """Row pixels -> video pixels."""
    return width / renderer.row_width()


def clip_sequence(seq, top=None, base=None):
    """Keep only the tile rows that overlap top..base (whole tiles), plus the
    gap banners between them. Gaps before the first or after the last kept
    row are dropped. top/base None = no limit."""
    tol = pdf.DEPTH_MATCH_TOL
    rows = [k for k, it in enumerate(seq) if it['type'] == 'row'
            and (top is None or it['record']['depth_bottom'] > top + tol)
            and (base is None or it['record']['depth_top'] < base - tol)]
    if not rows:
        return []
    return seq[rows[0]:rows[-1] + 1]


def sequence_span(seq):
    rows = [it['record'] for it in seq if it['type'] == 'row']
    return (rows[0]['depth_top'], rows[-1]['depth_bottom']) if rows else (None, None)


# ---------- movie settings dialog ----------
def ask_settings(root, default_title="", seq=()):
    import tkinter as tk
    win = tk.Toplevel(root)
    win.title("Core log movie - settings")
    win.attributes('-topmost', True)
    full_top, full_base = sequence_span(seq)
    title = tk.StringVar(value=default_title)
    res = tk.StringVar(value="1080p")
    secs = tk.StringVar(value="6")
    direction = tk.StringVar(value="Deep to shallow (up hole)")
    unit = tk.StringVar(value=core_ui.depth_unit())
    top_var = tk.StringVar(value=f"{full_top:.2f}")
    base_var = tk.StringVar(value=f"{full_base:.2f}")
    info = tk.StringVar(value="")
    state = {'top': full_top, 'base': full_base, 'ok': True}

    def seconds_per_tile():
        try:
            return max(float(secs.get()), 0.5)
        except ValueError:
            return 6.0

    def read_interval():
        """-> (top, base, problem text or '')."""
        try:
            t, b = float(top_var.get()), float(base_var.get())
        except ValueError:
            return None, None, "Top and base must be numbers."
        if b <= t:
            return t, b, "Base must be deeper than top."
        return t, b, ""

    def update(*_):
        w, h = RESOLUTIONS[res.get()]
        s = frame_scale(w)
        tile_px = renderer.IMAGE_HEIGHT * s
        text_px = renderer.BODY_SIZE * s
        u = unit.get()
        lines = [f"{w} x {h} pixels, {FPS} frames per second",
                 f"a {renderer.NOMINAL_TILE_LENGTH} {u} tile is {tile_px:.0f} px tall "
                 f"({tile_px / h:.1f} screen heights)",
                 f"normal text about {text_px:.0f} px high (smaller on short or wordy tiles)"]
        t, b, problem = read_interval()
        part = clip_sequence(seq, t, b) if not problem else []
        n = sum(1 for it in part if it['type'] == 'row')
        if problem:
            lines.append(problem)
        elif not n:
            lines.append(f"No saved tiles between {t:.2f} and {b:.2f} {u}.")
        else:
            # gap banners scroll past at the same speed as the tiles
            banner_px = max(20, round(h * BANNER_FRACTION))
            n_gaps = sum(1 for it in part if it['type'] == 'gap')
            total = (n + n_gaps * banner_px / tile_px) * seconds_per_tile() \
                + TITLE_SECONDS + END_HOLD_SECONDS
            p_top, p_base = sequence_span(part)
            whole = n == sum(1 for it in seq if it['type'] == 'row')
            lines.append(f"interval {p_top:.2f} - {p_base:.2f} {u} ({p_base - p_top:.1f} {u}"
                         f"{', whole core' if whole else ', whole tiles only'})")
            lines.append(f"{n} saved tiles" + (f", {n_gaps} gap banner(s)" if n_gaps else "")
                         + f" -> movie about {total / 60:.1f} minutes")
        state.update(top=t, base=b, ok=not problem and n > 0)
        info.set("\n".join(lines))
        make_btn.config(state=tk.NORMAL if state['ok'] else tk.DISABLED)

    def whole_core():
        top_var.set(f"{full_top:.2f}")
        base_var.set(f"{full_base:.2f}")

    depth_row = tk.Frame(win)
    tk.Label(depth_row, text="top").pack(side=tk.LEFT)
    tk.Entry(depth_row, textvariable=top_var, width=10).pack(side=tk.LEFT, padx=(4, 10))
    tk.Label(depth_row, text="base").pack(side=tk.LEFT)
    tk.Entry(depth_row, textvariable=base_var, width=10).pack(side=tk.LEFT, padx=(4, 10))
    tk.Button(depth_row, text="Whole core", command=whole_core).pack(side=tk.LEFT)

    rows = [("Title", tk.Entry(win, textvariable=title, width=50)),
            ("Resolution", tk.OptionMenu(win, res, *RESOLUTIONS, command=update)),
            ("Seconds per tile", tk.Entry(win, textvariable=secs, width=10)),
            ("Depth of interest", depth_row),
            ("Direction", tk.OptionMenu(win, direction, "Deep to shallow (up hole)",
                                        "Shallow to deep (down hole)")),
            ("Depth unit", tk.OptionMenu(win, unit, "ft", "m", command=update))]
    for r, (label, widget) in enumerate(rows):
        tk.Label(win, text=label, anchor="w").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        widget.grid(row=r, column=1, sticky="w", padx=10, pady=4)
    tk.Label(win, textvariable=info, justify="left", fg="blue").grid(row=len(rows), column=0, columnspan=2,
                                                                    sticky="w", padx=10, pady=8)

    result = {}
    def ok():
        if not state['ok']:
            return
        whole = (state['top'] <= full_top + pdf.DEPTH_MATCH_TOL
                 and state['base'] >= full_base - pdf.DEPTH_MATCH_TOL)
        result.update(title=title.get().strip(), res=res.get(), secs=seconds_per_tile(),
                      down=direction.get().startswith("Shallow"), unit=unit.get(),
                      top=None if whole else state['top'], base=None if whole else state['base'])
        win.destroy()
    buttons = tk.Frame(win)
    buttons.grid(row=len(rows) + 1, column=0, columnspan=2, pady=8)
    make_btn = tk.Button(buttons, text="Make movie", width=14, command=ok)
    make_btn.pack(side=tk.LEFT, padx=6)
    tk.Button(buttons, text="Cancel", width=14, command=win.destroy).pack(side=tk.LEFT, padx=6)
    for v in (secs, top_var, base_var):
        v.trace_add("write", update)
    update()
    win.grab_set()
    root.wait_window(win)
    return result or None


# ---------- movie building ----------
def title_card(w, h, title, subtitle):
    """Title and depth range at the top, the CoreScribe splash picture under them (title card
    without the picture if it cannot be read)."""
    card = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(card)
    try:
        pic = Image.open(TITLE_IMAGE).convert("RGB")
    except OSError as e:
        print(f"  title picture not added ({e})")
        pic = None
    spots = ((h * 0.05, h * 0.14) if pic else (h * 0.38, h * 0.52))      # y of title, subtitle
    for text, size, y, colour in ((title, int(h * 0.07), spots[0], (0, 0, 0)),
                                  (subtitle, int(h * 0.045), spots[1], (90, 90, 90))):
        f = renderer.font('head', size)
        while d.textlength(text, font=f) > w * 0.9 and f.size > 10:
            f = renderer.font('head', f.size - 2)
        d.text(((w - d.textlength(text, font=f)) / 2, y), text, font=f, fill=colour)
    if pic:
        top, bottom = round(h * 0.23), round(h * 0.96)            # the room under the titles
        k = min(w * 0.94 / pic.width, (bottom - top) / pic.height)
        pic = pic.resize((max(1, round(pic.width * k)), max(1, round(pic.height * k))), Image.Resampling.LANCZOS)
        card.paste(pic, ((w - pic.width) // 2, top + (bottom - top - pic.height) // 2))
    return cv2.cvtColor(np.array(card), cv2.COLOR_RGB2BGR)


def make_movie(tiles_dir, res, secs_per_tile, down, unit, out_path, progress=print, title=None,
               top=None, base=None, window=None):
    """top/base: optional depth of interest (whole tiles overlapping it are used).
    window: optional core_ui.ProgressWindow; if its Stop is pressed, the unfinished movie file is
    deleted and None is returned."""
    W, H = RESOLUTIONS[res]
    scale = frame_scale(W)
    full = pdf.build_sequence(tiles_dir, unit)
    seq = clip_sequence(full, top, base)
    rows = [it for it in seq if it['type'] == 'row']
    if not rows:
        raise RuntimeError("No saved records found in that interval - interpret some tiles first "
                           "or widen the depth of interest.")
    if not title:
        title = pdf.default_title(tiles_dir, full)
    top = rows[0]['record']['depth_top']
    bot = rows[-1]['record']['depth_bottom']

    # Step 1: render each row (and banner) once, scaled to the video width
    tmp = tempfile.mkdtemp(prefix="coremovie_")
    chunks, y = [], 0
    try:
        for k, item in enumerate(seq):
            if window:
                what = (f"Tile {os.path.splitext(item['record']['tile_file'])[0]}" if item['type'] == 'row'
                        else "Gap banner")
                window.update(k, len(seq), f"Step 1 of 2 - preparing:  {what}")
                if window.stopped:
                    return None
            if item['type'] == 'gap':
                img = pdf.draw_banner(W, max(20, round(H * BANNER_FRACTION)), item['text'])
            else:
                img = renderer.render_record(item['record'], tiles_dir)
                img = img.resize((W, max(1, round(img.height * scale))), Image.Resampling.LANCZOS)
            path = os.path.join(tmp, f"chunk_{k:05d}.png")
            img.save(path)
            chunks.append({'path': path, 'start': y, 'end': y + img.height})
            y += img.height
            progress(f"  prepared {k + 1}/{len(seq)}")
        total_h = y

        # Step 2: camera path. Constant speed: one nominal tile per secs_per_tile.
        speed = renderer.IMAGE_HEIGHT * scale / (secs_per_tile * FPS)      # pixels per frame
        travel = max(0, total_h - H)
        n_scroll = max(1, int(round(travel / speed))) if travel else 1
        positions = [travel * i / n_scroll for i in range(n_scroll + 1)]
        if not down:
            positions.reverse()

        writer = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*'mp4v'), FPS, (W, H))
        if not writer.isOpened():
            raise RuntimeError(f"Could not open the video file for writing:\n{out_path}")

        card = title_card(W, H, title, f"{top:.2f} - {bot:.2f} {unit}")
        for _ in range(int(TITLE_SECONDS * FPS)):
            writer.write(card)

        cache = {}
        def load_chunk(path):
            if path not in cache:
                if len(cache) >= CACHE_ROWS:
                    cache.pop(next(iter(cache)))
                cache[path] = cv2.imread(path)
            return cache[path]

        def frame_at(cam_y):
            cam_y = int(round(cam_y))
            frame = np.full((H, W, 3), BACKGROUND[::-1], dtype=np.uint8)
            for c in chunks:
                if c['end'] <= cam_y or c['start'] >= cam_y + H:
                    continue
                a = max(cam_y, c['start'])
                b = min(cam_y + H, c['end'])
                frame[a - cam_y:b - cam_y] = load_chunk(c['path'])[a - c['start']:b - c['start']]
            return frame

        frame = None
        for i, cam_y in enumerate(positions):
            frame = frame_at(cam_y)
            writer.write(frame)
            if i % (FPS * 10) == 0:
                progress(f"  rendering {100 * i / len(positions):.0f}%")
            if window and i % FPS == 0:
                window.update(i, len(positions), f"Step 2 of 2 - writing video frames  "
                                                 f"({100 * i / len(positions):.0f}%)")
                if window.stopped:
                    writer.release()
                    try:
                        os.remove(out_path)
                    except OSError:
                        pass
                    return None
        for _ in range(int(END_HOLD_SECONDS * FPS)):
            writer.write(frame)
        writer.release()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    n_frames = len(positions) + int((TITLE_SECONDS + END_HOLD_SECONDS) * FPS)
    return n_frames / FPS


SPLASH_TITLE = "Scrolling log movie (MP4)"
SPLASH_TEXT = """
This step makes a movie that scrolls slowly down the finished log, like a fly-through of the core with the interpretation beside it. It is saved as an MP4 in the project folder.

Settings
- Title for the opening title card (shown with the depth range above the CoreScribe picture).
- Resolution: 1080p is good for most screens; 4K gives the sharpest text but a much bigger file and a longer build.
- Seconds per tile: the reading time for each tile row (0.5 ft, or 0.2 m in meter projects); the blue lines show the total movie length.
- Depth of interest: top and base start at the whole cored interval; narrow them to make a shorter movie of just one part (whole tiles are used). The blue lines update as you type.
- Direction: up hole (deep to shallow, the default: the order the rocks were laid down) or down hole.

The same grey banners as the PDF mark gaps and tiles not yet interpreted. Long cores are fine: only the rows in view are held in memory while the movie is made.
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
    seq = pdf.build_sequence(tiles_dir)
    n_tiles = sum(1 for it in seq if it['type'] == 'row')
    if not n_tiles:
        messagebox.showwarning("No records", "No saved records found - interpret some tiles first.")
        return
    s = ask_settings(root, pdf.default_title(tiles_dir, seq), seq)
    if not s:
        return
    project_dir = os.path.dirname(os.path.normpath(tiles_dir))
    way = "down" if s['down'] else "up"
    part = "" if s['top'] is None else f"_{s['top']:g}-{s['base']:g}{s['unit']}"
    name = f"CoreLogMovie_{s['res']}_{s['secs']:g}s_per_tile_{way}{part}.mp4"
    out_path = os.path.join(project_dir, name)
    print(f"Building {out_path} ...")
    t0 = datetime.datetime.now()
    win = core_ui.ProgressWindow(root, "Scrolling movie (MP4)", f"Building {name}")
    try:
        length = make_movie(tiles_dir, s['res'], s['secs'], s['down'], s['unit'], out_path, title=s['title'],
                            top=s['top'], base=s['base'], window=win)
    finally:
        win.close()
    took = (datetime.datetime.now() - t0).total_seconds()
    if length is None:
        messagebox.showinfo("Stopped", "Movie stopped - the unfinished file was deleted.")
    else:
        messagebox.showinfo("Movie done", f"{length / 60:.1f} minute movie saved in {took:.0f} s:\n{out_path}")


if __name__ == "__main__":
    main()
