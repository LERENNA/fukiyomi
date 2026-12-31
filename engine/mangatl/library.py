"""Brings files into the library, draws pages, and queues work. The user's own files are only ever read."""
from __future__ import annotations
import difflib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path
import numpy as np
from PIL import Image
from . import files, meta
from .llm import CATALOGUE, Cancelled, Chat, LMStudio, Model, ModelError, catalogue
from .paths import ROOT
from .render import render
from .store import Store, uid
from .worker import ahead, load_masks
from .queue import Queue
from .translate import read_cover, translate_one


def secret(name: str, value: str | None = None) -> str | None:
    """API keys live in Windows' own credential store, never in files."""
    import keyring
    if value is not None:
        if value:
            keyring.set_password("Manga Translator", name, value)
        else:
            try:
                keyring.delete_password("Manga Translator", name)
            except keyring.errors.PasswordDeleteError:
                pass
        return value
    try:
        return keyring.get_password("Manga Translator", name)
    except Exception:
        return None


def match_score(a: str, b: str) -> float:
    a, b = (re.sub(r"[\W_]+", "", x).lower() for x in (a, b))
    if not a or not b:
        return 0
    if min(len(a), len(b)) >= 4 and (a in b or b in a):
        return .9
    return difflib.SequenceMatcher(None, a, b).ratio()


