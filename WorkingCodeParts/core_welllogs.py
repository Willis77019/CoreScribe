# coding: utf-8
"""
=============================================================================
Core Well Logs   (helper - opened from Step 9, Core Summary)
=============================================================================
Description:
    Puts wireline / well logs beside the core.

    Import   LAS files (versions 1.2 and 2.0, wrapped or not) or CSV files
             (a depth column plus one or more value columns, e.g. x,z or
             DEPTH,GR,RHOB). Imported files are copied into
             <project>/WellLogs/ so the project carries its own logs: the
             whole log, or only a depth range you type at import.
             "Trim depths ..." cuts logs that are already in the project.
             The original files are never changed.
    Points   "Import point data ..." loads measurements made at single depths
             (porosity / permeability plugs, grain size, XRD ...) from any
             CSV / TXT table: choose the depth column and its unit, whether
             the depths are CORE depths (the points move with the core when
             it is shifted) or LOG depths, and the columns to load. Drawn as
             dots and / or a line, with an optional bar between a low and a
             high column (a grain size range). Points are never interpolated:
             a tile or a signature sample only has a value where something was
             measured; several points are averaged (geometric mean for a
             curve with a log scale, such as permeability).
    Tile logs  CORE_GS and CORE_SAND are made automatically from the tile
             descriptions (nothing to import): the typical grain size in phi
             with a bar from the finest to the coarsest size, coarser to the
             right, and the sand %. One value per tile, at its middle, on
             core depths; the line breaks at missing core and at tiles
             without a value. They follow every edit made in Step 5. Scale,
             colour, name and order are set in "Curves ...". They are
             used like any other log: in the CSV exports, the chat and
             e-facies files, Facies signatures (JM distance and training
             table too) and the Crossover viewer. Exports have grain size as
             CORE_GS (phi) with _FINEST and _COARSEST columns. They only
             exist where there is core.
    Display  one track per chosen curve, each with its own min / max and an
             optional log scale (resistivity), beside the core facies log
             (if a facies scheme is accepted) and a core colour log made
             from the tile photos (one colour per inch, or per 2.5 cm in
             metre projects). CORE_L, the lightness of the core photos, is
             offered as a curve too: it usually tracks the gamma ray, which
             helps when matching core to log depths.
    View     "Cored intervals only, plus N of log above and below each":
             only the cored depths (with that much log context), long gaps
             shortened to a band - so several cores kilometres apart still
             sit close together. Or "Depth range" from / to (or Whole log);
             a very long range gets a smaller scale automatically, and a
             dense log is drawn as its min / max per pixel row so spikes
             are kept. "Go to cored interval" jumps to each core.
    Picture  "Save picture (PNG / PDF)": vector PDF or PNG, the whole log or a
             depth range, as one long page or pages of N ft / m, each with
             the track header on top (core_export.py).
    Shift    core depths rarely match log depths exactly. Either shift the
             core by one amount, or add tie points (click a feature on the
             core columns, then the same feature on a log track). Two or
             more tie points stretch the core between them, fixing
             differences between the core barrel and the logging tool.
             "Import ties ..." reads tie points from a CSV file: a core depth
             column with either a log depth column or a shift column.
    Export   the shown curves, averaged over every tile's (shifted) depth
             interval: written to CoreSummary/<project>_tile_logs.csv, and
             added to Step 9's chat files (.csv columns and .md lines) so an
             AI chat can use the log values too. CORE_L is exported as
             well when it is shown, and so are the tile logs.
    Crossover  "Crossover ..." opens a quick-look popup: two curves on one
             track, each with its own left / right edge (sliders or typed),
             Reverse and log scale, the space between them shaded in one
             colour where A is right of B and another where B is right of A,
             with the thickness of each. "Show N at a time" shows a window
             of that many ft / m, moved with the slider at the right (or the
             mouse wheel); the thicknesses are for the window shown. Opens on density and neutron (1.95-
             2.95 g/cc, 0.45 to -0.15) when both are loaded, so neutron to the
             right of density (gold) is the gas crossover. Zoom / pan toolbar;
             saves PNG / PDF. Continuous curves and tile logs (no point data).
    Export all  every continuous curve (shown or not) at full sampling, as
             in the project (trimmed, renamed, no-data removed), to
             CoreSummary/<project>_all_log_values.csv: DEPTH_<unit> (log
             depth), the curves, then CORE_DEPTH_<unit> (after the shift).
             The tile logs are added too (shown or not): each depth has the
             value of the tile it falls in, blank outside the core.
             Point data is left out. For making new curves (e.g. V-shale),
             which can be read back with Import LAS / CSV.

    Facies signatures (Step 9, display 5)   histograms (one panel per group, or overlaid),
             violins and crossplots of any curve, and a Jeffries-Matusita
             (JM) distance matrix (how cleanly each pair of groups
             separates in the multi-curve log space, with each curve alone
             beside it), grouped by facies, dominant lithology,
             biofacies, process class, grain size (half-phi, "?" ignored)
             or sand % (nearest 10), with P10 / P50 / P90 per group,
             and "Export training table": one row per log sample in the
             cored tiles with every grouping and every curve - ready for
             facies prediction from logs (machine learning or cut-offs).

    Settings (chosen curves, ranges, colours, shift, tie points) are saved
    in <project>/WellLogs/well_logs.json; the core colours are cached in
    <project>/WellLogs/core_colour.json.
=============================================================================
"""

import os
import re
import csv
import json
import shutil
import tempfile
import numpy as np
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser

import core_ui
import core_export

# ==========================================
# --- SETTINGS ---
# ==========================================
FOLDER_NAME = "WellLogs"                # in the project folder
SETTINGS_FILE = "well_logs.json"
COLOUR_CACHE_FILE = "core_colour.json"
TILES_FOLDER_NAME = "CorePhotoTiles"
SUMMARY_FOLDER_NAME = "CoreSummary"
PPU = 24                                # pixels per depth unit at the start (+/- in the window)
TRACK_W = 150                           # width of one curve track (pixels)
CORE_COL_W = 44                         # width of the facies and colour columns
DEPTH_W = 56                            # width of the depth scale
HEADER_H = 52                           # header above the tracks
GAP_BAND_PX = 34                        # clipped view: a long gap is drawn as a band this tall
GAP_TO_SCALE_MAX = 2.0                  # gaps up to this many depth units are drawn to scale
GAP_TOLERANCE = 0.005
UNCLIPPED_PAD = 0.05                    # depth-range view: default is the cored range plus this fraction
MAX_CANVAS_PX = 150000                  # taller views get a smaller scale (Tk and memory limits)
TRIM_MARGIN = {"ft": 150.0, "m": 50.0}  # import depth range: suggested log above and below the core
CORE_RUN_GAP = {"ft": 10.0, "m": 3.0}   # cored pieces closer than this are one cored interval (Go to list)
PHOTO_CROP = (0.2, 0.8)                 # core colour: middle part of the tile width only
CURVE_COLOURS = ["#1b7837", "#c51b7d", "#2166ac", "#e08214", "#542788", "#b2182b", "#35978f",
                 "#8c510a", "#4d4d4d", "#d6604d"]
COMMON_CURVES = ("GR", "SGR", "CGR", "SP", "RHOB", "RHOZ", "NPHI", "TNPH", "DT", "DTC", "PEF", "PE",
                 "ILD", "RT", "RD", "LLD", "AT90", "CALI", "HCAL")
RESISTIVITY = re.compile(r'^(IL[DM]|LL[DS]|R[TDSX]O?|RES|AT\d|AHT|M2R|MSFL|SFL|RILD|RILM|RLL)', re.I)
PERMEABILITY = re.compile(r'^(K|K[HV]|K_?(AIR|INF|MAX|90|H|V|KLINK\w*)|PERM\w*)(_.*)?$', re.I)
POINT_STYLES = ("Dots", "Dots + line", "Line")
# Logs made from the tile descriptions: kind -> name, unit, track left / right edge, colour, note
TILE_CURVES = {
    "grain": ("CORE_GS", "phi", 9.5, -3.0, "#a0522d", "typical grain size and range, from the tile descriptions"),
    "sand": ("CORE_SAND", "%", 0.0, 100.0, "#c79a00", "sand %, from the tile descriptions")}
# phi at the middle of each half-phi code (each half of silt is two phi wide; P and CL are
# open-ended, so they are drawn just beyond their limit)
GRAIN_PHI = {"P": -2.5, "Gc": -1.75, "Gf": -1.25, "vCc": -0.75, "vCf": -0.25, "Cc": 0.25, "Cf": 0.75,
             "Mc": 1.25, "Mf": 1.75, "Fc": 2.25, "Ff": 2.75, "vFc": 3.25, "vFf": 3.75, "Sc": 5.0, "Sf": 7.0,
             "CL": 9.0}
GRAIN_AXIS = (("CL", 8.75), ("Silt", 6.0), ("vF", 3.5), ("F", 2.5), ("M", 1.5), ("C", 0.5), ("vC", -0.5),
              ("G", -1.5), ("P", -2.5))     # class names under the grain size track's header
GRAIN_LIMITS = (8, 4, 3, 2, 1, 0, -1, -2)   # class boundaries (phi), the track's grid lines
POINT_R = 3                             # radius of a point-data dot (pixels)
UNIT_WORDS = {"M", "FT", "MD", "D", "%", "FRAC", "FRACTION", "V/V", "G/CC", "G/CM3", "PHI", "MM", "UM", "PPM",
              "WT%", "API", "GAPI", "OHMM", "DECIMAL", "PERCENT", "MPA", "PSI", "-"}
DEPTH_NAMES = ("DEPT", "DEPTH", "MD", "Z", "TVD", "TVDSS")
TEXT = "#222222"
MUTED = "#666666"
GRID = "#e6e6e6"
TIE_COLOUR = "#d00000"
LITHOLOGY_COLOURS = {                   # usual core-log colours; anything else is grey
    "sandstone": "#ffe14d", "muddy sandstone": "#e6c84a", "heterolithic sand-mud": "#c9b26b",
    "siltstone": "#b5a77a", "mudstone / shale": "#7d7d7d", "conglomerate": "#f2a541", "coal": "#1a1a1a",
    "lime mudstone": "#a9c8e8", "wackestone": "#8db6e0", "packstone": "#6a9fd6", "grainstone": "#4a86c8",
    "boundstone": "#2f6aa8", "rudstone / floatstone": "#5c7fb0", "dolostone": "#c27bc2", "marl": "#9fb8a0",
    "evaporite": "#f4b6c2", "chert": "#d9d9b0", "volcanic / tuff": "#c98f6a", "other": "#bdbdbd"}
# ==========================================

FT_UNITS = {"F", "FT", "FEET", "FOOT", "FT.", "'"}
M_UNITS = {"M", "METER", "METRE", "METERS", "METRES", "MTR"}


# ---------------------------------------------------------------------------
# Reading log files
# ---------------------------------------------------------------------------
def unit_of(text):
    """'FT' -> 'ft', 'M' -> 'm', anything else -> None."""
    t = (text or "").strip().upper()
    return "ft" if t in FT_UNITS else "m" if t in M_UNITS else None


