#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Summary   (Workflow Step 9 - facies and whole-core summaries)
=============================================================================
Description:
    Works on all the saved tile records (CorePhotoJSON) at once.

    1. Chat files - no API call. Writes into <project>/CoreSummary/:
         <project>_tile_records.md    every tile, sorted by depth  (upload this)
         <project>_tile_records.csv   the same as a table (+ facies, if defined)
         <project>_summary_prompt.txt a ready prompt to paste with the upload
       Use them in any AI chat (Claude, Gemini, ChatGPT ...): chat allowances
       are separate from the API allowance, and you can ask follow-up
       questions interactively.

    2. Define facies (Gemini API). Gemini reads every core tile's description,
       proposes a facies scheme and assigns one facies to every tile. You
       review: edit, add or delete facies, reassign tiles by hand, write
       comments, and resend ("Resend with my facies list" keeps your list
       exactly and only re-assigns the tiles). Accept, then choose a colour
       for each facies. Saved as CoreSummary/facies_scheme.json.

    3. Facies log & proportions. A scrolling facies stripe log (large gaps
       shortened to a band) beside a bar chart and a pie chart of facies
       proportions BY THICKNESS. Choose the depth interval with the Top/Base
       boxes, the sliders, or by dragging on the log; the charts and the table
       follow. Charts (PNG) and the table (CSV) can be saved.

    4. Well logs vs core (core_welllogs.py). LAS / CSV logs as tracks beside
       the facies log and a core colour log from the photos; clip to cored
       intervals; core-to-log depth shift or tie points. The shown curves,
       averaged per tile, are added to the chat files (.csv and .md). Point
       data (plugs, grain size ...) can be added on core or log depths.

    5. Facies signatures (core_welllogs.py). Histograms, violins, crossplots and JM distances of the
       log and point values by facies, lithology, biofacies, process class,
       grain size, sand % or imported e-facies, statistics, and a training table for facies prediction.

    6. E-facies QC (core_efacies.py). Imported e-facies against the core
       facies: cross-table, expected-facies scorecard, bed-edge test and
       agreement by confidence. 7-10: facies/BI/process logs, ichnological
       diversity, Markov analysis, entropy & Lempel-Ziv.

Prerequisites:
    pip install google-genai python-dotenv pydantic matplotlib
=============================================================================
"""

import os
import re
import math
import csv
import json
import glob
import queue
import textwrap
import datetime
import threading
import tkinter as tk
from tkinter import ttk, messagebox, colorchooser, filedialog
from typing import List
from pydantic import BaseModel, Field

import core_ui
import core_welllogs
import core_export
import core_efacies
from core_loader import load
interpreter = load("CoreTileInterpreter")      # Gemini client, models, quota handling
from google.genai import types

# ==========================================
# --- SETTINGS ---
# ==========================================
SUMMARY_FOLDER_NAME = "CoreSummary"     # in the project folder
SCHEME_FILE_NAME = "facies_scheme.json"
FACIES_COUNT = "5-10"                   # how many facies to ask for (editable in the window)
MAX_LITHOLOGY_CHARS = 260               # per tile, in the facies request (keeps the request small)
MAX_ICHNOLOGY_CHARS = 120
MAX_BIOTA_CHARS = 160                  # fossils & grains (carbonates)
MAX_DIAGENESIS_CHARS = 120
GAP_TOLERANCE = 0.005                   # depth difference treated as continuous
LOG_PX_PER_UNIT = 24                    # facies log scale (pixels per ft or m); +/- in the window
GAP_BAND_PX = 34                        # a long gap is drawn as a band this tall
GAP_TO_SCALE_MAX = 2.0                  # gaps up to this many depth units are drawn to scale
TEXT = "#222222"                        # chart text colour
MUTED = "#666666"
GRID = "#e4e4e4"
UNASSIGNED_COLOUR = "#bdbdbd"
# ==========================================

UNASSIGNED = "?"


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
def load_records(json_dir):
    """All saved tile records, sorted by depth, with a short id (T001 ...)."""
    rows = []
    for path in glob.glob(os.path.join(json_dir, "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                r = json.load(f)
            top, bot = float(r["depth_top"]), float(r["depth_bottom"])
        except (OSError, ValueError, KeyError):
            continue
        fin = r.get("final") or {}
        rows.append({
            "tile_file": r.get("tile_file", os.path.basename(path)),
            "depth_top": round(top, 2), "depth_bottom": round(bot, 2), "thickness": round(bot - top, 2),
            "status": r.get("status", ""),
            "reviewed": "no" if r.get("reviewed") is False else "yes",
            "edited_by_user": "yes" if r.get("edited_by_user") else "no",
            "model": r.get("model", ""),
            "schema_version": r.get("schema_version", ""),
            "background_id": r.get("background_id", ""),
            "strip": r.get("strip_name", ""),
            "dominant_lithology": fin.get("dominant_lithology", ""),
            "sedimentary_structures": " | ".join(fin.get("sedimentary_structures") or []),
            "ainsworth_code": fin.get("ainsworth_code", ""),
            "sand_percent": "" if fin.get("sand_percent") is None else fin["sand_percent"],
            "grain_size": fin.get("grain_size") or "",
            "grain_size_finest": fin.get("grain_size_finest") or "",
            "grain_size_coarsest": fin.get("grain_size_coarsest") or "",
            "bioturbation_index": fin.get("bioturbation_index", ""),
            "biofacies": fin.get("biofacies", ""),
            "ichnogenera": " | ".join(fin.get("ichnogenera") or []),
            "lithology_structures": " | ".join(fin.get("lithology_structures", [])),
            "biota": " | ".join(fin.get("biota") or []),
            "ichnology": " | ".join(fin.get("ichnology", [])),
            "summary": fin.get("summary", ""),
            "depositional_environment": " | ".join(fin.get("depositional_environment", [])),
            "diagenesis": " | ".join(fin.get("diagenesis") or []),
            "candidate_surfaces": " | ".join(s if isinstance(s, str) else str(s)
                                             for s in fin.get("candidate_surfaces", [])),
        })
    rows.sort(key=lambda x: x["depth_top"])
    for i, r in enumerate(rows, start=1):
        r["id"] = f"T{i:03d}"
    return rows


def tile_numbers(project):
    """{tile_file: number} as in Step 5's tile list (all tiles in the manifest, shallowest first)."""
    path = os.path.join(project, "CorePhotoTiles", "tile_manifest.csv")
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        rows.sort(key=lambda r: float(r["depth_top"]))
        return {r["tile_file"]: i for i, r in enumerate(rows, start=1)}
    except (OSError, ValueError, KeyError):
        return {}


REDO_FIELDS = (("Summary", "summary"), ("Dominant lithology", "dominant_lithology"),
               ("Grain size", "grain_size"), ("Process code", "ainsworth_code"), ("BI", "bioturbation_index"),
               ("Ichnogenera", "ichnogenera"))


