"""Letters the English onto the cleaned page. The same code draws the editor's preview and the export."""
from __future__ import annotations
import re
import cv2
import numpy as np
from PIL import Image, ImageDraw
from .clean import grow
from .layout import Fit, fit_or_spill, font

DEFAULTS = dict(caps=True, face="Comic Neue", sfx_face="Bangers", sfx="replace")


def polish(text: str, caps: bool) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'").replace("…", "...").strip()
    text = re.sub(r"\.{4,}", "...", text)
    text = re.sub(r"!\?|\?!", "?!", text)
    if not caps:
        return text
    # keep "-san" style honorifics readable but consistent: everything goes up together
    return text.upper()


def _rect(shape, x, y, w, h) -> np.ndarray:
    m = np.zeros(shape, bool)
    m[max(0, int(y)):max(0, int(y + h)), max(0, int(x)):max(0, int(x + w))] = True
    return m


def rooms(blocks: list[dict], bubbles: np.ndarray, shape: tuple[int, int]) -> list[np.ndarray]:
    """Where each block's English may go."""
    H, W = shape
    margin = max(3, round(H * .0042))
    yy, xx = np.mgrid[:H, :W]
    out = []
    for i, b in enumerate(blocks):
        if b.get("frame"):
            out.append(_rect(shape, *b["frame"]))
            continue
        x0, y0, x1, y1 = b["box"]
        n = b.get("bubble")
        if n is not None and n < len(bubbles):
            room = bubbles[n].copy()
            mates = [j for j, o in enumerate(blocks) if o.get("bubble") == n and o["kind"] == "text" and not o.get("frame") and not o.get("hidden")]
            if len(mates) > 1 and i in mates:
                far = [np.hypot(np.maximum(np.maximum(o["box"][0] - xx, xx - o["box"][2]), 0), np.maximum(np.maximum(o["box"][1] - yy, yy - o["box"][3]), 0))
                       for o in (blocks[j] for j in mates)]
                room &= np.argmin(far, axis=0) == mates.index(i)
            e = cv2.erode(np.pad(room, 1).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin + 1, 2 * margin + 1)))[1:-1, 1:-1] > 0
            if e.any():
                # keep the piece the text sits in
                k, lab = cv2.connectedComponents(e.astype(np.uint8))
                if k > 2:
                    inside = lab[int(y0):int(y1) + 1, int(x0):int(x1) + 1]
                    ids = np.bincount(inside[inside > 0], minlength=k) if (inside > 0).any() else np.bincount(lab[lab > 0], minlength=k)
                    e = lab == int(np.argmax(ids))
                out.append(e)
                continue
        # free text: tall Japanese columns become a wider block of about the same area
        w, h = x1 - x0, y1 - y0
        nw = max(w, min((w * h) ** .5 * 1.25, W * .4), H * .06)
        nh = max(h, H * .02)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        x = min(max(cx - nw / 2, margin), max(margin, W - nw - margin))
        room = _rect(shape, x, cy - nh / 2, nw, nh)
        for j, o in enumerate(blocks):
            if j != i and not o.get("hidden"):
                ox0, oy0, ox1, oy1 = o["box"]
                hit = _rect(shape, ox0, oy0, ox1 - ox0, oy1 - oy0)
                core = _rect(shape, x0, y0, w, h)
                room &= ~hit | core
        out.append(room)
    return out


def _ink(img: np.ndarray, x0, y0, x1, y1) -> tuple[tuple, tuple, bool]:
    a = img[max(0, int(y0)):max(1, int(y1)), max(0, int(x0)):max(1, int(x1))]
    lum = a.mean(2) if a.size else np.array([255.0])
    dark = np.median(lum) < 105
    busy = float(np.percentile(lum, 90) - np.percentile(lum, 10)) > 28
    return ((255,) * 3, (0,) * 3, busy) if dark else ((0,) * 3, (255,) * 3, busy)