def read_las(path):
    """LAS 1.2 / 2.0 -> {'depth': array, 'unit': 'ft'/'m'/None, 'curves': {name: (unit, array)}}."""
    section, null, curves, tokens, depth_unit = None, None, [], [], None
    with open(path, encoding="latin-1") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("~"):
                section = line[1:2].upper()
                continue
            if section == "A":
                tokens.extend(line.split())
                continue
            if section not in ("V", "W", "C"):
                continue
            mnem, dot, rest = line.partition(".")
            if not dot:
                continue
            unit = "" if rest[:1].isspace() else rest.split(None, 1)[0] if rest.strip() else ""
            rest = rest[len(unit):]
            data = rest.rpartition(":")[0].strip() if ":" in rest else rest.strip()
            mnem = mnem.strip().upper()
            if section == "V" and mnem == "VERS" and data.startswith("3"):
                raise ValueError("LAS 3.0 is not supported: save it as LAS 2.0, or as CSV.")
            elif section == "W" and mnem == "NULL":
                try:
                    null = float(data.split()[0])
                except (ValueError, IndexError):
                    pass
            elif section == "W" and mnem == "STRT":
                depth_unit = unit_of(unit)
            elif section == "C":
                curves.append((mnem, unit))
    if len(curves) < 2:
        raise ValueError("No curves found (the ~C section needs a depth and at least one log).")
    vals = _to_floats(tokens)
    n = len(curves)
    vals = vals[:len(vals) // n * n].reshape(-1, n)
    if not len(vals):
        raise ValueError("No data rows found in the ~A section.")
    if null is not None:
        vals[np.isclose(vals, null)] = np.nan
    vals[np.isclose(vals, -999.25)] = np.nan
    depth_unit = depth_unit or unit_of(curves[0][1])
    return {"depth": vals[:, 0], "unit": depth_unit,
            "curves": {name: (unit, vals[:, k]) for k, (name, unit) in enumerate(curves) if k > 0}}


def _to_floats(tokens):
    """Strings -> float array, fast; a token that is not a number becomes NaN."""
    try:
        return np.array(tokens, dtype=float)
    except ValueError:
        return np.array([_num(t) for t in tokens], float)


def _num(t):
    try:
        return float(t)
    except ValueError:
        return np.nan


def read_csv_log(path):
    """CSV / TXT: a depth column and value columns. With a header, the depth column is the one named
    DEPTH, DEPT, MD, Z ... (a unit can be in the name: DEPTH_M, Depth (ft)); with no header the
    columns are taken as x,z (value, depth) when there are two, else depth first."""
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t ")
    except csv.Error:                                # e.g. columns padded with several spaces
        head = text.lstrip().split("\n", 1)[0]
        delim = next((d for d in (",", "\t", ";") if d in head), " ")
        dialect = type("Guessed", (csv.excel,), {"delimiter": delim, "skipinitialspace": True})
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        raise ValueError("The file is empty.")
    first = [c.strip() for c in next(csv.reader([lines[0]], dialect)) if c.strip() != ""]
    header = first if any(np.isnan(_num(c)) for c in first) else None
    body = lines[1:] if header else lines
    vals = None
    delim = getattr(dialect, "delimiter", ",")
    if delim in ",;\t " and '"' not in text[:4000]:          # fast path: plain numeric table
        cells = " ".join(body).replace(delim, " ").split() if delim != " " else " ".join(body).split()
        n = len(body[0].replace(delim, " ").split()) if body else 0
        if n and len(cells) == n * len(body):
            vals = _to_floats(cells).reshape(len(body), n)
    if vals is None:                                           # general path: ragged or quoted rows
        spaced = delim == " "                # only space-separated files may have runs of blanks
        rows = [[c.strip() for c in r if not (spaced and c.strip() == "")] for r in csv.reader(body, dialect)]
        rows = [r for r in rows if any(r)]   # an empty cell between delimiters is 'no value' (NaN)
        n = max(len(r) for r in rows)
        vals = np.array([[_num(c) for c in r] + [np.nan] * (n - len(r)) for r in rows], float)
    if n < 2:
        raise ValueError("Need at least two columns: depth and a value.")
    stem = os.path.splitext(os.path.basename(path))[0]
    unit = None
    if header:
        header = (header + [f"COL{k + 1}" for k in range(len(header), n)])[:n]
        names = [re.sub(r'[\s(\[].*$', '', h).split("_")[0].upper() for h in header]
        dcol = next((k for k, h in enumerate(names) if h in DEPTH_NAMES), None)
        if dcol is None:
            dcol = next((k for k in range(n) if "DEPTH" in header[k].upper()), 0)
        m = re.search(r'[_(\[\s]\s*(ft|feet|m|meters?|metres?)\s*[)\]]?$', header[dcol], re.I)
        unit = unit_of(m.group(1)) if m else None
        curve_names = [re.sub(r'\s+', '_', h.strip()) or f"COL{k + 1}" for k, h in enumerate(header)]
    else:
        dcol = 1 if n == 2 else 0
        curve_names = [stem if n == 2 else f"{stem}_{k + 1}" for k in range(n)]
    for null in (-999.25, -9999.0, -999.0):          # usual "no value" markers
        vals[np.isclose(vals, null)] = np.nan
    depth = vals[:, dcol]
    return {"depth": depth, "unit": unit,
            "curves": {curve_names[k]: ("", vals[:, k]) for k in range(n) if k != dcol}}


def _point_num(t, delim):
    """A cell as a number: also 1,670 (thousands) and, where the comma is not the delimiter, 3,14."""
    if "," in t:
        if delim != ";" and re.fullmatch(r'[-+]?\d{1,3}(,\d{3})+(\.\d*)?', t):
            t = t.replace(",", "")
        elif delim != ",":
            t = t.replace(",", ".")
    x = _num(t)
    return np.nan if np.isinf(x) or any(np.isclose(x, n) for n in (-999.25, -9999.0, -999.0)) else x


def read_point_table(path):
    """Any delimited table with a depth column: {'names', 'units', 'values' (rows x columns, NaN where a
    cell is empty or not a number), 'cells' (the text)}. Title lines above the header are skipped, a line
    of units below it is used, and repeated column names get _2, _3 ..."""
    with open(path, "rb") as f:
        data = f.read()
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        raise ValueError("the file is empty.")
    counts = {d: sum(l.count(d) for l in lines[:50]) for d in ("\t", ";", ",")}
    delim = next((d for d in ("\t", ";", ",") if counts[d] >= min(len(lines), 50) / 2), " ")
    if delim == " ":
        rows = [l.split() for l in lines]
    else:
        rows = [[c.strip() for c in r] for r in csv.reader(lines, delimiter=delim)]
    is_num = lambda c: not np.isnan(_point_num(c, delim))
    first = next((k for k, r in enumerate(rows) if sum(map(is_num, r)) >= 2), None)
    if first is None:
        raise ValueError("no rows with a depth and a value (two numbers) found.")
    head = rows[first - 1] if first and not any(map(is_num, rows[first - 1])) else []
    unit_row = []
    filled = [c.strip("()[] ").upper() for c in head if c]
    if first > 1 and filled and all(c in UNIT_WORDS for c in filled):
        unit_row, head = [c.strip("()[] ") for c in head], rows[first - 2]
    rows = [r for r in rows[first:] if any(r)]
    n = max(len(r) for r in rows)
    head, unit_row = (head + [""] * n)[:n], (unit_row + [""] * n)[:n]
    names, units = [], []
    for k, h in enumerate(head):
        m = re.match(r'^(.*?)\s*[(\[]([^)\]]*)[)\]]\s*$', h)        # 'Porosity (%)' -> Porosity, %
        base, u = (m.group(1), m.group(2).strip()) if m and m.group(1) else (h, "")
        base = re.sub(r'[\s(),;]+', '_', base).strip("_") or f"COL{k + 1}"
        name, j = base, 2
        while name in names:
            name, j = f"{base}_{j}", j + 1
        names.append(name)
        units.append(unit_row[k] or u)
    cells = [r + [""] * (n - len(r)) for r in rows]
    return {"names": names, "units": units, "cells": cells,
            "values": np.array([[_point_num(c, delim) for c in r] for r in cells], float)}


def is_depth_name(name):
    return re.split(r'[_\s(\[]', name)[0].upper() in DEPTH_NAMES or "DEPTH" in name.upper()


def depth_name_unit(name, unit):
    """The unit a depth column states, in brackets / a units line or in its name (depth_m); or None."""
    m = re.search(r'_(ft|feet|m|meters?|metres?)(_\d+)?$', name, re.I)
    return unit_of(unit) or (unit_of(m.group(1)) if m else None)


def read_points(path, info, project_unit):
    """Point data as read_log_file gives a log: sorted by depth, in the project's depth unit. info is the
    choice made at import: {'depth': column, 'unit': 'ft' / 'm'}."""
    t = read_point_table(path)
    if info["depth"] not in t["names"]:
        raise ValueError(f"no depth column {info['depth']}")
    depth = t["values"][:, t["names"].index(info["depth"])]
    if info["unit"] != project_unit:
        depth = depth * (0.3048 if info["unit"] == "ft" else 1 / 0.3048)
    order = np.argsort(depth, kind="stable")
    order = order[~np.isnan(depth[order])]
    return {"depth": depth[order], "unit": info["unit"],
            "curves": {n: (t["units"][k], t["values"][order, k]) for k, n in enumerate(t["names"])}}


def read_raw(path, project_unit):
    """Either kind, rows in file order; "depth" is in the project's depth unit, "file_depth" as in the file."""
    d = read_las(path) if path.lower().endswith(".las") else read_csv_log(path)
    d["file_depth"] = depth = d["depth"]
    if d["unit"] and d["unit"] != project_unit:
        d["depth"] = depth * (0.3048 if d["unit"] == "ft" else 1 / 0.3048)
    return d


def clean_log(raw, no_data=None):
    """A read_raw log sorted by depth, without its "no value" markers. Those are guessed from the
    whole curve; for a trimmed file pass no_data, {column: [values]} found before it was trimmed."""
    ok = ~np.isnan(raw["depth"])
    order = np.argsort(raw["depth"][ok], kind="stable")
    curves = {}
    for k, (u, v) in raw["curves"].items():
        v = v[ok][order]
        if no_data is None:
            v = drop_no_data(v)
        else:
            v[np.isin(v, no_data.get(k, []))] = np.nan
        curves[k] = (u, v)
    return {"depth": raw["depth"][ok][order], "unit": raw["unit"], "curves": curves}


def read_log_file(path, project_unit, no_data=None):
    """Either kind, sorted by depth and converted to the project's depth unit."""
    return clean_log(read_raw(path, project_unit), no_data)


# ---------------------------------------------------------------------------
# Trimming a log file to a depth range
# ---------------------------------------------------------------------------
def _trim_las(path, keep, first, last):
    """Text of the LAS file with only the data rows where keep is True; STRT / STOP set to first / last."""
    out, section, n, row = [], None, 0, 0
    lines, count = [], 0                    # the data row being collected (several lines if wrapped)
    with open(path, encoding="latin-1", newline="") as f:
        for raw in f:
            line = raw.strip()
            if line.startswith("~"):
                section = line[1:2].upper()
            elif line and not line.startswith("#"):
                if section == "A":
                    lines.append(raw)
                    count += len(line.split())
                    if count > n:
                        raise ValueError("the data rows do not match the curve list")
                    if count == n:
                        if row < len(keep) and keep[row]:
                            out.extend(lines)
                        row, lines, count = row + 1, [], 0
                    continue
                if section == "C" and "." in line:
                    n += 1
                elif section == "W":
                    m = re.match(r'(\s*(STRT|STOP)\s*\.\S*)(\s+)([^\s:]+)(.*)$', raw, re.I | re.S)
                    if m:
                        value = f"{first if m.group(2).upper() == 'STRT' else last:.4f}"
                        gap = max(1, len(m.group(3)) + len(m.group(4)) - len(value))
                        raw = m.group(1) + " " * gap + value + m.group(5)
            out.append(raw)
    return "".join(out)


def _trim_csv(path, keep):
    """Text of the CSV file with its header (if any) and only the rows where keep is True."""
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        lines = [l for l in f.read().splitlines() if l.strip()]
    head = len(lines) - len(keep)
    if head not in (0, 1):
        raise ValueError("the rows could not be matched to depths")
    return "\n".join(lines[:head] + [l for l, k in zip(lines[head:], keep) if k]) + "\n"


def trim_log_file(src, dest, project_unit, top, base, no_data=None, raw=None):
    """Write dest = src with only the rows from top to base (project depth unit). The new file is read
    back and compared with the original before it replaces anything. Returns its no-data values
    ({column: [values]}, see clean_log). src and dest may be the same file."""
    raw = raw or read_raw(src, project_unit)
    with np.errstate(invalid="ignore"):
        keep = (raw["depth"] >= top - 1e-6) & (raw["depth"] <= base + 1e-6)
    if keep.sum() < 2:
        raise ValueError(f"no log data between {top:g} and {base:g} {project_unit}")
    if no_data is None:
        no_data = {}
        for k, (_, v) in raw["curves"].items():
            gone = ~np.isnan(v) & np.isnan(drop_no_data(v))
            if gone.any():
                no_data[k] = np.unique(v[gone]).tolist()
    las = src.lower().endswith(".las")
    kept = raw["file_depth"][keep]
    text = _trim_las(src, keep, kept[0], kept[-1]) if las else _trim_csv(src, keep)
    tmp = tempfile.mkdtemp(prefix="trim_", dir=os.path.dirname(dest))      # same disk, so the swap is instant
    try:
        part = os.path.join(tmp, os.path.basename(dest))
        with open(part, "w", encoding="latin-1" if las else "utf-8", newline="") as f:
            f.write(text)
        new = read_raw(part, project_unit)
        same = (new["unit"] == raw["unit"] and list(new["curves"]) == list(raw["curves"])
                and np.array_equal(new["depth"], raw["depth"][keep])
                and all(np.array_equal(new["curves"][k][1], v[keep], equal_nan=True)
                        for k, (_, v) in raw["curves"].items()))
        if not same:
            raise ValueError("the trimmed copy did not match the original")
        os.replace(part, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return no_data


def drop_no_data(v):
    """Blank out "no value" markers the file did not declare: a large value (999 or more)
    that repeats and lies far outside the rest of the curve, e.g. -99999 or 9999."""
    v = v.copy()
    good = v[~np.isnan(v)]
    if len(good) < 4:
        return v
    vals, counts = np.unique(good[np.abs(good) >= 999], return_counts=True)
    for x, n in zip(vals, counts):
        rest = good[good != x]
        if n < 2 or not len(rest):
            continue
        q1, q3 = np.percentile(rest, [25, 75])
        spread = max(q3 - q1, 1e-9)
        if x < q1 - 20 * spread or x > q3 + 20 * spread:
            v[v == x] = np.nan
    return v


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def folder(project):
    return os.path.join(project, FOLDER_NAME)


def load_settings(project):
    try:
        with open(os.path.join(folder(project), SETTINGS_FILE), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("files", [])
    s.setdefault("curves", {})          # key -> file, column, unit, show, min, max, log, colour
    s.setdefault("points", {})          # point-data file -> depth column, unit (not in "files")
    s.setdefault("trimmed", {})         # file -> range, no_data (files cut to a depth range)
    s.setdefault("bulk_shift", 0.0)
    s.setdefault("ties", [])            # [core depth, log depth]
    s.setdefault("clip", True)          # older settings; replaced by "view"
    s.setdefault("view", "cored" if s["clip"] else "range")
    s.setdefault("margin", 0.0)         # cored view: log shown above and below each cored interval
    s.setdefault("range", [])           # depth-range view: [top, base] in log depth
    s.setdefault("ppu", PPU)
    s.setdefault("core_l", {"show": False, "min": 0.0, "max": 100.0, "log": False, "colour": "#7f6000"})
    # the logs made from the tile descriptions are saved apart from the imported curves, with their
    # place in the list (they have no file)
    for t in sorted(s.pop("tile_curves", []), key=lambda t: t["at"]):
        if t["key"] not in s["curves"]:
            items = list(s["curves"].items())
            items.insert(t["at"], (t["key"], t["curve"]))
            s["curves"] = dict(items)
    return s


def save_settings(project, s):
    os.makedirs(folder(project), exist_ok=True)
    out = {**s, "curves": {k: c for k, c in s["curves"].items() if not c.get("tile")},
           "tile_curves": [{"key": k, "at": i, "curve": c} for i, (k, c) in enumerate(s["curves"].items())
                           if c.get("tile")]}
    with open(os.path.join(folder(project), SETTINGS_FILE), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)


def tile_value(kind, r):
    """(value, one end, other end) of a tile record for a tile log: phi with the finest and coarsest size,
    or sand % (its ends are NaN). NaN where the tile has none."""
    nan = float("nan")
    if r.get("status") != "core":
        return nan, nan, nan
    if kind == "grain":
        return tuple(GRAIN_PHI.get(grain_class(r.get(k)), nan)
                     for k in ("grain_size", "grain_size_finest", "grain_size_coarsest"))
    try:
        v = float(str(r.get("sand_percent")).strip().rstrip("%"))
    except ValueError:
        return nan, nan, nan
    return (v if 0 <= v <= 100 else nan), nan, nan


def tile_curve(kind, rows):
    """A tile log: (core depth of each tile's middle, value, finest, coarsest), or without the last two for
    sand %. A NaN sample in every hole between tiles breaks the line there. None if no tile has a value."""
    out, base = [], None
    for r in sorted(rows, key=lambda r: r["depth_top"]):
        top, bot = float(r["depth_top"]), float(r["depth_bottom"])
        if base is not None and top - base > GAP_TOLERANCE:
            out.append(((base + top) / 2, np.nan, np.nan, np.nan))
        out.append(((top + bot) / 2, *tile_value(kind, r)))
        base = bot if base is None else max(base, bot)
    a = np.array(out, float).reshape(-1, 4)
    if np.isnan(a[:, 1]).all():
        return None
    return tuple(a[:, j] for j in range(4 if kind == "grain" else 2))


def add_tile_curves(settings, rows):
    """Put the tile logs that have values and are not in the settings yet first in the list (next to the
    core), shown."""
    have = {c.get("tile") for c in settings["curves"].values()}
    new = {}
    for kind, (name, unit, lo, hi, colour, note) in TILE_CURVES.items():
        if kind in have or tile_curve(kind, rows) is None:
            continue
        key, k = name, 2
        while key in settings["curves"]:
            key, k = f"{name}_{k}", k + 1
        new[key] = {"tile": kind, "file": "", "column": "", "unit": unit, "min": lo, "max": hi, "log": False,
                    "show": True, "points": True, "ref": "core", "style": "Dots + line", "colour": colour,
                    "note": note}
    if new:
        if settings["core_l"].get("pos", 0):
            settings["core_l"]["pos"] += len(new)
        settings["curves"] = {**new, **settings["curves"]}


def ordered_keys(settings):
    """Every curve key plus CORE_L, in list order (= the order of the tracks). The curves' own
    order is that of settings["curves"]; core_l["pos"] is how many of them come before CORE_L."""
    keys = list(settings["curves"])
    keys.insert(settings["core_l"].get("pos", 0), "CORE_L")
    return keys


def trimmed_no_data(settings, name):
    """The stored no-data values of a trimmed file; None for a whole file."""
    t = settings.get("trimmed", {}).get(name)
    return t["no_data"] if t else None


def load_curves(project, settings, unit, rows=None):
    """{key: (depth, values, unit)} for every curve in the settings whose file still reads; point data
    with a range has two more: (depth, values, unit, low, high). The logs made from the tile
    descriptions are only included when the tile records (rows) are given."""
    out, cache, problems = {}, {}, []
    for key, c in settings["curves"].items():
        if c.get("tile"):
            t = tile_curve(c["tile"], rows) if rows else None
            if t:
                out[key] = (t[0], t[1], c.get("unit", ""), *t[2:])
            continue
        path = os.path.join(folder(project), c["file"])
        if c["file"] not in cache:
            try:
                info = settings["points"].get(c["file"])
                cache[c["file"]] = read_points(path, info, unit) if info else \
                    read_log_file(path, unit, trimmed_no_data(settings, c["file"]))
            except Exception as e:
                cache[c["file"]] = None
                problems.append(f"{c['file']}: {e}")
        d = cache[c["file"]]
        if d and c["column"] in d["curves"]:
            cols = [c["column"]]
            if c.get("width") in d["curves"]:
                cols.append(c["width"])
            elif c.get("low") in d["curves"] and c.get("high") in d["curves"]:
                cols += [c["low"], c["high"]]
            vals = [d["curves"][k][1] for k in cols]
            nd = c.get("nodata")
            if nd not in (None, ""):                # the user's own no-data value for this curve
                vals = [np.where(np.isclose(v, float(nd)), np.nan, v) for v in vals]
            if len(vals) == 2:                      # one width: the bar runs half of it each side of the point
                vals = [vals[0], vals[0] - vals[1] / 2, vals[0] + vals[1] / 2]
            out[key] = (d["depth"], vals[0], c.get("unit") or d["curves"][c["column"]][0], *vals[1:])
    return out, problems


# ---------------------------------------------------------------------------
# Depth shift: core depth <-> log depth
# ---------------------------------------------------------------------------
class Shift:
    """No tie points: log = core + bulk. One: a bulk shift through it. Two or more: the shift
    changes linearly between them (stretch), and stays at the end values beyond them."""
    def __init__(self, settings):
        ties = sorted((float(c), float(l)) for c, l in settings.get("ties", []))
        self.core = np.array([t[0] for t in ties])
        self.log = np.array([t[1] for t in ties])
        self.bulk = float(settings.get("bulk_shift", 0.0) or 0.0)

    def to_log(self, d):
        d = np.asarray(d, float)
        if not len(self.core):
            return d + self.bulk
        return d + np.interp(d, self.core, self.log - self.core)

    def to_core(self, d):
        """Inverse of to_log (the mapping only ever increases, so it can be inverted)."""
        d = np.asarray(d, float)
        if not len(self.core):
            return d - self.bulk
        lo = min(self.core.min(), self.log.min()) - 1e4
        hi = max(self.core.max(), self.log.max()) + 1e4
        grid = np.concatenate([[lo], self.core, [hi]])
        return np.interp(d, self.to_log(grid), grid)

    def describe(self, unit):
        if not len(self.core):
            return f"core shifted {self.bulk:+.2f} {unit}"
        if len(self.core) == 1:
            return f"1 tie point: core shifted {self.log[0] - self.core[0]:+.2f} {unit}"
        return f"{len(self.core)} tie points (stretched between them)"


def ties_valid(ties):
    """Tie points must keep the depth order: deeper core must match deeper log."""
    t = sorted(ties)
    return all(b[0] > a[0] and b[1] > a[1] for a, b in zip(t, t[1:]))


# ---------------------------------------------------------------------------
# Core colour from the tile photos
# ---------------------------------------------------------------------------
def band_length(unit):
    return 1 / 12 if unit == "ft" else 0.025          # one inch, or 2.5 cm


def load_manifest(project):
    path = os.path.join(project, TILES_FOLDER_NAME, "tile_manifest.csv")
    try:
        with open(path, newline="") as f:
            rows = list(csv.DictReader(f))
    except OSError:
        return []
    for r in rows:
        r["top"], r["bot"] = float(r["depth_top"]), float(r["depth_bottom"])
    return sorted(rows, key=lambda r: r["top"])


def core_colours(project, unit, progress=None):
    """{tile_file: {'top', 'bot', 'colours': [hex per band], 'L': [lightness 0-100 per band]}},
    read from the cache when the tile photos have not changed."""
    import cv2
    manifest = load_manifest(project)
    cache_path = os.path.join(folder(project), COLOUR_CACHE_FILE)
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    band = band_length(unit)
    if cache.get("band") != band:
        cache = {"band": band, "tiles": {}}
    tiles = cache.setdefault("tiles", {})
    changed = False
    tiles_dir = os.path.join(project, TILES_FOLDER_NAME)
    for k, r in enumerate(manifest):
        path = os.path.join(tiles_dir, r["tile_file"])
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        t = tiles.get(r["tile_file"])
        if t and t.get("mtime") == mtime and t.get("top") == r["top"] and t.get("bot") == r["bot"]:
            continue
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        h, w = img.shape[:2]
        img = img[:, int(w * PHOTO_CROP[0]):max(int(w * PHOTO_CROP[1]), int(w * PHOTO_CROP[0]) + 1)]
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        n = max(1, round((r["bot"] - r["top"]) / band))
        cols, light = [], []
        for b in range(n):
            y0, y1 = int(h * b / n), max(int(h * (b + 1) / n), int(h * b / n) + 1)
            bgr = np.median(img[y0:y1].reshape(-1, 3), axis=0)
            cols.append("#%02x%02x%02x" % (int(bgr[2]), int(bgr[1]), int(bgr[0])))
            light.append(round(float(lab[y0:y1, :, 0].mean()) * 100 / 255, 1))
        tiles[r["tile_file"]] = {"top": r["top"], "bot": r["bot"], "mtime": mtime, "colours": cols, "L": light}
        changed = True
        if progress and k % 10 == 0:
            progress(k + 1, len(manifest))
    if changed:
        os.makedirs(folder(project), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    keep = {r["tile_file"] for r in manifest}
    return {t: v for t, v in tiles.items() if t in keep}


def core_l_curve(colours):
    """CORE_L as a curve: (core depth of each band centre, lightness), sorted by depth."""
    d, v = [], []
    for t in colours.values():
        n = len(t["L"])
        for b, L in enumerate(t["L"]):
            d.append(t["top"] + (b + 0.5) * (t["bot"] - t["top"]) / n)
            v.append(L)
    order = np.argsort(d)
    return np.array(d)[order], np.array(v)[order]


# ---------------------------------------------------------------------------
# Log values per tile (export, and Step 9's chat files)
# ---------------------------------------------------------------------------
def points_to_rows(depth, v, log, tops, bots, idx, centre):
    """Point data on sample rows: each point goes to the nearest row inside its own tile; rows without a
    point are NaN (nothing is interpolated). Several points in a row are averaged - the geometric mean for
    a log-scale curve. Everything in core depth: tiles tops / bots (sorted), rows' tile idx and centre."""
    out = np.full(len(centre), np.nan)
    got = {}
    tile = np.searchsorted(tops, depth + 1e-6, side="right") - 1
    for d, x, t in zip(depth, v, tile):
        if np.isnan(x) or t < 0 or d > bots[t] + 1e-6:
            continue
        a, b = np.searchsorted(idx, [t, t + 1])
        if b > a:
            got.setdefault(a + int(np.argmin(np.abs(centre[a:b] - d))), []).append(x)
    for k, xs in got.items():
        pos = [x for x in xs if x > 0] if log else []
        out[k] = np.exp(np.mean(np.log(pos))) if pos else np.mean(xs)
    return out


def point_core_depth(depth, c, shift):
    """The points' core depths: as they are, or through the shift when they are log depths."""
    return depth if c.get("ref") == "core" else shift.to_core(depth)


def tile_log_values(project, rows, unit):
    """({tile_file: {curve: value}}, [curve names with units]) for the curves shown in the well-log
    window, each averaged over the tile's depth interval after the depth shift. Point data: only
    tiles with a measurement have a value. Core tiles only. The logs made from the tile descriptions
    come last: the tile's own values, no averaging.
    ({}, []) when no logs are set up."""
    s = load_settings(project)
    add_tile_curves(s, rows)                    # display 4 may not have been opened yet
    tile_cols = tile_log_columns(s, rows, only_shown=True)
    shown = [k for k, c in s["curves"].items() if c.get("show") and not c.get("tile")]
    lightness = colour_cache(project) if s["core_l"].get("show") else {}
    if not shown and not lightness and not tile_cols:
        return {}, []
    curves, _ = load_curves(project, s, unit)
    shown = [k for k in shown if k in curves]
    shift = Shift(s)
    out = {}
    tiles = sorted((r for r in rows if r.get("status") == "core"), key=lambda r: r["depth_top"])
    tops, bots = (np.array([r[k] for r in tiles], float) for k in ("depth_top", "depth_bottom"))
    points = {}
    for k in shown:
        c = s["curves"][k]
        if c.get("points") and tiles:
            x = points_to_rows(point_core_depth(curves[k][0], c, shift), curves[k][1], c.get("log"),
                               tops, bots, np.arange(len(tiles)), (tops + bots) / 2)
            points[k] = {r["tile_file"]: v for r, v in zip(tiles, x)}
    for i, r in enumerate(rows):
        if r.get("status") != "core":
            continue
        a, b = shift.to_log([r["depth_top"], r["depth_bottom"]])
        vals = {}
        L = lightness.get(r["tile_file"], {}).get("L")
        if L:                                   # CORE_L: the photo's own lightness, no shift needed
            vals["CORE_L"] = round(float(np.mean(L)), 1)
        for k in shown:
            if k in points:
                x = points[k][r["tile_file"]]
                if not np.isnan(x):
                    vals[k] = float(f"{x:.4g}")
                continue
            depth, v = curves[k][:2]
            sel = (depth >= a) & (depth <= b) & ~np.isnan(v)
            if sel.any():
                x = float(np.mean(v[sel]))
            elif len(depth) and depth[0] <= (a + b) / 2 <= depth[-1]:
                ok = ~np.isnan(v)
                x = float(np.interp((a + b) / 2, depth[ok], v[ok])) if ok.any() else np.nan
            else:
                x = np.nan
            if not np.isnan(x):
                vals[k] = float(f"{x:.4g}")
        for n, _, x, _ in tile_cols:
            if not np.isnan(x[i]):
                vals[n] = float(f"{x[i]:.4g}")
        out[r["tile_file"]] = vals
    def label(k):                               # "name (unit, point data; the user's note)"
        c = s["curves"][k]
        n = ", ".join(x for x in (c.get("unit"), "point data" if k in points else "") if x)
        note = curve_note(c)
        if note and note != c.get("file"):      # the file name alone says little: left out
            n = f"{n}; {note}" if n else note
        return k + (f" ({n})" if n else "")
    names = (["CORE_L (core photo lightness 0-100)"] if lightness else []) + [label(k) for k in shown] \
        + [f"{n} ({'; '.join(x for x in (u, note) if x)})" for n, u, _, note in tile_cols]
    return out, names


def curve_note(c):
    """The user's note on a curve; the name of its file until one is written."""
    return c.get("note", c.get("file", ""))


def colour_cache(project):
    """The cached core colours (no photos are read here): {tile_file: {..., 'L': [...]}}."""
    try:
        with open(os.path.join(folder(project), COLOUR_CACHE_FILE), encoding="utf-8") as f:
            return json.load(f).get("tiles", {})
    except (OSError, ValueError):
        return {}


def tile_log_columns(settings, rows, only_shown=False):
    """The logs made from the tile descriptions as export columns: [(name, unit, [value per row], note)]. Grain
    size has three: typical, _FINEST and _COARSEST. NaN where a tile has no value."""
    out = []
    for k, c in settings["curves"].items():
        if not c.get("tile") or only_shown and not c.get("show"):
            continue
        vals = [tile_value(c["tile"], r) for r in rows]
        if np.isnan([v[0] for v in vals]).all():
            continue
        ends = ("", "_FINEST", "_COARSEST") if c["tile"] == "grain" else ("",)
        notes = (curve_note(c), "finest size in the tile", "coarsest size in the tile")
        out += [(k + e, c.get("unit", ""), [v[j] for v in vals], notes[j]) for j, e in enumerate(ends)]
    return out


def values_at_depth(x, tiles, core):
    """The value (x, one per tile) of the tile each core depth falls in; NaN outside them. tiles: the core
    tiles, sorted by depth."""
    if not tiles:
        return np.full(len(core), np.nan)
    tops, bots = (np.array([r[k] for r in tiles], float) for k in ("depth_top", "depth_bottom"))
    at = np.searchsorted(tops, core + 1e-6, side="right") - 1
    inside = (at >= 0) & (core < bots[np.clip(at, 0, None)])
    return np.where(inside, np.array(x, float)[at], np.nan)


def write_tile_logs_csv(project, rows, unit):
    """CoreSummary/<project>_tile_logs.csv. Returns (path, number of curves)."""
    values, names = tile_log_values(project, rows, unit)
    shown = [n.split(" (")[0] for n in names]
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{os.path.basename(os.path.normpath(project))}_tile_logs.csv")
    shift = Shift(load_settings(project))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tile_file", f"core_top_{unit}", f"core_base_{unit}", f"log_top_{unit}",
                    f"log_base_{unit}"] + shown)
        for r in rows:
            if r.get("status") != "core":
                continue
            a, b = shift.to_log([r["depth_top"], r["depth_bottom"]])
            v = values.get(r["tile_file"], {})
            w.writerow([r["tile_file"], r["depth_top"], r["depth_bottom"], round(float(a), 3),
                        round(float(b), 3)] + [v.get(k, "") for k in shown])
    return path, len(shown)


def write_all_logs_csv(project, rows, unit):
    """Every continuous curve in the project (shown or not), at full sampling, as loaded here: trimmed,
    renamed and with the curve's own no-data value removed. One depth column (log depth, the project's
    unit), the curves under their names in this project, then CORE_DEPTH (log depth through the depth
    shift). Curves from different files share the depth column; a curve has no value where it has no
    sample. The logs made from the tile descriptions (rows = the tile records) follow: each depth gets the
    value of the core tile it falls in. Point data is left out. The file can be read back with Import LAS / CSV.
    Writes CoreSummary/<project>_all_log_values.csv. Returns (path, [names with units], [skipped point
    curves], [problems])."""
    s = load_settings(project)
    curves, problems = load_curves(project, s, unit)
    keys = [k for k in s["curves"] if k in curves and not s["curves"][k].get("points")]
    points = [k for k, c in s["curves"].items() if c.get("points") and not c.get("tile")]
    shift = Shift(s)
    tiles = sorted((r for r in rows if r.get("status") == "core"), key=lambda r: r["depth_top"])
    tile_cols = tile_log_columns(s, tiles)
    if not keys and not tile_cols:
        return None, [], points, problems
    # no logs imported: one row per tile, at its middle
    depth = np.unique(np.round(np.concatenate([curves[k][0] for k in keys]) if keys else
                               shift.to_log([(r["depth_top"] + r["depth_bottom"]) / 2 for r in tiles]), 6))
    table = np.full((len(depth), len(keys)), np.nan)
    for j, k in enumerate(keys):
        d, v = curves[k][:2]
        idx = np.searchsorted(depth, np.round(d, 6))
        table[idx, j] = v
    if keys:
        keep = ~np.all(np.isnan(table), axis=1)
        depth, table = depth[keep], table[keep]
    core = shift.to_core(depth)
    if tile_cols:
        table = np.column_stack([table] + [values_at_depth(x, tiles, core) for _, _, x, _ in tile_cols])
    head = [re.sub(r"[\s,]+", "_", k) for k in keys + [n for n, *_ in tile_cols]]
    out_dir = os.path.join(project, SUMMARY_FOLDER_NAME)
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{os.path.basename(os.path.normpath(project))}_all_log_values.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([f"DEPTH_{unit}"] + head + [f"CORE_DEPTH_{unit}"])
        dep = lambda x: f"{x:.6f}".rstrip("0").rstrip(".")       # full depth precision, no trailing zeros
        for d, row, c in zip(depth, table, core):
            w.writerow([dep(d)] + ["" if np.isnan(x) else f"{x:.6g}" for x in row] + [dep(c)])
    names = [k + (f" ({u})" if u else "") for k, u in
             [(k, curves[k][2]) for k in keys] + [(n, u) for n, u, *_ in tile_cols]]
    return path, names, points, problems


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------
class DepthMap:
    """Depth <-> canvas y over a list of (top, base) intervals; long gaps become a band."""
    def __init__(self, intervals, ppu, top_margin=10):
        self.segs = []
        y = top_margin
        cur = intervals[0][0]
        for a, b in intervals:
            if a > cur + GAP_TOLERANCE:
                g = a - cur
                h = g * ppu if g <= GAP_TO_SCALE_MAX else GAP_BAND_PX
                self.segs.append((cur, a, y, y + h, "gap"))
                y += h
            a = max(a, cur)
            if b > a:
                self.segs.append((a, b, y, y + (b - a) * ppu, "data"))
                y += (b - a) * ppu
            cur = max(cur, b)
        self.height = y + top_margin

    def y(self, d):
        for d0, d1, y0, y1, _ in self.segs:
            if d <= d1:
                return y0 if d1 == d0 else y0 + (max(d, d0) - d0) / (d1 - d0) * (y1 - y0)
        return self.segs[-1][3]

    def depth(self, y):
        for d0, d1, y0, y1, _ in self.segs:
            if y <= y1:
                return d0 if y1 == y0 else d0 + (max(y, y0) - y0) / (y1 - y0) * (d1 - d0)
        return self.segs[-1][1]

    def visible(self, d):
        """Is depth d inside a drawn data segment (not a gap band)?"""
        return any(k == "data" and d0 - 1e-9 <= d <= d1 + 1e-9 for d0, d1, _, _, k in self.segs)


def envelope(xs, ys, ok):
    """Thin a dense curve to its min and max in each pixel row (so a long log draws fast and
    keeps its spikes). Rows with no value break the line."""
    rows = np.floor(ys).astype(np.int64)
    if not len(rows):
        return xs, ys, ok
    starts = np.concatenate([[0], np.flatnonzero(np.diff(rows)) + 1])
    lo = np.minimum.reduceat(np.where(ok, xs, np.inf), starts)
    hi = np.maximum.reduceat(np.where(ok, xs, -np.inf), starts)
    good = np.isfinite(lo)
    y = rows[starts].astype(float)
    out_x = np.column_stack([np.where(good, lo, np.nan), np.where(good, hi, np.nan)]).ravel()
    out_y = np.column_stack([y, y + 0.5]).ravel()
    return out_x, out_y, np.repeat(good, 2)


def nice_range(values):
    """Full data range rounded outwards to 3 significant figures (21.6415 -> 21.6)."""
    if not len(values):
        return 0.0, 1.0
    lo, hi = float(np.min(values)), float(np.max(values))
    if hi <= lo:
        return lo - 1, hi + 1
    step = 10 ** (np.floor(np.log10(hi - lo)) - 2)
    return float(f"{np.floor(lo / step) * step:.6g}"), float(f"{np.ceil(hi / step) * step:.6g}")


def text_on(hex_colour):
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "black" if 0.299 * r + 0.587 * g + 0.114 * b > 140 else "white"


def lighter(hex_colour, f=0.55):
    """The colour mixed with white (the canvas has no transparency)."""
    h = hex_colour.lstrip("#")
    return "#" + "".join(f"{round(int(h[i:i + 2], 16) * (1 - f) + 255 * f):02x}" for i in (0, 2, 4))


class LogData:
    """What the well-log window and the signatures both work on: the saved settings, the tile records,
    the facies scheme, every curve and the core colours."""
    def __init__(self, project, rows, scheme, unit):
        self.project, self.rows, self.unit = project, rows, unit
        self.s = load_settings(project)
        self.curves, self.colours, self.core_l = {}, {}, None
        self.facies_of, self.facies_colour, self.facies_name = {}, {}, {}
        if scheme and scheme.get("accepted"):
            self.facies_name = {f["code"]: f.get("name", "") for f in scheme["facies"]}
            self.facies_colour = {f["code"]: f.get("colour") or "#999999" for f in scheme["facies"]}
            self.facies_of = {t: c for t, c in scheme.get("assignments", {}).items()}

    def read(self, progress=None):
        """Read the curves and the core colours; returns the problems found."""
        add_tile_curves(self.s, self.rows)
        self.curves, problems = load_curves(self.project, self.s, self.unit, self.rows)
        try:
            self.colours = core_colours(self.project, self.unit, progress)
        except Exception as e:
            self.colours = {}
            print(f"  core colours not available: {e}")
        self.core_l = core_l_curve(self.colours) if self.colours else None
        return problems


class WellLogWindow(LogData):
    def __init__(self, root, project, rows, scheme, unit):
        super().__init__(project, rows, scheme, unit)
        self.ppu = float(self.s.get("ppu", PPU))
        self.tie_stage, self.tie_core = None, None

        win = self.win = tk.Toplevel(root)
        win.title(f"Well logs vs core - {os.path.basename(project)}")
        win.geometry(f"{win.winfo_screenwidth() - 40}x{win.winfo_screenheight() - 90}+10+10")
        win.protocol("WM_DELETE_WINDOW", self.close)

        bar = tk.Frame(win)
        bar.pack(fill=tk.X, padx=8, pady=(8, 2))
        tk.Button(bar, text="Import LAS / CSV ...", command=self.import_files).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="Import point data ...", command=self.import_points).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="Curves ...", command=self.curves_dialog).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="Trim depths ...", command=self.trim_files).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="Crossover ...", command=lambda: CrossoverWindow(self)).pack(side=tk.LEFT, padx=2)
        tk.Label(bar, text="  Scale").pack(side=tk.LEFT)
        tk.Button(bar, text="-", width=3, command=lambda: self.set_scale(0.67)).pack(side=tk.LEFT, padx=1)
        tk.Button(bar, text="+", width=3, command=lambda: self.set_scale(1.5)).pack(side=tk.LEFT, padx=1)
        self.scale_label = tk.Label(bar, fg=MUTED, width=13, anchor="w")
        self.scale_label.pack(side=tk.LEFT)
        tk.Button(bar, text="Export all log values (CSV)", command=self.export_all).pack(side=tk.RIGHT, padx=2)
        tk.Button(bar, text="Export tile log values (CSV)", command=self.export).pack(side=tk.RIGHT, padx=2)
        tk.Button(bar, text="Save picture (PNG / PDF) ...", command=self.save_png).pack(side=tk.RIGHT, padx=2)

        vw = tk.LabelFrame(win, text=" View ")
        vw.pack(fill=tk.X, padx=8, pady=2)
        self.view = tk.StringVar(value=self.s["view"])
        tk.Radiobutton(vw, text="Cored intervals only, plus", variable=self.view, value="cored",
                       command=self.apply_view).pack(side=tk.LEFT, padx=(6, 0))
        self.margin = tk.StringVar(value=f"{float(self.s['margin']):g}")
        me = tk.Entry(vw, textvariable=self.margin, width=6)
        me.pack(side=tk.LEFT)
        me.bind("<Return>", lambda e: self.apply_view("cored"))
        tk.Label(vw, text=f"{unit} of log above and below each").pack(side=tk.LEFT, padx=(2, 14))
        tk.Radiobutton(vw, text="Depth range", variable=self.view, value="range",
                       command=self.apply_view).pack(side=tk.LEFT)
        rng = self.s["range"] or ["", ""]
        self.r_top = tk.StringVar(value=f"{rng[0]:g}" if rng[0] != "" else "")
        self.r_base = tk.StringVar(value=f"{rng[1]:g}" if rng[1] != "" else "")
        for label, var in (("from", self.r_top), ("to", self.r_base)):
            tk.Label(vw, text=label).pack(side=tk.LEFT, padx=(4, 1))
            e = tk.Entry(vw, textvariable=var, width=9)
            e.pack(side=tk.LEFT)
            e.bind("<Return>", lambda ev: self.apply_view("range"))
        tk.Label(vw, text=unit).pack(side=tk.LEFT, padx=2)
        tk.Button(vw, text="Whole log", command=self.whole_log).pack(side=tk.LEFT, padx=4)
        tk.Button(vw, text="Apply", command=self.apply_view).pack(side=tk.LEFT, padx=2)
        tk.Label(vw, text="     Go to cored interval").pack(side=tk.LEFT)
        self.goto = ttk.Combobox(vw, state="readonly", width=30)
        self.goto.pack(side=tk.LEFT, padx=4)
        self.goto.bind("<<ComboboxSelected>>", lambda e: self.go_to_core())

        sh = tk.LabelFrame(win, text=" Core to log depth shift ")
        sh.pack(fill=tk.X, padx=8, pady=2)
        tk.Label(sh, text=f"Shift core by ({unit})").pack(side=tk.LEFT, padx=(6, 2))
        self.bulk = tk.StringVar(value=f"{float(self.s.get('bulk_shift', 0)):g}")
        self.bulk_entry = tk.Entry(sh, textvariable=self.bulk, width=7)
        self.bulk_entry.pack(side=tk.LEFT)
        self.bulk_entry.bind("<Return>", lambda e: self.apply_bulk())
        step = 0.1 if unit == "ft" else 0.05
        tk.Button(sh, text="-", width=2, command=lambda: self.apply_bulk(-step)).pack(side=tk.LEFT, padx=1)
        tk.Button(sh, text="+", width=2, command=lambda: self.apply_bulk(step)).pack(side=tk.LEFT, padx=1)
        tk.Button(sh, text="Apply", command=self.apply_bulk).pack(side=tk.LEFT, padx=4)
        tk.Label(sh, text="   or").pack(side=tk.LEFT)
        self.tie_btn = tk.Button(sh, text="Add tie point", command=self.start_tie)
        self.tie_btn.pack(side=tk.LEFT, padx=4)
        self.tie_list = ttk.Combobox(sh, state="readonly", width=44)
        self.tie_list.pack(side=tk.LEFT, padx=4)
        tk.Button(sh, text="Delete tie", command=self.delete_tie).pack(side=tk.LEFT, padx=2)
        tk.Button(sh, text="Clear ties", command=self.clear_ties).pack(side=tk.LEFT, padx=2)
        tk.Button(sh, text="Import ties ...", command=self.import_ties).pack(side=tk.LEFT, padx=2)
        self.shift_label = tk.Label(sh, fg=MUTED)
        self.shift_label.pack(side=tk.LEFT, padx=8)

        self.status = tk.Label(win, anchor="w", fg=MUTED, font=("Consolas", 9))
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 6))
        body = tk.Frame(win)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        self.head = tk.Canvas(body, height=HEADER_H, bg="white", highlightthickness=0)
        self.head.grid(row=0, column=0, sticky="we")
        self.canvas = tk.Canvas(body, bg="white", highlightthickness=1, highlightbackground="#cccccc")
        self.canvas.grid(row=1, column=0, sticky="nsew")
        vs = tk.Scrollbar(body, command=self.canvas.yview)
        vs.grid(row=1, column=1, sticky="ns")
        hs = tk.Scrollbar(body, orient=tk.HORIZONTAL, command=self.xview)
        hs.grid(row=2, column=0, sticky="we")
        self.canvas.config(yscrollcommand=vs.set, xscrollcommand=hs.set)
        body.grid_rowconfigure(1, weight=1)
        body.grid_columnconfigure(0, weight=1)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120) * 3, "units"))
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Button-1>", self.on_click)
        win.bind("<Escape>", lambda e: self.cancel_tie())

        self.load_data()
        self.redraw()

    # ----- data -----
    def load_data(self):
        self.status.config(text="Reading the logs and core colours ...")
        self.win.update()
        problems = self.read(self.progress)
        self.status.config(text="")
        if problems:
            messagebox.showwarning("Well logs", "Some log files could not be read:\n\n" + "\n".join(problems),
                                   parent=self.win)

    def progress(self, k, n):
        self.status.config(text=f"Reading core colours from the tile photos ... {k} of {n} "
                                f"(only the first time; they are cached)")
        self.win.update()

    def shown(self):
        """[(key, settings, (depth, values[, low, high]), on_core_depth)] for the tracks to draw."""
        out = []
        for k in ordered_keys(self.s):
            if k == "CORE_L":
                if self.core_l is not None and self.s["core_l"].get("show"):
                    out.append((k, self.s["core_l"], self.core_l, True))
            elif self.s["curves"][k].get("show") and k in self.curves:
                d, v, _, *ends = self.curves[k]
                out.append((k, self.s["curves"][k], (d, v, *ends), self.s["curves"][k].get("ref") == "core"))
        return out

    # ----- layout -----
    def xview(self, *args):
        self.canvas.xview(*args)
        self.head.xview(*args)

    def set_scale(self, f):
        self.ppu = max(0.05, min(600, self.ppu * f))
        self.redraw()

    def cored(self, shift, join=GAP_TOLERANCE):
        """Cored depth intervals in log depth, pieces closer than `join` merged."""
        cored = sorted((float(a), float(b)) for a, b in
                       (shift.to_log([r["depth_top"], r["depth_bottom"]]) for r in self.rows))
        merged = []
        for a, b in cored:
            if merged and a <= merged[-1][1] + join:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        return merged

    def intervals(self, shift):
        """Depth intervals to draw, in log depth."""
        merged = self.cored(shift)
        if not merged:
            return [[0, 1]]
        if self.s["view"] == "range":
            if len(self.s["range"]) == 2:
                return [list(self.s["range"])]
            lo, hi = merged[0][0], merged[-1][1]
            pad = max((hi - lo) * UNCLIPPED_PAD, 2.0)
            return [[lo - pad, hi + pad]]
        m = float(self.s.get("margin", 0) or 0)
        if m <= 0:
            return merged
        out = []
        for a, b in merged:
            a, b = a - m, b + m
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out

    def apply_view(self, mode=None):
        if mode:
            self.view.set(mode)
        try:
            self.s["margin"] = max(0.0, float(self.margin.get() or 0))
        except ValueError:
            messagebox.showerror("View", "The margin must be a number.", parent=self.win)
            return
        if self.view.get() == "range":
            try:
                a, b = float(self.r_top.get()), float(self.r_base.get())
            except ValueError:
                if self.r_top.get().strip() or self.r_base.get().strip():
                    messagebox.showerror("View", "Type the top and base of the depth range (numbers).",
                                         parent=self.win)
                    return
                a = b = None                       # empty boxes: the cored range plus a little
            if a is not None:
                if b <= a:
                    messagebox.showerror("View", "The base must be deeper than the top.", parent=self.win)
                    return
                self.s["range"] = [a, b]
            else:
                self.s["range"] = []
        self.s["view"] = self.view.get()
        self.redraw()

    def whole_log(self):
        ds = [self.shift.to_log(d) if self.s["curves"][k].get("ref") == "core" else d
              for k, (d, *_) in self.curves.items() if len(d)]
        if not ds:
            messagebox.showinfo("Whole log", "Import a log first.", parent=self.win)
            return
        self.r_top.set(f"{min(float(d[0]) for d in ds):g}")
        self.r_base.set(f"{max(float(d[-1]) for d in ds):g}")
        self.apply_view("range")

    def go_to_core(self):
        k = self.goto.current()
        if k < 0 or k >= len(self.core_runs):
            return
        a, b = self.core_runs[k]
        if not (self.map.visible(a) or self.map.visible(b)):
            self.apply_view("cored")              # not in the depth range shown: switch to the cored view
        y = self.map.y(a) - 40
        self.canvas.yview_moveto(max(0.0, y / self.map.height))

    def redraw(self):
        self.s["ppu"] = self.ppu
        shift = self.shift = Shift(self.s)
        spans = self.intervals(shift)
        length = sum(b - a for a, b in spans)
        if length * self.ppu > MAX_CANVAS_PX:      # kilometres of log: shrink the scale to fit
            self.ppu = self.s["ppu"] = max(0.05, MAX_CANVAS_PX / length)
        self.map = m = DepthMap(spans, self.ppu)
        self.core_runs = self.cored(shift, CORE_RUN_GAP.get(self.unit, 10.0))
        self.goto.config(values=[f"{i + 1}:  {a:.1f} - {b:.1f} {self.unit}  ({b - a:.1f} {self.unit})"
                                 for i, (a, b) in enumerate(self.core_runs)])
        c, hd = self.canvas, self.head
        c.delete("all")
        hd.delete("all")
        self.scale_label.config(text=f"{self.ppu:.3g} px per {self.unit}")
        self.shift_label.config(text=shift.describe(self.unit))
        state = "disabled" if self.s["ties"] else "normal"
        self.bulk_entry.config(state=state)
        self.tie_list.config(values=[f"core {a:.2f} -> log {b:.2f}  ({b - a:+.2f})"
                                     for a, b in sorted(self.s["ties"])])
        self.tie_list.set("")

        x = DEPTH_W
        cols = []
        if any(r.get("dominant_lithology") not in (None, "", "n/a") for r in self.rows):
            cols.append(("Lithology", x))
            x += CORE_COL_W + 4
        if self.facies_of:
            cols.append(("Facies", x))
            x += CORE_COL_W + 4
        if self.colours:
            cols.append(("Colour", x))
            x += CORE_COL_W + 4
        self.core_x = (DEPTH_W, x)
        tracks = self.shown()
        self.track_x = []
        x += 8
        for _ in tracks:
            self.track_x.append(x)
            x += TRACK_W + 10
        width = max(x, 400)

        # gaps across everything
        for d0, d1, y0, y1, kind in m.segs:
            if kind == "gap":
                c.create_rectangle(DEPTH_W, y0, width, y1, fill="#f4f4f4", outline="", stipple="gray25")
                if y1 - y0 >= 14:
                    c.create_text(DEPTH_W + 4, (y0 + y1) / 2, anchor="w", fill=MUTED, font=("Arial", 8),
                                  text=f"gap {d1 - d0:.1f} {self.unit}")
        self.draw_depth_scale(m)
        for name, x0 in cols:
            hd.create_text(x0 + CORE_COL_W / 2, HEADER_H - 8, text=name, fill=TEXT, font=("Arial", 8, "bold"))
            if name == "Lithology":
                self.draw_lithology(x0)
            elif name == "Facies":
                self.draw_facies(x0)
            else:
                self.draw_colours(x0)
        for (key, cs, data, on_core), x0 in zip(tracks, self.track_x):
            self.draw_track(key, cs, data, on_core, x0)
        if all(cs.get("tile") for _, cs, _, _ in tracks):
            c.create_text(x + 10, 30, anchor="nw", fill=MUTED, font=("Arial", 10), justify="left",
                          text="No log curves shown yet.\n\n'Import LAS / CSV ...' to add logs, "
                               "'Import point data ...'\nfor plugs, grain size and the like, then 'Curves ...' "
                               "to choose which to show,\ntheir scales and colours.")
        # tie points
        for a, b in self.s["ties"]:
            y = m.y(b)
            c.create_line(DEPTH_W, y, width, y, fill=TIE_COLOUR, dash=(5, 3), tags="tie")
            c.create_text(width - 4, y - 2, anchor="se", fill=TIE_COLOUR, font=("Arial", 8),
                          text=f"tie: core {a:.2f} = log {b:.2f}")
        c.config(scrollregion=(0, 0, width, m.height))
        hd.config(scrollregion=(0, 0, width, HEADER_H))
        save_settings(self.project, self.s)

    def draw_depth_scale(self, m):
        c = self.canvas
        step = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000)
                     if s * self.ppu >= 30), 5000)
        for d0, d1, y0, y1, kind in m.segs:
            if kind != "data":
                continue
            k = int(np.ceil(d0 / step - 1e-9))
            while k * step <= d1 + 1e-9:
                y = m.y(k * step)
                c.create_line(DEPTH_W - 6, y, DEPTH_W, y, fill="#888888")
                c.create_text(DEPTH_W - 8, y, text=f"{k * step:g}", anchor="e", fill=TEXT, font=("Arial", 8))
                k += 1
        self.head.create_text(4, HEADER_H - 20, anchor="w", text="Log depth", fill=TEXT, font=("Arial", 8, "bold"))
        self.head.create_text(4, HEADER_H - 8, anchor="w", text=f"({self.unit})", fill=MUTED, font=("Arial", 8))

    def core_y(self, d):
        return self.map.y(float(self.shift.to_log(d)))

    def draw_facies(self, x0):
        c = self.canvas
        for r in self.rows:
            y0, y1 = self.core_y(r["depth_top"]), self.core_y(r["depth_bottom"])
            if r["status"] != "core":
                c.create_rectangle(x0, y0, x0 + CORE_COL_W, y1, fill="white", outline="#dddddd")
                continue
            code = self.facies_of.get(r["tile_file"], "?")
            col = self.facies_colour.get(code, "#bdbdbd")
            c.create_rectangle(x0, y0, x0 + CORE_COL_W, y1, fill=col, outline=col)
        # codes once per bed
        prev, start = None, None
        for r in self.rows + [None]:
            code = self.facies_of.get(r["tile_file"]) if r and r["status"] == "core" else None
            if code != prev or r is None:
                if prev and start is not None:
                    ya, yb = self.core_y(start), self.core_y(last)
                    if yb - ya >= 12:
                        col = self.facies_colour.get(prev, "#bdbdbd")
                        c.create_text(x0 + CORE_COL_W / 2, (ya + yb) / 2, text=prev, fill=text_on(col),
                                      font=("Arial", 8, "bold"))
                prev, start = code, (r["depth_top"] if r else None)
            if r:
                last = r["depth_bottom"]

    def draw_lithology(self, x0):
        c = self.canvas
        for r in self.rows:
            y0, y1 = self.core_y(r["depth_top"]), self.core_y(r["depth_bottom"])
            lith = r.get("dominant_lithology") or ""
            if r["status"] != "core" or lith in ("", "n/a"):
                c.create_rectangle(x0, y0, x0 + CORE_COL_W, y1, fill="white", outline="#dddddd")
                continue
            col = LITHOLOGY_COLOURS.get(lith, "#bdbdbd")
            c.create_rectangle(x0, y0, x0 + CORE_COL_W, y1, fill=col, outline=col)

    def draw_colours(self, x0):
        c = self.canvas
        status = {r["tile_file"]: r["status"] for r in self.rows}
        for tile, t in self.colours.items():
            if status.get(tile, "core") != "core":
                continue
            n = len(t["colours"])
            for b, col in enumerate(t["colours"]):
                d0 = t["top"] + b * (t["bot"] - t["top"]) / n
                d1 = t["top"] + (b + 1) * (t["bot"] - t["top"]) / n
                c.create_rectangle(x0, self.core_y(d0), x0 + CORE_COL_W, self.core_y(d1), fill=col, outline="")

    def scale_x(self, v, cs, x0):
        lo, hi = float(cs["min"]), float(cs["max"])
        if cs.get("log"):
            lo, hi = np.log10(max(lo, 1e-6)), np.log10(max(hi, 1e-6))
            v = np.log10(np.clip(v, 1e-6, None))
        f = (v - lo) / (hi - lo) if hi != lo else np.full_like(v, 0.5)
        return x0 + np.clip(f, 0, 1) * TRACK_W

    def draw_track(self, key, cs, data, on_core, x0):
        c, hd, m = self.canvas, self.head, self.map
        colour = cs.get("colour") or "#333333"
        # header: name, unit, scale
        unit = "" if key == "CORE_L" else cs.get("unit", "")
        hd.create_text(x0 + TRACK_W / 2, 10, text=key + (f"  ({unit})" if unit else ""), fill=colour,
                       font=("Arial", 9, "bold"))
        hd.create_line(x0, 24, x0 + TRACK_W, 24, fill=colour, width=2)
        hd.create_text(x0, 36, anchor="w", text=f"{float(cs['min']):g}", fill=TEXT, font=("Arial", 8))
        hd.create_text(x0 + TRACK_W, 36, anchor="e", text=f"{float(cs['max']):g}", fill=TEXT, font=("Arial", 8))
        if cs.get("log"):
            hd.create_text(x0 + TRACK_W / 2, 36, text="log", fill=MUTED, font=("Arial", 8))
        if key == "CORE_L":
            hd.create_text(x0 + TRACK_W / 2, HEADER_H - 6, text="core photo lightness", fill=MUTED,
                           font=("Arial", 7))
        elif cs.get("tile") == "grain" and not cs.get("log"):
            for name, phi in GRAIN_AXIS:
                if min(cs["min"], cs["max"]) <= phi <= max(cs["min"], cs["max"]):
                    hd.create_text(float(self.scale_x(phi, cs, x0)), HEADER_H - 6, text=name, fill=MUTED,
                                   font=("Arial", 6))
        elif cs.get("tile"):
            hd.create_text(x0 + TRACK_W / 2, HEADER_H - 6, fill=MUTED, font=("Arial", 7),
                           text="from the tile descriptions")
        elif cs.get("points"):
            hd.create_text(x0 + TRACK_W / 2, HEADER_H - 6, fill=MUTED, font=("Arial", 7),
                           text="points, core depths" if on_core else "points, log depths")
        # frame and grid (grain size: lines at the class boundaries)
        grid = [x0 + g * TRACK_W for g in (0.25, 0.5, 0.75)]
        if cs.get("tile") == "grain" and not cs.get("log"):
            grid = [float(self.scale_x(p, cs, x0)) for p in GRAIN_LIMITS
                    if min(cs["min"], cs["max"]) < p < max(cs["min"], cs["max"])]
        for d0, d1, y0, y1, kind in m.segs:
            if kind == "data":
                c.create_rectangle(x0, y0, x0 + TRACK_W, y1, outline="#bbbbbb")
                for g in grid:
                    c.create_line(g, y0, g, y1, fill=GRID)
        # curve
        depth, vals, *ends = data
        if on_core:
            depth = self.shift.to_log(depth)
        if cs.get("points"):
            self.draw_points(cs, depth, vals, ends, x0, colour)
            return
        for d0, d1, y0, y1, kind in m.segs:
            if kind != "data":
                continue
            sel = (depth >= d0) & (depth <= d1)
            if not sel.any():
                continue
            ds, vs = depth[sel], vals[sel]
            ys = y0 + (ds - d0) / (d1 - d0) * (y1 - y0) if d1 > d0 else np.full_like(ds, y0)
            xs = self.scale_x(vs, cs, x0)
            ok = ~np.isnan(vs)
            if len(ys) > 3 * (y1 - y0):          # many samples per pixel: min / max per pixel row
                xs, ys, ok = envelope(xs, ys, ok)
            # break the line at missing values
            start = None
            for i in range(len(ok) + 1):
                if i < len(ok) and ok[i]:
                    if start is None:
                        start = i
                elif start is not None:
                    if i - start >= 2:
                        pts = np.column_stack([xs[start:i], ys[start:i]]).ravel().tolist()
                        c.create_line(*pts, fill=colour, width=1.5)
                    start = None

    def draw_points(self, cs, depth, vals, ends, x0, colour):
        """Point data: range bars behind, then the line (if asked for), then the dots."""
        c, style = self.canvas, cs.get("style") or POINT_STYLES[0]
        pale = lighter(colour)
        for d0, d1, y0, y1, kind in self.map.segs:
            sel = (depth >= d0 - 1e-6) & (depth <= d1 + 1e-6)
            if kind != "data" or not sel.any():
                continue
            ys = y0 + (depth[sel] - d0) / (d1 - d0) * (y1 - y0) if d1 > d0 else np.full(sel.sum(), y0)
            xs = np.where(np.isnan(vals[sel]), np.nan, self.scale_x(vals[sel], cs, x0))
            if ends:
                lo, hi = (np.where(np.isnan(e[sel]), np.nan, self.scale_x(e[sel], cs, x0)) for e in ends)
                for a, b, y in zip(lo, hi, ys):
                    if not (np.isnan(a) or np.isnan(b)):
                        c.create_line(a, y, b, y, fill=pale, width=3)
            ok = ~np.isnan(xs)
            if "line" in style.lower() and ok.sum() > 1:
                runs = [np.flatnonzero(ok)]
                if cs.get("tile"):              # tile logs: no line across missing core or tiles without a value
                    runs = np.split(runs[0], np.flatnonzero(np.diff(runs[0]) > 1) + 1)
                for i in runs:
                    if len(i) > 1:
                        c.create_line(*np.column_stack([xs[i], ys[i]]).ravel().tolist(), fill=colour, width=1.5)
            if style.startswith("Dots") or ok.sum() == 1:
                for x, y in zip(xs[ok], ys[ok]):
                    c.create_oval(x - POINT_R, y - POINT_R, x + POINT_R, y + POINT_R, fill=colour, outline=colour)

    # ----- hover readout -----
    def on_motion(self, e):
        if not hasattr(self, "map"):            # still opening
            return
        y = self.canvas.canvasy(e.y)
        d = self.map.depth(y)
        core = float(self.shift.to_core(d))
        parts = [f"log depth {d:.2f}  core depth {core:.2f} {self.unit}"]
        tile = next((r for r in self.rows if r["depth_top"] <= core < r["depth_bottom"]), None)
        if tile and tile["status"] == "core":
            what = [tile.get("dominant_lithology") or ""]
            if self.facies_of.get(tile["tile_file"]):
                what.append(f"facies {self.facies_of[tile['tile_file']]}")
            what = ", ".join(w for w in what if w and w != "n/a")
            if what:
                parts.append(what)
        for key, cs, (depth, vals, *ends), on_core in self.shown():
            at = core if on_core else d
            ok = ~np.isnan(vals)
            if cs.get("tile"):                  # the tile under the pointer, in the words of its description
                if tile and not np.isnan(tile_value(cs["tile"], tile)[0]):
                    if cs["tile"] == "grain":
                        parts.append(f"{key} {tile['grain_size']} ({tile.get('grain_size_finest') or '?'} - "
                                     f"{tile.get('grain_size_coarsest') or '?'})")
                    else:
                        parts.append(f"{key} {tile['sand_percent']}%")
                continue
            if cs.get("points"):                # the measurement under the pointer, if there is one
                if ok.any():
                    k = np.flatnonzero(ok)[np.argmin(np.abs(depth[ok] - at))]
                    if abs(depth[k] - at) * self.ppu <= 6:
                        bar = f" [{ends[0][k]:.4g} - {ends[1][k]:.4g}]" if ends else ""
                        parts.append(f"{key} {vals[k]:.4g}{bar} at {depth[k]:.2f}")
                continue
            if ok.any() and depth[ok][0] <= at <= depth[ok][-1]:
                parts.append(f"{key} {np.interp(at, depth[ok], vals[ok]):.4g}")
        if self.tie_stage == "core":
            parts.insert(0, "TIE: click a feature on the core columns  (Esc cancels)")
        elif self.tie_stage == "log":
            parts.insert(0, f"TIE: core {self.tie_core:.2f} - now click the same feature on a log track")
        self.status.config(text="   |   ".join(parts), fg=TIE_COLOUR if self.tie_stage else MUTED)
        self.canvas.delete("cross")
        self.canvas.create_line(DEPTH_W, y, self.canvas.bbox("all")[2] if self.canvas.bbox("all") else 2000, y,
                                fill="#999999", dash=(2, 4), tags="cross")

    # ----- depth shift -----
    def apply_bulk(self, step=0.0):
        if self.s["ties"]:
            return
        try:
            v = float(self.bulk.get() or 0) + step
        except ValueError:
            messagebox.showerror("Shift", "The shift must be a number.", parent=self.win)
            return
        self.s["bulk_shift"] = round(v, 4)
        self.bulk.set(f"{self.s['bulk_shift']:g}")
        self.redraw()

    def start_tie(self):
        self.tie_stage, self.tie_core = "core", None
        self.tie_btn.config(relief="sunken", bg="#ffd0d0")
        self.status.config(text="TIE: click a feature on the core columns (Facies / Colour or CORE_L)  "
                                "(Esc cancels)", fg=TIE_COLOUR)

    def cancel_tie(self):
        self.tie_stage, self.tie_core = None, None
        self.tie_btn.config(relief="raised", bg="SystemButtonFace")
        self.canvas.delete("tiemark")

    def on_click(self, e):
        if not self.tie_stage or not hasattr(self, "map"):
            return
        y = self.canvas.canvasy(e.y)
        d = self.map.depth(y)
        if self.tie_stage == "core":
            self.tie_core = round(float(self.shift.to_core(d)), 3)
            self.tie_stage = "log"
            self.canvas.create_line(self.core_x[0], y, self.core_x[1], y, fill=TIE_COLOUR, width=3, tags="tiemark")
            self.on_motion(e)
            return
        ties = self.s["ties"] + [[self.tie_core, round(d, 3)]]
        if not ties_valid(ties):
            messagebox.showerror("Tie point", "That tie point crosses another one: a deeper core depth must "
                                              "match a deeper log depth.", parent=self.win)
            self.cancel_tie()
            return
        self.s["ties"] = sorted(ties)
        self.cancel_tie()
        self.redraw()

    def delete_tie(self):
        k = self.tie_list.current()
        if k < 0:
            messagebox.showinfo("Delete tie", "Choose a tie point in the list first.", parent=self.win)
            return
        del self.s["ties"][k]
        self.redraw()

    def clear_ties(self):
        if self.s["ties"] and messagebox.askyesno("Clear ties", "Remove all tie points? (The single shift "
                                                  "is used again.)", parent=self.win):
            self.s["ties"] = []
            self.redraw()

    def import_ties(self):
        """Tie points from a CSV file: core depth plus log depth, or core depth plus shift."""
        p = filedialog.askopenfilename(parent=self.win, title="Import tie points",
                                       filetypes=[("Tables", "*.csv *.txt *.tsv"), ("All files", "*.*")])
        if not p:
            return
        try:
            table = read_point_table(p)
        except Exception as e:
            messagebox.showerror("Import ties", f"{os.path.basename(p)}: {e}", parent=self.win)
            return
        ties = TieImportDialog(self, os.path.basename(p), table).result
        if not ties:
            return
        if self.s["ties"]:
            keep = messagebox.askyesnocancel(
                "Import ties", f"There are {len(self.s['ties'])} tie points already.\n\nYes: keep them and add the "
                f"{len(ties)} from the file (a file tie at the same core depth replaces the old one)\nNo: replace "
                f"them all with the ones from the file", parent=self.win)
            if keep is None:
                return
            if keep:                            # a tie from the file replaces one at the same core depth
                new = {round(c, 3) for c, _ in ties}
                ties = [t for t in self.s["ties"] if round(float(t[0]), 3) not in new] + ties
                if not ties_valid(ties):
                    messagebox.showerror("Import ties", "Together with the tie points already there, some would "
                                         "cross (a deeper core depth must match a deeper log depth). Nothing was "
                                         "changed: choose No to replace them instead.", parent=self.win)
                    return
        self.s["ties"] = sorted(ties)
        self.redraw()
        self.status.config(text=f"{len(ties)} tie points from {os.path.basename(p)}.", fg=MUTED)

    # ----- import and curves -----
    def ask_depths(self, extents, importing):
        """Ask which log depths to save. extents: [(file name, top, base)].
        Returns "all", (top, base), or None if cancelled."""
        unit, result = self.unit, {"value": None}
        win = tk.Toplevel(self.win)
        win.title("Depths to save" if importing else "Trim depths")
        win.transient(self.win)
        win.resizable(False, False)
        info = [f"{n}:  {a:.1f} - {b:.1f} {unit}" for n, a, b in extents[:8]]
        if len(extents) > 8:
            info.append(f"... and {len(extents) - 8} more")
        cored = self.cored(Shift(self.s))
        top, base = tk.StringVar(), tk.StringVar()
        if cored:
            a, b = cored[0][0], cored[-1][1]
            info.append(f"Core (at the current shift):  {a:.1f} - {b:.1f} {unit}")
            m = TRIM_MARGIN.get(unit, 50.0)
            top.set(f"{max(0.0, np.floor((a - m) / 10) * 10):g}")
            base.set(f"{np.ceil((b + m) / 10) * 10:g}")
        tk.Label(win, text="\n".join(info), justify="left").pack(anchor="w", padx=14, pady=(12, 6))
        mode = tk.StringVar(value="all" if importing else "range")
        if importing:
            tk.Radiobutton(win, text="Save the whole log", variable=mode, value="all").pack(anchor="w", padx=10)
        row = tk.Frame(win)
        row.pack(anchor="w", padx=10, pady=2)
        if importing:
            tk.Radiobutton(row, text="Save only", variable=mode, value="range").pack(side=tk.LEFT)
        else:
            tk.Label(row, text="Keep only").pack(side=tk.LEFT, padx=4)
        for label, var in (("from", top), ("to", base)):
            tk.Label(row, text=label).pack(side=tk.LEFT, padx=(4, 1))
            e = tk.Entry(row, textvariable=var, width=9)
            e.pack(side=tk.LEFT)
            e.bind("<FocusIn>", lambda ev: mode.set("range"))
        tk.Label(row, text=f"{unit}  (log depth)").pack(side=tk.LEFT, padx=4)
        note = "Leave some log above and below the core, for matching core to log depths."
        if not importing:
            note += ("\nThis cuts the project's copies in the WellLogs folder. To get other depths back, "
                     "import the original files again.")
        tk.Label(win, text=note, fg=MUTED, justify="left", wraplength=470).pack(anchor="w", padx=14, pady=6)

        def ok(*_):
            if mode.get() == "all":
                result["value"] = "all"
            else:
                try:
                    a, b = float(top.get()), float(base.get())
                except ValueError:
                    messagebox.showerror("Depths", "Type the top and base depths (numbers).", parent=win)
                    return
                if not b > a:
                    messagebox.showerror("Depths", "The base must be deeper than the top.", parent=win)
                    return
                result["value"] = (a, b)
            win.destroy()
        bf = tk.Frame(win)
        bf.pack(pady=(4, 12))
        tk.Button(bf, text="OK" if importing else "Trim", width=12, font=("Arial", 10, "bold"),
                  command=ok).pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
        win.bind("<Return>", ok)
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        self.win.wait_window(win)
        return result["value"]

    def trim_files(self):
        """Cut the logs already in the project to a depth range."""
        logs, problems = [], []
        for name in self.s["files"]:
            try:
                raw = read_raw(os.path.join(folder(self.project), name), self.unit)
                logs.append((name, raw, float(np.nanmin(raw["depth"])), float(np.nanmax(raw["depth"]))))
            except Exception as e:
                problems.append(f"{name}: {e}")
        if not logs:
            messagebox.showinfo("Trim depths", "\n".join(problems) or "Import a log first.", parent=self.win)
            return
        depths = self.ask_depths([(n, a, b) for n, _, a, b in logs], importing=False)
        if not depths:
            return
        before = after = 0
        for name, raw, _, _ in logs:
            path = os.path.join(folder(self.project), name)
            size = os.path.getsize(path)
            try:
                nd = trim_log_file(path, path, self.unit, *depths, no_data=trimmed_no_data(self.s, name), raw=raw)
            except Exception as e:
                problems.append(f"{name}: left as it was - {e}.")
                continue
            self.s["trimmed"][name] = {"range": list(depths), "no_data": nd}
            save_settings(self.project, self.s)
            before, after = before + size, after + os.path.getsize(path)
        self.load_data()
        self.redraw()
        msg = f"Saved log files: {before / 1e6:.1f} MB before, {after / 1e6:.1f} MB now." if before else \
            "Nothing was trimmed."
        messagebox.showinfo("Trim depths", msg + ("\n\n" + "\n".join(problems) if problems else ""),
                            parent=self.win)

    def import_files(self):
        paths = filedialog.askopenfilenames(parent=self.win, title="Import well logs",
                                            filetypes=[("Well logs", "*.las *.LAS *.csv *.txt"),
                                                       ("All files", "*.*")])
        if not paths:
            return
        os.makedirs(folder(self.project), exist_ok=True)
        added, problems, logs = [], [], []
        for p in paths:
            try:
                raw = read_raw(p, self.unit)
                if np.isnan(raw["depth"]).all():
                    raise ValueError("no depths found.")
                logs.append((p, raw))
            except Exception as e:
                problems.append(f"{os.path.basename(p)}: {e}")
        depths = self.ask_depths([(os.path.basename(p), float(np.nanmin(r["depth"])), float(np.nanmax(r["depth"])))
                                  for p, r in logs], importing=True) if logs else "all"
        if not depths:
            return
        for p, raw in logs:
            name = os.path.basename(p)
            dest = os.path.join(folder(self.project), name)
            in_place = os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(dest))
            no_data = trimmed_no_data(self.s, name) if in_place else None     # already a trimmed copy
            try:
                if depths != "all":
                    no_data = trim_log_file(p, dest, self.unit, *depths, no_data=no_data, raw=raw)
                    self.s["trimmed"][name] = {"range": list(depths), "no_data": no_data}
                    raw = read_raw(dest, self.unit)
                elif not in_place:
                    shutil.copy2(p, dest)
                    self.s["trimmed"].pop(name, None)
            except Exception as e:
                problems.append(f"{name}: not imported - {e}.")
                continue
            d = clean_log(raw, no_data)
            if name not in self.s["files"]:
                self.s["files"].append(name)
            any_common = any(k.upper() in COMMON_CURVES for k in d["curves"])
            for n_col, (col, (u, v)) in enumerate(d["curves"].items()):
                if any(c["file"] == name and c["column"] == col for c in self.s["curves"].values()):
                    continue
                key = col
                k = 2
                while key in self.s["curves"] or key == "CORE_L":
                    key, k = f"{col}_{k}", k + 1
                ok = v[~np.isnan(v)]
                lo, hi = nice_range(ok)
                log = bool(RESISTIVITY.match(col)) and lo > 0
                self.s["curves"][key] = {
                    "file": name, "column": col, "note": name, "unit": u, "min": lo, "max": hi, "log": log,
                    "show": (col.upper() in COMMON_CURVES) if any_common else n_col < 3,
                    "colour": CURVE_COLOURS[len(self.s["curves"]) % len(CURVE_COLOURS)]}
                added.append(key)
            if d["unit"] is None:
                problems.append(f"{name}: depth unit not stated in the file - taken as {self.unit}.")
            elif d["unit"] != self.unit:
                problems.append(f"{name}: depths converted from {d['unit']} to {self.unit}.")
        save_settings(self.project, self.s)
        self.load_data()
        self.redraw()
        msg = f"{len(added)} curve(s) added." + ("\n\n" + "\n".join(problems) if problems else "")
        msg += "\n\nUse 'Curves ...' to choose which to show and their scales."
        messagebox.showinfo("Import", msg, parent=self.win)

    def import_points(self):
        """Point data (plugs, grain size ...): one dialog per file, then new curves beside the core."""
        paths = filedialog.askopenfilenames(parent=self.win, title="Import point data",
                                            filetypes=[("Tables", "*.csv *.txt *.tsv"), ("All files", "*.*")])
        added, s = [], self.s
        for p in paths:
            name = os.path.basename(p)
            try:
                table = read_point_table(p)
            except Exception as e:
                messagebox.showerror("Import point data", f"{name}: {e}", parent=self.win)
                continue
            stem, ext = os.path.splitext(name)
            if name.lower() in (f.lower() for f in s["files"]):     # also in the project as a log: keep both
                name = f"{stem}_points{ext}"
            name = next((f for f in s["points"] if f.lower() == name.lower()), name)
            dest = os.path.join(folder(self.project), name)
            in_place = os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(dest))
            if name in s["points"] and not in_place and not messagebox.askyesno(
                    "Import point data", f"{name} is already in the project. Replace it?", parent=self.win):
                continue
            choice = PointImportDialog(self, os.path.basename(p), table).result
            if not choice:
                continue
            try:
                os.makedirs(folder(self.project), exist_ok=True)
                if not in_place:
                    shutil.copy2(p, dest)
            except OSError as e:
                messagebox.showerror("Import point data", f"{name}: not imported - {e}", parent=self.win)
                continue
            s["points"][name] = {"depth": choice["depth"], "unit": choice["unit"]}
            new = {}
            for c in choice["curves"]:
                old = next((k for k, o in s["curves"].items() if o["file"] == name and o["column"] == c["column"]),
                           None)
                c["file"] = name
                c["note"] = name
                if old:                                             # imported before: keep its place, colour, note
                    c["colour"] = s["curves"][old]["colour"]
                    c["note"] = curve_note(s["curves"][old])
                    s["curves"][old] = c
                    added.append(old)
                    continue
                key, k = c["column"], 2
                while key in s["curves"] or key in new or key == "CORE_L":
                    key, k = f"{c['column']}_{k}", k + 1
                c["colour"] = CURVE_COLOURS[(len(s["curves"]) + len(new)) % len(CURVE_COLOURS)]
                new[key] = c
                added.append(key)
            if s["core_l"].get("pos", 0):
                s["core_l"]["pos"] += len(new)
            s["curves"] = {**new, **s["curves"]}                    # first in the list: next to the core
        if added:
            save_settings(self.project, s)
            self.load_data()
            self.redraw()
            self.status.config(text=f"Point data loaded: {', '.join(added)}.  'Curves ...' sets the scales, colours, "
                                    "order, dots / line and core / log depths.")

    def curves_dialog(self):
        CurvesDialog(self)

    def export(self):
        path, n = write_tile_logs_csv(self.project, self.rows, self.unit)
        if not n:
            messagebox.showinfo("Export", "Show at least one log curve first.", parent=self.win)
            return
        if messagebox.askyesno("Export", f"{n} curve(s) averaged over every core tile (after the depth "
                               f"shift):\n\n{path}\n\nThe same values are added to Step 9's chat files "
                               f"(Make chat files).\n\nOpen the folder?", parent=self.win):
            os.startfile(os.path.dirname(path))

    def export_all(self):
        old = self.status.cget("text")
        self.status.config(text="Writing all log values (a densely sampled log can take a little while) ...")
        self.win.config(cursor="watch")
        self.win.update()
        try:
            path, names, points, problems = write_all_logs_csv(self.project, self.rows, self.unit)
        except Exception as e:
            messagebox.showerror("Export", f"Could not write the log values:\n{e}", parent=self.win)
            return
        finally:
            self.win.config(cursor="")
            self.status.config(text=old)
        if path is None:
            messagebox.showinfo("Export", "No log curves loaded: import a LAS / CSV file first."
                                + ("\n\n" + "\n".join(problems) if problems else ""), parent=self.win)
            return
        msg = (f"{len(names)} curve(s) at full sampling, as in this project (trimmed, renamed, "
               f"no-data removed):\n{', '.join(names)}\n\n"
               f"Depth column DEPTH_{self.unit} is log depth; CORE_DEPTH_{self.unit} (last column) is the "
               f"matching core depth after the depth shift.\n\n{path}\n\n"
               "A curve made from these (e.g. V-shale) can be brought back with Import LAS / CSV.")
        if any(c.get("tile") for c in self.s["curves"].values()):
            msg += ("\n\nLogs from the tile descriptions (grain size in phi, sand %) have the value of the tile at "
                    "each depth, and are blank outside the core.")
        if points:
            msg += f"\n\nPoint data not included: {', '.join(points)}."
        if problems:
            msg += "\n\nNot read:\n" + "\n".join(problems)
        if messagebox.askyesno("Export", msg + "\n\nOpen the folder?", parent=self.win):
            os.startfile(os.path.dirname(path))

    def save_png(self):
        """The whole display (header and tracks): PNG or vector PDF, one long page or pages of N ft / m."""
        self.canvas.delete("cross")
        self.canvas.delete("tiemark")
        data = [sg for sg in self.map.segs if sg[4] == "data"]
        if not data:
            return
        name = os.path.basename(os.path.normpath(self.project))
        core_export.save_log_dialog(self.win, head=self.head, canvas=self.canvas, depth_map=self.map, ppu=self.ppu,
                                    unit=self.unit, dmin=data[0][0], dmax=data[-1][1],
                                    folder=core_export._folder(self.project, SUMMARY_FOLDER_NAME),
                                    base_name=f"{name}_well_logs", title=f"{name}  -  Well logs vs core  "
                                    f"({self.shift.describe(self.unit)})", skip_tags=("cross", "tiemark"))

    def close(self):
        save_settings(self.project, self.s)
        self.win.destroy()


