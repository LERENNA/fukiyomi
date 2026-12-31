"""Fits English into speech bubbles of any shape."""
from __future__ import annotations
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
from PIL import ImageFont

FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
FACES = {"Comic Neue": "ComicNeue-Bold.ttf", "Comic Relief": "ComicRelief-Bold.ttf", "Patrick Hand": "PatrickHand-Regular.ttf", "Bangers": "Bangers-Regular.ttf"}
SPACING = 1.08


@lru_cache(maxsize=256)
def font(face: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / FACES.get(face, FACES["Comic Neue"])), size)


@dataclass
class Fit:
    size: int
    cx: float
    top: float
    line_height: float
    lines: list[str]
    overflow: bool = False


def words_of(text: str) -> list[str]:
    """Words that may be split across lines; punctuation never starts a line."""
    text = re.sub(r"\s+", " ", text.replace("…", "...")).strip()
    text = re.sub(r"(^|\s)(\.{2,}|[—–-]{1,2}|[\"“'‘(*]+)\s+(?=\w)", r"\1\2", text)
    text = re.sub(r"\s+([.,!?…:;)\"”*~♪♥]+)(?=\s|$)", r"\1", text)
    text = re.sub(r"(?<=[^\W\d_]{3}-)(?=[^\W\d_]{3})", "\u200b", text)      # Traitor-san may break at its hyphen
    return re.sub(r"([—–])(?=\w)", "\\1\u200b", text).replace("\u200b", " \u200b").split(" ") if text else []


