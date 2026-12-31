"""First-time setup: what this PC has, which translator suits it, and downloading what's missing.

Every file is pinned to an exact version and checked against its SHA-256, so a broken or swapped file is never used.
Downloads continue where they stopped, even after a restart. The list is in parts.json,
written by freeze_parts.py."""
from __future__ import annotations
import ctypes, hashlib, json, os, shutil, sys, threading, time, zipfile
from pathlib import Path
import requests
from .llm import _run
from .paths import DATA, MODELS

PARTS = json.loads((Path(__file__).parent / "parts.json").read_text("utf-8")) if (Path(__file__).parent / "parts.json").exists() else {}
BLOCK = 1 << 20


class SetupError(Exception):
    """In plain words, for the user."""


class Stopped(Exception):
    pass


def lmstudio_models() -> Path:
    """Where LM Studio keeps its models; people can move that folder."""
    home = Path.home() / ".lmstudio"
    try:
        where = json.loads((home / "settings.json").read_text("utf-8")).get("downloadsFolder")
        if where and Path(where).is_dir():
            return Path(where)
    except (OSError, ValueError):
        pass
    return home / "models"


def target(f: dict) -> Path:
    return (lmstudio_models() if f["in"] == "lmstudio" else MODELS) / f["to"]


def have(part: str) -> bool:
    return all((target(f) / f["marker"]).exists() if "unpack" in f else target(f).exists() and target(f).stat().st_size == f["size"] for f in PARTS[part]["files"])


def left(part: str) -> int:
    """Bytes still to download."""
    n = 0
    for f in PARTS[part]["files"]:
        if not ((target(f) / f["marker"]).exists() if "unpack" in f else target(f).exists() and target(f).stat().st_size == f["size"]):
            p = partial(f)
            n += f["size"] - (p.stat().st_size if p.exists() else 0)
    return max(0, n)


def partial(f: dict) -> Path:
    t = target(f)
    return (t.parent if "unpack" not in f else t) / (f["sha256"][:16] + ".part")


def fetch(f: dict, told=lambda n: None, stopped=lambda: False, tries=6):
    """Downloads one file, continuing a half-finished one, and only puts it in place once it's proven complete."""
    out, part = target(f), partial(f)
    part.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(tries):
        at = part.stat().st_size if part.exists() else 0
        if at > f["size"]:
            part.unlink()
            at = 0
        try:
            if at < f["size"]:
                with requests.get(f["url"], headers={"Range": f"bytes={at}-"} if at else {}, stream=True, timeout=(15, 45)) as r:
                    if r.status_code in (401, 403, 404, 410):
                        raise SetupError(f"{f['url'].split('/')[2]} no longer offers this file. Check for a newer version of Fukiyomi.")
                    r.raise_for_status()
                    if at and r.status_code != 206:  # the server started over, so we do too
                        at = 0
                    with open(part, "ab" if at else "wb") as w:
                        for b in r.iter_content(BLOCK):
                            if stopped():
                                raise Stopped
                            w.write(b)
                            at += len(b)
                            told(at)
            if at < f["size"]:
                continue
            h = hashlib.sha256()
            with open(part, "rb") as r:
                while b := r.read(BLOCK * 8):
                    if stopped():
                        raise Stopped
                    h.update(b)
            if h.hexdigest() != f["sha256"]:
                part.unlink()
                if attempt < tries - 1:
                    told(0)
                    continue
                raise SetupError(f"A download kept arriving damaged ({Path(f['to']).name}). Try again later.")
            if "unpack" in f:
                unpack(part, out, f["unpack"])
                part.unlink()
            else:
                os.replace(part, out)
            return
        except OSError as e:                         # includes every connection problem from requests
            if getattr(e, "winerror", 0) == 112 or e.errno == 28:
                raise SetupError("The disk is full. Free some space, then press Continue.") from e
            for _ in range(min(20, 2 ** attempt) * 5):
                if stopped():
                    raise Stopped
                time.sleep(.2)
    raise SetupError("The connection keeps dropping. Check your internet, then press Continue. Nothing already downloaded is lost.")


def unpack(wheel: Path, to: Path, ending: str):
    """Takes the files with this ending out of an NVIDIA package, without its folders."""
    to.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel) as z:
        for n in z.namelist():
            if n.lower().endswith(ending):
                tmp = to / (Path(n).name + ".tmp")
                with z.open(n) as r, open(tmp, "wb") as w:
                    shutil.copyfileobj(r, w, BLOCK)
                os.replace(tmp, to / Path(n).name)


# ---- this PC

def graphics() -> dict | None:
    """The NVIDIA card with the most memory, if there is one."""
    try:
        rows = [r.split(",") for r in _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"], 15).stdout.strip().splitlines()]
        n, mb, d = max(rows, key=lambda r: int(r[1]))
        return dict(name=n.strip(), gb=round(int(mb) / 1024, 1), driver=float(".".join(d.strip().split(".")[:2])))
    except Exception:
        return other_graphics()


def other_graphics() -> dict | None:
    """An AMD or Intel card with memory of its own, as Windows lists it. LM Studio can use these; our text finder can't."""
    import winreg
    best, root = None, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(20):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{root}\\{i:04}") as k:
                name, size = winreg.QueryValueEx(k, "DriverDesc")[0], winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]
        except OSError:
            continue
        gb = round(int(size) / 2**30, 1)
        if gb >= 3 and "nvidia" not in name.lower() and (not best or gb > best["gb"]):       # less is a slice of normal memory
            best = dict(name=name, gb=gb, driver=0.0)
    return best


