"""Finds text, bubbles and panels (Koharu Layout HighRes) and reads the Japanese (Hayai OCR). Runs on the CPU, fully offline."""
from __future__ import annotations
import os, re
import cv2
import numpy as np
from PIL import Image
from .order import area, overlap, reading_order, share
from .paths import MODELS

NAMES = ["text", "sfx", "bubble", "panel", "bg"]
THRESHOLDS = np.array([.20, .30, .40, .40, 2.0])
RES = 1920
THREADS = min(8, os.cpu_count() or 4)


def _cuda(ort) -> bool:
    """Loads NVIDIA's libraries from models/cuda. False if there's no suitable card or driver."""
    folder = MODELS / "cuda"
    if not (folder / "cublas64_13.dll").exists() or "CUDAExecutionProvider" not in ort.get_available_providers():
        return False
    try:
        os.add_dll_directory(str(folder))
        ort.preload_dlls(cuda=True, cudnn=True, msvc=False, directory=str(folder))
        return True
    except Exception:
        return False


class Detector:
    """Uses the graphics card when asked to and possible, about 50 times faster; otherwise the processor."""

    def __init__(self, gpu: bool = False):
        import onnxruntime as ort
        self.gpu = False
        names = ("koharu-layout-highres.onnx", "koharu-layout-highres-mask-head.onnx")
        if gpu and _cuda(ort):
            try:
                o = ort.SessionOptions()
                o.log_severity_level = 4
                want = [("CUDAExecutionProvider", {"device_id": 0, "arena_extend_strategy": "kSameAsRequested", "cudnn_conv_algo_search": "HEURISTIC"}), "CPUExecutionProvider"]
                self.net, self.head = (ort.InferenceSession(str(MODELS / "layout" / n), o, providers=want) for n in names)
                self.gpu = "CUDAExecutionProvider" in self.net.get_providers()
                if self.gpu:
                    self(np.full((64, 48, 3), 255, np.uint8))        # a quick try-out, so trouble shows up here
                    return
            except Exception:
                self.gpu = False
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.log_severity_level = THREADS, 3
        o.enable_cpu_mem_arena = False       # otherwise memory creeps up page after page
        self.net, self.head = (ort.InferenceSession(str(MODELS / "layout" / n), o, providers=["CPUExecutionProvider"])
                               for n in names)

    def __call__(self, rgb: np.ndarray) -> list[dict]:
        h, w = rgb.shape[:2]
        k = RES / max(h, w)
        rh, rw = max(1, round(h * k)), max(1, round(w * k))
        # padded to a white square, not stretched: that's how the model was trained
        canvas = np.full((RES, RES, 3), 255, np.float32)
        canvas[:rh, :rw] = cv2.resize(rgb, (rw, rh), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        x = ((canvas / 255 - [.485, .456, .406]) / [.229, .224, .225]).astype(np.float32).transpose(2, 0, 1)[None]
        logits, boxes, feats, queries = self.net.run(["pred_logits", "pred_boxes", "spatial_features", "query_features"], {"pixel_values": x})
        p = 1 / (1 + np.exp(-logits[0].astype(np.float64)))
        best: dict[int, tuple[int, float]] = {}
        for f in np.argsort(-p.ravel())[:160]:
            q, label = divmod(int(f), 5)
            # one box can score as both speech and sound effect; speech wins only when it's reasonably sure
            if p[q, label] > THRESHOLDS[label] and (q not in best or (label == 0 and p[q, 0] > .35)):
                best[q] = (label, float(p[q, label]))
        if not best:
            return []
        qs = list(best)
        masks = self.head.run(None, {"spatial_features": feats, "query_features": queries[:, qs]})[0][0]
        side, out = max(h, w), []
        for q, m in zip(qs, masks):
            cx, cy, bw, bh = boxes[0, q] * side
            label, score = best[q]
            box = [float(max(0, cx - bw / 2)), float(max(0, cy - bh / 2)), float(min(w, cx + bw / 2)), float(min(h, cy + bh / 2))]
            if area(box) < 16:
                continue
            full = cv2.resize(m.astype(np.float32), (side, side), interpolation=cv2.INTER_LINEAR)[:h, :w] > 0
            out.append(dict(label=NAMES[label], score=score, box=box, mask=full))
        return _dedupe(out)


def _dedupe(found: list[dict]) -> list[dict]:
    kind = lambda d: "t" if d["label"] in ("text", "sfx") else d["label"]
    keep: list[dict] = []
    for d in sorted(found, key=lambda d: (d["label"] == "sfx", -d["score"])):
        if d["label"] != "panel" and any(kind(k) == kind(d) and overlap(k["box"], d["box"]) / max(1, min(area(k["box"]), area(d["box"]))) > .75 for k in keep):
            continue
        keep.append(d)
    return keep


class Reader:
    def __init__(self):
        os.environ["HAYAI_DISABLE_COMPILE"] = "1"
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        torch.set_num_threads(THREADS)
        from transformers import AutoModel, AutoProcessor, Siglip2VisionConfig
        # Hayai asks Hugging Face for this config by name; answer from disk so nothing goes online
        real = Siglip2VisionConfig.from_pretrained.__func__
        local = str(MODELS / "siglip2-config")
        Siglip2VisionConfig.from_pretrained = classmethod(lambda c, n, *a, **k: real(c, local if n == "google/siglip2-base-patch16-naflex" else n, *a, **k))
        self.torch, p = torch, str(MODELS / "hayai")
        self.model = AutoModel.from_pretrained(p, trust_remote_code=True, dtype=torch.float32).eval()
        self.proc = AutoProcessor.from_pretrained(p, trust_remote_code=True)

    def __call__(self, crops: list[Image.Image]) -> list[str]:
        with self.torch.inference_mode():
            return [tidy(self.model.ocr(c, self.proc, max_patches="auto", use_cuda_graph=False)) for c in crops]


def tidy(text: str) -> str:
    text = re.sub(r"\s+", "", text or "")
    text = re.sub(r"\.{2,}|・{3,}|…+", "……", text)
    return text.replace("!", "！").replace("?", "？")


def crop_for_reading(rgb: np.ndarray, i: int, items: list[dict], pad: int = 5) -> Image.Image:
    """One text on its own: neighbours that poke into its box are painted over."""
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = items[i]["box"]
    x0, y0, x1, y1 = int(max(0, x0 - pad)), int(max(0, y0 - pad)), int(min(w, x1 + pad)), int(min(h, y1 + pad))
    crop, own = rgb[y0:y1, x0:x1].copy(), items[i]["mask"][y0:y1, x0:x1]
    for j, o in enumerate(items):
        if j != i and overlap(o["box"], (x0, y0, x1, y1)) > 0:
            theirs = o["mask"][y0:y1, x0:x1]
            # lettering both texts claim goes to the surer one
            mine = own & ~(theirs if o["score"] > items[i]["score"] else np.zeros_like(own))
            other = cv2.dilate((theirs & ~mine).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
            other &= ~(cv2.dilate(mine.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
            # furigana belongs to this text, so only blank what lies in the other text's box
            ob = [int(v) for v in o["box"]]
            zone = np.zeros_like(other)
            zone[max(0, ob[1] - y0):max(0, ob[3] - y0), max(0, ob[0] - x0):max(0, ob[2] - x0)] = True
            crop[other & zone] = 255
    return Image.fromarray(crop)


def find(rgb: np.ndarray, detector: Detector, right_to_left=True) -> dict:
    """Blocks in reading order, with their masks and the bubbles they sit in."""
    ds = detector(rgb)
    items = [d for d in ds if d["label"] in ("text", "sfx")]
    bubbles = [d for d in ds if d["label"] == "bubble"]
    panels = [d["box"] for d in ds if d["label"] == "panel"]
    items = [items[i] for i in reading_order([d["box"] for d in items], panels, right_to_left)]
    for d in items:
        inside = [(share(d["box"], b["box"]), -area(b["box"]), n) for n, b in enumerate(bubbles)]
        n = max(inside)[2] if inside and max(inside)[0] > .6 else None
        if n is not None:
            x0, y0, x1, y1 = (int(v) for v in d["box"])
            if bubbles[n]["mask"][y0:y1, x0:x1].mean() < .55:
                n = None
        d["bubble"] = n
    return dict(items=items, bubbles=bubbles, panels=panels)


def glyph_size(item: dict, ja: str) -> float:
    """Roughly how large the Japanese was lettered, to letter shouts bigger than whispers."""
    n = len(re.sub(r"[…・。、！？!?.―ー]", "", ja)) + .5 * len(re.findall(r"[…・。、！？!?.―ー]", ja))
    x0, y0, x1, y1 = item["box"]
    return float(np.sqrt((x1 - x0) * (y1 - y0) / max(n, 1) / 1.35))