# ---------------------------------------------------------------------------
# Crossover viewer: two curves on one track, shaded where they cross
# ---------------------------------------------------------------------------
DENSITY_NAMES = re.compile(r"^(RHOB|RHOZ|RHO8|DEN|ZDEN|RHO|DENS)", re.I)
NEUTRON_NAMES = re.compile(r"^(NPHI|TNPH|HTNP|NPOR|NEU|NPHI_LS|CNC|PHIN)", re.I)
CROSS_MAX_POINTS = 30000            # samples drawn; more are thinned for drawing (statistics use all)


class _ScaleRow:
    """One curve of the crossover viewer: curve choice, left / right edge sliders and boxes, reverse, log."""
    def __init__(self, parent, title, viewer, key):
        self.v, self.quiet = viewer, False
        self.box = tk.LabelFrame(parent, text=f" {title} ")
        self.box.pack(fill=tk.X, padx=10, pady=2)
        self.curve = ttk.Combobox(self.box, state="readonly", width=16, values=viewer.keys)
        self.curve.pack(side=tk.LEFT, padx=6, pady=3)
        self.curve.bind("<<ComboboxSelected>>", lambda e: self.set_curve(self.curve.get()))
        self.swatch = tk.Label(self.box, width=2, relief="solid", bd=1)
        self.swatch.pack(side=tk.LEFT, padx=(0, 8))
        self.ends = []
        for side in ("Left edge", "Right edge"):
            tk.Label(self.box, text=side).pack(side=tk.LEFT, padx=(6, 2))
            var = tk.StringVar()
            e = tk.Entry(self.box, textvariable=var, width=9)
            e.pack(side=tk.LEFT)
            e.bind("<Return>", lambda ev: self.typed())
            e.bind("<FocusOut>", lambda ev: self.typed())
            sc = tk.Scale(self.box, orient=tk.HORIZONTAL, length=230, showvalue=False,
                          command=lambda x: self.slid())
            sc.pack(side=tk.LEFT, padx=(2, 6))
            self.ends.append((var, sc))
        tk.Button(self.box, text="Reverse", command=self.reverse).pack(side=tk.LEFT, padx=4)
        self.log = tk.BooleanVar()
        self.log_box = tk.Checkbutton(self.box, text="log scale", variable=self.log, command=self.toggle_log)
        self.log_box.pack(side=tk.LEFT, padx=4)
        self.unit_label = tk.Label(self.box, fg=MUTED)
        self.unit_label.pack(side=tk.LEFT, padx=6)
        self.set_curve(key)

    # value <-> slider space (log10 for a log scale)
    def t(self, x):
        return np.log10(max(x, 1e-6)) if self.log.get() else x

    def ti(self, x):
        return 10 ** x if self.log.get() else x

    def set_curve(self, key, left=None, right=None):
        self.key = key
        self.curve.set(key)
        cs = self.v.lw.s["curves"][key]
        self.colour = cs.get("colour") or "#333333"
        self.swatch.config(bg=self.colour)
        vals = self.v.lw.curves[key][1]
        ok = vals[np.isfinite(vals)]
        self.positive = bool(len(ok)) and ok.min() > 0
        self.log.set(bool(cs.get("log")) and self.positive)
        self.log_box.config(state="normal" if self.positive else "disabled")
        self.data = (float(ok.min()), float(ok.max())) if len(ok) else (0.0, 1.0)
        lo = float(cs.get("min", self.data[0])) if left is None else left
        hi = float(cs.get("max", self.data[1])) if right is None else right
        self.unit_label.config(text=self.v.lw.curves[key][2] or "")
        self.set_ends(lo, hi)

    def bounds(self, lo, hi):
        """Slider range: the data and the given ends, with some room either side."""
        pts = [self.t(x) for x in (*self.data, lo, hi)]
        a, b = min(pts), max(pts)
        pad = (b - a) * 0.25 or 1.0
        return a - pad, b + pad

    def set_ends(self, lo, hi):
        self.quiet = True
        a, b = self.bounds(lo, hi)
        res = 10 ** np.floor(np.log10((b - a) / 1000))
        for (var, sc), x in zip(self.ends, (lo, hi)):
            sc.config(from_=a, to=b, resolution=res)
            sc.set(self.t(x))
            var.set(f"{x:.4g}")
        self.quiet = False
        self.v.schedule()

    def values(self):
        out = []
        for var, sc in self.ends:
            try:
                out.append(float(var.get()))
            except ValueError:
                out.append(self.ti(float(sc.get())))
        return out

    def slid(self):
        if self.quiet:
            return
        for var, sc in self.ends:
            var.set(f"{self.ti(float(sc.get())):.4g}")
        self.v.schedule()

    def typed(self):
        try:
            lo, hi = (float(var.get()) for var, _ in self.ends)
        except ValueError:
            return
        if self.log.get() and min(lo, hi) <= 0:
            self.log.set(False)
        self.set_ends(lo, hi)

    def reverse(self):
        lo, hi = self.values()
        self.set_ends(hi, lo)

    def toggle_log(self):
        lo, hi = self.values()
        if self.log.get():
            lo, hi = (x if x > 0 else self.data[0] for x in (lo, hi))
        self.set_ends(lo, hi)

    def position(self, v):
        """Values -> position across the track (0 = left edge, 1 = right edge); not clipped."""
        lo, hi = self.values()
        if self.log.get():
            lo, hi, v = np.log10(max(lo, 1e-6)), np.log10(max(hi, 1e-6)), np.log10(np.clip(v, 1e-6, None))
        return (v - lo) / (hi - lo) if hi != lo else np.full_like(v, 0.5)

    def label_at(self, f):
        lo, hi = self.values()
        if self.log.get():
            lo, hi = np.log10(max(lo, 1e-6)), np.log10(max(hi, 1e-6))
        return f"{self.ti(lo + f * (hi - lo)):.3g}"