def write_redo_report(json_dir, project, unit):
    """Every Redo Analysis in the saved records, by tile: the comment, Gemini's answer before and after it,
    and what was finally saved. Writes CoreSummary/<project>_redo_comments.csv and .md.
    Returns (md path, csv path, number of redos, number of tiles)."""
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.basename(os.path.normpath(project))
    numbers = tile_numbers(project)

    def text(res, key):
        v = (res or {}).get(key, "")
        if isinstance(v, list):
            v = " | ".join(s if isinstance(s, str) else str(s) for s in v)
        return "" if v is None else str(v)

    items = []                                   # (top, record, [(attempt, comment, before, after)])
    for path in glob.glob(os.path.join(json_dir, "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            top = float(rec["depth_top"])
        except (OSError, ValueError, KeyError):
            continue
        hist = rec.get("redo_history") or []
        redos = [(k + 1, (h.get("comments") or "").strip(), hist[k - 1].get("result") if k else None,
                  h.get("result")) for k, h in enumerate(hist)
                 if k > 0 or (h.get("comments") or "").strip()]
        if redos:
            items.append((top, rec, redos))
    items.sort(key=lambda x: x[0])

    csv_path = os.path.join(out_dir, f"{name}_redo_comments.csv")
    head = ["tile_no", "tile_file", "depth_top", "depth_bottom", "attempt", "comment"]
    for _, key in REDO_FIELDS:
        head += [f"{key}_before", f"{key}_after", f"{key}_saved"]
    head += ["edited_by_user", "reviewed", "model", "saved_at"]
    md = [f"# Redo comments: {name}", "",
          "Every 'Redo Analysis' saved in the tile records, by depth: the reviewer's comment, Gemini's answer "
          "before and after it, and the final saved text (which includes any hand edits).", ""]
    n = 0
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(head)
        for top, rec, redos in items:
            fin = rec.get("final") or {}
            tile = rec.get("tile_file", "")
            no = numbers.get(tile, "")
            md += [f"## Tile {no}  {tile}  ({top:.2f}-{float(rec['depth_bottom']):.2f} {unit})",
                   f"Saved: {rec.get('saved_at', '?')}, reviewed={'no' if rec.get('reviewed') is False else 'yes'}, "
                   f"hand-edited={'yes' if rec.get('edited_by_user') else 'no'}, model {rec.get('model', '')}", ""]
            for att, comment, before, after in redos:
                n += 1
                row = [no, tile, f"{top:.2f}", f"{float(rec['depth_bottom']):.2f}", att, comment]
                md += [f"**Attempt {att}: comment:** {comment or '(redo without a comment)'}", ""]
                for label, key in REDO_FIELDS:
                    b, a, s = text(before, key), text(after, key), text(fin, key)
                    row += [b, a, s]
                    if b != a:
                        md += [f"- {label} before: {b or '-'}", f"- {label} after: {a or '-'}"]
                md.append("")
                w.writerow(row + ["yes" if rec.get("edited_by_user") else "no",
                                  "no" if rec.get("reviewed") is False else "yes",
                                  rec.get("model", ""), rec.get("saved_at", "")])
            md += [f"Saved summary: {text(fin, 'summary') or '-'}", ""]
    md.insert(4, f"{n} redo(s) on {len(items)} tile(s). Only redos on tiles that were then saved are kept.")
    md.insert(5, "")
    md_path = os.path.join(out_dir, f"{name}_redo_comments.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    return md_path, csv_path, n, len(items)


def background_sentence(project):
    """First real sentence of Background.txt (the logging role)."""
    try:
        with open(os.path.join(project, "Background.txt"), encoding="utf-8") as f:
            first = next((ln.strip() for ln in f if len(ln.strip()) > 40), "")
        sentence = re.split(r"(?<!e\.g)(?<!i\.e)\.\s", first)[0]      # not at "e.g." / "i.e."
        return sentence.rstrip(".") + "." if first else ""
    except OSError:
        return ""


def background_unit(project):
    """The stratigraphic unit line of Background.txt ("Stratigraphic unit: ...", "Unit: ..."), or ""
    when it is missing or still an [EDIT ...] placeholder."""
    try:
        with open(os.path.join(project, "Background.txt"), encoding="utf-8") as f:
            for ln in f:
                m = re.match(r"^[\s\-*]*(?:stratigraphic(?:\s*/\s*logging)?\s+)?unit\s*:\s*(.+)$", ln.strip(), re.I)
                if m and "[EDIT" not in m.group(1).upper():
                    return m.group(1).strip().rstrip(".") + "."
    except OSError:
        pass
    return ""


def facies_context(project):
    """Role sentence plus the stratigraphic unit (when Background.txt names one), for the Gemini facies call."""
    unit = background_unit(project)
    return background_sentence(project) + (f" Stratigraphic unit: {unit}" if unit else "")


def background_context(project):
    """Role and stratigraphic unit from Background.txt, for the chat prompt."""
    role = background_sentence(project) or "[add the logging role]"
    unit = background_unit(project) or "[add formation, age, area]"
    return f'From the logging instructions: "{role}" Stratigraphic unit: {unit}'


def gaps_of(rows):
    return [(a["depth_bottom"], b["depth_top"]) for a, b in zip(rows, rows[1:])
            if b["depth_top"] - a["depth_bottom"] > GAP_TOLERANCE]


# ---------------------------------------------------------------------------
# 1. Chat files
# ---------------------------------------------------------------------------
CHAT_PROMPT = """Attached is a tile-by-tile core description ({tile} {unit} tiles, sorted by depth in {unit}) produced by AI interpretation of core photos, with partial expert review (column/field "reviewed"). {background}
{facies_note}
1. Propose a facies scheme (6-10 facies) that fits these descriptions, with the recognition criteria for each.
2. Assign every "core" tile to one facies (a table: depth top, depth base, facies).
3. Report facies proportions BY THICKNESS (not tile count), using code to do the arithmetic. Report empty/skipped tiles and gaps separately as unrecovered/unknown.
4. Describe the vertical succession: stacking patterns, cycles or parasequences, and key surfaces, with depths.
5. Give a depositional interpretation for the cored interval as a whole.
6. Flag descriptions that look inconsistent or doubtful, and say whether your conclusions rest mainly on reviewed or unreviewed tiles.
"""

# used instead when an accepted facies scheme is in the chat files
CHAT_PROMPT_FACIES = """Attached is a tile-by-tile core description ({tile} {unit} tiles, sorted by depth in {unit}) produced by AI interpretation of core photos, with partial expert review (column/field "reviewed"). {background}
A facies scheme is already included (facies_code / facies list); use it unless you see good reason to change it, and say why.
Write a report with detailed description and interpretation of the cored interval documented.
1. Describe and interpret each facies in terms of lithic character, sedimentary structures, and common bioturbation patterns.
2. Describe the vertical succession: vertical facies changes, stacking patterns, cycles or parasequences, and key surfaces, with depths.
3. Give a depositional interpretation for the major trend patterns interval by interval.
4. Provide a high-level executive summary: what are the major patterns and how are they interpreted in terms of the history of depositional environmental change (300 words or less).
"""


# e-facies (electrofacies) from the logs, to be defined in a chat where the result can be questioned
EFACIES_PROMPT = """Attached: {csv_name} - one row per cored tile ({tile} {unit} tiles, {n_tiles} tiles, {top:.2f}-{base:.2f} {unit} core depth) with the core facies assigned in this project, the main fields of the AI core description, and well-log values averaged over each tile. {background}

About the data:
- Depths: core_top / core_base are core depths ({unit}); log_top / log_base are the matching log depths ({shift}). Gaps in the core: {gaps}.
- Core descriptions were made by AI from core-box photos; "reviewed" = yes marks tiles a geologist checked ({n_reviewed} of {n_tiles}). The facies assignments ({facies_state}) rest on these descriptions, so treat agreement with them as agreement with the core description, not with ground truth.
- Log curves (tile averages, units in brackets): {curves}.
{point_note}{qc_note}
Core facies:
{facies_list}

Task: define e-facies (electrofacies) from the logs and test them against the core. Work step by step, use code for all the numbers, and show me the e-facies and cut-offs (step 2) before going on, so I can comment.
1. Explore: how the core facies (and dominant lithology, sand %, grain size, BI) plot against the logs. Say which curves carry the separation, which are redundant, and where the logs look affected by bad hole, diagenesis (cement, siderite, pyrite) or mineralogy rather than facies.
2. Define 5-10 e-facies as a short ordered list of simple log rules (cut-offs on a few curves, applied in order, first match wins - test cementation and other overprints first because they mask the other logs). Give each a code (EF1, EF2 ...) and a short name, and say which core facies each is expected to match. Prefer rules a geologist can apply in another well over a black-box classifier; note that cut-offs chosen from these tiles must be tested elsewhere.
3. For every tile: the e-facies from the rules, and how stable that call is - rerun the rules many times (e.g. 5000) with each log varied within an assumed error and a depth mismatch of about one tile, and give the most probable e-facies, its probability, the second choice, and a confidence class (High 80 % or more, Medium 60-80 %, Low under 60 %). State the errors you assumed.
4. QC against the core, per e-facies: a cross-table of e-facies against core facies (tile counts and row %); share of the e-facies that is an expected facies; share of the expected facies it captures; enrichment over background (that share divided by the share of the expected facies in all tiles); a bed-edge test (of the off-target tiles, the share lying directly next to an expected-facies tile, against the same share for the whole core); and how often the sand / heterolithic / mud class matches the core in each confidence band.
5. Say plainly which e-facies are reliable, which are only flags (mineralogy, diagenesis, dense beds) and which intervals should be re-checked in the core.

Deliverables:
- A table of the e-facies: code, name, log rule, rule order, expected core facies, the step 4 numbers, and how to read it.
- A per-tile table with core top and base, the most probable e-facies, probability, confidence, second choice, rule-based e-facies, the log values used and the core facies.
- A file to load back into the core program, named E-Facies_LOAD.csv, with exactly four columns: Depth (core depth of the tile TOP, {unit}), E-facies (code, or NA where there are no logs), Probability (e.g. 85%), Name (the e-facies' short name, e.g. "clean sand, low Th/K"; the same name on every row of that code, empty for NA). One row per tile.
- Notes: data used, assumptions, assumed errors, rule order, and limitations.
"""

QC_CURVE = re.compile(r"^(H?CAL|CALI|DCAL|BS|BIT|H?DRA|DRHO|DPHI_?CORR|TENS|SPEED|CORE_L$)", re.I)
EFACIES_FIELDS = ("dominant_lithology", "sand_percent", "grain_size", "grain_size_finest", "grain_size_coarsest",
                  "bioturbation_index", "biofacies", "ainsworth_code", "sedimentary_structures", "ichnogenera",
                  "diagenesis")


def make_efacies_files(rows, project, unit, scheme=None):
    """CoreSummary/<project>_efacies_input.csv (one row per core tile: facies, main description fields,
    tile-averaged logs) and <project>_efacies_prompt.txt. Returns (csv path, prompt path, number of curves)."""
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.basename(os.path.normpath(project))
    accepted = bool(scheme and scheme.get("accepted"))
    fac = {f["code"]: f for f in scheme["facies"]} if accepted else {}
    asg = scheme.get("assignments", {}) if accepted else {}
    logs, log_names = core_welllogs.tile_log_values(project, rows, unit)
    keys = [n.split(" (")[0] for n in log_names]
    s = core_welllogs.load_settings(project)
    shift = core_welllogs.Shift(s)
    core = [r for r in rows if r["status"] == "core"]
    csv_path = os.path.join(out_dir, f"{name}_efacies_input.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tile_file", f"core_top_{unit}", f"core_base_{unit}", f"log_top_{unit}", f"log_base_{unit}",
                    "reviewed", "facies_code", "facies_name", *EFACIES_FIELDS, *keys])
        for r in core:
            a, b = shift.to_log([r["depth_top"], r["depth_bottom"]])
            code = asg.get(r["tile_file"], "")
            v = logs.get(r["tile_file"], {})
            w.writerow([r["tile_file"], f"{r['depth_top']:.2f}", f"{r['depth_bottom']:.2f}", f"{float(a):.3f}",
                        f"{float(b):.3f}", r["reviewed"], code, fac.get(code, {}).get("name", ""),
                        *(r.get(k, "") for k in EFACIES_FIELDS), *(v.get(k, "") for k in keys)])
    core_welllogs.add_tile_curves(s, rows)
    tile_logs = [n for n, *_ in core_welllogs.tile_log_columns(s, core, only_shown=True)]
    points = [k for k in keys if k not in tile_logs and s["curves"].get(k, {}).get("points")]
    qc = [k for k in keys if QC_CURVE.match(k)]
    gaps = gaps_of(rows)
    prompt = EFACIES_PROMPT.format(
        csv_name=os.path.basename(csv_path), tile=core_ui.default_tile_length(unit), unit=unit,
        n_tiles=len(core), top=core[0]["depth_top"] if core else 0, base=core[-1]["depth_bottom"] if core else 0,
        background=background_context(project), shift=shift.describe(unit),
        gaps=", ".join(f"{a:.2f}-{b:.2f}" for a, b in gaps) if gaps else "none",
        n_reviewed=sum(r["reviewed"] == "yes" for r in core),
        facies_state="accepted by the user in this program" if accepted else "none yet - work from the description fields",
        curves=", ".join(log_names) if log_names else "none (set up the curves in Step 9, display 4, first)",
        point_note=(f"- Point data (measured at single depths, so only tiles with a sample have a value - use for "
                    f"checking, not for the e-facies rules): {', '.join(points)}.\n" if points else "")
        + (f"- Logs of the core itself, one value per tile from its description: {', '.join(tile_logs)}. Grain size is "
           "in phi (smaller = coarser). Where \"reviewed\" = no they are AI estimates, and a \"?\" in the grain_size "
           "columns marks a size nobody has confirmed. They exist only where there is core, so say so for any "
           "e-facies rule that uses them: it cannot be applied to uncored intervals.\n" if tile_logs else ""),
        qc_note=(f"- Probably quality-control or non-formation curves - use them to flag bad hole, not to define "
                 f"e-facies: {', '.join(qc)} (CORE_L is the lightness of the core photo, not a log).\n" if qc else ""),
        facies_list="\n".join(f"- {c} {f['name']}: {f.get('criteria', '')}" for c, f in fac.items())
        if fac else "- (no facies scheme accepted yet)")
    prompt_path = os.path.join(out_dir, f"{name}_efacies_prompt.txt")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(prompt)
    return csv_path, prompt_path, len(keys)


def write_facies_csv(rows, project, scheme):
    """Copy of <project>_tile_records.csv with the facies of every tile in new
    columns: CoreSummary/<project>_tile_records_facies.csv. Returns the path."""
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.basename(os.path.normpath(project))
    path = os.path.join(out_dir, f"{name}_tile_records_facies.csv")
    info = {f["code"]: f for f in scheme.get("facies", [])}
    assign = scheme.get("assignments", {})
    manual = set(scheme.get("manual", []))
    fields = [k for k in rows[0] if k != "id"] + ["facies_code", "facies_name", "facies_colour", "assigned_by"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            d = dict(r)
            code = assign.get(r["tile_file"])
            if r["status"] != "core" or code is None:
                d.update(facies_code="", facies_name="", facies_colour="", assigned_by="")
            elif code in info:
                d.update(facies_code=code, facies_name=info[code]["name"],
                         facies_colour=info[code].get("colour", ""),
                         assigned_by="hand" if r["tile_file"] in manual else "Gemini")
            else:
                d.update(facies_code="?", facies_name="unassigned", facies_colour="", assigned_by="")
            w.writerow(d)
    return path


def make_chat_files(rows, project, unit, scheme=None):
    """Write the .md, .csv and prompt files. Returns their paths."""
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.basename(os.path.normpath(project))
    base = os.path.join(out_dir, f"{name}_tile_records")
    facies = {}
    if scheme and scheme.get("accepted"):
        names = {f["code"]: f["name"] for f in scheme["facies"]}
        facies = {t: (c, names.get(c, "")) for t, c in scheme["assignments"].items()}

    # Well-log values per tile (the curves shown in the well-log window, after the depth shift)
    try:
        logs, log_names = core_welllogs.tile_log_values(project, rows, unit)
    except Exception as e:
        print(f"  well-log values not added: {e}")
        logs, log_names = {}, []
    log_keys = [n.split(" (")[0] for n in log_names]

    # CSV
    fields = [k for k in rows[0] if k != "id"] + (["facies_code", "facies_name"] if facies else []) \
        + [f"log_{k}" for k in log_keys]
    with open(base + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            d = dict(r)
            if facies:
                d["facies_code"], d["facies_name"] = facies.get(r["tile_file"], ("", ""))
            for k in log_keys:
                d[f"log_{k}"] = logs.get(r["tile_file"], {}).get(k, "")
            w.writerow(d)

    # Markdown
    tot = lambda st: sum(r["thickness"] for r in rows if r["status"] == st)
    n_unrev = sum(r["reviewed"] == "no" for r in rows)
    gaps = gaps_of(rows)
    md = [f"# Core tile records: {name}", "",
          f"- Depth unit: {unit}",
          f"- Interval with records: {rows[0]['depth_top']:.2f} - {rows[-1]['depth_bottom']:.2f} {unit}",
          f"- Tiles: {len(rows)}  (core {tot('core'):.2f} {unit}, empty {tot('empty'):.2f} {unit}, "
          f"skipped {tot('skipped'):.2f} {unit})",
          f"- Reviewed by a geologist: {len(rows) - n_unrev} tiles; unsupervised AI only: {n_unrev} tiles",
          f"- Models: {', '.join(sorted({r['model'] for r in rows if r['model']}))}",
          f"- Gaps (no core or no record yet): {len(gaps)}"
          + ("" if not gaps else "  -  " + ", ".join(f"{a:.2f}-{b:.2f}" for a, b in gaps))]
    if facies:
        md += ["", "## Facies scheme (defined in Step 9, reviewed by the user)"]
        md += [f"- {f['code']} {f['name']}: {f['criteria']}" for f in scheme["facies"]]
    if log_names:
        md += ["", "## Well logs",
               f"- Curves (averaged over each tile, core depths matched to log depths; point data only in tiles "
               f"with a measurement): {', '.join(log_names)}"]
    md += ["", "Each tile: depth top-base, thickness, status, reviewed"
           + (", facies" if facies else "") + ", then the saved description.", ""]
    prev_bot = None
    for r in rows:
        if prev_bot is not None and r["depth_top"] - prev_bot > GAP_TOLERANCE:
            md += [f"--- GAP {prev_bot:.2f} - {r['depth_top']:.2f} {unit} "
                   f"({r['depth_top'] - prev_bot:.2f} {unit}) ---", ""]
        prev_bot = r["depth_bottom"]
        fc = f"  facies={facies[r['tile_file']][0]}" if r["tile_file"] in facies else ""
        md.append(f"## {r['depth_top']:.2f}-{r['depth_bottom']:.2f} {unit}  ({r['thickness']:.2f})  "
                  f"{r['status']}  reviewed={r['reviewed']}{fc}")
        if r["status"] == "core":
            for label, key in (("Dominant lithology", "dominant_lithology"),
                               ("Structures", "sedimentary_structures"),
                               ("Grain size", "grain_size"), ("Finest grain size", "grain_size_finest"),
                               ("Coarsest grain size", "grain_size_coarsest"),
                               ("Process code", "ainsworth_code"), ("Sand %", "sand_percent"),
                               ("BI", "bioturbation_index"), ("Biofacies", "biofacies"),
                               ("Ichnogenera", "ichnogenera"), ("Lithology", "lithology_structures"),
                               ("Fossils & grains", "biota"), ("Ichnology", "ichnology"),
                               ("Summary", "summary"), ("Environment", "depositional_environment"),
                               ("Diagenesis", "diagenesis"), ("Surfaces", "candidate_surfaces")):
                if r[key] not in ("", None):          # sand 0 % is a real value
                    md.append(f"- {label}: {r[key]}")
            lv = logs.get(r["tile_file"])
            if lv:
                md.append("- Logs: " + ", ".join(f"{k} {lv[k]:g}" for k in log_keys if k in lv))
        md.append("")
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))

    prompt_path = os.path.join(out_dir, f"{name}_summary_prompt.txt")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write((CHAT_PROMPT_FACIES if facies else CHAT_PROMPT).format(
            tile=core_ui.default_tile_length(unit), unit=unit,
            background=background_context(project), facies_note=""))
    return base + ".md", base + ".csv", prompt_path


# ---------------------------------------------------------------------------
# 2. Facies from Gemini
# ---------------------------------------------------------------------------
class FaciesDef(BaseModel):
    code: str = Field(description='Short code: "F1", "F2", ... in a sensible order (e.g. coarsest or most '
                                  'marine first, or by abundance)')
    name: str = Field(description="Short descriptive facies name, e.g. 'Bioturbated muddy siltstone', "
                                  "'Skeletal packstone', 'Nodular anhydrite'")
    criteria: str = Field(description="Recognition criteria drawn from the tile descriptions")
    environment: str = Field(description="Typical depositional process / environment")


class TileFacies(BaseModel):
    id: str = Field(description='Tile id from the list, e.g. "T001"')
    code: str = Field(description="Facies code assigned to this tile")


class FaciesAnswer(BaseModel):
    facies: List[FaciesDef]
    assignments: List[TileFacies] = Field(description="One entry for EVERY tile id in the list")
    notes: str = Field(description="Short notes: doubtful assignments, facies that were hard to separate")


def tile_lines(rows):
    out = []
    for r in rows:
        if r["status"] != "core":
            continue
        line = (f"{r['id']} | {r['depth_top']:.2f}-{r['depth_bottom']:.2f} | {r['bioturbation_index']} | "
                f"Summary: {r['summary']} | Lithology: {r['lithology_structures'][:MAX_LITHOLOGY_CHARS]}")
        if r.get("ainsworth_code") and r["ainsworth_code"].strip().lower() not in ("n/a", "na"):
            line += f" | Process code: {r['ainsworth_code']}"
        if r.get("grain_size"):
            line += (f" | Grain size: {r['grain_size']} ({r.get('grain_size_finest') or '?'}-"
                     f"{r.get('grain_size_coarsest') or '?'})")
        if r.get("sand_percent") not in ("", None):
            line += f" | Sand: {r['sand_percent']}%"
        if r.get("biota"):
            line += f" | Fossils & grains: {r['biota'][:MAX_BIOTA_CHARS]}"
        line += f" | Ichnology: {r['ichnology'][:MAX_ICHNOLOGY_CHARS]}"
        if r.get("diagenesis"):
            line += f" | Diagenesis: {r['diagenesis'][:MAX_DIAGENESIS_CHARS]}"
        out.append(line)
    return out


def facies_request(rows, unit, background, count, facies=None, comments="", revise=False):
    """(system instruction, user text) for the facies call.
    facies + revise=False: keep that scheme exactly, only assign tiles.
    facies + revise=True: change that scheme as the comments ask, then assign tiles."""
    # The kind of sedimentologist (clastic / carbonate / evaporite) comes from Background.txt
    system = ("You are a sedimentologist grouping core descriptions into lithofacies for a core log. "
              + (f"Context: {background} " if background else "")
              + "Facies should be practical to recognise in core photos and useful for proportions and "
                "stacking-pattern analysis.")
    parts = [f"Below are {len(tile_lines(rows))} core tiles (depths in {unit}), one per line: "
             "id | depth top-base | bioturbation index | description."]
    if facies and revise:
        parts += ["", "CURRENT FACIES SCHEME - REVISE IT AS THE GEOLOGIST'S COMMENTS ASK: you may split, merge, "
                      "add, remove or rename facies and edit their criteria where the comments ask for it. Keep "
                      "every facies the comments do not touch unchanged, with the same code, name and criteria. "
                      "When a facies is split, one part keeps the old code; new facies get new codes that "
                      "continue the numbering (never reuse a removed code). In 'notes', list each change you "
                      "made. Then assign every tile to the best-fitting facies of the revised scheme:",
                  json.dumps([{k: f[k] for k in ("code", "name", "criteria")} for f in facies], indent=1)]
    elif facies:
        parts += ["", "USE EXACTLY THIS FACIES SCHEME (same codes and names; do not add, remove or rename "
                      "facies). Assign every tile to the best-fitting facies:",
                  json.dumps([{k: f[k] for k in ("code", "name", "criteria")} for f in facies], indent=1)]
    else:
        parts += ["", f"Define a facies scheme of {count} facies that covers these tiles, then assign every "
                      "tile to one facies."]
    if comments.strip():
        parts += ["", "GEOLOGIST'S COMMENTS (follow these):", comments.strip()]
    parts += ["", "Return the JSON described by the schema, with an assignment for EVERY tile id.", "",
              "TILES:"] + tile_lines(rows)
    return system, "\n".join(parts)


def ask_gemini_facies(client, model, rows, unit, background, count, facies=None, comments="", on_wait=None,
                      revise=False):
    system, text = facies_request(rows, unit, background, count, facies, comments, revise)
    config = types.GenerateContentConfig(system_instruction=system, temperature=0.2,
                                         response_mime_type="application/json",
                                         response_schema=FaciesAnswer)
    resp = interpreter.call_with_retries(client, model, [text], config, on_wait)
    ans = resp.parsed.model_dump() if resp.parsed else json.loads(resp.text)
    return ans


# ---------------------------------------------------------------------------
# Facies scheme file + default colours
# ---------------------------------------------------------------------------
def scheme_path(project):
    return os.path.join(project, SUMMARY_FOLDER_NAME, SCHEME_FILE_NAME)


def load_scheme(project):
    try:
        with open(scheme_path(project), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_scheme(project, scheme):
    os.makedirs(os.path.join(project, SUMMARY_FOLDER_NAME), exist_ok=True)
    with open(scheme_path(project), "w", encoding="utf-8") as f:
        json.dump(scheme, f, indent=1, ensure_ascii=False)


# Conventional lithology colours, by keyword in the facies name (first match wins)
KEYWORD_COLOURS = [
    # carbonates and evaporites first, so 'lime mudstone' is not shale grey and
    # 'medium-crystalline dolomite' is not coarse sand
    (("anhydrit", "gypsum", "gypsif", "selenite"), "#9b7fd1"),
    (("halite", "rock salt", "potash", "sylvite", "carnallite"), "#f2b8d8"),
    (("dolomit", "dolostone"), "#d36fb0"),
    (("stromatolit", "thrombolit", "microbial", "microbialite", "algal lamin"), "#3d9a9a"),
    (("boundstone", "framestone", "bafflestone", "bindstone", "reef"), "#1f5fa8"),
    (("rudstone", "floatstone"), "#3f7fc4"),
    (("grainstone", "oolit", "ooid", "oolite"), "#8fd0f5"),
    (("packstone",), "#5b9bd5"),
    (("wackestone",), "#9cbde0"),
    (("lime mud", "lime-mud", "micrit", "chalk", "carbonate mudstone"), "#c3d5ea"),
    (("marl",), "#a9b9c9"),
    (("chert",), "#6e6259"),
    (("carbonaceous", "coaly", "organic-rich"), "#4a4a4a"),
    (("coal",), "#141414"),
    (("conglomerat", "pebbl", "gravel"), "#d9822b"),
    (("paleosol", "rooted", "root"), "#a0522d"),
    (("heterolith", "interbed", "interlamin", "wavy", "lenticular", "flaser"), "#c9b458"),
    (("bioturbated sand", "burrowed sand"), "#9fcf63"),
    (("bioturbat", "burrowed"), "#7da35a"),
    (("siltstone", "silty"), "#a3b5a0"),
    (("mudstone", "shale", "claystone", "mud"), "#7f8c99"),
    (("coarse", "medium", "cross-bed", "cross bed", "trough", "channel"), "#f0b429"),
    (("sandstone", "sand"), "#f6dc6e"),
    (("limestone", "carbonate", "shell", "coquina"), "#6fa8dc"),
]
SPARE_COLOURS = ["#e377c2", "#17becf", "#bcbd22", "#9467bd", "#8c564b", "#d62728", "#1f77b4", "#2ca02c"]


def default_colours(facies):
    used, out = set(), {}
    spares = iter(SPARE_COLOURS)
    for f in facies:
        name = f["name"].lower()
        c = next((col for keys, col in KEYWORD_COLOURS if any(k in name for k in keys)), None)
        if c is None or c in used:
            c = next((s for s in spares if s not in used), "#999999")
        used.add(c)
        out[f["code"]] = c
    return out


def text_on(hex_colour):
    """Black or white text, whichever reads better on this fill."""
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#000000" if lum > 0.45 else "#ffffff"


# ---------------------------------------------------------------------------
# Small edit dialog for one facies
# ---------------------------------------------------------------------------
def edit_facies_dialog(parent, f, existing_codes):
    """Returns the edited facies dict, or None."""
    win = tk.Toplevel(parent)
    win.title("Facies")
    win.transient(parent)
    win.grab_set()
    v = {k: tk.StringVar(value=f.get(k, "")) for k in ("code", "name")}
    tk.Label(win, text="Code").grid(row=0, column=0, sticky="w", padx=8, pady=3)
    tk.Entry(win, textvariable=v["code"], width=10).grid(row=0, column=1, sticky="w")
    tk.Label(win, text="Name").grid(row=1, column=0, sticky="w", padx=8, pady=3)
    tk.Entry(win, textvariable=v["name"], width=60).grid(row=1, column=1, sticky="w")
    boxes = {}
    for i, k in enumerate(("criteria", "environment"), start=2):
        tk.Label(win, text=k.capitalize()).grid(row=i, column=0, sticky="nw", padx=8, pady=3)
        t = tk.Text(win, width=60, height=5 if k == "criteria" else 3, wrap="word")
        t.insert("1.0", f.get(k, ""))
        t.grid(row=i, column=1, sticky="w", pady=3, padx=(0, 8))
        boxes[k] = t
    out = {"f": None}

    def ok():
        code = v["code"].get().strip()
        if not code or not v["name"].get().strip():
            messagebox.showwarning("Facies", "Enter a code and a name.", parent=win)
            return
        if code in existing_codes:
            messagebox.showwarning("Facies", f"Code {code} is already used.", parent=win)
            return
        out["f"] = {"code": code, "name": v["name"].get().strip(),
                    "criteria": boxes["criteria"].get("1.0", "end").strip(),
                    "environment": boxes["environment"].get("1.0", "end").strip()}
        win.destroy()
    bf = tk.Frame(win)
    bf.grid(row=4, column=0, columnspan=2, pady=8)
    tk.Button(bf, text="OK", width=12, command=ok).pack(side=tk.LEFT, padx=4)
    tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
    parent.wait_window(win)
    return out["f"]


# ---------------------------------------------------------------------------
# 2b. Facies review window
# ---------------------------------------------------------------------------
class FaciesReviewWindow:
    def __init__(self, app):
        self.app = app
        self.rows = app.rows
        self.core = [r for r in self.rows if r["status"] == "core"]
        self.by_id = {r["id"]: r for r in self.rows}
        sch = app.scheme or {}
        self.facies = [dict(f) for f in sch.get("facies", [])]
        self.assign = dict(sch.get("assignments", {}))        # tile_file -> code
        self.notes = sch.get("notes", "")
        self.manual = set(sch.get("manual", []))               # tiles assigned by hand (kept on resend)
        self.history = list(sch.get("history", []))
        self.model = interpreter.MODEL_NAME
        self.results = queue.Queue()
        self.busy = False
        self.wait_left = None

        win = self.win = tk.Toplevel(app.root)
        win.title("Define facies - review Gemini's scheme and tile list")
        win.geometry(f"{min(1500, win.winfo_screenwidth() - 40)}x{min(900, win.winfo_screenheight() - 80)}+10+10")

        top = tk.Frame(win)
        top.pack(fill=tk.X, padx=10, pady=(8, 0))
        self.badge = tk.Label(top, font=("Arial", 11, "bold"), padx=10, pady=3, bd=1, relief="solid")
        self.badge.pack(side=tk.RIGHT)
        self.status = tk.Label(top, text="", font=("Arial", 11), anchor="w", justify="left")
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.show_model()

        panes = tk.PanedWindow(win, orient=tk.HORIZONTAL, sashwidth=6)
        panes.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        # --- facies list ---
        lf = tk.LabelFrame(panes, text=" Facies scheme (double-click to edit) ")
        self.ftree = ttk.Treeview(lf, columns=("code", "name", "tiles", "criteria"), show="headings", height=14)
        for c, w in (("code", 50), ("name", 230), ("tiles", 50), ("criteria", 420)):
            self.ftree.heading(c, text=c.capitalize())
            self.ftree.column(c, width=w, anchor="w", stretch=(c == "criteria"))
        self.ftree.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.ftree.bind("<Double-Button-1>", lambda e: self.edit_facies())
        fb = tk.Frame(lf)
        fb.pack(fill=tk.X, padx=4, pady=(0, 4))
        for text, cmd in (("Add facies", self.add_facies), ("Edit", self.edit_facies),
                          ("Delete", self.delete_facies), ("Reorder / renumber...", self.reorder_facies)):
            tk.Button(fb, text=text, command=cmd, width=12 if len(text) < 12 else 20).pack(side=tk.LEFT,
                                                                                         padx=(0, 6))
        self.notes_label = tk.Label(lf, text="", justify="left", anchor="w", fg=MUTED, wraplength=700)
        self.notes_label.pack(fill=tk.X, padx=4, pady=(0, 4))
        panes.add(lf, minsize=450)

        # --- tile list ---
        tf = tk.LabelFrame(panes, text=" Tiles (select one or more, then assign a facies) ")
        frame = tk.Frame(tf)
        frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.ttree = ttk.Treeview(frame, columns=("depth", "facies", "summary"), show="headings")
        for c, w in (("depth", 120), ("facies", 230), ("summary", 520)):
            self.ttree.heading(c, text=c.capitalize())
            self.ttree.column(c, width=w, anchor="w", stretch=(c == "summary"))
        sb = tk.Scrollbar(frame, command=self.ttree.yview)
        self.ttree.config(yscrollcommand=sb.set)
        self.ttree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        ab = tk.Frame(tf)
        ab.pack(fill=tk.X, padx=4, pady=(0, 4))
        tk.Label(ab, text="Facies:").pack(side=tk.LEFT)
        self.assign_cb = ttk.Combobox(ab, width=40, state="readonly")
        self.assign_cb.pack(side=tk.LEFT, padx=4)
        tk.Button(ab, text="Assign to selected tiles", command=self.assign_selected).pack(side=tk.LEFT, padx=4)
        panes.add(tf, minsize=450)

        # --- comments + actions ---
        bottom = tk.Frame(win)
        bottom.pack(fill=tk.X, padx=10, pady=(0, 10))
        tk.Label(bottom, text="Comments for Gemini (e.g. 'split F3 into rooted and unrooted mudstone', "
                              "'thin coals belong with F1')", font=("Arial", 10, "bold"), anchor="w"
                 ).pack(fill=tk.X)
        self.comments = tk.Text(bottom, height=3, wrap="word", font=("Arial", 10), bd=1, relief="solid")
        self.comments.pack(fill=tk.X, pady=(0, 6))
        row = tk.Frame(bottom)
        row.pack(fill=tk.X)
        tk.Label(row, text="Number of facies (new scheme):").pack(side=tk.LEFT)
        self.count = tk.StringVar(value=FACIES_COUNT)
        tk.Entry(row, textvariable=self.count, width=8).pack(side=tk.LEFT, padx=(4, 16))
        self.new_btn = tk.Button(row, text="Ask Gemini for a new scheme", command=lambda: self.ask("new"))
        self.revise_btn = tk.Button(row, text="Revise my scheme", command=lambda: self.ask("revise"))
        self.resend_btn = tk.Button(row, text="Resend with my facies list", command=lambda: self.ask("keep"))
        self.accept_btn = tk.Button(row, text="Accept and choose colours", font=("Arial", 10, "bold"),
                                    bg="#f5ef00", command=self.accept)
        for b in (self.new_btn, self.revise_btn, self.resend_btn, self.accept_btn):
            b.pack(side=tk.LEFT, padx=4)
        tk.Label(bottom, fg=MUTED, anchor="w", justify="left", text=(
            "New scheme: starts from scratch (your list is not sent).   Revise my scheme: sends your list + "
            "comments; Gemini may split, merge, add or rename facies as you ask, then re-assigns the tiles.   "
            "Resend with my facies list: keeps your list exactly, only re-assigns the tiles.")
                 ).pack(fill=tk.X, pady=(4, 0))
        tk.Button(row, text="Close", command=self.close).pack(side=tk.RIGHT)
        win.protocol("WM_DELETE_WINDOW", self.close)

        self.refresh()
        self.poll()
        missing = [r for r in self.core if r["tile_file"] not in self.assign]
        if not self.facies:
            self.set_status("No facies yet - press 'Ask Gemini for a new scheme'.")
        elif missing:
            self.set_status(f"{len(missing)} core tile(s) have no facies yet (new records since the last run). "
                            "'Resend with my facies list' assigns them.")
        else:
            self.set_status("Scheme loaded. Edit, resend, or accept.")

    # ----- display -----
    def show_model(self):
        fb = interpreter.is_fallback(self.model)
        if getattr(self.app, "paid", False):
            self.badge.config(text=f"PAID KEY: {self.model}  (billed)", bg="#ff8080")
        else:
            self.badge.config(text=(f"FALLBACK MODEL: {self.model}" if fb else f"Model: {self.model}"),
                              bg="#ffb347" if fb else "#c8f0c8")

    def set_status(self, text, colour="black"):
        self.status.config(text=text, fg=colour)

    def name_of(self, code):
        return next((f"{f['code']}  {f['name']}" for f in self.facies if f["code"] == code),
                    "?  (unassigned)" if code in (None, UNASSIGNED) else f"{code}  (deleted facies)")

    def refresh(self):
        counts = {}
        for r in self.core:
            c = self.assign.get(r["tile_file"], UNASSIGNED)
            counts[c] = counts.get(c, 0) + 1
        self.ftree.delete(*self.ftree.get_children())
        for f in self.facies:
            self.ftree.insert("", tk.END, iid=f["code"],
                              values=(f["code"], f["name"], counts.get(f["code"], 0), f["criteria"]))
        sel = set(self.ttree.selection())
        self.ttree.delete(*self.ttree.get_children())
        for r in self.core:
            code = self.assign.get(r["tile_file"], UNASSIGNED)
            self.ttree.insert("", tk.END, iid=r["id"], values=(
                f"{r['depth_top']:.2f}-{r['depth_bottom']:.2f}",
                self.name_of(code) + ("   (by hand)" if r["tile_file"] in self.manual else ""), r["summary"][:160]))
        for iid in sel:
            if self.ttree.exists(iid):
                self.ttree.selection_add(iid)
        self.assign_cb["values"] = [f"{f['code']}  {f['name']}" for f in self.facies]
        unassigned = sum(1 for r in self.core if self.assign.get(r["tile_file"], UNASSIGNED)
                         not in {f["code"] for f in self.facies})
        self.notes_label.config(text=(f"Gemini's notes: {self.notes}\n" if self.notes else "")
                                + (f"{unassigned} core tile(s) without a valid facies." if unassigned else
                                   f"All {len(self.core)} core tiles have a facies."))
        state = "disabled" if self.busy else "normal"
        self.new_btn.config(state=state)
        self.resend_btn.config(state=state if self.facies else "disabled")
        self.revise_btn.config(state=state if self.facies else "disabled")
        self.accept_btn.config(state=state if self.facies else "disabled")

    def save_draft(self):
        scheme = {"facies": self.facies, "assignments": self.assign, "notes": self.notes,
                  "manual": sorted(self.manual),
                  "history": self.history, "accepted": False,
                  "saved_at": datetime.datetime.now().isoformat(timespec="seconds")}
        old = self.app.scheme or {}
        colours = {f["code"]: f.get("colour") for f in old.get("facies", [])}
        for f in self.facies:
            if colours.get(f["code"]) and not f.get("colour"):
                f["colour"] = colours[f["code"]]
        save_scheme(self.app.project, scheme)
        self.app.scheme = scheme

    # ----- editing -----
    def add_facies(self):
        f = edit_facies_dialog(self.win, {"code": f"F{len(self.facies) + 1}"}, {x["code"] for x in self.facies})
        if f:
            self.facies.append(f)
            self.save_draft()
            self.refresh()

    def edit_facies(self):
        sel = self.ftree.selection()
        if not sel:
            return
        old = next(f for f in self.facies if f["code"] == sel[0])
        f = edit_facies_dialog(self.win, old, {x["code"] for x in self.facies} - {old["code"]})
        if f:
            if f["code"] != old["code"]:                  # renamed code: move its tiles too
                for t, c in self.assign.items():
                    if c == old["code"]:
                        self.assign[t] = f["code"]
            f["colour"] = old.get("colour")
            self.facies[self.facies.index(old)] = f
            self.save_draft()
            self.refresh()

    def delete_facies(self):
        sel = self.ftree.selection()
        if not sel:
            return
        code = sel[0]
        n = sum(1 for c in self.assign.values() if c == code)
        if not messagebox.askyesno("Delete facies", f"Delete {code}? Its {n} tile(s) become unassigned "
                                   "until you assign them or resend to Gemini.", parent=self.win):
            return
        self.facies = [f for f in self.facies if f["code"] != code]
        for t, c in list(self.assign.items()):
            if c == code:
                self.assign[t] = UNASSIGNED
        self.save_draft()
        self.refresh()

    def reorder_facies(self):
        """Pop-up: type a position for each facies; the list is sorted by it and (optionally) the codes are
        renumbered F1, F2 ... in that order. Tiles, colours and hand assignments move with their facies."""
        if self.busy or not self.facies:
            return
        counts = {}
        for c in self.assign.values():
            counts[c] = counts.get(c, 0) + 1
        win = tk.Toplevel(self.win)
        win.title("Reorder / renumber facies")
        win.transient(self.win)
        win.grab_set()
        tk.Label(win, justify="left", wraplength=560, text=(
            "Type each facies' new position (1 = first). Each number only once; gaps are fine (only the "
            "order counts). Tiles, colours and hand assignments move with their facies - no Gemini call.")
                 ).pack(anchor="w", padx=12, pady=(10, 6))
        grid = tk.Frame(win)
        grid.pack(padx=12, fill=tk.X)
        for c, h in enumerate(("New position", "Code", "Name", "Tiles")):
            tk.Label(grid, text=h, font=("Arial", 9, "bold")).grid(row=0, column=c, sticky="w", padx=4)

        def num(code):
            m = re.search(r"(\d+)$", code)
            return int(m.group(1)) if m else None
        start = [num(f["code"]) for f in self.facies]
        if None in start or len(set(start)) < len(start):          # odd codes: number them as listed
            start = list(range(1, len(self.facies) + 1))
        vars_, entries = [], []
        for i, (f, n) in enumerate(zip(self.facies, start), start=1):
            v = tk.StringVar(value=str(n))
            e = tk.Entry(grid, textvariable=v, width=6, justify="center")
            e.grid(row=i, column=0, padx=4, pady=1)
            tk.Label(grid, text=f["code"]).grid(row=i, column=1, sticky="w", padx=4)
            tk.Label(grid, text=f["name"][:60], anchor="w").grid(row=i, column=2, sticky="w", padx=4)
            tk.Label(grid, text=counts.get(f["code"], 0)).grid(row=i, column=3, sticky="e", padx=4)
            vars_.append(v)
            entries.append(e)
        renum = tk.BooleanVar(value=True)
        tk.Checkbutton(win, variable=renum, text="Renumber the codes to match the new order (F1, F2, F3 ...)"
                       ).pack(anchor="w", padx=12, pady=(8, 0))
        msg = tk.Label(win, text="", fg="#a00000", anchor="w")
        msg.pack(fill=tk.X, padx=12)

        def positions():
            vals, bad = [], set()
            for i, v in enumerate(vars_):
                try:
                    vals.append(int(v.get().strip()))
                except ValueError:
                    vals.append(None)
                    bad.add(i)
            for i, x in enumerate(vals):
                if x is not None and vals.count(x) > 1:
                    bad.add(i)
            for i, e in enumerate(entries):
                e.config(bg="#ffc8c8" if i in bad else "white")
            msg.config(text="Red: not a whole number, or used twice." if bad else "")
            ok_btn.config(state="disabled" if bad else "normal")
            return None if bad else vals

        def ok():
            vals = positions()
            if vals is None:
                return
            order = [f for _, f in sorted(zip(vals, self.facies), key=lambda x: x[0])]
            mapping = {f["code"]: f["code"] for f in order}
            if renum.get():
                m = re.match(r"^([A-Za-z]*)\d+$", order[0]["code"])
                prefix = m.group(1) if m and m.group(1) else "F"
                mapping = {f["code"]: f"{prefix}{k}" for k, f in enumerate(order, start=1)}
            new = []
            for f in order:
                g = dict(f)
                g["code"] = mapping[f["code"]]
                new.append(g)
            self.facies = new
            self.assign = {t: mapping.get(c, c) for t, c in self.assign.items()}
            changed = sum(1 for a, b in mapping.items() if a != b)
            self.history.append({"reordered": {a: b for a, b in mapping.items()},
                                 "time": datetime.datetime.now().isoformat(timespec="seconds")})
            self.app.scheme = dict(self.app.scheme or {}, facies=new)   # colours follow the facies, not the code
            self.save_draft()
            self.refresh()
            self.set_status(f"Facies reordered" + (f", {changed} code(s) renumbered" if changed else "")
                            + ". Accept again to save it as the final scheme.", "darkgreen")
            win.destroy()

        bf = tk.Frame(win)
        bf.pack(pady=10)
        ok_btn = tk.Button(bf, text="OK", width=10, command=ok)
        ok_btn.pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=10, command=win.destroy).pack(side=tk.LEFT, padx=4)
        for v in vars_:
            v.trace_add("write", lambda *_: positions())

    def assign_selected(self):
        if not self.assign_cb.get():
            return
        code = self.assign_cb.get().split()[0]
        for iid in self.ttree.selection():
            self.assign[self.by_id[iid]["tile_file"]] = code
            self.manual.add(self.by_id[iid]["tile_file"])
        self.save_draft()
        self.refresh()

    # ----- Gemini -----
    def ask(self, mode):
        """mode: 'new' (scheme from scratch), 'revise' (change my scheme as the comments ask),
        'keep' (my scheme exactly; only assign tiles)."""
        if self.busy:
            return
        comments = self.comments.get("1.0", "end").strip()
        if mode == "new" and self.facies and not messagebox.askyesno(
                "New scheme", "Replace the current facies list with a new one from Gemini?", parent=self.win):
            return
        if mode == "revise" and not comments:
            messagebox.showinfo("Revise my scheme", "Write in the comments box what to change first, e.g.\n"
                                "'Split F7 into brackish lagoon mudstone and sparsely burrowed offshore marine "
                                "mudstone'.", parent=self.win)
            return
        facies = [dict(f) for f in self.facies] if mode != "new" else None
        model, count = self.model, self.count.get().strip() or FACIES_COUNT
        self.busy = True
        self.refresh()
        what = {"keep": "tile assignments with your list", "revise": "a revised scheme",
                "new": "a facies scheme"}[mode]
        self.set_status(f"Asking {model} for {what} "
                        f"({len(self.core)} tiles) - this can take a minute ...", "blue")
        self.wait_left = None

        def on_wait(s):
            self.wait_left = s

        def work():
            try:
                ans = ask_gemini_facies(self.app.client(), model, self.rows, self.app.unit,
                                        facies_context(self.app.project), count, facies, comments, on_wait,
                                        revise=(mode == "revise"))
                self.results.put((mode, comments, model, ans, None))
            except Exception as e:
                self.results.put((mode, comments, model, None, e))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        if not self.win.winfo_exists():
            return
        self.win.after(250, self.poll)
        if self.busy and self.wait_left:
            self.set_status(f"Per-minute limit - retrying in {self.wait_left} s ...", "darkorange")
        try:
            mode, comments, model, ans, err = self.results.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        if err:
            self.refresh()
            self.handle_error(err, mode)
            return
        keep_list = mode == "keep"
        if mode == "new":
            self.facies = [dict(f) for f in ans["facies"]]
            self.manual = set()                                # new codes: hand assignments no longer apply
        elif mode == "revise":
            old = {f["code"]: f for f in self.facies}
            self.facies = [dict(f) for f in ans["facies"]]
            for f in self.facies:                              # unchanged codes keep their colour
                if f["code"] in old and old[f["code"]].get("colour"):
                    f["colour"] = old[f["code"]]["colour"]
            # hand assignments stay only where that facies is still there with the same name
            same = {f["code"] for f in self.facies if f["code"] in old and f["name"] == old[f["code"]]["name"]}
            self.manual = {t for t in self.manual if self.assign.get(t) in same}
        codes = {f["code"] for f in self.facies}
        new = {}
        for a in ans["assignments"]:
            r = self.by_id.get(a["id"].strip())
            if r and r["status"] == "core":
                new[r["tile_file"]] = a["code"].strip() if a["code"].strip() in codes else UNASSIGNED
        missing = [r for r in self.core if r["tile_file"] not in new]
        for r in missing:
            new[r["tile_file"]] = UNASSIGNED
        for t in self.manual:                                  # your own assignments win
            if self.assign.get(t) in codes:
                new[t] = self.assign[t]
        missing = [r for r in missing if r["tile_file"] not in self.manual]
        self.assign = new
        self.notes = ans.get("notes", "")
        self.history.append({"model": model, "comments": comments, "kept_list": keep_list, "mode": mode,
                             "time": datetime.datetime.now().isoformat(timespec="seconds")})
        self.save_draft()
        self.refresh()
        msg = f"{model}: {len(self.facies)} facies, {len(self.core) - len(missing)} tiles assigned"
        if mode != "new" and self.manual:
            msg += f" ({len(self.manual)} of them kept as you assigned them by hand)"
        if missing:
            msg += f", {len(missing)} tiles NOT assigned (resend, or assign by hand)"
        self.set_status(msg + ".", "darkorange" if missing else "darkgreen")

    def handle_error(self, err, keep_list):          # keep_list: the mode to retry with
        Q = interpreter.QuotaExhausted
        if isinstance(err, Q) and not self.app.paid and interpreter.has_paid_key():
            limit = "daily free quota" if err.daily else "free per-minute limit (this request is large)"
            if interpreter.auto_paid_on_quota() or messagebox.askyesno(
                        "Free quota refused the call", f"The {limit} for {self.model} refused this call.\n\n"
                        "Use your PAID key for Step 9's Gemini calls until you close it? (Billed to your "
                        "Google account. No = other choices.)", parent=self.win):
                try:
                    self.app.use_paid()
                except Exception as e:
                    self.set_status(f"Paid key not usable: {e}", "red")
                    return
                self.model = interpreter.MODEL_NAME
                self.show_model()
                self.ask(keep_list)
                return
        if isinstance(err, Q) and err.daily:
            fb = interpreter.FALLBACK_MODEL
            policy = interpreter.ON_DAILY_QUOTA
            if fb and self.model != fb and policy != "stop" and (policy == "switch" or messagebox.askyesno(
                    "Daily quota used up", f"The daily free quota for {self.model} is used up.\n\n"
                    f"Use the fallback model {fb}? (It usually gives poorer results.)", parent=self.win)):
                self.model = fb
                self.show_model()
                self.ask(keep_list)
                return
            self.set_status(f"Daily quota used up for {self.model} - try again tomorrow, or use the chat files.",
                            "red")
            return
        what = ("Per-minute limit still hit after several waits - try again in a minute."
                if isinstance(err, Q) else interpreter_explain(err))
        self.set_status(what, "red")
        messagebox.showerror("Gemini", what + "\n\nDetails:\n" + str(err)[:600], parent=self.win)

    def accept(self):
        if self.busy:
            return
        unassigned = sum(1 for r in self.core if self.assign.get(r["tile_file"], UNASSIGNED)
                         not in {f["code"] for f in self.facies})
        if unassigned and not messagebox.askyesno(
                "Accept", f"{unassigned} core tile(s) have no valid facies; they will show as 'unassigned'. "
                          "Accept anyway?", parent=self.win):
            return
        if colour_dialog(self.win, self.facies):
            self.save_draft()
            self.app.scheme["accepted"] = True
            save_scheme(self.app.project, self.app.scheme)
            write_facies_csv(self.app.rows, self.app.project, self.app.scheme)
            self.win.destroy()
            self.app.refresh()
            self.app.open_log()

    def close(self):
        if self.busy and not messagebox.askyesno("Close", "Gemini is still working. Close anyway?",
                                                 parent=self.win):
            return
        self.win.destroy()
        self.app.refresh()


def interpreter_explain(err):
    return interpreter.explain_error(err)


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------
def colour_dialog(parent, facies):
    """Choose an RGB colour for each facies (fills f['colour']). Returns True on OK."""
    defaults = default_colours(facies)
    for f in facies:
        f.setdefault("colour", None)
        if not f["colour"]:
            f["colour"] = defaults[f["code"]]
    win = tk.Toplevel(parent)
    win.title("Facies colours")
    win.transient(parent)
    win.grab_set()
    tk.Label(win, text="Click a colour to change it. Defaults follow common lithology colours.",
             fg=MUTED).grid(row=0, column=0, columnspan=4, sticky="w", padx=10, pady=(10, 6))
    swatches = {}

    def rgb_text(c):
        h = c.lstrip("#")
        return "RGB " + ", ".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))

    def pick(f):
        res = colorchooser.askcolor(color=f["colour"], title=f"Colour for {f['code']} {f['name']}", parent=win)
        if res and res[1]:
            f["colour"] = res[1]
            sw, lab = swatches[f["code"]]
            sw.config(bg=f["colour"], text=f["code"], fg=text_on(f["colour"]))
            lab.config(text=rgb_text(f["colour"]))

    for i, f in enumerate(facies, start=1):
        sw = tk.Button(win, text=f["code"], width=8, bg=f["colour"], fg=text_on(f["colour"]),
                       activebackground=f["colour"], relief="solid", bd=1, command=lambda f=f: pick(f))
        sw.grid(row=i, column=0, padx=10, pady=2)
        tk.Label(win, text=f["name"], anchor="w").grid(row=i, column=1, sticky="w")
        lab = tk.Label(win, text=rgb_text(f["colour"]), fg=MUTED, font=("Consolas", 9))
        lab.grid(row=i, column=2, sticky="w", padx=10)
        swatches[f["code"]] = (sw, lab)
    out = {"ok": False}

    def ok():
        out["ok"] = True
        win.destroy()
    bf = tk.Frame(win)
    bf.grid(row=len(facies) + 1, column=0, columnspan=4, pady=10)
    tk.Button(bf, text="OK - show the facies log", width=22, font=("Arial", 10, "bold"), command=ok
              ).pack(side=tk.LEFT, padx=4)
    tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
    parent.wait_window(win)
    return out["ok"]


