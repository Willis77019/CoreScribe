"""Saving pictures from the Core summary windows.

Charts (matplotlib): PNG or vector PDF, at any width and height (aspect ratio).
Logs (drawn on Tk canvases): PNG or vector PDF, as one long page or as pages of a chosen
number of ft / m, each page with a title line and the column header (scales) on top.

The log canvases are copied item by item (rectangles, lines, polygons, ovals and text),
so the PDF keeps sharp lines and real, searchable text at any zoom.
"""

import os
import math
import tkinter as tk
from tkinter import filedialog, messagebox

MUTED = "#666666"
TEXT = "#222222"
PT_PER_PX = 0.75                    # a screen pixel (96 dpi) is 0.75 pt on paper
PDF_MAX_PT = 14400                  # 200 inches: the largest PDF page most viewers open
MAX_PNG_PX = 60000                  # taller pictures: use pages
TITLE_H = 26                        # title line above each page (px)
PAGE_PAD = 8                        # a little overlap between pages, so labels on the cut are whole
DEFAULT_PAGE = {"ft": 50, "m": 15}  # default depth per page
_CHART_SIZE = {}                    # last chart size chosen, per dialog title (this session)


# ---------------------------------------------------------------------------
# Canvas items -> plain records
# ---------------------------------------------------------------------------
def _hex(cv, c):
    if not c:
        return None
    try:
        r, g, b = cv.winfo_rgb(c)
    except tk.TclError:
        return None
    return f"#{r // 256:02x}{g // 256:02x}{b // 256:02x}"


def _font(cv, spec, cache):
    import tkinter.font as tkfont
    if spec not in cache:
        f = tkfont.Font(root=cv, font=spec)
        size = f.actual("size")
        px = size * float(cv.tk.call("tk", "scaling")) if size > 0 else -size
        cache[spec] = (f.actual("family"), px, f.actual("weight") == "bold", f.actual("slant") == "italic")
    return cache[spec]


def _dash(cv, item):
    d = cv.itemcget(item, "dash")
    if not d:
        return None
    try:
        nums = [float(v) for v in str(d).replace(",", " ").split()]
    except ValueError:
        nums = [4, 3]
    return nums if nums else None


def grab(cv, y0, y1, skip_tags=()):
    """The items of canvas cv that reach into y0..y1, in drawing order, as dicts with y measured
    from y0. Items with any of skip_tags (selection marks, hover crosses) are left out."""
    out, fonts = [], {}
    for item in cv.find_overlapping(-1e6, y0, 1e6, y1):
        if cv.itemcget(item, "state") == "hidden" or set(cv.gettags(item)) & set(skip_tags):
            continue
        kind = cv.type(item)
        xy = cv.coords(item)
        if not xy:
            continue
        pts = [(xy[i], xy[i + 1] - y0) for i in range(0, len(xy) - 1, 2)]
        rec = dict(kind=kind, pts=pts)
        if kind in ("rectangle", "oval", "polygon"):
            rec.update(fill=_hex(cv, cv.itemcget(item, "fill")), outline=_hex(cv, cv.itemcget(item, "outline")),
                       width=float(cv.itemcget(item, "width") or 1), stipple=bool(cv.itemcget(item, "stipple")))
        elif kind == "line":
            rec.update(fill=_hex(cv, cv.itemcget(item, "fill")), width=float(cv.itemcget(item, "width") or 1),
                       dash=_dash(cv, item))
        elif kind == "text":
            txt = cv.itemcget(item, "text")
            if not txt:
                continue
            fam, px, bold, italic = _font(cv, cv.itemcget(item, "font"), fonts)
            rec.update(text=txt, fill=_hex(cv, cv.itemcget(item, "fill")) or "#000000", family=fam, px=px,
                       bold=bold, italic=italic, anchor=cv.itemcget(item, "anchor") or "center",
                       angle=float(cv.itemcget(item, "angle") or 0), justify=cv.itemcget(item, "justify") or "left")
        else:
            continue                      # windows, images: not used in the logs
        out.append(rec)
    return out