def _sfx_layer(text: str, face: str, size: int, turn: float) -> Image.Image:
    f = font(face, size)
    st = max(2, round(size * .11))
    l, t, r, bt = f.getbbox(text, stroke_width=st)
    layer = Image.new("RGBA", (int(r - l) + 4, int(bt - t) + 4), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((2 - l, 2 - t), text, font=f, fill=(0, 0, 0, 255), stroke_width=st, stroke_fill=(255, 255, 255, 255))
    return layer.rotate(-turn, expand=True, resample=Image.BICUBIC) if turn else layer


def _sfx(im: Image.Image, b: dict, text: str, face: str, H: int, taken: np.ndarray | None = None) -> dict:
    x0, y0, x1, y1 = b["frame_box"]
    w, h = x1 - x0, y1 - y0
    turn = b.get("angle")
    if turn is None:
        turn = 90 if h > 2.1 * w and len(text) > 4 else 0
    bw, bh = (h, w) if abs(turn) == 90 else (w, h)
    size = b.get("size")
    if not size:
        size = int(np.clip(bh * .8, H * .014, H * .1))
        while size > H * .012 and font(face, size).getlength(text) > bw * .96:
            size -= 1
    size = max(8, int(size))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for attempt in range(5):
        layer = _sfx_layer(text, face, size, turn)
        lw, lh = layer.size
        px = int(np.clip(cx - lw / 2, 0, max(0, im.width - lw)))
        py = int(np.clip(cy - lh / 2, 0, max(0, im.height - lh)))
        if taken is None:
            break
        # slide off speech bubbles and captions, staying near the original effect
        best = None
        for ty in np.linspace(max(0, y0 - lh * .2), max(0, min(im.height - lh, y1 - lh * .8)), 9):
            for tx in np.linspace(max(0, x0 - lw * .2), max(0, min(im.width - lw, x1 - lw * .8)), 9):
                a, c = int(ty), int(tx)
                e, g = min(im.height, a + lh), min(im.width, c + lw)
                hit = (taken[e, g] - taken[a, g] - taken[e, c] + taken[a, c]) / max(1, lw * lh)
                cost = 2.5 * hit + 2 * np.hypot(tx - px, ty - py) / max(w, h, 1)
                if best is None or cost < best[0]:
                    best = (cost, hit, c, a)
        _, hit, px, py = best
        if hit < .04 or b.get("size"):
            break
        size = max(8, int(size * .85))
    im.paste(layer, (px, py), layer)
    return dict(size=size, overflow=False, area=[px, py, layer.width, layer.height])


def render(original: np.ndarray, cleaned: np.ndarray, removed: np.ndarray, bubbles: np.ndarray, blocks: list[dict], style: dict | None = None) -> tuple[Image.Image, list[dict]]:
    """The finished page, and for each block how it was set: size, overflow and the area it covers."""
    s = {**DEFAULTS, **(style or {})}
    H, W = original.shape[:2]
    page = cleaned.copy()
    mode = lambda b: b.get("sfx") or s["sfx"]
    # put back anything that shouldn't be erased
    for i, b in enumerate(blocks):
        restore = b.get("hidden") or (b["kind"] == "sfx" and mode(b) == "keep") or not (b.get("en") or "").strip()
        if restore and i < len(removed):
            m = removed[i].copy()
            for j, o in enumerate(blocks):
                if j != i and j < len(removed) and not o.get("hidden") and (o.get("en") or "").strip() and not (o["kind"] == "sfx" and mode(o) == "keep"):
                    m &= ~removed[j]
            page[m] = original[m]
    im = Image.fromarray(page)
    d = ImageDraw.Draw(im)
    info = [dict(size=None, overflow=False, area=None) for _ in blocks]
    where = rooms(blocks, bubbles, (H, W))
    busy_with = np.zeros((H, W), np.uint8)
    for b in bubbles:
        busy_with |= b.astype(np.uint8)
    for b in blocks:
        if b["kind"] == "text" and not b.get("hidden"):
            x, y, w, h = b.get("frame") or (b["box"][0], b["box"][1], b["box"][2] - b["box"][0], b["box"][3] - b["box"][1])
            busy_with[max(0, int(y)):max(0, int(y + h)), max(0, int(x)):max(0, int(x + w))] = 1
    taken = cv2.integral(busy_with)
    # sound effects first, so speech always ends up on top
    for i in sorted(range(len(blocks)), key=lambda i: blocks[i]["kind"] != "sfx"):
        b = blocks[i]
        text = polish(b.get("en") or "", s["caps"])
        if b.get("hidden") or not text:
            continue
        x0, y0, x1, y1 = b["box"]
        if b["kind"] == "sfx":
            text = text.strip("*").strip()
            fx = b.get("frame")
            if mode(b) == "keep" and not fx:
                sz = int(np.clip(min(x1 - x0, y1 - y0) * .22, H * .012, H * .024))
                wd = font(s["sfx_face"], sz).getlength(text) + 8
                cx, y = (x0 + x1) / 2, y1 + sz * .8 if y1 + sz * 1.6 < H else y0 - sz * .8
                box = [cx - wd / 2, y - sz * .7, cx + wd / 2, y + sz * .7]
                info[i] = _sfx(im, {**b, "frame_box": box, "size": b.get("size") or sz, "angle": b.get("angle") or 0}, text, s["sfx_face"], H)
            else:
                box = [fx[0], fx[1], fx[0] + fx[2], fx[1] + fx[3]] if fx else [x0, y0, x1, y1]
                info[i] = _sfx(im, {**b, "frame_box": box}, text, s["sfx_face"], H, None if fx or b.get("bubble") is not None else taken)
            continue
        lo = max(9, round(H * .0095))
        glyph = b.get("glyph") or H * .02
        hi = int(np.clip(glyph * .86, H * .0155, H * .036))
        if b.get("size"):
            lo = hi = int(b["size"])
        f: Fit | None = fit_or_spill(text, where[i], ((x0 + x1) / 2, (y0 + y1) / 2), lo, hi, b.get("face") or s["face"])
        if not f:
            continue
        fo = font(b.get("face") or s["face"], f.size)
        widths = [fo.getlength(l) for l in f.lines]
        ax0, ay0 = f.cx - max(widths) / 2, f.top
        ax1, ay1 = f.cx + max(widths) / 2, f.top + f.line_height * len(f.lines)
        fg, bg, busy = _ink(page, ax0, ay0, ax1, ay1)
        st = max(2, round(f.size * .13)) if busy or f.overflow else 0
        for n, line in enumerate(f.lines):
            d.text((f.cx, f.top + (n + .5) * f.line_height), line, font=fo, fill=fg, anchor="mm", stroke_width=st, stroke_fill=bg)
        info[i] = dict(size=f.size, overflow=f.overflow, area=[ax0, ay0, ax1 - ax0, ay1 - ay0])
    for v in info:
        if v["area"]:
            v["area"] = [round(float(a), 1) for a in v["area"]]
    return im, info