# ---------------------------------------------------------------------------
# 3. Facies log + proportions
# ---------------------------------------------------------------------------
# --- Facies, BI & process logs (multi-log window) ---
MULTI_W = 535                           # width of the multi-log canvas
COL_COLOUR = (70, 96)                   # core colour stripe (from the photos), left of the facies
COL_FACIES, COL_BI, COL_PROC, COL_BIO = (100, 230), (248, 368), (382, 442), (454, 514)
SEL_X = (518, 527)                      # blue interval bar in the multi window
COL_EF = (236, 296)                     # e-facies column, when e-facies are imported (the rest move right)
EF_SHIFT = 70
# --- Ichnological diversity log ---
ICH_COL = {"colour": (70, 96), "facies": (100, 160), "sand": (168, 258), "trend": (262, 290),
           "div": (300, 370)}
ICH_G0, ICHNO_DX = 384, 14              # genus occurrence columns: first x, width of each
HEAD_H = 112                            # header height (genus names written upward)
GENUS_ORDER_KEY = "ichno_genus_order"   # project setting: the user's genus column order
CONF_RANK = {"Confident": 3, "Likely": 2, "Possible": 1, "Unsure": 0, "": 0}
CONF_DOT = {3: (4.5, "#1a1a1a", "#1a1a1a"), 2: (3.8, "#4d4d4d", "#4d4d4d"),   # radius, fill, outline
            1: (3.2, "#9a9a9a", "#9a9a9a"), 0: (2.8, "", "#808080")}
ICHNO_FILTERS = ("All (incl. Unsure)", "Possible or better", "Likely or better", "Confident only")
SAND_COLOUR, MUD_COLOUR = "#f2d16b", "#a6a6a6"
FU_COLOUR, CU_COLOUR = "#2166ac", "#d6604d"     # fining-upward (blue), coarsening-upward (red)
DIV_COLOUR = "#8073ac"
BI_COLOURS = ["#fff7bc", "#fee391", "#fec44f", "#fe9929", "#ec7014", "#cc4c02", "#8c2d04"]
PROCESS_WORDS = {"F": "fluvial", "W": "wave", "T": "tide"}
BI_WORDS = ("absent", "sparse", "low", "moderate", "high", "intense", "complete")   # Taylor & Goldring


def parse_bi(text):
    """'BI 2-3' -> (2, 3); 'BI 4' -> (4, 4); 'BI 2-3 (upper) / BI 0-1 (lower)' -> (0, 3); None if no number."""
    nums = [int(n) for n in re.findall(r'(?<![\d.])([0-6])(?![\d.])', str(text or ""))]
    return (min(nums), max(nums)) if nums else None


def bi_class(text):
    """The BI pie class: the middle of the range, rounded up ('BI 2-3' -> 'BI 3')."""
    r = parse_bi(text)
    return f"BI {math.ceil((r[0] + r[1]) / 2)}" if r else core_welllogs.NA


def process_name(c):
    if c == core_welllogs.NA:
        return "No process code"
    if len(c) == 1:
        return f"{PROCESS_WORDS[c].capitalize()}-dominated"
    return f"{PROCESS_WORDS[c[0]].capitalize()}-dominated, {PROCESS_WORDS[c[1]]}-influenced"


def biofacies_name(c):
    if c == core_welllogs.NA:
        return "No biofacies"
    lvl, _, env = c.partition("_")
    return f"{lvl} " + {"Br": "brackish", "Ma": "marine"}.get(env, "") if env else lvl


# --- Entropy & Lempel-Ziv (sequence order) ---
ENT_VARIABLES = (("Facies", "facies"), ("Bioturbation index", "bi"), ("Process class", "process"),
                 ("Biofacies", "bio"), ("Dominant lithology", "lith"))
ENT_COL = {"class": (70, 160), "H": (172, 292), "LZ": (304, 424)}
ENT_W, ENT_SEL = 445, (430, 439)
LZ_MAX = 1.5                            # right edge of the Lempel-Ziv track
LZ_NULL_RUNS = 200                      # random restackings for the interval test
LZ_TRACK_RUNS = 40                      # ... for each window of the track
H_COLOUR, LZ_COLOUR = "#2c7f6f", "#b3541e"

# Text of the "Explanation" pop-up: (heading, paragraph) pairs.
ENT_HELP = (
    ("What this page asks",
     "Is the stacking of beds random, or does it follow a pattern? The page measures two different things "
     "for the chosen classes (facies, BI, process, ...): how MIXED the classes are, and how ORDERED their "
     "sequence is. A 'bed' here is a run of adjacent tiles with the same class; core gaps break the sequence."),
    ("Bridge gaps",
     "Off by default. 'Up to 1 tile' or 'Up to 2 tiles' lets a short hole - rubble or other tiles without a "
     "class, empty or skipped tiles, or missing core counted in typical tile lengths - be crossed in the "
     "interval numbers: the beds either side then count as neighbours (Hattori entropies, Markov entropy "
     "rate, number of unbroken runs), or as one bed if they are of the same class. The moving-window tracks "
     "are not affected: they always join the classed tiles in each window. A gap can hide a bed, so compare "
     "with the setting off."),
    ("Shannon entropy (green track and 'Shannon H' rows)",
     "Measures mixture only - it ignores order. H is in bits; 'normalised' divides by the most it could be "
     "for this many classes, giving 0 to 1.\n"
     "  0 = only one class present.  1 = all classes equally thick.\n"
     "Low values: a monotonous interval dominated by one class. High values: a varied, heterolithic interval. "
     "Shuffling the beds would not change it."),
    ("Lempel-Ziv complexity (orange track and 'Lempel-Ziv' rows)",
     "Measures order. It reads the bed sequence from base to top and counts how many 'new' patterns it "
     "contains (c). A sequence that keeps repeating itself (A-B-C, A-B-C, ...) needs few new patterns; an "
     "irregular one needs many. 'Normalised' scales c for sequence length and number of classes."),
    ("Lempel-Ziv ratio and the random test",
     "The same beds are restacked in random order 200 times (40 per window for the track) and the "
     "complexity of each random stack is measured. Ratio = observed / average random.\n"
     "  about 1 (dashed line) = no more organised than random stacking.\n"
     "  below 1 = ordered: repeating successions, cycles or trends (e.g. parasequences).\n"
     "  above 1 = more irregular than random (rare; few beds or alternating noise).\n"
     "p = share of random stacks as ordered as the real one. p < 0.05 means the order is unlikely to be "
     "chance. The histogram shows the random results (bars) and the real value (line)."),
    ("Hattori entropy plot (scatter)",
     "For each class: E(pre) = how unpredictable the class BELOW it is; E(post) = how unpredictable the "
     "class ABOVE it is (0 = always the same neighbour, 1 = any neighbour equally likely).\n"
     "  low pre, low post: the class sits in a fixed succession (a tied link in a cycle).\n"
     "  low pre, high post: always follows the same class, but anything can come next (often an event "
     "bed or a cycle top).\n"
     "  high pre, low post: can follow anything, but leads to one class (often a cycle base / "
     "transgressive deposit).\n"
     "  high pre, high post: randomly placed. '-' means the class has no neighbour on that side."),
    ("Markov entropy rate",
     "The average uncertainty (bits) of the next bed given the current one. Compare with Shannon H: "
     "the further the rate falls below H, the more the present bed predicts the next."),
    ("Window and tips",
     "The tracks are recalculated in a moving window centred on each tile (the 'Window' box). A small "
     "window shows detail but is noisy; a large one shows broad trends. The orange track is blank where a "
     "window holds fewer than 4 beds. Results with few beds (n in the table) are weak evidence. Read the "
     "tracks together: low entropy + ratio near 1 = monotonous; high entropy + low ratio = varied but "
     "organised (cyclic); high entropy + ratio near 1 = varied and disorganised."),
)


def lz76(seq):
    """Lempel-Ziv (1976) complexity: the number of new patterns met reading the sequence
    (Kaspar & Schuster 1987 algorithm). Works on any list of symbols."""
    n = len(seq)
    if n < 2:
        return n
    i, k, l, c, kmax = 0, 1, 1, 1, 1
    while True:
        if seq[i + k - 1] == seq[l + k - 1]:
            k += 1
            if l + k > n:
                c += 1
                break
        else:
            kmax = max(kmax, k)
            i += 1
            if i == l:
                c += 1
                l += kmax
                if l + 1 > n:
                    break
                i, k, kmax = 0, 1, 1
            else:
                k = 1
    return c


def lz_norm(seq, k):
    """LZ complexity scaled by its value for a long random sequence: c / (n / log_k n)."""
    n = len(seq)
    if n < 2 or k < 2:
        return 0.0
    return lz76(seq) * math.log(n) / (n * math.log(k))


BRIDGE_CHOICES = ("No (every gap breaks the run)", "Up to 1 tile", "Up to 2 tiles")


def bridge_tiles(choice):
    """Number of tiles a 'Bridge gaps' choice allows (0 = none)."""
    return BRIDGE_CHOICES.index(choice) if choice in BRIDGE_CHOICES else 0