def text_item(x, y, text, px=11, bold=False, colour=TEXT, anchor="w"):
    """A text record made by hand (page titles)."""
    return dict(kind="text", pts=[(x, y)], text=text, fill=colour, family="Arial", px=px, bold=bold,
                italic=False, anchor=anchor, angle=0.0, justify="left")


# A page: dict(W, H, regions=[(top, height, items)]): regions are stacked bands across the full
# width; their items have y measured from the band's top and are clipped to the band.

# ---------------------------------------------------------------------------
# PNG
# ---------------------------------------------------------------------------
_PIL_ANCHOR = {"n": "mt", "s": "mb", "e": "rm", "w": "lm", "ne": "rt", "nw": "lt", "se": "rb",
               "sw": "lb", "center": "mm"}


def _pil_font(rec, scale, cache):
    from PIL import ImageFont
    key = (round(rec["px"] * scale), rec["bold"], rec["italic"])
    if key not in cache:
        names = {(True, True): "arialbi.ttf", (True, False): "arialbd.ttf", (False, True): "ariali.ttf",
                 (False, False): "arial.ttf"}[(rec["bold"], rec["italic"])]
        for name in (names, "arial.ttf"):
            try:
                cache[key] = ImageFont.truetype(name, max(6, key[0]))
                break
            except OSError:
                cache[key] = ImageFont.load_default()
    return cache[key]


def _pil_dashed(d, pts, fill, width, dash):
    on, off = dash[0], dash[1] if len(dash) > 1 else dash[0]
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        length = math.hypot(xb - xa, yb - ya)
        if not length:
            continue
        ux, uy, s = (xb - xa) / length, (yb - ya) / length, 0.0
        while s < length:
            e = min(length, s + on)
            d.line([(xa + ux * s, ya + uy * s), (xa + ux * e, ya + uy * e)], fill=fill, width=width)
            s = e + off