class CrossoverWindow:
    """Quick look: two curves superimposed on one track, each with its own scale, the space between
    them shaded where one crosses the other (e.g. density-neutron gas crossover)."""
    def __init__(self, lw):
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        self.lw = lw
        self.keys = [k for k in ordered_keys(lw.s) if k in lw.curves and k in lw.s["curves"]
                     and (lw.s["curves"][k].get("tile") or not lw.s["curves"][k].get("points"))]
        if len(self.keys) < 2:
            messagebox.showinfo("Crossover", "Import at least two continuous log curves first.", parent=lw.win)
            return
        self.after_id = None
        win = self.win = tk.Toplevel(lw.win)
        win.title(f"Crossover viewer - {os.path.basename(lw.project)}")
        win.geometry(f"1250x{win.winfo_screenheight() - 120}+60+30")

        a, b, ends = self.default_pair()
        self.ready = False
        self.rows = [_ScaleRow(win, "Curve A", self, a), _ScaleRow(win, "Curve B", self, b)]
        for row, e in zip(self.rows, ends):
            if e:
                row.set_ends(*e)

        opt = tk.Frame(win)
        opt.pack(fill=tk.X, padx=10, pady=(4, 2))
        self.fill = []
        for text, colour in (("Shade where A is right of B", "#bdbdbd"), ("Shade where B is right of A", "#f2c200")):
            on = tk.BooleanVar(value=True)
            tk.Checkbutton(opt, text=text, variable=on, command=self.schedule).pack(side=tk.LEFT)
            btn = tk.Button(opt, width=2, bg=colour, relief="solid", bd=1)
            btn.config(command=lambda b_=btn: self.pick_colour(b_))
            btn.pack(side=tk.LEFT, padx=(0, 14))
            self.fill.append((on, btn))
        tk.Button(opt, text="Swap A / B", command=self.swap).pack(side=tk.LEFT, padx=6)
        tk.Label(opt, text=f"   Log depth ({lw.unit}) from").pack(side=tk.LEFT)
        spans = lw.intervals(lw.shift)
        self.top, self.base = tk.StringVar(value=f"{spans[0][0]:g}"), tk.StringVar(value=f"{spans[-1][1]:g}")
        for label, var in ((None, self.top), ("to", self.base)):
            if label:
                tk.Label(opt, text=label).pack(side=tk.LEFT, padx=2)
            e = tk.Entry(opt, textvariable=var, width=9)
            e.pack(side=tk.LEFT)
            e.bind("<Return>", lambda ev: self.draw())
        tk.Button(opt, text="Cored", command=self.cored_range).pack(side=tk.LEFT, padx=(6, 2))
        tk.Button(opt, text="Whole log", command=self.whole).pack(side=tk.LEFT, padx=2)
        tk.Button(opt, text="Apply", command=self.draw).pack(side=tk.LEFT, padx=2)
        tk.Label(opt, text="   Show").pack(side=tk.LEFT)
        self.window = tk.StringVar()
        e = tk.Entry(opt, textvariable=self.window, width=6)
        e.pack(side=tk.LEFT)
        e.bind("<Return>", lambda ev: self.draw())
        tk.Label(opt, text=f"{lw.unit} at a time (blank = all; move with the slider)").pack(side=tk.LEFT, padx=2)
        tk.Button(opt, text="Save picture (PNG / PDF) ...", command=self.save_png).pack(side=tk.RIGHT)

        self.stats = tk.Label(win, fg=MUTED, anchor="w", font=("Consolas", 9))
        self.stats.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(0, 6))
        plot = tk.Frame(win)          # made before the plot inside it (a later frame would cover the plot)
        self.fig = Figure(figsize=(8, 10), dpi=96)
        self.mpl = FigureCanvasTkAgg(self.fig, master=plot)
        tools = NavigationToolbar2Tk(self.mpl, win, pack_toolbar=False)     # zoom / pan into a bed
        tools.pack(side=tk.BOTTOM, fill=tk.X, padx=10)
        plot.pack(fill=tk.BOTH, expand=True, padx=10)
        # depth window slider: top of the shown window, shallow at the top like the log
        self.pos = tk.Scale(plot, orient=tk.VERTICAL, showvalue=True, length=200, state="disabled",
                            command=lambda x: self.schedule())
        self.pos.pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 0))
        self.mpl.get_tk_widget().pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.mpl.get_tk_widget().bind("<MouseWheel>", self.wheel)
        self.ready = True
        self.draw()

    def default_pair(self):
        """Density and neutron on the usual scales when both are there; else the first two shown curves."""
        den = next((k for k in self.keys if DENSITY_NAMES.match(k) or
                    DENSITY_NAMES.match(self.lw.s["curves"][k].get("column", ""))), None)
        neu = next((k for k in self.keys if NEUTRON_NAMES.match(k) or
                    NEUTRON_NAMES.match(self.lw.s["curves"][k].get("column", ""))), None)
        if den and neu:
            nv = self.lw.curves[neu][1]
            pu = np.nanmedian(nv) > 1.5                         # neutron in porosity units, not v/v
            return den, neu, [(1.95, 2.95), (45.0, -15.0) if pu else (0.45, -0.15)]
        shown = [k for k in self.keys if self.lw.s["curves"][k].get("show")] + self.keys
        first = shown[0]
        second = next(k for k in shown if k != first)
        return first, second, [None, None]

    def pick_colour(self, btn):
        c = colorchooser.askcolor(btn.cget("bg"), parent=self.win)[1]
        if c:
            btn.config(bg=c)
            self.schedule()

    def swap(self):
        (ka, ea), (kb, eb) = ((r.key, r.values()) for r in self.rows)
        self.rows[0].set_curve(kb, *eb)
        self.rows[1].set_curve(ka, *ea)

    def cored_range(self):
        runs = self.lw.cored(self.lw.shift)
        if runs:
            self.top.set(f"{runs[0][0]:g}")
            self.base.set(f"{runs[-1][1]:g}")
            self.draw()

    def whole(self):
        ds = [self.log_curve(k)[0] for k in self.keys if len(self.lw.curves[k][0])]
        self.top.set(f"{min(float(np.nanmin(d)) for d in ds):g}")
        self.base.set(f"{max(float(np.nanmax(d)) for d in ds):g}")
        self.draw()

    def schedule(self):
        """Redraw shortly after the last slider move (not at every pixel of it)."""
        if not getattr(self, "ready", False):
            return
        if self.after_id:
            self.win.after_cancel(self.after_id)
        self.after_id = self.win.after(120, self.draw)

    def log_curve(self, key):
        """(log depth, values) of a curve; the tile logs are on core depths, so they go through the shift."""
        d, v = self.lw.curves[key][:2]
        return (self.lw.shift.to_log(d) if self.lw.s["curves"][key].get("tile") else d), v

    def tile_log_at(self, key, z):
        """A tile log at these log depths: the value of the tile each falls in, blank outside the core."""
        tiles = sorted((r for r in self.lw.rows if r["status"] == "core"), key=lambda r: r["depth_top"])
        kind = self.lw.s["curves"][key]["tile"]
        return values_at_depth([tile_value(kind, r)[0] for r in tiles], tiles, self.lw.shift.to_core(z))

    def data(self, top, base):
        """Depth and both curves on A's samples within the range (B interpolated when its depths differ).
        A tile log with a well log: on the well log's samples."""
        (za, va), (zb, vb) = (self.log_curve(r.key) for r in self.rows)
        tile_a, tile_b = (bool(self.lw.s["curves"][r.key].get("tile")) for r in self.rows)
        if tile_a != tile_b:
            z, v = (zb, vb) if tile_a else (za, va)
            sel = (z >= top) & (z <= base)
            t = self.tile_log_at(self.rows[0 if tile_a else 1].key, z[sel])
            return (z[sel], t, v[sel]) if tile_a else (z[sel], v[sel], t)
        sel = (za >= top) & (za <= base)
        z, a = za[sel], va[sel]
        if len(zb) == len(za) and np.allclose(zb, za, equal_nan=True):
            b = vb[sel]
        else:
            ok = np.isfinite(vb)
            b = np.interp(z, zb[ok], vb[ok], left=np.nan, right=np.nan) if ok.sum() > 1 else np.full_like(z, np.nan)
        return z, a, b

    def draw(self):
        self.after_id = None
        try:
            top, base = float(self.top.get()), float(self.base.get())
        except ValueError:
            return
        if base <= top:
            return
        top, base = self.shown_window(top, base)
        A, B = self.rows
        z, a, b = self.data(top, base)
        fa, fb = A.position(a), B.position(b)
        ok = np.isfinite(fa) & np.isfinite(fb)
        a_right, b_right = ok & (fa > fb), ok & (fb > fa)

        self.fig.clear()
        gs = self.fig.add_gridspec(1, 2, width_ratios=[0.05, 1], wspace=0.02, left=0.09, right=0.97,
                                   top=0.9, bottom=0.07)
        core_ax = self.fig.add_subplot(gs[0, 0])
        ax = self.fig.add_subplot(gs[0, 1], sharey=core_ax)
        for x0, x1 in self.lw.cored(self.lw.shift):
            core_ax.axhspan(x0, x1, color="#555555")
        core_ax.set_xticks([])
        core_ax.set_xlabel("core", fontsize=8)
        core_ax.set_ylabel(f"Log depth ({self.lw.unit})")

        step = max(1, int(np.ceil(len(z) / CROSS_MAX_POINTS)))
        zs, pa, pb = z[::step], fa[::step], fb[::step]
        ca, cb = np.clip(pa, 0, 1), np.clip(pb, 0, 1)
        for (on, btn), where in zip(self.fill, (a_right[::step], b_right[::step])):
            if on.get():
                ax.fill_betweenx(zs, ca, cb, where=where, color=btn.cget("bg"), alpha=0.85, lw=0,
                                 interpolate=True)
        ax.plot(ca, zs, color=A.colour, lw=1.0)
        ax.plot(cb, zs, color=B.colour, lw=1.0)
        ax.set_xlim(0, 1)
        ax.set_ylim(base, top)
        ticks = np.linspace(0, 1, 6)
        ax.set_xticks(ticks, [A.label_at(t) for t in ticks])
        ax.tick_params(axis="x", colors=A.colour)
        ax.set_xlabel(f"A: {A.key} {A.unit_label.cget('text')}", color=A.colour)
        ax.grid(True, alpha=0.3)
        plt_top = ax.twiny()
        plt_top.set_xlim(0, 1)
        plt_top.set_xticks(ticks, [B.label_at(t) for t in ticks])
        plt_top.tick_params(axis="x", colors=B.colour)
        plt_top.set_xlabel(f"B: {B.key} {B.unit_label.cget('text')}", color=B.colour)
        for lab in ax.get_yticklabels():
            lab.set_visible(False)
        self.fig.suptitle(f"{os.path.basename(self.lw.project)}  -  {A.key} vs {B.key}", fontsize=10)
        self.mpl.draw_idle()

        # thickness of each crossover (each sample stands for half the distance to its neighbours)
        if len(z) > 1:
            w = np.gradient(z)
            tot = w[ok].sum()
            ta, tb = w[a_right].sum(), w[b_right].sum()
            u = self.lw.unit
            self.stats.config(text=f"{top:g}-{base:g} {u}: both curves over {tot:.2f} {u};  A right of B "
                                   f"{ta:.2f} {u} ({100 * ta / tot if tot else 0:.0f}%),  B right of A {tb:.2f} {u} "
                                   f"({100 * tb / tot if tot else 0:.0f}%)"
                                   + (f"   (drawing every {step}th sample)" if step > 1 else ""))
        else:
            self.stats.config(text="No samples in this depth range.")

    def shown_window(self, top, base):
        """The part of top-base to draw: all of it, or 'Show ... at a time' from the slider position."""
        try:
            n = float(self.window.get())
        except ValueError:
            n = 0
        if n <= 0 or n >= base - top:
            self.pos.config(state="disabled")
            return top, base
        res = 10 ** np.floor(np.log10(max(n, 1e-3) / 100))         # about 1/100 of the window per step
        self.pos.config(state="normal", from_=top, to=base - n, resolution=res,
                        bigincrement=n / 2, tickinterval=0)
        p = min(max(float(self.pos.get()), top), base - n)
        if float(self.pos.get()) != p:
            self.pos.set(p)
        return p, p + n

    def wheel(self, event):
        """Mouse wheel over the plot moves the window by a fifth of its length."""
        if str(self.pos.cget("state")) != "normal":
            return
        n = float(self.window.get())
        self.pos.set(float(self.pos.get()) - np.sign(event.delta) * n / 5)
        self.schedule()

    def save_png(self):
        A, B = self.rows
        name = os.path.basename(os.path.normpath(self.lw.project))
        core_export.save_chart_dialog(self.win, self.fig, self.mpl,
                                      core_export._folder(self.lw.project, SUMMARY_FOLDER_NAME),
                                      f"{name}_crossover_{A.key}_{B.key}", "Save crossover picture")


