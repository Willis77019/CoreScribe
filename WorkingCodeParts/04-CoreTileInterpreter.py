#!/usr/bin/env python
# coding: utf-8

"""
=============================================================================
Core Tile Interpreter   (Workflow Step 3b)
=============================================================================
Description:
    Sends ONE tile to Gemini and returns a structured interpretation that
    matches the Output template:
        Lithology & Physical Sedimentary Structures (+ grain size and
        range, sand %, process code and Bioturbation Index)
        Fossils & Grains (carbonates; empty for most clastic tiles)
        Ichnology
        Diagenesis & Porosity (empty unless notable)
        Summary
        Depositional Environment Interpretation (+ candidate surfaces)
    plus top/bottom edge states used to carry context to the next tile.

    Each API call is stateless, so every prompt contains, in this order:
      1. Background.txt         (standing instructions - system instruction)
      2. Current tile metadata  (target / above / below depth ranges)
      3. Prior tile output      (continuity anchor, optional)
      4. Redo comments          (from the Edit window, optional)
      5. The ABOVE/TARGET/BELOW composite image (03-CoreTileComposite.py)

    Step 3c (Edit window) will import interpret_tile(). Running this file
    directly interprets one tile and shows the raw answer in a window (with
    the tile given on the command line: prints it), for testing.

Setup:
    - API key: GEMINI_API_KEY in  CoreInterpretation/.env
    - Background: Background.txt in the project folder
      (the folder that contains the tiles folder, e.g. CoreIntrpTst01/)

Prerequisites:
    pip install google-genai python-dotenv pydantic opencv-python numpy

Usage (test one tile):
    python 04-CoreTileInterpreter.py                       -> dialogs
    python 04-CoreTileInterpreter.py <tiles_dir> <tile_file>
=============================================================================
"""

import os
import core_ui
import sys
import re
import json
import hashlib
import time
import cv2
from typing import List, Literal, Optional
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from google import genai
from google.genai import types

from google.genai import errors

from core_loader import load
composite = load("CoreTileComposite")

# ==========================================
# --- SETTINGS ---
# ==========================================
# Models are chosen on the Startup window ("Gemini models ..." link) and kept in
# startup_settings.json; the defaults are in core_ui.DEFAULT_GEMINI.
_GEMINI = core_ui.gemini_settings()
MODEL_NAME = _GEMINI["model"]                # main model
FALLBACK_MODEL = _GEMINI["fallback"]         # used when MODEL_NAME's daily free quota is used up
ON_DAILY_QUOTA = _GEMINI["on_daily_quota"]   # 'ask' | 'switch' | 'stop'
THINKING_LEVEL = _GEMINI["thinking_level"]   # 'default' = the model's own; else minimal/low/medium/high
TEMPERATURE = _GEMINI["temperature"]  # set in the Gemini models window (default 0.4; was fixed at 0.2)
KEY_MODE = _GEMINI["key_mode"]        # 'free' | 'free_then_paid' | 'paid' (Gemini models window)
BACKGROUND_FILE_NAME = "Background.txt"
ENV_FILE = core_ui.ENV_FILE     # ..\.env in development, next to the .exe when compiled
SEND_TARGET_TILE_SEPARATELY = True  # also send the TARGET tile alone, at full resolution
MEDIA_RESOLUTION = "MEDIA_RESOLUTION_HIGH"  # LOW / MEDIUM / HIGH - how much detail Gemini keeps
                                           # from each image (HIGH uses more tokens per call)
RETRIES_ON_RATE_LIMIT = 3           # per-minute limit: wait and retry this many times
RETRY_WAIT_SECONDS = 30             # wait used when Google does not say how long to wait
PAID_KEY_NAME = "GEMINI_PAID_API_KEY"  # optional second key in .env, used for batch jobs
BATCH_MAX_TILES_PER_JOB = 300       # a longer list is split over several batch jobs
BATCH_UPLOAD_THREADS = 6            # images uploaded in parallel when submitting a batch
# ==========================================


# --- Output structure (Gemini is forced to return exactly this JSON) ---
class CandidateSurface(BaseModel):
    depth: Optional[float] = Field(description="Estimated depth of the surface/contact, or null")
    surface_type: str = Field(description="e.g. erosional contact, flooding surface, ravinement, gradational "
                                          "contact, hardground, firmground, subaerial exposure / karst surface")
    confidence: Literal["Low", "Med", "High"]
    note: str = Field(description="Visual support, and what to check at higher zoom or in adjacent tiles")


# Dominant lithology choices (one per tile). Also used for the lithology column in the displays.
LITHOLOGIES = ("sandstone", "muddy sandstone", "heterolithic sand-mud", "siltstone", "mudstone / shale",
               "conglomerate", "coal", "lime mudstone", "wackestone", "packstone", "grainstone", "boundstone",
               "rudstone / floatstone", "dolostone", "marl", "evaporite", "chert", "volcanic / tuff", "other",
               "n/a")
# Suggested structure names, so the same structure gets the same name down the core
STRUCTURE_TERMS = ("trough cross-bedding", "planar cross-bedding", "herringbone cross-bedding",
                   "hummocky cross-stratification", "swaley cross-stratification", "current ripple lamination",
                   "wave ripple lamination", "climbing ripples", "planar lamination", "flaser bedding",
                   "wavy bedding", "lenticular bedding", "mud drapes", "double mud drapes", "tidal bundles",
                   "graded bedding", "massive", "soft-sediment deformation", "convolute lamination",
                   "load casts", "flame structures", "rip-up clasts", "lag", "scour surface",
                   "desiccation cracks", "synaeresis cracks", "rootlets", "carbonaceous debris",
                   "fenestral fabric", "microbial lamination", "stromatolites", "tepee structures",
                   "nodular bedding", "chicken-wire anhydrite")


# Modified Wentworth grain size in half-phi steps, coarsest first ("c" = coarser half of the class,
# "f" = finer half). The AI's grain sizes are always saved with "?": a guess from a photo until a
# reviewer deletes the "?".
GRAIN_SIZES = ("P", "Gc", "Gf", "vCc", "vCf", "Cc", "Cf", "Mc", "Mf", "Fc", "Ff", "vFc", "vFf", "Sc", "Sf", "CL")
GRAIN_SIZE_FIELDS = ("grain_size", "grain_size_finest", "grain_size_coarsest")
_GRAIN_LOOKUP = {g.lower(): g for g in GRAIN_SIZES}


def grain_size_code(text):
    """'mf' -> 'Mf', 'vff?' -> 'vFf?', '' or 'n/a' -> ''; None when it is not a grain size code."""
    t = (text or "").strip()
    if t.lower() in ("", "n/a", "na"):
        return ""
    q = "?" if t.endswith("?") else ""
    code = _GRAIN_LOOKUP.get(t.rstrip("?").strip().lower())
    return code + q if code else None


def mark_grain_sizes(result):
    """The AI's grain sizes get a "?" (only a person can confirm them); "n/a" becomes ""."""
    for k in GRAIN_SIZE_FIELDS:
        code = grain_size_code(result.get(k))
        result[k] = (code if code.endswith("?") else code + "?") if code else ""
    return result


class SedStructure(BaseModel):
    name: str = Field(description="Structure name in lower case, e.g. 'trough cross-bedding'")
    confidence: Literal["Confident", "Likely", "Possible", "Unsure"]


class Ichnogenus(BaseModel):
    name: str = Field(description="Ichnogenus name only, e.g. 'Planolites', 'Skolithos'")
    confidence: Literal["Confident", "Likely", "Possible", "Unsure"]


