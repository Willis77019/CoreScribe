# coding: utf-8
"""
=============================================================================
Core E-facies QC   (helper for Step 9, display 6 - not run on its own)
=============================================================================
Description:
    E-facies (electrofacies) are defined outside this program - in an AI
    chat, a statistics package, by log cut-offs - and imported as a CSV of
    depth, e-facies code and, optionally, probability and name (the
    "E-facies ..." button; see core_welllogs.EFaciesDialog). They are kept
    in <project>/WellLogs/e_facies.json together with the QC choices below.

    Every core tile gets the e-facies that covers most of it (core depths,
    or log depths through the current core-to-log shift). Tiles with no
    facies, an e-facies of NA, or a facies you leave out (rubble ...) are
    not counted. The window has three tabs:

    Cross-table    tiles of each e-facies in each core facies: counts, row %
                   (what the core is when the logs say this e-facies) or
                   column % (where each core facies goes); expected cells
                   are outlined.
    Scorecard      tick the core facies each e-facies should match (and the
                   facies to leave out, and a sand / heterolithic / mud
                   class for each e-facies). Per e-facies:
                     share of e-facies that is expected   (precision)
                     share of expected facies captured    (recall)
                     enrichment over background  (share expected / the share
                       of those facies in all counted tiles; 1 = no better)
                   Bed-edge test: off-target tiles, how many lie directly
                   next to a tile of an expected facies, against the same
                   share for the whole core - a much higher share points to
                   depth mismatch or log resolution at bed edges.
    Names & notes  a short name and a note (verdict, rule, what to check) for
                   each e-facies, and general notes; a table copied from the
                   chat can be pasted to fill them.
    Confidence     tiles in probability bands (High / Medium / Low, limits
                   adjustable) and, per band, how often the core is an
                   expected facies and how often the e-facies' lithology
                   class matches the tile's dominant lithology.

    Tables, a per-tile table and the charts can be saved. Display 7 (facies,
    BI & process logs) shows the e-facies as a column beside the facies,
    paler where the probability is low, with off-target tiles marked.
=============================================================================
"""

import os
import re
import csv
import numpy as np
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import core_welllogs as cw
import core_export

NA = cw.NA
LITH_CLASSES = ("sand", "heterolithic", "mud", "other")
NO_CLASS = "-"
CORE_LITH = {"sandstone": "sand", "muddy sandstone": "sand", "conglomerate": "sand",
             "heterolithic sand-mud": "heterolithic", "siltstone": "mud", "mudstone / shale": "mud"}
LEAVE_OUT_WORDS = re.compile(r"rubbl|indetermin|core[- ]damaged|no core|lost core", re.I)
DEFAULT_BANDS = (0.8, 0.6)               # High: 80 % or more, Medium: 60-80 %, Low: under 60 %
BAND_NAMES = ("High", "Medium", "Low", "No probability")
BAND_COLOURS = {"High": "#1a9641", "Medium": "#fdae61", "Low": "#d7191c", "No probability": "#bdbdbd"}
TOUCH = 0.005                            # tiles closer than this are neighbours
TEXT, MUTED, GRID = cw.TEXT, cw.MUTED, cw.GRID


def text_on(hex_colour):
    """Black or white text, whichever reads better on the colour."""
    try:
        r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, TypeError):
        return TEXT
    return TEXT if 0.299 * r + 0.587 * g + 0.114 * b > 140 else "white"


def core_lith_class(lith):
    return CORE_LITH.get(str(lith or "").strip().lower(), "other") if lith else NO_CLASS


def tile_e_facies(rows, ef, settings):
    """{tile_file: (code, probability or None)}: for each core tile the e-facies covering most of it
    ('n/a' when NA covers most, or none does). Log-depth e-facies go through the core-to-log shift."""
    iv = ef["intervals"]
    tops = np.array([r[0] for r in iv])
    bots = np.array([r[1] for r in iv])
    shift = cw.Shift(settings) if ef.get("depth_ref") == "log" else None
    out = {}
    for r in rows:
        if r["status"] != "core":
            continue
        a, b = r["depth_top"], r["depth_bottom"]
        if shift is not None:
            a, b = (float(v) for v in shift.to_log([a, b]))
        lo = max(0, int(np.searchsorted(bots, a, side="right")))
        hi = int(np.searchsorted(tops, b, side="left"))
        cover = {}
        for j in range(lo, hi):
            ov = min(b, bots[j]) - max(a, tops[j])
            if ov > 0:
                code = iv[j][2]
                c = cover.setdefault(code, [0.0, 0.0, 0.0])
                c[0] += ov
                if iv[j][3] is not None:
                    c[1] += ov * iv[j][3]
                    c[2] += ov
        if not cover:
            out[r["tile_file"]] = (NA, None)
            continue
        code = max(cover, key=lambda k: cover[k][0])
        c = cover[code]
        out[r["tile_file"]] = (code, c[1] / c[2] if c[2] else None)
    return out


def default_qc(ef, facies):
    """QC choices kept with the e-facies: expected facies, facies left out, lithology class, bands."""
    qc = dict(ef.get("qc") or {})
    qc.setdefault("expected", {})
    qc.setdefault("leave_out", [f["code"] for f in facies if LEAVE_OUT_WORDS.search(f.get("name", ""))])
    qc.setdefault("lith", {})
    qc.setdefault("bands", list(DEFAULT_BANDS))
    return qc


def band_of(p, bands):
    if p is None or (isinstance(p, float) and np.isnan(p)):
        return BAND_NAMES[3]
    return BAND_NAMES[0] if p >= bands[0] else (BAND_NAMES[1] if p >= bands[1] else BAND_NAMES[2])