def bed_sequences(rows, cls, a, b, bridge=0):
    """(sequences, holes bridged). Beds [top, base, class] of the tiles whose middle lies in a-b, top first, in
    sequences broken by depth gaps, empty/skipped tiles and tiles without a class (cls(row) is None).
    Touching tiles of one class make one bed. A hole of up to `bridge` tiles (tiles without a class, plus
    depth gaps counted in typical tile lengths) does not break the sequence: the beds either side follow
    each other, or are one bed if of the same class."""
    th = sorted(r["depth_bottom"] - r["depth_top"] for r in rows if r["depth_bottom"] > r["depth_top"])
    tile = th[len(th) // 2] if th else 1.0
    seqs, cur, prev, hole, bridged = [], [], None, 0, 0
    for r in rows:
        mid = (r["depth_top"] + r["depth_bottom"]) / 2
        if mid < a or mid > b:
            continue
        c = cls(r) if r["status"] == "core" else None
        gap = abs(r["depth_top"] - prev) if prev is not None else 0.0
        if gap > GAP_TOLERANCE:
            hole += max(1, round(gap / tile))
        if c is None:
            hole += 1
        else:
            if hole and cur:
                if hole > bridge:
                    seqs.append(cur)
                    cur = []
                else:
                    bridged += 1
            hole = 0
            if cur and cur[-1][2] == c:
                cur[-1][1] = r["depth_bottom"]
            else:
                cur.append([r["depth_top"], r["depth_bottom"], c])
        prev = r["depth_bottom"]
    if cur:
        seqs.append(cur)
    return seqs, bridged


def merge_runs(seq):
    out = []
    for s in seq:
        if not out or out[-1] != s:
            out.append(s)
    return out


def lz_null(beds, k, runs, rng):
    """Normalised LZ of the same beds stacked in random order (touching beds of one class merge)."""
    out = []
    for _ in range(runs):
        s = beds[:]
        rng.shuffle(s)
        s = merge_runs(s)
        if len(s) > 1:
            out.append(lz_norm(s, k))
    return out


def shannon(weights):
    """Shannon entropy (bits) of the proportions in {class: weight}."""
    tot = sum(weights.values())
    return 0.0 - sum(w / tot * math.log2(w / tot) for w in weights.values() if w > 0) if tot else 0.0


class DepthMap:
    """Depth <-> canvas y. Long gaps become a fixed-height band."""
    def __init__(self, rows, ppu, top_margin=20):
        self.segs = []                     # (d0, d1, y0, y1, kind)
        y = top_margin
        cur = rows[0]["depth_top"]
        for r in rows:
            if r["depth_top"] > cur + GAP_TOLERANCE:
                g = r["depth_top"] - cur
                h = g * ppu if g <= GAP_TO_SCALE_MAX else GAP_BAND_PX
                self.segs.append((cur, r["depth_top"], y, y + h, "gap"))
                y += h
            top = max(r["depth_top"], cur)
            h = (r["depth_bottom"] - top) * ppu
            self.segs.append((top, r["depth_bottom"], y, y + h, "data"))
            y += h
            cur = max(cur, r["depth_bottom"])
        self.height = y + top_margin

    def y(self, d):
        for d0, d1, y0, y1, _ in self.segs:
            if d <= d1:
                if d1 == d0:
                    return y0
                return y0 + (max(d, d0) - d0) / (d1 - d0) * (y1 - y0)
        return self.segs[-1][3]

    def depth(self, y):
        for d0, d1, y0, y1, _ in self.segs:
            if y <= y1:
                if y1 == y0:
                    return d0
                return d0 + (max(y, y0) - y0) / (y1 - y0) * (d1 - d0)
        return self.segs[-1][1]


class FaciesLogWindow:
    """One scrolling-log window, three displays:
    mode "facies": facies log & proportions (bar + pie);
    mode "multi":  core colour, facies, bioturbation index, process code and biofacies logs, a pie for
                   each;
    mode "ichno":  ichnological diversity: core colour, facies, sand % with fining/coarsening
                   triangles, number of genera per tile and an occurrence column per genus."""
    def __init__(self, app, mode="facies"):
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

        self.app = app
        self.unit = app.unit
        self.rows = app.rows
        self.mode = mode
        self.multi = mode == "multi"
        self.ich = mode == "ichno"
        self.ent = mode == "entropy"
        multi = self.multi
        fancy = mode != "facies"          # windows with a fixed column header and a log hover
        sch = app.scheme if app.scheme and app.scheme.get("accepted") else {"facies": [], "assignments": {}}
        self.has_facies = bool(sch["facies"])
        self.facies = sch["facies"]
        self.colour = {f["code"]: f.get("colour") or "#999999" for f in self.facies}
        self.colour[UNASSIGNED] = UNASSIGNED_COLOUR
        self.name = {f["code"]: f["name"] for f in self.facies}
        self.name[UNASSIGNED] = "Unassigned"
        self.code_of = {}
        for r in self.rows:
            if r["status"] == "core":
                c = sch["assignments"].get(r["tile_file"], UNASSIGNED)
                self.code_of[r["tile_file"]] = c if c in self.name else UNASSIGNED
        self.setup_logs()
        self.dmin, self.dmax = self.rows[0]["depth_top"], max(r["depth_bottom"] for r in self.rows)
        self.ppu = LOG_PX_PER_UNIT
        self.sel = [self.dmin, self.dmax]
        self.drag_from = None

        win = self.win = tk.Toplevel(app.root)
        win.title({"facies": "Facies log & proportions", "multi": "Facies, BI, process & biofacies logs",
                   "ichno": "Ichnological diversity log", "entropy": "Entropy & Lempel-Ziv"}[mode] + f" - {os.path.basename(app.project)}")
        win.geometry(f"{win.winfo_screenwidth() - 40}x{win.winfo_screenheight() - 90}+10+10")

        # --- left: scrolling facies log ---
        left = tk.Frame(win)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(10, 4), pady=10)
        zoom = tk.Frame(left)
        zoom.pack(fill=tk.X)
        tk.Label(zoom, text="Scale").pack(side=tk.LEFT)
        tk.Button(zoom, text="-", width=3, command=lambda: self.set_scale(0.67)).pack(side=tk.LEFT, padx=2)
        tk.Button(zoom, text="+", width=3, command=lambda: self.set_scale(1.5)).pack(side=tk.LEFT, padx=2)
        self.scale_label = tk.Label(zoom, text="", fg=MUTED)
        self.scale_label.pack(side=tk.LEFT, padx=6)
        tk.Button(zoom, text="Save log ...", command=self.save_log).pack(side=tk.LEFT, padx=(4, 0))
        if self.ent:
            tk.Button(zoom, text="Explanation", command=self.ent_help).pack(side=tk.LEFT, padx=(10, 0))
            ef_ = tk.Frame(left)
            ef_.pack(fill=tk.X)
            tk.Label(ef_, text="Classes:").pack(side=tk.LEFT)
            self.ent_var = tk.StringVar(value="Facies" if self.has_facies else "Bioturbation index")
            cb = ttk.Combobox(ef_, textvariable=self.ent_var, values=[v for v, _ in ENT_VARIABLES],
                              state="readonly", width=18)
            cb.pack(side=tk.LEFT, padx=4)
            cb.bind("<<ComboboxSelected>>", lambda e: self.ent_changed())
            tk.Label(ef_, text=f"   Window ({self.unit}):").pack(side=tk.LEFT)
            self.ent_w = tk.DoubleVar(value=10.0)
            sp = tk.Spinbox(ef_, from_=1, to=200, increment=1, width=5, textvariable=self.ent_w,
                            command=self.ent_changed)
            sp.pack(side=tk.LEFT, padx=2)
            sp.bind("<Return>", lambda e: self.ent_changed())
            ef2 = tk.Frame(left)
            ef2.pack(fill=tk.X)
            tk.Label(ef2, text="Bridge gaps:").pack(side=tk.LEFT)
            self.ent_bridge = tk.StringVar(value=BRIDGE_CHOICES[0])
            cb = ttk.Combobox(ef2, textvariable=self.ent_bridge, values=BRIDGE_CHOICES, state="readonly", width=28)
            cb.pack(side=tk.LEFT, padx=4)
            cb.bind("<<ComboboxSelected>>", lambda e: self.update_charts())
            tk.Label(ef2, text="(interval numbers only)", fg=MUTED).pack(side=tk.LEFT)
            tk.Label(left, text="Tracks: Shannon entropy (0 = one class, 1 = all equal) and Lempel-Ziv ratio "
                                "(dashed line 1 = random order, less = ordered).", fg=MUTED, justify="left",
                     wraplength=ENT_W + 20).pack(anchor="w")
            self.compute_tracks()
        if self.ich:
            ich = tk.Frame(left)
            ich.pack(fill=tk.X)
            tk.Label(ich, text="Genera:").pack(side=tk.LEFT)
            self.ichno_filter = tk.StringVar(value=ICHNO_FILTERS[0])
            cb = ttk.Combobox(ich, textvariable=self.ichno_filter, values=ICHNO_FILTERS, state="readonly", width=18)
            cb.pack(side=tk.LEFT, padx=4)
            cb.bind("<<ComboboxSelected>>", lambda e: self.ichno_changed())
            tk.Label(ich, text="   Sand trend: change of at least").pack(side=tk.LEFT)
            self.trend_t = tk.IntVar(value=20)
            sp = tk.Spinbox(ich, from_=5, to=80, increment=5, width=4, textvariable=self.trend_t,
                            command=self.ichno_changed)
            sp.pack(side=tk.LEFT, padx=2)
            sp.bind("<Return>", lambda e: self.ichno_changed())
            tk.Label(ich, text="%").pack(side=tk.LEFT)
            tk.Button(ich, text="Order genera...", command=self.order_dialog).pack(side=tk.LEFT, padx=(12, 0))
            tk.Label(left, text="Dots: darker = more confident, hollow = unsure.   Triangles: blue = fining-upward, "
                                "red = coarsening-upward (from sand %).", fg=MUTED).pack(anchor="w")
        tk.Label(left, text="Drag on the log to choose an interval", fg=MUTED).pack(anchor="w")
        cf = tk.Frame(left)
        cf.pack(fill=tk.Y, expand=True, anchor="w")
        if fancy:                         # column titles stay put while the logs scroll
            self.head_h = HEAD_H if self.ich else 40
            self.head = tk.Canvas(left, width=self.log_width(), height=self.head_h, bg="white",
                                  highlightthickness=0)
            self.head.pack(before=cf, anchor="w")
        self.canvas = tk.Canvas(cf, width=self.log_width(), bg="white", highlightthickness=1,
                                highlightbackground="#cccccc")
        vs = tk.Scrollbar(cf, command=self.canvas.yview)
        self.canvas.config(yscrollcommand=vs.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.Y, expand=True)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.bind("<ButtonPress-1>", self.drag_start)
        self.canvas.bind("<B1-Motion>", self.drag_move)
        self.canvas.bind("<ButtonRelease-1>", self.drag_end)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units"))
        if fancy:
            self.canvas.bind("<Motion>", self.log_hover)

        # --- right: legend, charts, interval controls, table ---
        right = tk.Frame(win)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(4, 10), pady=10)
        self.title = tk.Label(right, text="", font=("Arial", 13, "bold"), anchor="w")
        self.title.pack(fill=tk.X)
        # bottom part first, so it always stays on screen; the charts take the space left
        self.extra = tk.Label(right, text="", fg=MUTED, anchor="w", justify="left")
        self.extra.pack(side=tk.BOTTOM, fill=tk.X)
        self.extra.bind("<Configure>", lambda e: self.extra.config(wraplength=max(200, e.width - 10)))
        tf = tk.Frame(right)
        tf.pack(side=tk.BOTTOM, fill=tk.X)
        ctl = tk.LabelFrame(right, text=" Interval to chart ")
        ctl.pack(side=tk.BOTTOM, fill=tk.X, pady=6)
        self.hover = tk.Label(right, text="Point at a bar or a slice for its values.", fg=MUTED, anchor="w")
        self.hover.pack(side=tk.BOTTOM, fill=tk.X)
        self.fig = Figure(figsize=(11, 4.2), dpi=96)
        self.fig.patch.set_facecolor("white")
        self.mpl = FigureCanvasTkAgg(self.fig, master=right)
        self.mpl.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.mpl.mpl_connect("motion_notify_event", self.on_hover)
        if fancy:                         # the charts take whatever width the logs leave
            self.mpl.get_tk_widget().config(width=300, height=300)
        if multi:
            self.mpl.get_tk_widget().bind("<Configure>", self.chart_resized, add="+")

        self.top_v = tk.StringVar()
        self.base_v = tk.StringVar()
        tk.Label(ctl, text=f"Top ({self.unit})").grid(row=0, column=0, padx=6, sticky="w")
        te = tk.Entry(ctl, textvariable=self.top_v, width=10)
        te.grid(row=0, column=1, sticky="w")
        tk.Label(ctl, text=f"Base ({self.unit})").grid(row=1, column=0, padx=6, sticky="w")
        be = tk.Entry(ctl, textvariable=self.base_v, width=10)
        be.grid(row=1, column=1, sticky="w")
        for e in (te, be):
            e.bind("<Return>", lambda ev: self.apply_boxes())
        self.top_s = tk.Scale(ctl, from_=self.dmin, to=self.dmax, resolution=0.1, orient=tk.HORIZONTAL,
                              showvalue=False, command=lambda v: self.slider_moved())
        self.base_s = tk.Scale(ctl, from_=self.dmin, to=self.dmax, resolution=0.1, orient=tk.HORIZONTAL,
                               showvalue=False, command=lambda v: self.slider_moved())
        self.top_s.grid(row=0, column=2, sticky="we", padx=6)
        self.base_s.grid(row=1, column=2, sticky="we", padx=6)
        ctl.grid_columnconfigure(2, weight=1)
        bf = tk.Frame(ctl)
        bf.grid(row=0, column=3, rowspan=2, padx=6)
        tk.Button(bf, text="Apply", width=10, command=self.apply_boxes).pack(pady=1)
        tk.Button(bf, text="Whole core", width=10, command=lambda: self.set_interval(self.dmin, self.dmax)
                  ).pack(pady=1)

        self.table = ttk.Treeview(tf, columns=("facies", "thick", "pct", "tiles"), show="headings",
                                  height=9 if fancy else min(9, len(self.facies) + 1))
        heads = ((("facies", "Measure / class", 420), ("thick", "Value", 190), ("pct", "Normalised (0-1)", 120),
                  ("tiles", "n", 60)) if self.ent else
                 (("facies", "Log / class" if fancy else "Facies", 360), ("thick", f"Thickness ({self.unit})", 120),
                  ("pct", "% of cored", 100), ("tiles", "Tiles", 70)))
        for c, t, w in heads:
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="w" if c == "facies" else "e")
        self.table.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ef = tk.Frame(tf)
        ef.pack(side=tk.LEFT, padx=8, anchor="n")
        tk.Button(ef, text="Save charts (PNG / PDF) ...", width=22, command=self.save_png).pack(pady=2)
        tk.Button(ef, text="Save table (CSV)", width=22, command=self.save_csv).pack(pady=2)

        self.draw_log()
        self.set_interval(self.dmin, self.dmax)
        self.win.after(300, lambda: self.slider_end_bind())

    def slider_end_bind(self):
        for s in (self.top_s, self.base_s):
            s.bind("<ButtonRelease-1>", lambda e: self.show_on_log())

    # ----- log -----
    def set_scale(self, f):
        self.ppu = max(2, min(400, self.ppu * f))
        self.draw_log()
        self.draw_selection()

    def setup_logs(self):
        """The logs shown: for each, how a tile's class is read, the class order, colours and names."""
        na = core_welllogs.NA
        pc, bc = core_welllogs.PROCESS_COLOURS, core_welllogs.BIOFACIES_COLOURS
        self.unsure = {}                  # tile -> True when its process code carries a '?'
        cats = {"facies": {}, "bi": {}, "process": {}, "bio": {}, "lith": {}}
        lc = core_welllogs.LITHOLOGY_COLOURS
        for r in self.rows:
            if r["status"] != "core":
                continue
            t = r["tile_file"]
            cats["facies"][t] = self.code_of[t]
            cats["bi"][t] = bi_class(r.get("bioturbation_index"))
            code = str(r.get("ainsworth_code") or "")
            cats["process"][t] = core_welllogs.process_class(code)
            self.unsure[t] = "?" in code
            b = str(r.get("biofacies") or "")
            cats["bio"][t] = b if b in bc else na
            li = str(r.get("dominant_lithology") or "").strip().lower()
            cats["lith"][t] = li if li in lc else na
        bi_names = [f"BI {n}" for n in range(7)]
        self.logs = [
            dict(key="facies", title="Facies", cat=cats["facies"],
                 order=[f["code"] for f in self.facies] + [UNASSIGNED], colour=self.colour,
                 name=self.name, na=UNASSIGNED),
            dict(key="bi", title="Bioturbation index", cat=cats["bi"], order=bi_names + [na],
                 colour=dict(zip(bi_names, BI_COLOURS), **{na: UNASSIGNED_COLOUR}),
                 name={**dict(zip(bi_names, BI_WORDS)), na: "No BI"}, na=na),
            dict(key="process", title="Process class", cat=cats["process"], order=list(pc) + [na],
                 colour={**pc, na: UNASSIGNED_COLOUR}, name={c: process_name(c) for c in list(pc) + [na]}, na=na),
            dict(key="bio", title="Biofacies", cat=cats["bio"], order=list(bc) + [na],
                 colour={**bc, na: UNASSIGNED_COLOUR}, name={c: biofacies_name(c) for c in list(bc) + [na]}, na=na),
            dict(key="lith", title="Dominant lithology", cat=cats["lith"], order=list(lc) + [na],
                 colour={**lc, na: UNASSIGNED_COLOUR}, name={c: c for c in list(lc) + [na]}, na=na),
        ]
        self.log_of = {lg["key"]: lg for lg in self.logs}
        if self.multi:
            self.colours = self.load_core_colours()
            try:
                _, self.ef_tiles = core_efacies.off_target_tiles(self.app.project, self.rows, self.app.scheme,
                                                                 self.unit)
            except Exception as e:
                print(f"  e-facies not available: {e}")
                self.ef_tiles = {}
            self.ef_colour = (core_welllogs.load_e_facies(self.app.project) or {}).get("colours", {})
        if self.ich:
            self.setup_ichno()

    def load_core_colours(self):
        """{tile: {'top', 'bot', 'colours'}} from the photos (cached by core_welllogs); {} if unavailable."""
        try:
            return core_welllogs.core_colours(self.app.project, self.unit)
        except Exception as e:
            print(f"  core colours not available: {e}")
            return {}

    def setup_ichno(self):
        """Ichnogenera, sand % and core colours for the diversity log."""
        self.sand = {}
        for r in self.rows:
            try:
                v = float(r.get("sand_percent"))
                if 0 <= v <= 100:
                    self.sand[r["tile_file"]] = v
            except (TypeError, ValueError):
                pass
        self.colours = self.load_core_colours()
        # ichnogenera per tile: the saved list, topped up from the Ichnology text (older records
        # have only the text); {tile: {genus: confidence rank}}
        known = interpreter.read_ichnogenera(self.app.project)
        self.ichno = {}
        count = {}
        for r in self.rows:
            if r["status"] != "core":
                continue
            lines = [l for l in str(r.get("ichnogenera") or "").split(" | ") if l.strip()]
            found = {}
            for line in interpreter.complete_ichnogenera(lines, str(r.get("ichnology") or ""), known):
                name, conf = interpreter.parse_ichnogenus(interpreter.ichnogenus_line(line))
                if name and name.lower() not in ("none", "indeterminate", "n/a"):
                    found[name] = max(found.get(name, -1), CONF_RANK.get(conf, 0))
            self.ichno[r["tile_file"]] = found
            for name in found:
                count[name] = count.get(name, 0) + 1
        self.genus_count = count
        self.genera_all = sorted(count, key=lambda n: (-count[n], n.lower()))   # most common first
        order = core_ui.load_project_settings(self.app.project).get(GENUS_ORDER_KEY) or {}
        self.apply_order(order)

    def apply_order(self, order):
        """The user's genus order {genus: number}: columns sorted by number, 0 = hidden, a jump in the
        numbers = an empty spacer column. Genera not in the saved order (new ones) go last, after a gap,
        most common first. self.columns holds the genera with None for each spacer."""
        known = {g: int(n) for g, n in order.items() if g in self.genus_count}
        new = [g for g in self.genera_all if g not in known]
        shown = sorted((n, g) for g, n in known.items() if n > 0)
        top = shown[-1][0] if shown else 0
        seq = shown + [(top + (2 if known else 1) + i, g) for i, g in enumerate(new)]
        self.order = {**{g: n for n, g in seq}, **{g: 0 for g, n in known.items() if n <= 0}}
        self.hidden = {g for g, n in self.order.items() if n == 0}
        self.columns, prev = [], None
        for n, g in seq:
            if prev is not None and n > prev + 1:
                self.columns.append(None)
            self.columns.append(g)
            prev = n
        self.genera = [g for g in self.columns if g]

    # ----- layout -----
    def multi_cols(self):
        """Column positions of the multi-log window: the e-facies column (if any) pushes BI etc. right."""
        dx = EF_SHIFT if getattr(self, "ef_tiles", None) else 0
        sh = lambda c: (c[0] + dx, c[1] + dx)
        return dict(colour=COL_COLOUR, facies=COL_FACIES, ef=COL_EF if dx else None, bi=sh(COL_BI),
                    proc=sh(COL_PROC), bio=sh(COL_BIO), sel=sh(SEL_X), w=MULTI_W + dx)

    def log_width(self):
        if self.ent:
            return ENT_W
        if self.ich:
            return ICH_G0 + ICHNO_DX * len(self.columns) + 20
        return self.multi_cols()["w"] if self.multi else 250

    def sel_x(self):
        if self.ent:
            return ENT_SEL
        if self.ich:
            x = ICH_G0 + ICHNO_DX * len(self.columns) + 4
            return x, x + 9
        return self.multi_cols()["sel"] if self.multi else (203, 213)

    # ----- entropy & Lempel-Ziv -----
    def ent_key(self):
        return dict(ENT_VARIABLES)[self.ent_var.get()]

    def ent_window(self):
        try:
            return max(0.5, float(self.ent_w.get()))
        except (tk.TclError, ValueError):
            return 10.0

    def ent_help(self):
        """Pop-up explaining entropy, Lempel-Ziv and the Hattori plot; only one copy open at a time."""
        old = getattr(self, "help_win", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        w = self.help_win = tk.Toplevel(self.win)
        w.title("Entropy & Lempel-Ziv - explanation")
        w.geometry(f"620x{min(720, w.winfo_screenheight() - 120)}")
        tk.Button(w, text="Close", width=10, command=w.destroy).pack(side=tk.BOTTOM, pady=6)
        sb = tk.Scrollbar(w)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        t = tk.Text(w, wrap="word", padx=12, pady=8, relief="flat", bg=w.cget("bg"),
                    font=("Segoe UI", 10), yscrollcommand=sb.set)
        t.pack(fill=tk.BOTH, expand=True)
        sb.config(command=t.yview)
        t.tag_configure("head", font=("Segoe UI", 11, "bold"), spacing1=8, spacing3=2)
        for head, body in ENT_HELP:
            t.insert(tk.END, head + "\n", "head")
            t.insert(tk.END, body + "\n")
        t.config(state="disabled")

    def ent_changed(self):
        self.compute_tracks()
        self.draw_log()
        self.update_charts()

    def ent_tiles(self):
        """Core tiles that have a class in the chosen log: [(top, base, class, tile_file)]."""
        lg = self.log_of[self.ent_key()]
        out = []
        for r in self.rows:
            if r["status"] == "core":
                c = lg["cat"].get(r["tile_file"])
                if c not in (None, lg["na"]):
                    out.append((r["depth_top"], r["depth_bottom"], c, r["tile_file"]))
        return out

    def compute_tracks(self):
        """Moving-window entropy and Lempel-Ziv ratio, centred on every tile with a class."""
        import bisect
        import random
        tiles = self.ent_tiles()
        self.k_all = len({c for _, _, c, _ in tiles})
        mids = [(a + b) / 2 for a, b, _, _ in tiles]
        half = self.ent_window() / 2
        rng = random.Random(1)
        self.track = {}
        for (a, b, c, t), m in zip(tiles, mids):
            i0, i1 = bisect.bisect_left(mids, m - half), bisect.bisect_right(mids, m + half)
            win = tiles[i0:i1]
            th = {}
            for wa, wb, wc, _ in win:
                th[wc] = th.get(wc, 0) + (wb - wa)
            hn = shannon(th) / math.log2(self.k_all) if self.k_all > 1 else None
            beds = merge_runs([wc for _, _, wc, _ in win])
            ratio = None
            if len(beds) >= 4 and self.k_all > 1:
                null = lz_null(beds, self.k_all, LZ_TRACK_RUNS, rng)
                if null and sum(null):
                    ratio = lz_norm(beds, self.k_all) / (sum(null) / len(null))
            self.track[t] = (hn, ratio)

    def draw_track(self, x0, x1, idx, vmax, colour, ref=None):
        """A step line of one moving-window value (idx 0 = entropy, 1 = LZ ratio)."""
        c, m = self.canvas, self.map
        sx = lambda v: x0 + (x1 - x0) * min(v, vmax) / vmax
        for f in (0.25, 0.5, 0.75):
            c.create_line(x0 + (x1 - x0) * f, 0, x0 + (x1 - x0) * f, m.height, fill=GRID)
        if ref is not None:
            c.create_line(sx(ref), 0, sx(ref), m.height, fill="#888888", dash=(4, 3))
        prev = None
        for r in self.rows:
            v = self.track.get(r["tile_file"], (None, None))[idx] if r["status"] == "core" else None
            if v is None:
                prev = None
                continue
            y0, y1 = m.y(r["depth_top"]), m.y(r["depth_bottom"])
            if prev and abs(prev[0] - r["depth_top"]) <= GAP_TOLERANCE:
                c.create_line(prev[1], y0, sx(v), y0, fill=colour, width=2)
            c.create_line(sx(v), y0, sx(v), y1, fill=colour, width=2)
            prev = (r["depth_bottom"], sx(v))
        c.create_rectangle(x0, 0, x1, m.height, outline="#cccccc")

    def interval_metrics(self, a, b):
        """All whole-interval numbers for the chosen log between depths a and b."""
        import random
        lg = self.log_of[self.ent_key()]

        def cls(r):
            c = lg["cat"].get(r["tile_file"])
            return None if c in (None, lg["na"]) else c
        th = {}
        for r in self.rows:
            mid = (r["depth_top"] + r["depth_bottom"]) / 2
            c = cls(r) if r["status"] == "core" and a <= mid <= b else None
            if c is not None:
                ov = min(b, r["depth_bottom"]) - max(a, r["depth_top"])
                th[c] = th.get(c, 0) + max(0.0, ov)
        bridge = bridge_tiles(self.ent_bridge.get())
        bseqs, bridged = bed_sequences(self.rows, cls, a, b, bridge)
        seqs = [[c for _, _, c in sq] for sq in bseqs]
        k = self.k_all
        res = dict(th=th, H=shannon(th), K=k, Hn=shannon(th) / math.log2(k) if k > 1 else None)
        beds = merge_runs([c for s in seqs for c in s])
        res["beds"] = beds
        res["n_runs"] = len(seqs)
        res.update(bridge=bridge, bridged=bridged)
        if len(beds) >= 4 and k > 1:
            res["c"] = lz76(beds)
            res["lz"] = lz_norm(beds, k)
            res["null"] = lz_null(beds, k, LZ_NULL_RUNS, random.Random(7))
            mu = sum(res["null"]) / len(res["null"])
            sd = math.sqrt(sum((v - mu) ** 2 for v in res["null"]) / max(1, len(res["null"]) - 1))
            res.update(mu=mu, sd=sd, ratio=res["lz"] / mu if mu else None,
                       p=sum(v <= res["lz"] for v in res["null"]) / len(res["null"]))
        # Hattori entropies from the upward transitions (lower bed -> bed above)
        pairs = [(lo, up) for s in seqs for up, lo in zip(s, s[1:])]
        cats = [c for c in lg["order"] if any(c in p for p in pairs)]
        n = len(cats)
        ix = {c: i for i, c in enumerate(cats)}
        o = [[0] * n for _ in range(n)]
        for f, t in pairs:
            o[ix[f]][ix[t]] += 1
        rt = [sum(r) for r in o]
        ct = [sum(o[i][j] for i in range(n)) for j in range(n)]
        ent = lambda vals, tot: 0.0 - sum(v / tot * math.log2(v / tot) for v in vals if v) if tot else 0.0
        post = [ent(o[i], rt[i]) if rt[i] else None for i in range(n)]       # None: no bed above it here
        pre = [ent([o[i][j] for i in range(n)], ct[j]) if ct[j] else None for j in range(n)]
        emax = math.log2(n - 1) if n > 2 else None
        res.update(cats=cats, post=post, pre=pre, rt=rt, ct=ct, emax=emax, pairs=len(pairs),
                   rate=sum(rt[i] * post[i] for i in range(n) if rt[i]) / len(pairs) if pairs else 0.0)
        return res

    def update_entropy(self):
        a, b = self.sel
        lg = self.log_of[self.ent_key()]
        r = self.metrics = self.interval_metrics(a, b)
        self.title.config(text=f"Entropy & Lempel-Ziv  {a:.2f} - {b:.2f} {self.unit}   ({self.ent_var.get()}, "
                               f"{len(r['beds'])} beds"
                               + (f", {r['bridged']} gap(s) of up to {r['bridge']} tile(s) bridged" if r["bridge"]
                                  else "") + ")")
        self.extra.config(text=(
            "Shannon entropy: how evenly the classes share the core (0 = one class, 1 = all classes equal). "
            "Lempel-Ziv: how many new patterns the bed order holds, compared with the same beds restacked at "
            "random (ratio below 1 = more ordered / repetitive than random; the p value is the share of random "
            "stackings as ordered as this one). Hattori entropy: E(post) = how unpredictable the bed ABOVE a class "
            "is, E(pre) = how unpredictable the bed BELOW it is (0 = always the same neighbour, 1 = any). "
            f"Tracks use a {self.ent_window():g} {self.unit} window; classes missing (n/a) are left out."))
        # table
        self.table.delete(*self.table.get_children())
        self.table_rows = []
        head = lambda t: self.table.insert("", tk.END, values=(f"--- {t} ---", "", "", ""), tags=("head",))

        def row(section, label, value, norm, n):
            self.table.insert("", tk.END, values=(f"   {label}", value, norm, n))
            self.table_rows.append((section, label, value, norm, n))
        head("Whole interval")
        row("Interval", f"Shannon entropy of class proportions ({r['K']} classes in the log)", f"{r['H']:.3f} bits",
            f"{r['Hn']:.3f}" if r["Hn"] is not None else "", len(r["th"]))
        if "c" in r:
            row("Interval", "Lempel-Ziv complexity of the bed order", f"c = {r['c']}", f"{r['lz']:.3f}",
                len(r["beds"]))
            row("Interval", f"... random restacking (mean of {LZ_NULL_RUNS})", f"sd {r['sd']:.3f}", f"{r['mu']:.3f}",
                LZ_NULL_RUNS)
            row("Interval", "LZ ratio observed / random  (p = share of random as ordered)",
                f"p = {r['p']:.3f}", f"{r['ratio']:.3f}", "")
        row("Interval", "Markov entropy rate (mean E(post), upward)", f"{r['rate']:.3f} bits",
            f"{r['rate'] / r['emax']:.3f}" if r["emax"] else "", r["pairs"])
        head("Hattori entropy per class:  E(post) = bed above,  E(pre) = bed below")
        em = r["emax"]
        f2 = lambda v, d=1: "-" if v is None else f"{v / d:.2f}"
        for i, c in enumerate(r["cats"]):
            row("Hattori", f"{c}  {lg['name'].get(c, c)}", f"post {f2(r['post'][i])} / pre {f2(r['pre'][i])} bits",
                f"{f2(r['post'][i], em)} / {f2(r['pre'][i], em)}" if em else "", r["rt"][i])
        self.table.tag_configure("head", background="#eeeeee")

        # charts
        self.fig.clf()
        self.hover_items = []
        ax1 = self.fig.add_axes([0.07, 0.13, 0.36, 0.74])
        ax2 = self.fig.add_axes([0.56, 0.13, 0.41, 0.74])
        em = r["emax"]
        if em and r["cats"]:
            ax1.plot([0, 1.05], [0, 1.05], color=GRID, lw=1, zorder=0)
            for i, c in enumerate(r["cats"]):
                if r["pre"][i] is None or r["post"][i] is None:
                    continue                  # no bed above or below it in this interval
                x, y = r["pre"][i] / em, r["post"][i] / em
                col = lg["colour"].get(c, UNASSIGNED_COLOUR)
                pt = ax1.scatter([x], [y], s=60 + 6 * r["rt"][i] ** 0.5 * 6, color=col, edgecolor="#444444",
                                 zorder=3)
                ax1.annotate(c, (x, y), xytext=(6, 5), textcoords="offset points", fontsize=8.5, color=TEXT)
                self.hover_items.append((pt, f"{c}  {lg['name'].get(c, c)}:  E(pre) {r['pre'][i]:.2f} bits "
                                             f"({x:.2f}),  E(post) {r['post'][i]:.2f} bits ({y:.2f}),  "
                                             f"{r['rt'][i]} transitions up from it"))
            ax1.set_xlim(-0.03, 1.08)
            ax1.set_ylim(-0.03, 1.08)
        else:
            ax1.text(0.5, 0.5, "Needs at least 3 classes\nwith transitions", ha="center", va="center",
                     color=MUTED, transform=ax1.transAxes)
        ax1.set_xlabel("E(pre), normalised: bed below is ...  predictable -> random", fontsize=8.5, color=MUTED)
        ax1.set_ylabel("E(post), normalised: bed above is ... predictable -> random", fontsize=8.5, color=MUTED)
        ax1.set_title("Hattori entropy per class (dot size = transitions)", fontsize=10, color=TEXT, loc="left")
        if "null" in r:
            ax2.hist(r["null"], bins=24, color="#cfcfcf", edgecolor="white")
            ax2.axvline(r["lz"], color=LZ_COLOUR, lw=2.5)
            ax2.text(r["lz"], ax2.get_ylim()[1] * 0.95, f"  observed {r['lz']:.2f}\n  ratio {r['ratio']:.2f}, "
                     f"p = {r['p']:.3f}", color=LZ_COLOUR, va="top", fontsize=8.5,
                     ha="left" if r["lz"] < (min(r["null"]) + max(r["null"])) / 2 else "right")
            ax2.set_xlabel("normalised Lempel-Ziv complexity", fontsize=8.5, color=MUTED)
            ax2.set_ylabel("random restackings", fontsize=8.5, color=MUTED)
        else:
            ax2.text(0.5, 0.5, "Fewer than 4 beds in this interval", ha="center", va="center", color=MUTED,
                     transform=ax2.transAxes)
        ax2.set_title(f"Lempel-Ziv: bed order vs {LZ_NULL_RUNS} random restackings", fontsize=10, color=TEXT,
                      loc="left")
        for ax in (ax1, ax2):
            for sname in ("top", "right"):
                ax.spines[sname].set_visible(False)
            ax.tick_params(colors=MUTED, labelsize=8)
        self.mpl.draw_idle()

    # ----- ichnological diversity -----
    def min_rank(self):
        return ICHNO_FILTERS.index(self.ichno_filter.get())   # 0 = all ... 3 = Confident only

    def genera_in(self, tile):
        """The genera of one tile that pass the confidence filter: {genus: rank}."""
        lo = self.min_rank()
        return {g: k for g, k in self.ichno.get(tile, {}).items() if k >= lo and g not in self.hidden}

    def threshold(self):
        try:
            return max(1, min(100, int(self.trend_t.get())))
        except (tk.TclError, ValueError):
            return 20

    def ichno_changed(self):
        self.draw_log()
        self.update_charts()

    def order_dialog(self):
        """Pop-up: a number beside each genus sets its column order; 0 hides it; skipped numbers
        leave a gap between groups. Repeated numbers are not allowed."""
        if getattr(self, "_order_win", None) and self._order_win.winfo_exists():
            self._order_win.lift()
            return
        d = self._order_win = tk.Toplevel(self.win)
        d.title("Order of the ichnogenera")
        d.transient(self.win)
        tk.Label(d, justify="left", anchor="w", wraplength=380, text=(
            "Type a number beside each genus: 1, 2, 3 ... sets the order of the columns (left to right) "
            "and of the bar chart.  0 leaves the genus off the display and out of the counts.  Skip numbers "
            "to separate groups, e.g. marine 1-6, brackish 10-13, others 20-25: each skip leaves an empty "
            "column.  No number may be used twice.")).pack(fill=tk.X, padx=10, pady=(10, 4))
        bar = tk.Frame(d)
        bar.pack(fill=tk.X, padx=10)
        box = tk.Frame(d, bd=1, relief="sunken")
        box.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)
        cv = tk.Canvas(box, highlightthickness=0, width=360, height=min(520, 26 * len(self.genera_all) + 4))
        sb = tk.Scrollbar(box, command=cv.yview)
        cv.config(yscrollcommand=sb.set)
        cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        inner = tk.Frame(cv)
        cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(int(-e.delta / 120), "units"))
        status = tk.Label(d, text="", anchor="w")
        status.pack(fill=tk.X, padx=10)
        vars_, entries = {}, {}

        def fill(rows):
            for w in inner.winfo_children():
                w.destroy()
            for i, g in enumerate(rows):
                e = tk.Entry(inner, textvariable=vars_[g], width=5, justify="right")
                e.grid(row=i, column=0, padx=(4, 8), pady=1)
                e.bind("<MouseWheel>", lambda ev: cv.yview_scroll(int(-ev.delta / 120), "units"))
                entries[g] = e
                tk.Label(inner, text=g, font=("Arial", 9, "italic"), anchor="w").grid(row=i, column=1, sticky="w")
                n = self.genus_count[g]
                tk.Label(inner, text=f"{n} tile{'s' if n != 1 else ''}", fg=MUTED).grid(row=i, column=2, padx=8,
                                                                                         sticky="w")
            check()

        def numbers():
            out, bad = {}, set()
            for g, v in vars_.items():
                t = v.get().strip()
                if not t.isdigit():
                    bad.add(g)
                else:
                    out[g] = int(t)
            seen = {}
            for g, n in out.items():
                if n > 0:
                    seen.setdefault(n, []).append(g)
            for n, gs in seen.items():
                if len(gs) > 1:
                    bad.update(gs)
            return out, bad

        def check(*_):
            out, bad = numbers()
            for g, e in entries.items():
                e.config(bg="#f8c9c4" if g in bad else "white")
            if bad:
                status.config(text=f"Fix the {len(bad)} red box(es): whole numbers 0 or more, no number twice.",
                              fg="#b00020")
            else:
                n = sum(1 for v in out.values() if v > 0)
                status.config(text=f"{n} shown, {len(out) - n} hidden.", fg=MUTED)
            for b in (apply_b, ok_b):
                b.config(state="disabled" if bad else "normal")
            return not bad

        def set_all(seq):
            for i, g in enumerate(seq):
                vars_[g].set(str(i + 1))
            fill(seq)

        def sort_list():
            out, _ = numbers()
            fill(sorted(self.genera_all, key=lambda g: (out.get(g, 0) == 0, out.get(g, 0), g.lower())))

        def apply():
            if not check():
                return False
            out, _ = numbers()
            core_ui.set_project_setting(GENUS_ORDER_KEY, out, project=self.app.project)
            self.apply_order(out)
            self.canvas.config(width=self.log_width())
            self.head.config(width=self.log_width())
            self.draw_log()
            self.update_charts()
            return True

        tk.Button(bar, text="Most common first",
                  command=lambda: set_all(sorted(self.genera_all, key=lambda g: (-self.genus_count[g], g.lower())))
                  ).pack(side=tk.LEFT)
        tk.Button(bar, text="Alphabetical", command=lambda: set_all(sorted(self.genera_all, key=str.lower))
                  ).pack(side=tk.LEFT, padx=4)
        tk.Button(bar, text="Sort this list by number", command=sort_list).pack(side=tk.LEFT)
        bf = tk.Frame(d)
        bf.pack(pady=(4, 10))
        apply_b = tk.Button(bf, text="Apply", width=10, command=apply)
        apply_b.pack(side=tk.LEFT, padx=4)
        ok_b = tk.Button(bf, text="OK", width=10, command=lambda: apply() and d.destroy())
        ok_b.pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=10, command=d.destroy).pack(side=tk.LEFT, padx=4)
        for g in self.genera_all:
            vars_[g] = tk.StringVar(value=str(self.order.get(g, 0)))
            vars_[g].trace_add("write", check)
        sort_list()

    def sand_trends(self):
        """Fining- and coarsening-upward trends in sand %: [(top, base, kind, sand_top, sand_base, tiles)].
        Runs of touching tiles with a sand % are followed down the core; a trend ends where sand %
        turns back by at least the threshold (a 'zigzag' filter, so small wiggles are ignored).
        kind 'FU' = sand decreases upward (fining-upward), 'CU' = sand increases upward."""
        t = self.threshold()
        runs, cur, prev = [], [], None
        for r in self.rows:
            v = self.sand.get(r["tile_file"]) if r["status"] == "core" else None
            if v is None or (prev is not None and abs(prev - r["depth_top"]) > GAP_TOLERANCE):
                if len(cur) > 1:
                    runs.append(cur)
                cur = []
            if v is not None:
                cur.append(((r["depth_top"] + r["depth_bottom"]) / 2, v))
            prev = r["depth_bottom"]
        if len(cur) > 1:
            runs.append(cur)
        out = []
        for pts in runs:
            piv, d, hi, lo, ext = [], 0, 0, 0, 0
            for i, (_, v) in enumerate(pts):
                if d == 0:
                    if v > pts[hi][1]:
                        hi = i
                    if v < pts[lo][1]:
                        lo = i
                    if pts[hi][1] - pts[lo][1] >= t:
                        piv, d, ext = ([lo], 1, hi) if hi > lo else ([hi], -1, lo)
                elif d == 1:                   # sand increasing downward
                    if v >= pts[ext][1]:
                        ext = i
                    elif pts[ext][1] - v >= t:
                        piv.append(ext)
                        d, ext = -1, i
                else:
                    if v <= pts[ext][1]:
                        ext = i
                    elif v - pts[ext][1] >= t:
                        piv.append(ext)
                        d, ext = 1, i
            if d:
                piv.append(ext)
            for p, q in zip(piv, piv[1:]):
                (d0, v0), (d1, v1) = pts[p], pts[q]
                out.append((d0, d1, "FU" if v1 > v0 else "CU", v0, v1, q - p + 1))
        return out

    def draw_core_colour(self, x0, x1):
        """Core colour stripe: each cored tile's colour bands from the photos."""
        c, m = self.canvas, self.map
        status = {r["tile_file"]: r["status"] for r in self.rows}
        for tile, t in self.colours.items():
            if status.get(tile) != "core":
                continue
            n = len(t["colours"])
            for b, col in enumerate(t["colours"]):
                d0 = t["top"] + b * (t["bot"] - t["top"]) / n
                d1 = t["top"] + (b + 1) * (t["bot"] - t["top"]) / n
                c.create_rectangle(x0, m.y(d0), x1, m.y(d1), fill=col, outline="")

    def draw_ichno_logs(self):
        c, m = self.canvas, self.map
        core = [r for r in self.rows if r["status"] == "core"]
        self.draw_core_colour(*ICH_COL["colour"])
        # sand %: yellow sand, grey mud
        x0, x1 = ICH_COL["sand"]
        for r in core:
            v = self.sand.get(r["tile_file"])
            if v is None:
                continue
            y0, y1 = m.y(r["depth_top"]), m.y(r["depth_bottom"])
            xs = x0 + (x1 - x0) * v / 100
            c.create_rectangle(x0, y0, xs, y1, fill=SAND_COLOUR, outline="")
            c.create_rectangle(xs, y0, x1, y1, fill=MUD_COLOUR, outline="")
        for f in (0.25, 0.5, 0.75):
            c.create_line(x0 + (x1 - x0) * f, 0, x0 + (x1 - x0) * f, m.height, fill="#ffffff", dash=(2, 3))
        c.create_rectangle(x0, 0, x1, m.height, outline="#cccccc")
        # fining / coarsening triangles
        x0, x1 = ICH_COL["trend"]
        self.trends = self.sand_trends()
        for top, base, kind, _, _, _ in self.trends:
            y0, y1 = m.y(top), m.y(base)
            if kind == "CU":           # wide at the top (sandy), point at the base
                pts = (x0, y0, x1, y0, (x0 + x1) / 2, y1)
            else:                      # wide at the base, point at the top
                pts = ((x0 + x1) / 2, y0, x1, y1, x0, y1)
            c.create_polygon(*pts, fill=FU_COLOUR if kind == "FU" else CU_COLOUR, outline="white")
        # number of genera per tile
        x0, x1 = ICH_COL["div"]
        self.div_max = max([3] + [len(self.genera_in(r["tile_file"])) for r in core])
        sx = lambda n: x0 + (x1 - x0) * n / self.div_max
        for n in range(self.div_max + 1):
            c.create_line(sx(n), 0, sx(n), m.height, fill=GRID)
        prev = None
        for r in self.rows:
            if r["status"] != "core":
                prev = None
                continue
            n = len(self.genera_in(r["tile_file"]))
            y0, y1 = m.y(r["depth_top"]), m.y(r["depth_bottom"])
            if n:
                c.create_rectangle(x0, y0, sx(n), y1, fill="#d9d3ea", outline="")
            if prev and abs(prev[0] - r["depth_top"]) <= GAP_TOLERANCE:
                c.create_line(prev[1], y0, sx(n), y0, fill=DIV_COLOUR, width=2)
            c.create_line(sx(n), y0, sx(n), y1, fill=DIV_COLOUR, width=2)
            prev = (r["depth_bottom"], sx(n))
        c.create_rectangle(x0, 0, x1, m.height, outline="#cccccc")
        # one column per genus
        for i, g in enumerate(self.columns):
            if g is None:                 # spacer between the user's groups
                continue
            x = ICH_G0 + ICHNO_DX * (i + 0.5)
            if i % 2 == 0:
                c.create_rectangle(x - ICHNO_DX / 2, 0, x + ICHNO_DX / 2, m.height, fill="#f6f6f6", outline="")
            c.create_line(x, 0, x, m.height, fill=GRID)
        for r in core:
            found = self.genera_in(r["tile_file"])
            if not found:
                continue
            y = (m.y(r["depth_top"]) + m.y(r["depth_bottom"])) / 2
            for i, g in enumerate(self.columns):
                if g in found:
                    x = ICH_G0 + ICHNO_DX * (i + 0.5)
                    rad, fill, line = CONF_DOT[found[g]]
                    c.create_oval(x - rad, y - rad, x + rad, y + rad, fill=fill, outline=line)
        for r in self.rows:               # empty / skipped tiles on the measured columns
            if r["status"] != "core":
                for key in ("colour", "sand", "div"):
                    a, b = ICH_COL[key]
                    c.create_rectangle(a, m.y(r["depth_top"]), b, m.y(r["depth_bottom"]), fill="white",
                                       outline="#cccccc")

    def log_hover(self, e):
        """Pointing at the logs: what the tile at that depth holds."""
        if not hasattr(self, "map"):
            return
        d = self.map.depth(self.canvas.canvasy(e.y))
        r = next((r for r in self.rows if r["depth_top"] <= d < r["depth_bottom"]), None)
        if r is None:
            self.hover.config(text=f"{d:.2f} {self.unit}:  no tile", fg=MUTED)
            return
        if r["status"] != "core":
            self.hover.config(text=f"{d:.2f} {self.unit}:  {r['status']} tile", fg=MUTED)
            return
        t = r["tile_file"]
        x = self.canvas.canvasx(e.x)
        head = f"{d:.2f} {self.unit}  (tile {r['depth_top']:.2f}-{r['depth_bottom']:.2f}):  facies {self.code_of.get(t, '?')}"
        if self.ent:
            lg = self.log_of[self.ent_key()]
            hn, lz = self.track.get(t, (None, None))
            txt = (f"{d:.2f} {self.unit}  (tile {r['depth_top']:.2f}-{r['depth_bottom']:.2f}):  "
                   f"{lg['title'].lower()} {lg['cat'].get(t, 'n/a')},   entropy "
                   + (f"{hn:.2f}" if hn is not None else "n/a") + ",   Lempel-Ziv ratio "
                   + (f"{lz:.2f}" if lz is not None else "n/a (fewer than 4 beds)")
                   + f"   ({self.ent_window():g} {self.unit} window)")
        elif self.multi:
            txt = (head + f",  {r.get('bioturbation_index') or 'BI n/a'},  process {r.get('ainsworth_code') or 'n/a'},"
                          f"  biofacies {r.get('biofacies') or 'n/a'}")
            if getattr(self, "ef_tiles", None) and t in self.ef_tiles:
                code, p, off = self.ef_tiles[t]
                txt += (f",  e-facies {code}" + (f" ({100 * p:.0f}%)" if p is not None else "")
                        + ("  OFF-TARGET" if off else ""))
        else:
            names = {v: k for k, v in CONF_RANK.items() if k}
            found = self.genera_in(t)
            sand = self.sand.get(t)
            txt = head + f",  sand {sand:.0f}%" if sand is not None else head + ",  sand % n/a"
            txt += f",  {len(found)} genera"
            a, b = ICH_COL["trend"]
            if x >= ICH_G0:
                i = int((x - ICH_G0) // ICHNO_DX)
                g = self.columns[i] if i < len(self.columns) else None
                if g:
                    k = self.ichno.get(t, {}).get(g)
                    txt = f"{g}:  " + (f"named [{names[k]}]" if k is not None else "not named") + \
                          f"  at {d:.2f} {self.unit}"
            elif a <= x <= b:
                tr = next((tr for tr in self.trends if tr[0] <= d <= tr[1]), None)
                if tr:
                    word = "Fining-upward" if tr[2] == "FU" else "Coarsening-upward"
                    txt = (f"{word}  {tr[0]:.2f}-{tr[1]:.2f} {self.unit}:  sand {tr[4]:.0f}% at the base to "
                           f"{tr[3]:.0f}% at the top  ({tr[5]} tiles)")
                else:
                    txt = f"{d:.2f} {self.unit}:  no sand % trend here"
            elif found:
                txt += ":  " + ", ".join(f"{g} [{names[k]}]" for g, k in sorted(found.items(), key=lambda kv: -kv[1]))
        self.hover.config(text=txt, fg=TEXT)

    def beds(self, key="facies"):
        """Consecutive, touching tiles with the same class merged into beds: (top, base, code).
        On the process log a '?' code makes its own bed (drawn hatched)."""
        out = []
        cat = self.log_of[key]["cat"]
        for r in self.rows:
            if r["status"] == "core":
                code = cat.get(r["tile_file"])
                if key == "process" and self.unsure.get(r["tile_file"]):
                    code += "?"
            else:
                code = r["status"].upper()
            if out and out[-1][2] == code and abs(out[-1][1] - r["depth_top"]) <= GAP_TOLERANCE:
                out[-1][1] = r["depth_bottom"]
            else:
                out.append([r["depth_top"], r["depth_bottom"], code])
        return out

    def draw_column(self, key, x0, x1):
        """One class log (facies, process or biofacies) as coloured beds between x0 and x1."""
        c, m, lg = self.canvas, self.map, self.log_of[key]
        for top, base, code in self.beds(key):
            y0, y1 = m.y(top), m.y(base)
            if code in ("EMPTY", "SKIPPED"):
                c.create_rectangle(x0, y0, x1, y1, fill="white", outline="#cccccc")
                if y1 - y0 >= 12 and x1 - x0 > 50:
                    c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=code.lower(), fill=MUTED, font=("Arial", 8))
                continue
            unsure = key == "process" and code.endswith("?")
            cls = code[:-1] if unsure else code
            col = lg["colour"].get(cls, UNASSIGNED_COLOUR)
            c.create_rectangle(x0, y0, x1, y1, fill=col, outline="white" if y1 - y0 > 3 else col)
            if unsure:                    # a '?' process code: white hatching over the colour
                c.create_rectangle(x0, y0, x1, y1, fill="white", outline="", stipple="gray25")
            label = cls.replace("_", " ") if key == "bio" else (
                textwrap.shorten(cls, 13, placeholder=".") if key == "lith" else code)
            if y1 - y0 >= 13 and cls != core_welllogs.NA:
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, fill=text_on(col),
                              font=("Arial", 9 if key != "bio" else 7, "bold"))

    def draw_ef_column(self, x0, x1):
        """Imported e-facies per tile: paler where the probability is low; a red edge on the right marks
        an off-target tile (its core facies is not one ticked as expected in display 6, E-facies QC)."""
        c, m = self.canvas, self.map
        mix = lambda col, p: "#%02x%02x%02x" % tuple(int(255 - (255 - int(col[i:i + 2], 16)) * p) for i in (1, 3, 5))
        run = None                        # (top, base, code) of touching tiles with one e-facies, for labels

        def label(r):
            if r and r[2] != core_welllogs.NA and m.y(r[1]) - m.y(r[0]) >= 13:
                c.create_text((x0 + x1) / 2 - 3, (m.y(r[0]) + m.y(r[1])) / 2, text=r[2], fill=TEXT,
                              font=("Arial", 8, "bold"))
        for r in self.rows:
            if r["status"] != "core":
                label(run)
                run = None
                continue
            code, p, off = self.ef_tiles.get(r["tile_file"], (core_welllogs.NA, None, None))
            y0, y1 = m.y(r["depth_top"]), m.y(r["depth_bottom"])
            if code == core_welllogs.NA:
                c.create_rectangle(x0, y0, x1, y1, fill="white", outline="", stipple="gray12")
            else:
                col = self.ef_colour.get(code, "#999999")
                c.create_rectangle(x0, y0, x1, y1, fill=mix(col, 0.3 + 0.7 * (1.0 if p is None else p)),
                                   outline="")
            if off:
                c.create_rectangle(x1 - 5, y0, x1, y1, fill="#d00000", outline="")
            if run and run[2] == code and abs(run[1] - r["depth_top"]) <= GAP_TOLERANCE:
                run = (run[0], r["depth_bottom"], code)
            else:
                label(run)
                run = (r["depth_top"], r["depth_bottom"], code)
        label(run)
        c.create_rectangle(x0, 0, x1, m.height, outline="#cccccc")

    def draw_bi(self, x0, x1):
        """Bioturbation index as a line (middle of the range) with the range shaded, scale 0-6."""
        c, m = self.canvas, self.map
        bx = lambda v: x0 + (x1 - x0) * v / 6
        for d0, d1, y0, y1, kind in m.segs:
            if kind == "data":
                for v in range(7):
                    c.create_line(bx(v), y0, bx(v), y1, fill=GRID if v % 3 else "#d0d0d0")
        prev = None                       # (depth_bottom, x) of the tile above, to join the line
        for r in self.rows:
            rng = parse_bi(r.get("bioturbation_index")) if r["status"] == "core" else None
            if not rng:
                prev = None
                continue
            y0, y1 = m.y(r["depth_top"]), m.y(r["depth_bottom"])
            lo, hi = rng
            c.create_rectangle(bx(lo) - (2 if lo == hi else 0), y0, bx(hi) + (2 if lo == hi else 0), y1,
                               fill="#f7d9b5", outline="")
            x = bx((lo + hi) / 2)
            if prev and abs(prev[0] - r["depth_top"]) <= GAP_TOLERANCE:
                c.create_line(prev[1], y0, x, y0, fill="#8c2d04", width=2, tags="biline")
            c.create_line(x, y0, x, y1, fill="#8c2d04", width=2, tags="biline")
            prev = (r["depth_bottom"], x)
        for r in self.rows:               # empty / skipped tiles
            if r["status"] != "core":
                c.create_rectangle(x0, m.y(r["depth_top"]), x1, m.y(r["depth_bottom"]), fill="white",
                                   outline="#cccccc")
        c.create_rectangle(x0, 0, x1, m.height, outline="#cccccc")

    def draw_head(self):
        """Column titles above the logs (and their scales), fixed while the logs scroll."""
        h, hh = self.head, self.head_h
        h.delete("all")
        title = lambda x0, x1, t: h.create_text((x0 + x1) / 2, hh - 34, text=t, fill=TEXT, font=("Arial", 9, "bold"))
        up = lambda x, t, font=("Arial", 8, "bold"): h.create_text(x, hh - 3, text=t, angle=90, anchor="w",
                                                                   fill=TEXT, font=font)

        def scale(x0, x1, ticks):
            for v, lab in ticks:
                x = x0 + (x1 - x0) * v
                h.create_line(x, hh - 8, x, hh - 1, fill="#888888")
                h.create_text(x, hh - 15, text=lab, fill=MUTED, font=("Arial", 8))
        h.create_text(6, hh - 8, text=self.unit, anchor="w", fill=MUTED, font=("Arial", 8))
        fac = "Facies" if self.has_facies else "Facies (no scheme)"
        if self.multi:
            mc = self.multi_cols()
            for (x0, x1), t in ((mc["facies"], fac), (mc["bi"], "Bioturbation"), (mc["proc"], "Process"),
                                (mc["bio"], "Biofacies")):
                h.create_text((x0 + x1) / 2, 10, text=t, fill=TEXT, font=("Arial", 9, "bold"))
            h.create_text(sum(COL_COLOUR) / 2, 14, text="Core\ncolour", fill=TEXT, font=("Arial", 7, "bold"),
                          justify="center")
            if mc["ef"]:
                h.create_text(sum(mc["ef"]) / 2, 10, text="E-facies", fill=TEXT, font=("Arial", 9, "bold"))
                h.create_text(sum(mc["ef"]) / 2, 26, text="pale = low prob.", fill=MUTED, font=("Arial", 7))
            scale(*mc["bi"], [(v / 6, str(v)) for v in range(7)])
            return
        if self.ent:
            for (x0, x1), t in ((ENT_COL["class"], self.ent_var.get()), (ENT_COL["H"], "Shannon entropy"),
                                (ENT_COL["LZ"], "Lempel-Ziv ratio")):
                h.create_text((x0 + x1) / 2, 10, text=textwrap.shorten(t, 18, placeholder="."), fill=TEXT,
                              font=("Arial", 9, "bold"))
            scale(*ENT_COL["H"], [(0, "0"), (0.5, "0.5"), (1, "1")])
            scale(*ENT_COL["LZ"], [(0, "0"), (1 / LZ_MAX, "1"), (1, f"{LZ_MAX:g}")])
            return
        up(sum(ICH_COL["colour"]) / 2, "Core colour")
        title(*ICH_COL["facies"], "Facies" if self.has_facies else "Facies (none)")
        title(*ICH_COL["sand"], "Sand %")
        scale(*ICH_COL["sand"], [(0, "0"), (0.5, "50"), (1, "100")])
        up(sum(ICH_COL["trend"]) / 2, "Trend")
        title(*ICH_COL["div"], "No. of genera")
        n = getattr(self, "div_max", 3)
        scale(*ICH_COL["div"], [(v / n, str(v)) for v in range(0, n + 1, max(1, n // 4))])
        for i, g in enumerate(self.columns):
            if g:
                up(ICH_G0 + ICHNO_DX * (i + 0.5), g, ("Arial", 8, "italic"))

    def draw_log(self):
        c = self.canvas
        c.delete("all")
        self.map = m = DepthMap(self.rows, self.ppu)
        x_lab, x0, x1 = 6, 70, 200
        x_end = self.sel_x()[0] - 4 if self.mode != "facies" else x1
        self.scale_label.config(text=f"{self.ppu:.0f} px per {self.unit}")
        # gaps
        for d0, d1, y0, y1, kind in m.segs:
            if kind == "gap":
                c.create_rectangle(x0, y0, x_end, y1, fill="#f2f2f2", outline="", stipple="gray25")
                if y1 - y0 >= 14:
                    c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=f"gap {d1 - d0:.1f} {self.unit}",
                                  fill=MUTED, font=("Arial", 8))
        # beds
        if self.multi:
            mc = self.multi_cols()
            self.draw_core_colour(*COL_COLOUR)
            self.draw_column("facies", *COL_FACIES)
            if mc["ef"]:
                self.draw_ef_column(*mc["ef"])
            self.draw_bi(*mc["bi"])
            self.draw_column("process", *mc["proc"])
            self.draw_column("bio", *mc["bio"])
            self.draw_head()
        elif self.ent:
            self.draw_column(self.ent_key(), *ENT_COL["class"])
            self.draw_track(*ENT_COL["H"], 0, 1.0, H_COLOUR)
            self.draw_track(*ENT_COL["LZ"], 1, LZ_MAX, LZ_COLOUR, ref=1.0)
            self.draw_head()
        elif self.ich:
            self.draw_column("facies", *ICH_COL["facies"])
            self.draw_ichno_logs()
            self.draw_head()
        else:
            self.draw_column("facies", x0, x1)
        # depth ticks within continuous runs
        step = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100) if s * self.ppu >= 28), 100)
        for d0, d1, y0, y1, kind in m.segs:
            if kind != "data":
                continue
            k = int(d0 / step + 0.999999)
            while k * step <= d1 + 1e-9:
                y = m.y(k * step)
                c.create_line(x0 - 6, y, x0, y, fill="#888888")
                c.create_text(x0 - 8, y, text=f"{k * step:g}", anchor="e", fill=TEXT, font=("Arial", 8))
                k += 1
        # strip tops (labels at the start of each continuous run)
        if self.mode == "facies":
            c.create_text(x_lab, 8, text=self.unit, anchor="w", fill=MUTED, font=("Arial", 8))
        c.config(scrollregion=(0, 0, self.log_width(), m.height))
        self.draw_selection()

    def draw_selection(self):
        c = self.canvas
        c.delete("sel")
        if not hasattr(self, "map"):
            return
        y0, y1 = self.map.y(self.sel[0]), self.map.y(self.sel[1])
        b0, b1 = self.sel_x()
        c.create_rectangle(b0, y0, b1, y1, fill="#1f5fbf", outline="", tags="sel")
        c.create_line(64, y0, b1 + 3, y0, fill="#1f5fbf", width=2, tags="sel")
        c.create_line(64, y1, b1 + 3, y1, fill="#1f5fbf", width=2, tags="sel")

    def drag_start(self, e):
        self.drag_from = self.map.depth(self.canvas.canvasy(e.y))

    def drag_move(self, e):
        if self.drag_from is None:
            return
        d = self.map.depth(self.canvas.canvasy(e.y))
        self.sel = sorted([self.drag_from, d])
        self.draw_selection()

    def drag_end(self, e):
        if self.drag_from is None:
            return
        d = self.map.depth(self.canvas.canvasy(e.y))
        a, b = sorted([self.drag_from, d])
        self.drag_from = None
        if b - a < 0.05:                  # a click: keep the old interval
            self.draw_selection()
            return
        self.set_interval(round(a, 2), round(b, 2), scroll=False)

    # ----- interval -----
    def show_on_log(self):
        """Scroll the log so the top of the chosen interval is in view."""
        y = self.map.y(self.sel[0])
        self.canvas.yview_moveto(max(0.0, (y - 40) / self.map.height))

    def set_interval(self, a, b, scroll=True):
        a, b = max(self.dmin, min(a, b)), min(self.dmax, max(a, b))
        self.sel = [a, b]
        self.top_v.set(f"{a:.2f}")
        self.base_v.set(f"{b:.2f}")
        self._sliding = True
        self.top_s.set(a)
        self.base_s.set(b)
        self._sliding = False
        self.draw_selection()
        if scroll:
            self.show_on_log()
        self.update_charts()

    def apply_boxes(self):
        try:
            a, b = float(self.top_v.get()), float(self.base_v.get())
        except ValueError:
            messagebox.showwarning("Interval", "Top and base must be numbers.", parent=self.win)
            return
        if b <= a:
            messagebox.showwarning("Interval", "Base must be deeper than top.", parent=self.win)
            return
        self.set_interval(a, b)

    def slider_moved(self):
        if getattr(self, "_sliding", False):
            return
        a, b = self.top_s.get(), self.base_s.get()
        if b <= a:
            return
        if getattr(self, "_slide_job", None):
            self.win.after_cancel(self._slide_job)
        self.sel = [a, b]
        self.top_v.set(f"{a:.2f}")
        self.base_v.set(f"{b:.2f}")
        self.draw_selection()
        self._slide_job = self.win.after(150, self.update_charts)     # redraw charts when the slider rests

    # ----- proportions -----
    def proportions(self, a, b, key="facies"):
        """Thickness and tile count of each class of one log between depths a and b."""
        cat = self.log_of[key]["cat"]
        self.unsure_thick = 0.0           # process log: thickness carrying a '?'
        self.unsure_by = {}
        thick, tiles = {}, {}
        empty = skipped = covered = 0.0
        for r in self.rows:
            ov = min(b, r["depth_bottom"]) - max(a, r["depth_top"])
            if ov <= 0:
                continue
            covered += ov
            if r["status"] == "core":
                c = cat.get(r["tile_file"], self.log_of[key]["na"])
                thick[c] = thick.get(c, 0) + ov
                tiles[c] = tiles.get(c, 0) + 1
                if key == "process" and self.unsure.get(r["tile_file"]):
                    self.unsure_by[c] = self.unsure_by.get(c, 0) + ov
            elif r["status"] == "empty":
                empty += ov
            else:
                skipped += ov
        return thick, tiles, empty, skipped, max(0.0, (b - a) - covered)

    def update_charts(self):
        if self.multi:
            return self.update_multi()
        if self.ich:
            return self.update_ichno()
        if self.ent:
            return self.update_entropy()
        a, b = self.sel
        thick, tiles, empty, skipped, gaps = self.proportions(a, b)
        order = [f["code"] for f in self.facies] + ([UNASSIGNED] if thick.get(UNASSIGNED) else [])
        cored = sum(thick.values())
        self.title.config(text=f"Facies proportions  {a:.2f} - {b:.2f} {self.unit}   "
                               f"({cored:.1f} {self.unit} of described core)")
        self.extra.config(text=f"Not in the percentages:  empty {empty:.2f} {self.unit},  skipped {skipped:.2f} "
                               f"{self.unit},  gaps / no record {gaps:.2f} {self.unit}.   "
                               "Proportions are by thickness; tiles cut by the interval ends count in part.")
        # table
        self.table.delete(*self.table.get_children())
        for c in order:
            v = thick.get(c, 0)
            self.table.insert("", tk.END, values=(f"{c}  {self.name[c]}", f"{v:.2f}",
                                                  f"{100 * v / cored:.1f}" if cored else "-", tiles.get(c, 0)))
        self.table_rows = [(c, self.name[c], thick.get(c, 0), 100 * thick.get(c, 0) / cored if cored else 0,
                            tiles.get(c, 0)) for c in order]

        # charts
        self.fig.clf()
        self.hover_items = []
        axb = self.fig.add_axes([0.20, 0.12, 0.40, 0.76])
        axp = self.fig.add_axes([0.64, 0.06, 0.34, 0.86])
        vals = [thick.get(c, 0) for c in order]
        ys = list(range(len(order)))
        bars = axb.barh(ys, vals, height=0.62, color=[self.colour[c] for c in order], edgecolor="white",
                        linewidth=1)
        axb.set_yticks(ys, labels=[textwrap.shorten(f"{c}  {self.name[c]}", 34, placeholder="...")
                                   for c in order], fontsize=9, color=TEXT)
        axb.invert_yaxis()
        top = max(vals) if vals and max(vals) > 0 else 1
        axb.set_xlim(0, top * 1.32)
        for y, v, c in zip(ys, vals, order):
            pct = 100 * v / cored if cored else 0
            axb.text(v + top * 0.015, y, f"{v:.1f} ({pct:.0f}%)", va="center", fontsize=8.5, color=TEXT)
        axb.set_xlabel(f"Thickness ({self.unit})", fontsize=9, color=MUTED)
        axb.set_title("Thickness by facies", fontsize=10.5, color=TEXT, loc="left")
        for s in ("top", "right", "left"):
            axb.spines[s].set_visible(False)
        axb.spines["bottom"].set_color("#bbbbbb")
        axb.tick_params(axis="x", colors=MUTED, labelsize=8)
        axb.tick_params(axis="y", length=0)
        axb.grid(axis="x", color=GRID, linewidth=0.8)
        axb.set_axisbelow(True)
        for bar, c, v in zip(bars, order, vals):
            self.hover_items.append((bar, self.hover_text(c, self.name[c], v, cored)))

        pv = [(c, thick.get(c, 0)) for c in order if thick.get(c, 0) > 0]
        if pv:
            wedges, _ = axp.pie([v for _, v in pv], colors=[self.colour[c] for c, _ in pv], startangle=90,
                                counterclock=False, wedgeprops=dict(edgecolor="white", linewidth=2))
            import math
            for w, (c, v) in zip(wedges, pv):
                pct = 100 * v / cored
                self.hover_items.append((w, self.hover_text(c, self.name[c], v, cored)))
                if pct < 4:
                    continue
                ang = math.radians((w.theta1 + w.theta2) / 2)
                axp.text(0.68 * math.cos(ang), 0.68 * math.sin(ang), f"{c}\n{pct:.0f}%", ha="center",
                         va="center", fontsize=8.5, color=text_on(self.colour[c]))
        else:
            axp.text(0.5, 0.5, "No described core\nin this interval", ha="center", va="center", color=MUTED)
            axp.axis("off")
        axp.set_title("Share of described core", fontsize=10.5, color=TEXT)
        axp.set_aspect("equal")
        self.mpl.draw_idle()

    def multi_tables(self, a, b):
        """For each log: [(code, name, thickness, % of described core, tiles)], plus the
        empty / skipped / gap thicknesses (the same for every log)."""
        out = {}
        for lg in self.logs:
            thick, tiles, empty, skipped, gaps = self.proportions(a, b, lg["key"])
            cored = sum(thick.values())
            rows = []
            for c in lg["order"]:
                if c not in thick and (c == lg["na"] or lg["key"] != "facies"):
                    continue                  # only the facies list shows classes that are absent
                v = thick.get(c, 0)
                name = lg["name"][c]
                if lg["key"] == "process" and self.unsure_by.get(c):
                    name += f"  (with '?': {self.unsure_by[c]:.2f} {self.unit})"
                rows.append((c, name, v, 100 * v / cored if cored else 0, tiles.get(c, 0)))
            out[lg["key"]] = rows
        return out, empty, skipped, gaps

    def update_multi(self):
        """Four pies (facies, BI, process class, biofacies) and the table, for the chosen interval."""
        a, b = self.sel
        tables, empty, skipped, gaps = self.multi_tables(a, b)
        cored = sum(r[2] for r in tables["bi"])
        self.title.config(text=f"Interval  {a:.2f} - {b:.2f} {self.unit}   ({cored:.1f} {self.unit} of described core)")
        self.extra.config(text=f"Not in the percentages:  empty {empty:.2f} {self.unit},  skipped {skipped:.2f} "
                               f"{self.unit},  gaps / no record {gaps:.2f} {self.unit}.   Proportions are by "
                               "thickness. Pies leave out tiles with no value (n/a); the table shows them. "
                               "BI ranges count at their middle, rounded up (BI 2-3 = BI 3).")
        self.table.delete(*self.table.get_children())
        self.table_rows = []
        for lg in self.logs:
            self.table.insert("", tk.END, values=(f"--- {lg['title']} ---", "", "", ""), tags=("head",))
            for c, n, v, pct, t in tables[lg["key"]]:
                self.table.insert("", tk.END, values=(f"   {c}  {n}", f"{v:.2f}", f"{pct:.1f}" if cored else "-", t))
                self.table_rows.append((lg["title"], c, n, v, pct, t))
        self.table.tag_configure("head", background="#eeeeee")

        self.fig.clf()
        self.hover_items = []
        self.narrow = self.mpl.get_tk_widget().winfo_width() < 950    # legends go under the pies
        for i, lg in enumerate(self.logs):
            col, row = i % 2, i // 2
            if self.narrow:
                ax = self.fig.add_axes([0.02 + 0.5 * col, 0.72 - 0.5 * row, 0.46, 0.22])
            else:
                ax = self.fig.add_axes([0.02 + 0.5 * col, 0.52 - 0.5 * row, 0.21, 0.40])
            ax.set_title(lg["title"], fontsize=10.5, color=TEXT, loc="left")
            pv = [(c, n, v) for c, n, v, _, _ in tables[lg["key"]] if v > 0 and c != lg["na"]]
            shown = sum(v for _, _, v in pv)
            if lg["key"] == "facies" and not self.has_facies:
                msg = "No accepted\nfacies scheme"
            elif not pv:
                na_v = sum(v for c, _, v, _, _ in tables[lg["key"]] if c == lg["na"])
                msg = "No values\nin this interval" + (f"\n(n/a: {na_v:.1f} {self.unit})" if na_v else "")
            else:
                msg = None
            if msg:
                ax.text(0.5, 0.5, msg, ha="center", va="center", color=MUTED, transform=ax.transAxes)
                ax.axis("off")
                continue
            wedges, _ = ax.pie([v for _, _, v in pv], colors=[lg["colour"][c] for c, _, _ in pv], startangle=90,
                               counterclock=False, wedgeprops=dict(edgecolor="white", linewidth=1.5))
            for w, (c, n, v) in zip(wedges, pv):
                self.hover_items.append((w, f"{lg['title']}:  " + self.hover_text(c, n, v, cored)))
                pct = 100 * v / shown
                if pct >= 6:
                    ang = math.radians((w.theta1 + w.theta2) / 2)
                    ax.text(0.66 * math.cos(ang), 0.66 * math.sin(ang), f"{pct:.0f}%", ha="center",
                            va="center", fontsize=8, color=text_on(lg["colour"][c]))
            ax.set_aspect("equal")
            labels = [textwrap.shorten(f"{c}  {lg['name'][c]}", 34 if self.narrow else 38, placeholder="...")
                      for c, _, _ in pv]
            if self.narrow:
                ax.legend(wedges, labels, loc="upper center", bbox_to_anchor=(0.5, -0.01), fontsize=7.5,
                          frameon=False, ncol=2 if len(pv) > 5 else 1, handlelength=1, columnspacing=0.8)
            else:
                ax.legend(wedges, labels, loc="center left", bbox_to_anchor=(1.02, 0.5), fontsize=8, frameon=False)
            na_v = sum(v for c, _, v, _, _ in tables[lg["key"]] if c == lg["na"])
            if na_v > 0:
                if self.narrow:
                    ax.set_title(f"{lg['title']}   (n/a {na_v:.1f} {self.unit} not shown)", fontsize=10,
                                 color=TEXT, loc="left")
                else:
                    ax.text(0.5, -0.06, f"n/a: {na_v:.1f} {self.unit} not shown", ha="center", va="top",
                            fontsize=8, color=MUTED, transform=ax.transAxes)
        self.mpl.draw_idle()

    def update_ichno(self):
        """Genus occurrence bars, genera-per-tile bars and the table, for the chosen interval."""
        a, b = self.sel
        th, nt, per = {}, {}, {}
        cored = empty = skipped = covered = sand_th = sand_sum = 0.0
        for r in self.rows:
            ov = min(b, r["depth_bottom"]) - max(a, r["depth_top"])
            if ov <= 0:
                continue
            covered += ov
            if r["status"] != "core":
                if r["status"] == "empty":
                    empty += ov
                else:
                    skipped += ov
                continue
            cored += ov
            found = self.genera_in(r["tile_file"])
            for g in found:
                th[g] = th.get(g, 0) + ov
                nt[g] = nt.get(g, 0) + 1
            n = len(found)
            p = per.get(n, (0.0, 0))
            per[n] = (p[0] + ov, p[1] + 1)
            sv = self.sand.get(r["tile_file"])
            if sv is not None:
                sand_th += ov
                sand_sum += sv * ov
        gaps = max(0.0, (b - a) - covered)
        pc = lambda v: 100 * v / cored if cored else 0
        tiles = sum(t for _, t in per.values())
        mean_n = sum(n * t for n, (_, t) in per.items()) / tiles if tiles else 0
        self.title.config(text=f"Ichnological diversity  {a:.2f} - {b:.2f} {self.unit}   ({cored:.1f} {self.unit} "
                               f"of described core, {len(th)} genera)")
        sand_txt = (f"mean sand {sand_sum / sand_th:.0f}% over the {sand_th:.1f} {self.unit} that have a sand %"
                    if sand_th else "no sand % in this interval (records made before the sand % field)")
        self.extra.config(text=f"Genera shown: {self.ichno_filter.get().lower()}.  Mean {mean_n:.1f} genera per "
                               f"tile;  {sand_txt}.   Not counted:  empty {empty:.2f} {self.unit},  skipped "
                               f"{skipped:.2f} {self.unit},  gaps / no record {gaps:.2f} {self.unit}.   A tile can "
                               "hold several genera, so genus percentages add up to more than 100.")
        # table
        self.table.delete(*self.table.get_children())
        self.table_rows = []
        head = lambda t: self.table.insert("", tk.END, values=(f"--- {t} ---", "", "", ""), tags=("head",))

        def row(section, code, name, v, t, pct=None):
            pct = pc(v) if pct is None else pct
            self.table.insert("", tk.END, values=(f"   {name}", f"{v:.2f}", f"{pct:.1f}", t))
            self.table_rows.append((section, code, name, v, pct, t))
        head("Ichnogenera: core where each is named")
        present = [g for g in self.genera if g in th]
        for g in present:
            row("Ichnogenera", g, g, th[g], nt[g])
        head("Genera per tile")
        for n in sorted(per):
            row("Genera per tile", str(n), f"{n} genus" if n == 1 else f"{n} genera", per[n][0], per[n][1])
        t = self.threshold()
        head(f"Sand % trends (turns of at least {t}%)")
        for top, base, kind, v0, v1, k in self.trends:
            if base < a or top > b:
                continue
            word = "Fining-upward" if kind == "FU" else "Coarsening-upward"
            row("Sand % trends", kind, f"{word}  {top:.2f}-{base:.2f}  (sand {v1:.0f}% -> {v0:.0f}% upward)",
                base - top, k)
        self.table.tag_configure("head", background="#eeeeee")

        # charts
        self.fig.clf()
        self.hover_items = []
        axb = self.fig.add_axes([0.20, 0.10, 0.42, 0.80])
        axh = self.fig.add_axes([0.72, 0.14, 0.26, 0.70])
        if present:
            ys, y, gap = [], 0.0, False
            for g in self.columns:        # same order and groups as the columns
                if g is None:
                    gap = True
                elif g in th:
                    y += 0.7 if gap and ys else 0
                    ys.append(y)
                    y += 1
                    gap = False
            vals = [pc(th[g]) for g in present]
            bars = axb.barh(ys, vals, height=0.65, color="#4d4d4d")
            axb.set_yticks(ys, labels=present, fontsize=8 if len(present) <= 25 else 6.5, color=TEXT,
                           fontstyle="italic")
            axb.invert_yaxis()
            axb.set_xlim(0, max(vals) * 1.25)
            for y, v, g in zip(ys, vals, present):
                axb.text(v + max(vals) * 0.015, y, f"{v:.0f}%  ({nt[g]})", va="center", fontsize=7.5, color=MUTED)
            for bar, g in zip(bars, present):
                self.hover_items.append((bar, f"{g}:  named in {nt[g]} tiles,  {th[g]:.2f} {self.unit}  "
                                              f"({pc(th[g]):.1f}% of described core)"))
        else:
            axb.text(0.5, 0.5, "No ichnogenera in this interval", ha="center", va="center", color=MUTED,
                     transform=axb.transAxes)
        axb.set_title("Where each genus is named (% of described core, tiles)", fontsize=10, color=TEXT, loc="left")
        axb.set_xlabel("% of described core", fontsize=8.5, color=MUTED)
        ns = sorted(per)
        if ns:
            hb = axh.bar(ns, [pc(per[n][0]) for n in ns], color=DIV_COLOUR, width=0.75)
            for bar, n in zip(hb, ns):
                self.hover_items.append((bar, f"{n} genera:  {per[n][1]} tiles,  {per[n][0]:.2f} {self.unit}  "
                                              f"({pc(per[n][0]):.1f}% of described core)"))
            axh.set_xticks(ns)
        axh.set_title(f"Genera per tile (mean {mean_n:.1f})", fontsize=10, color=TEXT, loc="left")
        axh.set_xlabel("number of genera", fontsize=8.5, color=MUTED)
        axh.set_ylabel("% of described core", fontsize=8.5, color=MUTED)
        for ax in (axb, axh):
            for sname in ("top", "right"):
                ax.spines[sname].set_visible(False)
            ax.tick_params(colors=MUTED, labelsize=8)
            ax.grid(axis="x" if ax is axb else "y", color=GRID, linewidth=0.8)
            ax.set_axisbelow(True)
        axb.tick_params(axis="y", length=0, labelcolor=TEXT)
        self.mpl.draw_idle()

    def chart_resized(self, e):
        """Redraw the pies when the chart area crosses between the wide and narrow layouts."""
        if getattr(self, "narrow", None) is None or (e.width < 950) == self.narrow:
            return
        if getattr(self, "_resize_job", None):
            self.win.after_cancel(self._resize_job)
        self._resize_job = self.win.after(200, self.update_charts)

    def hover_text(self, c, name, v, total):
        pct = 100 * v / total if total else 0
        return f"{c}  {name}:  {v:.2f} {self.unit}  ({pct:.1f}% of described core)"

    def on_hover(self, event):
        for artist, text in getattr(self, "hover_items", []):
            if artist.contains(event)[0]:
                self.hover.config(text=text, fg=TEXT)
                return
        self.hover.config(text="Point at a bar or a slice for its values.", fg=MUTED)

    # ----- export -----
    def out_name(self, ext):
        a, b = self.sel
        return os.path.join(self.app.project, SUMMARY_FOLDER_NAME,
                            f"{ {'facies': 'facies_proportions', 'multi': 'facies_bi_process', 'ichno': 'ichno_diversity', 'entropy': 'entropy_lz'}[self.mode]}"
                            f"_{a:.2f}-{b:.2f}.{ext}")

    def save_png(self):
        """The charts (bar / pie ...), PNG or vector PDF, at a size the user picks."""
        stem = os.path.splitext(self.out_name("png"))[0]
        core_export.save_chart_dialog(self.win, self.fig, self.mpl, core_export._folder(self.app.project),
                                      os.path.basename(stem), "Save charts")

    def save_log(self):
        """The log on the left, with its column header, as one long page or pages of N ft / m."""
        names = {"facies": ("facies_log", "Facies log"), "multi": ("facies_bi_process_log",
                                                                    "Facies, BI, process & biofacies logs"),
                 "ichno": ("ichno_diversity_log", "Ichnological diversity log"),
                 "entropy": ("entropy_lz_log", "Entropy & Lempel-Ziv")}
        stem, title = names[self.mode]
        proj = os.path.basename(os.path.normpath(self.app.project))
        if self.ent:
            title += f" ({self.ent_var.get()}, {self.ent_window():g} {self.unit} window)"
        core_export.save_log_dialog(self.win, head=self.head if self.mode != "facies" else None, canvas=self.canvas,
                                    depth_map=self.map, ppu=self.ppu, unit=self.unit, dmin=self.dmin,
                                    dmax=self.dmax, folder=core_export._folder(self.app.project),
                                    base_name=f"{proj}_{stem}", title=f"{proj}  -  {title}", sel=self.sel)

    def save_csv(self):
        path = filedialog.asksaveasfilename(parent=self.win, initialfile=os.path.basename(self.out_name("csv")),
                                            initialdir=os.path.dirname(self.out_name("csv")),
                                            defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        a, b = self.sel
        thick, tiles, empty, skipped, gaps = self.proportions(a, b)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["interval_top", "interval_base", "unit"])
            w.writerow([f"{a:.2f}", f"{b:.2f}", self.unit])
            w.writerow([])
            if self.ent:
                w.writerow(["classes", self.ent_var.get(), "window", self.ent_window(),
                            "bridge_gaps_tiles", getattr(self, "metrics", {}).get("bridge", 0),
                            "gaps_bridged", getattr(self, "metrics", {}).get("bridged", 0)])
                w.writerow(["section", "measure", "value", "normalised", "n"])
                for row in self.table_rows:
                    w.writerow(row)
                w.writerow([])
                w.writerow(["tracks (moving window, centred on each tile)"])
                w.writerow(["tile_file", f"top_{self.unit}", f"base_{self.unit}", "class", "entropy_norm",
                            "lz_ratio"])
                lg = self.log_of[self.ent_key()]
                for r in self.rows:
                    if r["tile_file"] in self.track:
                        hn, lz = self.track[r["tile_file"]]
                        w.writerow([r["tile_file"], f"{r['depth_top']:.2f}", f"{r['depth_bottom']:.2f}",
                                    lg["cat"].get(r["tile_file"]), "" if hn is None else f"{hn:.4f}",
                                    "" if lz is None else f"{lz:.4f}"])
                return
            if self.mode != "facies":
                w.writerow(["log", "code", "name", f"thickness_{self.unit}", "percent_of_described_core", "tiles"])
                for lg, c, n, v, p, t in self.table_rows:
                    w.writerow([lg, c, n, f"{v:.2f}", f"{p:.1f}", t])
            else:
                w.writerow(["code", "facies", f"thickness_{self.unit}", "percent_of_described_core", "tiles"])
                for c, n, v, p, t in self.table_rows:
                    w.writerow([c, n, f"{v:.2f}", f"{p:.1f}", t])
            w.writerow([])
            w.writerow(["empty", "", f"{empty:.2f}"])
            w.writerow(["skipped", "", f"{skipped:.2f}"])
            w.writerow(["gaps / no record", "", f"{gaps:.2f}"])


