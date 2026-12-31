"""Talks to the language models: local ones through LM Studio, and optional online ones the user turns on."""
from __future__ import annotations
import base64, io, json, os, re, shutil, subprocess, time, uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable
import requests
from PIL import Image


class ModelError(Exception):
    """Something the user should know about, in plain words. `code` lets the app offer the right button."""

    def __init__(self, message: str, code: str = "model"):
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


@dataclass
class Model:
    id: str
    name: str
    kind: str                       # lmstudio | plamo | claude | openai
    key: str
    tagline: str
    good_for: str
    speed: str
    quality: int                    # 1-5, from our tests
    thinking: bool = False
    sees_page: bool = True
    online: bool = False
    size_gb: float = 0
    vram_gb: float = 0              # graphics memory it takes in use, measured
    tested: bool = True
    cost: str = "Free"
    installed: bool = True
    load: list[str] = field(default_factory=list)


GEMMA = ["--gpu", "max", "-c", "8192", "--parallel", "1"]
CATALOGUE = [
    Model("gemma-careful", "Gemma 4 31B, careful", "lmstudio", "gemma-4-31b-it-qat", "Best quality",
          "Whole chapters you want to read properly. It thinks about each page first, so it catches jokes, tone and sound effects the others miss.",
          "13–29 seconds a page", 5, thinking=True, size_gb=18.9, vram_gb=20.0, load=GEMMA),
    Model("gemma-fast", "Gemma 4 31B, fast", "lmstudio", "gemma-4-31b-it-qat", "Fast and very good",
          "Reading something right away, or a big backlog. Nearly as good, with the odd slip in short exclamations and jokes.",
          "2–10 seconds a page", 4, size_gb=18.9, vram_gb=20.0, load=GEMMA),
    Model("gemma26-fast", "Gemma 4 26B", "lmstudio", "gemma-4-26b-a4b-it-qat", "Fastest good one",
          "Whole volumes and big backlogs. Natural dialogue, close to the 31B, with a few more slips in short lines. Fits cards with about 20 GB.",
          "1–2 seconds a page", 4, size_gb=15.6, vram_gb=17.0, load=GEMMA),
    Model("gemma12-fast", "Gemma 4 12B", "lmstudio", "gemma-4-12b-it-qat", "For smaller cards",
          "Cards with about 12 GB. Easy to follow, but stiffer, and it makes more mistakes with sound effects and jokes. Check important pages.",
          "1–5 seconds a page", 3, size_gb=7.2, vram_gb=8.7, load=GEMMA),
    Model("gemma4b-fast", "Gemma 4 E4B", "lmstudio", "gemma-4-e4b-it-qat", "For 8 GB cards",
          "Everyday reading on an ordinary gaming PC. The dialogue is easy to follow, but it can miss a joke or who is meant.",
          "1–5 seconds a page", 3, size_gb=6.1, vram_gb=4.6, load=GEMMA),
    Model("gemma2b-fast", "Gemma 4 E2B", "lmstudio", "gemma-4-e2b-it-qat", "For 6 GB cards",
          "Getting the gist on a small card. It sometimes says the opposite of what was meant, so don't rely on details.",
          "About 1 second a page", 2, size_gb=4.3, vram_gb=3.3, load=GEMMA),
    Model("qwen", "Qwen4 35B", "lmstudio", "qwen4-35b-a3b-uncensored", "If it's already loaded",
          "Sharing one model with your other projects. Dialogue is natural, but names and sound effects need checking.",
          "23–42 seconds a page", 3, thinking=True, size_gb=39.5),
    Model("plamo", "PLaMo 3 Translate 8B", "plamo", "plamo-3-translate-8b", "Rough drafts",
          "A quick idea of what's going on. It translates one bubble at a time, so it loses track of who is speaking.",
          "About 1 second a page", 2, sees_page=False, size_gb=5.3, load=["--gpu", "max", "-c", "8192", "--parallel", "1"]),
    Model("claude-opus", "Claude Opus 5.6", "claude", "claude-opus-5-6", "Online, top quality",
          "Difficult text, wordplay and old-fashioned speech. Your page pictures and text are sent to Anthropic.",
          "Not timed here", 5, online=True, tested=False, cost="Roughly 4 cents a page"),
    Model("claude-sonnet", "Claude Sonnet 5.6", "claude", "claude-sonnet-5-6", "Online, balanced",
          "Good quality without using your graphics card. Your page pictures and text are sent to Anthropic.",
          "Not timed here", 4, online=True, tested=False, cost="Roughly 2 cents a page"),
    Model("claude-haiku", "Claude Haiku 5.5", "claude", "claude-haiku-5-5", "Online, cheapest",
          "Large amounts at very low cost. Expect more mistakes. Your page pictures and text are sent to Anthropic.",
          "Not timed here", 3, online=True, tested=False, cost="Well under 1 cent a page"),
]