class Library:
    def __init__(self, store: Store, studio: LMStudio | None = None, start=True):
        self.store, self.studio = store, studio or LMStudio(mark=store.folder / "loaded-model.txt")
        self.used, self.asking = 0.0, 0              # when a translator was last used, and how many single lines are being translated now
        self.scanned: dict[str, files.SourceChapter] = {}
        self.draw_locks = [threading.Lock() for _ in range(16)]
        self.card = threading.RLock()                # held while the graphics card is being used or handed over
        self.closing = False
        self.children: set[subprocess.Popen] = set()
        for j in store.all("SELECT * FROM jobs WHERE status='running'"):        # the app closed or crashed halfway
            store.update("jobs", j["id"], status="queued", progress=json.dumps({"message": "Picking up where it left off"}))
        self.queue = Queue(self)
        if start:
            self.queue.start()

    # ---- adding files
    def scan(self, paths: list[str]) -> dict:
        chapters, problems = files.open_paths(paths)
        self.scanned = {}
        out = []
        for c in chapters:
            i, g = uid(), meta.guess(c)
            self.scanned[i] = c
            out.append(dict(id=i, name=c.name, source=c.source, pages=c.count, **g))
        return dict(chapters=out, problems=problems)

    def add(self, picks: list[dict]) -> list[str]:
        """picks: {id, series, author, number, volume, title}. Returns at once; the pages are brought in by the queue."""
        made, fresh = [], {}
        for p in picks:
            c = self.scanned.pop(p["id"], None)
            if not c:
                continue
            title, author = (p.get("series") or "").strip(), (p.get("author") or "").strip()
            sid = fresh.get(title) if title else fresh.get("\0" + c.source)
            if not sid and title:
                sid = self.store.series_named(title)
            if not sid:
                sid = self.store.add_series(title or "Untitled manga", author)
                # every new series is confirmed by the user once; the cover is checked when a model is loaded
                self.store.update("series", sid, suggestion=json.dumps(dict(title=title, native="", author=author, source="file", checked=False, options=[], matches=[]), ensure_ascii=False))
            fresh[title or "\0" + c.source] = sid
            made.append(self.store.add_chapter(sid, p.get("title") or "", p.get("number"), c.source, p.get("volume") or "", c.spec, c.count))
        return made

    def bring_in(self, chapter: dict, tell=lambda **k: None, stopped=lambda: False):
        """Copies a chapter's pages into the library: split, straightened out and saved small."""
        cid, s = chapter["id"], self.store.settings()
        if shutil.disk_usage(self.store.folder).free < 2 * 2**30 + chapter["expected"] * 3 * 2**20:
            raise ModelError("Your disk is nearly full, so these pages can't be added. Free some space, then press Retry.", "disk")
        self.store.run("DELETE FROM pages WHERE chapter_id=?", cid)          # a half-finished import starts again
        folder = self.store.dir(cid) / "src"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)

        def one(ref):
            try:
                im = ref.load()
            except files.BadFile as e:
                return str(e)
            parts = files.split_strip(im)
            if len(parts) == 1 and s["split_spreads"]:
                parts = files.split_spread(im)
                if not s["right_to_left"]:
                    parts.reverse()
            out = []
            for part in parts:
                pid = uid()
                files.compact(part).save(folder / f"{pid}.png", "PNG", compress_level=2)
                out.append((pid, *part.size))
            return out
        try:
            with files.open_pages(json.loads(chapter["spec"])) as refs:
                if not refs:
                    raise files.BadFile("There are no pages in this file any more.")
                n = 0
                for k, (ref, got) in enumerate(ahead(one, refs, 16, min(6, os.cpu_count() or 4))):
                    if stopped():
                        raise Cancelled
                    r = got.result()
                    if isinstance(r, str):
                        self.store.add_page(cid, n, ref.name, error=r)
                        n += 1
                    else:
                        for pid, w, h in r:
                            self.store.add_page(cid, n, ref.name, w, h, id=pid)
                            n += 1
                    tell(done=k + 1, total=len(refs))
        except files.BadFile as e:
            raise ModelError(str(e), "files") from e
        except sqlite3.IntegrityError as e:          # removed from the library meanwhile
            raise Cancelled from e
        self.store.update("chapters", cid, imported=1)

    # ---- drawing
    def style(self) -> dict:
        s = self.store.settings()
        return {k: s[k] for k in ("caps", "face", "sfx_face", "sfx")}

    def draw(self, page: dict, save=True) -> dict:
        """Letters a page again from its current text. Returns the page with each block's measurements."""
        with self.draw_locks[hash(page["id"]) % 16]:
            src = np.asarray(Image.open(self.store.file(page, "src")).convert("RGB"))
            clean = np.asarray(Image.open(self.store.file(page, "clean")).convert("RGB"))
            z = load_masks(self.store.file(page, "masks"))
            im, info = render(src, clean, z["removed"], z["bubbles"], page["blocks"], self.style())
            for b, i in zip(page["blocks"], info):
                b["set"] = i
            out = self.store.file(page, "out")
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            files.compact(im).save(tmp, "PNG", compress_level=2)
            os.replace(tmp, out)
        if save:
            self.store.save_page(page["id"], blocks=page["blocks"])
        return page

    # ---- models
    def model(self, id: str) -> Model:
        s = self.store.settings()
        for m in catalogue(self.studio if id.startswith("lm:") else None, s.get("custom")) if id.startswith("lm:") or id == "custom" else []:
            if m["id"] == id:
                found = Model(**m)
                break
        else:
            found = next((m for m in CATALOGUE if m.id == id), None)
        if not found:
            raise ModelError("That model isn't available any more. Pick another one.", "not-installed")
        if found.online and not s["allow_online"]:
            raise ModelError(f"{found.name} works online. Turn on “Allow online translators” in Settings first.", "online-off")
        return found

    def check(self, m: Model):
        """Raises if this translator can't work: LM Studio or the model is missing, or there's no key."""
        if m.kind in ("lmstudio", "plamo"):
            self.studio.check(m)
        else:
            self.chat(m.id)

    def chat(self, id: str, say=lambda s: None, cancelled=lambda: False) -> Chat:
        m = self.model(id)
        if m.kind == "claude":
            k = secret("anthropic")
            if not k:
                raise ModelError("Add your Anthropic key in Settings to use Claude.", "key")
            return Chat(m, m.key, key=k, cancelled=cancelled)
        if m.kind == "openai":
            return Chat(m, m.key, self.store.settings()["custom"]["base"], secret("custom"), cancelled)
        self.used = time.time()
        with self.card:
            self.studio.light = self.store.settings()["graphics"] == "light"
            name = self.studio.ensure(m, say, cancelled)
        return Chat(m, name, self.studio.base + "/v1", cancelled=cancelled)

    # ---- background work
    def _child(self, job: dict, stopped=lambda: False):
        """Runs the vision worker, yielding what it reports."""
        fd, name = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False)
        err, child = tempfile.TemporaryFile(), None
        try:
            child = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "mangatl.worker", name], cwd=ROOT / "engine", stdout=subprocess.PIPE, stderr=err, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"},
                                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            self.children.add(child)
            finished = False
            for line in child.stdout:
                if line.startswith("{"):
                    d = json.loads(line)
                    finished |= bool(d.get("finished"))
                    yield d
                if stopped():
                    child.kill()
            child.wait()
            err.seek(0)
            tail = err.read().decode("utf-8", "replace")
            if "Traceback" in tail:
                print(tail[-3000:], file=sys.stderr, flush=True)
            if not finished and not stopped():
                if re.search(r"MemoryError|bad allocation|not enough memory|DefaultCPUAllocator", tail) or child.returncode in (-9, 0xC0000017, 3221225495):
                    raise ModelError("Your PC ran out of memory while reading the pages. Close heavy apps, then press Retry.", "memory")
                raise ModelError("Reading the pages stopped unexpectedly. Press Retry to carry on from the last finished page.", "unexpected")
        finally:
            self.children.discard(child)
            err.close()
            Path(name).unlink(missing_ok=True)

    def history(self, ch, pages=None) -> list:
        """The end of the chapter before this one, so a story carries on in the same voice."""
        if ch["number"] is None:
            return []
        prev = self.store.one("SELECT id FROM chapters WHERE series_id=? AND number<? ORDER BY number DESC LIMIT 1", ch["series_id"], ch["number"])
        return [[(b["ja"], b.get("en", "")) for b in p["blocks"]] for p in self.store.pages(prev["id"])[-3:] if p["stage"] == "done"] if prev else []

    def suggest_title(self, chat, series: dict, pages: list[dict]):
        """Checks the cover, and AniList if that's allowed, and leaves the best guess for the user to confirm."""
        sug = json.loads(series["suggestion"] or "{}") or dict(title="" if series["title"] == "Untitled manga" else series["title"], author=series["author"], source="file")
        found = {}
        for p in pages[:4]:
            found = read_cover(chat, Image.open(self.store.file(p, "src")))
            if found.get("title_japanese") or found.get("title_english"):
                break
        options = [dict(title=t, author=a, source=w) for t, a, w in ((sug.get("title"), sug.get("author") or "", "file"), (found.get("title_english"), found.get("author", ""), "cover"), (found.get("title_japanese"), found.get("author", ""), "cover")) if t]
        matches, note = [], ""
        if self.store.settings()["lookup"] and options:
            try:
                for q in dict.fromkeys(filter(None, (found.get("title_japanese"), sug.get("title")))):
                    matches = meta.look_up(q)
                    if matches:
                        break
            except Exception:
                note = "The online lookup didn't work this time."
        best = max(matches, key=lambda m: max(match_score(o["title"], t) for o in options for t in (m["title"], m["romaji"], m["native"])), default=None)
        sure = best and max(match_score(o["title"], t) for o in options for t in (best["title"], best["romaji"], best["native"])) >= .75
        pick = dict(title=best["title"], author=best["author"], source="online") if sure else options[0] if options else dict(title="", author="", source="")
        sug = dict(title=pick["title"], author=pick["author"] or sug.get("author") or found.get("author", ""), native=found.get("title_japanese", ""), source=pick["source"], checked=True, options=options, matches=matches, note=note)
        self.store.run("UPDATE series SET suggestion=? WHERE id=? AND confirmed=0", json.dumps(sug, ensure_ascii=False), series["id"])

    # ---- editing
    def redo_block(self, page_id: str, block_id: str, model: str | None, wish: str) -> dict:
        self.asking += 1                             # the model isn't unloaded in the middle of this
        try:
            return self._redo_block(page_id, block_id, model, wish)
        finally:
            self.asking -= 1
            self.used = time.time()

    def _redo_block(self, page_id: str, block_id: str, model: str | None, wish: str) -> dict:
        p = self.store.page(page_id)
        i = next(n for n, b in enumerate(p["blocks"]) if b["id"] == block_id)
        ch = self.store.one("SELECT c.*, s.notes AS notes FROM chapters c JOIN series s ON s.id=c.series_id WHERE c.id=?", p["chapter_id"])
        s = self.store.settings()
        chat = self.chat(model or ch["model"] or s["model"])
        before = [[(b["ja"], b.get("en", "")) for b in q["blocks"]] for q in self.store.pages(p["chapter_id"]) if q["idx"] < p["idx"]][-4:]
        en = translate_one(chat, p["blocks"], i, Image.open(self.store.file(p, "src")) if chat.model.sees_page else None, before, self.store.glossary(ch["series_id"]), dict(honorifics=s["honorifics"], notes=ch["notes"]), wish)
        p = self.store.page(page_id)                 # it may have been edited while the model was thinking
        for b in p["blocks"]:
            if b["id"] == block_id:
                b.update(en=en, by=chat.model.id, edited=False)
        return self.draw(p)

    def add_block(self, page_id: str, box: list[float], kind: str) -> dict:
        p = self.store.page(page_id)
        job = dict(region=True, box=box, kind=kind, removal=self.store.settings()["removal"], **{k: str(self.store.file(p, k)) for k in ("src", "clean", "masks")})
        r = next((d for d in list(self._child(job)) if "ja" in d), None)
        if not r:
            raise ModelError("That area couldn't be read. Draw the box a little larger.", "empty")
        p = self.store.page(page_id)
        n = 1 + max([int(b["id"][1:]) for b in p["blocks"]] or [0])
        p["blocks"].append(dict(id=f"b{n}", kind=kind, box=r["box"], bubble=r["bubble"], score=1, ja=r["ja"], en="", glyph=r["glyph"], added=True))
        return self.draw(p)

    # the queue's own functions, for the rest of the app
    def enqueue(self, *a, **k):
        return self.queue.add(*a, **k)

    def cancel(self, job_id: str):
        self.queue.cancel(job_id)

    def retry(self, job_id: str, model: str | None = None):
        self.queue.retry(job_id, model)

    def close(self):
        self.closing = True
        self.queue.wake.set()
        for c in list(self.children):
            c.kill()
        self.studio.goodbye()