def _break(widths: list[float], glue: list[float], space: float, room: list[float]) -> list[tuple[int, int]] | None:
    """The most even way to set the words on exactly len(room) lines."""
    n, m = len(widths), len(room)
    best = [[float("inf")] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    best[0][0] = 0
    for l in range(1, m + 1):
        for j in range(l, n + 1):
            w = 0.0
            for i in range(j - 1, l - 2, -1):
                w += widths[i] + (glue[i + 1] * space if i + 1 < j else 0)
                if w > room[l - 1]:
                    break
                if best[l - 1][i] < float("inf"):
                    cost = best[l - 1][i] + ((room[l - 1] - w) / max(room[l - 1], 1)) ** 2
                    if cost < best[l][j]:
                        best[l][j], back[l][j] = cost, i
    if best[m][n] == float("inf"):
        return None
    cuts, j = [], n
    for l in range(m, 0, -1):
        cuts.append((back[l][j], j))
        j = back[l][j]
    return cuts[::-1]


def _try(words, face, size, reach, cy, height, cx, max_lines=14) -> Fit | None:
    f = font(face, size)
    lh = size * SPACING
    clean = [w.lstrip("\u200b") for w in words]
    glue = [0.0 if w.startswith("\u200b") else 1.0 for w in words]
    widths = [f.getlength(w) for w in clean]
    space = f.getlength(" ")
    if max(widths) > reach.max() * 2:
        return None
    best = None
    for n in range(1, min(len(words), max_lines) + 1):
        top = cy - n * lh / 2
        if top < 0 or top + n * lh > height:
            break
        room = []
        for l in range(n):
            a, b = int(top + l * lh + size * .12), int(np.ceil(top + (l + 1) * lh - size * .1))
            room.append(2 * float(reach[max(a, 0):max(b, a + 1)].min()))
        if min(room) <= 0:
            continue
        cuts = _break(widths, glue, space, room)
        if cuts:
            lines = []
            for i, j in cuts:
                s = ""
                for k in range(i, j):
                    s += (" " if k > i and glue[k] else "") + clean[k]
                lines.append(s)
            used = [f.getlength(x) for x in lines]
            cost = sum((r - u) ** 2 for r, u in zip(room, used)) / sum(r * r for r in room) + .02 * n
            if best is None or cost < best[0]:
                best = (cost, Fit(size, cx, top, lh, lines))
    return best[1] if best else None


def fit(text: str, room: np.ndarray, anchor: tuple[float, float], lo: int, hi: int, face: str = "Comic Neue", words: list[str] | None = None) -> Fit | None:
    """The largest neat setting of `text` inside the True area of `room`."""
    words = words or words_of(text)
    if not words or not room.any():
        return None
    ys, xs = np.where(room)
    x0, y0, x1, y1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    r = np.pad(room[y0:y1, x0:x1], 1)
    H, W = r.shape
    dist = cv2.distanceTransform(r.astype(np.uint8), cv2.DIST_L2, 5)
    peak = np.unravel_index(int(np.argmax(dist)), dist.shape)
    ax, ay = min(max(anchor[0] - x0 + 1, 1), W - 2), min(max(anchor[1] - y0 + 1, 1), H - 2)
    centroid = (float(np.where(r)[1].mean()), float(np.where(r)[0].mean()))
    centres = [centroid, ((ax + centroid[0]) / 2, (ay + centroid[1]) / 2), (float(peak[1]), float(peak[0])), (ax, ay)]
    reaches = []
    for cx, cy in centres:
        c = int(cx)
        left = np.where(r[:, :c + 1].all(1), c + 1, np.argmin(r[:, :c + 1][:, ::-1], axis=1))
        right = np.where(r[:, c:].all(1), W - c, np.argmin(r[:, c:], axis=1))
        reaches.append(np.minimum(left, right).astype(np.float32))

    def at(size):
        for (cx, cy), reach in zip(centres, reaches):
            f = _try(words, face, size, reach, cy, H, cx)
            if f:
                f.cx += x0 - 1
                f.top += y0 - 1
                return f
        return None

    low, high, found = lo, hi, None
    while low <= high:                           # near enough monotonic, then nudged up below
        mid = (low + high) // 2
        f = at(mid)
        if f:
            found, low = f, mid + 1
        else:
            high = mid - 1
    for s in (low + 1, low + 2):
        if found and s <= hi and (f := at(s)):
            found = f
    return found


def fit_or_spill(text, room, anchor, lo, hi, face="Comic Neue") -> Fit | None:
    """Like fit, but always answers: a block that can't fit is set small and marked as overflowing."""
    f = fit(text, room, anchor, lo, hi, face)
    if f:
        return f
    words = words_of(text)
    if not words:
        return None
    # as a last resort, break stutters and other hyphenated words: S-S-S-/SORRY!
    broken = [("\u200b" if i else "") + x for w in words for i, x in enumerate(re.findall(r"[^-]*-+|[^-]+$", w) or [w])]
    broken = [w.replace("\u200b\u200b", "\u200b") for w in broken]
    if len(broken) > len(words) and (f := fit(text, room, anchor, lo, hi, face, broken)):
        return f
    size = max(lo - 1, 8)
    fo = font(face, size)
    ys, xs = np.where(room) if room.any() else (np.array([anchor[1]]), np.array([anchor[0]]))
    width = max(float(np.ptp(xs)) + 1, max(fo.getlength(w.lstrip("\u200b")) for w in words))
    lines, cur = [], ""
    for w in words:
        glued = w.startswith("\u200b")
        w = w.lstrip("\u200b")
        t = cur + ("" if glued or not cur else " ") + w
        if cur and fo.getlength(t) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    lines.append(cur)
    lh = size * SPACING
    H, W = room.shape
    half = max(fo.getlength(l) for l in lines) / 2
    cx = float(np.clip((xs.min() + xs.max()) / 2, half, max(half, W - half)))
    cy = (ys.min() + ys.max()) / 2
    top = float(np.clip(cy - lh * len(lines) / 2, 0, max(0, H - lh * len(lines))))
    tall = lh * len(lines) > np.ptp(ys) + 1 + size * .3
    wide = 2 * half > np.ptp(xs) + 1 + size * .3
    return Fit(size, cx, top, lh, lines, overflow=bool(tall or wide))