def _run(args, timeout=30) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags, encoding="utf-8", errors="replace")


def crowded(vram_gb: float, free: int) -> bool:
    """Whether other apps leave too little graphics memory for full speed. Gemma 4 31B (18.9 GB) ran at full speed with
    20.7 GB free and at half speed with 19.9. Putting part of it in normal memory was no faster, so it's loaded whole anyway."""
    return 0 < free < vram_gb * 1024


class LMStudio:
    """Loads one big model at a time, and puts back whatever was loaded before."""

    def __init__(self, base="http://127.0.0.1:1234", mark: Path | None = None):
        self.base, self.mark = base, mark             # mark: a small file naming the model we loaded, so a crash doesn't leave it running
        self.exe = shutil.which("lms") or str(Path.home() / ".lmstudio" / "bin" / "lms.exe")
        self.qwen_loader = Path.home() / "qwen4-loader" / "Load Qwen4.cmd"
        self.light = False                           # leave about 2 GB of graphics memory for other apps, at half the speed
        self.crowded = False                         # the card was nearly full when we loaded
        self.previous: list[str] | None = None
        self._mine: str | None = None

    @property
    def mine(self) -> str | None:
        """The model we loaded, if it's still ours to unload."""
        return self._mine

    @mine.setter
    def mine(self, key: str | None):
        self._mine = key
        if self.mark:
            try:
                self.mark.write_text(key, "utf-8") if key else self.mark.unlink(missing_ok=True)
            except OSError:
                pass

    def adopt(self):
        """After a crash: takes back the model we had loaded, so it gets unloaded like any other time."""
        if self.mark and self.mark.exists():
            key = self.mark.read_text("utf-8").strip()
            self.mine = key if any(m.get("modelKey") == key for m in self.loaded()) else None

    def _json(self, *a):
        if not Path(self.exe).exists():
            raise ModelError("LM Studio isn't installed on this PC, so local models can't run. Install it from lmstudio.ai, open it once, then try again.", "no-lmstudio")
        try:
            r = _run([self.exe, *a, "--json"])
            return json.loads(r.stdout[r.stdout.index("["):])
        except (ValueError, subprocess.TimeoutExpired) as e:
            raise ModelError("LM Studio isn't answering. Open LM Studio, wait a moment, then try again.", "lmstudio-off") from e

    def check(self, model: Model):
        """Says what's missing before any work starts, instead of minutes into it."""
        if not any(m["modelKey"] == model.key for m in self.installed()):
            raise ModelError(f"{model.name.split(',')[0]} isn't on this PC yet. Open Settings, then Open setup to download it, or pick another translator.", "not-installed")

    def installed(self) -> list[dict]:
        return [m for m in self._json("ls") if m.get("type") == "llm"]

    def loaded(self) -> list[dict]:
        return [m for m in self._json("ps") if m.get("type", "llm") == "llm"]

    def server(self):
        try:
            requests.get(self.base + "/v1/models", timeout=4)
        except requests.RequestException:
            _run([self.exe, "server", "start", "--port", "1234"], 60)
            for _ in range(20):
                try:
                    requests.get(self.base + "/v1/models", timeout=2)
                    return
                except requests.RequestException:
                    time.sleep(.5)
            raise ModelError("LM Studio's server didn't start. Open LM Studio, turn on its local server (Developer tab), then try again.", "lmstudio-off")

    def _busy(self) -> bool:
        return any(str(m.get("status", "idle")).lower() not in ("idle", "loaded") or m.get("queued", 0) for m in self.loaded())

    def ensure(self, model: Model, say: Callable[[str], None] = lambda s: None, cancelled: Callable[[], bool] = lambda: False) -> str:
        """Makes sure `model` is loaded and returns the name to ask for."""
        if not Path(self.exe).exists():
            self._json("ps")                         # says that LM Studio is missing
        self.server()
        now = self.loaded()
        for m in now:
            if model.key in (m.get("modelKey"), m.get("identifier")):
                return m.get("identifier") or model.key
        self.check(model)
        if now:
            self.clear(say, cancelled)
        say(f"Loading {model.name.split(',')[0]}")
        self.crowded = crowded(model.vram_gb or model.size_gb * 1.06, free_vram())
        self._load(model.key, ["0.9" if self.light and o == "max" else o for o in model.load])
        for m in self.loaded():
            if m.get("modelKey") == model.key:
                self.mine = model.key
                return m.get("identifier") or model.key
        raise ModelError(f"{model.name.split(',')[0]} didn't fit in memory. Close games, browsers with many tabs or other heavy apps, then try again.", "memory")

    def clear(self, say=lambda s: None, cancelled=lambda: False):
        """Empties the graphics card, remembering what someone else had loaded and never cutting off an answer."""
        now = self.loaded()
        if not now:
            return
        others = [m for m in now if m["modelKey"] != self.mine]
        if others and self.previous is None:
            self.previous = [m["modelKey"] for m in others]
        quiet = 0
        while others and quiet < 4:                  # another program may be halfway through an answer
            if cancelled():
                raise Cancelled
            quiet = 0 if self._busy() else quiet + 1
            if not quiet:
                say(f"Waiting for another program to finish with {others[0].get('displayName') or others[0]['modelKey']}")
            time.sleep(1)
        say("Making room on the graphics card")
        _run([self.exe, "unload", "--all"], 60)
        self.mine = None

    def goodbye(self):
        """The app is closing: free the card without keeping the app waiting."""
        if not self.mine:
            return
        steps = [f'"{self.exe}" unload "{self.mine}"']
        for k in self.previous or []:
            steps.append(f'call "{self.qwen_loader}" /nopause' if k.startswith("qwen4-35b") and self.qwen_loader.exists() else f'"{self.exe}" load "{k}" --yes')
        subprocess.Popen(f'cmd /s /c "{" & ".join(steps)}"', creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.mine = self.previous = None

    def _load(self, key: str, options: list[str]):
        if key.startswith("qwen4-35b") and self.qwen_loader.exists():
            _run(["cmd", "/c", str(self.qwen_loader), "/nopause"], 240)
            return
        if options and self._load_lean(key, options):
            return
        r = _run([self.exe, "load", key, *options, "--yes"], 300)
        if r.returncode and "max" in options:      # nearly fits: keep a few layers in normal memory
            _run([self.exe, "unload", "--all"], 60)
            _run([self.exe, "load", key, *["0.85" if o == "max" else o for o in options], "--yes"], 300)

    def _load_lean(self, key: str, options: list[str]) -> bool:
        """Loads with settings that apply to this one load and that `lms load` can't pass. LM Studio normally keeps a copy of
        the file and up to 32 snapshots of the conversation in normal memory. Every page is a fresh question, so they only
        cost: Gemma took 17-20 GB of normal memory, enough to make the PC swap to disk, and takes 2 GB this way."""
        from websockets.sync.client import connect
        o = dict(zip(options[::2], options[1::2]))
        lean = {"--ctx-checkpoints": "0", "--cache-ram": "0", "--load-mode": "dio"}
        gpu = o.get("--gpu", "max")
        fields = {"llm.load.contextLength": int(o.get("-c", 8192)), "llm.load.numParallelSessions": int(o.get("--parallel", 1)),
                  "llm.load.llama.acceleration.offloadRatio": {"max": "max", "off": 0}.get(gpu) if gpu in ("max", "off") else float(gpu),
                  "llm.load.llama.argumentsOverride": dict(enabled=True, disabledParameters=list(lean), overrideParameters=[dict(key=k, value=v) for k, v in lean.items()], excludeAllConfig=False)}
        try:
            with connect(self.base.replace("http", "ws", 1) + "/llm", max_size=None, open_timeout=10) as w:
                w.send(json.dumps(dict(authVersion=1, clientIdentifier=str(uuid.uuid4()), clientPasskey=str(uuid.uuid4()))))
                if not json.loads(w.recv(timeout=10)).get("success"):
                    return False
                w.send(json.dumps(dict(type="channelCreate", endpoint="loadModel", channelId=1, creationParameter=dict(modelKey=key, identifier=key, loadConfigStack=dict(layers=[
                    dict(layerName="apiOverride", config=dict(fields=[dict(key=k, value=v) for k, v in fields.items()]))])))))
                while True:
                    m = json.loads(w.recv(timeout=180))
                    kind = m.get("message", {}).get("type") or m.get("type")
                    if kind == "success":
                        return True
                    if kind in ("error", "channelError", "channelClose"):
                        print("lean load refused:", json.dumps(m)[:600], flush=True)
                        return False
        except Exception as e:                       # a different LM Studio version, perhaps: the ordinary way still works
            print(f"lean load failed: {type(e).__name__}: {e}", flush=True)
            return False

    def restore(self, say=lambda s: None):
        """Puts back the model that was loaded before we needed the room."""
        before, self.previous = self.previous, None
        if not before:
            return
        if set(before) == {m.get("modelKey") for m in self.loaded()}:
            return
        say("Putting back the model that was loaded before")
        _run([self.exe, "unload", "--all"], 60)
        self.mine = None
        for k in before:
            self._load(k, [])


def picture(im: Image.Image, side=1280) -> str:
    im = im.convert("RGB")
    im.thumbnail((side, side))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return base64.b64encode(b.getvalue()).decode()


class Chat:
    """One model, ready to answer. `ask` returns text; with a schema, JSON text."""

    def __init__(self, model: Model, name: str, base="http://127.0.0.1:1234/v1", key: str | None = None, cancelled: Callable[[], bool] = lambda: False):
        self.model, self.name, self.base, self.key, self.cancelled = model, name, base, key, cancelled
        self.tokens_in = self.tokens_out = 0

    def ask(self, system: str, text: str, image: Image.Image | None = None, schema: dict | None = None, max_tokens=6000, temperature=.3, thinking: bool | None = None, turns: list[dict] | None = None) -> str:
        if self.model.kind == "claude":
            return self._claude(system, text, image, schema, max_tokens)
        content: list | str = text
        if image is not None and self.model.sees_page:
            content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + picture(image)}}, {"type": "text", "text": text}]
        body = dict(model=self.name, stream=True, stream_options={"include_usage": True}, temperature=temperature, max_tokens=max_tokens,
                    messages=[{"role": "system", "content": system}, *(turns or []), {"role": "user", "content": content}])
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        if self.model.kind == "lmstudio" and not (self.model.thinking if thinking is None else thinking):
            body["reasoning_effort"] = "none"
        if self.model.kind == "plamo":
            body["stop"] = ["<|plamo:tag|>", "<|plamo:bos|>"]
        out = []
        try:
            with requests.post(self.base.rstrip("/") + "/chat/completions", json=body, stream=True, timeout=(10, 240), headers={"Authorization": f"Bearer {self.key}"} if self.key else {}) as r:
                if r.status_code >= 400:
                    raise self._explain(r.status_code, r.text[:600])
                for line in r.iter_lines():
                    if self.cancelled():
                        raise Cancelled
                    if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                        continue
                    d = json.loads(line[5:])
                    if d.get("error"):
                        raise self._explain(500, json.dumps(d["error"]))
                    if d.get("usage"):
                        self.tokens_in += d["usage"].get("prompt_tokens", 0)
                        self.tokens_out += d["usage"].get("completion_tokens", 0)
                    for c in d.get("choices", []):
                        out.append((c.get("delta") or {}).get("content") or "")
        except requests.Timeout as e:
            raise ModelError("The model stopped answering. Your PC may be low on memory: close heavy apps and try again.", "timeout") from e
        except requests.RequestException as e:
            raise ModelError("Lost the connection to the model. Check that LM Studio is still open." if not self.model.online else "Couldn't reach the online service. Check your internet connection.", "lmstudio-off") from e
        return "".join(out)

    def _explain(self, code: int, text: str) -> ModelError:
        low = text.lower()
        if any(w in low for w in ("out of memory", "failed to allocate", "vram", "insufficient")):
            return ModelError("The graphics card ran out of memory. Close games or heavy apps, then press Retry.", "memory")
        if "no models loaded" in low or "not loaded" in low or "model_not_found" in low:
            return ModelError("The model isn't loaded in LM Studio any more. Press Retry to load it again.", "not-loaded")
        if code in (401, 403):
            return ModelError("That service didn't accept your key. Check it in Settings.", "key")
        if code == 429:
            return ModelError("The online service says you've sent too much for now. Wait a minute, then press Retry.", "limit")
        if "context" in low and ("length" in low or "exceed" in low or "overflow" in low):
            return ModelError("This page has more text than the model can take at once.", "context")
        return ModelError(f"The model couldn't answer (error {code}).", "model")

    def _claude(self, system, text, image, schema, max_tokens) -> str:
        import anthropic
        if not self.key:
            raise ModelError("Add your Anthropic key in Settings to use Claude.", "key")
        content: list = [{"type": "text", "text": text}]
        if image is not None:
            content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": picture(image, 1568)}})
        extra = {"output_config": {"format": {"type": "json_schema", "schema": schema}}} if schema else {}
        try:
            r = anthropic.Anthropic(api_key=self.key, timeout=240).messages.create(model=self.name, max_tokens=max(max_tokens, 8000), system=system, messages=[{"role": "user", "content": content}], **extra)
        except anthropic.AuthenticationError as e:
            raise ModelError("Anthropic didn't accept your key. Check it in Settings.", "key") from e
        except anthropic.RateLimitError as e:
            raise ModelError("Anthropic says you've sent too much for now. Wait a minute, then press Retry.", "limit") from e
        except anthropic.APIConnectionError as e:
            raise ModelError("Couldn't reach Anthropic. Check your internet connection.", "offline") from e
        except anthropic.APIStatusError as e:
            raise ModelError("Anthropic couldn't handle this page: " + (e.message if len(e.message) < 200 else f"error {e.status_code}"), "model") from e
        self.tokens_in += r.usage.input_tokens
        self.tokens_out += r.usage.output_tokens
        if self.cancelled():
            raise Cancelled
        if r.stop_reason == "refusal":
            raise ModelError("Claude declined to translate this page. Try a local model for it.", "refusal")
        return "".join(b.text for b in r.content if b.type == "text")