class QCData:
    """Everything the tabs show, from the tile records, the facies scheme, the e-facies and the QC choices."""
    def __init__(self, project, rows, scheme, unit):
        self.project, self.unit = project, unit
        self.ef = cw.load_e_facies(project)
        sch = scheme if scheme and scheme.get("accepted") else {"facies": [], "assignments": {}}
        self.facies = sch["facies"]
        self.f_name = {f["code"]: f.get("name", "") for f in self.facies}
        self.f_colour = {f["code"]: f.get("colour") or "#999999" for f in self.facies}
        asg = sch.get("assignments", {})
        self.rows = sorted((r for r in rows if r["status"] == "core"), key=lambda r: r["depth_top"])
        self.qc = default_qc(self.ef, self.facies) if self.ef else None
        if not self.ef:
            return
        at = tile_e_facies(self.rows, self.ef, cw.load_settings(project))
        self.e_colour = self.ef.get("colours", {})
        self.e_name = self.ef.get("names", {})
        self.e_note = self.ef.get("notes", {})
        self.tiles = []
        for r in self.rows:
            code, p = at.get(r["tile_file"], (NA, None))
            fc = asg.get(r["tile_file"])
            self.tiles.append(dict(tile=r["tile_file"], top=r["depth_top"], bot=r["depth_bottom"],
                                   facies=fc if fc in self.f_name else None, ef=code, prob=p,
                                   lith=core_lith_class(r.get("dominant_lithology"))))
        for i, t in enumerate(self.tiles):           # neighbours: the tiles directly above and below
            t["nb"] = [j for j in (i - 1, i + 1) if 0 <= j < len(self.tiles)
                       and abs((self.tiles[j]["bot"] if j < i else t["bot"]) -
                               (t["top"] if j < i else self.tiles[j]["top"])) <= TOUCH]
        self.e_codes = sorted({t["ef"] for t in self.tiles if t["ef"] != NA}, key=cw.natural_key)
        self.compute()

    # ----- choices -----
    def expected(self, e):
        return set(self.qc["expected"].get(e, []))

    def save_qc(self):
        self.ef["qc"] = self.qc
        cw.save_e_facies(self.project, self.ef)

    # ----- numbers -----
    def compute(self):
        qc = self.qc
        out = set(qc["leave_out"])
        for t in self.tiles:
            t["used"] = bool(t["facies"]) and t["facies"] not in out and t["ef"] != NA
        used = [t for t in self.tiles if t["used"]]
        self.used = used
        self.n_dropped = {"no facies": sum(1 for t in self.tiles if not t["facies"]),
                          "left out": sum(1 for t in self.tiles if t["facies"] in out),
                          "e-facies NA": sum(1 for t in self.tiles if t["facies"] and t["facies"] not in out
                                             and t["ef"] == NA)}
        self.f_codes = [f["code"] for f in self.facies if f["code"] not in out
                        and any(t["facies"] == f["code"] for t in used)]
        self.e_codes_used = [e for e in self.e_codes if any(t["ef"] == e for t in used)]
        E, F = self.e_codes_used, self.f_codes
        self.counts = np.zeros((len(E), len(F)), int)
        ei, fi = {e: i for i, e in enumerate(E)}, {f: j for j, f in enumerate(F)}
        for t in used:
            self.counts[ei[t["ef"]], fi[t["facies"]]] += 1
        N = len(used)
        n_f = {f: int(self.counts[:, j].sum()) for f, j in fi.items()}
        # per tile: expected? next to an expected tile? lithology match? band
        for t in self.tiles:
            x = self.expected(t["ef"]) if t["ef"] != NA else set()
            t["exp"] = (t["facies"] in x) if (t["used"] and x) else None
            t["next"] = any(self.tiles[j]["facies"] in x for j in t["nb"]) if (t["used"] and x) else None
            ec = qc["lith"].get(t["ef"], NO_CLASS)
            t["lith_ef"] = ec
            t["lith_ok"] = (ec == t["lith"]) if (t["used"] and ec != NO_CLASS and t["lith"] != NO_CLASS) else None
            t["band"] = band_of(t["prob"], qc["bands"])
        # scorecard
        self.score = []
        for e in E:
            x = self.expected(e) & set(F)
            n_e = int(self.counts[ei[e]].sum())
            row = dict(ef=e, name=self.e_name.get(e, ""), expected=", ".join(f for f in F if f in x), tiles=n_e)
            if x:
                hits = sum(int(self.counts[ei[e], fi[f]]) for f in x)
                n_x = sum(n_f[f] for f in x)
                prec, rec = hits / n_e if n_e else np.nan, hits / n_x if n_x else np.nan
                bg = n_x / N if N else np.nan
                row.update(hits=hits, prec=prec, rec=rec, enrich=prec / bg if bg else np.nan)
                # bed-edge test
                off = [t for t in used if t["ef"] == e and t["facies"] not in x]
                near = sum(1 for t in off if any(self.tiles[j]["facies"] in x for j in t["nb"]))
                rest = [t for t in used if t["facies"] not in x]
                base = sum(1 for t in rest if any(self.tiles[j]["facies"] in x for j in t["nb"]))
                row.update(off=len(off), near=near, near_share=near / len(off) if off else np.nan,
                           base_share=base / len(rest) if rest else np.nan)
            self.score.append(row)
        checked = [t for t in used if t["exp"] is not None]
        self.overall = (sum(t["exp"] for t in checked) / len(checked), len(checked)) if checked else (np.nan, 0)
        # confidence bands
        self.bands = []
        for b in BAND_NAMES:
            ts = [t for t in used if t["band"] == b]
            if not ts and b == BAND_NAMES[3]:
                continue
            ce = [t for t in ts if t["exp"] is not None]
            cl = [t for t in ts if t["lith_ok"] is not None]
            self.bands.append(dict(band=b, tiles=len(ts),
                                   exp_n=len(ce), exp=sum(t["exp"] for t in ce) / len(ce) if ce else np.nan,
                                   lith_n=len(cl), lith=sum(t["lith_ok"] for t in cl) / len(cl) if cl else np.nan))

    def suggest_expected(self):
        """For each e-facies, the core facies that make up 15 % or more of it and are at least 1.5 times
        their background share (else its most enriched facies with 10 % or more)."""
        N = self.counts.sum()
        if not N:
            return
        bg = self.counts.sum(0) / N
        for i, e in enumerate(self.e_codes_used):
            n = self.counts[i].sum()
            if not n:
                continue
            share = self.counts[i] / n
            enr = np.where(bg > 0, share / np.where(bg > 0, bg, 1), 0)
            pick = [f for j, f in enumerate(self.f_codes) if share[j] >= 0.15 and enr[j] >= 1.5]
            if not pick:
                j = int(np.argmax(np.where(share >= 0.10, enr, -1)))
                pick = [self.f_codes[j]] if share[j] >= 0.10 and enr[j] > 1 else []
            self.qc["expected"][e] = pick

    def suggest_lith(self):
        """Each e-facies' lithology class: the commonest dominant-lithology class of its tiles."""
        for e in self.e_codes_used:
            cl = [t["lith"] for t in self.used if t["ef"] == e and t["lith"] != NO_CLASS]
            if cl:
                self.qc["lith"][e] = max(LITH_CLASSES, key=cl.count)