# ---------------------------------------------------------------------------
# 9. Markov analysis (bed-to-bed transitions)
# ---------------------------------------------------------------------------
MARKOV_VARIABLES = ("Facies", "E-facies", "Process class", "Biofacies", "Bioturbation index", "Dominant lithology",
                    "Grain size", "Sand %")
MARKOV_DIRECTIONS = ("Upward (lower bed to the bed above)", "Downward (upper bed to the bed below)")
MARKOV_MATRICES = ("Observed counts", "Transition probabilities", "Expected probabilities (if random)",
                   "Difference (observed - expected)", "Residuals (z)")
ARROW_RULES = ("More often than random (observed > expected)", "Significant only (z of 1.96 or more, seen 3+ times)",
               "Every observed transition")
MARKOV_BRIDGES = BRIDGE_CHOICES
Z_SIG = 1.96                              # about 95 %
MIN_SIG_COUNT = 3                         # fewer observed transitions are never called significant


def chi2_sf(x, df):
    """P(chi-square with df degrees of freedom >= x): the regularized upper incomplete gamma
    function (series / continued fraction, as in Numerical Recipes), so no scipy is needed."""
    if df <= 0:
        return float("nan")
    a, x = df / 2.0, x / 2.0
    if x <= 0:
        return 1.0
    lead = math.exp(-x + a * math.log(x) - math.lgamma(a))
    if x < a + 1:
        ap, s = a, 1.0 / a
        d = s
        for _ in range(1000):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-14:
                break
        return max(0.0, 1.0 - s * lead)
    tiny = 1e-300
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-14:
            break
    return lead * h