class TileInterpretation(BaseModel):
    status: Literal["core", "empty"] = Field(
        description='"empty" if the TARGET shows no rock (only labels, packing material or empty box)')
    similar_to_previous: bool = Field(description="True if substantially similar to the prior tile")
    lithology_structures: List[str] = Field(
        description="Bullets: Lithology & Physical Sedimentary Structures seen in the TARGET tile "
                    "(for carbonates include depositional texture, e.g. Dunham / Embry-Klovan name; "
                    "for evaporites the mineral and fabric, e.g. nodular anhydrite, bedded halite)")
    dominant_lithology: Literal[LITHOLOGIES] = Field(
        description="The one lithology that makes up most of the TARGET tile. heterolithic sand-mud = "
                    "interbedded sand and mud with neither dominant; carbonates by Dunham texture. "
                    '"n/a" if empty')
    sedimentary_structures: List[SedStructure] = Field(
        description="Every physical sedimentary structure named in the lithology bullets, once each, with "
                    "its confidence. Use these names where they fit: " + ", ".join(STRUCTURE_TERMS) +
                    ". Empty list [] if none are visible")
    grain_size: Literal[GRAIN_SIZES + ("n/a",)] = Field(
        description="Typical (median) grain size of the TARGET tile on the modified Wentworth scale in half-phi "
                    "steps, c = coarser and f = finer half of each class: P = pebble or coarser (> 4 mm), "
                    "Gc granule 2.8-4 mm, Gf 2-2.8 mm, vCc very coarse sand 1.4-2 mm, vCf 1-1.4 mm, "
                    "Cc coarse 0.71-1 mm, Cf 0.5-0.71 mm, Mc medium 0.35-0.5 mm, Mf 0.25-0.35 mm, "
                    "Fc fine 0.18-0.25 mm, Ff 0.125-0.18 mm, vFc very fine 0.088-0.125 mm, vFf 0.0625-0.088 mm, "
                    "Sc coarse silt 16-62 microns, Sf fine silt 4-16 microns, CL clay < 4 microns. "
                    "For carbonates the size of the grains (allochems); CL for lime mud. "
                    '"n/a" if empty, or for coal and evaporite')
    grain_size_finest: Literal[GRAIN_SIZES + ("n/a",)] = Field(
        description='Finest grain size present in a meaningful amount in the TARGET tile (same codes); "n/a" '
                    'as for grain_size')
    grain_size_coarsest: Literal[GRAIN_SIZES + ("n/a",)] = Field(
        description='Coarsest grain size present in a meaningful amount in the TARGET tile (same codes), not '
                    'single scattered clasts; "n/a" as for grain_size')
    ainsworth_code: str = Field(
        description='Ainsworth et al. (2011) process code for marginal-marine / coastal deposits: one to three '
                    'letters F (fluvial), W (wave), T (tide), ordered from most to least important. First letter '
                    'capital = dominated, second lowercase = influenced, third lowercase = affected; use only the '
                    'processes that are meaningfully active (e.g. "F", "Fw", "Fwt", "Wtf", "Tfw"). Add "?" when '
                    'the evidence in the tile is weak (e.g. "Wt?"). Also give a code for carbonate or mixed '
                    'facies when wave, tide or river processes are evident (e.g. oolitic or skeletal shoals, '
                    'tidal flats and channels, storm beds). "n/a" if empty, or if no fluvial, wave or tidal '
                    'process can be read from the rock (e.g. deep-water, lacustrine, evaporite or most '
                    'restricted-lagoon facies)')
    sand_percent: Optional[int] = Field(
        description="Estimated percent (0-100) of the TARGET tile that is sand or coarser (sandstone, "
                    "conglomerate); the rest is mud (siltstone, mudstone, shale). For carbonates: percent "
                    "grain-supported fabric (grainstone, packstone, rudstone) versus mud-supported fabric "
                    "(mudstone, wackestone). One estimate for the whole tile, to the nearest 10. "
                    "null if empty or not applicable (e.g. evaporite, coal)")
    bioturbation_index: str = Field(description='Estimated BI 0-6, e.g. "BI 2-3", or "n/a" if empty')
    biofacies: Literal["B0", "B1_Br", "B1_Ma", "B2_Br", "B2_Ma", "n/a"] = Field(
        description="One ichnological biofacies state for the tile, consistent with the BI: "
                    "B0 = burrows rare or absent (BI 0-1): high sedimentation rate, fluid mud, or "
                    "anoxic / hypersaline stress. "
                    "B1 = moderate bioturbation (BI 2-3); B2 = abundant (BI 4-6). "
                    "Then judge, from the trace-fossil suite, whether the setting was brackish (_Br) or "
                    "fully marine (_Ma). Brackish: low diversity, diminutive or monospecific / opportunistic "
                    "burrows (e.g. Planolites, Teichichnus, Gyrolithes, Cylindrichnus, simple Skolithos), "
                    "restricted bay or fluvio-tidal transition. Marine: higher diversity, full-sized forms, "
                    "stenohaline indicators (e.g. Zoophycos, Chondrites, Asterosoma, Rhizocorallium, "
                    "Phycosiphon, Thalassinoides with Cruziana suite), open shoreface / shelf. "
                    '"n/a" if empty, or if the rock cannot carry a burrow signal (e.g. evaporite, coal)')
    biota: List[str] = Field(
        description="Bullets: body fossils, skeletal grains and other allochems (ooids, peloids, oncoids, "
                    "intraclasts), microbial fabrics; abundance and preservation, with resolution caveats. "
                    "Empty list [] if none are visible or they are not significant (usual in clastic rock)")
    ichnology: List[str] = Field(
        description="Bullets: trace fossils and burrows in the TARGET tile. Study IMAGE 2 closely for subtle "
                    "burrow outlines, fill colour or grain-size contrast, linings, spreiten, mottling and "
                    "disrupted laminae. Where visible, give the likely ichnogenera (e.g. Planolites, "
                    "Palaeophycus, Thalassinoides, Ophiomorpha, Skolithos, Arenicolites, Diplocraterion, "
                    "Teichichnus, Asterosoma, Rhizocorallium, Chondrites, Zoophycos, Phycosiphon), their size, "
                    "orientation and relative abundance, and the ichnofacies or ichnofabric they suggest. "
                    "Give a confidence for each identification rather than leaving it out; add a resolution "
                    "caveat only where it really limits the call. State 'no burrows visible' if none")
    ichnogenera: List[Ichnogenus] = Field(
        description="Every ichnogenus named in the ichnology bullets, once each, with its confidence. "
                    "Use the genus name only (e.g. 'Planolites'). Empty list [] if no burrows are visible "
                    "or none can be named")
    summary: str = Field(description="One or two sentence summary of facies and setting")
    depositional_environment: List[str] = Field(
        description="Bullets: hydrodynamic regime, colonization style, environment interpretation")
    diagenesis: List[str] = Field(
        description="Bullets: visible diagenetic features and porosity, e.g. dolomitization, cements, "
                    "vuggy / moldic / fracture porosity, stylolites, dissolution or collapse, replacement, "
                    "chert, nodules or concretions. Empty list [] if nothing notable is visible")
    candidate_surfaces: List[CandidateSurface]
    top_edge_state: str = Field(description="What the rock looks like at the top edge (0%) of the TARGET tile")
    bottom_edge_state: str = Field(description="What the rock looks like at the bottom edge (100%) of the TARGET tile")


# Added for carbonate / evaporite cores (2026-12-13). Older records and batch answers
# lack them, so every reader treats a missing key as an empty list.
NEWER_LIST_FIELDS = ("biota", "diagenesis")
# Added 2026-12-16: process code (Ainsworth et al. 2011 scheme). Missing in older records / batch answers = "".
NEWER_TEXT_FIELDS = ("ainsworth_code",)
# Added 2026-12-17: sand %, biofacies state and the structured ichnogenera list.
# Missing in older records / batch answers -> these defaults.
NEWER_DEFAULTS = {"sand_percent": None, "biofacies": "n/a", "ichnogenera": [],
                  "dominant_lithology": "n/a", "sedimentary_structures": [],     # last two: 2026-12-17b
                  "grain_size": "n/a", "grain_size_finest": "n/a", "grain_size_coarsest": "n/a"}  # 2026-12-21
# Written into every saved record, with a fingerprint of Background.txt, so you can tell later
# which instructions produced which tiles. Change it whenever the schema changes.
SCHEMA_VERSION = "2026-12-21"            # grain size and range
STRUCTURES_FILE_NAME = "SedStructures.txt"     # in the project folder, next to Background.txt
CONFIDENCES = ("Confident", "Likely", "Possible", "Unsure")
ICHNOGENERA_FILE_NAME = "Ichnogenera.txt"       # in the project folder, next to Background.txt
# Logging direction (2026-12-17): True = from the base of the core upward, in depositional order, so the
# continuity anchor sent with each tile is the tile directly BELOW it. False = top down (the old way).
LOG_UPWARD = True