def fmt_pct(v):
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{100 * v:.0f}%"


def fmt_num(v, nd=1):
    return "" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:.{nd}f}"


class EFaciesQCWindow:
    """Step 9, display 6: cross-table, scorecard with bed-edge test, and agreement by confidence."""
    def __init__(self, app):
        import matplotlib
        matplotlib.use("TkAgg")
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        self.app = app
        self.Figure, self.Canvas = Figure, FigureCanvasTkAgg
        w = self.win = tk.Toplevel(app.root)
        w.title(f"E-facies QC - {os.path.basename(app.project)}")
        w.geometry(f"{min(1500, w.winfo_screenwidth() - 60)}x{w.winfo_screenheight() - 120}+30+20")
        top = tk.Frame(w)
        top.pack(fill=tk.X, padx=10, pady=(8, 2))
        tk.Button(top, text="Import / remove e-facies ...", command=self.import_dialog).pack(side=tk.LEFT)
        tk.Button(top, text="Save tables (CSV) ...", command=self.save_tables).pack(side=tk.LEFT, padx=(12, 2))
        tk.Button(top, text="Save tile table (CSV) ...", command=self.save_tiles).pack(side=tk.LEFT, padx=2)
        tk.Button(top, text="Save chart (PNG / PDF) ...", command=self.save_chart).pack(side=tk.LEFT, padx=2)
        tk.Button(top, text="Close", width=8, command=w.destroy).pack(side=tk.RIGHT)
        self.info = tk.Label(w, anchor="w", justify="left", fg=MUTED, wraplength=min(1450, w.winfo_screenwidth() - 90))
        self.info.pack(fill=tk.X, padx=10)
        self.body = tk.Frame(w)
        self.body.pack(fill=tk.BOTH, expand=True)
        self.load()

    # ----- data -----
    def load(self):
        a = self.app
        self.d = QCData(a.project, a.rows, a.scheme, a.unit)
        for c in self.body.winfo_children():
            c.destroy()
        if not self.d.ef:
            self.info.config(text="")
            tk.Label(self.body, text="No e-facies in this project yet.\n\nPress 'Import / remove e-facies ...' and "
                     "choose a CSV of depth, e-facies code and (optionally) probability and name.",
                     justify="left", font=("Arial", 11)).pack(anchor="w", padx=20, pady=20)
            return
        if not self.d.facies:
            tk.Label(self.body, text="No accepted facies scheme yet (block 2): the QC compares e-facies with the "
                     "core facies.", font=("Arial", 11)).pack(anchor="w", padx=20, pady=20)
            return
        nb = self.nb = ttk.Notebook(self.body)
        nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)
        self.build_cross(nb)
        self.build_score(nb)
        self.build_conf(nb)
        self.build_notes(nb)
        self.refresh()

    def changed(self):
        """A QC choice changed: save it, recompute, redraw."""
        self.d.save_qc()
        self.d.compute()
        self.refresh()

    def refresh(self):
        d = self.d
        ef = d.ef
        drop = ", ".join(f"{v} {k}" for k, v in d.n_dropped.items() if v)
        ov, n = d.overall
        self.info.config(text=f"E-facies: {os.path.basename(ef.get('source', '?'))} ({ef.get('depth_ref', 'core')} "
                              f"depths, imported {ef.get('imported', '?')}).   {len(d.used)} of {len(d.tiles)} core "
                              f"tiles counted" + (f" (not counted: {drop})" if drop else "") + "."
                              + (f"   Core facies is an expected one in {fmt_pct(ov)} of the {n} tiles whose "
                                 f"e-facies has expected facies." if n else
                                 "   Tick the expected facies on the Scorecard tab."))
        self.draw_cross()
        self.fill_score()
        self.draw_conf()

    def import_dialog(self):
        cw.EFaciesDialog(self.win, self.app.project, self.app.unit, lambda select=False: self.load())

    # ----- tab 1: cross-table -----
    def build_cross(self, nb):
        f = tk.Frame(nb)
        nb.add(f, text="  Cross-table  ")
        bar = tk.Frame(f)
        bar.pack(fill=tk.X, pady=4)
        self.cross_mode = tk.StringVar(value="row")
        for v, t in (("count", "Tile counts"), ("row", "Row %  (core facies when the logs say this e-facies)"),
                     ("col", "Column %  (e-facies of each core facies)")):
            tk.Radiobutton(bar, text=t, variable=self.cross_mode, value=v, command=self.draw_cross
                           ).pack(side=tk.LEFT, padx=(0, 10))
        tk.Label(bar, text="Outlined cells: expected facies.", fg=MUTED).pack(side=tk.LEFT, padx=10)
        self.cross_fig = self.Figure(figsize=(12, 6), dpi=96)
        self.cross_cv = self.Canvas(self.cross_fig, master=f)
        self.cross_cv.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def draw_cross(self):
        from matplotlib.patches import Rectangle
        d, fig = self.d, self.cross_fig
        fig.clear()
        E, F, M = d.e_codes_used, d.f_codes, d.counts
        if not E or not F:
            fig.text(0.5, 0.5, "No tiles with both a core facies and an e-facies.", ha="center")
            self.cross_cv.draw()
            return
        mode = self.cross_mode.get()
        rs, cs = M.sum(1, keepdims=True), M.sum(0, keepdims=True)
        share = {"count": M / np.maximum(rs, 1), "row": M / np.maximum(rs, 1), "col": M / np.maximum(cs, 1)}[mode]
        ax = fig.add_subplot(111)
        ax.imshow(share, cmap="Blues", vmin=0, vmax=max(0.5, float(share.max())), aspect="auto")
        nE, nF = len(E), len(F)
        fs = 9 if nF <= 12 else 7.5
        for i in range(nE):
            for j in range(nF):
                v = M[i, j] if mode == "count" else share[i, j]
                if M[i, j] or mode != "count":
                    txt = str(v) if mode == "count" else (f"{100 * v:.0f}" if M[i, j] else "")
                    ax.text(j, i, txt, ha="center", va="center", fontsize=fs,
                            color="white" if share[i, j] > 0.35 else TEXT)
            for f in d.expected(E[i]):
                if f in F:
                    j = F.index(f)
                    ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, ec="#111111", lw=2))
            ax.text(nF, i, str(int(rs[i, 0])), ha="center", va="center", fontsize=fs, fontweight="bold")
        for j in range(nF):
            ax.text(j, nE, str(int(cs[0, j])), ha="center", va="center", fontsize=fs, fontweight="bold")
        ax.text(nF, nE, str(int(M.sum())), ha="center", va="center", fontsize=fs, fontweight="bold")
        for i, e in enumerate(E):                                 # colour swatches
            ax.add_patch(Rectangle((-1.0, i - 0.38), 0.4, 0.76, color=d.e_colour.get(e, "#999999"),
                                   ec="#777777", lw=0.5, clip_on=False))
        for j, f in enumerate(F):
            ax.add_patch(Rectangle((j - 0.38, -1.0), 0.76, 0.4, color=d.f_colour.get(f, "#999999"),
                                   ec="#777777", lw=0.5, clip_on=False))
        ax.set_xlim(-0.5, nF + 0.5)
        ax.set_ylim(nE + 0.5, -0.5)
        ax.set_xticks(list(range(nF)) + [nF], labels=F + ["Total"], fontsize=fs)
        ax.set_yticks(list(range(nE)) + [nE], fontsize=fs,
                      labels=[f"{e}  {d.e_name.get(e, '')[:24]}".strip() for e in E] + ["Total"])
        ax.tick_params(length=0)
        ax.tick_params(axis="y", pad=22)
        ax.set_xlabel("Core facies", fontsize=10)
        ax.set_ylabel("E-facies", fontsize=10)
        what = {"count": "tile counts (shade = row %)", "row": "row % (each row adds to 100)",
                "col": "column % (each column adds to 100)"}[mode]
        ax.set_title(f"E-facies vs core facies, {len(d.used)} tiles: {what}", fontsize=11, pad=24)
        fig.subplots_adjust(left=0.16, right=0.98, top=0.88, bottom=0.1)
        self.cross_cv.draw()

    # ----- tab 2: expected facies, scorecard and bed-edge test -----
    def build_score(self, nb):
        d = self.d
        f = tk.Frame(nb)
        nb.add(f, text="  Expected facies & scorecard  ")
        tk.Label(f, text="Tick the core facies each e-facies should match. 'Leave out' facies are not counted "
                 "anywhere (rubble, core damage ...). The lithology class is used on the Confidence tab.",
                 fg=MUTED, anchor="w", justify="left").pack(fill=tk.X, pady=(6, 2))
        holder = tk.Frame(f)
        holder.pack(fill=tk.X)
        cv = tk.Canvas(holder, height=min(34 + 24 * (len(d.e_codes) + 1), 300), highlightthickness=0)
        sx = tk.Scrollbar(holder, orient=tk.HORIZONTAL, command=cv.xview)
        sy = tk.Scrollbar(holder, orient=tk.VERTICAL, command=cv.yview)
        cv.config(xscrollcommand=sx.set, yscrollcommand=sy.set)
        sy.pack(side=tk.RIGHT, fill=tk.Y)
        sx.pack(side=tk.BOTTOM, fill=tk.X)
        cv.pack(side=tk.LEFT, fill=tk.X, expand=True)
        g = tk.Frame(cv)
        cv.create_window(0, 0, window=g, anchor="nw")
        g.bind("<Configure>", lambda e: cv.config(scrollregion=cv.bbox("all")))
        all_f = [x["code"] for x in d.facies]
        tk.Label(g, text="E-facies", font=("Arial", 9, "bold")).grid(row=0, column=0, sticky="w", padx=4)
        tk.Label(g, text="Lithology", font=("Arial", 9, "bold")).grid(row=0, column=1, padx=4)
        for j, fc in enumerate(all_f):
            tk.Label(g, text=fc, font=("Arial", 9, "bold"), bg=d.f_colour.get(fc), width=4,
                     fg=text_on(d.f_colour.get(fc, "#999999"))).grid(row=0, column=2 + j, padx=1)
        self.exp_vars = {}
        for i, e in enumerate(d.e_codes, start=1):
            tk.Label(g, text=f"{e}  {d.e_name.get(e, '')[:22]}".strip(), anchor="w", fg=TEXT
                     ).grid(row=i, column=0, sticky="w", padx=4)
            lv = tk.StringVar(value=d.qc["lith"].get(e, NO_CLASS))
            cb = ttk.Combobox(g, textvariable=lv, values=(NO_CLASS,) + LITH_CLASSES, state="readonly", width=12)
            cb.grid(row=i, column=1, padx=4)
            cb.bind("<<ComboboxSelected>>", lambda ev, e=e, lv=lv: self.set_lith(e, lv.get()))
            for j, fc in enumerate(all_f):
                v = self.exp_vars[(e, fc)] = tk.BooleanVar(value=fc in d.expected(e))
                tk.Checkbutton(g, variable=v, command=lambda e=e: self.set_expected(e)).grid(row=i, column=2 + j)
        r = len(d.e_codes) + 1
        tk.Label(g, text="Leave out (not counted)", anchor="w", fg="#a00000").grid(row=r, column=0, columnspan=2,
                                                                                 sticky="w", padx=4, pady=(4, 0))
        self.out_vars = {}
        for j, fc in enumerate(all_f):
            v = self.out_vars[fc] = tk.BooleanVar(value=fc in d.qc["leave_out"])
            tk.Checkbutton(g, variable=v, command=self.set_leave_out).grid(row=r, column=2 + j, pady=(4, 0))
        bf = tk.Frame(f)
        bf.pack(fill=tk.X, pady=4)
        tk.Button(bf, text="Suggest expected facies", command=self.suggest).pack(side=tk.LEFT)
        tk.Button(bf, text="Suggest lithology classes", command=self.suggest_lith).pack(side=tk.LEFT, padx=6)
        tk.Button(bf, text="Clear expected", command=self.clear_expected).pack(side=tk.LEFT)
        tk.Label(bf, fg=MUTED, text="Suggestions come from these same tiles (chosen after seeing the data): "
                 "check them against your facies descriptions.").pack(side=tk.LEFT, padx=10)
        tk.Label(f, text="Scorecard", font=("Arial", 10, "bold"), anchor="w").pack(fill=tk.X, pady=(6, 0))
        cols = (("ef", "E-facies", 65), ("name", "Name", 170), ("expected", "Expected core facies", 140),
                ("tiles", "Tiles", 50), ("hits", "In expected", 80), ("prec", "Share of e-facies that is expected", 200),
                ("rec", "Share of expected facies captured", 195), ("enrich", "Enrichment over background", 165),
                ("note", "Note", 260))
        rows = min(10, max(3, len(d.e_codes)))
        self.score_tv = self.table(f, cols, rows)
        tk.Label(f, text="Bed-edge test  (off-target tiles next to a tile of an expected facies, against the same "
                 "share for the whole core)", font=("Arial", 10, "bold"), anchor="w").pack(fill=tk.X, pady=(8, 0))
        cols = (("ef", "E-facies", 65), ("expected", "Expected core facies", 140), ("off", "Off-target tiles", 105),
                ("near", "Next to an expected-facies tile", 195), ("near_share", "Share next to one", 120),
                ("base_share", "Same measure, whole core", 170), ("ratio", "Ratio (edge effect)", 120))
        self.edge_tv = self.table(f, cols, rows)

    def table(self, parent, cols, height):
        fr = tk.Frame(parent)
        fr.pack(fill=tk.X)
        tv = ttk.Treeview(fr, show="headings", height=height, columns=[c for c, _, _ in cols])
        for c, t, w in cols:
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w" if c in ("ef", "name", "expected", "band") else "e")
        tv.pack(side=tk.LEFT, fill=tk.X, expand=True)
        sb = tk.Scrollbar(fr, command=tv.yview)
        tv.config(yscrollcommand=sb.set)
        sb.pack(side=tk.LEFT, fill=tk.Y)
        return tv

    def set_expected(self, e):
        self.d.qc["expected"][e] = [fc for (ee, fc), v in self.exp_vars.items() if ee == e and v.get()]
        self.changed()

    def set_lith(self, e, v):
        if v == NO_CLASS:
            self.d.qc["lith"].pop(e, None)
        else:
            self.d.qc["lith"][e] = v
        self.changed()

    def set_leave_out(self):
        self.d.qc["leave_out"] = [fc for fc, v in self.out_vars.items() if v.get()]
        self.changed()

    def sync_vars(self):
        for (e, fc), v in self.exp_vars.items():
            v.set(fc in self.d.expected(e))

    def suggest(self):
        if any(self.d.qc["expected"].values()) and not messagebox.askyesno(
                "Expected facies", "Replace the ticked expected facies with suggestions?", parent=self.win):
            return
        self.d.suggest_expected()
        self.sync_vars()
        self.changed()

    def suggest_lith(self):
        self.d.suggest_lith()
        self.changed()
        self.load()                       # the comboboxes show the new classes

    def clear_expected(self):
        self.d.qc["expected"] = {}
        self.sync_vars()
        self.changed()

    def fill_score(self):
        for tv in (self.score_tv, self.edge_tv):
            tv.delete(*tv.get_children())
        for r in self.d.score:
            self.score_tv.insert("", tk.END, values=(r["ef"], r["name"], r["expected"] or "(none ticked)", r["tiles"],
                                                     r.get("hits", ""), fmt_pct(r.get("prec")), fmt_pct(r.get("rec")),
                                                     fmt_num(r.get("enrich")), self.d.e_note.get(r["ef"], "")))
            if r.get("expected"):
                ratio = r["near_share"] / r["base_share"] if r.get("base_share") else np.nan
                self.edge_tv.insert("", tk.END, values=(r["ef"], r["expected"], r["off"], r["near"],
                                                        fmt_pct(r["near_share"]), fmt_pct(r["base_share"]),
                                                        fmt_num(ratio)))

    # ----- tab 3: confidence -----
    def build_conf(self, nb):
        f = tk.Frame(nb)
        nb.add(f, text="  Confidence  ")
        bar = tk.Frame(f)
        bar.pack(fill=tk.X, pady=4)
        tk.Label(bar, text="High: probability of at least").pack(side=tk.LEFT)
        self.hi = tk.Spinbox(bar, from_=5, to=100, increment=5, width=4, command=self.set_bands)
        self.hi.pack(side=tk.LEFT, padx=2)
        tk.Label(bar, text="%    Medium: at least").pack(side=tk.LEFT)
        self.lo = tk.Spinbox(bar, from_=0, to=95, increment=5, width=4, command=self.set_bands)
        self.lo.pack(side=tk.LEFT, padx=2)
        tk.Label(bar, text="%    Low: below that.").pack(side=tk.LEFT)
        for sp, v in ((self.hi, self.d.qc["bands"][0]), (self.lo, self.d.qc["bands"][1])):
            sp.delete(0, tk.END)
            sp.insert(0, f"{100 * v:g}")
            sp.bind("<Return>", lambda e: self.set_bands())
        tk.Label(bar, fg=MUTED, text="   The probability is how stable the e-facies call is, as given in the "
                 "imported file.").pack(side=tk.LEFT)
        cols = (("band", "Band", 110), ("tiles", "Tiles", 70), ("exp_n", "With expected facies", 150),
                ("exp", "Core is an expected facies", 180), ("lith_n", "With a lithology class", 160),
                ("lith", "Lithology class matches the core", 210))
        self.conf_tv = self.table(f, cols, 5)
        self.conf_fig = self.Figure(figsize=(12, 5), dpi=96)
        self.conf_cv = self.Canvas(self.conf_fig, master=f)
        self.conf_cv.get_tk_widget().pack(fill=tk.BOTH, expand=True, pady=(6, 0))

    def set_bands(self):
        try:
            hi, lo = float(self.hi.get()) / 100, float(self.lo.get()) / 100
        except ValueError:
            return
        if not 0 <= lo < hi <= 1:
            return
        self.d.qc["bands"] = [hi, lo]
        self.changed()

    def draw_conf(self):
        d = self.d
        tv = self.conf_tv
        tv.delete(*tv.get_children())
        hi, lo = d.qc["bands"]
        rng = {"High": f">= {100 * hi:g}%", "Medium": f"{100 * lo:g}-{100 * hi:g}%", "Low": f"< {100 * lo:g}%",
               "No probability": ""}
        for b in d.bands:
            tv.insert("", tk.END, values=(f"{b['band']}  {rng[b['band']]}", b["tiles"], b["exp_n"], fmt_pct(b["exp"]),
                                          b["lith_n"], fmt_pct(b["lith"])))
        fig = self.conf_fig
        fig.clear()
        gs = fig.add_gridspec(1, 2, width_ratios=[1, 1.4], wspace=0.25, left=0.06, right=0.98, bottom=0.14,
                              top=0.88)
        ax = fig.add_subplot(gs[0])
        bands = [b for b in d.bands if b["band"] != BAND_NAMES[3]]
        x = np.arange(len(bands))
        for k, (key, n_key, lab, col) in enumerate((("exp", "exp_n", "core is an expected facies", "#3182bd"),
                                                    ("lith", "lith_n", "lithology class matches", "#e6550d"))):
            vals = [100 * b[key] if not np.isnan(b[key]) else 0 for b in bands]
            bars = ax.bar(x + (k - 0.5) * 0.38, vals, 0.36, color=col, label=lab)
            for bx, b, v in zip(bars, bands, vals):
                if b[n_key]:
                    ax.text(bx.get_x() + bx.get_width() / 2, v + 1, f"{v:.0f}%\nn={b[n_key]}", ha="center",
                            va="bottom", fontsize=7.5)
        ax.set_xticks(x, labels=[b["band"] for b in bands])
        ax.set_ylim(0, 115)
        ax.set_ylabel("% of tiles")
        ax.grid(axis="y", color=GRID)
        ax.legend(fontsize=8, loc="upper right")
        ax.set_title("Agreement with the core, by confidence", fontsize=10)
        bx = fig.add_subplot(gs[1])
        E = d.e_codes_used
        bottom = np.zeros(len(E))
        for b in BAND_NAMES:
            n = np.array([sum(1 for t in d.used if t["ef"] == e and t["band"] == b) for e in E], float)
            if n.any():
                bx.bar(range(len(E)), n, bottom=bottom, color=BAND_COLOURS[b], label=b, edgecolor="white", lw=0.5)
                bottom += n
        bx.set_xticks(range(len(E)), labels=E, fontsize=8.5, rotation=45 if len(E) > 10 else 0)
        bx.set_ylabel("tiles")
        bx.grid(axis="y", color=GRID)
        bx.legend(fontsize=8)
        bx.set_title("Confidence of each e-facies", fontsize=10)
        self.conf_cv.draw()

    # ----- tab 4: names and notes -----
    def build_notes(self, nb):
        d = self.d
        f = tk.Frame(nb)
        nb.add(f, text="  Names & notes  ")
        tk.Label(f, fg=MUTED, anchor="w", justify="left",
                 text="A short name for each e-facies (shown beside its code in the tables, legends and hover text) "
                      "and a note for later reference - the verdict from the chat, the log rule, what to check. "
                      "Kept with the e-facies (WellLogs/e_facies.json).").pack(fill=tk.X, pady=(6, 4))
        g = tk.Frame(f)
        g.pack(fill=tk.X)
        for c, t in enumerate(("E-facies", "Name", "Note")):
            tk.Label(g, text=t, font=("Arial", 9, "bold")).grid(row=0, column=c, sticky="w", padx=4)
        self.name_vars, self.note_vars = {}, {}
        for i, e in enumerate(d.e_codes, start=1):
            tk.Label(g, text=e, bg=d.e_colour.get(e, "#999999"), fg=text_on(d.e_colour.get(e, "#999999")),
                     width=6, font=("Arial", 9, "bold")).grid(row=i, column=0, padx=4, pady=1)
            nv = self.name_vars[e] = tk.StringVar(value=d.e_name.get(e, ""))
            tk.Entry(g, textvariable=nv, width=34).grid(row=i, column=1, padx=4, pady=1, sticky="w")
            tv = self.note_vars[e] = tk.StringVar(value=d.e_note.get(e, ""))
            tk.Entry(g, textvariable=tv, width=100).grid(row=i, column=2, padx=4, pady=1, sticky="we")
        tk.Label(f, text="General notes (source, chat and date, rules, assumptions ...)", font=("Arial", 9, "bold"),
                 anchor="w").pack(fill=tk.X, pady=(10, 2))
        self.gen_txt = tk.Text(f, height=9, wrap="word", font=("Arial", 10))
        self.gen_txt.pack(fill=tk.X)
        self.gen_txt.insert("1.0", d.ef.get("notes_general", ""))
        bf = tk.Frame(f)
        bf.pack(fill=tk.X, pady=6)
        tk.Button(bf, text="Save names & notes", font=("Arial", 9, "bold"), command=self.save_notes).pack(side=tk.LEFT)
        tk.Button(bf, text="Paste from chat ...", command=self.paste_notes).pack(side=tk.LEFT, padx=8)
        self.notes_state = tk.Label(bf, fg=MUTED)
        self.notes_state.pack(side=tk.LEFT, padx=6)

    def save_notes(self):
        d = self.d
        d.ef["names"] = {e: v.get().strip() for e, v in self.name_vars.items() if v.get().strip()}
        d.ef["notes"] = {e: v.get().strip() for e, v in self.note_vars.items() if v.get().strip()}
        d.ef["notes_general"] = self.gen_txt.get("1.0", "end").strip()
        cw.save_e_facies(self.app.project, d.ef)
        self.load()                                   # names everywhere in this window
        self.nb.select(3)
        self.notes_state.config(text="Saved.")

    def paste_notes(self):
        """Fill names and notes from a table copied out of the chat: lines that start with a code (EF4 ...); the
        rest of the first cell is the name, the last cell (if text, e.g. a verdict) the note."""
        w = tk.Toplevel(self.win)
        w.title("Paste e-facies names from the chat")
        w.transient(self.win)
        tk.Label(w, justify="left", fg=MUTED, text="Paste a table copied from the chat (tab-separated, as from a "
                 "spreadsheet or a chat table), e.g.\n  EF4 Clean sand <tab> 85 <tab> 74% ... <tab> Reliable as clean "
                 "sand\nThe first cell gives the code and name, the last text cell the note. Other lines are ignored."
                 ).pack(anchor="w", padx=8, pady=(8, 4))
        txt = tk.Text(w, width=110, height=14, wrap="none", font=("Consolas", 9))
        txt.pack(padx=8)

        def apply():
            got = 0
            for line in txt.get("1.0", "end").splitlines():
                cells = [c.strip() for c in (line.split("\t") if "\t" in line else re.split(r"\s{2,}|\|", line))]
                cells = [c for c in cells if c]
                if not cells:
                    continue
                m = re.match(r"^\s*([A-Za-z]*\d+[A-Za-z]?)\b[\s:.\-]*(.*)$", cells[0])
                if not m or m.group(1) not in self.name_vars:
                    continue
                if m.group(2).strip():
                    self.name_vars[m.group(1)].set(m.group(2).strip())
                notes = [c for c in cells[1:] if not re.fullmatch(r"[-+]?[\d.,]+%?|n/?a", c, re.I)]
                if notes:
                    self.note_vars[m.group(1)].set(notes[-1])
                got += 1
            w.destroy()
            self.notes_state.config(text=f"{got} e-facies filled from the paste - check them, then 'Save names & notes'.")
        bf = tk.Frame(w)
        bf.pack(fill=tk.X, padx=8, pady=8)
        tk.Button(bf, text="Fill in", width=10, font=("Arial", 9, "bold"), command=apply).pack(side=tk.LEFT)
        tk.Button(bf, text="Cancel", width=10, command=w.destroy).pack(side=tk.RIGHT)

    # ----- saving -----
    def ask(self, title, name):
        folder = core_export._folder(self.app.project)
        return filedialog.asksaveasfilename(parent=self.win, title=title, initialdir=folder, initialfile=name,
                                            defaultextension=".csv", filetypes=[("CSV", "*.csv")])

    def stem(self):
        return os.path.basename(os.path.normpath(self.app.project))

    def save_tables(self):
        d = self.d
        if not getattr(d, "ef", None) or not d.facies:
            return
        p = self.ask("Save QC tables", f"{self.stem()}_e_facies_qc.csv")
        if not p:
            return
        E, F, M = d.e_codes_used, d.f_codes, d.counts
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["E-facies QC", os.path.basename(d.ef.get("source", "")), f"{len(d.used)} tiles counted"]
                       + [f"{v} {k}" for k, v in d.n_dropped.items() if v])
            w.writerow([])
            w.writerow(["Tile counts"])
            w.writerow(["e_facies", *F, "total"])
            for e, row in zip(E, M):
                w.writerow([e, *row, int(row.sum())])
            w.writerow(["total", *M.sum(0), int(M.sum())])
            w.writerow([])
            w.writerow(["Row % (core facies when the logs say this e-facies)"])
            w.writerow(["e_facies", *F])
            for e, row in zip(E, M):
                w.writerow([e, *(f"{100 * v / max(1, row.sum()):.0f}%" for v in row)])
            w.writerow([])
            w.writerow(["Scorecard"])
            w.writerow(["e_facies", "name", "expected_core_facies", "tiles", "in_expected", "share_of_e_facies_expected",
                        "share_of_expected_captured", "enrichment_over_background", "off_target_tiles",
                        "next_to_expected_tile", "share_next_to_one", "same_measure_whole_core"])
            for r in d.score:
                w.writerow([r["ef"], r["name"], r["expected"], r["tiles"], r.get("hits", ""), fmt_pct(r.get("prec")),
                            fmt_pct(r.get("rec")), fmt_num(r.get("enrich"), 2), r.get("off", ""), r.get("near", ""),
                            fmt_pct(r.get("near_share")), fmt_pct(r.get("base_share"))])
            w.writerow([])
            hi, lo = d.qc["bands"]
            w.writerow([f"Confidence bands (High >= {100 * hi:g}%, Medium >= {100 * lo:g}%)"])
            w.writerow(["band", "tiles", "with_expected_facies", "core_is_expected", "with_lithology_class",
                        "lithology_class_matches"])
            for b in d.bands:
                w.writerow([b["band"], b["tiles"], b["exp_n"], fmt_pct(b["exp"]), b["lith_n"], fmt_pct(b["lith"])])
            w.writerow([])
            w.writerow(["Lithology classes", *(f"{e}={d.qc['lith'].get(e, NO_CLASS)}" for e in d.e_codes)])
            w.writerow(["Left out", *d.qc["leave_out"]])
            w.writerow([])
            w.writerow(["Names and notes"])
            w.writerow(["e_facies", "name", "note"])
            for e in d.e_codes:
                w.writerow([e, d.e_name.get(e, ""), d.e_note.get(e, "")])
            if d.ef.get("notes_general"):
                w.writerow(["general notes", d.ef["notes_general"]])
        self.done(p)

    def save_tiles(self):
        d = self.d
        if not getattr(d, "ef", None):
            return
        p = self.ask("Save tile table", f"{self.stem()}_e_facies_tiles.csv")
        if not p:
            return
        u = self.app.unit
        yn = lambda v: "" if v is None else ("yes" if v else "no")
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["tile_file", f"top_{u}", f"base_{u}", "core_facies", "core_facies_name", "e_facies",
                        "e_facies_name", "probability", "confidence", "counted", "expected_facies",
                        "next_to_expected_tile", "core_lithology_class", "e_facies_lithology_class", "lithology_match"])
            for t in d.tiles:
                w.writerow([t["tile"], f"{t['top']:.2f}", f"{t['bot']:.2f}", t["facies"] or "",
                            d.f_name.get(t["facies"], ""), t["ef"], d.e_name.get(t["ef"], ""),
                            "" if t["prob"] is None else f"{t['prob']:.2f}", t["band"], yn(t["used"]), yn(t["exp"]),
                            yn(t["next"]), t["lith"], t["lith_ef"], yn(t["lith_ok"])])
        self.done(p)

    def done(self, p):
        if messagebox.askyesno("Saved", f"{p}\n\nOpen the folder?", parent=self.win):
            os.startfile(os.path.dirname(p))

    def save_chart(self):
        if not getattr(self, "nb", None):
            return
        tab = self.nb.index(self.nb.select())
        if tab in (1, 3):
            messagebox.showinfo("Save chart", "This tab is a table: use 'Save tables (CSV) ...'.", parent=self.win)
            return
        fig, cv, name = ((self.cross_fig, self.cross_cv, "e_facies_crosstable") if tab == 0 else
                         (self.conf_fig, self.conf_cv, "e_facies_confidence"))
        core_export.save_chart_dialog(self.win, fig, cv, core_export._folder(self.app.project),
                                      f"{self.stem()}_{name}", "Save chart")


def off_target_tiles(project, rows, scheme, unit):
    """{tile: (e-facies, probability, off-target True/False/None)} for display 7's e-facies column."""
    d = QCData(project, rows, scheme, unit)
    if not d.ef:
        return None, {}
    return d, {t["tile"]: (t["ef"], t["prob"], (not t["exp"]) if t["exp"] is not None else None) for t in d.tiles}