class TieImportDialog:
    """Which columns of a table are the core depth and the log depth (or the shift), and their unit.
    .result is None (cancelled) or [[core depth, log depth], ...] in the project's unit."""
    def __init__(self, app, name, table):
        self.app, self.t, self.result = app, table, None
        names = table["names"]
        cols = [k for k in range(len(names)) if (~np.isnan(table["values"][:, k])).any()]
        if len(cols) < 2:
            messagebox.showerror("Import ties", f"{name}: needs two number columns (core depth and log depth "
                                 "or shift).", parent=app.win)
            return
        self.cols = cols
        find = lambda pat, skip=(): next((k for k in cols if k not in skip and re.search(pat, names[k], re.I)), None)
        core = find(r'core')
        core = cols[0] if core is None else core
        log = find(r'log|wireline|wl|driller', (core,))
        shift = find(r'shift|diff|delta|offset|correction', (core,))
        win = self.win = tk.Toplevel(app.win)
        win.title(f"Import tie points - {name}")
        win.transient(app.win)
        win.resizable(False, False)
        tk.Label(win, justify="left", wraplength=520, text="Each row is one tie point: a core depth and the log depth it matches "
                 "(or the shift, log depth = core depth + shift).").pack(anchor="w", padx=12, pady=(12, 6))
        f = tk.Frame(win)
        f.pack(anchor="w", padx=12)
        labels = [f"{names[k]}   ({table['values'][~np.isnan(table['values'][:, k]), k][0]:g} ...)" for k in cols]
        combo = lambda: ttk.Combobox(f, values=labels, state="readonly", width=30)
        self.mode = tk.StringVar(value="log" if log is not None or shift is None else "shift")
        tk.Label(f, text="Core depth column").grid(row=0, column=0, sticky="w", pady=2)
        self.core = combo()
        self.core.current(cols.index(core))
        self.core.grid(row=0, column=1, sticky="w", padx=4)
        tk.Radiobutton(f, text="Log depth column", variable=self.mode, value="log", command=self.check
                       ).grid(row=1, column=0, sticky="w")
        self.log = combo()
        self.log.current(cols.index(log) if log is not None else next(i for i, k in enumerate(cols) if k != core))
        self.log.grid(row=1, column=1, sticky="w", padx=4)
        tk.Radiobutton(f, text="Shift column", variable=self.mode, value="shift", command=self.check
                       ).grid(row=2, column=0, sticky="w")
        self.shift = combo()
        self.shift.current(cols.index(shift) if shift is not None else len(cols) - 1)
        self.shift.grid(row=2, column=1, sticky="w", padx=4)
        tk.Label(f, text="Depths in").grid(row=3, column=0, sticky="w", pady=2)
        self.unit = ttk.Combobox(f, values=("ft", "m"), state="readonly", width=4)
        self.unit.set(depth_name_unit(names[core], table["units"][core]) or app.unit)
        self.unit.grid(row=3, column=1, sticky="w", padx=4)
        for w in (self.core, self.log, self.shift, self.unit):
            w.bind("<<ComboboxSelected>>", lambda e: self.check())
        self.info = tk.Label(win, justify="left", anchor="w", wraplength=520)
        self.info.pack(fill=tk.X, padx=12, pady=8)
        bf = tk.Frame(win)
        bf.pack(pady=(0, 12))
        self.ok_btn = tk.Button(bf, text="Import", width=12, font=("Arial", 10, "bold"), command=self.ok)
        self.ok_btn.pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
        win.bind("<Escape>", lambda e: win.destroy())
        self.check()
        win.grab_set()
        app.win.wait_window(win)

    def ties(self):
        """([[core, log], ...] in the project's unit, rows left out)."""
        v = self.t["values"]
        core = v[:, self.cols[self.core.current()]]
        if self.mode.get() == "log":
            log = v[:, self.cols[self.log.current()]]
        else:
            log = core + v[:, self.cols[self.shift.current()]]
        ok = ~(np.isnan(core) | np.isnan(log))
        f = 1.0 if self.unit.get() == self.app.unit else 0.3048 if self.unit.get() == "ft" else 1 / 0.3048
        return [[round(float(a) * f, 3), round(float(b) * f, 3)] for a, b in zip(core[ok], log[ok])], int((~ok).sum())

    def check(self):
        ties, skipped = self.ties()
        app, good = self.app, False
        if not ties:
            text = "No rows with both depths."
        elif not ties_valid(ties):
            s = sorted(ties)
            bad = [(a, b) for a, b in zip(s, s[1:]) if not (b[0] > a[0] and b[1] > a[1])][:3]
            text = ("These tie points cross or repeat a depth (a deeper core depth must match a deeper log "
                    "depth): " + ";  ".join(f"core {a[0]:g} -> log {a[1]:g} and core {b[0]:g} -> log {b[1]:g}"
                                            for a, b in bad))
        else:
            good = True
            sh = [b - a for a, b in ties]
            a, b = min(r["depth_top"] for r in app.rows), max(r["depth_bottom"] for r in app.rows)
            inside = sum(a <= c <= b for c, _ in ties)
            text = (f"{len(ties)} tie points, core {ties[0][0]:g} - {max(c for c, _ in ties):g} {app.unit}, "
                    f"shifts {min(sh):+.2f} to {max(sh):+.2f} {app.unit};  {inside} within the core "
                    f"({a:.2f} - {b:.2f} {app.unit}).")
            if skipped:
                text += f"  {skipped} row(s) without both values are left out."
            if max(abs(x) for x in sh) > 30 * (1 if app.unit == "m" else 3.28):
                text += "\nThe shifts are very large: check the columns and the unit."
        self.info.config(text=text, fg=MUTED if good else "#a00000")
        self.ok_btn.config(state="normal" if good else "disabled")

    def ok(self):
        self.result = self.ties()[0]
        self.win.destroy()


class PointImportDialog:
    """What is in a point-data table: the depth column and unit, core or log depths, and the columns to
    load. .result is None (cancelled) or {'depth', 'unit', 'curves': [curve settings]}."""
    NONE = "-"

    def __init__(self, app, name, table):
        self.app, self.t, self.result = app, table, None
        names, vals = table["names"], table["values"]
        n_ok = (~np.isnan(vals)).sum(axis=0)
        win = self.win = tk.Toplevel(app.win)
        win.title(f"Import point data - {name}")
        win.transient(app.win)

        pv = ttk.Treeview(win, show="headings", height=min(6, len(table["cells"])), columns=list(range(len(names))))
        for k, h in enumerate(names):
            pv.heading(k, text=h)
            pv.column(k, width=max(60, min(150, 8 * len(h) + 16)), anchor="w")
        for row in table["cells"][:6]:
            pv.insert("", tk.END, values=row)
        pv.pack(fill=tk.X, padx=12, pady=(12, 6))

        df = tk.LabelFrame(win, text=" Depths ")
        df.pack(fill=tk.X, padx=12, pady=4)
        row = tk.Frame(df)
        row.pack(anchor="w", pady=2)
        tk.Label(row, text="Depth column").pack(side=tk.LEFT, padx=(6, 2))
        self.depth_cols = [k for k in range(len(names)) if n_ok[k]]
        self.depth = ttk.Combobox(row, state="readonly", width=34, values=[
            f"{names[k]}   ({vals[~np.isnan(vals[:, k]), k][0]:g} ...)" for k in self.depth_cols])
        self.depth.pack(side=tk.LEFT)
        self.depth.current(next((i for i, k in enumerate(self.depth_cols) if is_depth_name(names[k])), 0))
        tk.Label(row, text="in").pack(side=tk.LEFT, padx=(10, 2))
        self.unit = ttk.Combobox(row, state="readonly", width=4, values=("ft", "m"))
        self.unit.pack(side=tk.LEFT)
        self.ref = tk.StringVar(value="core")
        for value, text in (("core", "Core depths: the points stay with the core and move with it when it is "
                                     "shifted or tied to the logs"),
                            ("log", "Log depths: the points stay with the well logs")):
            tk.Radiobutton(df, text=text, variable=self.ref, value=value, command=self.check
                           ).pack(anchor="w", padx=4)
        self.info = tk.Label(df, justify="left", anchor="w")
        self.info.pack(fill=tk.X, padx=6, pady=(2, 4))

        vf = tk.LabelFrame(win, text=" Values to load ")
        vf.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)
        cv = tk.Canvas(vf, highlightthickness=0)
        sb = tk.Scrollbar(vf, command=cv.yview)
        cv.config(yscrollcommand=sb.set)
        cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        g = tk.Frame(cv)
        cv.create_window(0, 0, window=g, anchor="nw")
        for k, h in enumerate(("Load", "Column", "Values", "Unit", "Log scale", "Draw as", "Bar width (\u00b1\u00bd)",
                                 "or bar from", "to")):
            tk.Label(g, text=h, font=("Arial", 9, "bold")).grid(row=0, column=k, padx=5, sticky="w")
        self.cols = []
        ends, widths = self.range_columns(), self.width_columns()
        used = {e for pair in ends.values() for e in pair} | set(widths.values())
        for r, k in enumerate(self.depth_cols, start=1):
            v = vals[~np.isnan(vals[:, k]), k]
            low, high = ends.get(k, (None, None))
            c = {"k": k, "load": tk.BooleanVar(value=not is_depth_name(names[k]) and k not in used),
                 "unit": tk.StringVar(value=table["units"][k]),
                 "log": tk.BooleanVar(value=bool(PERMEABILITY.match(names[k]) and v.min() > 0))}
            tk.Checkbutton(g, variable=c["load"]).grid(row=r, column=0)
            tk.Label(g, text=names[k]).grid(row=r, column=1, sticky="w", padx=5)
            tk.Label(g, text=f"{len(v)}   ({v.min():g} to {v.max():g})", fg=MUTED).grid(row=r, column=2, sticky="w",
                                                                                      padx=5)
            tk.Entry(g, textvariable=c["unit"], width=8).grid(row=r, column=3, padx=5)
            tk.Checkbutton(g, variable=c["log"]).grid(row=r, column=4)
            c["style"] = ttk.Combobox(g, values=POINT_STYLES, state="readonly", width=11)
            c["style"].set(POINT_STYLES[0])
            c["style"].grid(row=r, column=5, padx=5)
            for j, (key, e) in enumerate((("width", widths.get(k)), ("low", low), ("high", high)), start=6):
                c[key] = ttk.Combobox(g, values=[self.NONE] + [names[i] for i in self.depth_cols], state="readonly",
                                      width=14)
                c[key].set(self.NONE if e is None else names[e])
                c[key].grid(row=r, column=j, padx=5, pady=1)
            self.cols.append(c)
        g.update_idletasks()
        cv.config(width=g.winfo_reqwidth(), height=min(300, g.winfo_reqheight()), scrollregion=cv.bbox("all"))
        text = ("Range bar: either one width column (the bar runs half of it above and half below the value), "
                "or a low and a high column for a range that is not even about the value (min, centre, max).")
        skipped = [names[k] for k in range(len(names)) if not n_ok[k] and any(r[k] for r in table["cells"])]
        if skipped:
            text += f"\nNot numbers, so not loaded: {', '.join(skipped)}."
        tk.Label(win, text=text, fg=MUTED, justify="left", wraplength=760).pack(anchor="w", padx=12)
        bf = tk.Frame(win)
        bf.pack(pady=(6, 12))
        tk.Button(bf, text="Load", width=12, font=("Arial", 10, "bold"), command=self.ok).pack(side=tk.LEFT, padx=4)
        tk.Button(bf, text="Cancel", width=12, command=win.destroy).pack(side=tk.LEFT, padx=4)
        win.bind("<Escape>", lambda e: win.destroy())
        self.depth.bind("<<ComboboxSelected>>", lambda e: self.depth_changed())
        self.unit.bind("<<ComboboxSelected>>", lambda e: self.check())
        self.depth_changed()
        win.grab_set()
        app.win.wait_window(win)

    def range_columns(self):
        """{value column: (low column, high column)} guessed from names: gs_mean with gs_range_min / _max."""
        names = self.t["names"]
        out = {}
        for k in self.depth_cols:
            m = re.match(r'^([^_]+)(_.*)?_(min|low)$', names[k], re.I)
            if not m:
                continue
            high = names[k][:m.start(3)] + {"min": "max", "low": "high"}[m.group(3).lower()]
            h = next((i for i in self.depth_cols if names[i].lower() == high.lower()), None)
            mid = next((i for i in self.depth_cols if re.fullmatch(
                re.escape(m.group(1)) + r'(_(mean|avg|average|median|mid|p50))?', names[i], re.I)), None)
            if h is not None and mid is not None:
                out[mid] = (k, h)
        return out

    def width_columns(self):
        """{value column: width column} guessed from names: gs_mean with gs_delta (or _width, _range ...)."""
        names, out = self.t["names"], {}
        for k in self.depth_cols:
            m = re.match(r'^(.+?)_(delta|width|range|spread|span)$', names[k], re.I)
            mid = m and next((i for i in self.depth_cols if i != k and re.fullmatch(
                re.escape(m.group(1)) + r'(_(mean|avg|average|median|mid|p50))?', names[i], re.I)), None)
            if mid is not None and mid not in out:
                out[mid] = k
        return out

    def depth_k(self):
        return self.depth_cols[self.depth.current()]

    def depth_changed(self):
        k = self.depth_k()
        self.unit.set(depth_name_unit(self.t["names"][k], self.t["units"][k]) or self.app.unit)
        self.check()

    def check(self):
        """Where the points would land, against the core: shows a wrong unit or column straight away."""
        app = self.app
        d = self.t["values"][:, self.depth_k()]
        n_empty = int(np.isnan(d).sum())
        d = d[~np.isnan(d)]
        if self.unit.get() != app.unit:
            d = d * (0.3048 if self.unit.get() == "ft" else 1 / 0.3048)
        core = d if self.ref.get() == "core" else Shift(app.s).to_core(d)
        a, b = min(r["depth_top"] for r in app.rows), max(r["depth_bottom"] for r in app.rows)
        inside = int(((core >= a) & (core <= b)).sum())
        text = f"{len(d)} depths, {d.min():.2f} - {d.max():.2f} {app.unit};  {inside} of them within the core " \
               f"({a:.2f} - {b:.2f} {app.unit} core depth)."
        if n_empty:
            text += f"  {n_empty} row(s) without a depth are left out."
        if not inside:
            text += "\nNone are in the core: check the depth column and its unit."
        self.info.config(text=text, fg="#a00000" if not inside else MUTED)

    def ok(self):
        names, vals, curves = self.t["names"], self.t["values"], []
        for c in self.cols:
            if not c["load"].get():
                continue
            col, width, low, high = names[c["k"]], c["width"].get(), c["low"].get(), c["high"].get()
            if (low == self.NONE) != (high == self.NONE):
                messagebox.showerror("Import point data", f"{col}: choose both ends of the range bar, or neither.",
                                     parent=self.win)
                return
            if width != self.NONE and low != self.NONE:
                messagebox.showerror("Import point data", f"{col}: the range bar needs either a width column or "
                                     "low and high columns, not both.", parent=self.win)
                return
            v = vals[:, c["k"]]
            if width != self.NONE:
                half = np.abs(vals[:, names.index(width)]) / 2
                v = np.concatenate([v, v - half, v + half])
            elif low != self.NONE:
                v = np.concatenate([v, vals[:, names.index(low)], vals[:, names.index(high)]])
            v = v[~np.isnan(v)]
            log = c["log"].get()
            if log and v.min() <= 0:
                messagebox.showerror("Import point data", f"{col}: a log scale needs values above 0.",
                                     parent=self.win)
                return
            if log:                                 # whole decades
                lo, hi = 10.0 ** np.floor(np.log10(v.min())), 10.0 ** np.ceil(np.log10(v.max()))
                lo, hi = float(lo), float(hi if hi > lo else lo * 10)
            else:
                lo, hi = nice_range(v)
            s = {"column": col, "unit": c["unit"].get().strip(), "min": lo, "max": hi, "log": log, "show": True,
                 "points": True, "ref": self.ref.get(), "style": c["style"].get()}
            if width != self.NONE:
                s["width"] = width
            elif low != self.NONE:
                s.update(low=low, high=high)
            curves.append(s)
        if not curves:
            messagebox.showinfo("Import point data", "Tick at least one column to load.", parent=self.win)
            return
        self.result = {"depth": names[self.depth_k()], "unit": self.unit.get(), "curves": curves}
        self.win.destroy()