def memory() -> float:
    class M(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(k, ctypes.c_ulonglong) for k in ("total", "free", "a", "b", "c", "d", "e")]
    m = M()
    m.n = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return round(m.total / 2**30, 1)


def free_gb(p: Path) -> float:
    while not p.exists():
        p = p.parent
    return round(shutil.disk_usage(p).free / 1e9, 1)


# ---- what to get

VISION = ["finder", "reader", "eraser"]
CUDA_DRIVER = 580.0                                  # the oldest NVIDIA driver that runs CUDA 13


def suggest(card: dict | None) -> str:
    """The best tested translator that fits on this graphics card."""
    gb = card["gb"] if card else 0
    return next((p for need, p in FITS if gb >= need), "")


# graphics memory needed -> which download; checked on real pages, see PROGRESS.md
# measured in use: 31B 18.7-19.7 GB, 26B 16.7, 12B 8.5, E4B 4.3, E2B 3.0, plus about 1 GB for Windows
FITS = [(23.0, "gemma31"), (19.0, "gemma26"), (11.5, "gemma12"), (7.5, "gemma4b"), (5.5, "gemma2b")]


class Setup:
    """Downloads parts in the background, one after another, and says how it's going."""

    def __init__(self, studio):
        self.studio, self.thread, self.stop_now = studio, None, False
        self.queue: list[str] = []
        self.now: dict = {}
        self.error = ""
        self.lock = threading.Lock()
        self._card = None

    def status(self) -> dict:
        if self._card is None:
            self._card = graphics() or {}
        card = self._card or None
        parts = [dict(id=k, name=p["name"], size=sum(f["size"] for f in p["files"]), left=left(k), have=have(k), translator=p["files"][0]["in"] == "lmstudio") for k, p in PARTS.items()]
        nvidia = bool(card and card["driver"])
        cuda = nvidia and card["driver"] >= CUDA_DRIVER
        need = VISION + (["cuda"] if cuda else [])
        return dict(card=card, memory=memory(), cuda=cuda, nvidia=nvidia, old_driver=nvidia and not cuda, free=free_gb(MODELS), free_translator=free_gb(lmstudio_models()), same_disk=MODELS.resolve().drive == lmstudio_models().resolve().drive,
                    lmstudio=Path(self.studio.exe).exists(), parts=parts, needed=need, ready=all(have(p) for p in VISION), suggestion=suggest(card),
                    busy=bool(self.thread and self.thread.is_alive()), now=self.now, waiting=self.queue, error=self.error)

    def start(self, parts: list[str]):
        with self.lock:
            self.error = ""
            for p in parts:
                if p in PARTS and p not in self.queue and p != self.now.get("part") and not have(p):
                    self.queue.append(p)
            total: dict[Path, int] = {}
            for p in self.queue:
                for f in PARTS[p]["files"]:
                    d = Path((target(f)).resolve().anchor)
                    total[d] = total.get(d, 0) + f["size"] * (3 if "unpack" in f else 1)      # NVIDIA's packages also need room to unpack
            for d, n in total.items():
                if n - sum(partial(f).stat().st_size for p in self.queue for f in PARTS[p]["files"] if partial(f).exists()) > (free_gb(d) - 3) * 1e9:
                    self.queue = []
                    raise SetupError(f"There isn't enough free space on {d.drive or d} for this. It needs about {n / 1e9:.0f} GB, plus a little room to work.")
            self.stop_now = False
            if self.queue and not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, daemon=True, name="setup")
                self.thread.start()

    def stop(self):
        self.stop_now, self.queue = True, []

    def _run(self):
        try:
            while self.queue and not self.stop_now:
                part = self.queue.pop(0)
                files = [f for f in PARTS[part]["files"]]
                total, before = sum(f["size"] for f in files), 0
                marks = [(time.time(), None)]
                for f in files:
                    def told(n, base=before):
                        t, done = time.time(), base + n
                        if marks[0][1] is None:
                            marks[0] = (t, done)
                        if t - marks[-1][0] > .5 or len(marks) == 1:
                            marks.append((t, done))
                            del marks[:-20]
                        dt, dn = t - marks[0][0], done - marks[0][1]
                        speed = dn / dt if dt > 1 and dn > 0 else 0
                        self.now = dict(part=part, done=done, total=total, speed=speed, checking=n >= f["size"])
                    there = (target(f) / f["marker"]).exists() if "unpack" in f else target(f).exists() and target(f).stat().st_size == f["size"]
                    if not there:
                        told(partial(f).stat().st_size if partial(f).exists() else 0)
                        fetch(f, told, lambda: self.stop_now)
                    before += f["size"]
        except Stopped:
            pass
        except SetupError as e:
            self.error, self.queue = str(e), []
        except Exception as e:
            print("setup:", repr(e), file=sys.stderr, flush=True)
            self.error, self.queue = "The download stopped unexpectedly. Press Continue to carry on.", []
        finally:
            self.now = {}


if __name__ == "__main__":
    for part in sys.argv[1:]:
        for f in PARTS[part]["files"]:
            t0, last = time.time(), [0.0]

            def told(n):
                if time.time() - last[0] > 5:
                    last[0] = time.time()
                    print(f"{part} {Path(f['to']).name} {n / 1e6:.0f}/{f['size'] / 1e6:.0f} MB", flush=True)
            fetch(f, told) if not have(part) else None
            print("OK", target(f), f"{time.time() - t0:.0f}s", flush=True)
