"""Writes mangatl/parts.json: every file the setup downloads, pinned to an exact version. Run it to move to newer versions, then test."""
import hashlib, json
from pathlib import Path
import requests

def hf(repo, files, where, rev=None):
    rev = rev or requests.get(f"https://huggingface.co/api/models/{repo}", timeout=30).json()["sha"]
    tree = {x["path"]: x for x in requests.get(f"https://huggingface.co/api/models/{repo}/tree/{rev}?recursive=true", timeout=30).json()}
    out = []
    for name, to in files.items():
        x, url = tree[name], f"https://huggingface.co/{repo}/resolve/{rev}/{name}"
        sha = x["lfs"]["oid"] if x.get("lfs") else hashlib.sha256(requests.get(url, timeout=60).content).hexdigest()
        out.append({"url": url, "size": x["size"], "sha256": sha, "to": to, "in": where})
    return out

def wheel(name, version, marker):
    u = next(u for u in requests.get(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30).json()["urls"] if u["filename"].endswith("win_amd64.whl"))
    return {"url": u["url"], "size": u["size"], "sha256": u["digests"]["sha256"], "to": "cuda", "in": "app", "unpack": ".dll", "marker": marker}

def gemma(repo, model, eyes):                          # LM Studio only sees the picture part if its name starts with mmproj
    d = f"{repo}/"
    return hf(repo, {eyes: d + (eyes if eyes.startswith("mmproj") else "mmproj-" + eyes.replace("-mmproj", "")), model: d + model}, "lmstudio")      # eyes first: the model shows up in LM Studio as soon as its own file is there

HAYAI = ["config.json", "configuration_hayai.py", "model.safetensors", "modeling_hayai.py", "preprocessor_config.json", "processing_hayai.py", "processor_config.json", "tokenizer.json", "tokenizer_config.json"]
if __name__ == "__main__":
    P = {
        "finder": dict(name="Text finder", files=hf("perennialtech/koharu-layout-highres-onnx", {n: "layout/" + n for n in ("config.json", "koharu-layout-highres.onnx", "koharu-layout-highres-mask-head.onnx")}, "app")),
        "reader": dict(name="Japanese reader", files=hf("JustANormalTinkerer/hayai-ocr-v2.7-supernova", {n: "hayai/" + n for n in HAYAI}, "app") + hf("google/siglip2-base-patch16-naflex", {"config.json": "siglip2-config/config.json"}, "app")),
        "eraser": dict(name="Text eraser", files=hf("mayocream/lama-manga", {"lama-manga.safetensors": "lama/lama-manga.safetensors"}, "app")),
        "gemma31": dict(name="Gemma 4 31B", files=gemma("google/gemma-4-31B-it-qat-q4_0-gguf", "gemma-4-31B_q4_0-it.gguf", "gemma-4-31B-it-mmproj.gguf")),
        "gemma26": dict(name="Gemma 4 26B", files=gemma("google/gemma-4-26B-A4B-it-qat-q4_0-gguf", "gemma-4-26B_q4_0-it.gguf", "gemma-4-26B-it-mmproj.gguf")),
        "gemma12": dict(name="Gemma 4 12B", files=gemma("google/gemma-4-12B-it-qat-q4_0-gguf", "gemma-4-12b-it-qat-q4_0.gguf", "mmproj-gemma-4-12b-it-qat-q4_0.gguf")),
        "gemma4b": dict(name="Gemma 4 E4B", files=gemma("google/gemma-4-E4B-it-qat-q4_0-gguf", "gemma-4-E4B_q4_0-it.gguf", "gemma-4-E4B-it-mmproj.gguf")),
        "gemma2b": dict(name="Gemma 4 E2B", files=gemma("google/gemma-4-E2B-it-qat-q4_0-gguf", "gemma-4-E2B_q4_0-it.gguf", "gemma-4-E2B-it-mmproj.gguf")),
        "cuda": dict(name="NVIDIA speed-up", files=[wheel("nvidia-cublas", "13.11.0.59", "cublas64_13.dll"), wheel("nvidia-cudnn-cu13", "9.29.0.40", "cudnn64_9.dll"), wheel("nvidia-cufft", "12.5.0.65", "cufft64_12.dll"), wheel("nvidia-cuda-runtime", "13.5.76", "cudart64_13.dll"), wheel("nvidia-nvjitlink", "13.5.79", "nvJitLink_130_0.dll")]),
    }
    Path(__file__).with_name("mangatl").joinpath("parts.json").write_text(json.dumps(P, indent=1), "utf-8")
    for k, p in P.items(): print(k, round(sum(f["size"] for f in p["files"]) / 1e6), "MB", [Path(f["to"]).name for f in p["files"]][:4])