def quasi_independence(obs):
    """Expected transition counts if beds followed each other at random, given that a bed is never
    followed by its own class (zero diagonal): iterative proportional fitting to the observed row and
    column totals (Goodman 1968; Powers & Easterling 1982)."""
    n = len(obs)
    rt = [sum(r) for r in obs]
    ct = [sum(obs[i][j] for i in range(n)) for j in range(n)]
    e = [[0.0 if i == j or not rt[i] or not ct[j] else 1.0 for j in range(n)] for i in range(n)]
    for _ in range(2000):
        for i in range(n):
            s = sum(e[i])
            if s:
                e[i] = [v * rt[i] / s for v in e[i]]
        worst = 0.0
        for j in range(n):
            s = sum(e[i][j] for i in range(n))
            if s:
                for i in range(n):
                    e[i][j] *= ct[j] / s
        for i in range(n):
            worst = max(worst, abs(sum(e[i]) - rt[i]))
        if worst < 1e-9:
            break
    return e


class MarkovWindow:
    """Transition matrix and Markov (facies relationship) diagram of bed-to-bed changes."""
    def __init__(self, app):
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        self.app, self.rows, self.unit = app, app.rows, app.unit
        sch = app.scheme if app.scheme and app.scheme.get("accepted") else None
        self.scheme = sch
        self.dmin, self.dmax = self.rows[0]["depth_top"], max(r["depth_bottom"] for r in self.rows)

        win = self.win = tk.Toplevel(app.root)
        win.title(f"Markov analysis - {os.path.basename(app.project)}")
        win.geometry(f"{win.winfo_screenwidth() - 40}x{win.winfo_screenheight() - 90}+10+10")
        bar = tk.Frame(win)
        bar.pack(fill=tk.X, padx=10, pady=(10, 2))
        self.var = tk.StringVar(value=MARKOV_VARIABLES[0] if sch else "Process class")
        self.dirn = tk.StringVar(value=MARKOV_DIRECTIONS[0])
        self.mat = tk.StringVar(value=MARKOV_MATRICES[1])
        self.rule = tk.StringVar(value=ARROW_RULES[0])
        self.bridge = tk.StringVar(value=MARKOV_BRIDGES[0])
        for label, v, vals, w in (("Classes:", self.var, MARKOV_VARIABLES, 18),
                                  ("Direction:", self.dirn, MARKOV_DIRECTIONS, 32),
                                  ("Matrix:", self.mat, MARKOV_MATRICES, 30),
                                  ("Arrows:", self.rule, ARROW_RULES, 40)):
            tk.Label(bar, text=label).pack(side=tk.LEFT, padx=(8, 2))
            cb = ttk.Combobox(bar, textvariable=v, values=vals, state="readonly", width=w)
            cb.pack(side=tk.LEFT)
            cb.bind("<<ComboboxSelected>>", lambda e: self.update())
        bar2 = tk.Frame(win)
        bar2.pack(fill=tk.X, padx=10, pady=2)
        self.top_v = tk.StringVar(value=f"{self.dmin:.2f}")
        self.base_v = tk.StringVar(value=f"{self.dmax:.2f}")
        tk.Label(bar2, text=f"Interval  top ({self.unit})").pack(side=tk.LEFT, padx=(8, 2))
        te = tk.Entry(bar2, textvariable=self.top_v, width=9)
        te.pack(side=tk.LEFT)
        tk.Label(bar2, text=f"base ({self.unit})").pack(side=tk.LEFT, padx=(8, 2))
        be = tk.Entry(bar2, textvariable=self.base_v, width=9)
        be.pack(side=tk.LEFT)
        for e in (te, be):
            e.bind("<Return>", lambda ev: self.update())
        tk.Button(bar2, text="Apply", width=8, command=self.update).pack(side=tk.LEFT, padx=6)
        tk.Button(bar2, text="Whole core", width=10, command=self.whole).pack(side=tk.LEFT)
        tk.Label(bar2, text="Bridge gaps:").pack(side=tk.LEFT, padx=(16, 2))
        cb = ttk.Combobox(bar2, textvariable=self.bridge, values=MARKOV_BRIDGES, state="readonly", width=28)
        cb.pack(side=tk.LEFT)
        cb.bind("<<ComboboxSelected>>", lambda e: self.update())
        tk.Button(bar2, text="Save table (CSV)", width=16, command=self.save_csv).pack(side=tk.RIGHT, padx=4)
        tk.Button(bar2, text="Save chart (PNG / PDF) ...", width=22, command=self.save_png).pack(side=tk.RIGHT, padx=4)

        self.stats = tk.Label(win, text="", anchor="w", justify="left", fg=TEXT)
        self.stats.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=(0, 10))
        self.stats.bind("<Configure>", lambda e: self.stats.config(wraplength=max(300, e.width - 10)))
        self.hover = tk.Label(win, text="Point at a matrix cell for its numbers.", fg=MUTED, anchor="w")
        self.hover.pack(side=tk.BOTTOM, fill=tk.X, padx=12)
        self.fig = Figure(figsize=(12, 6), dpi=96)
        self.fig.patch.set_facecolor("white")
        self.mpl = FigureCanvasTkAgg(self.fig, master=win)
        self.mpl.get_tk_widget().config(width=400, height=300)
        self.mpl.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10)
        self.mpl.mpl_connect("motion_notify_event", self.on_hover)
        self.update()

    # ----- data -----
    def classes(self):
        """(class of a core row or None, class order, colours, names) for the chosen variable."""
        v, na = self.var.get(), core_welllogs.NA
        if v == "Facies":
            if not self.scheme:
                return None, [], {}, {}
            fac = self.scheme["facies"]
            asg = self.scheme["assignments"]
            codes = {f["code"] for f in fac}
            return (lambda r: asg.get(r["tile_file"]) if asg.get(r["tile_file"]) in codes else None,
                    [f["code"] for f in fac], {f["code"]: f.get("colour") or "#999999" for f in fac},
                    {f["code"]: f["name"] for f in fac})
        if v == "E-facies":                # imported e-facies: each tile gets the one covering most of it
            ef = core_welllogs.load_e_facies(self.app.project)
            if not ef:
                return None, [], {}, {}
            at = core_efacies.tile_e_facies(self.rows, ef, core_welllogs.load_settings(self.app.project))
            col, nm = ef.get("colours", {}), ef.get("names", {})
            return ((lambda r: None if at.get(r["tile_file"], (na,))[0] in (na, None, "") else
                     at[r["tile_file"]][0]),
                    list(col), {c: col.get(c, "#999999") for c in col}, {c: nm.get(c) or c for c in col})
        if v == "Process class":
            pc = core_welllogs.PROCESS_COLOURS

            def f(r):
                c = core_welllogs.process_class(str(r.get("ainsworth_code") or ""))
                return None if c == na else c
            return f, list(pc), dict(pc), {c: process_name(c) for c in pc}
        if v == "Biofacies":
            bc = core_welllogs.BIOFACIES_COLOURS
            return ((lambda r: r.get("biofacies") if r.get("biofacies") in bc else None),
                    list(bc), dict(bc), {c: biofacies_name(c) for c in bc})
        if v == "Bioturbation index":
            names = [f"BI {n}" for n in range(7)]

            def f(r):
                c = bi_class(r.get("bioturbation_index"))
                return None if c == na else c
            return f, names, dict(zip(names, BI_COLOURS)), dict(zip(names, BI_WORDS))
        if v in ("Grain size", "Sand %"):          # half-phi codes ("?" ignored) / sand % to the nearest 10
            grain = v == "Grain size"
            col = core_welllogs.GRAIN_COLOURS if grain else core_welllogs.SAND_COLOURS
            to_class = core_welllogs.grain_class if grain else core_welllogs.sand_class

            def f(r):
                c = to_class(r.get("grain_size" if grain else "sand_percent"))
                return None if c == na else c
            return f, list(col), dict(col), {c: c for c in col}
        lc = core_welllogs.LITHOLOGY_COLOURS

        def f(r):
            c = str(r.get("dominant_lithology") or "").strip().lower()
            return c if c and c != na else None
        return f, list(lc), dict(lc), {c: c for c in lc}

    def beds(self, cls, a, b, bridge=0):
        """Beds (top, base, class) inside a-b, in sequences (see bed_sequences); sets self.n_bridged."""
        seqs, self.n_bridged = bed_sequences(self.rows, cls, a, b, bridge)
        return seqs

    def bridge_tiles(self):
        return bridge_tiles(self.bridge.get())

    def whole(self):
        self.top_v.set(f"{self.dmin:.2f}")
        self.base_v.set(f"{self.dmax:.2f}")
        self.update()

    def compute(self):
        try:
            a, b = float(self.top_v.get()), float(self.base_v.get())
        except ValueError:
            a, b = self.dmin, self.dmax
        if b <= a:
            a, b = self.dmin, self.dmax
        self.a, self.b = a, b
        cls, order, colours, names = self.classes()
        self.order_all, self.colours, self.names = order, colours, names
        if cls is None:
            self.seqs, self.cats, self.n_bridged = [], [], 0
            return
        self.seqs = self.beds(cls, a, b, self.bridge_tiles())
        up = self.dirn.get() == MARKOV_DIRECTIONS[0]
        pairs = []
        for s in self.seqs:               # beds are listed top first
            for upper, lower in zip(s, s[1:]):
                pairs.append((lower[2], upper[2]) if up else (upper[2], lower[2]))
        self.pairs = pairs
        used = {c for p in pairs for c in p}
        self.cats = [c for c in order if c in used] + sorted(used - set(order))
        n = len(self.cats)
        ix = {c: i for i, c in enumerate(self.cats)}
        o = [[0] * n for _ in range(n)]
        for f, t in pairs:
            o[ix[f]][ix[t]] += 1
        self.obs = o
        self.rt = [sum(r) for r in o]
        self.exp = quasi_independence(o)
        self.p = [[o[i][j] / self.rt[i] if self.rt[i] else 0 for j in range(n)] for i in range(n)]
        self.pe = [[self.exp[i][j] / self.rt[i] if self.rt[i] else 0 for j in range(n)] for i in range(n)]
        self.z = [[(o[i][j] - self.exp[i][j]) / math.sqrt(self.exp[i][j]) if self.exp[i][j] > 1e-12 else 0
                   for j in range(n)] for i in range(n)]
        ct = [sum(o[i][j] for i in range(n)) for j in range(n)]
        cells = [(i, j) for i in range(n) for j in range(n) if i != j and self.rt[i] and ct[j]]
        self.chi2 = sum((o[i][j] - self.exp[i][j]) ** 2 / self.exp[i][j] for i, j in cells if self.exp[i][j] > 1e-12)
        nr, nc = sum(1 for v in self.rt if v), sum(1 for v in ct if v)
        self.df = len(cells) - (nr + nc - 1)
        self.pval = chi2_sf(self.chi2, self.df) if self.df > 0 else float("nan")
        self.small = sum(1 for i, j in cells if self.exp[i][j] < 5)
        self.ncells = len(cells)

    # ----- drawing -----
    def update(self):
        self.compute()
        self.fig.clf()
        self.hover_cells = None
        if not self.cats or len(self.pairs) < 2:
            if self.var.get() == "Facies" and not self.scheme:
                why = "No accepted facies scheme yet (Step 9, block 2)."
            elif self.var.get() == "E-facies" and not core_welllogs.load_e_facies(self.app.project):
                why = "No e-facies imported yet (display 6, E-facies QC: \"Import / remove e-facies ...\")."
            else:
                why = "Fewer than two bed-to-bed transitions in this interval for these classes."
            self.fig.text(0.5, 0.5, why, ha="center", va="center", color=MUTED, fontsize=12)
            self.stats.config(text="")
            self.mpl.draw_idle()
            return
        self.draw_matrix(self.fig.add_axes([0.07, 0.17, 0.40, 0.72]))
        self.draw_diagram(self.fig.add_axes([0.53, 0.03, 0.45, 0.90]))
        nb = sum(len(s) for s in self.seqs)
        up = "upward" if self.dirn.get() == MARKOV_DIRECTIONS[0] else "downward"
        txt = (f"{self.var.get()},  {self.a:.2f} - {self.b:.2f} {self.unit}:  {nb} beds in {len(self.seqs)} unbroken "
               f"run(s),  {len(self.pairs)} {up} transitions between {len(self.cats)} classes"
               + (f",  {self.n_bridged} gap(s) of up to {self.bridge_tiles()} tile(s) bridged" if self.bridge_tiles()
                  else "") + ".   ")
        if self.df > 0:
            sig = ("the order of beds is NOT random (p < 0.05): some transitions are preferred"
                   if self.pval < 0.05 else "the order cannot be told apart from random at the 95% level")
            txt += f"Chi-square {self.chi2:.1f}, df {self.df}, p = {self.pval:.3g}:  {sig}."
            if self.small > self.ncells / 5:
                txt += (f"   Caution: {self.small} of {self.ncells} expected counts are below 5, so the test is "
                        "rough; use a longer interval or fewer classes.")
        else:
            txt += "Too few classes for a chi-square test (needs at least 3 with transitions both in and out)."
        txt += ("   Beds = runs of touching tiles of one class; gaps, empty/skipped tiles and tiles without a "
                "class break the sequence" + (" unless bridged (a bridged gap between beds of one class makes them "
                "one bed)" if self.bridge_tiles() else "") + ". 'Expected' = random order given how often each class occurs, "
                "with no bed followed by its own class.")
        self.stats.config(text=txt)
        self.mpl.draw_idle()

    def matrix_values(self):
        m = self.mat.get()
        n = len(self.cats)
        if m == MARKOV_MATRICES[0]:
            return self.obs, "Blues", None, lambda v: f"{v:d}"
        if m == MARKOV_MATRICES[1]:
            return self.p, "Blues", (0, 1), lambda v: f"{v:.2f}"
        if m == MARKOV_MATRICES[2]:
            return self.pe, "Blues", (0, 1), lambda v: f"{v:.2f}"
        if m == MARKOV_MATRICES[3]:
            d = [[self.p[i][j] - self.pe[i][j] for j in range(n)] for i in range(n)]
            top = max([abs(v) for r in d for v in r] + [0.05])
            return d, "RdBu_r", (-top, top), lambda v: f"{v:+.2f}"
        top = max([abs(v) for r in self.z for v in r] + [Z_SIG])
        return self.z, "RdBu_r", (-top, top), lambda v: f"{v:+.1f}"

    def draw_matrix(self, ax):
        import numpy as np
        import matplotlib
        from matplotlib.patches import Rectangle
        vals, cmap, lim, fmt = self.matrix_values()
        n = len(self.cats)
        arr = np.array(vals, dtype=float)
        shown = np.ma.masked_array(arr, mask=np.eye(n, dtype=bool))
        vmin, vmax = lim if lim else (0, max(1, arr.max()))
        edges = np.arange(n + 1) - 0.5            # cells as vector squares (sharp in a PDF), centred on 0..n-1
        im = ax.pcolormesh(edges, edges, shown, cmap=cmap, vmin=vmin, vmax=vmax)
        ax.set_xlim(-0.5, n - 0.5)
        ax.set_ylim(n - 0.5, -0.5)                # first class at the top, as before
        ax.set_aspect("equal")
        norm_cmap = matplotlib.colormaps[cmap]
        for i in range(n):
            for j in range(n):
                if i == j:
                    ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, color="#eeeeee"))
                    ax.text(j, i, "-", ha="center", va="center", color=MUTED, fontsize=8)
                    continue
                v = vals[i][j]
                f = (v - vmin) / (vmax - vmin) if vmax > vmin else 0
                rgb = norm_cmap(min(1, max(0, f)))[:3]
                dark = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] < 0.55
                bold = self.sig(i, j)
                ax.text(j, i, fmt(v), ha="center", va="center", fontsize=8 if n <= 9 else 6.5,
                        color="white" if dark else TEXT, fontweight="bold" if bold else "normal")
        short = self.var.get() == "Dominant lithology"
        lab = [textwrap.shorten(c, 14, placeholder=".") if short else c for c in self.cats]
        ax.set_xticks(range(n), labels=lab, rotation=45 if short or n > 8 else 0, ha="right" if short or n > 8
                      else "center", fontsize=8.5)
        ax.set_yticks(range(n), labels=[f"{c}  (n={self.rt[i]})" for i, c in enumerate(lab)], fontsize=8.5)
        ax.tick_params(length=0)
        first, then = ("lower bed", "bed above") if self.dirn.get() == MARKOV_DIRECTIONS[0] else ("upper bed",
                                                                                                  "bed below")
        ax.set_ylabel(f"from ({first})", fontsize=9, color=MUTED)
        ax.set_xlabel(f"to ({then})", fontsize=9, color=MUTED)
        ax.set_title(self.mat.get() + "   (bold = significant: z of 1.96 or more, seen 3+ times)", fontsize=10,
                     color=TEXT, loc="left")
        for s in ax.spines.values():
            s.set_visible(False)
        self.fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02).ax.tick_params(labelsize=7.5)
        self.hover_cells = ax

    def sig(self, i, j):
        """A transition clearly more common than random: z of 1.96 or more and seen at least 3 times."""
        return self.z[i][j] >= Z_SIG and self.obs[i][j] >= MIN_SIG_COUNT

    def arrows(self):
        """Transitions to draw: [(i, j)] by the chosen rule."""
        n, rule = len(self.cats), self.rule.get()
        out = []
        for i in range(n):
            for j in range(n):
                if i == j or not self.obs[i][j]:
                    continue
                if rule == ARROW_RULES[0] and self.obs[i][j] <= self.exp[i][j]:
                    continue
                if rule == ARROW_RULES[1] and not self.sig(i, j):
                    continue
                out.append((i, j))
        return out

    def draw_diagram(self, ax):
        from matplotlib.patches import Circle, FancyArrowPatch
        n = len(self.cats)
        beds = {}
        for s in self.seqs:
            for _, _, c in s:
                beds[c] = beds.get(c, 0) + 1
        most = max(beds.values()) if beds else 1
        pos, rad = [], []
        for k, c in enumerate(self.cats):
            ang = math.pi / 2 - 2 * math.pi * k / n
            pos.append((math.cos(ang), math.sin(ang)))
            rad.append(0.08 + 0.09 * math.sqrt(beds.get(c, 0) / most))
        for i, j in self.arrows():
            (x1, y1), (x2, y2) = pos[i], pos[j]
            dx, dy = x2 - x1, y2 - y1
            L = math.hypot(dx, dy) or 1
            sx, sy = x1 + dx / L * (rad[i] + 0.02), y1 + dy / L * (rad[i] + 0.02)
            ex, ey = x2 - dx / L * (rad[j] + 0.03), y2 - dy / L * (rad[j] + 0.03)
            sig = self.sig(i, j)
            pr = self.p[i][j]
            col = "#1f1f1f" if sig else "#a0a0a0"
            ax.add_patch(FancyArrowPatch((sx, sy), (ex, ey), connectionstyle="arc3,rad=0.15",
                                         arrowstyle="-|>", mutation_scale=10 + 10 * pr, lw=0.8 + 5 * pr,
                                         color=col, zorder=2))
            mx, my = (sx + ex) / 2 + 0.5 * 0.15 * (ey - sy), (sy + ey) / 2 - 0.5 * 0.15 * (ex - sx)
            ax.text(mx, my, f"{pr:.2f}", fontsize=7.5, ha="center", va="center", color=TEXT if sig else MUTED,
                    zorder=4, bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.85))
        for k, c in enumerate(self.cats):
            col = self.colours.get(c, UNASSIGNED_COLOUR)
            ax.add_patch(Circle(pos[k], rad[k], fc=col, ec="#555555", lw=1, zorder=3))
            short = self.var.get() == "Dominant lithology"
            ax.text(*pos[k], textwrap.fill(c, 10) if short else c, ha="center", va="center", zorder=5,
                    fontsize=7 if short else 9, fontweight="bold", color=text_on(col))
        ax.set_xlim(-1.35, 1.35)
        ax.set_ylim(-1.3, 1.3)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(f"Markov diagram: {self.rule.get().lower()}\n"
                     "number = transition probability; dark = significant (z of 1.96 or more, seen 3+ times); "
                     "circle size = number of beds", fontsize=9, color=TEXT)

    def on_hover(self, e):
        ax = self.hover_cells
        if ax is None or e.inaxes is not ax or e.xdata is None:
            self.hover.config(text="Point at a matrix cell for its numbers.", fg=MUTED)
            return
        i, j = int(round(e.ydata)), int(round(e.xdata))
        n = len(self.cats)
        if not (0 <= i < n and 0 <= j < n) or i == j:
            return
        f, t = self.cats[i], self.cats[j]
        self.hover.config(fg=TEXT, text=(
            f"{f} ({self.names.get(f, f)})  ->  {t} ({self.names.get(t, t)}):   observed {self.obs[i][j]} of "
            f"{self.rt[i]}  (P = {self.p[i][j]:.2f}),   expected if random {self.exp[i][j]:.1f}  "
            f"(P = {self.pe[i][j]:.2f}),   z = {self.z[i][j]:+.2f}"))

    # ----- export -----
    def out_name(self, ext):
        v = self.var.get().lower().replace(" %", "_percent").replace(" ", "_")
        return os.path.join(self.app.project, SUMMARY_FOLDER_NAME, f"markov_{v}_{self.a:.2f}-{self.b:.2f}.{ext}")

    def save_png(self):
        stem = os.path.splitext(self.out_name("png"))[0]
        core_export.save_chart_dialog(self.win, self.fig, self.mpl, core_export._folder(self.app.project),
                                      os.path.basename(stem), "Save Markov chart")

    def save_csv(self):
        if not self.cats:
            return
        path = filedialog.asksaveasfilename(parent=self.win, initialfile=os.path.basename(self.out_name("csv")),
                                            initialdir=os.path.dirname(self.out_name("csv")),
                                            defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        n = len(self.cats)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["classes", self.var.get(), "direction", self.dirn.get()])
            w.writerow(["interval_top", f"{self.a:.2f}", "interval_base", f"{self.b:.2f}", "unit", self.unit])
            w.writerow(["bridge_gaps_tiles", self.bridge_tiles(), "gaps_bridged", self.n_bridged])
            w.writerow(["transitions", len(self.pairs), "chi_square", f"{self.chi2:.3f}", "df", self.df,
                        "p_value", f"{self.pval:.4g}"])
            sections = (("observed counts", self.obs, "{:d}"), ("transition probabilities", self.p, "{:.4f}"),
                        ("expected counts (random)", self.exp, "{:.3f}"),
                        ("expected probabilities (random)", self.pe, "{:.4f}"),
                        ("difference (observed - expected probability)",
                         [[self.p[i][j] - self.pe[i][j] for j in range(n)] for i in range(n)], "{:+.4f}"),
                        ("residuals z", self.z, "{:+.3f}"))
            for title, m, f in sections:
                w.writerow([])
                w.writerow([title + "  (rows = from, columns = to)"])
                w.writerow(["from \\ to"] + self.cats)
                for i, c in enumerate(self.cats):
                    w.writerow([c] + ["" if i == j else f.format(m[i][j]) for j in range(n)])
            w.writerow([])
            w.writerow(["bed sequence (top first)"])
            w.writerow(["run", f"top_{self.unit}", f"base_{self.unit}", "class"])
            for k, s in enumerate(self.seqs, 1):
                for top, base, c in s:
                    w.writerow([k, f"{top:.2f}", f"{base:.2f}", c])