# ---------------------------------------------------------------------------
# Facies signatures: log values grouped by facies / lithology / biofacies / process
# ---------------------------------------------------------------------------
PROCESS_COLOURS = {"F": "#8B0023", "FW": "#C83E53", "WF": "#8D5B9C", "W": "#18529E", "WT": "#4689B8",
                   "TW": "#5CA88E", "T": "#1D6333", "TF": "#888B2B", "FT": "#C97A1E"}
BIOFACIES_COLOURS = {"B0": "#bdbdbd", "B1_Br": "#e6ab02", "B1_Ma": "#66a61e", "B2_Br": "#d95f02",
                     "B2_Ma": "#1b9e77"}
GROUP_BY = ("Facies", "Dominant lithology", "Biofacies", "Process code", "Grain size", "Sand %")
NA = "n/a"
# Modified Wentworth half-phi codes, coarsest first (as in 04-CoreTileInterpreter.py). The "?" of an
# unchecked AI estimate is dropped for grouping, so Mf and Mf? fall in the same group.
GRAIN_SIZES = ("P", "Gc", "Gf", "vCc", "vCf", "Cc", "Cf", "Mc", "Mf", "Fc", "Ff", "vFc", "vFf", "Sc", "Sf", "CL")
_GRAIN_LOOKUP = {g.lower(): g for g in GRAIN_SIZES}
SAND_GROUPS = tuple(f"{p}%" for p in range(0, 101, 10))


def _ramp(a, b, n):
    """n hex colours from a to b."""
    a, b = (np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float) for c in (a, b))
    return ["#%02x%02x%02x" % tuple(int(round(x)) for x in a + (b - a) * k / max(1, n - 1)) for k in range(n)]


# grain size: orange-brown (pebble) through yellow (sand) to grey (clay); sand %: grey mud to yellow sand
GRAIN_COLOURS = dict(zip(GRAIN_SIZES, _ramp("#a0522d", "#f0c419", 9)[:-1] + _ramp("#f0c419", "#8c8c8c", 8)))
SAND_COLOURS = dict(zip(SAND_GROUPS, _ramp("#8c8c8c", "#f0c419", len(SAND_GROUPS))))


def grain_class(code):
    """'mf?' -> 'Mf', 'vFf' -> 'vFf'; blank or anything else -> 'n/a'."""
    return _GRAIN_LOOKUP.get(str(code or "").strip().rstrip("?").strip().lower(), NA)


def sand_class(value):
    """40 -> '40%', '37' -> '40%' (nearest 10); blank or not a number -> 'n/a'."""
    try:
        v = float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError):
        return NA
    return f"{int(round(min(100, max(0, v)) / 10) * 10)}%" if np.isfinite(v) else NA


def process_class(code):
    """'Fwt' -> 'FW', 'T' -> 'T', 'Wt?' -> 'WT'; anything else -> 'n/a'."""
    c = re.sub(r'[^A-Za-z]', '', code or "").upper()[:2]
    return c if c in PROCESS_COLOURS else NA


SAMPLINGS = ("Every inch (2.5 cm)", "Each tile", "Log's own sampling")
MAX_LOG_ROWS = 200000                   # "log's own sampling" is thinned to about this many rows


def _bin_means(d, v, lo, hi):
    """Mean of the curve (d, v) between each pair lo[i]..hi[i]; where no sample falls inside,
    the value interpolated at the middle; NaN outside the curve's range."""
    good = ~np.isnan(v)
    out = np.full(len(lo), np.nan)
    if good.sum() < 2:
        return out
    d, v = d[good], v[good]
    cs = np.concatenate([[0.0], np.cumsum(v)])
    a = np.searchsorted(d, lo, side="left")
    b = np.searchsorted(d, hi, side="right")
    n = b - a
    has = n > 0
    out[has] = (cs[b[has]] - cs[a[has]]) / n[has]
    mid = (lo + hi) / 2
    fill = ~has & (mid >= d[0]) & (mid <= d[-1])
    out[fill] = np.interp(mid[fill], d, v)
    return out


def training_table(win, sampling=SAMPLINGS[0]):
    """Rows over the cored core tiles (after the depth shift): every inch (2.5 cm), each tile, or at
    the finest log sampling. Curve values are averaged over each row's interval (log's own
    sampling: the value at that depth). Point data is only on the rows nearest to a point.
    {'log_depth', 'core_depth', 'tile', group columns, curves}."""
    rows = sorted((r for r in win.rows if r["status"] == "core"), key=lambda r: r["depth_top"])
    if not rows:
        return None
    shift = Shift(win.s)
    is_point = lambda k: bool(win.s["curves"][k].get("points"))
    curves = {k: v[:2] for k, v in win.curves.items() if not is_point(k)}
    tops = np.array([r["depth_top"] for r in rows])
    bots = np.array([r["depth_bottom"] for r in rows])
    if sampling == SAMPLINGS[2] and curves:                 # log's own sampling
        steps = {k: np.nanmedian(np.diff(d)) if len(d) > 1 else np.inf for k, (d, _) in curves.items()}
        grid = curves[min(steps, key=steps.get)][0]
        core = shift.to_core(grid)
        idx = np.searchsorted(tops, core, side="right") - 1
        ok = (idx >= 0) & (core < bots[np.clip(idx, 0, None)])
        if ok.sum() > MAX_LOG_ROWS:                         # thin evenly
            keep = np.flatnonzero(ok)[::int(np.ceil(ok.sum() / MAX_LOG_ROWS))]
            ok = np.zeros(len(ok), bool)
            ok[keep] = True
        grid, core, idx = grid[ok], core[ok], idx[ok]
        c_lo = c_hi = core
        l_lo = l_hi = grid
        step = np.diff(grid)
        med = float(np.median(step)) if len(step) else 0.0
        thick = np.concatenate([[med], np.where(step > 3 * med, med, step)]) if len(grid) else np.array([])
    else:
        band = band_length(win.unit)
        c_lo, c_hi, idx = [], [], []
        for k, r in enumerate(rows):
            a, b = r["depth_top"], r["depth_bottom"]
            n = 1 if sampling == SAMPLINGS[1] else max(1, round((b - a) / band))
            e = np.linspace(a, b, n + 1)
            c_lo.append(e[:-1])
            c_hi.append(e[1:])
            idx.append(np.full(n, k))
        c_lo, c_hi, idx = np.concatenate(c_lo), np.concatenate(c_hi), np.concatenate(idx)
        core = (c_lo + c_hi) / 2
        l_lo, l_hi = shift.to_log(c_lo), shift.to_log(c_hi)
        grid = (l_lo + l_hi) / 2
        thick = c_hi - c_lo
    t = {"log_depth": grid, "core_depth": core, "thick": thick,
         "tile": np.array([rows[i]["tile_file"] for i in idx], object)}
    t["Facies"] = np.array([win.facies_of.get(rows[i]["tile_file"], NA) if win.facies_of else NA
                            for i in idx], object)
    t["Dominant lithology"] = np.array([rows[i].get("dominant_lithology") or NA for i in idx], object)
    t["Biofacies"] = np.array([rows[i].get("biofacies") or NA for i in idx], object)
    t["Process code"] = np.array([process_class(rows[i].get("ainsworth_code")) for i in idx], object)
    t["Grain size"] = np.array([grain_class(rows[i].get("grain_size")) for i in idx], object)
    t["Sand %"] = np.array([sand_class(rows[i].get("sand_percent")) for i in idx], object)
    ef = load_e_facies(win.project)
    if ef:                                                    # imported e-facies, by core or log depth
        t["E-facies"], t["E-facies probability"] = e_facies_at(ef, grid if ef.get("depth_ref") == "log" else core)
    t["curves"] = []
    if win.core_l is not None:                                # core-depth curve: no shift
        t["CORE_L"] = _bin_means(*win.core_l, c_lo, c_hi)
        t["curves"].append("CORE_L")
    for k, (d, v) in curves.items():
        t[k] = _bin_means(d, v, l_lo, l_hi)
        t["curves"].append(k)
    for k, (d, v, *_) in win.curves.items():
        c = win.s["curves"][k]
        if c.get("tile"):                                     # one value for the whole tile
            t[k] = np.array([tile_value(c["tile"], r)[0] for r in rows])[idx]
            t["curves"].append(k)
        elif is_point(k):
            t[k] = points_to_rows(point_core_depth(d, c, shift), v, c.get("log"), tops, bots, idx, core)
            t["curves"].append(k)
    t["curves"].sort(key=ordered_keys(win.s).index)
    return t


# ---------------------------------------------------------------------------
# E-facies (electrofacies defined outside this program, e.g. in a chat or a stats package)
# ---------------------------------------------------------------------------
E_FACIES_FILE = "e_facies.json"         # in WellLogs/: the imported e-facies as depth intervals
E_FACIES_PALETTE = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f",
                    "#bcbd22", "#17becf", "#393b79", "#ad494a", "#637939", "#7b4173", "#e7ba52", "#3182bd")
E_NA_WORDS = {"", "NA", "N/A", "NAN", "NONE", "NULL", "-", "--", "?"}