def catalogue(studio: LMStudio | None, custom: dict | None = None) -> list[dict]:
    """Every model the user can pick, tested ones first, then anything else they have in LM Studio."""
    have: dict[str, dict] = {}
    if studio:
        try:
            have = {m["modelKey"]: m for m in studio.installed()}
        except ModelError:
            pass
    out = []
    for m in CATALOGUE:
        d = asdict(m)
        d["installed"] = m.online or m.key in have
        out.append(d)
    known = {m.key for m in CATALOGUE}
    for k, m in have.items():
        if k not in known:
            out.append(asdict(Model("lm:" + k, m.get("displayName") or k, "lmstudio", k, "From your LM Studio", "Anything you'd like to try. I haven't tested this one on manga.",
                                    "Unknown", 0, sees_page=bool(m.get("vision")), size_gb=round(m.get("sizeBytes", 0) / 1e9, 1), tested=False, load=GEMMA)))
    if custom and custom.get("base") and custom.get("model"):
        local = re.match(r"https?://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)", custom["base"])
        out.append(asdict(Model("custom", custom.get("name") or custom["model"], "openai", custom["model"], "Your own service", "Any OpenAI-compatible service, such as DeepSeek, Gemini or OpenRouter." + ("" if local else " Your page pictures and text are sent to it."),
                                "Unknown", 0, online=not local, sees_page=bool(custom.get("vision")), tested=False, cost="See its price list" if not local else "Free")))
    return out


def free_vram() -> int:
    """Free graphics memory in MB on the NVIDIA card, or 0 if there isn't one."""
    try:
        return max(int(x) for x in _run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], 10).stdout.split())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0