def ichnogenus_line(g):
    """{'name': 'Planolites', 'confidence': 'Likely'} -> 'Planolites [Likely]' (how records keep them)."""
    return g if isinstance(g, str) else f"{g['name']} [{g['confidence']}]"


def parse_ichnogenus(line):
    """'Planolites [Likely]' -> ('Planolites', 'Likely'). A missing or odd confidence -> ''."""
    m = re.match(r'^\s*(.*?)\s*(?:\[\s*([A-Za-z]+)\s*\])?\s*$', line)
    name = re.sub(r'^(cf\.?|aff\.?|\?)\s*', '', m.group(1), flags=re.IGNORECASE).strip(" ?.,;")
    conf = (m.group(2) or "").capitalize()
    return (name[:1].upper() + name[1:]) if name else "", (conf if conf in CONFIDENCES else "")


NOT_GENERA = {"confident", "likely", "possible", "unsure", "bioturbation", "burrows", "burrow", "trace",
              "traces", "ichnofacies", "ichnofabric", "none", "indeterminate", "rare", "common", "abundant",
              "moderate", "sparse", "the", "and"}
_CONF = r'(?:\s*\(\s*[A-Za-z]{1,4}\s*\))?(?:\s*\[\s*(Confident|Likely|Possible|Unsure)\s*\])?'


def find_ichnogenera(text, known=()):
    """Ichnogenera named in free text (the Ichnology bullets) -> [(name, confidence or '')].
    Finds the known names (the project's list) wherever they appear, and new names written
    the Background way: a capitalised word followed by a code and/or a confidence,
    e.g. 'Teichichnus (Te) [Likely]'."""
    found = {}
    for name in known:
        for m in re.finditer(r'\b' + re.escape(name) + r'\b' + _CONF, text, flags=re.IGNORECASE):
            if _negated(text, m.start()):
                continue
            conf = (m.group(1) or "").capitalize()
            if conf or name.lower() not in found:
                found[name.lower()] = (name, conf or found.get(name.lower(), ("", ""))[1])
    for m in re.finditer(r'\b([A-Z][a-z]{3,})(\s*\(\s*[A-Z][a-z]?\s*\))?(?:\s*\[\s*(Confident|Likely|Possible|Unsure)\s*\])?',
                         text):
        name, code, conf = m.group(1), m.group(2), m.group(3)
        if _negated(text, m.start()):
            continue
        if (code or conf) and name.lower() not in NOT_GENERA and name.lower() not in found:
            found[name.lower()] = (name, conf or "")
    return list(found.values())


def complete_ichnogenera(lines, text, known=()):
    """The saved ichnogenera list plus any genus named in the text but missing from it
    (confidence as written, else Unsure). Only adds: nothing is removed."""
    out = list(lines or [])
    have = {parse_ichnogenus(ichnogenus_line(l))[0].lower() for l in out}
    for name, conf in find_ichnogenera(text, known):
        if name.lower() not in have:
            have.add(name.lower())
            out.append(f"{name} [{conf or 'Unsure'}]")
    return out


def ichnogenera_path(project_dir):
    return os.path.join(project_dir, ICHNOGENERA_FILE_NAME)


def read_ichnogenera(project_dir):
    """Names in the project's Ichnogenera.txt (one per line; '#' lines are comments)."""
    try:
        with open(ichnogenera_path(project_dir), encoding="utf-8") as fh:
            return [l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#")]
    except OSError:
        return []


def add_ichnogenera(project_dir, lines):
    """Add any new names (from a saved record's ichnogenera) to Ichnogenera.txt.
    Returns True if the list grew. Names differing only in case count as the same."""
    known = read_ichnogenera(project_dir)
    seen = {n.lower() for n in known}
    new = []
    for line in lines or []:
        name = parse_ichnogenus(ichnogenus_line(line))[0]
        if name and name.lower() not in seen and name.lower() not in ("none", "indeterminate", "n/a"):
            seen.add(name.lower())
            new.append(name)
    if not new:
        return False
    with open(ichnogenera_path(project_dir), "w", encoding="utf-8") as fh:
        fh.write("# Ichnogenera recorded in this project (added automatically each time a tile is saved).\n"
                 "# Gemini is shown this list with Background.txt. Edit or delete names freely.\n")
        fh.write("\n".join(sorted(known + new, key=str.lower)) + "\n")
    return True


NEGATION = re.compile(r'\b(no|not|without|lacks?|lacking|absent|absence of)\b[^.;,]{0,25}$', re.I)


def _negated(text, start):
    """Is the name at text[start:] preceded by 'no', 'not', 'without', 'absent' ... in its phrase?"""
    return bool(NEGATION.search(text[max(0, start - 40):start]))


def _read_list(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return [l.strip() for l in fh if l.strip() and not l.lstrip().startswith("#")]
    except OSError:
        return []


def _write_list(path, names, what):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"# {what} recorded in this project (added automatically each time a tile is saved).\n"
                 "# Gemini is shown this list with Background.txt. Edit or delete names freely.\n")
        fh.write("\n".join(sorted(names, key=str.lower)) + "\n")


def parse_structure(line):
    """'Trough cross-bedding [Likely]' -> ('trough cross-bedding', 'Likely')."""
    m = re.match(r'^\s*(.*?)\s*(?:\[\s*([A-Za-z]+)\s*\])?\s*$', line)
    name = re.sub(r'\s+', ' ', m.group(1)).strip(" ?.,;").lower()
    conf = (m.group(2) or "").capitalize()
    return name, (conf if conf in CONFIDENCES else "")


def structures_path(project_dir):
    return os.path.join(project_dir, STRUCTURES_FILE_NAME)


def read_structures(project_dir):
    return _read_list(structures_path(project_dir))


def add_structures(project_dir, lines):
    """Add new structure names from a saved record to SedStructures.txt. True if the list grew."""
    known = read_structures(project_dir)
    seen = {n.lower() for n in known}
    new = []
    for line in lines or []:
        name = parse_structure(ichnogenus_line(line))[0]
        if name and name not in seen and name not in ("none", "n/a"):
            seen.add(name)
            new.append(name)
    if new:
        _write_list(structures_path(project_dir), known + new, "Sedimentary structures")
    return bool(new)


def complete_structures(lines, text, known=()):
    """The saved structures list plus any known structure (the project's list and the suggested
    names) named in the lithology text but missing from it. Only adds; 'no cross-bedding' is ignored."""
    out = list(lines or [])
    have = {parse_structure(ichnogenus_line(l))[0] for l in out}
    work = text                       # matched names are blanked, so 'mud drapes' is not found
    for name in sorted(set(n.lower() for n in known) | set(STRUCTURE_TERMS), key=len, reverse=True):
        pat = r'\b' + re.escape(name).replace(r'\ ', r'[\s-]+').replace(r'\-', r'[\s-]?') + r's?\b' + \
            r'(?:\s*\(\s*[A-Za-z]{1,4}\s*\))?(?:\s*\[\s*(Confident|Likely|Possible|Unsure)\s*\])?'
        for m in list(re.finditer(pat, work, flags=re.IGNORECASE)):   # inside 'double mud drapes'
            if _negated(work, m.start()):
                continue
            if name not in have:
                have.add(name)
                out.append(f"{name} [{(m.group(1) or 'Unsure').capitalize()}]")
            work = work[:m.start()] + " " * (m.end() - m.start()) + work[m.end():]
    return out


def background_fingerprint(tiles_dir):
    """Short fingerprint of the project's Background.txt (changes whenever the file is edited)."""
    path = os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), BACKGROUND_FILE_NAME)
    try:
        with open(path, "rb") as fh:
            return hashlib.sha1(fh.read().replace(b"\r\n", b"\n")).hexdigest()[:10]
    except OSError:
        return ""


def record_stamp(tiles_dir):
    """What produced a record: schema version, Background.txt fingerprint, thinking and temperature."""
    return {'schema_version': SCHEMA_VERSION, 'background_id': background_fingerprint(tiles_dir),
            'thinking_level': THINKING_LEVEL, 'temperature': TEMPERATURE,
            'log_direction': 'upward' if LOG_UPWARD else 'downward'}


SURFACE_LINE = re.compile(r'^\s*(?P<type>.*?)\s*(?:@\s*(?P<depth>-?\d+(?:\.\d+)?)\s*[A-Za-z]*)?\s*'
                          r'(?:\[\s*(?P<conf>Low|Med|High)\s*\])?\s*(?:-\s*(?P<note>.*))?$', re.I)


