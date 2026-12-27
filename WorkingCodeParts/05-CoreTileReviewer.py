#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Tile Reviewer   (Workflow Step 3c - Edit window)
=============================================================================
Description:
    Interactive review loop for AI core interpretation, one tile at a time:

      1. The tile is sent to Gemini (04-CoreTileInterpreter.py) together with the
         ABOVE/TARGET/BELOW composite and the previous tile's saved summary.
      2. The result is shown next to the images:
           yellow panel - Lithology & Physical Sedimentary Structures,
                          Dominant lithology, Structures ("name [Confidence];
                          ..."), Grain size and range (modified Wentworth,
                          half-phi codes P ... CL; the AI's always end in
                          "?" until you delete it), Sand %, Process Code,
                          BI, Biofacies (B0, B1_Br,
                          B1_Ma, B2_Br, B2_Ma), Fossils & Grains, Ichnology,
                          Ichnogenera ("Name [Confidence]; ...")
         Every ichnogenus / structure name saved is added to
         <project>/Ichnogenera.txt / SedStructures.txt; Gemini is shown those
         lists with Background.txt so names stay consistent down the core.
         Save and Next also adds names found in the Ichnology / Lithology text
         but missing from the boxes. Each record is stamped with the schema
         version, a Background.txt fingerprint, thinking level and temperature.
           green panel  - Summary, Depositional Environment Interpretation
                          (with Facies and E-facies), Diagenesis & Porosity,
                          Candidate Surfaces, Edge continuity
         Facies / E-facies are blank until Step 9 has them: the facies is the
         tile's in the accepted facies scheme, the e-facies the one covering
         most of the tile in the imported e-facies. In the final inspection
         change either and press Save and Next: both go into the record (and
         so onto the output tile, PDF and movie); a changed facies also goes
         into the Step 9 scheme as a hand assignment. A changed e-facies stays
         in the record only (the imported e-facies and their QC are kept).
         All panels can be edited directly.
      3. Buttons:
           Save and Next  - save the (edited) record, go to the next tile
           Save           - save the (edited) record and stay on this tile
                            (no Gemini call)
           Redo Analysis  - ask Gemini again, including the text in
                            "Comments to consider in redo analysis"
           Skip Tile      - save as "skipped" (labels, packing, unusable)
           Previous/Next  - browse without saving (a tile stays "not
                            reviewed"); asks before discarding edits;
                            never calls Gemini (use Redo Analysis)
         Tile picker (at the start and from "Go to Tile..."): "Look only
         (no Gemini)" opens the chosen tile without analysing it, so the
         photos can be stepped through before any API call.

    Unsupervised mode ("Run unsupervised" in the tile picker or the button
    bar): every tile without a saved record is sent to Gemini and its answer
    saved unchanged, marked "not reviewed", and its output tile drawn - no
    clicks needed. The window shows each tile as it goes; "Pause unsupervised"
    returns to normal review. Free-tier limits are handled on their own:
    per-minute limits are waited out, a used-up daily quota switches to the
    fallback model if the Gemini-model setting allows it (Startup window,
    "Gemini models" link: ask / switch / never switch), and when that is used up too the
    run stops with a summary - run again later and it continues where it
    stopped. Unreviewed tiles show in blue in the tile picker, so an expert
    can review them later; saving one marks it reviewed.

    Run Paid / Run Free (button bar): switches to GEMINI_PAID_API_KEY after a
    confirmation, and back again. Never carried over to the next session.

    Batch mode ("Submit batch job (paid)" in the tile picker): the same as an
    unsupervised run, but through Gemini's Batch API - about half price, no
    daily quota, results within 24 hours. Needs a billing-enabled key:
    GEMINI_PAID_API_KEY in .env (else GEMINI_API_KEY is used). The images are
    uploaded, the jobs are listed in <project>/gemini_batch_jobs.json, and
    the answers are saved as "not reviewed" records the next time this step
    opens (or with "Batch jobs..."). Waiting tiles are purple in the picker.
    Tiles are interpreted independently, so the previous-tile summary is only
    sent where the tile logged before it (below, when logging upward) already had a record.
    The batch window asks for a tile range (From / To, default: the selected
    tile to the last) and can also redo tiles in it that already have a
    record (for testing; those records are replaced when the answers arrive).

    Find and replace in all tiles (no button: press Ctrl+Alt+F): replaces a word or phrase in the
    saved text of every tile (both panels, not the coded boxes such as grain size, BI or
    Dominant lithology) and in Ichnogenera.txt / SedStructures.txt. It shows the number of
    matches before changing anything, copies the files it changes to
    <project>/FindReplaceBackup/<date_time>, and redraws the changed output tiles. The original
    AI answers kept in each record's redo history are left as they were.

    Load grain sizes from a file (no button: press Ctrl+Alt+G): for grain sizes logged in the core
    store. The file is a .csv with a header row and the columns depth, grain size (mean), grain size
    low (finest), grain size high (coarsest), in the codes P ... CL without "?". Every value is checked
    first; if any is wrong, nothing is changed and the errors are listed. A row belongs to the tile its
    depth falls in (on a boundary: the deeper tile), one row per tile. The values replace the tile's
    three grain sizes and count as checked (no "?"), but the tile itself stays reviewed / not reviewed
    as it was. Tiles without a row are unchanged, and so are tiles without a saved record: load the
    file again once they have one, and after a Redo Analysis (the AI's grain sizes come back with "?").
    The records are first copied to <project>/GrainSizeBackup/<date_time>.

    Each Save also draws the finished output tile into OutPutTiles (06-CoreTileRenderer.py).
    Records are saved as one JSON file per tile in the CorePhotoJSON folder (sibling
    of the tiles folder). The app resumes at the first tile without a record,
    so you can stop at any time and continue later. Redo comments are kept in
    each record, as a source for new "Learned watch-outs" in Background.txt.

Prerequisites:
    pip install google-genai python-dotenv pydantic opencv-python numpy Pillow

Usage:
    Run the script and select the tiles folder (contains tile_manifest.csv).
=============================================================================
"""

import os
import core_ui
import re
import csv
import json
import queue
import shutil
import time
import datetime
import threading
import cv2
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

from core_loader import load
composite = load("CoreTileComposite")
interpreter = load("CoreTileInterpreter")
renderer = load("CoreTileRenderer")

# ==========================================
# --- SETTINGS ---
# ==========================================
OUTPUT_FOLDER_NAME = "CorePhotoJSON"   # sibling of the tiles folder: one JSON record per tile
REQUESTS_FILE_NAME = "RevisionRequests.txt"   # project folder: every Redo comment, one line each
IMAGE_HEIGHT_FRACTION = 0.62      # images use this fraction of the screen height
YELLOW_BG = "#fbfbdc"
GREEN_BG = "#d4fbe9"
BUTTON_BG = "#f5ef00"
FACIES_SCHEME_FILE = os.path.join("CoreSummary", "facies_scheme.json")   # in the project folder (Step 9)
TEXT_FONT = ("Times New Roman", 11)
AUTO_PAUSE_SECONDS = 3            # unsupervised: pause after each tile (time to glance at it)
AUTO_RETRY_WAIT_SECONDS = 60      # unsupervised: wait before retrying a tile after a failed call
AUTO_MAX_FAILURES = 3             # unsupervised: pause after this many failed calls in a row
AUTO_COLOUR = "#1f5fbf"           # tile picker colour for unreviewed (unsupervised) records
BATCH_COLOUR = "#8a3fb0"          # tile picker colour for tiles waiting in a batch job
HEAD_FONT = ("Arial", 11, "bold")
REPLACE_BACKUP_FOLDER = "FindReplaceBackup"   # project folder: files as they were before each find and replace
GRAIN_BACKUP_FOLDER = "GrainSizeBackup"       # project folder: records as they were before each grain size file
# Record fields that find and replace works on. The coded fields (grain size, BI, process code,
# biofacies, dominant lithology, facies) are left out: other steps rely on their fixed values.
REPLACE_FIELDS = ("lithology_structures", "biota", "ichnology", "summary", "depositional_environment",
                  "diagenesis", "candidate_surfaces", "top_edge_state", "bottom_edge_state")
# ==========================================

BULLET = "• "


# --- Converting between saved lists and the editable text boxes ---
def list_to_text(items):
    return "\n".join(BULLET + s for s in items)


def text_to_list(text):
    out = []
    for line in text.splitlines():
        line = line.strip().lstrip("•-* ").strip()
        if line:
            out.append(line)
    return out


def surface_to_line(s):
    if isinstance(s, str):
        return s
    depth = f" @ {s['depth']:.2f} {core_ui.depth_unit()}" if s.get('depth') is not None else ""
    return f"{s['surface_type']}{depth} [{s['confidence']}] - {s['note']}"


BIOFACIES_STATES = ("B0", "B1_Br", "B1_Ma", "B2_Br", "B2_Ma", "n/a")


def read_percent(text):
    """Sand % box -> whole number 0-100, or None when blank or not a number."""
    try:
        return min(100, max(0, round(float(text.strip().rstrip("%")))))
    except ValueError:
        return None


def read_grain_size(text):
    """Grain size box -> its code ('mf?' -> 'Mf?', blank -> ''); anything else is kept as typed (Save refuses it)."""
    code = interpreter.grain_size_code(text)
    return text.strip() if code is None else code


def read_ichnogenera(text):
    """'Planolites [Likely]; Skolithos' -> ['Planolites [Likely]', 'Skolithos [Unsure]']."""
    out = []
    for part in re.split(r'[;\n]', text):
        name, conf = interpreter.parse_ichnogenus(part)
        if name:
            out.append(f"{name} [{conf or 'Unsure'}]")
    return out


def read_structures(text):
    """'trough cross-bedding [Likely]; ripples' -> ['trough cross-bedding [Likely]', 'ripples [Unsure]']."""
    out = []
    for part in re.split(r'[;\n]', text):
        name, conf = interpreter.parse_structure(part)
        if name:
            out.append(f"{name} [{conf or 'Unsure'}]")
    return out


def result_to_final(res):
    """Gemini's answer in the same form the panels save (used when nobody edits it)."""
    if res['status'] == 'empty':
        return {'lithology_structures': [], 'dominant_lithology': 'n/a', 'sedimentary_structures': [],
                'ainsworth_code': '', 'sand_percent': None,
                'grain_size': '', 'grain_size_finest': '', 'grain_size_coarsest': '',
                'bioturbation_index': '', 'biofacies': 'n/a', 'biota': [],
                'ichnology': [], 'ichnogenera': [],
                'summary': "EMPTY - no core in this interval.", 'depositional_environment': [],
                'diagenesis': [],
                'candidate_surfaces': [], 'top_edge_state': '', 'bottom_edge_state': ''}
    return {
        'lithology_structures': list(res['lithology_structures']),
        'dominant_lithology': res.get('dominant_lithology', 'n/a'),
        'sedimentary_structures': [interpreter.ichnogenus_line(g) for g in res.get('sedimentary_structures') or []],
        'ainsworth_code': res.get('ainsworth_code', ''),
        'sand_percent': res.get('sand_percent'),
        'grain_size': res.get('grain_size', ''),
        'grain_size_finest': res.get('grain_size_finest', ''),
        'grain_size_coarsest': res.get('grain_size_coarsest', ''),
        'bioturbation_index': res['bioturbation_index'],
        'biofacies': res.get('biofacies', 'n/a'),
        'biota': list(res.get('biota') or []),
        'ichnology': list(res['ichnology']),
        'ichnogenera': [interpreter.ichnogenus_line(g) for g in res.get('ichnogenera') or []],
        'summary': res['summary'],
        'depositional_environment': list(res['depositional_environment']),
        'diagenesis': list(res.get('diagenesis') or []),
        'candidate_surfaces': [surface_to_line(x) for x in res['candidate_surfaces']],
        'top_edge_state': res['top_edge_state'],
        'bottom_edge_state': res['bottom_edge_state'],
    }


# --- Find and replace in all tiles (Ctrl+Alt+F) ---
def make_replacer(find, replace, whole_words=True, match_case=False):
    """Function text -> (new text, number of replacements). The words are taken literally. When case is
    ignored and 'find' is typed in lower case, a capitalised match gets a capitalised replacement."""
    pat = re.escape(find)
    if whole_words:
        pat = r'(?<!\w)' + pat + r'(?!\w)'
    if not replace:
        pat = ' ?' + pat                  # deleting a word also takes the space before it
    rx = re.compile(pat, 0 if match_case else re.IGNORECASE)

    def one(m):
        if not match_case and find[:1].islower() and m.group(0)[:1].isupper():
            return replace[:1].upper() + replace[1:]
        return replace
    return lambda text: rx.subn(one, text)


def replace_in_names(lines, sub, parse):
    """Ichnogenera / structures of one record ('Name [Confidence]'). A name that becomes the same as
    another is merged with it (the surer confidence is kept); a name replaced by nothing is dropped."""
    total, out = 0, {}
    for line in lines or []:
        line = interpreter.ichnogenus_line(line)
        new, n = sub(line)
        total += n
        name, conf = parse(new)
        conf = conf or parse(line)[1] or 'Unsure'
        if not name:
            continue
        old = out.get(name.lower())
        if old and interpreter.CONFIDENCES.index(old[1]) <= interpreter.CONFIDENCES.index(conf):
            continue
        out[name.lower()] = (name, conf)
    return ([f"{name} [{conf}]" for name, conf in out.values()], total) if total else (lines, 0)


def replace_in_final(final, sub):
    """(new copy of a record's 'final', number of replacements)."""
    new, total = dict(final), 0
    for k in REPLACE_FIELDS:
        v = final.get(k)
        if isinstance(v, str):
            new[k], n = sub(v)
            if n:
                new[k] = new[k].strip()
            total += n
        elif isinstance(v, list):
            items = []
            for x in v:
                y, n = sub(x) if isinstance(x, str) else (x, 0)
                total += n
                if n:
                    y = y.strip()
                if y or not n:
                    items.append(y)
            new[k] = items
    for k, parse in (("ichnogenera", interpreter.parse_ichnogenus),
                     ("sedimentary_structures", interpreter.parse_structure)):
        if final.get(k):
            new[k], n = replace_in_names(final[k], sub, parse)
            total += n
    return new, total


def replace_in_list(names, sub, parse):
    """(new names, number of replacements) for Ichnogenera.txt / SedStructures.txt, without duplicates."""
    total, out = 0, {}
    for name in names:
        new, n = sub(name)
        total += n
        if n:
            new = parse(new)[0]
        if new:
            out.setdefault(new.lower(), new)
    return (list(out.values()), total) if total else (names, 0)


# --- Grain sizes from a file (Ctrl+Alt+G) ---
GRAIN_FILE_HEADERS = "depth, grain size (mean), grain size low, grain size high"


def grain_file_columns(header):
    """Column numbers (depth, mean, low, high) from the header row; ValueError when they are not clear."""
    words = [set(re.findall(r"[a-z]+", h.lower())) for h in header]
    found, used = [], set()
    for keys in ({"depth"}, {"low", "lower", "min", "minimum", "fine", "finest"},
                 {"high", "higher", "max", "maximum", "coarse", "coarsest"},
                 {"mean", "median", "average", "typical"}):
        cols = [j for j, w in enumerate(words) if w & keys and j not in used]
        if not cols and "mean" in keys:         # e.g. just "grain size"
            cols = [j for j, w in enumerate(words) if w & {"grain", "size", "gs", "grainsize"} and j not in used]
        if len(cols) != 1:
            raise ValueError("The first line must be a header row with these four columns:\n\n"
                             f"{GRAIN_FILE_HEADERS}\n\nThe first line of this file is:\n\n"
                             + ", ".join(header)[:300])
        used.add(cols[0])
        found.append(cols[0])
    depth, low, high, mean = found
    return depth, mean, low, high


def read_grain_file(path):
    """Read and check a grain size file. Returns (rows, errors, number of rows without any grain size):
    rows = [(line, depth, {record field: code})], errors = [(line, depth, value, problem)].
    ValueError when the header row is not usable."""
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    reader = csv.reader(text.splitlines(), delimiter=max(",;\t", key=first.count))
    table = [(reader.line_num, [c.strip() for c in r]) for r in reader if any(c.strip() for c in r)]
    if not table:
        raise ValueError("The file is empty.")
    cols = grain_file_columns(table[0][1])
    order = {g: k for k, g in enumerate(interpreter.GRAIN_SIZES)}       # coarsest = 0
    rows, errors, blank = [], [], 0
    for line, cells in table[1:]:
        depth_text, *values = [cells[j] if j < len(cells) else "" for j in cols]
        if not any(values):
            blank += 1
            continue
        good = True
        try:
            depth = round(float(depth_text), 4)
            if not abs(depth) < float("inf"):
                raise ValueError
        except ValueError:
            errors.append((line, depth_text or "(blank)", depth_text or "(blank)", "depth is not a number"))
            good = False
        codes = []
        for label, v in zip(("mean", "low", "high"), values):
            code = interpreter.grain_size_code(v)
            if not code or code.endswith("?"):
                errors.append((line, depth_text or "(blank)", v or "(blank)", f"{label}: not a grain size class"))
                good = False
            codes.append(code)
        if not good:
            continue
        mean, low, high = codes
        if not order[high] <= order[mean] <= order[low]:
            errors.append((line, depth_text, f"{mean} ({low} - {high})",
                           "low is coarser than high" if order[low] < order[high] else
                           "mean is outside the low - high range"))
            continue
        rows.append((line, depth, {"grain_size": mean, "grain_size_finest": low, "grain_size_coarsest": high}))
    return rows, errors, blank


def match_grain_rows(rows, tiles):
    """Find each row's tile. Returns ({tile index: codes}, errors, [depths in no tile]). A depth on a tile
    boundary belongs to the deeper tile, so a list of tile tops always fits."""
    values, lines, errors, outside = {}, {}, [], []
    for line, depth, codes in rows:
        inside = ([r['top'] for r in tiles if r['top'] <= depth < r['bot']]
                  or [r['top'] for r in tiles if depth == r['bot']])
        if not inside:
            outside.append(depth)
            continue
        for i, r in enumerate(tiles):
            if r['top'] != max(inside) or depth > r['bot']:
                continue
            if i in values:
                errors.append((line, f"{depth:g}", codes["grain_size"],
                               f"second row for tile {r['top']:.2f}-{r['bot']:.2f} (first: line {lines[i]})"))
                break
            values[i], lines[i] = codes, line
    return values, errors, outside


explain_error = interpreter.explain_error      # plain-English Gemini errors (shared)


class ReviewApp:
    def __init__(self, root, tiles_dir):
        self.root = root
        self.tiles_dir = tiles_dir
        self.rows = composite.load_manifest(tiles_dir)
        self.out_dir = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), OUTPUT_FOLDER_NAME)
        os.makedirs(self.out_dir, exist_ok=True)
        self.client = interpreter.make_client()
        self.background = interpreter.load_background(tiles_dir)

        self.i = 0
        self.ai_result = None        # latest Gemini answer for the current tile
        self.history = []            # every attempt (comments + answer) for the current tile
        self.results = queue.Queue() # answers coming back from the background thread
        self.busy = False
        self.model = interpreter.MODEL_NAME   # can switch to FALLBACK_MODEL when daily quota runs out
        self.paid = interpreter.starts_paid()   # paid key in use (setting 'paid all the time', or switched)
        self.call_started = 0.0      # time the current Gemini call was sent (for the seconds shown)
        self.wait_left = None        # (tile index, seconds) while waiting out a per-minute limit
        self.auto = False            # unsupervised mode
        self.auto_failures = 0       # failed calls in a row (unsupervised)
        self.auto_done = 0           # tiles saved by this unsupervised run
        self.auto_retry_at = None    # time of the next retry after a failure (unsupervised)
        self.batch_jobs = interpreter.load_batch_jobs(tiles_dir)   # submitted, not yet collected
        self.batch_client = None     # client with the paid key (made when first needed)
        self.submitting = set()      # tile files being uploaded for a new batch job
        self.batch_msgs = queue.Queue()
        self.want_batch = False      # 'Submit batch job' chosen in the tile picker
        self.batch_redo = set()      # tiles being submitted whose saved record may be replaced
        self.want_look = False       # 'Look only (no Gemini)' chosen in the tile picker

        self.build_ui()
        if self.batch_jobs:          # results of earlier batch jobs may be ready: collect them
            self.root.update()
            self.check_batches(quiet=True)
        start = self.choose_tile(self.first_unsaved_index())
        if start is None:
            self.root.after(0, self.root.destroy)
            return
        self.i = start
        self.root.after(200, self.check_result)
        self.after_choice()

    def after_choice(self):
        """Act on the tile picker's choice: review, unsupervised run or batch job."""
        if self.want_batch:
            self.want_batch = False
            self.submit_batch(self.i)
        elif self.auto:
            self.start_auto()
        else:
            self.load_tile(analyse=not self.want_look)
        self.want_look = False

    # ---------- files ----------
    def record_path(self, i):
        return os.path.join(self.out_dir, os.path.splitext(self.rows[i]['tile_file'])[0] + ".json")

    # Tiles stay listed and numbered top down (tile 1 = shallowest), but the work runs in the
    # logging direction: from the base upward when interpreter.LOG_UPWARD (STEP = -1).
    @property
    def step(self):
        return -1 if interpreter.LOG_UPWARD else 1

    def work_order(self, start=None):
        """Tile indices in logging order, from 'start' (default: the first tile to log)."""
        if self.step < 0:
            return range(len(self.rows) - 1 if start is None else start, -1, -1)
        return range(0 if start is None else start, len(self.rows))

    def first_unsaved_index(self):
        pending = self.in_batch()
        for i in self.work_order():
            if self.is_todo(i, pending):
                return i
        return -1 if self.step < 0 else len(self.rows)

    def in_batch(self):
        """Tile files waiting in a batch job (or being uploaded for one)."""
        return {t for e in self.batch_jobs for t in e.get('tiles', [])} | self.submitting

    def is_todo(self, i, pending=None):
        """No saved record and not waiting in a batch job."""
        pending = self.in_batch() if pending is None else pending
        return not os.path.exists(self.record_path(i)) and self.rows[i]['tile_file'] not in pending

    def read_record(self, i):
        """Saved record for tile i, or None."""
        if not os.path.exists(self.record_path(i)):
            return None
        with open(self.record_path(i), encoding="utf-8") as fh:
            return json.load(fh)

    def choose_tile(self, preselect):
        """Tile picker: list every tile with its saved status. Returns an index, or None if cancelled."""
        records = [self.read_record(i) or {} for i in range(len(self.rows))]
        statuses = [rec.get('status', '') for rec in records]
        unreviewed = [rec.get('reviewed') is False and rec.get('status') != 'skipped' for rec in records]
        n_done = sum(1 for st in statuses if st)
        models = [rec.get('model', '') if rec.get('status') in ('core', 'empty') else '' for rec in records]
        n_fallback = sum(interpreter.is_fallback(m) for m in models)
        pending = self.in_batch()
        waiting = [not st and r['tile_file'] in pending for r, st in zip(self.rows, statuses)]
        preselect = min(max(preselect, 0), len(self.rows) - 1)

        win = tk.Toplevel(self.root)
        win.title("Start at tile")
        win.attributes('-topmost', True)
        tk.Label(win, font=("Arial", 11), justify="left", anchor="w",
                 text=f"{len(self.rows)} tiles:  {n_done} have a saved record,  "
                      f"{len(self.rows) - n_done} still to do"
                      + (f",  {sum(unreviewed)} not reviewed (blue)" if any(unreviewed) else "")
                      + (f",  {n_fallback} written by the fallback model" if n_fallback else "")
                      + (f",  {sum(waiting)} waiting in a batch job (purple)" if any(waiting) else "") + ".\n"
                      f"Current model: {self.model}" + ("  (FALLBACK)" if interpreter.is_fallback(self.model)
                                                         else "") + "\n"
                      "Pick a tile and press 'Review tiles' (or double-click). The first tile still to do "
                      "is pre-selected.\nTiles with a saved record open without calling Gemini.\n"
                      "'Look only (no Gemini)' opens the tile without analysing it: step through the photos "
                      "with Previous / Next,\nthen press Redo Analysis on any tile to start.\n"
                      "'Run unsupervised' interprets and saves every tile still to do, from the selected "
                      f"tile {'UP (toward tile 1)' if self.step < 0 else 'down'},\nwith no review "
                      "(you can pause it at any time).\n"
                      + ("Logging runs from the BASE of the core upward (depositional order): the tile "
                         "below is the continuity anchor.\n" if self.step < 0 else "") +
                      "'Submit batch job' does the same through Gemini's batch mode: paid key, about half "
                      "price, results\nwithin 24 hours - collected the next time this step opens.").pack(
            fill=tk.X, padx=10, pady=(10, 4))
        frame = tk.Frame(win)
        frame.pack(fill=tk.BOTH, expand=True, padx=10)
        lb = tk.Listbox(frame, font=("Consolas", 10), width=118, height=28, activestyle="none")
        sb = tk.Scrollbar(frame, command=lb.yview)
        lb.config(yscrollcommand=sb.set)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        for i, (r, st) in enumerate(zip(self.rows, statuses)):
            label = (st or ('in batch job' if waiting[i] else '-')) + \
                ("  (auto, not reviewed)" if unreviewed[i] else "")
            if models[i]:
                label = f"{label:<24} {models[i]}" + ("  <- fallback" if interpreter.is_fallback(models[i]) else "")
            lb.insert(tk.END, f"{i + 1:4d}  {r['top']:8.2f}-{r['bot']:8.2f}  "
                              f"{os.path.splitext(r['tile_file'])[0][:36]:<36}  {label}")
            if st == 'skipped':
                lb.itemconfig(i, fg="grey")
            elif waiting[i]:
                lb.itemconfig(i, fg=BATCH_COLOUR)
            elif unreviewed[i]:
                lb.itemconfig(i, fg=AUTO_COLOUR)
            elif st:
                lb.itemconfig(i, fg="darkgreen")
        lb.selection_set(preselect)
        lb.see(preselect)

        result = {'i': None}
        def start(event=None, auto=False, batch=False, look=False):
            if lb.curselection():
                result['i'] = lb.curselection()[0]
                self.auto = auto
                self.want_batch = batch
                self.want_look = look
            win.destroy()
        lb.bind("<Double-Button-1>", start)
        buttons = tk.Frame(win)
        buttons.pack(pady=8)
        tk.Button(buttons, text="Review tiles", width=14, command=start).pack(side=tk.LEFT, padx=6)
        tk.Button(buttons, text="Look only (no Gemini)", width=20,
                  command=lambda: start(look=True)).pack(side=tk.LEFT, padx=6)
        tk.Button(buttons, text="Run unsupervised", width=16,
                  command=lambda: start(auto=True)).pack(side=tk.LEFT, padx=6)
        tk.Button(buttons, text="Submit batch job (paid)", width=20,
                  command=lambda: start(batch=True)).pack(side=tk.LEFT, padx=6)
        tk.Button(buttons, text="Cancel", width=14, command=win.destroy).pack(side=tk.LEFT, padx=6)
        win.grab_set()
        self.root.wait_window(win)
        return result['i']

    def go_to_tile(self):
        choice = self.choose_tile(self.i)
        if choice is not None:
            self.i = choice
            self.after_choice()

    def prior_for(self, i):
        """Saved 'final' of the tile logged just before tile i (directly below it when logging upward,
        directly above when logging down), if depth-continuous and it was rock."""
        above, below, _, _ = composite.neighbours(self.rows, i)
        prev, j = (below, i + 1) if self.step < 0 else (above, i - 1)
        if prev is None or not os.path.exists(self.record_path(j)):
            return None
        with open(self.record_path(j), encoding="utf-8") as fh:
            rec = json.load(fh)
        return rec['final'] if rec.get('status') == 'core' else None

    # ---------- layout ----------
    def build_ui(self):
        self.root.title("Core Tile Reviewer")
        top = self.top = tk.Frame(self.root)
        top.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.target_label = tk.Label(top, bd=1, relief="solid")
        self.target_label.pack(side=tk.LEFT, anchor="n", padx=(0, 8))
        self.comp_label = tk.Label(top, bd=1, relief="solid")
        self.comp_label.pack(side=tk.LEFT, anchor="n", padx=(0, 10))

        # Yellow and green panels share the width; drag the divider between them to change it
        # (remembered for next time), double-click the divider for equal widths.
        panes = self.panes = tk.PanedWindow(top, orient=tk.HORIZONTAL, sashwidth=10, sashrelief="flat",
                                            bd=0, opaqueresize=True, sashcursor="sb_h_double_arrow")
        panes.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yellow = tk.Frame(panes, bg=YELLOW_BG, bd=1, relief="solid")
        green = tk.Frame(panes, bg=GREEN_BG, bd=1, relief="solid")
        panes.add(yellow, minsize=150, stretch="always")
        panes.add(green, minsize=150, stretch="always")
        try:
            self.split = min(0.85, max(0.15, float(core_ui.load_settings().get("reviewer_split", 0.5))))
        except (TypeError, ValueError):
            self.split = 0.5
        panes.bind("<Configure>", lambda e: panes.after_idle(self.place_split))   # after its own layout
        panes.bind("<ButtonRelease-1>", lambda e: self.remember_split())
        panes.bind("<Double-Button-1>", lambda e: self.place_split(0.5, save=True))

        def heading(parent, text, bg):
            tk.Label(parent, text=text, font=HEAD_FONT, bg=bg, anchor="w").pack(fill=tk.X, padx=6, pady=(6, 0))

        def box(parent, bg, height, expand=True):
            t = tk.Text(parent, wrap="word", font=TEXT_FONT, bg=bg, relief="flat", height=height,
                        width=20, undo=True)      # small asked-for width: the divider sets the real width
            t.pack(fill=tk.BOTH, expand=expand, padx=6, pady=(0, 4))
            return t

        self.optional = []           # sections hidden when empty: (slot, section, adder, text box)

        def optional(parent, title, bg, height):
            """Section that disappears when empty, leaving only a small '+ add' link to open it."""
            slot = tk.Frame(parent, bg=bg)
            slot.pack(fill=tk.X)
            section = tk.Frame(slot, bg=bg)
            heading(section, title, bg)
            text = box(section, bg, height)
            adder = tk.Label(slot, text=f"+ add {title}", font=("Arial", 9, "italic"), fg="#777777",
                             bg=bg, cursor="hand2", anchor="w")
            entry = (slot, section, adder, text)
            adder.bind("<Button-1>", lambda e: (self.show_optional(entry, True), text.focus_set()))
            self.optional.append(entry)
            return text

        heading(yellow, "Lithology & Physical Sedimentary Structures", YELLOW_BG)
        lith_row = tk.Frame(yellow, bg=YELLOW_BG)
        lith_row.pack(fill=tk.X, padx=6)
        tk.Label(lith_row, text="Dominant lithology:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.lithology_box = ttk.Combobox(lith_row, values=interpreter.LITHOLOGIES, width=20, font=TEXT_FONT)
        self.lithology_box.pack(side=tk.LEFT, padx=4)
        ains_row = tk.Frame(yellow, bg=YELLOW_BG)
        ains_row.pack(fill=tk.X, padx=6)
        gs = lambda: ttk.Combobox(ains_row, values=interpreter.GRAIN_SIZES, width=5, font=TEXT_FONT)
        tk.Label(ains_row, text="Grain size:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.gs_box = gs()
        self.gs_box.pack(side=tk.LEFT, padx=4)
        tk.Label(ains_row, text="range:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT, padx=(6, 0))
        self.gs_fine_box = gs()
        self.gs_fine_box.pack(side=tk.LEFT, padx=(4, 0))
        tk.Label(ains_row, text="-", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.gs_coarse_box = gs()
        self.gs_coarse_box.pack(side=tk.LEFT)
        tk.Label(ains_row, text="Sand %:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT, padx=(10, 0))
        self.sand_entry = tk.Entry(ains_row, font=TEXT_FONT, width=4)
        self.sand_entry.pack(side=tk.LEFT, padx=4)
        tk.Label(ains_row, text="Process code:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT, padx=(6, 0))
        self.ains_entry = tk.Entry(ains_row, font=TEXT_FONT, width=6)
        self.ains_entry.pack(side=tk.LEFT, padx=4)
        bi_row = tk.Frame(yellow, bg=YELLOW_BG)
        bi_row.pack(fill=tk.X, padx=6)
        tk.Label(bi_row, text="Bioturbation Index:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.bi_entry = tk.Entry(bi_row, font=TEXT_FONT, width=12)
        self.bi_entry.pack(side=tk.LEFT, padx=4)
        tk.Label(bi_row, text="Biofacies:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT, padx=(10, 0))
        self.biofacies_box = ttk.Combobox(bi_row, values=BIOFACIES_STATES, width=7, font=TEXT_FONT)
        self.biofacies_box.pack(side=tk.LEFT, padx=4)
        self.lith_text = box(yellow, YELLOW_BG, 10)
        st_row = tk.Frame(yellow, bg=YELLOW_BG)
        st_row.pack(fill=tk.X, padx=6, pady=(0, 4))
        tk.Label(st_row, text="Structures:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.structures_entry = tk.Entry(st_row, font=TEXT_FONT, width=20)
        self.structures_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        tk.Label(st_row, text="name [Confident/Likely/Possible/Unsure]; ...",
                 font=("Arial", 9, "italic"), fg="#777777", bg=YELLOW_BG).pack(side=tk.LEFT, padx=4)
        self.biota_text = optional(yellow, "Fossils & Grains", YELLOW_BG, 4)
        heading(yellow, "Ichnology", YELLOW_BG)
        self.ichno_text = box(yellow, YELLOW_BG, 7)
        ig_row = tk.Frame(yellow, bg=YELLOW_BG)
        ig_row.pack(fill=tk.X, padx=6, pady=(0, 4))
        tk.Label(ig_row, text="Ichnogenera:", font=TEXT_FONT, bg=YELLOW_BG).pack(side=tk.LEFT)
        self.ichnogenera_entry = tk.Entry(ig_row, font=TEXT_FONT, width=20)
        self.ichnogenera_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        tk.Label(ig_row, text="Name [Confident/Likely/Possible/Unsure]; ...",
                 font=("Arial", 9, "italic"), fg="#777777", bg=YELLOW_BG).pack(side=tk.LEFT, padx=4)

        heading(green, "Summary", GREEN_BG)
        self.summary_text = box(green, GREEN_BG, 5, expand=False)
        heading(green, "Depositional Environment Interpretation", GREEN_BG)
        cls_row = tk.Frame(green, bg=GREEN_BG)
        cls_row.pack(fill=tk.X, padx=6)
        tk.Label(cls_row, text="Facies:", font=TEXT_FONT, bg=GREEN_BG).pack(side=tk.LEFT)
        self.facies_box = ttk.Combobox(cls_row, width=24, font=TEXT_FONT)
        self.facies_box.pack(side=tk.LEFT, padx=4)
        tk.Label(cls_row, text="E-facies:", font=TEXT_FONT, bg=GREEN_BG).pack(side=tk.LEFT, padx=(8, 0))
        self.efacies_box = ttk.Combobox(cls_row, width=16, font=TEXT_FONT)
        self.efacies_box.pack(side=tk.LEFT, padx=4)
        tk.Label(cls_row, text="from Step 9; change to re-assign", font=("Arial", 9, "italic"), fg="#777777",
                 bg=GREEN_BG).pack(side=tk.LEFT, padx=4)
        self.env_text = box(green, GREEN_BG, 6)
        self.diag_text = optional(green, "Diagenesis & Porosity", GREEN_BG, 3)
        heading(green, "Candidate Surfaces", GREEN_BG)
        self.surf_text = box(green, GREEN_BG, 3, expand=False)
        heading(green, "Edge Continuity (passed to next tile)", GREEN_BG)
        self.edge_text = box(green, GREEN_BG, 4, expand=False)

        # --- buttons + status ---
        bar = tk.Frame(self.root)
        bar.pack(fill=tk.X, padx=10)
        btn = dict(font=("Arial", 13, "bold italic"), bg=BUTTON_BG, bd=1, relief="solid", padx=10)
        self.save_btn = tk.Button(bar, text="Save and Next", command=self.save_and_next, **btn)
        self.save_only_btn = tk.Button(bar, text="Save", command=self.save_only, **btn)
        self.redo_btn = tk.Button(bar, text="Redo Analysis", command=self.redo, **btn)
        self.skip_btn = tk.Button(bar, text="Skip Tile", command=self.skip,
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.prev_btn = tk.Button(bar, text="◀ Previous" + (" (below)" if self.step < 0 else ""), command=lambda: self.browse(-1),
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.next_btn = tk.Button(bar, text=("Next (above) ▶" if self.step < 0 else "Next ▶"), command=lambda: self.browse(1),
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.goto_btn = tk.Button(bar, text="Go to Tile...", command=self.go_to_tile,
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.paid_btn = tk.Button(bar, text="Run Paid", command=self.toggle_paid,   # label set by show_model
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.auto_btn = tk.Button(bar, text="Run unsupervised", command=self.toggle_auto,
                                  font=("Arial", 11), bd=1, relief="solid", padx=8)
        self.batch_btn = tk.Button(bar, text="Batch jobs...", command=self.batch_window,
                                   font=("Arial", 11), bd=1, relief="solid", padx=8)
        for b in (self.save_btn, self.save_only_btn, self.redo_btn, self.skip_btn, self.prev_btn, self.next_btn,
                  self.goto_btn, self.paid_btn, self.auto_btn, self.batch_btn):
            b.pack(side=tk.LEFT, padx=(0, 10), pady=6)
        self.status = tk.Label(bar, text="", font=("Arial", 11), anchor="w")
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Comments heading row; the model label sits at its right, just above the comments box
        crow = tk.Frame(self.root)
        crow.pack(fill=tk.X, padx=10)
        self.model_label = tk.Label(crow, text="", font=("Arial", 11, "bold"), anchor="e", padx=10, pady=3,
                                    bd=1, relief="solid")
        self.model_label.pack(side=tk.RIGHT, pady=(0, 2))
        tk.Label(crow, text="Comments to consider in redo analysis", font=("Arial", 12, "bold"),
                 anchor="w").pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.show_model()
        self.comments_text = tk.Text(self.root, wrap="word", font=("Arial", 11), height=5, bd=1,
                                     relief="solid")
        self.comments_text.pack(fill=tk.X, padx=10, pady=(0, 10))
        for key in ("<Control-Alt-f>", "<Control-Alt-F>"):      # hidden: no button for it
            self.root.bind(key, self.find_replace_dialog)
        for key in ("<Control-Alt-g>", "<Control-Alt-G>"):      # hidden too
            self.root.bind(key, self.load_grain_sizes)

    # ---------- tile handling ----------
    def load_tile(self, analyse=True):
        """Show tile self.i. A tile with no record is sent to Gemini only if analyse is True
        (Previous / Next pass False, so browsing the photos never makes an API call)."""
        if self.auto:
            pending = self.in_batch()
            nxt = (next((j for j in self.work_order(self.i) if self.is_todo(j, pending)), None)
                   if 0 <= self.i < len(self.rows) else None)
            if nxt is None:
                self.stop_auto(finished=True)
                return
            self.i = nxt
        if not 0 <= self.i < len(self.rows):
            todo = len(self.rows) - sum(1 for i in range(len(self.rows)) if os.path.exists(self.record_path(i)))
            last = "the top tile (tile 1)" if self.step < 0 else "the last tile"
            messagebox.showinfo("End of tiles", f"Reached {last}.\n{todo} tile(s) still have no "
                                f"saved record.\nRecords are in:\n{self.out_dir}")
            choice = self.choose_tile(self.first_unsaved_index())
            if choice is None:
                self.root.destroy()
                return
            self.i = choice
            if self.auto:
                self.start_auto()
                return
        r = self.rows[self.i]
        self.root.title(f"Core Tile Reviewer  ({self.i + 1}/{len(self.rows)})  {r['tile_file']}  "
                        f"[{r['top']:.2f}-{r['bot']:.2f} {core_ui.depth_unit()}]")
        self.ai_result = None
        self.ai_panels = None
        self.history = []
        self.loaded_edited = False
        self.comments_text.delete("1.0", tk.END)
        self.show_images()
        self.fill_panels(None)

        rec = self.read_record(self.i)
        if rec is None and r['tile_file'] in self.in_batch():
            self.set_busy(False, "Waiting in a batch job - its answer is collected later ('Batch jobs...'). "
                                 "Press Redo Analysis to analyse it now instead.")
            return
        if rec is None and not analyse:
            self.set_busy(False, "Not analysed yet - press Redo Analysis to analyse this tile.")
            return
        if rec is None:
            self.start_analysis("")
            return
        # Tile already has a saved record: show it, no Gemini call (press Redo to re-analyse)
        self.history = rec.get('redo_history', [])
        if rec['status'] == 'skipped':
            self.set_busy(False, "Previously SKIPPED - press Redo Analysis to analyse it.")
        elif rec.get('reviewed') is False:
            self.ai_result = dict(rec['final'] or {}, status=rec['status'], _model=rec.get('model'))
            self.fill_panels(self.ai_result)
            self.ai_panels = self.read_panels()
            self.loaded_edited = rec.get('edited_by_user', False)   # find and replace, grain size file
            self.set_busy(False, "Unsupervised record, NOT REVIEWED yet")
        else:
            self.ai_result = dict(rec['final'] or {}, status=rec['status'], _model=rec.get('model'))
            self.fill_panels(self.ai_result)
            self.ai_panels = self.read_panels()
            self.loaded_edited = rec.get('edited_by_user', False)
            self.set_busy(False, f"Saved record loaded ({rec['status']}, saved {rec.get('saved_at', '?')}). "
                                 "Edit and Save, or Redo Analysis.")

    def show_optional(self, entry, show):
        """Show an optional section (heading + text box), or only its small '+ add' link."""
        slot, section, adder, _ = entry
        if show:
            adder.pack_forget()
            section.pack(fill=tk.BOTH, expand=True)
            slot.pack_configure(fill=tk.BOTH, expand=True)
        else:
            section.pack_forget()
            adder.pack(fill=tk.X, padx=6, pady=(4, 0))
            slot.pack_configure(fill=tk.X, expand=False)

    def place_split(self, split=None, save=False):
        """Put the yellow/green divider at the given (or remembered) fraction of the width."""
        if split is not None:
            self.split = split
        w = self.panes.winfo_width()
        if w > 1:
            self.panes.sash_place(0, int(w * self.split) - 5, 0)
        if save:
            core_ui.save_settings({"reviewer_split": round(self.split, 3)})

    def remember_split(self):
        """After dragging the divider, keep its position (as a fraction, so it survives resizing)."""
        w = self.panes.winfo_width()
        if w > 1:
            split = (self.panes.sash_coord(0)[0] + 5) / w
            if abs(split - self.split) > 0.002:
                self.split = split
                core_ui.save_settings({"reviewer_split": round(split, 3)})

    def show_images(self):
        # Fill the height left over by the buttons and comment box (screen fraction if not laid out yet)
        self.root.update_idletasks()
        h = self.top.winfo_height() - 4
        if h < 200:
            h = int(self.root.winfo_screenheight() * IMAGE_HEIGHT_FRACTION)
        target = cv2.imread(os.path.join(self.tiles_dir, self.rows[self.i]['tile_file']))
        comp = composite.build_composite(self.rows, self.i, self.tiles_dir)
        self._tk_images = []
        for img, label in ((target, self.target_label), (comp, self.comp_label)):
            scale = h / img.shape[0]
            pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            pil = pil.resize((max(1, int(img.shape[1] * scale)), h), Image.Resampling.LANCZOS)
            tk_img = ImageTk.PhotoImage(pil)
            self._tk_images.append(tk_img)       # keep a reference or Tk drops the image
            label.config(image=tk_img)

    def fill_panels(self, res):
        boxes = (self.lith_text, self.biota_text, self.ichno_text, self.summary_text, self.env_text,
                 self.diag_text, self.surf_text, self.edge_text)
        for t in boxes:
            t.delete("1.0", tk.END)
        self.bi_entry.delete(0, tk.END)
        self.ains_entry.delete(0, tk.END)
        self.sand_entry.delete(0, tk.END)
        for b in (self.gs_box, self.gs_fine_box, self.gs_coarse_box):
            b.set("")
        self.biofacies_box.set("")
        self.ichnogenera_entry.delete(0, tk.END)
        self.lithology_box.set("")
        self.structures_entry.delete(0, tk.END)
        self._fill_panels(res)
        for entry in self.optional:     # hide empty optional sections
            self.show_optional(entry, bool(entry[3].get("1.0", tk.END).strip()))
        self.fill_classes(res)

    # ---------- facies and e-facies (Step 9) ----------
    @property
    def project(self):
        return os.path.dirname(os.path.normpath(self.tiles_dir))

    def step9_classes(self):
        """What Step 9 says about the current tile, read fresh from its files:
        {'scheme': accepted facies scheme or None, 'facies': {code: name}, 'f_code': this tile's facies,
         'e_facies': {code: name}, 'e_auto': this tile's e-facies from the imported e-facies ('' if none)}."""
        tile = self.rows[self.i]['tile_file']
        out = {'scheme': None, 'facies': {}, 'f_code': '', 'e_facies': {}, 'e_auto': ''}
        try:
            with open(os.path.join(self.project, FACIES_SCHEME_FILE), encoding="utf-8") as fh:
                sch = json.load(fh)
            if sch.get('accepted'):
                out['scheme'] = sch
                out['facies'] = {f['code']: f.get('name', '') for f in sch.get('facies', [])}
                out['f_code'] = sch.get('assignments', {}).get(tile, '')
        except (OSError, ValueError):
            pass
        try:
            import core_welllogs as cw      # only needed here: loaded the first time a tile is shown
            import core_efacies
            ef = cw.load_e_facies(self.project)
            if ef:
                codes = sorted({str(iv[2]) for iv in ef['intervals'] if str(iv[2]) != cw.NA})
                out['e_facies'] = {c: ef.get('names', {}).get(c, '') for c in codes}
                r = self.rows[self.i]
                row = {'status': 'core', 'depth_top': r['top'], 'depth_bottom': r['bot'], 'tile_file': tile}
                code = core_efacies.tile_e_facies([row], ef, cw.load_settings(self.project))[tile][0]
                out['e_auto'] = '' if code == cw.NA else str(code)
        except Exception as e:
            print(f"  e-facies not read: {e}")
        return out

    @staticmethod
    def class_label(code, names):
        return f"{code} {names[code]}".strip() if code in names else code

    def fill_classes(self, res):
        """Facies / e-facies boxes. Facies: the tile's facies in the accepted Step 9 scheme (else the
        saved record's). E-facies: the saved record's when the geologist re-assigned it, else the
        one from the imported e-facies. Both blank until Step 9 has them, and for empty tiles."""
        self.classes = c = self.step9_classes()
        self.facies_box.config(values=[""] + [self.class_label(k, c['facies']) for k in c['facies']])
        self.efacies_box.config(values=[""] + [self.class_label(k, c['e_facies']) for k in c['e_facies']])
        f = e = ""
        if res is not None and res.get('status') != 'empty':
            fin = res if 'e_facies' in res else (((self.read_record(self.i) or {}).get('final')) or {})
            f = c['f_code'] if c['scheme'] else fin.get('facies', '')
            saved = fin.get('e_facies', '')
            e = saved if saved and saved != fin.get('e_facies_auto', '') else c['e_auto']
        self.facies_box.set(self.class_label(f, c['facies']))
        self.efacies_box.set(self.class_label(e, c['e_facies']))
        self.classes_shown = self.read_class_boxes()

    def read_class_boxes(self):
        return self.facies_box.get().strip(), self.efacies_box.get().strip()

    def read_classes(self):
        """The two boxes as record fields, or an error message. A value is its code (the first word);
        with an accepted scheme / imported e-facies it must be one of their codes."""
        c = self.classes
        f, e = (s.split()[0] if s else "" for s in self.read_class_boxes())
        if c['scheme'] and f and f not in c['facies']:
            return None, (f"Facies '{f}' is not in the Step 9 facies scheme.\nUse one of: "
                          + ", ".join(c['facies']) + " (or leave it blank).")
        if c['e_facies'] and e and e not in c['e_facies']:
            return None, (f"E-facies '{e}' is not among the imported e-facies.\nUse one of: "
                          + ", ".join(c['e_facies']) + " (or leave it blank).")
        return {'facies': f, 'facies_name': c['facies'].get(f, ''),
                'e_facies': e, 'e_facies_name': c['e_facies'].get(e, ''), 'e_facies_auto': c['e_auto']}, None

    def save_facies_assignment(self, code):
        """A facies re-assigned here goes into the Step 9 scheme as a hand assignment (kept when
        Gemini re-assigns the tiles there). The scheme stays accepted."""
        c = self.classes
        tile = self.rows[self.i]['tile_file']
        if not c['scheme'] or code == c['f_code']:
            return
        try:                                # read again: Step 9 may have changed it since the tile was shown
            with open(os.path.join(self.project, FACIES_SCHEME_FILE), encoding="utf-8") as fh:
                sch = json.load(fh)
        except (OSError, ValueError):
            sch = c['scheme']
        if code:
            sch.setdefault('assignments', {})[tile] = code
            sch['manual'] = sorted(set(sch.get('manual', [])) | {tile})
        else:
            sch.get('assignments', {}).pop(tile, None)
            sch['manual'] = [t for t in sch.get('manual', []) if t != tile]
        sch.setdefault('history', []).append({'reassigned': {tile: code}, 'by': 'tile reviewer',
                                              'time': datetime.datetime.now().isoformat(timespec="seconds")})
        try:
            with open(os.path.join(self.project, FACIES_SCHEME_FILE), "w", encoding="utf-8") as fh:
                json.dump(sch, fh, indent=1)
        except OSError as e:
            messagebox.showwarning("Facies", f"The tile was saved, but the Step 9 facies scheme was not "
                                             f"updated:\n{e}")

    def _fill_panels(self, res):
        if res is None:
            return
        if res['status'] == 'empty':
            self.summary_text.insert("1.0", "EMPTY - no core in this interval.")
            return
        self.ains_entry.insert(0, res.get('ainsworth_code', ''))    # older records have none
        self.bi_entry.insert(0, res['bioturbation_index'])
        sand = res.get('sand_percent')                              # older records have none
        self.sand_entry.insert(0, "" if sand is None else str(sand))
        for b, k in zip((self.gs_box, self.gs_fine_box, self.gs_coarse_box), interpreter.GRAIN_SIZE_FIELDS):
            b.set(interpreter.grain_size_code(res.get(k)) or res.get(k) or "")    # older records have none
        self.biofacies_box.set(res.get('biofacies', ''))
        self.lithology_box.set(res.get('dominant_lithology', ''))
        self.structures_entry.insert(0, "; ".join(interpreter.ichnogenus_line(g)
                                                  for g in res.get('sedimentary_structures') or []))
        self.ichnogenera_entry.insert(0, "; ".join(interpreter.ichnogenus_line(g)
                                                   for g in res.get('ichnogenera') or []))
        self.lith_text.insert("1.0", list_to_text(res['lithology_structures']))
        self.biota_text.insert("1.0", list_to_text(res.get('biota') or []))
        self.ichno_text.insert("1.0", list_to_text(res['ichnology']))
        self.summary_text.insert("1.0", res['summary'])
        self.env_text.insert("1.0", list_to_text(res['depositional_environment']))
        self.diag_text.insert("1.0", list_to_text(res.get('diagenesis') or []))
        self.surf_text.insert("1.0", list_to_text([surface_to_line(s) for s in res['candidate_surfaces']])
                              or "(none)")
        self.edge_text.insert("1.0", f"Top: {res['top_edge_state']}\nBottom: {res['bottom_edge_state']}")

    def read_panels(self):
        """Current (possibly edited) panel contents, in the same keys Gemini uses."""
        get = lambda t: t.get("1.0", tk.END).strip()
        top = bottom = ""
        for line in get(self.edge_text).splitlines():
            if line.lower().startswith("top:"):
                top = line[4:].strip()
            elif line.lower().startswith("bottom:"):
                bottom = line[7:].strip()
        surfaces = [s for s in text_to_list(get(self.surf_text)) if s != "(none)"]
        return {
            'lithology_structures': text_to_list(get(self.lith_text)),
            'dominant_lithology': self.lithology_box.get().strip(),
            'sedimentary_structures': read_structures(self.structures_entry.get()),
            'ainsworth_code': self.ains_entry.get().strip(),
            'sand_percent': read_percent(self.sand_entry.get()),
            **{k: read_grain_size(b.get())
               for b, k in zip((self.gs_box, self.gs_fine_box, self.gs_coarse_box), interpreter.GRAIN_SIZE_FIELDS)},
            'bioturbation_index': self.bi_entry.get().strip(),
            'biofacies': self.biofacies_box.get().strip(),
            'biota': text_to_list(get(self.biota_text)),
            'ichnology': text_to_list(get(self.ichno_text)),
            'ichnogenera': read_ichnogenera(self.ichnogenera_entry.get()),
            'summary': get(self.summary_text),
            'depositional_environment': text_to_list(get(self.env_text)),
            'diagenesis': text_to_list(get(self.diag_text)),
            'candidate_surfaces': surfaces,
            'top_edge_state': top,
            'bottom_edge_state': bottom,
        }

    # ---------- Gemini call in a background thread ----------
    def show_model(self):
        """Model badge: green for the main model, orange warning for the fallback, red for the paid key."""
        if self.paid:
            self.model_label.config(text=f"PAID KEY: {self.model}  (billed)", bg="#ff8080", fg="black")
        elif interpreter.is_fallback(self.model):
            self.model_label.config(text=f"FALLBACK MODEL: {self.model}  (lower quality)",
                                    bg="#ffb347", fg="black")
        else:
            self.model_label.config(text=f"Model: {self.model}", bg="#c8f0c8", fg="black")
        if self.paid:                                     # the button offers the other key
            self.paid_btn.config(text="Run Free", bg="#c8f0c8")
        else:
            self.paid_btn.config(text="Run Paid", bg=self.goto_btn.cget("bg"))

    def toggle_paid(self):
        """'Run Paid' / 'Run Free' button: switch between the free key and the paid key.
        The paid key is only used after the user confirms, and only until the program is closed."""
        if self.paid:
            return self.switch_to_free()
        if not interpreter.has_paid_key():
            messagebox.showerror("Run Paid", f"No paid key found. Add a billing-enabled key to the .env file as\n"
                                             f"{interpreter.PAID_KEY_NAME}=...\nthen restart this step.")
            return False
        if not messagebox.askyesno(
                "Run Paid",
                "Are you sure you want to make PAID Gemini API calls?\n\n"
                f"Every tile interpreted from now on uses your paid key with {interpreter.MODEL_NAME} and is "
                "billed to your Google account.\n\n"
                "This lasts until you press 'Run Free' or close the program (every restart begins on the "
                "free key).", default="no"):
            return False
        return self.switch_to_paid()

    def switch_to_free(self):
        """Back to GEMINI_API_KEY (free tier) with the main model."""
        try:
            self.client = interpreter.make_client(paid=False)
        except Exception as e:
            messagebox.showerror("Free key", str(e))
            return False
        print(f"  Switching back to the FREE key ({interpreter.MODEL_NAME})")
        self.paid = False
        self.model = interpreter.MODEL_NAME
        self.show_model()
        return True

    def ask_choice(self, title, text, options):
        """Dialog with one button per (key, label) in options; returns the chosen key (None if closed)."""
        win = tk.Toplevel(self.root)
        win.title(title)
        win.attributes('-topmost', True)
        win.resizable(False, False)
        tk.Label(win, text=text, justify="left", wraplength=560, font=("Arial", 11)).pack(padx=16, pady=(14, 8))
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

    def switch_to_paid(self):
        """Use GEMINI_PAID_API_KEY with the main model until the program is closed
        (every restart begins on the free key again)."""
        try:
            self.client = interpreter.make_client(paid=True)
        except Exception as e:
            messagebox.showerror("Paid key", str(e))
            return False
        print(f"  Switching to the PAID key ({interpreter.MODEL_NAME}) for the rest of this session")
        self.paid = True
        self.model = interpreter.MODEL_NAME
        self.show_model()
        return True

    def switch_to_fallback(self):
        """Daily quota of the current model used up: switch to the fallback model or the paid key?
        The fallback follows the setting chosen on the Startup window (ask / switch / stop).
        The paid key (GEMINI_PAID_API_KEY in .env) is NEVER used without asking: if .env has one,
        a dialog always asks first. Returns True if something was switched."""
        fallback = interpreter.FALLBACK_MODEL
        policy = interpreter.ON_DAILY_QUOTA
        if not self.paid and interpreter.auto_paid_on_quota():      # setting: free, then paid
            print(f"  Daily free quota used up for {self.model} - switching to the PAID key (setting)")
            return self.switch_to_paid()
        can_fallback = bool(fallback) and self.model != fallback and policy != "stop" and not self.paid
        if not self.paid and interpreter.has_paid_key():
            options = [("paid", f"Use my PAID key with {interpreter.MODEL_NAME} (billed; until I close the program)")]
            if can_fallback:
                options.append(("fallback", f"Switch to the free fallback model {fallback} (lower quality)"))
            options.append(("stop", "Stop here and continue tomorrow on the free allowance"))
            choice = self.ask_choice(
                "Daily quota used up - what now?",
                f"The daily free-tier quota for {self.model} is used up.\n\n"
                "Your saved tiles are safe; the free allowance resets once a day (midnight US Pacific time).\n"
                "The paid key is only used for this session: the next time the program starts it is back on "
                "the free key.", options)
            if choice == "paid":
                return self.switch_to_paid()
            if choice != "fallback":
                return False
            print(f"  Daily quota used up for {self.model} - switching to fallback {fallback}")
            self.model = fallback
            self.show_model()
            return True
        if not can_fallback:
            return False
        if policy == "ask" and not messagebox.askyesno(
                "Daily quota used up - switch model?",
                f"The daily free-tier quota for {self.model} is used up.\n\n"
                f"Switch to the fallback model {fallback} for the rest of this session?\n"
                f"The fallback usually gives noticeably poorer descriptions; every tile it writes is "
                f"labelled with its model, so those tiles can be redone later.\n\n"
                "No = stop here. Your saved tiles are safe; the allowance resets once a day "
                "(midnight US Pacific time) and the program continues where it stopped."):
            return False
        print(f"  Daily quota used up for {self.model} - switching to fallback {fallback}")
        self.model = fallback
        self.show_model()
        return True

    def set_busy(self, busy, message):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.save_btn, self.save_only_btn, self.redo_btn):
            b.config(state=state)
        if not busy and self.ai_result is None:
            self.save_btn.config(state="disabled")
            self.save_only_btn.config(state="disabled")
        for b in (self.save_btn, self.save_only_btn, self.redo_btn, self.skip_btn, self.goto_btn, self.prev_btn, self.next_btn):
            if self.auto:
                b.config(state="disabled")
        if not self.auto:
            for b in (self.skip_btn, self.goto_btn, self.prev_btn, self.next_btn):
                b.config(state="normal")
        self.status.config(text=message, fg="blue" if busy else "black")

    def start_analysis(self, comments):
        self.set_busy(True, f"Analysing with {self.model} ...")
        prior = self.prior_for(self.i)
        i, model = self.i, self.model
        self.wait_left = None
        self.call_started = time.time()

        def on_wait(seconds_left):          # called from the background thread during a rate-limit wait
            self.wait_left = (i, seconds_left)

        def work():
            try:
                res, _, _ = interpreter.interpret_tile(self.client, self.rows, i, self.tiles_dir,
                                                       self.background, prior, comments,
                                                       model=model, on_wait=on_wait)
                self.results.put((i, comments, res, None))
            except Exception as e:
                self.results.put((i, comments, None, e))

        threading.Thread(target=work, daemon=True).start()

    def check_result(self):
        """Runs every 200 ms: picks up answers from the background thread."""
        self.root.after(200, self.check_result)
        if self.auto and self.auto_retry_at is not None:
            left = max(0, int(self.auto_retry_at - datetime.datetime.now().timestamp()))
            self.status.config(fg="darkorange", text=self.auto_wait_msg + f"  Retrying in {left} s ...")
        seconds = int(time.time() - self.call_started)
        if self.busy and self.wait_left and self.wait_left[0] == self.i:
            left = self.wait_left[1]
            self.status.config(fg="darkorange", text=(
                f"Per-minute rate limit - retrying in {left} s ..." if left
                else f"Analysing with {self.model} (retry) ... {seconds} s"))
        elif self.busy and self.status.cget("text").startswith("Analysing with"):   # not over a batch message
            self.status.config(text=f"Analysing with {self.model} ... {seconds} s")
        try:
            i, comments, res, err = self.results.get_nowait()
        except queue.Empty:
            return
        if i != self.i:                 # answer for a tile we already left - ignore
            return
        if err:
            if self.auto:
                self.handle_auto_error(err)
            else:
                self.handle_error(err, comments)
            return
        self.ai_result = res
        self.history.append({'comments': comments, 'result': res})
        self.fill_panels(res)
        self.ai_panels = self.read_panels()      # unedited version, to detect user edits later
        self.loaded_edited = False
        note = "  |  similar to previous tile" if res.get('similar_to_previous') else ""
        if self.auto:
            self.auto_failures = 0
            final = result_to_final(res)
            self.ai_panels = final
            self.write_record(res['status'], final, reviewed=False)
            self.auto_done += 1
            todo = sum(1 for j in range(len(self.rows)) if not os.path.exists(self.record_path(j)))
            self.set_busy(False, f"UNSUPERVISED: saved tile {self.i + 1} ({res['status']}, {res.get('_model', '')}, "
                                f"{seconds} s)  |  {self.auto_done} done this run, {todo} still to do")
            self.status.config(fg=AUTO_COLOUR)
            self.root.after(AUTO_PAUSE_SECONDS * 1000, self.auto_next)
            return
        self.set_busy(False, f"Attempt {len(self.history)} ready ({res['status']}, {res.get('_model', '')}, "
                             f"{seconds} s){note}")

    def handle_error(self, err, comments):
        """Plain-English handling of failed Gemini calls; offers the fallback model on a daily quota."""
        if isinstance(err, interpreter.QuotaExhausted) and err.daily:
            used_up = self.model
            if self.switch_to_fallback():
                self.start_analysis(comments)
                return
            self.set_busy(False, f"Daily quota used up for {used_up}. Saved work is safe - "
                                 "close and resume later.")
            if interpreter.ON_DAILY_QUOTA != "ask" or used_up == interpreter.FALLBACK_MODEL:
                messagebox.showinfo("Daily quota used up",
                                    f"The daily free-tier quota for {used_up} is used up.\n"
                                    "Close the window and resume tomorrow (the allowance resets at midnight "
                                    "US Pacific time) - the tile picker will start at the first tile without "
                                    "a saved record.")
        elif isinstance(err, interpreter.QuotaExhausted):
            self.set_busy(False, "Per-minute limit still hit after retries - wait a minute, then "
                                 "press Redo Analysis.")
            messagebox.showwarning("Rate limited",
                                   f"Gemini is still refusing calls to {self.model} after "
                                   f"{interpreter.RETRIES_ON_RATE_LIMIT} waits.\n"
                                   "Wait a minute or two, then press Redo Analysis.")
        else:
            self.set_busy(False, explain_error(err) + "  Press Redo Analysis to try again.")
            messagebox.showerror("Gemini error", explain_error(err) + "\n\nPress Redo Analysis to try again."
                                 "\n\nDetails (for troubleshooting):\n" + str(err)[:600])

    # ---------- unsupervised mode ----------
    def toggle_auto(self):
        if self.auto:
            self.stop_auto()
        else:
            if self.busy:
                return
            if messagebox.askyesno("Run unsupervised",
                                   f"Interpret and save every tile still to do, from this tile {'UP' if self.step < 0 else 'down'}, "
                                   "without review?\n\nAnswers are saved unchanged and marked 'not reviewed'. "
                                   "You can pause at any time."):
                self.auto = True
                self.start_auto()

    def start_auto(self):
        self.auto = True
        self.auto_done = 0
        self.auto_failures = 0
        self.auto_retry_at = None
        self.auto_btn.config(text="Pause unsupervised", bg="#ffd0d0")
        self.load_tile()

    def auto_next(self):
        if self.auto and self.auto_retry_at is None:
            self.i += self.step
            self.load_tile()

    def stop_auto(self, finished=False, reason=""):
        """Leave unsupervised mode; the current tile stays on screen for normal review."""
        was_auto = self.auto
        self.auto = False
        self.auto_retry_at = None
        self.auto_btn.config(text="Run unsupervised", bg=self.goto_btn.cget("bg"))
        todo = sum(1 for j in range(len(self.rows)) if not os.path.exists(self.record_path(j)))
        summary = (f"{self.auto_done} tile(s) interpreted and saved in this run.\n"
                   f"{todo} tile(s) still have no record.")
        if finished:
            self.set_busy(False, "Unsupervised run finished.")
            messagebox.showinfo("Unsupervised run finished",
                                summary + "\n\nUnreviewed tiles show in blue in the tile picker "
                                          "(Go to Tile...) if you want to check them.")
            self.i = max(0, min(self.i, len(self.rows) - 1))
            if self.read_record(self.i):
                self.load_tile()
        elif reason:
            self.set_busy(False, "Unsupervised run stopped - " + reason.splitlines()[0])
            messagebox.showwarning("Unsupervised run stopped", reason + "\n\n" + summary)
        elif was_auto:
            self.set_busy(self.busy, "Unsupervised run paused - normal review."
                          + ("  (Waiting for Gemini's answer for this tile ...)" if self.busy else ""))

    def handle_auto_error(self, err):
        """Unsupervised: deal with a failed call without asking, where that is safe."""
        Q = interpreter.QuotaExhausted
        if isinstance(err, Q) and err.daily:
            if self.switch_to_fallback():
                self.start_analysis("")
                return
            self.stop_auto(reason=(
                f"The free daily Gemini allowance for {self.model} is used up.\n"
                "Nothing is lost: run Step 5 again later (the allowance resets once a day, at midnight "
                "US Pacific time) and choose 'Run unsupervised' - it continues where it stopped."))
            return
        self.auto_failures += 1
        if self.auto_failures >= AUTO_MAX_FAILURES:
            what = ("Gemini's per-minute limit was still hit after several waits." if isinstance(err, Q)
                    else explain_error(err))
            self.stop_auto(reason=f"{what}\n\n{self.auto_failures} calls in a row failed, so the run was "
                                  f"paused.\nPress 'Run unsupervised' to try again later.\n\n"
                                  f"Details: {str(err)[:400]}")
            return
        self.auto_wait_msg = (("Per-minute limit hit." if isinstance(err, Q) else explain_error(err))
                              + f"  (failure {self.auto_failures} of {AUTO_MAX_FAILURES})")
        print(f"  {self.auto_wait_msg}  {str(err)[:200]}")
        self.auto_retry_at = datetime.datetime.now().timestamp() + AUTO_RETRY_WAIT_SECONDS

        def retry():
            if self.auto and self.auto_retry_at is not None:
                self.auto_retry_at = None
                self.start_analysis("")
        self.root.after(AUTO_RETRY_WAIT_SECONDS * 1000, retry)

    # ---------- batch jobs (paid key, about half price, results within 24 h) ----------
    def get_batch_client(self):
        if self.batch_client is None:
            self.batch_client = interpreter.make_client(paid=True)
        return self.batch_client

    def batch_cost_estimate(self, n):
        """' (estimate ~$x, from your average cost per tile so far)' or ''."""
        s = core_ui.usage_summary(None).get(interpreter.MODEL_NAME)
        if not s or not s['calls'] or s['cost'] is None:
            return ""
        est = s['cost'] / s['calls'] * n * core_ui.BATCH_DISCOUNT
        return f": about ${core_ui.fmt_cost(est)}, from your average cost per tile so far"

    def batch_range_dialog(self, start):
        """Batch job window: tile range (From / To, numbers as in the tile list) and whether to redo
        tiles that already have a record. Returns (tiles to send, tiles to redo) or None."""
        pending = self.in_batch()
        n = len(self.rows)
        win = tk.Toplevel(self.root)
        win.title("Submit batch job (paid)")
        win.transient(self.root)
        win.grab_set()
        interpreter.load_dotenv(interpreter.ENV_FILE)
        key = (f"Uses {interpreter.PAID_KEY_NAME} from the .env file."
               if os.environ.get(interpreter.PAID_KEY_NAME) else
               f"No {interpreter.PAID_KEY_NAME} in the .env file, so GEMINI_API_KEY is used - it must be "
               "billing-enabled (free-tier keys cannot run batch jobs).")
        tk.Label(win, text=f"Send tiles to {interpreter.MODEL_NAME} as a batch job", font=("Arial", 11, "bold")
                 ).pack(anchor="w", padx=12, pady=(10, 4))
        f = tk.Frame(win)
        f.pack(anchor="w", padx=12)
        v_from, v_to = ((tk.StringVar(value="1"), tk.StringVar(value=str(start + 1))) if self.step < 0
                        else (tk.StringVar(value=str(start + 1)), tk.StringVar(value=str(n))))
        tk.Label(f, text="From tile").pack(side=tk.LEFT)
        tk.Entry(f, textvariable=v_from, width=6).pack(side=tk.LEFT, padx=4)
        tk.Label(f, text="to tile").pack(side=tk.LEFT)
        tk.Entry(f, textvariable=v_to, width=6).pack(side=tk.LEFT, padx=4)
        tk.Label(f, text=f"(1 - {n}, numbers as in the tile list)", fg="#666666").pack(side=tk.LEFT, padx=6)
        v_redo = tk.BooleanVar(value=False)
        tk.Checkbutton(win, variable=v_redo, justify="left", anchor="w",
                       text="Also redo tiles in the range that already have a saved record (for testing: their "
                            "records are\nreplaced by the new answers, marked 'not reviewed')"
                       ).pack(anchor="w", padx=12, pady=(6, 0))
        count = tk.Label(win, font=("Arial", 10, "bold"), anchor="w", justify="left")
        count.pack(fill=tk.X, padx=12, pady=6)
        tk.Label(win, justify="left", anchor="w", text=(
            f"- Paid: about half the normal price.  {key}\n"
            "- Results usually come within minutes to a few hours (at most 24 h). You can close this "
            "window:\n  Step 5 collects the results the next time it opens, or press 'Batch jobs...'.\n"
            "- Each tile is interpreted on its own: the tile logged before it (below, when logging upward) "
            "is only\n  sent as its continuity anchor if it already has a saved record now.\n"
            "- Answers are saved as 'not reviewed' (blue), like an unsupervised run.\n"
            "- The images are uploaded first; that takes a few minutes.")).pack(anchor="w", padx=12)
        result = {}

        def picked():
            try:
                a, b = int(v_from.get()), int(v_to.get())
            except ValueError:
                return None
            if not (1 <= a <= b <= n):
                return None
            rng = range(a - 1, b)
            todo = [j for j in rng if self.is_todo(j, pending)]
            redo = [j for j in rng if v_redo.get() and self.rows[j]['tile_file'] not in pending
                    and os.path.exists(self.record_path(j))]
            return sorted(todo + redo), redo

        def update(*_):
            p = picked()
            if p is None:
                count.config(text=f"Type a range within 1 - {n} (From no larger than To).", fg="red")
                send.config(state="disabled")
                return
            todo, redo = p
            have = sum(1 for j in range(int(v_from.get()) - 1, int(v_to.get()))
                       if os.path.exists(self.record_path(j)))
            text = f"{len(todo)} tile(s) to send" + (self.batch_cost_estimate(len(todo)) if todo else "")
            if redo:
                text += f"\n  including {len(redo)} with a saved record, which will be REPLACED"
            elif have:
                text += f"\n  ({have} tile(s) in the range already have a record and are left alone)"
            count.config(text=text, fg="#a00000" if redo else "black")
            send.config(state="normal" if todo else "disabled")

        def ok():
            p = picked()
            if not p or not p[0]:
                return
            if p[1] and not messagebox.askyesno(
                    "Redo saved tiles", f"{len(p[1])} saved record(s) in tiles {v_from.get()} - {v_to.get()} "
                    "will be replaced by the batch answers when they arrive, including any you reviewed or "
                    "edited.\n\nContinue?", default="no", parent=win):
                return
            result['choice'] = p
            win.destroy()
        bf = tk.Frame(win)
        bf.pack(pady=10)
        send = tk.Button(bf, text="Submit batch job", width=18, font=("Arial", 10, "bold"), command=ok)
        send.pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
        for v in (v_from, v_to, v_redo):
            v.trace_add("write", update)
        update()
        self.root.wait_window(win)
        return result.get('choice')

    def submit_batch(self, start):
        """Ask for the tile range (default: tile 'start' to the last), then upload those tiles and
        submit them as batch job(s)."""
        choice = self.batch_range_dialog(start)
        if not choice:
            self.load_tile()
            return
        todo, redo = choice
        try:
            client = self.get_batch_client()
        except Exception as e:
            messagebox.showerror("Batch job", str(e))
            self.load_tile()
            return
        self.batch_redo = {self.rows[j]['tile_file'] for j in redo}
        self.batch_stamp = interpreter.record_stamp(self.tiles_dir)
        priors = {j: self.prior_for(j) for j in todo}
        self.submitting = {self.rows[j]['tile_file'] for j in todo}
        self.load_tile()                      # shows the tile without calling Gemini (it is in the batch)
        for b in (self.save_btn, self.save_only_btn, self.redo_btn, self.skip_btn, self.goto_btn, self.prev_btn,
                  self.next_btn, self.auto_btn, self.batch_btn):
            b.config(state="disabled")
        self.status.config(fg=BATCH_COLOUR, text="Preparing batch job ...")

        def work():
            try:
                new = interpreter.batch_submit(client, self.rows, todo, self.tiles_dir, self.background,
                                               priors, interpreter.MODEL_NAME,
                                               progress=lambda d, t, text: self.batch_msgs.put(('progress', text)))
                self.batch_msgs.put(('done', new))
            except Exception as e:
                self.batch_msgs.put(('error', e))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(300, self.poll_batch_submit)

    def poll_batch_submit(self):
        msg = None
        try:
            while True:
                msg = self.batch_msgs.get_nowait()
                if msg[0] != 'progress':
                    break
                self.status.config(fg=BATCH_COLOUR, text=msg[1])
        except queue.Empty:
            pass
        if msg is None or msg[0] == 'progress':
            self.root.after(300, self.poll_batch_submit)
            return
        self.submitting = set()
        self.batch_jobs = interpreter.load_batch_jobs(self.tiles_dir)
        for b in (self.skip_btn, self.goto_btn, self.prev_btn, self.next_btn, self.auto_btn, self.batch_btn):
            b.config(state="normal")
        self.load_tile()
        if msg[0] == 'error':
            self.batch_redo = set()
            err = msg[1]
            messagebox.showerror("Batch job not submitted", interpreter.explain_batch_error(err) +
                                 "\n\nDetails (for troubleshooting):\n" + str(err)[:600])
            return
        # Remember with each new job what produced it (the settings and Background.txt at submission,
        # not at collection) and which tiles' saved records its answers may replace
        new_names = {e['name'] for e in msg[1]}
        for e in self.batch_jobs:
            if e['name'] in new_names:
                e['stamp'] = self.batch_stamp
                if self.batch_redo:
                    e['redo'] = sorted(set(e.get('tiles', [])) & self.batch_redo)
        interpreter.save_batch_jobs(self.tiles_dir, self.batch_jobs)
        self.batch_redo = set()
        n = sum(len(e['tiles']) for e in msg[1])
        messagebox.showinfo("Batch job submitted",
                            f"{n} tile(s) submitted in {len(msg[1])} batch job(s).\n\n"
                            "They show in purple in the tile picker until the answers are collected. "
                            "Close the window if you like: the results are collected the next time Step 5 "
                            "opens, or press 'Batch jobs...' to check now.")

    def check_batches(self, quiet=False):
        """Ask Google about every submitted job and save the answers of finished ones.
        Returns a list of text lines describing each job. quiet: only report if something finished."""
        jobs = interpreter.load_batch_jobs(self.tiles_dir)
        if not jobs:
            self.batch_jobs = []
            return ["No batch jobs waiting."]
        self.status.config(fg=BATCH_COLOUR, text="Checking batch jobs ...")
        self.root.update()
        try:
            client = self.get_batch_client()
        except Exception as e:
            return [str(e)]
        names = {r['tile_file']: i for i, r in enumerate(self.rows)}
        lines, keep, finished = [], [], False
        for e in jobs:
            head = f"Job submitted {e.get('submitted', '?')}, {len(e.get('tiles', []))} tiles, {e.get('model', '')}"
            try:
                job = interpreter.batch_state(client, e)
            except Exception as err:
                lines.append(f"{head}: could not check - {interpreter.explain_batch_error(err)}")
                keep.append(e)
                continue
            state = e['state']
            if state not in interpreter.BATCH_FINISHED:
                lines.append(f"{head}: {interpreter.BATCH_STATE_TEXT.get(state, state)}")
                keep.append(e)
                continue
            finished = True
            saved = failed = kept = 0
            if state in ("JOB_STATE_SUCCEEDED", "JOB_STATE_PARTIALLY_SUCCEEDED"):
                try:
                    answers = interpreter.batch_results(client, e, job)
                except Exception as err:
                    lines.append(f"{head}: finished, but the answers could not be downloaded - "
                                 f"{interpreter.explain_error(err)} (will try again next time)")
                    keep.append(e)
                    continue
                for k, (tile, res, err) in enumerate(answers, 1):
                    i = names.get(tile)
                    if i is None:
                        continue
                    if os.path.exists(self.record_path(i)) and tile not in e.get('redo', []):
                        kept += 1                 # reviewed by hand meanwhile: keep that record
                        continue
                    if res is None:
                        failed += 1
                        print(f"  batch answer failed for {tile}: {err}")
                        continue
                    self.status.config(text=f"Saving batch answers: {k} of {len(answers)} ...")
                    self.root.update()
                    self.save_batch_record(i, res, e.get('stamp'))
                    saved += 1
                lines.append(f"{head}: {interpreter.BATCH_STATE_TEXT.get(state, state)} - {saved} saved"
                             + (f", {failed} failed (still to do)" if failed else "")
                             + (f", {kept} already had a record (kept)" if kept else ""))
            else:
                lines.append(f"{head}: {interpreter.BATCH_STATE_TEXT.get(state, state)} - nothing saved; "
                             "those tiles are back on the to-do list"
                             + (f" ({job.error.message})" if getattr(job, 'error', None)
                                and getattr(job.error, 'message', None) else ""))
            threading.Thread(target=interpreter.batch_cleanup, args=(client, e), daemon=True).start()
        interpreter.save_batch_jobs(self.tiles_dir, keep)
        self.batch_jobs = keep
        self.status.config(fg="black", text="")
        if finished or not quiet:
            messagebox.showinfo("Batch jobs", "\n\n".join(lines) + (
                "\n\nSaved answers are marked 'not reviewed' (blue in the tile picker)." if finished else ""))
        return lines

    def save_batch_record(self, i, res, stamp=None):
        r = self.rows[i]
        record = {
            'tile_file': r['tile_file'], 'strip_name': r['strip_name'],
            'depth_top': r['top'], 'depth_bottom': r['bot'],
            'status': res['status'],
            'final': result_to_final(res),
            'edited_by_user': False,
            'model': res.get('_model'),
            'saved_at': datetime.datetime.now().isoformat(timespec="seconds"),
            'redo_history': [{'comments': '', 'result': res}],
            'reviewed': False,
            'batch_job': res.get('_batch'),
            **(stamp or {}),                  # settings when the job was sent (older jobs: none)
        }
        self.save_record(i, record, quiet=True)

    def batch_window(self):
        """Check the batch jobs (collecting finished ones), with an option to cancel waiting jobs."""
        if self.busy or self.submitting:
            return
        self.check_batches()
        if self.batch_jobs and messagebox.askyesno(
                "Batch jobs", f"{len(self.batch_jobs)} batch job(s) still waiting.\n\n"
                              "Cancel them? (Normally: No - let them finish.)", default="no"):
            client = self.get_batch_client()
            for e in self.batch_jobs:
                try:
                    interpreter.batch_cancel(client, e)
                except Exception as err:
                    print(f"  could not cancel {e['name']}: {err}")
            messagebox.showinfo("Batch jobs", "Cancel requested. Press 'Batch jobs...' again in a minute: "
                                              "cancelled jobs are then removed and their tiles are back on "
                                              "the to-do list.")
        # the tile on screen was waiting for its batch answer and now has it: show it
        if self.ai_result is None and not self.busy and not self.auto and self.read_record(self.i):
            self.load_tile()

    # ---------- buttons ----------
    def redo(self):
        if self.busy:
            return
        comments = self.comments_text.get("1.0", tk.END).strip()
        if comments:
            self.log_request(comments)
        self.start_analysis(comments)

    def log_request(self, comments):
        """Add one line to <project>/RevisionRequests.txt: tile number, depths, the redo comment."""
        path = os.path.join(os.path.dirname(os.path.normpath(self.tiles_dir)), REQUESTS_FILE_NAME)
        r = self.rows[self.i]
        line = (f"Tile {self.i + 1} ({r['top']:.2f}-{r['bot']:.2f} {core_ui.depth_unit()}): "
                + " / ".join(s.strip() for s in comments.splitlines() if s.strip()))
        try:
            new = not os.path.exists(path)
            with open(path, "a", encoding="utf-8") as fh:
                if new:
                    fh.write("# Redo Analysis requests in this project, one per line, in the order they were made.\n"
                             "# Useful for improving Background.txt (LEARNED WATCH-OUTS). Delete freely.\n")
                fh.write(line + "\n")
        except OSError as e:
            print(f"  revision request not logged: {e}")

    def write_record(self, status, final, reviewed=True, classes=None):
        """classes: facies / e-facies fields added to final (not counted as an edit of the AI's text)."""
        r = self.rows[self.i]
        edited = final is not None and (self.loaded_edited or final != self.ai_panels)
        if final is not None and classes:
            final = dict(final, **classes)
        record = {
            'tile_file': r['tile_file'], 'strip_name': r['strip_name'],
            'depth_top': r['top'], 'depth_bottom': r['bot'],
            'status': status,
            'final': final,
            'edited_by_user': edited,
            'model': (self.ai_result or {}).get('_model') or self.model,   # model that produced the answer
            'saved_at': datetime.datetime.now().isoformat(timespec="seconds"),
            'redo_history': self.history,
            'reviewed': reviewed,                     # False = saved by an unsupervised run
        }
        self.save_record(self.i, record, quiet=self.auto)

    def save_record(self, i, record, quiet=False):
        """Write tile i's record and draw its output tile (quiet: drawing problems only printed)."""
        # What produced it: schema version, Background.txt fingerprint, thinking level, temperature
        for k, v in interpreter.record_stamp(self.tiles_dir).items():
            record.setdefault(k, v)
        with open(self.record_path(i), "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, ensure_ascii=False)
        # New ichnogenus / structure names join the project's lists, which Gemini sees from the next call on
        project = os.path.dirname(os.path.normpath(self.tiles_dir))
        fin = record.get('final') or {}
        try:
            grew = interpreter.add_ichnogenera(project, fin.get('ichnogenera'))
            grew = interpreter.add_structures(project, fin.get('sedimentary_structures')) or grew
            if grew:
                self.background = interpreter.load_background(self.tiles_dir)
        except OSError as e:
            print(f"  ichnogenera / structures list not updated: {e}")
        # Step 3d: draw the finished output tile (OutPutTiles). A drawing problem never blocks saving.
        try:
            renderer.render_and_save(record, self.tiles_dir)
        except Exception as e:
            if quiet:                     # never stop an unsupervised run for a drawing problem
                print(f"  output tile not drawn for {record['tile_file']}: {e}")
                return
            messagebox.showwarning("Output tile not drawn",
                                   f"The record was saved, but the output picture failed:\n{e}\n\n"
                                   "Run 06-CoreTileRenderer.py later to redraw all output tiles.")

    def save_and_next(self):
        if self.save_tile():
            self.i += self.step
            self.load_tile()

    def save_only(self):
        """Save: save the (edited) record and stay on this tile - no move, no Gemini call."""
        if self.save_tile():
            self.load_tile(analyse=False)          # reload the saved record (it exists, so no API call)
            self.status.config(text="Saved. " + self.status.cget("text"))

    def save_tile(self):
        """Check and save the current tile's record. Returns True if it was saved."""
        if self.busy or self.ai_result is None:
            return False
        final = self.read_panels()
        bad = [f"{label}: {final[k]}" for label, k in zip(("Grain size", "Finest", "Coarsest"),
                                                          interpreter.GRAIN_SIZE_FIELDS)
               if interpreter.grain_size_code(final[k]) is None]
        if bad:
            messagebox.showerror("Grain size", "Not a grain size code:\n" + "\n".join(bad) + "\n\nUse "
                                 + ", ".join(interpreter.GRAIN_SIZES) + " (coarsest to finest), with or "
                                 "without a ?, or leave it blank.")
            return False
        # Double check: a genus named in the Ichnology text but missing from the Ichnogenera
        # box is added to it (the unedited answer gets the same, so this is not an "edit")
        project = os.path.dirname(os.path.normpath(self.tiles_dir))
        known = interpreter.read_ichnogenera(project)
        known_st = interpreter.read_structures(project)
        for fin in (final, self.ai_panels):
            if fin:
                fin['ichnogenera'] = interpreter.complete_ichnogenera(
                    fin.get('ichnogenera'), "\n".join(fin.get('ichnology') or []), known)
                fin['sedimentary_structures'] = interpreter.complete_structures(
                    fin.get('sedimentary_structures'), "\n".join(fin.get('lithology_structures') or []),
                    known_st)
        status = self.ai_result['status']
        if status == 'empty' and any(final[k] for k in ('lithology_structures', 'biota', 'ichnology')):
            status = 'core'           # user typed a description into an "empty" tile
        classes = None
        if status == 'core':
            classes, problem = self.read_classes()
            if problem:
                messagebox.showerror("Facies", problem)
                return False
        self.write_record(status, final, classes=classes)
        if classes is not None:
            self.save_facies_assignment(classes['facies'])
        return True

    def browse(self, step):
        """Previous / Next: move without saving, so browsing never marks a tile reviewed,
        and without calling Gemini (press Redo Analysis on a tile that has no record yet)."""
        j = self.i + step * self.step      # 'Next' follows the logging direction
        if self.auto or not 0 <= j < len(self.rows):
            return
        if (self.ai_panels is not None
                and (self.read_panels() != self.ai_panels or self.read_class_boxes() != self.classes_shown)
                and not messagebox.askyesno("Unsaved edits",
                                            "You edited this tile's text but did not save it.\n\n"
                                            "Leave it and discard the edits?")):
            return
        self.i = j
        self.load_tile(analyse=False)

    # ---------- find and replace in all tiles (Ctrl+Alt+F) ----------
    def has_unsaved_work(self):
        """Edits, or a Gemini answer, on screen that are not in the tile's saved record."""
        if self.ai_result is None:
            return False
        rec = self.read_record(self.i)
        return (rec is None or len(self.history) != len(rec.get('redo_history', []))
                or self.read_panels() != self.ai_panels or self.read_class_boxes() != self.classes_shown)

    def find_replace_dialog(self, event=None):
        if self.busy or self.auto or self.submitting:
            messagebox.showinfo("Find and replace", "Wait until Gemini has finished (or pause the "
                                                    "unsupervised run), then try again.")
            return "break"
        if self.has_unsaved_work():
            messagebox.showinfo("Find and replace", "This tile has text that is not saved yet.\n\n"
                                                    "Save it first (or leave the tile without saving), "
                                                    "then press Ctrl+Alt+F again.")
            return "break"
        win = tk.Toplevel(self.root)
        win.title("Find and replace in all tiles")
        win.transient(self.root)
        win.resizable(False, False)
        entries = []
        for row, label in enumerate(("Find:", "Replace with:")):
            tk.Label(win, text=label, font=("Arial", 11)).grid(row=row, column=0, sticky="e", padx=(14, 6), pady=6)
            e = tk.Entry(win, width=45, font=("Arial", 11))
            e.grid(row=row, column=1, columnspan=2, sticky="we", padx=(0, 14), pady=6)
            entries.append(e)
        whole, case = tk.BooleanVar(win, True), tk.BooleanVar(win, False)
        tk.Checkbutton(win, text="Whole words only", variable=whole).grid(row=2, column=1, sticky="w")
        tk.Checkbutton(win, text="Match case", variable=case).grid(row=2, column=2, sticky="w")
        tk.Label(win, justify="left", fg="#555555",
                 text="Works on the saved text of all tiles and on the Ichnogenera and\n"
                      "structures lists. You see the number of matches before anything changes."
                 ).grid(row=3, column=1, columnspan=2, sticky="w", pady=4)
        note = tk.Label(win, text="", fg="#b00000")
        note.grid(row=4, column=0, columnspan=3, padx=14)

        def apply(*_):
            find, replace = entries[0].get().strip(), entries[1].get().strip()
            if not find:
                note.config(text="Type the words to find.")
            elif find == replace:
                note.config(text="The two texts are the same.")
            elif self.find_replace(find, replace, whole.get(), case.get(), win) == 0:
                note.config(text=f"'{find}' was not found.")
            return "break"

        bar = tk.Frame(win)
        bar.grid(row=5, column=0, columnspan=3, pady=(4, 12))
        tk.Button(bar, text="Replace in all tiles", width=18, command=apply).pack(side=tk.LEFT, padx=6)
        tk.Button(bar, text="Cancel", width=10, command=win.destroy).pack(side=tk.LEFT, padx=6)
        win.bind("<Return>", apply)
        win.bind("<Escape>", lambda e: win.destroy())
        win.geometry(f"+{self.root.winfo_rootx() + 300}+{self.root.winfo_rooty() + 200}")
        win.grab_set()
        entries[0].focus_force()
        return "break"

    def find_replace(self, find, replace, whole_words, match_case, win):
        """Count the matches, ask, back up, replace, redraw. Returns the number of matches;
        closes the dialog 'win' once the replacement has been made."""
        sub = make_replacer(find, replace, whole_words, match_case)
        changed, n_tiles, unread = [], 0, []            # changed: (record path, new record)
        for i in range(len(self.rows)):
            try:
                rec = self.read_record(i)
            except (OSError, ValueError):
                unread.append(self.rows[i]['tile_file'])
                continue
            if not rec or rec.get('status') != 'core' or not rec.get('final'):
                continue
            final, n = replace_in_final(rec['final'], sub)
            if n:
                n_tiles += n
                changed.append((self.record_path(i), dict(rec, final=final, edited_by_user=True)))
        lists, n_lists = [], 0                          # lists: (path, new names, heading)
        for path, names, parse, what in (
                (interpreter.ichnogenera_path(self.project), interpreter.read_ichnogenera(self.project),
                 interpreter.parse_ichnogenus, "Ichnogenera"),
                (interpreter.structures_path(self.project), interpreter.read_structures(self.project),
                 interpreter.parse_structure, "Sedimentary structures")):
            names, n = replace_in_list(names, sub, parse)
            if n:
                n_lists += n
                lists.append((path, names, what))
        skipped = (f"\n\n{len(unread)} record(s) could not be read and are left out:\n"
                   + "\n".join(unread[:5]) if unread else "")
        total = n_tiles + n_lists
        if not total:
            if unread:
                messagebox.showwarning("Find and replace", skipped.strip(), parent=win)
            return 0
        action = f"Replace '{find}' with '{replace}'?" if replace else f"Delete '{find}'?"
        if not messagebox.askyesno(
                "Find and replace", f"{action}\n\n{n_tiles} match(es) in {len(changed)} tile(s)\n"
                                    f"{n_lists} in the Ichnogenera / structures lists{skipped}", parent=win):
            return total

        backup = os.path.join(self.project, REPLACE_BACKUP_FOLDER,
                              datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            os.makedirs(backup)
            for path in [c[0] for c in changed] + [l[0] for l in lists]:
                shutil.copy2(path, backup)
            with open(os.path.join(backup, "_what_was_replaced.txt"), "w", encoding="utf-8") as fh:
                fh.write(f"Find: {find}\nReplace with: {replace}\nWhole words only: {whole_words}\n"
                         f"Match case: {match_case}\n\nThe files here are as they were before. To undo: copy the "
                         f".json files back to {OUTPUT_FOLDER_NAME} and any list (.txt) to the project folder, "
                         "then run Step 6 to redraw the output tiles.\n")
        except OSError as e:
            messagebox.showerror("Find and replace", f"Nothing was changed: the backup could not be made.\n{e}",
                                 parent=win)
            return total
        written = []
        try:
            for path, rec in changed:
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(rec, fh, indent=2, ensure_ascii=False)
                written.append((path, rec))
            for path, names, what in lists:
                interpreter._write_list(path, names, what)
        except OSError as e:
            messagebox.showerror("Find and replace", f"Stopped part way: a file could not be written.\n{e}\n\n"
                                                     f"{len(written)} of {len(changed)} tile(s) were changed. The "
                                                     f"files as they were before are in\n{backup}", parent=win)
            total, changed = None, written              # finish the tiles that were changed
        win.destroy()
        self.background = interpreter.load_background(self.tiles_dir)    # Gemini is shown the new lists

        drawn, failed = self.redraw_tiles("Find and replace", [rec for _, rec in changed])
        if total is None:                               # the error was already reported
            return 1
        left = len(changed) - drawn
        messagebox.showinfo("Find and replace",
                            f"{total} replacement(s): {len(changed)} tile(s), {n_lists} in the lists.\n"
                            f"{drawn} output tile(s) redrawn."
                            + (f"\n{left} not redrawn{f' ({failed} failed)' if failed else ''}: run Step 6 to "
                               "redraw them." if left else "")
                            + f"\n\nThe files as they were before are in\n{backup}")
        return total

    def redraw_tiles(self, title, records):
        """Redraw the output tiles of changed records, then show the current tile's new values (a typed
        redo comment is kept). Returns (number drawn, number failed)."""
        drawn, failed = 0, 0
        if records:
            progress = core_ui.ProgressWindow(self.root, title, "Redrawing the changed output tiles")
            progress.win.grab_set()                     # no saving or browsing meanwhile
            for k, rec in enumerate(records):
                progress.update(k, len(records), rec['tile_file'])
                if progress.stopped:
                    break
                try:
                    renderer.render_and_save(rec, self.tiles_dir)
                    drawn += 1
                except Exception as e:
                    failed += 1
                    print(f"  output tile not drawn for {rec['tile_file']}: {e}")
            progress.close()
        if self.read_record(self.i):
            comments = self.comments_text.get("1.0", "end-1c")
            self.load_tile(analyse=False)
            self.comments_text.insert("1.0", comments)
        return drawn, failed

    # ---------- grain sizes from a file (Ctrl+Alt+G) ----------
    def load_grain_sizes(self, event=None):
        """Ask for a grain size file, check it, ask, back up, and put its values in the tiles' records."""
        title = "Load grain sizes"
        if self.busy or self.auto or self.submitting:
            messagebox.showinfo(title, "Wait until Gemini has finished (or pause the unsupervised run), "
                                       "then try again.")
            return "break"
        if self.has_unsaved_work():
            messagebox.showinfo(title, "This tile has text that is not saved yet.\n\nSave it first (or leave the "
                                       "tile without saving), then press Ctrl+Alt+G again.")
            return "break"
        path = filedialog.askopenfilename(title=f"Grain size file ({GRAIN_FILE_HEADERS})", parent=self.root,
                                          initialdir=self.project, filetypes=[("CSV files", "*.csv")])
        if not path:
            return "break"
        try:
            rows, errors, blank = read_grain_file(path)
        except (OSError, ValueError, csv.Error) as e:
            messagebox.showerror(title, f"Nothing was changed: the file could not be used.\n\n{e}")
            return "break"
        values, more, outside = match_grain_rows(rows, self.rows)
        errors = sorted(errors + more, key=lambda x: x[0])
        if errors:
            self.show_grain_errors(path, errors)
            return "break"

        changed, no_record, no_core, unread = [], 0, 0, 0       # changed: (record path, new record)
        for i, codes in sorted(values.items()):
            try:
                rec = self.read_record(i)
            except (OSError, ValueError):
                unread += 1
                continue
            if rec is None:
                no_record += 1
            elif rec.get('status') != 'core' or not rec.get('final'):
                no_core += 1
            else:                                               # 'reviewed' stays as it is
                changed.append((self.record_path(i),
                                dict(rec, final=dict(rec['final'], **codes), edited_by_user=True)))
        notes = []
        if outside:
            notes.append(f"{len(outside)} depth(s) in the file are not in any tile: "
                         + ", ".join(f"{d:g}" for d in outside[:8]) + (" ..." if len(outside) > 8 else ""))
        if no_record:
            notes.append(f"{no_record} tile(s) have no saved record yet: load the file again once they do")
        if no_core:
            notes.append(f"{no_core} tile(s) are skipped or empty")
        if unread:
            notes.append(f"{unread} tile record(s) could not be read")
        if blank:
            notes.append(f"{blank} row(s) in the file have no grain sizes")
        notes = "\n\nLeft out:\n- " + "\n- ".join(notes) if notes else ""
        if not changed:
            messagebox.showwarning(title, "Nothing to load: no row of the file matches a tile with a saved "
                                          f"record.{notes}")
            return "break"
        if not messagebox.askyesno(
                title, "This command will overwrite the grain size values on all tiles that have a depth in the "
                       f"file: {len(changed)} of {len(self.rows)} tiles.\nThe other tiles are not changed.{notes}\n\n"
                       "Are you sure you wish to proceed?", icon="warning", default="no"):
            return "break"

        backup = os.path.join(self.project, GRAIN_BACKUP_FOLDER, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        try:
            os.makedirs(backup)
            for p, _ in changed:
                shutil.copy2(p, backup)
        except OSError as e:
            messagebox.showerror(title, f"Nothing was changed: the backup could not be made.\n{e}")
            return "break"
        written, problem = [], None
        try:
            for p, rec in changed:
                with open(p, "w", encoding="utf-8") as fh:
                    json.dump(rec, fh, indent=2, ensure_ascii=False)
                written.append(rec)
        except OSError as e:
            problem = e
        drawn, _ = self.redraw_tiles(title, written)
        left = len(written) - drawn
        text = (f"Grain sizes loaded into {len(written)} tile(s); {drawn} output tile(s) redrawn."
                + (f"\n{left} not redrawn: run Step 6 to redraw them." if left else "")
                + f"\n\nThe records as they were before are in\n{backup}\n(to undo: copy them back to "
                  f"{OUTPUT_FOLDER_NAME} and run Step 6)")
        if problem:
            messagebox.showerror(title, f"Stopped part way: a file could not be written.\n{problem}\n\n"
                                        f"{len(changed) - len(written)} tile(s) were not updated.\n\n{text}")
        else:
            messagebox.showinfo(title, text)
        return "break"

    def show_grain_errors(self, path, errors):
        """List what is wrong in a grain size file (line, depth, value, problem); can be saved as a CSV."""
        win = tk.Toplevel(self.root)
        win.title("Load grain sizes - errors in the file")
        win.transient(self.root)
        tk.Label(win, justify="left", anchor="w", font=("Arial", 11), wraplength=760,
                 text=f"{len(errors)} error(s) in {os.path.basename(path)}. Nothing was changed.\n"
                      "Correct the file and press Ctrl+Alt+G again. Approved classes (coarsest to finest):\n"
                      + ", ".join(interpreter.GRAIN_SIZES)).pack(fill=tk.X, padx=12, pady=(12, 6))
        bar = tk.Frame(win)
        bar.pack(side=tk.BOTTOM, pady=10)
        frame = tk.Frame(win)
        frame.pack(fill=tk.BOTH, expand=True, padx=12)
        head = ("Line", "Depth", "Value", "Problem")
        table = ttk.Treeview(frame, columns=head, show="headings", height=min(20, max(6, len(errors))))
        for name, width in zip(head, (60, 100, 160, 440)):
            table.heading(name, text=name, anchor="w")
            table.column(name, width=width, anchor="w", stretch=name == "Problem")
        for e in errors:
            table.insert("", tk.END, values=e)
        sb = tk.Scrollbar(frame, command=table.yview)
        table.config(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def save():
            out = filedialog.asksaveasfilename(
                parent=win, title="Save the error list", defaultextension=".csv", filetypes=[("CSV files", "*.csv")],
                initialdir=os.path.dirname(path),
                initialfile=os.path.splitext(os.path.basename(path))[0] + "_errors.csv")
            if not out:
                return
            try:
                with open(out, "w", newline="", encoding="utf-8-sig") as fh:
                    csv.writer(fh).writerows([head] + errors)
            except OSError as e:
                messagebox.showerror("Save the error list", str(e), parent=win)

        tk.Button(bar, text="Save list...", width=14, command=save).pack(side=tk.LEFT, padx=6)
        tk.Button(bar, text="Close", width=14, command=win.destroy).pack(side=tk.LEFT, padx=6)
        win.bind("<Escape>", lambda e: win.destroy())
        win.geometry(f"+{self.root.winfo_rootx() + 300}+{self.root.winfo_rooty() + 150}")
        win.grab_set()
        win.focus_force()

    def skip(self):
        if self.busy and not messagebox.askyesno("Skip", "Analysis still running. Skip this tile anyway?"):
            return
        self.write_record('skipped', None)
        self.i += self.step
        self.load_tile()


SPLASH_TITLE = "Interpret and review tiles"
SPLASH_TEXT = """
This is the main working step: Gemini interprets each tile and you check and correct it, tile by tile, down the core.

How it works
- Pick the CorePhotoTiles folder, then choose where to start. The list shows which tiles are saved, skipped or still to do, and starts at the first unsaved one, so you can stop and come back any time.
- Gemini's answer fills the panels beside the context picture. Edit any text you disagree with.
- Logging direction: from the base of the core upward (depositional order), so 'Next' is the tile ABOVE and the tile below is the continuity anchor sent to Gemini. Tiles are still numbered from the top (tile 1 = shallowest). Set LOG_UPWARD = False in 04-CoreTileInterpreter.py to log top down.
- Save and Next: saves the record (CorePhotoJSON), draws the finished log row (OutPutTiles) and moves on.
- Save: the same, but stays on this tile (no move, no Gemini call).
- Facies / E-facies (under Depositional Environment Interpretation): blank while you review; once Step 9 has a facies scheme and imported e-facies they show each tile's values. In a final inspection, change either and press Save and Next to re-assign it: it goes onto the output tile (and so the PDF and movie), and a changed facies is also saved in the Step 9 scheme as your own assignment.
- Redo Analysis: type a comment (e.g. "this is coal, not mudstone") and Gemini tries again with it. Every comment is also added to RevisionRequests.txt in the project folder (tile number, depths, comment; one per line).
- Skip: leave a tile for later. Go to Tile: jump anywhere in the list.
- Look only (no Gemini), in the tile list (at the start or from Go to Tile): opens the chosen tile without calling Gemini, so you can step through the photos first and start analysing with Redo Analysis when ready.
- Previous / Next: browse the results without saving, so tiles are not marked reviewed. They never call Gemini, so you can look through the photos freely: on a tile with no record yet, press Redo Analysis to analyse it. (Save and Next does analyse the next tile.)

Unsupervised option
"Run unsupervised" (in the tile list, or the button bar) lets Gemini interpret and save every remaining tile with no review: useful for a quick first log. Those tiles are marked "not reviewed" (blue in the list, and on the output tile), so they can be checked later. Pause at any time to return to normal review.

Run Paid / Run Free
When the free Gemini tier is overloaded or slow (often during business hours), "Run Paid" switches to your paid key (GEMINI_PAID_API_KEY in the .env file) after you confirm. The model badge turns red and the button becomes "Run Free" to switch back. Closing the program always returns to the free key.

Batch option (paid key, about half price)
For a long core, "Submit batch job (paid)" in the tile list sends every remaining tile to Gemini's batch service in one go. Answers come back within 24 hours (often much sooner); close the program meanwhile. The next time this step opens it collects them as "not reviewed" tiles, ready for you to check and redo where needed. Put the paid key in the .env file as GEMINI_PAID_API_KEY=...

Free-tier limits
If Gemini's per-minute limit is hit, the program waits and retries by itself (an orange countdown shows). If the daily limit is used up, it offers to switch to the smaller fallback model (or switches by itself, or never switches - your choice under 'Gemini models' on the Startup window; the model badge turns orange on the fallback). If your .env file also has GEMINI_PAID_API_KEY, the 'API key' choice under 'Gemini models' decides how it is used: free only (the same moment brings up a question offering the paid key, for this session only), free then paid (switches to the paid key by itself when the free quota runs out), or paid all the time. 'Run Paid' / 'Run Free' switches by hand at any time; the badge turns red on the paid key. The free allowance resets once a day; run the step again and it continues where it stopped. Saved work is never lost.

Lessons from your Redo comments can be added to the "LEARNED WATCH-OUTS" list in Background.txt, so later tiles benefit.
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    root = tk.Tk()
    root.withdraw()
    tiles_dir = core_ui.ask_folder("Select tiles folder (contains tile_manifest.csv)", "CorePhotoTiles",
                                   core_ui.TILE_FOLDER_TYPES)
    if not tiles_dir:
        root.destroy()
        return
    root.deiconify()
    root.state('zoomed')
    root.attributes('-topmost', True)
    root.attributes('-topmost', False)
    ReviewApp(root, tiles_dir)
    root.mainloop()


if __name__ == "__main__":
    main()