def _pil_hatch(img, box, colour, step):
    """Diagonal hatching inside box (for stippled shapes)."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for c in range(-h, w, step):
        ld.line([(c, h), (c + h, 0)], fill=colour, width=1)
    img.paste(layer, (x0, y0), layer)


def _pil_text(img, d, rec, x, y, scale, fonts):
    from PIL import Image, ImageDraw
    font = _pil_font(rec, scale, fonts)
    txt, a = rec["text"], rec["anchor"]
    multi = "\n" in txt
    if not rec["angle"] and not multi:
        d.text((x, y), txt, fill=rec["fill"], font=font, anchor=_PIL_ANCHOR.get(a, "mm"))
        return
    # draw on a layer with the anchor point at its centre, turn it, and paste it there
    l, t, r, b = d.multiline_textbbox((0, 0), txt, font=font, align=rec["justify"])
    tw, th = r - l, b - t
    fx = 0.0 if "w" in a else (1.0 if "e" in a else 0.5)
    fy = 0.0 if a.startswith("n") else (1.0 if a.startswith("s") else 0.5)
    size = int(2 * (tw + th)) + 8
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(layer).multiline_text((size / 2 - fx * tw - l, size / 2 - fy * th - t), txt, fill=rec["fill"],
                                         font=font, align=rec["justify"])
    if rec["angle"]:
        layer = layer.rotate(rec["angle"], resample=Image.BICUBIC)
    img.paste(layer, (int(round(x - size / 2)), int(round(y - size / 2))), layer)


def _draw_png(img, items, scale):
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    fonts = {}
    for rec in items:
        pts = [(x * scale, y * scale) for x, y in rec["pts"]]
        k = rec["kind"]
        if k in ("rectangle", "oval"):
            (a, b), (c, e) = pts[0], pts[1]
            box = [min(a, c), min(b, e), max(a, c), max(b, e)]
            if box[2] - box[0] < 1:
                box[2] = box[0] + 1
            if box[3] - box[1] < 1:
                box[3] = box[1] + 1
            if rec["stipple"]:
                if rec["fill"]:
                    _pil_hatch(img, box, rec["fill"], max(3, int(4 * scale)))
                continue
            width = max(1, round(rec["width"] * scale)) if rec["outline"] else 0
            if k == "rectangle":
                d.rectangle(box, fill=rec["fill"], outline=rec["outline"], width=width)
            else:
                d.ellipse(box, fill=rec["fill"], outline=rec["outline"], width=width)
        elif k == "polygon":
            if len(pts) >= 3:
                d.polygon(pts, fill=rec["fill"], outline=rec["outline"])
        elif k == "line":
            if len(pts) >= 2 and rec["fill"]:
                width = max(1, round(rec["width"] * scale))
                if rec["dash"]:
                    _pil_dashed(d, pts, rec["fill"], width, [v * scale for v in rec["dash"]])
                else:
                    d.line(pts, fill=rec["fill"], width=width, joint="curve" if len(pts) > 2 else None)
        elif k == "text":
            _pil_text(img, d, rec, pts[0][0], pts[0][1], scale, fonts)


def page_to_png(page, scale=2.0):
    """One page as a PIL image; each band drawn on its own (so it is clipped) and pasted."""
    from PIL import Image
    W = max(1, int(round(page["W"] * scale)))
    img = Image.new("RGB", (W, max(1, int(round(page["H"] * scale)))), "white")
    for top, h, items in page["regions"]:
        band = Image.new("RGB", (W, max(1, int(round(h * scale)))), "white")
        _draw_png(band, items, scale)
        img.paste(band, (0, int(round(top * scale))))
    return img


# ---------------------------------------------------------------------------
# PDF (vector, via matplotlib)
# ---------------------------------------------------------------------------
_MPL_HA = {"w": "left", "nw": "left", "sw": "left", "e": "right", "ne": "right", "se": "right"}
_MPL_VA = {"n": "top", "nw": "top", "ne": "top", "s": "bottom", "sw": "bottom", "se": "bottom"}


def page_to_figure(page, pt):
    """One page as a matplotlib Figure; pt = points per canvas pixel (0.75 = true screen size)."""
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle, Ellipse, Polygon
    from matplotlib.lines import Line2D
    from matplotlib import font_manager
    W, H = page["W"], page["H"]
    fig = Figure(figsize=(W * pt / 72, H * pt / 72))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    families = {}

    def family(name):
        if name not in families:
            try:
                font_manager.findfont(name, fallback_to_default=False)
                families[name] = name
            except Exception:
                families[name] = "Arial" if name != "Arial" else "DejaVu Sans"
        return families[name]

    for top, h, items in page["regions"]:
        clip = Rectangle((0, top), W, h, transform=ax.transData)
        for rec in items:
            pts = [(x, y + top) for x, y in rec["pts"]]
            k = rec["kind"]
            art = None
            if k in ("rectangle", "oval"):
                (a, b), (c, e) = pts[0], pts[1]
                x0, y0, w, hh = min(a, c), min(b, e), abs(c - a), abs(e - b)
                if rec["stipple"]:
                    if rec["fill"]:
                        art = Rectangle((x0, y0), w, hh, facecolor="none", edgecolor=rec["fill"], lw=0,
                                        hatch="////")
                elif k == "rectangle":
                    art = Rectangle((x0, y0), w, hh, facecolor=rec["fill"] or "none",
                                    edgecolor=rec["outline"] or "none",
                                    lw=rec["width"] * pt if rec["outline"] else 0)
                else:
                    art = Ellipse((x0 + w / 2, y0 + hh / 2), w, hh, facecolor=rec["fill"] or "none",
                                  edgecolor=rec["outline"] or "none", lw=rec["width"] * pt if rec["outline"] else 0)
            elif k == "polygon" and len(pts) >= 3:
                art = Polygon(pts, closed=True, facecolor=rec["fill"] or "none", edgecolor=rec["outline"] or "none",
                              lw=rec["width"] * pt if rec["outline"] else 0)
            elif k == "line" and len(pts) >= 2 and rec["fill"]:
                art = Line2D([p[0] for p in pts], [p[1] for p in pts], color=rec["fill"], lw=rec["width"] * pt,
                             solid_capstyle="butt", dash_capstyle="butt", solid_joinstyle="round")
                if rec["dash"]:
                    art.set_dashes([v * pt / max(rec["width"] * pt, 0.1) for v in rec["dash"]])
            elif k == "text":
                a = rec["anchor"]
                art = ax.text(pts[0][0], pts[0][1], rec["text"], color=rec["fill"], fontsize=rec["px"] * pt,
                              family=family(rec["family"]), fontweight="bold" if rec["bold"] else "normal",
                              fontstyle="italic" if rec["italic"] else "normal", rotation=rec["angle"],
                              rotation_mode="anchor", ha=_MPL_HA.get(a, "center"), va=_MPL_VA.get(a, "center"),
                              multialignment=rec["justify"] if rec["justify"] in ("left", "right", "center")
                              else "left")
                art.set_clip_path(clip)
                continue
            if art is not None:
                if k == "line":
                    ax.add_line(art)
                else:
                    ax.add_patch(art)
                art.set_clip_path(clip)
    return fig


def pages_to_pdf(pages, path):
    """All pages into one PDF. Pages taller than PDF_MAX_PT are shrunk to fit (still vector).
    Returns the shrink factor used (1.0 = true screen size)."""
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    tallest = max(max(p["H"], p["W"]) for p in pages)
    pt = min(PT_PER_PX, PDF_MAX_PT / tallest)
    with matplotlib.rc_context({"pdf.fonttype": 42, "hatch.linewidth": 0.6 * pt / PT_PER_PX}):
        with PdfPages(path) as pdf:
            for p in pages:
                pdf.savefig(page_to_figure(p, pt))
    return pt / PT_PER_PX


# ---------------------------------------------------------------------------
# Laying out the pages of a log
# ---------------------------------------------------------------------------
def _y_ext(m, ppu, d):
    """Canvas y of depth d, carried on at the log scale above the top and below the base."""
    first = next(s for s in m.segs if s[4] == "data")
    last = [s for s in m.segs if s[4] == "data"][-1]
    if d < first[0]:
        return first[2] - (first[0] - d) * ppu
    if d > last[1]:
        return last[3] + (d - last[1]) * ppu
    return m.y(d)


def _has_data(m, a, b):
    return any(k == "data" and d0 < b and d1 > a for d0, d1, _, _, k in m.segs)


def log_pages(head, canvas, m, ppu, a, b, per, title, unit, skip_tags=(), whole=False):
    """Pages of a log from depth a to b: one page (per None) or one per `per` depth units starting
    at a round depth. Each page: a title line, the header canvas (if any), then that part of the log.
    whole: one page of the full canvas (with its margins)."""
    W = float(canvas.cget("scrollregion").split()[2])
    head_h = 0.0
    if head is not None:
        W = max(W, float(head.cget("scrollregion").split()[2]) if head.cget("scrollregion") else head.winfo_width())
        head_h = float(head.cget("height"))
    if whole:
        spans = [(a, b, 0.0, m.height)]
    elif not per:
        spans = [(a, b, _y_ext(m, ppu, a) - PAGE_PAD, _y_ext(m, ppu, b) + PAGE_PAD)]
    else:
        spans, d = [], math.floor(a / per + 1e-9) * per
        while d < b - 1e-9:
            if _has_data(m, max(d, a), min(d + per, b)):
                spans.append((d, d + per, _y_ext(m, ppu, d) - PAGE_PAD, _y_ext(m, ppu, d + per) + PAGE_PAD))
            d += per
    body_h = max(y1 - y0 for _, _, y0, y1 in spans)
    head_items = grab(head, 0, head_h, skip_tags) if head is not None else []
    pages = []
    for i, (d0, d1, y0, y1) in enumerate(spans):
        right = f"page {i + 1} of {len(spans)}" if len(spans) > 1 else ""
        t = [text_item(6, TITLE_H / 2, f"{title}     {d0:g} - {d1:g} {unit}", px=12, bold=True),
             text_item(W - 6, TITLE_H / 2, right, px=11, colour=MUTED, anchor="e")]
        regions = [(0.0, TITLE_H, t)]
        if head is not None:
            regions.append((TITLE_H, head_h, head_items))
        regions.append((TITLE_H + head_h, y1 - y0, grab(canvas, y0, y1, skip_tags)))
        pages.append(dict(W=W, H=TITLE_H + head_h + body_h, regions=regions))
    return pages


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------
def _centre(win, parent):
    win.update_idletasks()
    x = parent.winfo_rootx() + max(0, (parent.winfo_width() - win.winfo_reqwidth()) // 2)
    y = parent.winfo_rooty() + max(0, (parent.winfo_height() - win.winfo_reqheight()) // 3)
    win.geometry(f"+{x}+{y}")


def _folder(project, sub="CoreSummary"):
    d = os.path.join(project, sub)
    return d if os.path.isdir(d) else project


def save_chart_dialog(parent, fig, mpl_canvas, folder, base_name, title="Save chart"):
    """Ask PNG or vector PDF and the size (any aspect ratio), then save the matplotlib figure."""
    w0, h0 = (float(v) for v in fig.get_size_inches())
    last = _CHART_SIZE.get(title)
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.transient(parent)
    dlg.resizable(False, False)
    fmt = tk.StringVar(value="pdf")
    f1 = tk.LabelFrame(dlg, text=" Format ")
    f1.pack(fill=tk.X, padx=10, pady=(10, 4))
    tk.Radiobutton(f1, text="PDF (vector: sharp at any zoom, editable in Illustrator / Inkscape)",
                   variable=fmt, value="pdf").pack(anchor="w", padx=6)
    tk.Radiobutton(f1, text="PNG picture (200 dpi)", variable=fmt, value="png").pack(anchor="w", padx=6)
    f2 = tk.LabelFrame(dlg, text=" Size (inches) ")
    f2.pack(fill=tk.X, padx=10, pady=4)
    wv = tk.StringVar(value=f"{(last or (w0, h0))[0]:.1f}")
    hv = tk.StringVar(value=f"{(last or (w0, h0))[1]:.1f}")
    row = tk.Frame(f2)
    row.pack(anchor="w", padx=6, pady=(4, 2))
    tk.Label(row, text="Width").pack(side=tk.LEFT)
    tk.Entry(row, textvariable=wv, width=6).pack(side=tk.LEFT, padx=(2, 10))
    tk.Label(row, text="Height").pack(side=tk.LEFT)
    tk.Entry(row, textvariable=hv, width=6).pack(side=tk.LEFT, padx=2)
    ratio = tk.Label(row, fg=MUTED)
    ratio.pack(side=tk.LEFT, padx=8)
    pre = tk.Frame(f2)
    pre.pack(anchor="w", padx=6, pady=(0, 4))
    tk.Label(pre, text="Shape (keeps the width):").pack(side=tk.LEFT)

    def num(v):
        try:
            x = float(v.get())
            return x if 1 <= x <= 60 else None
        except ValueError:
            return None

    def shape(r):
        w = num(wv) or w0
        hv.set(f"{w / r:.1f}")

    for label, r in (("Square", 1.0), ("4:3", 4 / 3), ("3:2", 1.5), ("16:9", 16 / 9)):
        tk.Button(pre, text=label, width=6, command=lambda r=r: shape(r)).pack(side=tk.LEFT, padx=2)
    tk.Button(pre, text="As on screen", command=lambda: (wv.set(f"{w0:.1f}"), hv.set(f"{h0:.1f}"))
              ).pack(side=tk.LEFT, padx=(8, 2))
    tk.Label(dlg, text="The charts are redrawn at this size; text keeps its size, so a smaller chart looks\n"
                       "more crowded. Width and height: 1 to 60 inches.", fg=MUTED, justify="left"
             ).pack(anchor="w", padx=12)
    bf = tk.Frame(dlg)
    bf.pack(pady=10)
    ok_b = tk.Button(bf, text="Save ...", width=12, font=("Arial", 9, "bold"))
    ok_b.pack(side=tk.LEFT, padx=4)
    tk.Button(bf, text="Cancel", width=10, command=dlg.destroy).pack(side=tk.LEFT, padx=4)

    def check(*_):
        w, h = num(wv), num(hv)
        ok_b.config(state="normal" if w and h else "disabled")
        ratio.config(text=f"(width : height = {w / h:.2f} : 1)" if w and h else "(1 to 60)")
    wv.trace_add("write", check)
    hv.trace_add("write", check)
    check()

    def save():
        w, h, ext = num(wv), num(hv), fmt.get()
        path = filedialog.asksaveasfilename(
            parent=dlg, title=title, initialdir=folder, initialfile=f"{base_name}.{ext}", defaultextension="." + ext,
            filetypes=[("PDF (vector)", "*.pdf")] if ext == "pdf" else [("PNG picture", "*.png")])
        if not path:
            return
        _CHART_SIZE[title] = (w, h)
        dlg.destroy()
        fig.set_size_inches(w, h, forward=False)
        try:
            import matplotlib
            with matplotlib.rc_context({"pdf.fonttype": 42}):
                fig.savefig(path, dpi=200, facecolor="white", bbox_inches="tight")
        except Exception as e:
            messagebox.showerror(title, f"Could not save:\n{e}", parent=parent)
            return
        finally:
            fig.set_size_inches(w0, h0, forward=False)
            if mpl_canvas is not None:
                mpl_canvas.draw_idle()
        messagebox.showinfo(title, f"Saved ({w:g} x {h:g} in):\n{path}", parent=parent)
    ok_b.config(command=save)
    _centre(dlg, parent)
    dlg.grab_set()


def save_log_dialog(parent, *, head, canvas, depth_map, ppu, unit, dmin, dmax, folder, base_name, title,
                    sel=None, skip_tags=("sel",)):
    """Ask PNG or vector PDF, the depth range and one page or pages of N ft / m, then save the log.
    depth_map: the window's DepthMap (y(d), segs, height); ppu: its pixels per depth unit."""
    dlg = tk.Toplevel(parent)
    dlg.title("Save log")
    dlg.transient(parent)
    dlg.resizable(False, False)
    fmt = tk.StringVar(value="pdf")
    f1 = tk.LabelFrame(dlg, text=" Format ")
    f1.pack(fill=tk.X, padx=10, pady=(10, 4))
    tk.Radiobutton(f1, text="PDF (vector: sharp at any zoom, editable in Illustrator / Inkscape)",
                   variable=fmt, value="pdf").pack(anchor="w", padx=6)
    tk.Radiobutton(f1, text="PNG picture (one file per page: _p01, _p02 ...)", variable=fmt, value="png"
                   ).pack(anchor="w", padx=6)
    f2 = tk.LabelFrame(dlg, text=" Depths ")
    f2.pack(fill=tk.X, padx=10, pady=4)
    rng = tk.StringVar(value="whole")
    tk.Radiobutton(f2, text=f"Whole log  ({dmin:g} - {dmax:g} {unit})", variable=rng, value="whole"
                   ).pack(anchor="w", padx=6)
    if sel and (sel[0] > dmin + 1e-6 or sel[1] < dmax - 1e-6):
        tk.Radiobutton(f2, text=f"Chosen interval  ({sel[0]:g} - {sel[1]:g} {unit})", variable=rng, value="sel"
                       ).pack(anchor="w", padx=6)
    fr = tk.Frame(f2)
    fr.pack(anchor="w", padx=6, pady=(0, 4))
    tk.Radiobutton(fr, text="From", variable=rng, value="custom").pack(side=tk.LEFT)
    av, bv = tk.StringVar(value=f"{dmin:g}"), tk.StringVar(value=f"{dmax:g}")
    tk.Entry(fr, textvariable=av, width=9).pack(side=tk.LEFT, padx=2)
    tk.Label(fr, text="to").pack(side=tk.LEFT)
    tk.Entry(fr, textvariable=bv, width=9).pack(side=tk.LEFT, padx=2)
    tk.Label(fr, text=unit).pack(side=tk.LEFT)
    f3 = tk.LabelFrame(dlg, text=" Pages ")
    f3.pack(fill=tk.X, padx=10, pady=4)
    paged = tk.StringVar(value="pages")
    tk.Radiobutton(f3, text="One long page", variable=paged, value="one").pack(anchor="w", padx=6)
    pr = tk.Frame(f3)
    pr.pack(anchor="w", padx=6, pady=(0, 4))
    tk.Radiobutton(pr, text="Pages of", variable=paged, value="pages").pack(side=tk.LEFT)
    per_v = tk.StringVar(value=f"{DEFAULT_PAGE.get(unit, 50):g}")
    tk.Entry(pr, textvariable=per_v, width=6).pack(side=tk.LEFT, padx=2)
    tk.Label(pr, text=f"{unit} each, the column header on every page (pages start at round depths)"
             ).pack(side=tk.LEFT)
    tk.Label(dlg, text=f"Vertical scale as on screen: {ppu:.3g} px per {unit} (change it with Scale - / + "
                       f"before saving).\nThe interval marker is not drawn.", fg=MUTED, justify="left"
             ).pack(anchor="w", padx=12)
    bf = tk.Frame(dlg)
    bf.pack(pady=10)
    ok_b = tk.Button(bf, text="Save ...", width=12, font=("Arial", 9, "bold"))
    ok_b.pack(side=tk.LEFT, padx=4)
    tk.Button(bf, text="Cancel", width=10, command=dlg.destroy).pack(side=tk.LEFT, padx=4)

    def save():
        try:
            if rng.get() == "whole":
                a, b = dmin, dmax
            elif rng.get() == "sel":
                a, b = sel
            else:
                a, b = sorted((float(av.get()), float(bv.get())))
            per = float(per_v.get()) if paged.get() == "pages" else None
        except ValueError:
            messagebox.showwarning("Save log", "Depths and page length must be numbers.", parent=dlg)
            return
        a, b = max(a, dmin), min(b, dmax)
        if b <= a:
            messagebox.showwarning("Save log", "The depth range is empty.", parent=dlg)
            return
        if per is not None and per <= 0:
            messagebox.showwarning("Save log", "The page length must be more than 0.", parent=dlg)
            return
        ext = fmt.get()
        rtxt = "" if rng.get() == "whole" else f"_{a:g}-{b:g}"
        path = filedialog.asksaveasfilename(
            parent=dlg, title="Save log", initialdir=folder, initialfile=f"{base_name}{rtxt}.{ext}",
            defaultextension="." + ext,
            filetypes=[("PDF (vector)", "*.pdf")] if ext == "pdf" else [("PNG picture", "*.png")])
        if not path:
            return
        dlg.destroy()
        parent.config(cursor="watch")
        parent.update()
        try:
            pages = log_pages(head, canvas, depth_map, ppu, a, b, per, title, unit, skip_tags,
                              whole=(rng.get() == "whole" and per is None))
            if not pages:
                messagebox.showinfo("Save log", "No core in that depth range.", parent=parent)
                return
            note = ""
            if ext == "pdf":
                k = pages_to_pdf(pages, path)
                files = [path]
                if k < 0.999:
                    note = (f"\n\nThe page was too tall for PDF viewers (over 200 inches), so it was shrunk to "
                            f"{k * 100:.0f}% (still vector: zoom in). Pages give a true scale.")
            else:
                tallest = max(p["H"] for p in pages)
                if tallest > MAX_PNG_PX:
                    messagebox.showwarning("Save log", f"One page would be {tallest:.0f} px tall, too tall for a "
                                           "picture. Use pages, a shorter range or a smaller scale (-).",
                                           parent=parent)
                    return
                scale = 2.0 if tallest * 2 <= MAX_PNG_PX else 1.0
                stem, _ = os.path.splitext(path)
                files = []
                for i, p in enumerate(pages):
                    f = path if len(pages) == 1 else f"{stem}_p{i + 1:02d}.png"
                    page_to_png(p, scale).save(f)
                    files.append(f)
        except Exception as e:
            messagebox.showerror("Save log", f"Could not save the log:\n{e}", parent=parent)
            return
        finally:
            parent.config(cursor="")
        where = files[0] if len(files) == 1 else f"{len(files)} files:\n{files[0]}\n...\n{files[-1]}"
        messagebox.showinfo("Save log", f"Saved {len(pages)} page(s):\n{where}{note}", parent=parent)
    ok_b.config(command=save)
    _centre(dlg, parent)
    dlg.grab_set()