# ---------------------------------------------------------------------------
# Home window of Step 9
# ---------------------------------------------------------------------------
class SummaryApp:
    def __init__(self, root, json_dir):
        self.root = root
        self.json_dir = json_dir
        self.project = os.path.dirname(os.path.normpath(json_dir))
        self.unit = core_ui.depth_unit(self.project)
        self._client = None
        self.paid = False
        self.rows = load_records(json_dir)
        self.scheme = load_scheme(self.project)

        root.title(f"Core Summary - {os.path.basename(self.project)}")
        tk.Label(root, text="Core Summary", font=("Arial", 16, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        self.info = tk.Label(root, text="", justify="left", anchor="w", font=("Consolas", 9))
        self.info.pack(fill=tk.X, padx=16, pady=6)
        tk.Button(root, text="Close", width=12, command=root.destroy).pack(side=tk.BOTTOM, pady=10)
        # the numbered blocks scroll (the list is longer than some screens)
        holder = tk.Frame(root)
        holder.pack(fill=tk.BOTH, expand=True)
        self.menu_cv = cv = tk.Canvas(holder, highlightthickness=0)
        sb = tk.Scrollbar(holder, command=cv.yview)
        cv.config(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        body = tk.Frame(cv)
        body_id = cv.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(body_id, width=e.width))

        def wheel(e):                     # only for the pointer over this window, not the log windows
            try:
                if e.widget.winfo_toplevel() is root and cv.yview() != (0.0, 1.0):
                    cv.yview_scroll(int(-e.delta / 120), "units")
            except (AttributeError, tk.TclError):
                pass
        root.bind_all("<MouseWheel>", wheel, add="+")

        def block(title, desc, btn_text, cmd):
            f = tk.LabelFrame(body, text=f" {title} ", font=("Arial", 11, "bold"), padx=10, pady=6)
            f.pack(fill=tk.X, padx=16, pady=4)
            tk.Label(f, text=desc, justify="left", wraplength=620, anchor="w").pack(fill=tk.X)
            b = tk.Button(f, text=btn_text, width=34, font=("Arial", 10, "bold"), command=cmd)
            b.pack(anchor="w", pady=(6, 0))
            return b
        chat_btn = block("1. Chat files (no API call)",
              "All tile records in one file plus a ready prompt, in the CoreSummary folder. Upload the .md file "
              "(and the .csv for numbers) to any AI chat, paste the prompt, then ask your own questions.",
              "Make chat files", self.chat_files)
        tk.Button(chat_btn.master, text="Make e-facies chat files", width=34,
                  command=self.efacies_files).pack(anchor="w", pady=(4, 0))
        tk.Button(chat_btn.master, text="Export redo comments", width=34,
                  command=self.redo_report).pack(anchor="w", pady=(4, 0))
        block("2. Define facies with Gemini",
              "Gemini proposes facies and assigns one to every core tile. Review and edit the list, resend "
              "with comments, then accept and choose colours.",
              "Define / review facies ...", self.open_review)
        self.log_btn = block("3. Facies log & proportions",
                             "Facies stripe log beside bar and pie charts of facies proportions by thickness, "
                             "for the whole core or any interval you choose.",
                             "Show facies log ...", self.open_log)
        self.csv_btn = tk.Button(self.log_btn.master, text="Export tile facies (CSV)", width=34,
                                 command=self.export_facies)
        self.csv_btn.pack(anchor="w", pady=(4, 0))
        block("4. Well logs vs core",
              "Import LAS or CSV well logs and show them beside the facies and core colour logs. Match core "
              "depths to log depths (shift or tie points); the log values are added to the chat files. Point data "
              "(porosity / permeability, grain size ...) can be added on core or log depths.",
              "Well logs ...", self.open_logs)
        block("5. Facies signatures",
              "Histograms, violin plots, crossplots and Jeffries-Matusita (JM) separability of the log and point values by facies, lithology, biofacies, process "
              "class, grain size or sand %, with statistics per group and a training table for facies prediction. Uses the curves and "
              "depth shift of display 4.",
              "Facies signatures ...", self.open_signatures)
        block("6. E-facies QC",
              "Compare imported e-facies (defined in a chat or elsewhere) with the core facies: cross-table, "
              "expected-facies scorecard (share expected, share captured, enrichment), bed-edge test and "
              "agreement by confidence. The e-facies also show in display 7 and as a group in display 5.",
              "E-facies QC ...", self.open_efacies)
        block("7. Facies, BI & process logs",
              "Core colour, facies, e-facies (if imported), bioturbation index, process code and biofacies logs side "
              "by side, with a pie chart of each for the whole core or any interval. Works without a facies scheme too.",
              "Facies, BI & process logs ...", self.open_multi)
        block("8. Ichnological diversity log",
              "Core colour, facies and sand % (with fining- and coarsening-upward triangles) beside the number "
              "of ichnogenera per tile and a column of occurrences for every genus.",
              "Ichnological diversity log ...", self.open_ichno)
        block("9. Markov analysis",
              "Which beds follow which: transition matrix, test against a random order, and a Markov "
              "(facies relationship) diagram, for facies, e-facies, process class, biofacies, BI, lithology, grain size or sand %.",
              "Markov analysis ...", self.open_markov)
        block("10. Entropy & Lempel-Ziv",
              "How mixed and how ordered the beds are: moving-window Shannon entropy and Lempel-Ziv complexity "
              "tracks, Hattori entropy per class, and a test of the bed order against random restacking.",
              "Entropy & Lempel-Ziv ...", self.open_entropy)
        # window size: wide enough for the blocks, as tall as fits the screen
        root.update_idletasks()
        cv.config(width=body.winfo_reqwidth(), height=min(body.winfo_reqheight(),
                                                          root.winfo_screenheight() - 300))
        self.refresh()

    def client(self):
        if self._client is None:
            self._client = interpreter.make_client()
            self.paid = interpreter.starts_paid()
        return self._client

    def use_paid(self):
        """Switch Step 9's Gemini calls to the paid key (until the program is closed)."""
        self._client = interpreter.make_client(paid=True)
        self.paid = True

    def refresh(self):
        core = [r for r in self.rows if r["status"] == "core"]
        n_unrev = sum(r["reviewed"] == "no" for r in self.rows)
        lines = [f"Project:  {self.project}",
                 f"Records:  {len(self.rows)} tiles ({len(core)} core), "
                 f"{self.rows[0]['depth_top']:.2f} - {self.rows[-1]['depth_bottom']:.2f} {self.unit}, "
                 f"{n_unrev} not reviewed"]
        s = self.scheme
        if s:
            new = sum(1 for r in core if r["tile_file"] not in s.get("assignments", {}))
            lines.append(f"Facies:   {len(s.get('facies', []))} facies, "
                         f"{'ACCEPTED' if s.get('accepted') else 'draft (not accepted yet)'}, saved "
                         f"{s.get('saved_at', '?')}" + (f";  {new} newer core tile(s) not classified" if new else ""))
        else:
            lines.append("Facies:   none defined yet")
        self.info.config(text="\n".join(lines))
        ok = "normal" if s and s.get("accepted") else "disabled"
        self.log_btn.config(state=ok)
        self.csv_btn.config(state=ok)

    def export_facies(self):
        self.scheme = load_scheme(self.project)
        if not (self.scheme and self.scheme.get("accepted")):
            return
        path = write_facies_csv(self.rows, self.project, self.scheme)
        if messagebox.askyesno("Tile facies", f"Every tile's facies saved as new columns (facies_code, "
                               f"facies_name, facies_colour, assigned_by) in a copy of the tile records:\n\n"
                               f"{path}\n\nOpen the folder?"):
            os.startfile(os.path.dirname(path))

    def chat_files(self):
        md, csv_path, prompt = make_chat_files(self.rows, self.project, self.unit, self.scheme)
        if messagebox.askyesno("Chat files", f"Written to {os.path.dirname(md)}:\n\n  {os.path.basename(md)}"
                               f"   (upload this)\n  {os.path.basename(csv_path)}\n  {os.path.basename(prompt)}"
                               "   (paste this)\n\nOpen the folder?"):
            os.startfile(os.path.dirname(md))

    def efacies_files(self):
        self.scheme = load_scheme(self.project)
        try:
            csv_path, prompt, n = make_efacies_files(self.rows, self.project, self.unit, self.scheme)
        except Exception as e:
            messagebox.showerror("E-facies chat files", f"Could not write them:\n{e}")
            return
        warn = ("" if n else "\n\nNo log curves are shown in display 4 yet, so the table has no log values: "
                "set up the curves there first.")
        if not (self.scheme and self.scheme.get("accepted")):
            where = scheme_path(self.project)
            why = ("is not accepted yet (block 2)" if self.scheme else
                   f"was not found - the program looks for it at\n{where}")
            if not messagebox.askyesno("E-facies chat files", f"The facies scheme {why}.\n\nThe files were written "
                                       "WITHOUT facies codes (facies_code / facies_name are empty and the prompt has "
                                       "no facies list).\n\nShow them anyway?", icon="warning"):
                return
        if messagebox.askyesno("E-facies chat files", f"Written to {os.path.dirname(csv_path)}:\n\n  "
                               f"{os.path.basename(csv_path)}   (upload this: facies, description fields and {n} "
                               f"log curves per tile)\n  {os.path.basename(prompt)}   (paste this, edit as you "
                               f"like)\n\nThe facies criteria are in the prompt. Optional: also upload "
                               f"{os.path.basename(self.project.rstrip(os.sep))}_tile_records.md for the full "
                               f"descriptions.{warn}\n\nThe chat's E-Facies_LOAD.csv can then be imported in "
                               f"display 6 (E-facies QC).\n\nOpen the folder?"):
            os.startfile(os.path.dirname(csv_path))

    def redo_report(self):
        md, csv_path, n, tiles = write_redo_report(self.json_dir, self.project, self.unit)
        if messagebox.askyesno("Redo comments", f"{n} redo(s) on {tiles} tile(s), written to "
                               f"{os.path.dirname(md)}:\n\n  {os.path.basename(md)}   (easy reading)\n  "
                               f"{os.path.basename(csv_path)}   (spreadsheet)\n\nOpen the folder?"):
            os.startfile(os.path.dirname(md))

    def open_review(self):
        try:
            self.client()
        except Exception as e:
            messagebox.showerror("Gemini", f"Cannot start Gemini:\n{e}")
            return
        FaciesReviewWindow(self)

    def open_logs(self):
        self.scheme = load_scheme(self.project)
        core_welllogs.WellLogWindow(self.root, self.project, self.rows, self.scheme, self.unit)

    def open_signatures(self):
        self.scheme = load_scheme(self.project)
        core_welllogs.SignatureWindow(self.root, self.project, self.rows, self.scheme, self.unit)

    def open_log(self):
        self.scheme = load_scheme(self.project)
        if not (self.scheme and self.scheme.get("accepted")):
            return
        FaciesLogWindow(self)

    def open_multi(self):
        self.scheme = load_scheme(self.project)
        FaciesLogWindow(self, mode="multi")

    def open_ichno(self):
        self.scheme = load_scheme(self.project)
        FaciesLogWindow(self, mode="ichno")

    def open_markov(self):
        self.scheme = load_scheme(self.project)
        MarkovWindow(self)

    def open_efacies(self):
        self.scheme = load_scheme(self.project)
        core_efacies.EFaciesQCWindow(self)

    def open_entropy(self):
        self.scheme = load_scheme(self.project)
        FaciesLogWindow(self, mode="entropy")


SPLASH_TITLE = "Core summary: facies and chat files"
SPLASH_TEXT = """
This step looks at all your saved tiles together.

1. Chat files
One file with every tile's description (sorted by depth, gaps marked) and a ready prompt, in the project's CoreSummary folder. Upload them to any AI chat (Claude, Gemini, ChatGPT ...) for a summary, interpretation and facies proportions, and ask your own follow-up questions. Chat use does not spend your Gemini API allowance.
"Make e-facies chat files" writes a table of every core tile (facies, the main description fields and the well-log values averaged over the tile) and a starting prompt for defining e-facies from the logs in a chat (Claude, Gemini ...): ordered log rules, a probability for each tile, a check against the core facies, and an E-Facies_LOAD.csv to import back in display 6. Set up the log curves in display 4 first.
"Export redo comments" lists every Redo Analysis saved in the records, by tile number and depth: the reviewer's comment, Gemini's answer before and after it, and what was finally saved (.md to read, .csv for a spreadsheet). Useful for collecting feedback from other reviewers' projects.

2. Define facies (Gemini)
Gemini proposes a facies scheme and puts every core tile in a facies. You check the list: edit, add or delete facies, move tiles by hand, add comments and resend. When you accept, you choose a colour for each facies.

3. Facies log and proportions
A scrolling facies log next to a bar chart and a pie chart of facies proportions by thickness. Pick any depth interval (type it, use the sliders, or drag on the log) and the charts and table update. Save the charts as a picture and the numbers as a CSV file. "Export tile facies (CSV)" saves a copy of the tile records table with each tile's facies in new columns (also written automatically when you accept a scheme).

4. Well logs vs core
Import LAS or CSV well logs (the whole log, or only a depth range) and show them as tracks beside the facies log and a core colour log made from the photos. Set each track's range, clip the view to the cored intervals, and match core depths to log depths with a single shift or with tie points (click them, or import them from a CSV file of core depth and log depth or shift). The log values for every tile are then added to the chat files.
"Import point data ..." adds measurements made at single depths (porosity and permeability plugs, grain size, any numbers with a depth) from a CSV file. Choose the depth column and its unit, and whether the depths are core depths (the points move with the core) or log depths. Points can be drawn as dots or a line, with a range bar: from one width column (half of it each side of the point) or from a low and a high column (for ranges that are not even about the value).
Two logs are made automatically from the tile descriptions: CORE_GS, the typical grain size in phi with a bar from the finest to the coarsest size (coarser to the right), and CORE_SAND, the sand %. They have one value per tile and follow every edit made in Step 5. Use "Curves ..." to hide them or change their scale, colour or order. They can also be plotted in display 5, and are used like any other log: in the CSV exports, the chat and e-facies files, the JM distance, the training table and the Crossover viewer. Exports have CORE_GS with its CORE_GS_FINEST and CORE_GS_COARSEST columns (phi), and CORE_SAND ("Export all log values" gives every log depth the value of the tile it falls in). They exist only where there is core.

5. Facies signatures
Histograms, violin plots (the shape of each group's values, with P10, P25, P50, P75 and P90 marked) and crossplots of any log or point data, grouped by facies, dominant lithology, biofacies, process class, grain size (half-phi; the "?" of unchecked estimates is ignored) or sand % (nearest 10), with a table of mean, P10, P50 and P90 per group. "JM distance" shows how cleanly each pair of groups separates in the multi-curve log space (Jeffries-Matusita, 0-2: below 1.0 poor, 1.0-1.9 partial, 1.9+ good), using the curves ticked in "JM curves ..." (z-scored, log10 first for log-scale curves), with each curve's separation alone beside it; "Save statistics" then saves the JM matrix. "E-facies ..." imports e-facies defined elsewhere (a CSV of depth, e-facies code and, optionally, probability and name; core or log depths; each depth the top of an interval or the centre of a sample) and adds "E-facies" to Group by and to the training table. "Export training table" saves every sample with its facies and all curves, for predicting facies from logs. It uses the curves and depth shift saved in display 4; press "Reload logs" after changing them.

6. E-facies QC
Compares e-facies (electrofacies defined outside this program, for example in an AI chat where you can question the result) with the core facies. Import them with "Import / remove e-facies ..." (also in display 5): a CSV of depth, e-facies code and, optionally, probability and name. Each core tile gets the e-facies that covers most of it; tiles with no facies, an e-facies of NA, or a facies you leave out (rubble, core damage) are not counted.
Cross-table: tiles of each e-facies in each core facies, as counts, row % (what the core is when the logs say this e-facies) or column % (where each core facies goes).
Expected facies & scorecard: tick the core facies each e-facies should match. For each e-facies: the share of it that is an expected facies, the share of the expected facies it captures, and the enrichment over background (1 = no better than chance). The bed-edge test counts off-target tiles lying directly next to an expected-facies tile and compares that with the same share for the whole core: a much higher share points to depth mismatch or log resolution at bed boundaries rather than a wrong e-facies. "Suggest" buttons fill in expected facies and lithology classes from the data (chosen after the fact, so check them).
Confidence: tiles in High / Medium / Low probability bands (limits adjustable) and, for each band, how often the core is an expected facies and how often the e-facies' sand / heterolithic / mud class matches the tile's dominant lithology.
Names & notes: a short name for each e-facies (shown beside its code everywhere) and a note for later reference (the chat's verdict, the log rule, what to check), plus general notes for the run. "Paste from chat ..." fills them from a table copied out of the chat (first cell "EF4 Clean sand", last cell the verdict).
Save the tables, a table of every tile, or the charts. The choices, names and notes are kept with the e-facies (WellLogs/e_facies.json); when you import a new e-facies file you are asked whether to keep them (only if the codes mean the same thing - a new chat run may number its e-facies differently).

7. Facies, BI & process logs
A core colour stripe (from the photos) and four logs side by side: facies, bioturbation index (a line at the middle of each tile's range, with the range shaded), process code class (codes marked "?" are hatched) and biofacies. With imported e-facies, an e-facies column follows the facies: paler where the probability is low, with a red edge on off-target tiles (see display 6). Pie charts show the share of each, by thickness, for the whole core or the interval you choose; the table gives thickness, % of described core and number of tiles for every class.

8. Ichnological diversity log
Core colour (from the photos), facies and sand % logs beside the number of ichnogenera named in each tile and one column per genus (a dot where it is named: darker = more confident). Triangles show sand % trends: blue = fining-upward, red = coarsening-upward; set how big a change counts as a trend. Charts show how often each genus occurs and how many genera tiles hold, for any interval.

9. Markov analysis
Which beds tend to follow which. Touching tiles of one class make a bed; the window counts the changes from each bed to the next (upward by default) in a transition matrix, compares them with a random order (chi-square test) and draws a Markov diagram with arrows for the preferred transitions. "Bridge gaps" (off by default) lets a hole of up to 1 or 2 tiles - rubble or other tiles without a class, empty or skipped tiles, or missing core, counted in typical tile lengths - be crossed: the beds either side are then counted as following each other, or as one bed if they are of the same class. Use it where short holes hide nothing important; a gap can hide a bed, so compare with the setting off. Works for facies, imported e-facies (each tile takes the e-facies covering most of it; NA tiles break the sequence), process class, biofacies, BI, dominant lithology, grain size (half-phi; the "?" of unchecked estimates is ignored) or sand % (nearest 10), over the whole core or any interval.

10. Entropy & Lempel-Ziv
How mixed and how ordered the beds are. Tracks beside the class log show, in a moving window, Shannon entropy (0 = one class, 1 = all classes equally common) and the Lempel-Ziv ratio (the bed order's complexity divided by that of the same beds restacked at random: 1 = random, lower = ordered or repetitive). For any interval: Hattori entropy of each class (how predictable the bed above and below it is) and a test of the bed order against 200 random restackings. "Bridge gaps" (off by default) works as in the Markov window: holes of up to 1 or 2 tiles do not break the bed sequence in the interval numbers (the tracks are not affected).

Saving pictures
"Save charts / chart (PNG / PDF)" in displays 3, 5, 6 and 8-10: PDF is vector (sharp at any zoom, editable in Illustrator or Inkscape); set the width and height first (Square, 4:3 ... or your own) for a different shape. "Save log ..." (displays 3, 7, 8, 10) and "Save picture" (display 4) save the log itself, the whole core or a depth range, as one long page or as pages of so many ft / m, each page with a title line and the column header and scales on top.
"""


def main():
    if not core_ui.show_splash(__file__, SPLASH_TITLE, SPLASH_TEXT):
        return
    root = tk.Tk()
    root.withdraw()
    json_dir = core_ui.ask_folder("Select the CorePhotoJSON folder (saved tile records)", "CorePhotoJSON",
                                  ("Tile records", "*.json"))
    if not json_dir:
        root.destroy()
        return
    if not glob.glob(os.path.join(json_dir, "*.json")):
        messagebox.showerror("Core Summary", "No tile records (.json) in that folder.")
        root.destroy()
        return
    root.deiconify()
    SummaryApp(root, json_dir)
    root.mainloop()


if __name__ == "__main__":
    main()