def parse_surface(line):
    """A saved candidate-surface line, e.g. 'erosional contact @ 12.30 ft [High] - sharp base',
    -> {'type', 'depth' (float or None), 'confidence' ('' if none), 'note'}. Works on old records
    too; a line in another form comes back whole as the type."""
    if not isinstance(line, str):
        return {'type': line.get('surface_type', ''), 'depth': line.get('depth'),
                'confidence': line.get('confidence', ''), 'note': line.get('note', '')}
    m = SURFACE_LINE.match(line)
    if not m or not m.group('type'):
        return {'type': line.strip(), 'depth': None, 'confidence': '', 'note': ''}
    return {'type': m.group('type').strip(), 'depth': float(m.group('depth')) if m.group('depth') else None,
            'confidence': (m.group('conf') or '').capitalize(), 'note': (m.group('note') or '').strip()}


def make_client(paid=None):
    """Create the Gemini client using the key in .env (the key is never printed).
    paid=True: use GEMINI_PAID_API_KEY if .env has one, else GEMINI_API_KEY. paid=False: the free key.
    paid=None (default): follow the API-key setting (starts_paid())."""
    if paid is None:
        paid = starts_paid()
    load_dotenv(ENV_FILE)
    if paid and os.environ.get(PAID_KEY_NAME):
        return genai.Client(api_key=os.environ[PAID_KEY_NAME])
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError(f"GEMINI_API_KEY not found in {os.path.normpath(ENV_FILE)}")
    return genai.Client()


def has_paid_key():
    """True if .env has a GEMINI_PAID_API_KEY (its value is never shown)."""
    load_dotenv(ENV_FILE)
    return bool(os.environ.get(PAID_KEY_NAME))


def starts_paid():
    """True if the API-key setting is 'paid all the time' and .env has a paid key."""
    return KEY_MODE == "paid" and has_paid_key()


def auto_paid_on_quota():
    """True if the setting says: switch to the paid key by itself when the free daily quota runs out."""
    return KEY_MODE == "free_then_paid" and has_paid_key()


def load_background(tiles_dir):
    """Read Background.txt from the project folder (parent of the tiles folder), plus the
    project's growing list of ichnogenera (Ichnogenera.txt) so names stay consistent."""
    project = os.path.dirname(os.path.normpath(tiles_dir))
    with open(os.path.join(project, BACKGROUND_FILE_NAME), encoding="utf-8") as fh:
        text = fh.read()
    names = read_ichnogenera(project)
    if names:
        text = (text.rstrip() + "\n\nICHNOGENERA ALREADY RECORDED IN THIS CORE (use these names where they "
                "fit; add a new name only when none of them fits): " + ", ".join(names) + "\n")
    names = read_structures(project)
    if names:
        text = (text.rstrip() + "\n\nSEDIMENTARY STRUCTURES ALREADY RECORDED IN THIS CORE (use these names "
                "where they fit): " + ", ".join(names) + "\n")
    return text


def build_prompt(rows, i, prior=None, redo_comments=""):
    """Text part of the request: tile metadata, prior-tile anchor, redo comments."""
    t = rows[i]
    above, below, above_reason, below_reason = composite.neighbours(rows, i)
    u = core_ui.depth_unit()
    fmt = lambda r, reason: (f"{r['top']:.2f}-{r['bot']:.2f} {u}" if r
                             else f"NO TILE ({reason.replace('|', ' ')})")
    parts = [
        "CURRENT TILE METADATA:",
        f"- Core / box: {t['strip_name']}   tile {t['tile_index']}",
        f"- TARGET (log this): {t['top']:.2f}-{t['bot']:.2f} {u}",
        f"- ABOVE (context):   {fmt(above, above_reason)}",
        f"- BELOW (context):   {fmt(below, below_reason)}",
    ]
    if prior:
        if LOG_UPWARD:
            where = ("the tile directly BELOW, already logged: the core is logged from the base upward, "
                     "in depositional order")
            edge = f"- Top edge state (meets the base of this TARGET tile): {prior.get('top_edge_state', '')}"
        else:
            where = "the tile directly ABOVE, already logged: the core is logged from the top down"
            edge = f"- Bottom edge state (meets the top of this TARGET tile): {prior.get('bottom_edge_state', '')}"
        parts += ["", f"PRIOR TILE OUTPUT (continuity anchor - {where}):",
                  f"- Summary: {prior.get('summary', '')}",
                  f"- Dominant lithology: {prior.get('dominant_lithology', '')}",
                  f"- Grain size: {prior.get('grain_size') or 'n/a'} (range {prior.get('grain_size_finest') or 'n/a'}"
                  f" to {prior.get('grain_size_coarsest') or 'n/a'}; a \"?\" means not yet checked by the reviewer)",
                  f"- Process code: {prior.get('ainsworth_code', '')}",
                  f"- Bioturbation: {prior.get('bioturbation_index', '')}",
                  f"- Biofacies: {prior.get('biofacies', '')}",
                  f"- Sand %: {prior.get('sand_percent', '')}",
                  edge]
    if redo_comments.strip():
        parts += ["", "REVIEWER COMMENTS ON THE PREVIOUS ATTEMPT FOR THIS TILE "
                      "(take these into account; they override your earlier reading):",
                  redo_comments.strip()]
    parts += ["", "Log the TARGET tile now. Return only the JSON described by the schema."]
    return "\n".join(parts)


# --- Quota (429 RESOURCE_EXHAUSTED) handling ---
class QuotaExhausted(Exception):
    """Raised when Gemini refuses a call because a free-tier quota is used up.
    daily=True  -> the per-day allowance is gone; waiting minutes will not help.
    daily=False -> per-minute limit still hit after all retries."""
    def __init__(self, model, daily, quota_id=""):
        self.model, self.daily, self.quota_id = model, daily, quota_id
        kind = "daily" if daily else "per-minute"
        super().__init__(f"{kind} free-tier quota exhausted for {model} ({quota_id or 'no quota id'})")


def read_quota_error(e):
    """If e is a 429 quota error, return (daily, retry_seconds, quota_id); otherwise None.
    Google puts the quota name (e.g. '...PerDay...') and a suggested wait ('37s') in the error details."""
    code = getattr(e, "code", None)
    if code != 429 and "RESOURCE_EXHAUSTED" not in str(e):
        return None
    details = getattr(e, "details", None) or {}
    items = details.get("error", {}).get("details", []) if isinstance(details, dict) else []
    daily, retry_seconds, quota_ids = False, None, []
    for item in items:
        kind = item.get("@type", "")
        if kind.endswith("QuotaFailure"):
            for v in item.get("violations", []):
                quota_ids.append(v.get("quotaId", ""))
        elif kind.endswith("RetryInfo"):
            try:
                retry_seconds = float(str(item.get("retryDelay", "")).rstrip("s"))
            except ValueError:
                pass
    daily = any("perday" in q.lower() for q in quota_ids)
    return daily, retry_seconds, ", ".join(quota_ids)


def thinking_config(level=None):
    """ThinkingConfig for the chosen level, or None for the model's default."""
    level = level or THINKING_LEVEL
    if level == "default":
        return None
    try:
        return types.ThinkingConfig(thinking_level=level)
    except Exception as e:          # older google-genai without thinking_level: say so, use the default
        print(f"  Thinking level '{level}' not supported by this google-genai version "
              f"(pip install -U google-genai) - using the model's default. ({e})")
        return None


def make_config(background):
    """Generation settings shared by single calls and batch requests."""
    return types.GenerateContentConfig(
        system_instruction=background,
        temperature=TEMPERATURE,
        response_mime_type="application/json",
        response_schema=TileInterpretation,
        media_resolution=MEDIA_RESOLUTION,
        thinking_config=thinking_config(),
    )


def tile_images(rows, i, tiles_dir):
    """(composite image, composite JPEG bytes, TARGET tile JPEG bytes or None)."""
    comp = composite.build_composite(rows, i, tiles_dir)
    ok, comp_jpg = cv2.imencode(".jpg", comp, [cv2.IMWRITE_JPEG_QUALITY, 92])
    tile_bytes = None
    if SEND_TARGET_TILE_SEPARATELY:
        with open(os.path.join(tiles_dir, rows[i]['tile_file']), "rb") as fh:
            tile_bytes = fh.read()
    return comp, comp_jpg.tobytes(), tile_bytes


