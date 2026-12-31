"""Finds, reads and removes text, in its own process so its memory is given back when it's done.

Reads a job file, prints one JSON line per finished step. Each page is written to disk before it's reported."""
from __future__ import annotations
import json, os, sys, traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image
from .files import compact


def say(**k):
    print(json.dumps(k, ensure_ascii=False), flush=True)


def save_masks(path: Path, **arrays):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.npz")
    packed = {}
    for k, a in arrays.items():                      # one bit a pixel: smaller and much faster to save
        packed[k + "_bits"], packed[k + "_shape"] = np.packbits(a, axis=-1), np.array(a.shape)
    np.savez_compressed(tmp, **packed)
    os.replace(tmp, path)


def save_png(path: Path, im: Image.Image):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    compact(im).save(tmp, "PNG", compress_level=2)
    os.replace(tmp, path)


def load_masks(path) -> dict:
    with np.load(path) as z:                         # closed again at once: Windows can't replace an open file
        if not any(k.endswith("_bits") for k in z.files):
            return {k: z[k] for k in z.files}        # saved by version 1.0
        return {k[:-5]: np.unpackbits(z[k], axis=-1, count=int(z[k[:-5] + "_shape"][-1])).astype(bool).reshape(z[k[:-5] + "_shape"]) for k in z.files if k.endswith("_bits")}


def stack(ms, shape):
    return np.array(ms, bool) if len(ms) else np.zeros((0, *shape), bool)


def ahead(fn, items: list, n=6, workers=3):
    """fn over items on a few threads, a little ahead of whoever is asking, in order."""
    with ThreadPoolExecutor(workers) as pool:
        waiting = deque()
        for i in items:
            waiting.append((i, pool.submit(fn, i)))
            if len(waiting) >= n:
                yield waiting.popleft()
        while waiting:
            yield waiting.popleft()


def picture(p) -> np.ndarray:
    return np.asarray(Image.open(p["src"]).convert("RGB"))


def trouble(p, e):
    traceback.print_exc()
    say(page=p["id"], error=f"This page couldn't be read ({type(e).__name__}).")
    p["stage"] = "bad"


def main(job: dict):
    from .vision import Detector, Reader, crop_for_reading, find, glyph_size
    from .clean import Lama, clean_page
    do = job.get("do", "both")
    todo = [p for p in job["pages"] if p["stage"] == "new"] if do != "read" else []
    if todo:
        det = Detector(job["gpu"]) if job.get("gpu") else Detector()
        say(gpu=bool(getattr(det, "gpu", False)))

        def finish(x):
            p, f, shape = x
            blocks = [dict(id=f"b{n}", kind=d["label"], box=[round(v) for v in d["box"]], bubble=d["bubble"], score=round(d["score"], 3), ja="", en="") for n, d in enumerate(f["items"], 1)]
            save_masks(Path(p["masks"]), text=stack([d["mask"] for d in f["items"]], shape), bubbles=stack([b["mask"] for b in f["bubbles"]], shape))
            return blocks
        saving = deque()
        with ThreadPoolExecutor(3) as pool:
            def report(least=0):
                while len(saving) > least:
                    p, r = saving.popleft()
                    try:
                        blocks = r.result()
                        say(page=p["id"], stage="found", blocks=blocks)
                        p.update(stage="found", blocks=blocks)
                    except Exception as e:
                        trouble(p, e)
            for p, got in ahead(picture, todo):
                try:
                    rgb = got.result()
                    saving.append((p, pool.submit(finish, (p, find(rgb, det, job.get("right_to_left", True)), rgb.shape[:2]))))
                except Exception as e:
                    report()
                    trouble(p, e)
                report(4)
            report()
        del det
    if do == "find":
        return
    todo = [p for p in job["pages"] if p["stage"] == "found"]
    if not todo:
        return
    reader = Reader() if any(p["blocks"] for p in todo) else None
    lama = Lama() if job.get("removal", "auto") == "auto" else None
    saver = ThreadPoolExecutor(2)
    for p, got in ahead(lambda p: (picture(p), load_masks(p["masks"])), todo, 3, 2):
        try:
            rgb, z = got.result()
            text, bubbles, blocks = z["text"], z["bubbles"], p["blocks"]
            items = [dict(label=b["kind"], box=b["box"], mask=m, bubble=b["bubble"], score=b["score"]) for b, m in zip(blocks, text)]
            for b, i, ja in zip(blocks, items, reader([crop_for_reading(rgb, n, items) for n in range(len(items))]) if items else []):
                b["ja"], b["glyph"] = ja, round(glyph_size(i, ja), 1)
            keep = [n for n, b in enumerate(blocks) if b["ja"]]          # nothing readable: leave the art alone
            blocks, items = [blocks[n] for n in keep], [items[n] for n in keep]
            cleaned, removed, _ = clean_page(rgb, items, list(bubbles), lama)
            art = saver.submit(save_png, Path(p["clean"]), Image.fromarray(cleaned))
            save_masks(Path(p["masks"]), text=stack([i["mask"] for i in items], rgb.shape[:2]), removed=stack(removed, rgb.shape[:2]), bubbles=bubbles)
            art.result()
            say(page=p["id"], stage="read", blocks=blocks)
        except Exception as e:
            trouble(p, e)


def region(job: dict):
    """One hand-drawn box: reads it, erases it, and reports the text. The page's files are updated in place."""
    import cv2
    from .vision import Reader, glyph_size
    from .clean import Lama, erase, removal_mask
    rgb = np.asarray(Image.open(job["src"]).convert("RGB"))
    H, W = rgb.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in job["box"])
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    crop = rgb[y0:y1, x0:x1]
    ja = Reader()([Image.fromarray(crop)])[0]
    g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    edge = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    t, _ = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    ink = g <= t if np.median(edge) > t else g > t
    mask = np.zeros((H, W), bool)
    mask[y0:y1, x0:x1] = ink
    z = load_masks(job["masks"])
    cleaned = np.asarray(Image.open(job["clean"]).convert("RGB")).copy()
    bub = z["bubbles"]
    n = max(range(len(bub)), key=lambda i: bub[i][y0:y1, x0:x1].mean(), default=None)
    if n is not None and bub[n][y0:y1, x0:x1].mean() < .6:
        n = None
    item = dict(label=job["kind"], mask=mask, box=[x0, y0, x1, y1], bubble=n)
    m = removal_mask(item, list(bub), H, cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))      # keeps speech bubbles and caption boxes whole
    erase(cleaned, m, Lama() if job.get("removal", "auto") == "auto" else None)
    save_png(Path(job["clean"]), Image.fromarray(cleaned))
    save_masks(Path(job["masks"]), text=np.concatenate([z["text"], mask[None]]), removed=np.concatenate([z["removed"], m[None]]), bubbles=bub)
    say(ja=ja, bubble=n, box=[x0, y0, x1, y1], glyph=round(glyph_size(dict(box=[x0, y0, x1, y1]), ja), 1))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    job = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    region(job) if job.get("region") else main(job)
    say(finished=True)
