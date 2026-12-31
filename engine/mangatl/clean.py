"""Removes the Japanese: a plain fill where the background is plain, LaMa (manga) where there's art."""
from __future__ import annotations
import cv2
import numpy as np
from .paths import MODELS
from .vision import THREADS


def grow(mask: np.ndarray, r: int) -> np.ndarray:
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0 if r > 0 else mask.copy()


class Lama:
    """Loaded the first time it's needed."""
    model = None

    def __call__(self, rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
        import torch
        if self.model is None:
            torch.set_num_threads(THREADS)
            from .lama import load
            self.model = load(MODELS / "lama" / "lama-manga.safetensors")
        h, w = rgb.shape[:2]
        ph, pw = -h % 8, -w % 8
        im = np.pad(rgb, ((0, ph), (0, pw), (0, 0)), mode="symmetric")
        m = np.pad(mask, ((0, ph), (0, pw)), mode="symmetric")
        with torch.inference_mode():
            out = self.model(torch.from_numpy(im.astype(np.float32) / 255).permute(2, 0, 1)[None], torch.from_numpy(m.astype(np.float32))[None, None])
        return np.clip(out[0].permute(1, 2, 0).numpy()[:h, :w] * 255, 0, 255).astype(np.uint8)


def whole_strokes(item: dict, gray: np.ndarray) -> np.ndarray:
    """Brush lettering is often outlined with a gap; take in the rest of any black stroke that's mostly covered."""
    mask = item["mask"].copy()
    x0, y0, x1, y1 = (int(v) for v in item["box"])
    x0, y0, x1, y1 = max(0, x0 - 6), max(0, y0 - 6), x1 + 6, y1 + 6
    part, m = gray[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    if not m.any() or np.median(part[m]) > 70:
        return mask
    dark = (part < 60).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))      # drop hair and speed lines that touch it
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark)
    covered = np.bincount(lab[m], minlength=n)
    for i in range(1, n):
        if covered[i] > .4 * stats[i, cv2.CC_STAT_AREA]:
            m |= lab == i
    return mask


def removal_mask(item: dict, bubbles: list[np.ndarray], h: int, gray: np.ndarray | None = None) -> np.ndarray:
    """What to erase: the lettering and its halo, but never a bubble's outline."""
    sfx = item["label"] == "sfx"
    if sfx and gray is not None:
        item = {**item, "mask": whole_strokes(item, gray)}
    m = grow(item["mask"], max(3, round(h * (.0075 if sfx else .0028))))
    for n, b in enumerate(bubbles):
        if sfx and item.get("bubble") != n:
            m &= ~grow(b, 4)                     # a sound effect behind a bubble stops at its edge
        elif item.get("bubble") == n:
            b8 = b.astype(np.uint8)
            edge = grow(b, 3) & ~(cv2.erode(b8, np.ones((7, 7), np.uint8)) > 0)
            m &= ~(edge & ~item["mask"])
    return m


def erase(img: np.ndarray, mask: np.ndarray, lama: Lama | None, context: int = 160, cap: int = 1280) -> str:
    """Erases `mask` from img in place. Without LaMa, always fills plainly."""
    ys, xs = np.where(mask)
    if not len(ys):
        return "none"
    H, W = mask.shape
    ring = grow(mask, 4) & ~grow(mask, 1)
    px = img[ring].astype(np.int16)
    if not len(px):
        return "none"
    med = np.median(px, axis=0)
    if lama is None or (np.abs(px - med).max(1) < 16).mean() > .995:
        img[mask] = med
        return "fill"
    y0, y1 = max(0, ys.min() - context), min(H, ys.max() + 1 + context)
    x0, x1 = max(0, xs.min() - context), min(W, xs.max() + 1 + context)
    crop, m = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    k = cap / max(crop.shape[:2])
    if k < 1:
        size = (round(crop.shape[1] * k), round(crop.shape[0] * k))
        r = lama(cv2.resize(crop, size, interpolation=cv2.INTER_AREA), cv2.resize(m.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0)
        r = cv2.resize(r, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_CUBIC)
    else:
        r = lama(crop, m)
    soft = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 1.2)[..., None]
    soft = np.maximum(soft, m[..., None])
    img[y0:y1, x0:x1] = (r * soft + crop * (1 - soft)).astype(np.uint8)
    return "lama"


def clean_page(rgb: np.ndarray, items: list[dict], bubbles: list[np.ndarray], lama: Lama | None) -> tuple[np.ndarray, list[np.ndarray], list[str]]:
    out, masks, how = rgb.copy(), [], []
    # plain fills first, so LaMa never sees lettering it might copy
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    todo = [removal_mask(i, bubbles, rgb.shape[0], gray) for i in items]
    waiting = []
    for n, m in enumerate(todo):
        ring = grow(m, 4) & ~grow(m, 1)
        px = rgb[ring].astype(np.int16)
        # a big sound effect often crosses a panel border, which a plain fill would wipe out
        plain = len(px) and (np.abs(px - np.median(px, axis=0)).max(1) < 16).mean() > (.995 if items[n]["label"] == "sfx" else .94)
        how.append(erase(out, m, None) if plain else "wait")
        if not plain:
            waiting.append(n)
    for n in sorted(waiting, key=lambda n: int(todo[n].sum())):
        how[n] = erase(out, todo[n], lama)
    return out, todo, how