def make_contents(comp_part, tile_part, prompt):
    """The parts of one request, in order. tile_part may be None."""
    # Image 1: ABOVE/TARGET/BELOW composite (context and contacts)
    contents = ["IMAGE 1 - context composite (ABOVE / TARGET / BELOW):", comp_part]
    # Image 2: the TARGET tile alone, original pixels (fine detail: burrows, laminae)
    if tile_part is not None:
        contents += ["IMAGE 2 - TARGET tile alone at full resolution (same interval as the "
                     "yellow-framed tile in IMAGE 1; use it for fine detail):", tile_part]
    contents.append(prompt)
    return contents


def interpret_tile(client, rows, i, tiles_dir, background, prior=None, redo_comments="",
                   model=None, on_wait=None):
    """Interpret rows[i]. Returns (result_dict, composite_image, prompt_text).
    model   - model name to use (default MODEL_NAME)
    on_wait - optional function(seconds_left) called once a second while waiting out a rate limit
    Raises QuotaExhausted when a free-tier quota stops the call."""
    model = model or MODEL_NAME
    comp, comp_bytes, tile_bytes = tile_images(rows, i, tiles_dir)
    prompt = build_prompt(rows, i, prior, redo_comments)
    config = make_config(background)
    jpg = lambda b: types.Part.from_bytes(data=b, mime_type="image/jpeg")
    contents = make_contents(jpg(comp_bytes), jpg(tile_bytes) if tile_bytes else None, prompt)

    response = call_with_retries(client, model, contents, config, on_wait)
    result = response.parsed.model_dump() if response.parsed else json.loads(response.text)
    mark_grain_sizes(result)
    result['_model'] = model
    result['_tile_file'] = rows[i]['tile_file']
    return result, comp, prompt


def call_with_retries(client, model, contents, config, on_wait=None):
    """generate_content with free-tier handling: waits out per-minute limits
    (RETRIES_ON_RATE_LIMIT times), raises QuotaExhausted when a quota stops the call."""
    for attempt in range(RETRIES_ON_RATE_LIMIT + 1):
        try:
            response = client.models.generate_content(model=model, contents=contents, config=config)
            core_ui.record_usage(model, response)
            return response
        except errors.APIError as e:
            quota = read_quota_error(e)
            if quota is None:
                raise                                     # not a quota problem - pass it on
            daily, retry_seconds, quota_id = quota
            if daily:
                raise QuotaExhausted(model, True, quota_id)   # waiting will not help today
            if attempt == RETRIES_ON_RATE_LIMIT:
                raise QuotaExhausted(model, False, quota_id)
            wait = int(retry_seconds + 2) if retry_seconds is not None else RETRY_WAIT_SECONDS
            print(f"  Rate limited ({quota_id or '429'}) - waiting {wait}s, retry {attempt + 1}/"
                  f"{RETRIES_ON_RATE_LIMIT}")
            for left in range(wait, 0, -1):               # count down one second at a time
                if on_wait:
                    on_wait(left)
                time.sleep(1)
            if on_wait:
                on_wait(0)                                # countdown over - retrying now