def natural_key(text):
    """'EF10' after 'EF9'."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r'(\d+)', str(text))]


def read_text_table(path):
    """(header, rows) of a delimited text file (tab, semicolon or comma), cells as text."""
    with open(path, "rb") as f:
        data = f.read()
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 2:
        raise ValueError("the file has no data rows.")
    counts = {d: lines[0].count(d) for d in ("\t", ";", ",")}
    delim = max(counts, key=counts.get) if max(counts.values()) else None
    rows = ([l.split() for l in lines] if delim is None else
            [[c.strip() for c in r] for r in csv.reader(lines, delimiter=delim)])
    rows = [rows[0]] + [r for r in rows[1:] if any(c.strip() for c in r)]     # Excel's empty ',,' rows
    n = max(len(r) for r in rows)
    return [h or f"COL{k + 1}" for k, h in enumerate((rows[0] + [""] * n)[:n])], \
           [(r + [""] * n)[:n] for r in rows[1:]]


def e_facies_intervals(depths, codes, probs, kind):
    """Depth samples -> [[top, base, code, prob]]. kind 'top': each depth is the top of an interval that runs
    to the next depth; 'centre': each depth is the middle of a sample, which reaches halfway to its
    neighbours. Where the next depth is far away (over 3 steps), a sample covers one typical step."""
    order = np.argsort(depths)
    d = np.asarray(depths, float)[order]
    codes = [codes[i] for i in order]
    probs = [probs[i] for i in order]
    step = float(np.median(np.diff(d))) if len(d) > 1 else 1.0
    out = []
    for i, z in enumerate(d):
        nxt = d[i + 1] - z if i + 1 < len(d) else step
        prv = z - d[i - 1] if i > 0 else step
        nxt, prv = (nxt if nxt <= 3 * step else step), (prv if prv <= 3 * step else step)
        top, base = (z, z + nxt) if kind == "top" else (z - prv / 2, z + nxt / 2)
        out.append([round(float(top), 4), round(float(base), 4), codes[i], probs[i]])
    return out


def load_e_facies(project):
    """The imported e-facies (dict with 'intervals', 'depth_ref', 'colours', 'names' ...) or None."""
    try:
        with open(os.path.join(folder(project), E_FACIES_FILE), encoding="utf-8") as f:
            ef = json.load(f)
        return ef if ef.get("intervals") else None
    except (OSError, ValueError):
        return None


def save_e_facies(project, ef):
    os.makedirs(folder(project), exist_ok=True)
    with open(os.path.join(folder(project), E_FACIES_FILE), "w", encoding="utf-8") as f:
        json.dump(ef, f, indent=1)


def e_facies_at(ef, depth):
    """(codes, probabilities) at each depth (NaN probability where none); 'n/a' outside the intervals."""
    iv = ef["intervals"]
    tops = np.array([r[0] for r in iv])
    bots = np.array([r[1] for r in iv])
    k = np.searchsorted(tops, depth, side="right") - 1
    ok = (k >= 0) & (depth < bots[np.clip(k, 0, None)])
    codes = np.array([iv[j][2] if o else NA for j, o in zip(k, ok)], object)
    probs = np.array([iv[j][3] if o and iv[j][3] is not None else np.nan for j, o in zip(k, ok)], float)
    return codes, probs


JM_GOOD, JM_FAIR = 1.9, 1.0              # JM (0-2): 1.9+ separates well, 1.0-1.9 partly, below 1.0 poorly


def jm_distance(a, b, ridge=1e-6):
    """Jeffries-Matusita distance (0-2) between two classes of samples (rows = samples, columns =
    curves), each taken as a multivariate normal: B = 1/8 dm' S^-1 dm + 1/2 ln(|S| / sqrt(|S1||S2|)),
    S = (S1 + S2) / 2, JM = 2 (1 - e^-B). A small ridge keeps flat or collinear curves invertible."""
    d = a.shape[1]
    eye = np.eye(d) * ridge
    s1 = np.atleast_2d(np.cov(a, rowvar=False)) + eye
    s2 = np.atleast_2d(np.cov(b, rowvar=False)) + eye
    s = (s1 + s2) / 2
    dm = a.mean(0) - b.mean(0)
    l, l1, l2 = (np.linalg.slogdet(m)[1] for m in (s, s1, s2))
    bh = dm @ np.linalg.solve(s, dm) / 8 + 0.5 * (l - 0.5 * (l1 + l2))
    return float(2 * (1 - np.exp(-max(0.0, bh))))


def jm_matrix(X, labels, classes):
    """Symmetric JM matrix (NaN on the diagonal) for the classes, from the rows of X with that label."""
    n = len(classes)
    m = np.full((n, n), np.nan)
    data = [X[labels == c] for c in classes]
    for i in range(n):
        for j in range(i + 1, n):
            m[i, j] = m[j, i] = jm_distance(data[i], data[j])
    return m


class SignatureWindow:
    """Histograms (one panel per group, or overlaid), violins, crossplots and pairwise Jeffries-Matusita
    distances of the log values in each
    facies / lithology / biofacies / process class, a statistics table, and the training table."""
    def __init__(self, root, project, rows, scheme, unit):
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        self.source = (project, rows, scheme, unit)
        self.hidden = {}                     # group-by -> groups ticked off in 'Groups ...'
        self.gwin = None
        win = self.win = tk.Toplevel(root)
        win.title(f"Facies signatures - {os.path.basename(project)}")
        win.geometry(f"{min(1500, win.winfo_screenwidth() - 60)}x{win.winfo_screenheight() - 120}+30+20")
        self.note = tk.Label(win, fg=MUTED, anchor="w")
        self.note.pack(side=tk.BOTTOM, fill=tk.X, padx=10)
        if not self.load(SAMPLINGS[0]):
            win.destroy()
            return
        logwin = self.lw

        ctl = tk.Frame(win)
        ctl.pack(fill=tk.X, padx=10, pady=(8, 2))
        curves = self.t["curves"]
        self.mode = tk.StringVar(value="hist")
        tk.Radiobutton(ctl, text="Histograms", variable=self.mode, value="hist", command=self.draw
                       ).pack(side=tk.LEFT)
        tk.Radiobutton(ctl, text="Violins", variable=self.mode, value="violin", command=self.draw
                       ).pack(side=tk.LEFT)
        tk.Radiobutton(ctl, text="Crossplot", variable=self.mode, value="cross", command=self.draw
                       ).pack(side=tk.LEFT)
        tk.Radiobutton(ctl, text="JM distance", variable=self.mode, value="jm", command=self.draw
                       ).pack(side=tk.LEFT, padx=(0, 14))
        tk.Label(ctl, text="Curve / X").pack(side=tk.LEFT)
        self.cx = ttk.Combobox(ctl, values=curves, state="readonly", width=20)
        self.cx.set(next((c for c in curves if c.upper().startswith("GR") and not self.is_point(c)), curves[0]))
        self.cx.pack(side=tk.LEFT, padx=4)
        tk.Label(ctl, text="Y").pack(side=tk.LEFT)
        self.cy = ttk.Combobox(ctl, values=curves, state="readonly", width=20)
        self.cy.set(next((c for c in curves if c != self.cx.get()), curves[0]))
        self.cy.pack(side=tk.LEFT, padx=4)
        tk.Label(ctl, text="   Group by").pack(side=tk.LEFT)
        self.group = ttk.Combobox(ctl, values=self.group_names(), state="readonly", width=18)
        self.group.set("Facies" if logwin.facies_of else "Dominant lithology")
        self.group.pack(side=tk.LEFT, padx=4)
        tk.Label(ctl, text="   Bins").pack(side=tk.LEFT)
        self.bins = tk.Spinbox(ctl, from_=5, to=200, width=5)
        self.bins.delete(0, tk.END)
        self.bins.insert(0, "30")
        self.bins.pack(side=tk.LEFT, padx=4)
        self.overlay = tk.BooleanVar(value=False)
        tk.Checkbutton(ctl, text="Overlaid", variable=self.overlay, command=self.draw).pack(side=tk.LEFT, padx=6)
        self.density = tk.BooleanVar(value=True)
        tk.Checkbutton(ctl, text="Proportions (not counts)", variable=self.density, command=self.draw
                       ).pack(side=tk.LEFT)
        self.with_na = tk.BooleanVar(value=False)
        tk.Checkbutton(ctl, text="Include n/a", variable=self.with_na, command=self.redraw_all
                       ).pack(side=tk.LEFT, padx=6)
        ctl2 = tk.Frame(win)
        ctl2.pack(fill=tk.X, padx=10, pady=(0, 2))
        tk.Button(ctl2, text="Groups ...", font=("Arial", 9, "bold"), command=self.open_groups
                  ).pack(side=tk.LEFT)
        self.group_note = tk.Label(ctl2, fg=MUTED)
        self.group_note.pack(side=tk.LEFT, padx=6)
        self.jm_curves = None                 # curves used for the JM distance (None = the default set)
        self.jm_result = None
        self.jwin = None
        tk.Button(ctl2, text="JM curves ...", command=self.open_jm_curves).pack(side=tk.LEFT, padx=(4, 0))
        tk.Button(ctl2, text="E-facies ...", command=self.open_e_facies).pack(side=tk.LEFT, padx=(4, 0))
        self.grey = tk.BooleanVar(value=True)
        tk.Checkbutton(ctl2, text="Show the others in grey", variable=self.grey, command=self.draw
                       ).pack(side=tk.LEFT, padx=10)
        tk.Label(ctl2, text="   Dot size").pack(side=tk.LEFT)
        self.dot = tk.Spinbox(ctl2, from_=1, to=80, width=4, command=self.draw)
        self.dot.delete(0, tk.END)
        self.dot.insert(0, "10")
        self.dot.pack(side=tk.LEFT, padx=4)
        self.dot.bind("<Return>", lambda e: self.draw())
        self.see_through = tk.BooleanVar(value=True)
        tk.Checkbutton(ctl2, text="See-through dots", variable=self.see_through, command=self.draw
                       ).pack(side=tk.LEFT)
        tk.Label(ctl2, text="     Sampling").pack(side=tk.LEFT)
        self.sampling = ttk.Combobox(ctl2, values=SAMPLINGS, state="readonly", width=20)
        self.sampling.set(SAMPLINGS[0])
        self.sampling.pack(side=tk.LEFT, padx=4)
        self.sampling.bind("<<ComboboxSelected>>", lambda e: self.resample())
        tk.Label(ctl2, fg=MUTED, text="(curves averaged over each inch / tile; the training table uses "
                                      "the same rows)").pack(side=tk.LEFT, padx=4)
        tk.Button(ctl2, text="Reload logs", command=self.reload).pack(side=tk.RIGHT, padx=2)
        for w in (self.cx, self.cy):
            w.bind("<<ComboboxSelected>>", lambda e: self.draw())
        self.group.bind("<<ComboboxSelected>>", lambda e: self.redraw_all())
        self.bins.config(command=self.draw)
        self.bins.bind("<Return>", lambda e: self.draw())

        bottom = tk.Frame(win)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(2, 8))
        self.table = ttk.Treeview(bottom, show="headings", height=8,
                                  columns=("group", "name", "n", "thick", "mean", "p10", "p50", "p90"))
        for c, t, w in (("group", "Group", 110), ("name", "Name", 260), ("n", "Samples", 70),
                        ("thick", f"Thickness ({logwin.unit})", 110), ("mean", "Mean", 80), ("p10", "P10", 80),
                        ("p50", "P50", 80), ("p90", "P90", 80)):
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="w" if c in ("group", "name") else "e")
        self.table.pack(side=tk.LEFT, fill=tk.X, expand=True)
        bf = tk.Frame(bottom)
        bf.pack(side=tk.LEFT, padx=8, anchor="n")
        tk.Button(bf, text="Save chart (PNG / PDF) ...", width=26, command=self.save_png).pack(pady=2)
        tk.Button(bf, text="Save statistics (CSV)", width=26, command=self.save_stats).pack(pady=2)
        tk.Button(bf, text="Export training table (CSV)", width=26, font=("Arial", 9, "bold"),
                  command=self.export_training).pack(pady=2)

        self.fig = Figure(figsize=(12, 6), dpi=96)
        self.mpl = FigureCanvasTkAgg(self.fig, master=win)
        self.mpl.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10)
        self.draw()

    # ----- data -----
    def load(self, sampling):
        """Read the curves, shift and scales as last saved by display 4. False if there is nothing to plot
        (self.lw and self.t are then left as they were)."""
        def progress(k, n):
            self.note.config(text=f"Reading core colours from the tile photos ... {k} of {n} "
                                  f"(only the first time; they are cached)")
            self.win.update()
        self.note.config(text="Reading the logs and core colours ...")
        self.win.update()
        lw = LogData(*self.source)
        problems = lw.read(progress)
        if problems:
            messagebox.showwarning("Facies signatures", "Some log files could not be read:\n\n"
                                   + "\n".join(problems), parent=self.win)
        t = training_table(lw, sampling)
        if t is None or not t["curves"]:
            messagebox.showinfo("Facies signatures", "No log values in the cored intervals yet: import well logs or "
                                "point data in '4. Well logs vs core' first.", parent=self.win)
            return False
        self.lw, self.t = lw, t
        self.ef = load_e_facies(lw.project)
        return True

    def reload(self):
        """Pick up what was changed in the well-log window since this one was opened."""
        if not self.load(self.sampling.get()):
            return
        curves = self.t["curves"]
        self.refresh_groups()
        for box in (self.cx, self.cy):
            box.config(values=curves)
            if box.get() not in curves:
                box.set(curves[0])
        self.redraw_all()

    def is_tile(self, key):
        """A log made from the tile descriptions (grain size, sand %)."""
        return bool(self.lw.s["curves"].get(key, {}).get("tile"))

    def is_point(self, key):
        return bool(self.lw.s["curves"].get(key, {}).get("points")) and not self.is_tile(key)

    def group_names(self):
        return GROUP_BY + (("E-facies",) if "E-facies" in self.t else ())

    # ----- groups -----
    def colour(self, by, g):
        if g == NA:
            return "#bdbdbd"
        if by == "Facies":
            return self.lw.facies_colour.get(g, "#999999")
        if by == "Dominant lithology":
            return LITHOLOGY_COLOURS.get(g, "#999999")
        if by == "Biofacies":
            return BIOFACIES_COLOURS.get(g, "#999999")
        if by == "E-facies":
            return self.ef["colours"].get(g, "#999999") if self.ef else "#999999"
        if by == "Grain size":
            return GRAIN_COLOURS.get(g, "#999999")
        if by == "Sand %":
            return SAND_COLOURS.get(g, "#999999")
        return PROCESS_COLOURS.get(g, "#999999")

    def label(self, by, g):
        if by == "E-facies":
            return self.ef.get("names", {}).get(g, "") if self.ef else ""
        return self.lw.facies_name.get(g, "") if by == "Facies" else ""

    def groups(self, by, values, shown_all=False):
        """[(group, mask)] for groups with values, in a sensible order."""
        col = self.t[by]
        names = sorted(set(col), key=lambda g: (g == NA, g))
        if by == "Facies":                                        # scheme order: F9 before F10
            order = list(self.lw.facies_name)
            names = sorted(names, key=lambda g: (g == NA, order.index(g) if g in order else 999, g))
        elif by == "Process code":
            names = sorted(names, key=lambda g: (g == NA, list(PROCESS_COLOURS).index(g) if g in PROCESS_COLOURS else 99))
        elif by == "Dominant lithology":
            order = list(LITHOLOGY_COLOURS)
            names = sorted(names, key=lambda g: (g == NA, order.index(g) if g in order else 99, g))
        elif by == "E-facies":
            names = sorted(names, key=lambda g: (g == NA, natural_key(g)))
        elif by in ("Grain size", "Sand %"):                    # coarsest first / 0% first
            order = list(GRAIN_SIZES if by == "Grain size" else SAND_GROUPS)
            names = sorted(names, key=lambda g: (g == NA, order.index(g) if g in order else 99, g))
        out = []
        hidden = self.hidden.get(by, set()) if not shown_all else set()
        for g in names:
            if (g == NA and not self.with_na.get()) or g in hidden:
                continue
            m = (col == g) & ~np.isnan(values)
            if m.any():
                out.append((g, m))
        return out

    def others(self, by, values):
        """Mask of the values in groups that are ticked off (for the grey background)."""
        hidden = self.hidden.get(by, set())
        m = np.isin(self.t[by], list(hidden)) if hidden else np.zeros(len(values), bool)
        if not self.with_na.get():
            m &= self.t[by] != NA
        return m & ~np.isnan(values)

    # ----- group selection -----
    def open_groups(self):
        if self.gwin and self.gwin.winfo_exists():
            self.gwin.lift()
            self.fill_groups()
            return
        g = self.gwin = tk.Toplevel(self.win)
        g.title("Groups")
        g.transient(self.win)
        g.geometry(f"+{self.win.winfo_rootx() + 40}+{self.win.winfo_rooty() + 90}")
        top = tk.Frame(g)
        top.pack(fill=tk.X, padx=8, pady=(8, 2))
        self.g_title = tk.Label(top, font=("Arial", 10, "bold"))
        self.g_title.pack(side=tk.LEFT)
        self.g_list = tk.Frame(g)
        self.g_list.pack(fill=tk.BOTH, expand=True, padx=8)
        bf = tk.Frame(g)
        bf.pack(fill=tk.X, padx=8, pady=8)
        tk.Button(bf, text="All", width=8, command=lambda: self.set_all(True)).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="None", width=8, command=lambda: self.set_all(False)).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="Close", width=8, command=g.destroy).pack(side=tk.RIGHT, padx=2)
        self.fill_groups()

    def fill_groups(self):
        """Pop-up contents for the current group-by: one tick box per group, with its colour."""
        if not (self.gwin and self.gwin.winfo_exists()):
            return
        by = self.group.get()
        self.g_title.config(text=f"Show these {by.lower()} groups:")
        for w in self.g_list.winfo_children():
            w.destroy()
        x = self.t[self.cx.get()]
        hidden = self.hidden.setdefault(by, set())
        self.g_vars = {}
        for r, (g, m) in enumerate(self.groups(by, x, shown_all=True)):
            v = tk.BooleanVar(value=g not in hidden)
            self.g_vars[g] = v
            tk.Checkbutton(self.g_list, variable=v, command=self.groups_changed).grid(row=r, column=0)
            tk.Label(self.g_list, text="      ", bg=self.colour(by, g)).grid(row=r, column=1, padx=4, pady=1)
            name = self.label(by, g)
            tk.Label(self.g_list, text=f"{g}" + (f"  {name[:40]}" if name else ""), anchor="w"
                     ).grid(row=r, column=2, sticky="w")
            tk.Label(self.g_list, text=f"{m.sum()}", fg=MUTED).grid(row=r, column=3, sticky="e", padx=6)

    def groups_changed(self):
        by = self.group.get()
        self.hidden[by] = {g for g, v in self.g_vars.items() if not v.get()}
        self.draw()

    def set_all(self, on):
        for v in self.g_vars.values():
            v.set(on)
        self.groups_changed()

    def redraw_all(self):
        self.draw()
        self.fill_groups()

    def resample(self):
        self.win.config(cursor="watch")
        self.win.update()
        try:
            self.t = training_table(self.lw, self.sampling.get())
        finally:
            self.win.config(cursor="")
        self.redraw_all()

    def refresh_groups(self):
        """After e-facies are imported or removed: the group-by list and the table rows."""
        names = self.group_names()
        self.group.config(values=names)
        if self.group.get() not in names:
            self.group.set("Facies" if self.lw.facies_of else "Dominant lithology")

    def e_facies_changed(self, select=False):
        self.ef = load_e_facies(self.lw.project)
        self.resample()
        self.refresh_groups()
        if select and "E-facies" in self.group_names():
            self.group.set("E-facies")
        self.redraw_all()

    def open_e_facies(self):
        EFaciesDialog(self.win, self.lw.project, self.lw.unit, self.e_facies_changed)

    # ----- drawing -----
    def draw(self):
        by = self.group.get()
        x = self.t[self.cx.get()]
        try:
            nb = max(5, min(200, int(self.bins.get())))
        except ValueError:
            nb = 30
        groups = self.groups(by, x)
        fig = self.fig
        fig.clear()
        unit = self.lw.unit
        if self.mode.get() == "jm":
            self.draw_jm(fig, by)
            self.mpl.draw()
            self.fill_table(by, x)
            hid = self.hidden.get(by, set())
            self.group_note.config(text=f"{len(hid)} group(s) hidden" if hid else "all groups shown")
            self.note.config(text=self.jm_note)
            return
        if self.mode.get() == "cross":
            y = self.t[self.cy.get()]
            ax = fig.add_subplot(111)
            try:
                size = max(1.0, min(80.0, float(self.dot.get())))
            except ValueError:
                size = 10.0
            # see-through: big soft dots show where points crowd; solid small dots show outliers
            alpha = 0.25 if self.see_through.get() else 1.0
            if self.is_point(self.cx.get()) or self.is_point(self.cy.get()):
                alpha, size = max(alpha, 0.7), size * 3       # few dots: small faint ones would be lost
            if self.grey.get():
                o = self.others(by, x) & ~np.isnan(y)
                if o.any():
                    ax.scatter(x[o], y[o], s=size * 0.6, color="#d9d9d9", alpha=min(1.0, alpha * 2),
                               edgecolors="none", label=f"others ({o.sum()})", zorder=0)
            for g, m in self.groups(by, x):
                m = m & ~np.isnan(y)
                if m.any():
                    ax.scatter(x[m], y[m], s=size, alpha=alpha, color=self.colour(by, g),
                               label=f"{g} ({m.sum()})", edgecolors="none")
            self.axis_scale(ax, self.cx.get(), "x")
            self.axis_scale(ax, self.cy.get(), "y")
            ax.set_xlabel(self.cx.get())
            ax.set_ylabel(self.cy.get())
            ax.grid(color=GRID)
            if ax.get_legend_handles_labels()[0]:
                leg = ax.legend(fontsize=8, loc="best", markerscale=max(1.0, 6 / max(size, 1) ** 0.5))
                for h in leg.legend_handles:              # legend dots always solid and readable
                    h.set_alpha(1)
            else:
                fig.text(0.5, 0.5, "No sample has both values. For point data measured at different depths,\n"
                                   "set Sampling to 'Each tile'.", ha="center")
            ax.set_title(f"{self.cy.get()} vs {self.cx.get()} by {by.lower()}", fontsize=11)
        elif not groups:
            fig.text(0.5, 0.5, "No values for this curve in the grouped tiles.", ha="center")
        elif self.mode.get() == "violin":
            self.draw_violins(fig, by, x, groups)
        else:
            lo, hi = np.nanpercentile(x, [0, 100] if self.is_point(self.cx.get()) else [0.5, 99.5])
            logx = self.curve_log(self.cx.get()) and lo > 0
            if hi <= lo:                                      # a single value
                lo, hi = (lo / 2, hi * 2) if logx else (lo - 0.5, hi + 0.5)
            bins = np.logspace(np.log10(lo), np.log10(hi), nb + 1) if logx else np.linspace(lo, hi, nb + 1)
            weights = lambda m: np.full(m.sum(), 1.0 / m.sum()) if self.density.get() else None
            if self.overlay.get():
                ax = fig.add_subplot(111)
                o = self.others(by, x)
                if self.grey.get() and o.any():
                    ax.hist(x[o], bins=bins, weights=weights(o), color="#e3e3e3", label=f"others ({o.sum()})")
                for g, m in groups:
                    ax.hist(x[m], bins=bins, weights=weights(m), histtype="step", linewidth=2,
                            color=self.colour(by, g), label=f"{g} ({m.sum()})")
                    ax.hist(x[m], bins=bins, weights=weights(m), alpha=0.12, color=self.colour(by, g))
                ax.legend(fontsize=8)
                axes = [ax]
            else:
                axes = fig.subplots(len(groups), 1, sharex=True, squeeze=False)[:, 0]
                for ax, (g, m) in zip(axes, groups):
                    ax.hist(x[m], bins=bins, weights=weights(m), color=self.colour(by, g),
                            edgecolor="white", linewidth=0.4)
                    p50 = np.median(x[m])
                    ax.axvline(p50, color="black", linewidth=1, linestyle="--")
                    name = self.label(by, g)
                    ax.text(1.002, 0.5, f"{g}\n{name[:22]}\nn={m.sum()}", transform=ax.transAxes, fontsize=8,
                            va="center", ha="left")
                    ax.tick_params(labelsize=8)
                    ax.grid(axis="x", color=GRID)
            for ax in axes:
                if logx:
                    ax.set_xscale("log")
            axes[-1].set_xlabel(self.cx.get())
            fig.suptitle(f"{self.cx.get()} by {by.lower()}" + ("  (proportion of each group)"
                                                              if self.density.get() else "  (samples)"),
                         fontsize=11)
            fig.subplots_adjust(right=0.86, hspace=0.15)
        self.mpl.draw()
        self.fill_table(by, x)
        n = int((~np.isnan(x)).sum())
        shown = sum(int(m.sum()) for _, m in groups)
        hid = self.hidden.get(by, set())
        self.group_note.config(text=f"{len(hid)} group(s) hidden" if hid else "all groups shown")
        self.note.config(text=f"{shown} of {n} samples of {self.cx.get()} shown ({self.sampling.get().lower()}), "
                              f"core depths matched to log depths with the current shift / tie points."
                              + ("  Dashed line = median (P50)." if self.mode.get() == "hist" else
                                 "  The table is for the X curve.")
                              + ("  Point data: only samples with a measurement count."
                                 if self.is_point(self.cx.get()) else ""))

    def curve_log(self, key):
        c = self.lw.s["core_l"] if key == "CORE_L" else self.lw.s["curves"].get(key, {})
        return bool(c.get("log"))

    def axis_scale(self, ax, key, axis):
        if self.curve_log(key):
            (ax.set_xscale if axis == "x" else ax.set_yscale)("log")

    def fill_table(self, by, x):
        self.table.delete(*self.table.get_children())
        self.stats = []
        for g, m in self.groups(by, x):
            v = x[m]
            row = (g, self.label(by, g), int(m.sum()), round(float(self.t["thick"][m].sum()), 2),
                   float(f"{np.mean(v):.4g}"), *(float(f"{q:.4g}") for q in np.percentile(v, [10, 50, 90])))
            self.stats.append(row)
            self.table.insert("", tk.END, values=row)

    def draw_violins(self, fig, by, x, groups):
        """One violin per group (the shape of its values), with a box inside: thick bar P25-P75, thin line
        P10-P90 (as in the table), white dot at P50. Groups with fewer than 3 values, or all one value,
        get dots only. Log curves are drawn on log10 values so the shapes are not squashed."""
        ax = fig.add_subplot(111)
        key = self.cx.get()
        logx = self.curve_log(key) and np.nanmin(x) > 0
        tf = np.log10 if logx else (lambda v: v)
        sets = [(g, tf(x[m]), self.colour(by, g)) for g, m in groups]
        o = self.others(by, x)
        if self.grey.get() and o.any():
            sets.append((f"others", tf(x[o]), "#d9d9d9"))
        rng = np.random.default_rng(0)
        for k, (g, v, col) in enumerate(sets):
            if len(v) >= 3 and np.ptp(v) > 0:
                parts = ax.violinplot(v, positions=[k], widths=0.85, showextrema=False, points=200)
                for b in parts["bodies"]:
                    b.set_facecolor(col)
                    b.set_edgecolor("#555555")
                    b.set_linewidth(0.6)
                    b.set_alpha(0.85)
                p10, p25, p50, p75, p90 = np.percentile(v, [10, 25, 50, 75, 90])
                ax.vlines(k, p10, p90, color="#333333", linewidth=1, zorder=3)
                ax.vlines(k, p25, p75, color="#333333", linewidth=5, zorder=3)
                ax.scatter([k], [p50], s=18, color="white", edgecolors="#333333", linewidths=0.6, zorder=4)
            else:
                ax.scatter(k + rng.uniform(-0.12, 0.12, len(v)), v, s=22, color=col, edgecolors="#555555",
                           linewidths=0.5, zorder=3)
        names = [g for g, _, _ in sets]
        many = len(names) > 8
        ax.set_xticks(range(len(sets)), labels=[f"{g}\nn={len(v)}" if not many else g for g, v, _ in sets],
                      rotation=45 if many else 0, ha="right" if many else "center", fontsize=8.5)
        ax.set_xlim(-0.6, len(sets) - 0.4)
        if logx:                                          # label log10 values with the real numbers
            lo, hi = ax.get_ylim()
            decades = np.arange(np.floor(lo), np.ceil(hi) + 1)
            steps = (1, 2, 5) if hi - lo < 3 else (1,)
            ticks = [d + np.log10(s) for d in decades for s in steps if lo <= d + np.log10(s) <= hi]
            ax.set_yticks(ticks, labels=[f"{10 ** t:.4g}" for t in ticks])
            ax.set_ylim(lo, hi)
        ax.set_ylabel(key + ("  (log scale)" if logx else ""))
        ax.grid(axis="y", color=GRID)
        ax.set_title(f"{key} by {by.lower()}   (box: P25-P75, line: P10-P90, dot: P50)", fontsize=11)
        fig.subplots_adjust(bottom=0.2 if many else 0.12)

    # ----- JM distance -----
    def default_jm_curves(self):
        """Every log, those made from the tile descriptions too (not point data, which would leave too few
        samples; not CORE_L)."""
        return [k for k in self.t["curves"] if k != "CORE_L" and not self.is_point(k)]

    def chosen_jm_curves(self):
        curves = self.t["curves"]
        chosen = self.default_jm_curves() if self.jm_curves is None else self.jm_curves
        return [k for k in curves if k in chosen]

    def open_jm_curves(self):
        """Tick the curves the JM distance uses."""
        if self.jwin and self.jwin.winfo_exists():
            self.jwin.lift()
            return
        g = self.jwin = tk.Toplevel(self.win)
        g.title("JM curves")
        g.transient(self.win)
        g.geometry(f"+{self.win.winfo_rootx() + 80}+{self.win.winfo_rooty() + 90}")
        tk.Label(g, text="Curves used for the JM distance:", font=("Arial", 10, "bold")).pack(anchor="w", padx=8,
                                                                                            pady=(8, 0))
        tk.Label(g, fg=MUTED, justify="left", text="Only samples with a value in every ticked curve count, so point\n"
                 "data (plugs ...) leaves few samples; use Sampling 'Each tile' for it.").pack(anchor="w", padx=8)
        lst = tk.Frame(g)
        lst.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        chosen = set(self.chosen_jm_curves())
        vars_ = {}
        for r, k in enumerate(self.t["curves"]):
            v = vars_[k] = tk.BooleanVar(value=k in chosen)
            what = "point data" if self.is_point(k) else ("core lightness" if k == "CORE_L" else
                                                            "tile descriptions" if self.is_tile(k) else "")
            what += ("; " if what else "") + "log10" if self.curve_log(k) else ""
            tk.Checkbutton(lst, text=k, variable=v, command=lambda: changed()).grid(row=r % 20, column=2 * (r // 20),
                                                                                    sticky="w")
            tk.Label(lst, text=what, fg=MUTED).grid(row=r % 20, column=2 * (r // 20) + 1, sticky="w", padx=(0, 12))

        def changed():
            self.jm_curves = [k for k, v in vars_.items() if v.get()]
            if self.mode.get() == "jm":
                self.draw()

        def set_to(keys):
            for k, v in vars_.items():
                v.set(k in keys)
            changed()
        bf = tk.Frame(g)
        bf.pack(fill=tk.X, padx=8, pady=8)
        tk.Button(bf, text="All logs", width=9, command=lambda: set_to(self.default_jm_curves())).pack(side=tk.LEFT,
                                                                                                    padx=2)
        tk.Button(bf, text="All", width=6, command=lambda: set_to(self.t["curves"])).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="None", width=6, command=lambda: set_to([])).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="Close", width=8, command=g.destroy).pack(side=tk.RIGHT, padx=2)

    def jm_data(self, by, curves):
        """(X, labels, classes, skipped) over the shown groups: each curve log10'd if it is drawn on a log
        scale, then standardised (z-score), keeping only samples with every curve."""
        n = len(self.t["log_depth"])
        cols = []
        for k in curves:
            v = np.asarray(self.t[k], float).copy()
            if self.curve_log(k):
                v = np.where(v > 0, np.log10(np.where(v > 0, v, 1)), np.nan)
            sd = np.nanstd(v)
            cols.append((v - np.nanmean(v)) / sd if sd > 0 else v * np.nan)
        X = np.column_stack(cols) if cols else np.empty((n, 0))
        ok = ~np.isnan(X).any(1) if cols else np.zeros(n, bool)
        lab = self.t[by]
        classes, skipped = [], []
        need = max(5, len(curves) + 2)                          # enough samples for a covariance matrix
        for g, m in self.groups(by, np.zeros(n)):
            k = int((m & ok).sum())
            (classes if k >= need else skipped).append((g, k))
        keep = ok & np.isin(lab, [g for g, _ in classes])
        return X[keep], lab[keep], classes, skipped

    def draw_jm(self, fig, by):
        """Heatmap of the JM distance between every pair of shown groups using all chosen curves together,
        and bars of the mean pairwise JM of each curve alone (which curves carry the separation)."""
        curves = self.chosen_jm_curves()
        self.jm_result = None
        self.jm_note = "JM distance: Bhattacharyya distance between two groups taken as multivariate normal, " \
                       "mapped to 0-2 (2 = no overlap)."
        if not curves:
            fig.text(0.5, 0.5, "No curves chosen: press 'JM curves ...'.", ha="center")
            return
        X, lab, classes, skipped = self.jm_data(by, curves)
        if len(classes) < 2:
            fig.text(0.5, 0.5, "Fewer than two groups have enough samples with a value in every chosen curve"
                     + (f"\n(skipped: {', '.join(f'{g} n={k}' for g, k in skipped)})" if skipped else "")
                     + ".\nTick fewer curves in 'JM curves ...', or leave out point data.", ha="center")
            return
        names = [g for g, _ in classes]
        m = jm_matrix(X, lab, names)
        single = [np.nanmean(jm_matrix(X[:, [i]], lab, names)) for i in range(len(curves))]
        self.jm_result = dict(by=by, curves=curves, classes=classes, skipped=skipped, matrix=m, single=single)
        import matplotlib.colors as mcolors
        cmap = mcolors.LinearSegmentedColormap.from_list("jm", ["#d7301f", "#fdae61", "#ffffbf", "#a6d96a",
                                                                "#1a9641"])
        many = len(names) > 10
        gs = fig.add_gridspec(1, 2, width_ratios=[2.3, 1], wspace=0.35, left=0.07, right=0.97,
                              bottom=0.2 if many else 0.14, top=0.88)
        ax = fig.add_subplot(gs[0])
        im = ax.imshow(np.ma.masked_invalid(m), cmap=cmap, vmin=0, vmax=2)
        n = len(names)
        fs = 8 if n <= 10 else (6.5 if n <= 16 else 5)
        for i in range(n):
            for j in range(n):
                if i != j:
                    v = m[i, j]
                    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=fs,
                            color="white" if v < 0.45 or v > 1.75 else TEXT,
                            fontweight="bold" if v < JM_FAIR else "normal")
        lbl = [f"{g}\n(n={k})" if not many else g for g, k in classes]
        ax.set_xticks(range(n), labels=lbl, fontsize=fs + 0.5, rotation=45 if many else 0,
                      ha="right" if many else "center")
        ax.set_yticks(range(n), labels=[f"{g} (n={k})" for g, k in classes], fontsize=fs + 0.5)
        from matplotlib.patches import Rectangle
        for i, (g, _) in enumerate(classes):                     # colour swatch left of each row
            ax.add_patch(Rectangle((-0.95, i - 0.38), 0.4, 0.76, color=self.colour(by, g), ec="#777777",
                                   lw=0.5, clip_on=False, transform=ax.transData))
        ax.set_xlim(-0.5, n - 0.5)
        ax.tick_params(length=0)
        ax.tick_params(axis="y", pad=max(14, 0.55 * 72 * fig.get_figheight() * 0.74 / n))
        cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
        cb.set_ticks([0, JM_FAIR, JM_GOOD, 2])
        cb.ax.tick_params(labelsize=8)
        cb.set_label("JM distance  (< 1.0 poor, 1.0-1.9 partial, 1.9+ good)", fontsize=8)
        pairs = m[np.triu_indices(n, 1)]
        ax.set_title(f"Pairwise JM distance by {by.lower()}  -  {len(curves)} curve(s) together\n"
                     f"mean {np.mean(pairs):.2f};  {int((pairs >= JM_GOOD).sum())} good, "
                     f"{int(((pairs >= JM_FAIR) & (pairs < JM_GOOD)).sum())} partial, "
                     f"{int((pairs < JM_FAIR).sum())} poor of {len(pairs)} pairs", fontsize=10)
        bx = fig.add_subplot(gs[1])
        order = np.argsort(single)
        bx.barh(range(len(curves)), [single[i] for i in order], color=[cmap(single[i] / 2) for i in order],
                edgecolor="#555555", linewidth=0.5)
        bx.set_yticks(range(len(curves)), labels=[curves[i] for i in order], fontsize=8)
        bx.axvline(np.mean(pairs), color="black", linestyle="--", linewidth=1)
        bx.set_ylim(-0.6, len(curves) + 0.1)
        bx.text(np.mean(pairs), len(curves) - 0.45, "all together ", fontsize=7.5, va="bottom", ha="right")
        bx.set_xlim(0, 2)
        bx.set_xlabel("mean pairwise JM", fontsize=8.5)
        bx.set_title("Each curve alone", fontsize=10)
        bx.grid(axis="x", color=GRID)
        bx.tick_params(axis="x", labelsize=8)
        worst = sorted(((m[i, j], names[i], names[j]) for i in range(n) for j in range(i + 1, n)))[:5]
        self.jm_note = (f"JM on {len(X)} samples ({self.sampling.get().lower()}), curves z-scored (log10 first for "
                        f"log-scale curves).  Hardest pairs: " + ", ".join(f"{a}-{b} {v:.2f}" for v, a, b in worst)
                        + (f".  Skipped (too few samples with every curve): "
                           + ", ".join(f"{g} n={k}" for g, k in skipped) if skipped else "") + ".")

    # ----- saving -----
    def ask_path(self, title, name, ext, types):
        lw = self.lw
        d = os.path.join(lw.project, SUMMARY_FOLDER_NAME)
        return filedialog.asksaveasfilename(parent=self.win, title=title, defaultextension=ext,
                                            initialdir=d if os.path.isdir(d) else lw.project,
                                            initialfile=name, filetypes=types)

    def base_name(self):
        return f"{os.path.basename(os.path.normpath(self.lw.project))}_{self.cx.get()}_by_" \
               f"{self.group.get().lower().replace(' %', '_percent').replace(' ', '_')}"

    def save_png(self):
        """PNG or vector PDF, at any width and height (a squarer plot area, for instance)."""
        core_export.save_chart_dialog(self.win, self.fig, self.mpl,
                                      core_export._folder(self.lw.project, SUMMARY_FOLDER_NAME),
                                      self.base_name(), "Save signature chart")

    def save_stats(self):
        if self.mode.get() == "jm":
            return self.save_jm()
        p = self.ask_path("Save statistics", self.base_name() + ".csv", ".csv", [("CSV", "*.csv")])
        if not p:
            return
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["curve", "group_by", "group", "name", "samples", f"thickness_{self.lw.unit}",
                        "mean", "p10", "p50", "p90"])
            for row in self.stats:
                w.writerow([self.cx.get(), self.group.get(), *row])

    def save_jm(self):
        """The JM matrix, the curves used and each curve's mean pairwise JM alone."""
        r = self.jm_result
        if not r:
            messagebox.showinfo("JM distance", "Nothing to save: no JM matrix is drawn.", parent=self.win)
            return
        by = r["by"].lower().replace(" %", "_percent").replace(" ", "_")
        name = f"{os.path.basename(os.path.normpath(self.lw.project))}_JM_by_{by}.csv"
        p = self.ask_path("Save JM distances", name, ".csv", [("CSV", "*.csv")])
        if not p:
            return
        names = [g for g, _ in r["classes"]]
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Jeffries-Matusita distance (0-2) by " + r["by"], "sampling", self.sampling.get()])
            w.writerow(["curves (z-scored; log10 for log-scale curves)", *r["curves"]])
            w.writerow([])
            w.writerow(["group", "samples", *names])
            for (g, k), row in zip(r["classes"], r["matrix"]):
                w.writerow([g, k, *("" if np.isnan(v) else f"{v:.3f}" for v in row)])
            w.writerow([])
            w.writerow(["curve", "mean pairwise JM alone"])
            for c, v in zip(r["curves"], r["single"]):
                w.writerow([c, f"{v:.3f}"])
            if r["skipped"]:
                w.writerow([])
                w.writerow(["skipped (too few samples)", *(f"{g} n={k}" for g, k in r["skipped"])])

    def export_training(self):
        name = f"{os.path.basename(os.path.normpath(self.lw.project))}_facies_training.csv"
        p = self.ask_path("Export training table", name, ".csv", [("CSV", "*.csv")])
        if not p:
            return
        t, u = self.t, self.lw.unit
        # the finest and coarsest grain size go last: they are not curves of their own in this window
        rows = [r for r in self.lw.rows if r["status"] == "core"]
        extra = [(n, dict(zip((r["tile_file"] for r in rows), x)))
                 for n, _, x, _ in tile_log_columns(self.lw.s, rows) if n not in t["curves"]]
        curves = t["curves"] + [n for n, _ in extra]
        value = {**{k: t[k] for k in t["curves"]}, **{n: [x[f] for f in t["tile"]] for n, x in extra}}
        cols = ["Facies", "Dominant lithology", "Biofacies", "Process code", "Grain size", "Sand %"]
        ef = "E-facies" in t
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([f"log_depth_{u}", f"core_depth_{u}", "tile_file", "facies", "facies_name",
                        "dominant_lithology", "biofacies", "process_class", "grain_size", "sand_percent_class"]
                       + (["e_facies", "e_facies_probability"] if ef else []) + curves)
            for i in range(len(t["log_depth"])):
                fc = t["Facies"][i]
                w.writerow([round(float(t["log_depth"][i]), 3), round(float(t["core_depth"][i]), 3), t["tile"][i],
                            fc, self.lw.facies_name.get(fc, ""), *(t[c][i] for c in cols[1:])]
                           + ([t["E-facies"][i], "" if np.isnan(t["E-facies probability"][i])
                               else float(f"{t['E-facies probability'][i]:.3g}")] if ef else [])
                           + ["" if np.isnan(value[k][i]) else float(f"{value[k][i]:.5g}") for k in curves])
        if messagebox.askyesno("Training table", f"{len(t['log_depth'])} rows (one per log sample in the cored "
                               f"tiles), {len(curves)} curves:\n\n{p}\n\nOpen the folder?", parent=self.win):
            os.startfile(os.path.dirname(p))