# --- Batch mode: many tiles in one job, about half price, results within 24 hours ---
# Needs a billing-enabled (paid) key. The images are uploaded with the Files API
# (kept by Google for 48 h), the requests go into one or more batch jobs, and the
# jobs are listed in <project>/gemini_batch_jobs.json until their results are collected.
# Each request is independent: a tile gets the PRIOR TILE anchor only if the tile
# logged before it (below it when LOG_UPWARD) already had a saved record when the batch was submitted.
BATCH_JOBS_FILE = "gemini_batch_jobs.json"
BATCH_FINISHED = {"JOB_STATE_SUCCEEDED", "JOB_STATE_PARTIALLY_SUCCEEDED", "JOB_STATE_FAILED",
                  "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
BATCH_STATE_TEXT = {
    "JOB_STATE_PENDING": "waiting in Google's queue", "JOB_STATE_QUEUED": "waiting in Google's queue",
    "JOB_STATE_RUNNING": "running", "JOB_STATE_SUCCEEDED": "finished",
    "JOB_STATE_PARTIALLY_SUCCEEDED": "finished (some tiles failed)", "JOB_STATE_FAILED": "failed",
    "JOB_STATE_CANCELLING": "being cancelled", "JOB_STATE_CANCELLED": "cancelled",
    "JOB_STATE_EXPIRED": "expired (not finished within 48 hours)",
}


def batch_jobs_path(tiles_dir):
    return os.path.join(os.path.dirname(os.path.normpath(tiles_dir)), BATCH_JOBS_FILE)


def load_batch_jobs(tiles_dir):
    try:
        with open(batch_jobs_path(tiles_dir), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return []


def save_batch_jobs(tiles_dir, jobs):
    path = batch_jobs_path(tiles_dir)
    if not jobs:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(jobs, fh, indent=2)


def batch_submit(client, rows, indices, tiles_dir, background, priors, model=None, progress=None):
    """Upload the images of rows[indices] and submit them as batch job(s).
    priors   - {i: prior-tile 'final' dict or None}
    progress - optional function(done, total, text), called from this thread
    Returns the new job entries (already added to gemini_batch_jobs.json)."""
    import io
    from concurrent.futures import ThreadPoolExecutor
    model = model or MODEL_NAME
    config = make_config(background)

    def upload(data, name):
        for attempt in range(3):
            try:
                return client.files.upload(file=io.BytesIO(data), config=types.UploadFileConfig(
                    mime_type="image/jpeg", display_name=name))
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5)

    def upload_tile(i):
        _, comp_bytes, tile_bytes = tile_images(rows, i, tiles_dir)
        base = os.path.splitext(rows[i]['tile_file'])[0]
        return (upload(comp_bytes, base + "_composite"),
                upload(tile_bytes, base + "_tile") if tile_bytes else None)

    files = {}
    with ThreadPoolExecutor(BATCH_UPLOAD_THREADS) as pool:
        for n, (i, f) in enumerate(zip(indices, pool.map(upload_tile, indices)), 1):
            files[i] = f
            if progress:
                progress(n, len(indices), f"Uploading images: tile {n} of {len(indices)}")

    def as_part(p):
        if isinstance(p, str):
            return types.Part.from_text(text=p)
        return p

    uri = lambda f: types.Part.from_uri(file_uri=f.uri, mime_type=f.mime_type or "image/jpeg")
    jobs = load_batch_jobs(tiles_dir)
    new = []
    for c in range(0, len(indices), BATCH_MAX_TILES_PER_JOB):
        chunk = indices[c:c + BATCH_MAX_TILES_PER_JOB]
        if progress:
            progress(len(indices), len(indices), f"Submitting batch job ({len(chunk)} tiles) ...")
        requests = []
        for i in chunk:
            fc, ft = files[i]
            parts = make_contents(uri(fc), uri(ft) if ft else None, build_prompt(rows, i, priors.get(i)))
            requests.append(types.InlinedRequest(
                contents=[types.Content(role="user", parts=[as_part(p) for p in parts])],
                config=config, metadata={"tile_file": rows[i]['tile_file']}))
        first, last = rows[chunk[0]], rows[chunk[-1]]
        job = client.batches.create(model=model, src=requests, config=types.CreateBatchJobConfig(
            display_name=f"core tiles {first['top']:.2f}-{last['bot']:.2f}"))
        entry = {"name": job.name, "model": model,
                 "submitted": time.strftime("%Y-%m-%d %H:%M"),
                 "state": job.state.name if job.state else "JOB_STATE_PENDING",
                 "tiles": [rows[i]['tile_file'] for i in chunk],
                 "files": [f.name for i in chunk for f in files[i] if f is not None]}
        jobs.append(entry)
        save_batch_jobs(tiles_dir, jobs)      # saved at once: never lose track of a paid job
        new.append(entry)
    return new


def batch_state(client, entry):
    """Ask Google for the job's state; updates entry['state'] and returns the job."""
    job = client.batches.get(name=entry["name"])
    entry["state"] = job.state.name if job.state else entry.get("state", "")
    return job


def _parse_answer(text):
    data = json.loads(text)
    for key in NEWER_LIST_FIELDS:            # jobs submitted before these fields existed
        data.setdefault(key, [])
    for key in NEWER_TEXT_FIELDS:
        data.setdefault(key, "")
    for key, value in NEWER_DEFAULTS.items():
        data.setdefault(key, value)
    return mark_grain_sizes(TileInterpretation.model_validate(data).model_dump())


def batch_results(client, entry, job=None):
    """Answers of a finished job: list of (tile_file, result dict or None, error text).
    Token use is logged (as '<model> (batch)', priced at the batch discount)."""
    job = job or client.batches.get(name=entry["name"])
    tiles = entry.get("tiles", [])
    model = entry.get("model", MODEL_NAME)
    out = []

    def finish(tile, res):
        res['_model'] = model
        res['_tile_file'] = tile
        res['_batch'] = entry["name"]
        return res

    dest = job.dest
    if dest is not None and dest.inlined_responses:
        for k, r in enumerate(dest.inlined_responses):
            tile = (r.metadata or {}).get("tile_file") or (tiles[k] if k < len(tiles) else None)
            if r.error:
                out.append((tile, None, str(r.error)[:300]))
                continue
            try:
                core_ui.record_usage(model + core_ui.BATCH_SUFFIX, r.response)
                out.append((tile, finish(tile, _parse_answer(r.response.text)), ""))
            except Exception as e:
                out.append((tile, None, f"unreadable answer: {str(e)[:200]}"))
    elif dest is not None and dest.file_name:          # large jobs may answer in a results file
        from types import SimpleNamespace
        lines = client.files.download(file=dest.file_name).decode("utf-8").splitlines()
        for k, line in enumerate(l for l in lines if l.strip()):
            rec = json.loads(line)
            tile = (rec.get("metadata") or {}).get("tile_file") or rec.get("key") \
                or (tiles[k] if k < len(tiles) else None)
            resp = rec.get("response")
            if not resp:
                out.append((tile, None, str(rec.get("error", "no answer"))[:300]))
                continue
            try:
                u = resp.get("usageMetadata", {})
                core_ui.record_usage(model + core_ui.BATCH_SUFFIX, SimpleNamespace(usage_metadata=SimpleNamespace(
                    prompt_token_count=u.get("promptTokenCount"),
                    cached_content_token_count=u.get("cachedContentTokenCount"),
                    candidates_token_count=u.get("candidatesTokenCount"),
                    thoughts_token_count=u.get("thoughtsTokenCount"))))
                parts = resp["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                out.append((tile, finish(tile, _parse_answer(text)), ""))
            except Exception as e:
                out.append((tile, None, f"unreadable answer: {str(e)[:200]}"))
    return out


def batch_cleanup(client, entry):
    """Delete the job's uploaded images from Google (they would expire after 48 h anyway)."""
    for name in entry.get("files", []):
        try:
            client.files.delete(name=name)
        except Exception:
            pass


def batch_cancel(client, entry):
    client.batches.cancel(name=entry["name"])


def explain_batch_error(err):
    low = str(err).lower()
    if any(w in low for w in ("billing", "free tier", "paid", "permission")) or getattr(err, "code", None) in (403,):
        return ("Batch mode needs a billing-enabled (paid) Gemini key. Put it in the .env file as "
                f"{PAID_KEY_NAME}=... (the free key can stay as GEMINI_API_KEY for normal review).")
    return explain_error(err)


def explain_error(err):
    """A plain-English line for a failed Gemini call (the raw error is shown below it)."""
    text = str(err)
    code = getattr(err, "code", None)
    low = text.lower()
    if code == 503 or "unavailable" in low or "overloaded" in low:
        return "Gemini is overloaded (too busy) right now. This is on Google's side and usually clears within minutes."
    if code in (500, 502, 504) or "internal" in low or "deadline" in low:
        return "Gemini had an internal error or took too long. Trying again usually works."
    if "api key" in low or "api_key" in low or code == 401:
        return "The Gemini API key was refused. Check GEMINI_API_KEY in the .env file."
    if code == 403:
        return "Gemini refused access (403). The key may not be allowed to use this model."
    if code == 404:
        return f"Model not found (404). Check MODEL_NAME / FALLBACK_MODEL in 04-CoreTileInterpreter.py."
    if any(w in low for w in ("connect", "getaddrinfo", "network", "timed out", "ssl")):
        return "Could not reach Gemini. Check the internet connection."
    return "The Gemini call failed."


def is_fallback(model):
    return bool(model) and model == FALLBACK_MODEL and model != MODEL_NAME


# --- Model settings (opened from the Startup window) ---
def list_models(client):
    """(name, display name, description) of the models this key can use for generateContent."""
    out = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if actions and "generateContent" not in actions:
            continue
        name = (m.name or "").replace("models/", "")
        if "gemini" not in name.lower():
            continue
        out.append((name, getattr(m, "display_name", "") or "", (getattr(m, "description", "") or "").strip()))
    return sorted(out)


def test_model(client, model, thinking_level="default"):
    """One tiny call (with the chosen thinking level, to check the model accepts it). Returns (ok, message)."""
    try:
        tc = thinking_config(thinking_level)
        r = client.models.generate_content(model=model, contents="Reply with the single word OK.",
                                           config=types.GenerateContentConfig(thinking_config=tc) if tc else None)
        core_ui.record_usage(model, r)
        level = f" (thinking: {thinking_level})" if tc else ""
        return True, f"{model}{level} answered: {(r.text or '').strip()[:40]}"
    except Exception as e:
        q = read_quota_error(e) if isinstance(e, errors.APIError) else None
        if q:
            return False, f"{model}: free-tier quota used up ({'daily' if q[0] else 'per-minute'})."
        return False, f"{model}: {str(e)[:300]}"


def model_settings_dialog(parent):
    """Choose the main and fallback models and what happens when the daily quota runs out.
    Returns True if settings were saved."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    g = core_ui.gemini_settings()
    win = tk.Toplevel(parent)
    win.title("Gemini models")
    win.transient(parent)
    win.grab_set()
    main_v, fb_v, pol_v = tk.StringVar(value=g["model"]), tk.StringVar(value=g["fallback"]), \
        tk.StringVar(value=g["on_daily_quota"])
    think_v = tk.StringVar(value=g["thinking_level"])
    temp_v = tk.StringVar(value=f"{g['temperature']:g}")
    key_v = tk.StringVar(value=g["key_mode"])
    info = tk.StringVar(value="")
    saved = {"ok": False}

    tk.Label(win, text="Gemini models", font=("Arial", 14, "bold")).grid(row=0, column=0, columnspan=3,
                                                                          sticky="w", padx=12, pady=(10, 0))
    tk.Label(win, justify="left", fg="#444444", wraplength=620, text=(
        "Larger models (e.g. gemini-4-hydrogen) describe core much better than small 'flash-lite' "
        "models, but have smaller free daily allowances. The fallback is only used when the main "
        "model's daily allowance is used up. Every saved tile records the model that wrote it.")
             ).grid(row=1, column=0, columnspan=3, sticky="w", padx=12, pady=(0, 8))
    tk.Label(win, text="Main model").grid(row=2, column=0, sticky="w", padx=12)
    main_cb = ttk.Combobox(win, textvariable=main_v, width=40)
    main_cb.grid(row=2, column=1, sticky="w", pady=2)
    tk.Label(win, text="Fallback model").grid(row=3, column=0, sticky="w", padx=12)
    fb_cb = ttk.Combobox(win, textvariable=fb_v, width=40)
    fb_cb.grid(row=3, column=1, sticky="w", pady=2)
    tk.Label(win, text="(type any model name, or pick one from the list below)", fg="#666666"
             ).grid(row=2, column=2, rowspan=2, sticky="w", padx=8)

    row4 = tk.Frame(win)
    row4.grid(row=4, column=0, columnspan=3, sticky="we", padx=12, pady=8)
    pf = tk.LabelFrame(row4, text=" When the main model's daily free quota is used up ")
    pf.pack(side=tk.LEFT, fill=tk.Y)
    for key in ("ask", "switch", "stop"):
        tk.Radiobutton(pf, text=core_ui.QUOTA_POLICY_TEXT[key], variable=pol_v, value=key
                       ).pack(anchor="w", padx=6)
    tf = tk.LabelFrame(row4, text=" Thinking level ")
    tf.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0))
    ttk.Combobox(tf, textvariable=think_v, values=core_ui.THINKING_LEVELS, state="readonly", width=10
                 ).pack(anchor="w", padx=6, pady=(4, 2))
    tk.Label(tf, justify="left", fg="#666666", wraplength=330, text=(
        "How much Gemini reasons before answering. 'default' = the model's own setting. "
        "Higher = more careful, but more thinking tokens (cost) and slower. "
        "Use 'Test both models' after changing it.")).pack(anchor="w", padx=6, pady=(0, 4))
    tpf = tk.LabelFrame(row4, text=" Temperature ")
    tpf.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 0))
    tk.Spinbox(tpf, textvariable=temp_v, from_=core_ui.TEMPERATURE_RANGE[0], to=core_ui.TEMPERATURE_RANGE[1],
               increment=0.1, width=6, format="%.1f").pack(anchor="w", padx=6, pady=(4, 2))
    tk.Label(tpf, justify="left", fg="#666666", wraplength=230, text=(
        "0 = most literal and repeatable. 0.3-0.5 (default 0.4) helps Gemini pick out burrows and "
        "other visual patterns; much higher wanders.")).pack(anchor="w", padx=6, pady=(0, 4))

    kf = tk.LabelFrame(win, text=" API key: free or paid ")
    kf.grid(row=5, column=0, columnspan=3, sticky="we", padx=12, pady=(0, 8))
    for key in ("free", "free_then_paid", "paid"):
        tk.Radiobutton(kf, text=core_ui.KEY_MODE_TEXT[key], variable=key_v, value=key).pack(anchor="w", padx=6)
    have_paid = has_paid_key()
    tk.Label(kf, justify="left", wraplength=640, fg="#444444" if have_paid else "#a00000", text=(
        "Free key: no cost, small limits - big requests such as Step 9 'Define facies' can be refused. "
        "Paid key: billed per token (see usage below), much larger limits. Tip: choose 'paid all the time' "
        "to get past a big step. Paid calls show a red 'PAID KEY' badge. Every restart of the program goes "
        "back to 'free key only'.\n"
        + ("Paid key found in the .env file." if have_paid else
           f"No paid key in the .env file: add {PAID_KEY_NAME}=... there, or the free key is always used."))
             ).pack(anchor="w", padx=6, pady=(2, 4))

    lf = tk.LabelFrame(win, text=" Models available to your API key ")
    lf.grid(row=6, column=0, columnspan=3, sticky="nsew", padx=12)
    lb = tk.Listbox(lf, width=95, height=3, font=("Consolas", 9))
    sb = tk.Scrollbar(lf, command=lb.yview)
    lb.config(yscrollcommand=sb.set)
    lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    sb.pack(side=tk.RIGHT, fill=tk.Y)
    desc = tk.Label(win, textvariable=info, justify="left", wraplength=640, fg="#333333", anchor="w")
    desc.grid(row=7, column=0, columnspan=3, sticky="we", padx=12, pady=4)
    models = []

    def fill_list():
        win.config(cursor="watch"); win.update()
        try:
            models[:] = list_models(make_client())
        except Exception as e:
            info.set(f"Could not list models: {str(e)[:300]}")
            return
        finally:
            win.config(cursor="")
        lb.delete(0, tk.END)
        for name, disp, _ in models:
            lb.insert(tk.END, f"{name:<44} {disp}")
        names = [m[0] for m in models]
        main_cb["values"] = names
        fb_cb["values"] = names
        info.set(f"{len(models)} models. Click one to see its description.")

    def on_select(*_):
        if lb.curselection():
            name, disp, d = models[lb.curselection()[0]]
            info.set(f"{name}: {d[:400] or '(no description)'}")

    def use(var):
        if lb.curselection():
            var.set(models[lb.curselection()[0]][0])

    def test():
        win.config(cursor="watch"); win.update()
        try:
            client = make_client()
            msgs = [test_model(client, m, think_v.get())[1] for m in (main_v.get().strip(), fb_v.get().strip()) if m]
            info.set("\n".join(msgs))
        except Exception as e:
            info.set(str(e)[:300])
        finally:
            win.config(cursor="")

    def save():
        if not main_v.get().strip():
            messagebox.showwarning("Gemini models", "Enter a main model.", parent=win)
            return
        lo, hi = core_ui.TEMPERATURE_RANGE
        try:
            temp = float(temp_v.get())
            if not lo <= temp <= hi:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Gemini models", f"Temperature must be a number from {lo:g} to {hi:g}.",
                                   parent=win)
            return
        core_ui.save_gemini_settings({"model": main_v.get().strip(), "fallback": fb_v.get().strip(),
                                      "on_daily_quota": pol_v.get(), "thinking_level": think_v.get(),
                                      "temperature": temp, "key_mode": key_v.get()})
        saved["ok"] = True
        win.destroy()

    lb.bind("<<ListboxSelect>>", on_select)

    # --- token usage and estimated cost ---
    uf = tk.LabelFrame(win, text=" Gemini usage (all projects) and estimated paid-tier cost ")
    uf.grid(row=8, column=0, columnspan=3, sticky="we", padx=12, pady=(4, 0))
    cols = ("period", "model", "calls", "input", "output", "cost")
    heads = ("Period", "Model", "Calls", "Input tokens", "Output + thinking", "Est. cost (US$)")
    tv = ttk.Treeview(uf, columns=cols, show="headings", height=4)
    for c, h, w in zip(cols, heads, (90, 230, 60, 110, 120, 110)):
        tv.heading(c, text=h)
        tv.column(c, width=w, anchor="w" if c in ("period", "model") else "e")
    tv.pack(fill=tk.X, padx=6, pady=(4, 2))

    def fill_usage():
        tv.delete(*tv.get_children())
        for label, since in core_ui.usage_periods():
            s = core_ui.usage_summary(since)
            if not s:
                tv.insert("", tk.END, values=(label, "(no calls)", "", "", "", ""))
            for k, (m, v) in enumerate(sorted(s.items())):
                cost = "?  (no price set)" if v["cost"] is None else core_ui.fmt_cost(v["cost"])
                tv.insert("", tk.END, values=(label if k == 0 else "", m, v["calls"],
                                              core_ui.fmt_tokens(v["input"]),
                                              core_ui.fmt_tokens(v["output"]), cost))

    pr = tk.Frame(uf)
    pr.pack(fill=tk.X, padx=6, pady=2)
    pm_v = tk.StringVar(value=main_v.get())
    pin_v, pca_v, pout_v = tk.StringVar(), tk.StringVar(), tk.StringVar()
    tk.Label(pr, text="Price per 1M tokens for").pack(side=tk.LEFT)
    pm_cb = ttk.Combobox(pr, textvariable=pm_v, width=28)
    pm_cb.pack(side=tk.LEFT, padx=4)
    for lab, var in (("input $", pin_v), ("cached $", pca_v), ("output $", pout_v)):
        tk.Label(pr, text=lab).pack(side=tk.LEFT, padx=(6, 0))
        tk.Entry(pr, textvariable=var, width=7).pack(side=tk.LEFT)

    def show_price(*_):
        p = core_ui.model_prices().get(pm_v.get().strip(), {})
        for var, key in ((pin_v, "input"), (pca_v, "cached"), (pout_v, "output")):
            var.set(f"{p[key]:g}" if key in p else "")

    def set_price():
        m = pm_v.get().strip()
        if not m:
            return
        try:
            vals = {k: float(v.get() or 0) for k, v in (("input", pin_v), ("cached", pca_v), ("output", pout_v))}
        except ValueError:
            messagebox.showwarning("Prices", "Prices must be numbers (US$ per 1 million tokens).", parent=win)
            return
        prices = core_ui.load_settings().get("gemini", {}).get("prices", {})
        prices[m] = vals
        core_ui.save_gemini_settings({"prices": prices})
        fill_usage()
        info.set(f"Price saved for {m}.")

    def price_models():
        seen = set()
        for _, since in core_ui.usage_periods()[-1:]:
            seen |= {m for m in core_ui.usage_summary(since) if not m.endswith(core_ui.BATCH_SUFFIX)}
        return sorted(seen | set(core_ui.model_prices()) | {main_v.get().strip(), fb_v.get().strip()} - {""})

    pm_cb.configure(postcommand=lambda: pm_cb.configure(values=price_models()))
    pm_cb.bind("<<ComboboxSelected>>", show_price)
    pm_v.trace_add("write", show_price)
    tk.Button(pr, text="Set price", command=set_price).pack(side=tk.LEFT, padx=6)
    tk.Button(pr, text="Open usage log", command=lambda: os.startfile(core_ui.USAGE_FILE)
              if os.path.exists(core_ui.USAGE_FILE) else info.set("No Gemini calls logged yet.")
              ).pack(side=tk.LEFT)
    tk.Label(uf, justify="left", fg="#666666", wraplength=640, text=(
        "Costs are estimates at the paid-tier prices above: calls made on the free tier cost nothing. "
        "Check current prices at ai.google.dev/pricing (very long prompts can cost more per token)."
        )).pack(anchor="w", padx=6, pady=(0, 4))
    show_price()
    fill_usage()

    bf = tk.Frame(win)
    bf.grid(row=9, column=0, columnspan=3, pady=10)
    for text, cmd in (("List available models", fill_list), ("Use as main", lambda: use(main_v)),
                      ("Use as fallback", lambda: use(fb_v)), ("Test both models", test),
                      ("Save", save), ("Cancel", win.destroy)):
        tk.Button(bf, text=text, command=cmd, width=18 if text.startswith("List") else 14,
                  font=("Arial", 10, "bold") if text == "Save" else ("Arial", 10)).pack(side=tk.LEFT, padx=4)
    tk.Label(win, text="Changes apply to steps started after saving.", fg="#666666"
             ).grid(row=10, column=0, columnspan=3, pady=(0, 8))
    parent.wait_window(win)
    return saved["ok"]


SPLASH_TITLE = "Gemini interpretation (test tool)"
SPLASH_TEXT = """
This is a helper that Step 5 uses automatically; run it alone only to test a single Gemini call.

For one tile it sends Gemini:
- Background.txt from the project folder (the standing instructions: formation, setting, what to describe and what to avoid),
- the ABOVE / TARGET / BELOW context picture,
- the target tile again at full resolution, so fine detail is not lost,
- notes about the tile (depths, gaps) and, on a redo, your comments.

Gemini answers in a fixed form: lithology and structures, process code (F/W/T), bioturbation index, fossils and grains, ichnology, summary, depositional environment, diagenesis and porosity, candidate surfaces and the state of the top and bottom edges. Run alone, the raw answer opens in its own window, with the text that was sent to Gemini on a second tab. Nothing is saved to the project; the window has Copy and Save as buttons.

The Gemini key is read from the .env file (next to CoreScribe.exe, or in the folder above the scripts) and is never shown.
"""


def answer_text(result):
    """Gemini's answer as indented JSON, without the fields the program adds for itself (_model ...)."""
    return json.dumps({k: v for k, v in result.items() if not k.startswith("_")}, indent=2, ensure_ascii=False)


def show_answer_window(root, rows, i, tiles_dir):
    """Interpret one tile and show the raw answer and the prompt in a window (stand-alone runs).
    The call runs in a background thread, so the window stays alive. Returns when it is closed."""
    import queue
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    tile_file = rows[i]['tile_file']
    win = tk.Toplevel(root)
    win.title(f"Raw Gemini answer - {tile_file}")
    win.geometry("900x700")
    status = tk.Label(win, anchor="w", justify="left", font=("Arial", 11), wraplength=870)
    status.pack(fill=tk.X, padx=10, pady=(10, 4))
    bar = tk.Frame(win)
    bar.pack(side=tk.BOTTOM, pady=10)
    tabs = ttk.Notebook(win)
    tabs.pack(fill=tk.BOTH, expand=True, padx=10)
    boxes = []
    for name in ("Gemini's answer (raw)", "Text sent with the pictures"):
        frame = tk.Frame(tabs)
        tabs.add(frame, text=name)
        box = tk.Text(frame, wrap="word", font=("Consolas", 11), padx=6, pady=4, state="disabled")
        sb = tk.Scrollbar(frame, command=box.yview)
        box.config(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        boxes.append(box)

    def put(box, text):
        box.config(state="normal")
        box.delete("1.0", tk.END)
        box.insert("1.0", text)
        box.config(state="disabled")

    def shown():
        """Text of the open tab."""
        return boxes[tabs.index("current")].get("1.0", "end-1c")

    def copy():
        win.clipboard_clear()
        win.clipboard_append(shown())
        win.update()

    def save():
        kind = ("answer", "prompt")[tabs.index("current")]
        path = filedialog.asksaveasfilename(
            parent=win, title="Save the text of this tab", defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            initialfile=f"{os.path.splitext(tile_file)[0]}_{kind}.txt",
            initialdir=os.path.dirname(os.path.normpath(tiles_dir)))
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(shown() + "\n")
        except OSError as e:
            messagebox.showerror("Save as", str(e), parent=win)

    buttons = [tk.Button(bar, text="Copy", width=14, command=copy, state="disabled"),
               tk.Button(bar, text="Save as...", width=14, command=save, state="disabled"),
               tk.Button(bar, text="Close", width=14, command=win.destroy)]
    for b in buttons:
        b.pack(side=tk.LEFT, padx=6)
    win.bind("<Escape>", lambda e: win.destroy())

    answers, wait, t0 = queue.Queue(), {"left": 0}, time.time()

    def work():
        try:
            result, _, prompt = interpret_tile(make_client(), rows, i, tiles_dir, load_background(tiles_dir),
                                               on_wait=lambda left: wait.update(left=left))
            answers.put((result, prompt, None))
        except Exception as e:
            answers.put((None, None, e))

    def check():
        seconds = time.time() - t0
        try:
            result, prompt, err = answers.get_nowait()
        except queue.Empty:
            status.config(text=f"Gemini's per-minute limit was reached: trying again in {wait['left']} s ..."
                          if wait["left"] else f"Sending {tile_file} to {MODEL_NAME} ... {seconds:.0f} s")
            win.after(250, check)
            return
        if err is not None:
            if isinstance(err, QuotaExhausted):
                why = ("Gemini's daily free quota is used up. Try again tomorrow." if err.daily else
                       "Gemini's per-minute limit is still reached. Wait a few minutes and try again.")
            else:
                why = explain_error(err)
            status.config(text=f"No answer. {why}", fg="#b00000")
            put(boxes[0], f"{type(err).__name__}: {err}")
        else:
            status.config(text=f"{tile_file}: answered by {result['_model']} in {seconds:.0f} s. This is the form "
                               "Step 5 turns into its yellow and green panels. (The \"?\" after each grain size is "
                               "added by the program: not checked by a person yet.) Nothing is saved to the project.")
            put(boxes[0], answer_text(result))
            put(boxes[1], prompt)
        for b in buttons[:2]:
            b.config(state="normal")

    threading.Thread(target=work, daemon=True).start()
    check()
    win.lift()
    win.focus_force()
    root.wait_window(win)


def main():
    root = None
    if len(sys.argv) == 3:
        tiles_dir, tile_file = sys.argv[1], sys.argv[2]
    else:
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
        tile_path = filedialog.askopenfilename(title="Pick ONE tile to interpret", initialdir=tiles_dir,
                                               filetypes=[("Tiles", "*.jpg")])
        if not tile_path:
            return
        tile_file = os.path.basename(tile_path)

    rows = composite.load_manifest(tiles_dir)
    names = [r['tile_file'] for r in rows]
    if tile_file not in names:
        text = f"{tile_file} is not in tile_manifest.csv"
        if root:
            messagebox.showerror("Gemini interpretation", f"{text}.\n\nPick a tile from the tiles folder you chose.")
        else:
            print(text)
        return
    i = names.index(tile_file)
    if root:
        show_answer_window(root, rows, i, tiles_dir)
        root.destroy()
        return

    client = make_client()
    background = load_background(tiles_dir)
    print(f"Interpreting {tile_file} with {MODEL_NAME} ...")
    t0 = time.time()
    result, comp, prompt = interpret_tile(client, rows, i, tiles_dir, background)
    print(f"Done in {time.time() - t0:.1f}s\n\n--- PROMPT TEXT SENT ---\n{prompt}\n")
    print("--- RESULT ---")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