class EFaciesDialog:
    """Import e-facies from a delimited file (depth, e-facies code, optional probability and name), or
    remove them. Saved as WellLogs/e_facies.json; Facies signatures then offers 'E-facies' as a group."""
    def __init__(self, parent, project, unit, on_change):
        self.project, self.unit, self.on_change = project, unit, on_change
        self.header, self.rows, self.path = [], [], ""
        w = self.win = tk.Toplevel(parent)
        w.title("E-facies")
        w.transient(parent)
        w.geometry(f"+{parent.winfo_rootx() + 120}+{parent.winfo_rooty() + 90}")
        cur = load_e_facies(project)
        if cur:
            codes = sorted({r[2] for r in cur["intervals"] if r[2] != NA}, key=natural_key)
            now = (f"Loaded: {os.path.basename(cur.get('source', '?'))}  -  {len(cur['intervals'])} samples, "
                   f"{len(codes)} e-facies ({', '.join(codes)}), {cur.get('depth_ref', 'core')} depths")
        else:
            now = "No e-facies loaded yet."
        tk.Label(w, text=now, fg=MUTED, justify="left", wraplength=560).grid(row=0, column=0, columnspan=3,
                                                                             sticky="w", padx=8, pady=(8, 4))
        tk.Button(w, text="Choose file ...", command=self.choose).grid(row=1, column=0, sticky="w", padx=8)
        self.file_lbl = tk.Label(w, text="", fg="#333333")
        self.file_lbl.grid(row=1, column=1, columnspan=2, sticky="w")
        self.boxes = {}
        for r, (key, label) in enumerate((("depth", "Depth column"), ("code", "E-facies column"),
                                          ("prob", "Probability column (optional)"),
                                          ("name", "Name column (optional)")), start=2):
            tk.Label(w, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=2)
            b = self.boxes[key] = ttk.Combobox(w, state="readonly", width=30)
            b.grid(row=r, column=1, sticky="w", pady=2)
            b.bind("<<ComboboxSelected>>", lambda e: self.preview())
        self.ref = tk.StringVar(value="core")
        self.kind = tk.StringVar(value="top")
        f = tk.Frame(w)
        f.grid(row=6, column=0, columnspan=3, sticky="w", padx=8, pady=(6, 0))
        tk.Label(f, text="Depths are").pack(side=tk.LEFT)
        for v, t in (("core", "core depths (as the tiles)"), ("log", "log depths (shift applied to the core)")):
            tk.Radiobutton(f, text=t, variable=self.ref, value=v).pack(side=tk.LEFT)
        f = tk.Frame(w)
        f.grid(row=7, column=0, columnspan=3, sticky="w", padx=8)
        tk.Label(f, text="Each depth is the").pack(side=tk.LEFT)
        for v, t in (("top", "top of an interval (to the next depth)"), ("centre", "centre of a sample")):
            tk.Radiobutton(f, text=t, variable=self.kind, value=v, command=self.preview).pack(side=tk.LEFT)
        self.info = tk.Label(w, text="", fg=MUTED, justify="left", wraplength=560)
        self.info.grid(row=8, column=0, columnspan=3, sticky="w", padx=8, pady=6)
        bf = tk.Frame(w)
        bf.grid(row=9, column=0, columnspan=3, sticky="ew", padx=8, pady=(0, 8))
        self.ok = tk.Button(bf, text="Import", width=10, font=("Arial", 9, "bold"), state="disabled",
                            command=self.do_import)
        self.ok.pack(side=tk.LEFT)
        tk.Button(bf, text="Remove e-facies", state="normal" if cur else "disabled",
                  command=self.remove).pack(side=tk.LEFT, padx=8)
        tk.Button(bf, text="Close", width=8, command=w.destroy).pack(side=tk.RIGHT)

    def choose(self):
        start = os.path.join(self.project, "Raw Data")
        p = filedialog.askopenfilename(parent=self.win, title="E-facies file (depth, e-facies, probability ...)",
                                       initialdir=start if os.path.isdir(start) else self.project,
                                       filetypes=[("Text tables", "*.csv *.txt *.tsv"), ("All files", "*.*")])
        if not p:
            return
        try:
            self.header, self.rows = read_text_table(p)
        except Exception as e:
            messagebox.showerror("E-facies", f"Could not read the file:\n{e}", parent=self.win)
            return
        self.path = p
        self.file_lbl.config(text=os.path.basename(p))
        low = [h.lower() for h in self.header]
        pick = lambda test, dflt="": next((self.header[k] for k, h in enumerate(low) if test(h)), dflt)
        none = "(none)"
        self.boxes["depth"].config(values=self.header)
        self.boxes["depth"].set(pick(lambda h: "depth" in h or h in ("md", "dept"), self.header[0]))
        self.boxes["code"].config(values=self.header)
        self.boxes["code"].set(pick(lambda h: "facies" in h or "class" in h, self.header[min(1, len(self.header) - 1)]))
        for key, test in (("prob", lambda h: "prob" in h), ("name", lambda h: "name" in h)):
            self.boxes[key].config(values=[none] + self.header)
            self.boxes[key].set(pick(test, none))
        if any("log" in h and "depth" in h for h in low[:1]) or "log" in self.boxes["depth"].get().lower():
            self.ref.set("log")
        self.preview()

    def parse(self):
        """(depths, codes, probabilities, names, bad rows) from the chosen columns."""
        col = lambda key: self.header.index(self.boxes[key].get()) if self.boxes[key].get() in self.header else None
        cd, cc, cp, cn = col("depth"), col("code"), col("prob"), col("name")
        depths, codes, probs, names, bad = [], [], [], {}, 0
        for r in self.rows:
            try:
                d = float(r[cd].replace(",", ".") if r[cd].count(",") == 1 and "." not in r[cd] else r[cd])
            except (ValueError, TypeError):
                bad += 1
                continue
            c = r[cc].strip()
            c = NA if c.upper() in E_NA_WORDS else c
            p = None
            if cp is not None and c != NA:
                t = r[cp].strip().rstrip("%").strip()
                try:
                    p = float(t)
                    p = p / 100 if ("%" in r[cp] or p > 1) else p
                except ValueError:
                    p = None
            if cn is not None and c != NA and r[cn].strip():
                names.setdefault(c, r[cn].strip())
            depths.append(d)
            codes.append(c)
            probs.append(p)
        return depths, codes, probs, names, bad

    def preview(self):
        if not self.rows or self.boxes["depth"].get() == self.boxes["code"].get():
            self.ok.config(state="disabled")
            return
        depths, codes, probs, names, bad = self.parse()
        found = sorted({c for c in codes if c != NA}, key=natural_key)
        if not depths or not found:
            self.info.config(text="No rows with a depth and an e-facies in these columns.")
            self.ok.config(state="disabled")
            return
        step = np.median(np.diff(sorted(depths))) if len(depths) > 1 else 0
        self.info.config(text=f"{len(depths)} samples, {min(depths):g} - {max(depths):g} {self.unit}, step about "
                              f"{step:g}; {len(found)} e-facies: {', '.join(found)}; "
                              f"{sum(c == NA for c in codes)} marked NA"
                              + (f"; {sum(p is not None for p in probs)} with a probability" if any(
                                  p is not None for p in probs) else "")
                              + (f"; {bad} rows without a depth skipped" if bad else "") + ".")
        self.ok.config(state="normal")

    def do_import(self):
        depths, codes, probs, names, _ = self.parse()
        found = sorted({c for c in codes if c != NA}, key=natural_key)
        ef = {"source": self.path, "imported": __import__("time").strftime("%Y-%m-%d %H:%M"),
              "depth_ref": self.ref.get(), "depth_kind": self.kind.get(),
              "columns": {k: b.get() for k, b in self.boxes.items()},
              "colours": {c: E_FACIES_PALETTE[k % len(E_FACIES_PALETTE)] for k, c in enumerate(found)},
              "names": names, "intervals": e_facies_intervals(depths, codes, probs, self.kind.get())}
        old = load_e_facies(self.project)
        oq = (old or {}).get("qc") or {}
        had = bool(old) and bool(any(oq.get("expected", {}).values()) or oq.get("lith") or old.get("notes")
                                 or old.get("notes_general") or (old.get("names") and not names))
        keep = had and messagebox.askyesno(
            "E-facies", "Keep what was set for the previous e-facies: expected core facies, lithology class, "
            "names and notes of each code?\n\nOnly if the codes mean the same thing as before - a new chat run may "
            "number its e-facies differently (EF1 can be a different e-facies).\n\nNo: start afresh (the facies left "
            "out and the confidence limits are kept; names come from the file, if it has them).", parent=self.win)
        if old and oq and not keep:
            ef["qc"] = {k: v for k, v in oq.items() if k in ("leave_out", "bands")}
        if keep:                                    # keep the choices of codes still there
            qc = oq
            qc["expected"] = {k: v for k, v in qc.get("expected", {}).items() if k in found}
            qc["lith"] = {k: v for k, v in qc.get("lith", {}).items() if k in found}
            ef["qc"] = qc
            ef["names"] = {**{k: v for k, v in old.get("names", {}).items() if k in found}, **names}
            ef["notes"] = {k: v for k, v in old.get("notes", {}).items() if k in found}
            ef["notes_general"] = old.get("notes_general", "")
        save_e_facies(self.project, ef)
        self.win.destroy()
        self.on_change(select=True)

    def remove(self):
        if not messagebox.askyesno("E-facies", "Remove the imported e-facies from this project?\n(The source file "
                                   "is not touched.)", parent=self.win):
            return
        try:
            os.remove(os.path.join(folder(self.project), E_FACIES_FILE))
        except OSError:
            pass
        self.win.destroy()
        self.on_change()


# names a curve cannot be given (lower case): the other columns of the training table and exports
RESERVED_CURVE_NAMES = {"core_l", "curves", "log_depth", "core_depth", "thick", "tile", "facies",
                        "dominant lithology", "biofacies", "process code", "grain size", "sand %", "e-facies",
                        "e-facies probability", "e_facies", "e_facies_probability"}


class CurvesDialog:
    """Choose the curves to show, their min / max, no-data value, log scale and colour;
    put them in the order the tracks are drawn; remove curves you do not want (one by one, or all
    the ticked ones)."""
    COLS = ("Select", "Show", "Curve", "Unit", "Notes", "Min", "Max", "No-data", "Log", "Colour", "Depths", "Draw as",
            "", "")

    def __init__(self, app):
        self.app = app
        s = app.s
        win = self.win = tk.Toplevel(app.win)
        win.title("Log curves")
        win.transient(app.win)
        win.grab_set()
        tk.Label(win, justify="left", fg=MUTED,
                 text="Show: draw the curve (shown curves are also the ones exported per tile).\nMin / max set the "
                      "track's scale. No-data: a value that means 'no reading' in this curve (e.g. 0 or "
                      "-99999),\nif the file does not say so itself. The list runs in the order of the tracks, left to "
                      "right: select curves and move them up or down, then press OK.\n'Remove selected' takes "
                      "the selected curves out of the project. Depths (point data): core = the points move with the "
                      "core when it is shifted, log = they stay with the well logs.\nCurve and Notes can be "
                      "typed over: give a cryptic curve a clearer name (it is then used everywhere: tracks, "
                      "signatures, exports, Core summary)\nand note what it is (e.g. the original name, the "
                      "property, 'sensitive to cement'). Notes start as the file name; notes you write go into "
                      "the e-facies prompt.").pack(anchor="w", padx=10, pady=(8, 2))
        outer = tk.Frame(win)
        outer.pack(fill=tk.BOTH, expand=True, padx=10)
        cv = self.cv = tk.Canvas(outer, highlightthickness=0, height=min(520, 30 * (len(s["curves"]) + 2) + 30))
        sb = tk.Scrollbar(outer, command=cv.yview)
        cv.config(yscrollcommand=sb.set)
        cv.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        grid = self.grid = tk.Frame(cv)
        cv.create_window(0, 0, window=grid, anchor="nw")
        grid.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all"), width=grid.winfo_reqwidth()))
        for k, t in enumerate(self.COLS):
            tk.Label(grid, text=t, font=("Arial", 9, "bold")).grid(row=0, column=k, padx=4, sticky="w")
        self.rows = []
        entries = [(k, s["core_l"] if k == "CORE_L" else s["curves"][k]) for k in ordered_keys(s)
                   if k != "CORE_L" or app.core_l is not None]
        for r, (key, c) in enumerate(entries, start=1):
            self.add_row(r, key, c)
            self.rows[-1]["at"] = r
        of = tk.Frame(win)
        of.pack(fill=tk.X, pady=(8, 0), padx=10)
        tk.Button(of, text="Move selected logs up", command=lambda: self.move(-1)).pack(side=tk.LEFT, padx=2)
        tk.Button(of, text="Move selected logs down", command=lambda: self.move(1)).pack(side=tk.LEFT, padx=2)
        tk.Button(of, text="Move selected logs to top", command=self.to_top).pack(side=tk.LEFT, padx=2)
        tk.Button(of, text="Reorder all logs alphabetically", command=self.sort_rows).pack(side=tk.LEFT, padx=8)
        bf = tk.Frame(win)
        bf.pack(fill=tk.X, pady=8, padx=10)
        tk.Button(bf, text="Select all", command=lambda: self.select(True)).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="Select none", command=lambda: self.select(False)).pack(side=tk.LEFT, padx=2)
        tk.Button(bf, text="Remove selected", fg="#a00000",
                  command=lambda: self.remove([r for r in self.rows if r["sel"].get()])).pack(side=tk.LEFT, padx=8)
        tk.Button(bf, text="Show all", command=lambda: self.show_all(True)).pack(side=tk.LEFT, padx=(14, 2))
        tk.Button(bf, text="Show none", command=lambda: self.show_all(False)).pack(side=tk.LEFT, padx=2)
        self.cancel_btn = tk.Button(bf, text="Cancel", width=12, command=win.destroy)
        self.cancel_btn.pack(side=tk.RIGHT, padx=4)
        tk.Button(bf, text="Apply", width=12, command=self.apply).pack(side=tk.RIGHT, padx=4)
        tk.Button(bf, text="OK", width=12, font=("Arial", 10, "bold"), command=self.ok).pack(side=tk.RIGHT, padx=4)

    def add_row(self, r, key, c):
        g = self.grid
        row = {"key": key, "sel": tk.BooleanVar(value=False), "show": tk.BooleanVar(value=bool(c.get("show"))),
               "min": tk.StringVar(value=f"{float(c['min']):g}"),
               "max": tk.StringVar(value=f"{float(c['max']):g}"),
               "nodata": tk.StringVar(value="" if c.get("nodata") in (None, "") else f"{float(c['nodata']):g}"),
               "log": tk.BooleanVar(value=bool(c.get("log"))), "colour": c.get("colour") or "#333333",
               "widgets": [], "ref": tk.StringVar(value=c.get("ref") or "log"),
               "style": tk.StringVar(value=c.get("style") or POINT_STYLES[0]), "points": bool(c.get("points")),
               "name": tk.StringVar(value=key), "note": tk.StringVar(value="" if key == "CORE_L" else curve_note(c))}
        core, tile = key == "CORE_L", bool(c.get("tile"))
        row["tile"] = tile
        add = lambda w, col, **kw: (w.grid(row=r, column=col, **kw), row["widgets"].append(w))
        add(tk.Checkbutton(g, variable=row["sel"]), 0)
        add(tk.Checkbutton(g, variable=row["show"]), 1)
        if core:
            add(tk.Label(g, text=key), 2, sticky="w", padx=4)
        else:
            add(tk.Entry(g, textvariable=row["name"], width=14), 2, sticky="w", padx=2)
        add(tk.Label(g, text="0-100" if core else c.get("unit", "")), 3, sticky="w")
        if core:
            add(tk.Label(g, text="core photos", fg=MUTED), 4, sticky="w", padx=4)
        else:
            add(tk.Entry(g, textvariable=row["note"], width=36), 4, sticky="w", padx=2)
        add(tk.Entry(g, textvariable=row["min"], width=9), 5, padx=2)
        add(tk.Entry(g, textvariable=row["max"], width=9), 6, padx=2)
        if not core and not tile:
            add(tk.Entry(g, textvariable=row["nodata"], width=8), 7, padx=2)
        add(tk.Checkbutton(g, variable=row["log"]), 8)
        b = tk.Button(g, text="    ", bg=row["colour"], width=4)
        b.config(command=lambda: self.pick(row, b))
        add(b, 9, padx=2)
        if row["points"]:
            if tile:
                add(tk.Label(g, text="core", fg=MUTED), 10, sticky="w", padx=4)
            else:
                add(ttk.Combobox(g, textvariable=row["ref"], values=("core", "log"), state="readonly", width=5),
                    10, padx=2)
            add(ttk.Combobox(g, textvariable=row["style"], values=POINT_STYLES, state="readonly", width=11),
                11, padx=2)
        else:
            add(tk.Label(g, text="core" if core else "log", fg=MUTED), 10, sticky="w", padx=4)
        if not core:
            add(tk.Button(g, text="Full range", command=lambda: self.full(row)), 12, padx=2)
        if not core and not tile:
            add(tk.Button(g, text="Remove", command=lambda: self.remove([row])), 13, padx=2)
        self.rows.append(row)

    def select(self, on):
        for row in self.rows:
            row["sel"].set(on)

    def show_all(self, on):
        """Tick or clear every Show box (drawn on OK)."""
        for row in self.rows:
            row["show"].set(on)

    def move(self, step):
        """Move the ticked rows one place up (-1) or down (1), keeping their order; ticked rows
        already at the end of the list stay there. Takes effect in the display on OK."""
        rows = self.rows
        picked = [row for row in rows if row["sel"].get()]
        if not picked:
            messagebox.showinfo("Move", "Tick the Select box of the curves to move first.", parent=self.win)
            return
        for i in (range(1, len(rows)) if step < 0 else range(len(rows) - 2, -1, -1)):
            if rows[i]["sel"].get() and not rows[i + step]["sel"].get():
                rows[i], rows[i + step] = rows[i + step], rows[i]
        self.regrid()
        self.see(picked[0] if step < 0 else picked[-1])

    def to_top(self):
        """Move the ticked rows to the top of the list, keeping their order."""
        picked = [row for row in self.rows if row["sel"].get()]
        if not picked:
            messagebox.showinfo("Move", "Tick the Select box of the curves to move first.", parent=self.win)
            return
        self.rows[:] = picked + [row for row in self.rows if not row["sel"].get()]
        self.regrid()
        self.cv.yview_moveto(0)

    def sort_rows(self):
        self.rows.sort(key=lambda row: (row["name"].get().strip().casefold(), row["name"].get().strip()))
        self.regrid()
        self.cv.yview_moveto(0)

    def regrid(self):
        """Lay the rows out again in the order of self.rows (each widget keeps its column). Only rows
        that changed place are touched, so a move in a long list stays quick."""
        for r, row in enumerate(self.rows, start=1):
            if row.get("at") != r:
                row["at"] = r
                self.grid.tk.call("grid", "configure", *row["widgets"], "-row", r)    # one call per row

    def see(self, row):
        """Scroll the list just enough to show this row."""
        self.win.update_idletasks()
        w, total = row["widgets"][0], self.grid.winfo_height()
        top, base = w.winfo_y(), w.winfo_y() + w.winfo_height()
        view_top, view_h = self.cv.canvasy(0), self.cv.winfo_height()
        if top < view_top:
            self.cv.yview_moveto(top / total)
        elif base > view_top + view_h:
            self.cv.yview_moveto((base - view_h) / total)

    def pick(self, row, b):
        c = colorchooser.askcolor(row["colour"], parent=self.win)[1]
        if c:
            row["colour"] = c
            b.config(bg=c)

    def full(self, row):
        """Min / max = the curve's full range, leaving out the no-data value typed in this row."""
        _, v, *more = self.app.curves.get(row["key"], (None, np.array([])))
        v = np.concatenate([v, *more[1:]])              # point data: with the ends of its range bars
        v = v[~np.isnan(v)] if len(v) else v
        try:
            nd = row["nodata"].get().strip()
            if nd:
                v = v[~np.isclose(v, float(nd))]
        except ValueError:
            messagebox.showerror("Curves", f"{row['key']}: the no-data value must be a number.", parent=self.win)
            return
        if len(v):
            lo, hi = nice_range(v)
            if row["tile"] and self.app.s["curves"][row["key"]]["min"] > self.app.s["curves"][row["key"]]["max"]:
                lo, hi = hi, lo                         # phi, drawn with coarser to the right: keep it so
            row["min"].set(f"{lo:g}")
            row["max"].set(f"{hi:g}")

    def remove(self, rows):
        """Take curves out of the project now. A file left with no curves is deleted from the
        WellLogs folder (the copy made at import; the original file is not touched)."""
        rows = [r for r in rows if r["key"] != "CORE_L" and not r["tile"]]
        if not rows:
            messagebox.showinfo("Remove", "Tick the Select box of the curves to remove first.\n\nCORE_L and the "
                                "logs made from the tile descriptions cannot be removed: clear their Show box "
                                "instead.", parent=self.win)
            return
        s = self.app.s
        keys = [r["key"] for r in rows]
        left = {c["file"] for k, c in s["curves"].items() if k not in keys}
        gone_files = sorted({s["curves"][k]["file"] for k in keys} - left)
        names = ", ".join(keys[:12]) + (f" and {len(keys) - 12} more" if len(keys) > 12 else "")
        msg = f"Remove {len(keys)} curve(s) from the project?\n\n{names}"
        if gone_files:
            msg += ("\n\nNo curves would be left from " + ", ".join(gone_files) + ", so the copy in the "
                    "WellLogs folder is deleted too (your original file is not touched).")
        msg += "\n\nTo get a curve back, import its file again."
        if not messagebox.askyesno("Remove curves", msg, parent=self.win):
            return
        order = [k for k in ordered_keys(s) if k not in keys]
        s["core_l"]["pos"] = order.index("CORE_L")
        for k in keys:
            s["curves"].pop(k, None)
            self.app.curves.pop(k, None)
        for f in gone_files:
            try:
                os.remove(os.path.join(folder(self.app.project), f))
            except OSError as e:
                print(f"  could not delete {f}: {e}")
            s["trimmed"].pop(f, None)
            s["points"].pop(f, None)
        s["files"] = [f for f in s["files"] if f in left]
        save_settings(self.app.project, s)
        for r in rows:
            for w in r["widgets"]:
                w.destroy()
            self.rows.remove(r)
        self.app.redraw()

    def ok(self):
        if self.apply():
            self.win.destroy()

    def apply(self):
        """Draw the log with the settings in the list, leaving this window open. False if a value is wrong
        (then nothing is changed)."""
        s = self.app.s
        changed_nodata = False
        values = []
        for row in self.rows:
            try:
                lo, hi = float(row["min"].get()), float(row["max"].get())
                nd = row["nodata"].get().strip()
                nd = float(nd) if nd else None
            except ValueError:
                messagebox.showerror("Curves", f"{row['key']}: min, max and no-data must be numbers.",
                                     parent=self.win)
                return False
            if lo == hi:
                messagebox.showerror("Curves", f"{row['key']}: min and max must differ.", parent=self.win)
                return False
            if row["log"].get() and min(lo, hi) <= 0:
                messagebox.showerror("Curves", f"{row['key']}: a log scale needs min and max above 0.",
                                     parent=self.win)
                return False
            values.append((row, lo, hi, nd))
        seen = {}
        for row in self.rows:                        # the curve names: typed over to rename a curve
            name = row["key"] if row["key"] == "CORE_L" else row["name"].get().strip()
            problem = ("a curve needs a name" if not name else
                       "brackets ( ) cannot be used in a curve name" if "(" in name or ")" in name else
                       f"'{name}' is a column of the exported tables; choose another name"
                       if name.casefold() in RESERVED_CURVE_NAMES and row["key"] != "CORE_L" else
                       f"'{name}' is used by another curve" if name.casefold() in seen else "")
            if problem:
                messagebox.showerror("Curves", f"{row['key']}: {problem}.", parent=self.win)
                return False
            seen[name.casefold()] = row
            row["new_key"] = name
        for row, lo, hi, nd in values:               # all checked: now change the settings
            c = s["core_l"] if row["key"] == "CORE_L" else s["curves"][row["key"]]
            if row["key"] != "CORE_L":
                changed_nodata |= c.get("nodata") != nd
                c["nodata"] = nd
                c["note"] = row["note"].get().strip()
            if row["points"]:
                c.update(ref=row["ref"].get(), style=row["style"].get())
            c.update(show=row["show"].get(), min=lo, max=hi, log=row["log"].get(), colour=row["colour"])
        old = {row["new_key"]: row["key"] for row in self.rows}     # new name -> name it had
        order = [row["new_key"] for row in self.rows]   # the list order = the order of the tracks
        if "CORE_L" in order:
            s["core_l"]["pos"] = order.index("CORE_L")
        s["curves"] = {k: s["curves"][old[k]] for k in order if k != "CORE_L"}
        self.app.curves = {k: self.app.curves[old[k]] for k in s["curves"] if old[k] in self.app.curves}
        for row in self.rows:
            row["key"] = row["new_key"]
        if changed_nodata:                          # re-read the values with the new no-data settings
            self.app.curves, _ = load_curves(self.app.project, s, self.app.unit, self.app.rows)
        self.app.redraw()
        self.cancel_btn.config(text="Close")        # what was applied stays
        return True
