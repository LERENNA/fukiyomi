"""The queue: brings chapters in, reads them and translates them, using the graphics card and the processor at the same time.

Work goes in rounds of a few hundred pages, because the card has room for either the text finder or a big translator:
  1. find   - text finding for the whole round, on the card (or slowly on the processor)
  2. read   - reading and erasing, on the processor, while
     translate - the language model works on the card, starting as soon as a chapter's first pages are read
Everything is saved page by page, so a crash or a stop never loses finished work."""
from __future__ import annotations
import json, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from .llm import Cancelled, ModelError, free_vram
from .store import uid
from .translate import find_terms, read_text, translate_page

ROUND = 300            # pages
FINDER_MB = 4600       # graphics memory text finding needs
FIRST = 5              # pages to have read before translating starts
IDLE = 60              # seconds after the last use before our own model is unloaded; short, but it survives a few edits in a row
EVERYONE = {"memory", "lmstudio-off", "no-lmstudio", "not-installed", "key", "online-off", "offline", "limit"}      # trouble that every other chapter would hit too


class Queue:
    def __init__(self, lib):
        self.lib, self.store = lib, lib.store
        self.wake, self.flags, self.state = threading.Event(), {}, {}
        self.news = threading.Condition()            # told whenever a page has been read
        self.reader: threading.Thread | None = None
        self.read_error: ModelError | None = None
        self.importing: str | None = None

    def start(self):
        for f, n in ((self._imports, "imports"), (self._rounds, "queue")):
            threading.Thread(target=f, daemon=True, name=n).start()

    # ---- what the app calls
    def add(self, chapter_id: str, model: str | None = None, again=False) -> str:
        """model '' only brings the pages into the library."""
        model = self.store.settings()["model"] if model is None else model
        if model:
            self.lib.model(model)
        if again:
            for p in self.store.pages(chapter_id):
                if p["stage"] in ("translated", "done"):
                    self.store.save_page(p["id"], stage="read")
        old = self.store.one("SELECT id FROM jobs WHERE chapter_id=? AND status IN('queued','running')", chapter_id)
        if old:
            if model:                                # it was only being added; now it's to be translated too
                self.store.run("UPDATE jobs SET model=? WHERE id=? AND model=''", model, old["id"])
            return old["id"]
        self.store.run("DELETE FROM jobs WHERE chapter_id=?", chapter_id)
        i = uid()
        self.store.run("INSERT INTO jobs(id,chapter_id,model,status,position) VALUES(?,?,?,'queued',?)", i, chapter_id, model, time.time())
        self.wake.set()
        return i

    def cancel(self, jid: str):
        self.flags[jid] = True
        j = self.job(jid)
        if j and j["status"] in ("queued", "failed") and self.importing != jid:
            self.store.update("jobs", jid, status="cancelled")
        with self.news:
            self.news.notify_all()

    def retry(self, jid: str, model: str | None = None):
        self.flags.pop(jid, None)
        k = dict(status="queued", error="", code="", progress="{}")
        if model:
            self.lib.model(model)
            k["model"] = model
        self.state.pop(jid, None)
        self.store.update("jobs", jid, **k)
        self.wake.set()

    # ---- helpers
    def job(self, jid):
        return self.store.one("SELECT * FROM jobs WHERE id=?", jid)

    def stopped(self, jid) -> bool:
        return self.lib.closing or bool(self.flags.get(jid))

    def tell(self, jid, **k):
        s = self.state.setdefault(jid, {})
        s.update(k)
        self.store.update("jobs", jid, progress=json.dumps(s, ensure_ascii=False))

    def end(self, jid, e: BaseException | None = None):
        """Writes down how a job ended."""
        if e is None:
            self.store.update("jobs", jid, status="done", finished=time.time())
        elif isinstance(e, Cancelled):
            if not self.lib.closing:                 # when the app is closing it stays 'running', and resumes next time
                self.tell(jid, message="Stopped. Everything finished so far is kept.")
                self.store.update("jobs", jid, status="cancelled")
        elif isinstance(e, ModelError):
            self.store.update("jobs", jid, status="failed", error=str(e), code=e.code)
        else:
            traceback.print_exception(e)
            self.store.update("jobs", jid, status="failed", error=f"Something unexpected went wrong ({type(e).__name__}). Press Retry to carry on from the last finished page.", code="unexpected")

    # ---- bringing pages in
    def _next_import(self):
        return self.store.one("SELECT j.*, c.expected FROM jobs j JOIN chapters c ON c.id=j.chapter_id WHERE j.status='queued' AND c.imported=0 ORDER BY j.position LIMIT 1")

    def _import(self, j):
        jid, last = j["id"], 0.0
        self.importing = jid

        def tell(**k):
            nonlocal last
            if time.time() - last > .4 or k["done"] == k["total"]:
                last = time.time()
                self.tell(jid, step="import", message="Adding pages", part=.08 * k["done"] / max(1, k["total"]), **k)
        try:
            self.lib.bring_in(self.store.one("SELECT * FROM chapters WHERE id=?", j["chapter_id"]), tell, lambda: self.stopped(jid))
            if self.job(jid) and not self.job(jid)["model"]:
                self.tell(jid, message="Added", part=1)
                self.end(jid)
            else:
                self.tell(jid, step="wait", message="Waiting to be read", done=0, part=.08)
        except Exception as e:
            self.end(jid, e)
        finally:
            self.importing = None
            self.wake.set()

    def _imports(self):
        while not self.lib.closing:
            j = self._next_import()
            if j:
                self._import(j)
            else:
                time.sleep(.3)

    # ---- rounds
    def _pick(self) -> list[dict]:
        """The next chapters to do together: ready, same translator, up to ROUND pages."""
        ready = self.store.all("""SELECT j.*, (SELECT count(*) FROM pages p WHERE p.chapter_id=c.id) AS n FROM jobs j JOIN chapters c ON c.id=j.chapter_id
            WHERE j.status='queued' AND c.imported=1 ORDER BY j.position""")
        out, pages = [], 0
        for j in ready:
            if not j["model"]:
                self.end(j["id"])
                continue
            try:
                key = self.lib.model(j["model"]).key
            except ModelError as e:
                self.end(j["id"], e)
                continue
            if out and (key != out[0]["key"] or pages + j["n"] > ROUND):
                break
            out.append({**j, "key": key})
            pages += j["n"]
        return out

    def _rounds(self):
        idle = time.time()
        try:
            self.lib.studio.adopt()
        except Exception:
            pass                                     # LM Studio isn't there: nothing to take back
        while not self.lib.closing:
            jobs = self._pick()
            if jobs and sum(j["n"] for j in jobs) < 60 and self._next_import():
                for _ in range(40):                  # more is on its way in: a fuller round is quicker overall
                    time.sleep(.2)
                    jobs = self._pick()
                    if sum(j["n"] for j in jobs) >= 60 or not (self._next_import() or self.importing):
                        break
            if jobs:
                self.round(jobs)
                idle = time.time()
                continue
            try:
                self._tidy(idle)
            except Exception:
                self.lib.studio.previous = None
            self.wake.wait(2)
            self.wake.clear()

    def _tidy(self, idle: float):
        """Nothing left to do: frees the graphics card a minute after the last use, and puts back what was loaded before."""
        s = self.lib.studio
        if not (s.previous or s.mine) or self.lib.asking or time.time() - max(idle, self.lib.used) < IDLE or self._next_import():
            return
        with self.lib.card:
            want = self.store.settings()
            if not want["auto_unload"]:
                return
            self.free()

    def free(self):
        """Unloads the model we loaded, and puts back what was there before if the user wants that."""
        s = self.lib.studio
        if s.previous and self.store.settings()["restore_model"]:
            s.restore()
        elif s.mine:
            s.clear()

    def run_all(self):
        """Everything in the queue, right now. For tests."""
        while (j := self._next_import()):
            self._import(j)
        while (jobs := self._pick()):
            self.round(jobs)

    def round(self, jobs: list[dict]):
        left = {j["id"]: j for j in jobs}
        for j in jobs:
            self.flags.pop(j["id"], None) if self.job(j["id"])["status"] != "queued" else None
            self.store.update("jobs", j["id"], status="running", started=time.time(), error="", code="")
        try:
            model = self.lib.model(jobs[0]["model"])
            self.lib.check(model)
            for j in jobs:                           # give pages that tripped up last time another go
                for p in self.store.pages(j["chapter_id"]):
                    if p["error"] and self.store.file(p, "src").exists():
                        self.store.save_page(p["id"], error="")
            self._find(jobs, model)
            together = model.online or model.size_gb < 24          # a model that spills into normal memory needs it all
            self.read_error = None
            self.reader = threading.Thread(target=self._read, args=(jobs,), daemon=True, name="reader")
            self.reader.start()
            if not together:
                while self.reader.is_alive():
                    self.reader.join(.5)
            while left:
                rows = {r["id"]: r for r in self.store.all("SELECT * FROM jobs WHERE status='running'")}
                j = min((x for x in left.values()), key=lambda x: rows.get(x["id"], x)["position"])
                left.pop(j["id"])
                try:
                    self._translate(j)
                    self.end(j["id"])
                except Exception as e:
                    self.end(j["id"], e)
                    if isinstance(e, ModelError) and e.code in EVERYONE:
                        for x in left:
                            self.end(x, e)
                        self._halt_reader(left)
                        return
        except Exception as e:
            for x in left or {j["id"] for j in jobs}:
                self.end(x, e)
        finally:
            if self.reader:
                self._halt_reader(left)
                self.reader = None

    def _halt_reader(self, left):
        for x in left:
            self.flags[x] = True
        while self.reader and self.reader.is_alive():
            self.reader.join(.3)
        for x in left:
            self.flags.pop(x, None)

    def _pages(self, jobs, *stages):
        """Pages of these jobs at these stages, chapter by chapter, with their job."""
        out = []
        for j in jobs:
            if not self.stopped(j["id"]):
                out += [(j["id"], p) for p in self.store.pages(j["chapter_id"]) if p["stage"] in stages and not p["error"]]
        return out

    def _vision(self, jobs, stage: str, do: str, gpu: bool, step):
        """Runs the vision worker over pages at `stage`, restarting it without any chapter that gets stopped."""
        s = self.store.settings()
        while not self.lib.closing:
            todo = self._pages(jobs, stage)
            if not todo:
                return
            owner, ended = {p["id"]: jid for jid, p in todo}, False
            active = set(owner.values())
            job = dict(do=do, gpu=gpu, right_to_left=s["right_to_left"], removal=s["removal"], pages=[dict(id=p["id"], stage=p["stage"], blocks=p["blocks"], **{k: str(self.store.file(p, k)) for k in ("src", "clean", "masks")}) for _, p in todo])
            count = {jid: [0, sum(o == jid for o in owner.values())] for jid in active}
            for d in self.lib._child(job, lambda: self.lib.closing or any(self.flags.get(j) for j in active)):
                if "page" not in d:
                    continue
                jid = owner[d["page"]]
                if d.get("error"):
                    self.store.save_page(d["page"], error=d["error"])
                else:
                    self.store.save_page(d["page"], stage=d["stage"], blocks=d["blocks"])
                count[jid][0] += 1
                if not self.flags.get(jid):
                    step(jid, *count[jid])
                with self.news:
                    self.news.notify_all()
            ended = not any(self.flags.get(j) for j in active)
            if ended:
                return

    def _find(self, jobs, model):
        need = len(self._pages(jobs, "new"))
        if not need:
            return
        for j in jobs:
            self.tell(j["id"], step="find", message="Getting ready to find the text")
        first = jobs[0]["id"]
        with self.lib.card:
            gpu = self._room(need, model, first)
            t0, seen = time.time(), 0

            def step(jid, done, total):
                nonlocal seen
                seen += 1
                self.tell(jid, step="find", done=done, total=total, part=.08 + .12 * done / total, left=None if gpu else round((time.time() - t0) / seen * (need - seen)),
                          message=f"Finding the text on page {done} of {total}" if done < total else "Waiting to be read")
            self._vision(jobs, "new", "find", gpu, step)

    def _room(self, need: int, model, jid) -> bool:
        """Whether text finding can use the graphics card, clearing it first when that's quicker overall."""
        if free_vram() == 0:
            return False
        studio = self.lib.studio
        try:
            loaded = [] if model.online else studio.loaded()
            keep = any(m.get("modelKey") == model.key for m in loaded) and studio.mine != model.key       # someone else's, and we want it too
            if loaded and not keep and need >= 3 and free_vram() < FINDER_MB:
                studio.clear(lambda m: self.tell(jid, message=m), lambda: self.stopped(jid))
                time.sleep(1)
        except ModelError:
            pass                                     # LM Studio trouble is reported when it's really needed
        return free_vram() >= FINDER_MB

    def _read(self, jobs):
        def step(jid, done, total):
            s = self.state.get(jid, {})
            if s.get("step") != "translate":
                self.tell(jid, step="read", done=done, total=total, message=f"Reading and cleaning page {done} of {total}", part=.2 + .3 * done / total)
        try:
            self._vision(jobs, "found", "read", False, step)
        except ModelError as e:
            self.read_error = e
        except Exception as e:
            traceback.print_exception(e)
            self.read_error = ModelError("Reading the pages stopped unexpectedly. Press Retry to carry on from the last finished page.", "unexpected")
        finally:
            with self.news:
                self.news.notify_all()

    # ---- translating one chapter
    def _await(self, jid, cid, upto: int):
        """Waits until the first `upto` pages have been read."""
        while True:
            if self.stopped(jid):
                raise Cancelled
            waiting = self.store.one("SELECT count(*) AS n FROM pages WHERE chapter_id=? AND idx<? AND stage IN('new','found') AND error=''", cid, upto)["n"]
            if not waiting:
                return
            if self.read_error:
                raise self.read_error
            if not self.reader or not self.reader.is_alive():
                raise ModelError("Reading the pages stopped unexpectedly. Press Retry to carry on from the last finished page.", "unexpected")
            with self.news:
                self.news.wait(.5)

    def _translate(self, j):
        jid, cid, store = j["id"], j["chapter_id"], self.store
        stop = lambda: self.stopped(jid)
        s, ch = store.settings(), store.one("SELECT * FROM chapters WHERE id=?", cid)
        if stop() or not ch:
            raise Cancelled
        ids = [p["id"] for p in store.pages(cid)]
        total = len(ids)
        left = [p for p in store.pages(cid) if p["stage"] != "done" and not p["error"]]
        chat, history, t0, n, termed = None, self.lib.history(ch), time.time(), 0, -1
        done = total - len(left)
        if any(p["stage"] != "translated" for p in left):          # it loads while the first pages are still being read
            self.tell(jid, step="load", message="Getting the translator ready", part=.2)
            chat = self.lib.chat(j["model"], lambda m: self.tell(jid, message=m), stop)
            if getattr(self.lib.studio, "crowded", False) and not chat.model.online:
                self.tell(jid, note="Other apps are using graphics memory, so this is slower than usual. Closing browsers or games helps next time.")
            self.tell(jid, step="read", message="Reading the first pages")
        with ThreadPoolExecutor(2) as pool:
            drawing = []

            def draw(p):
                store.save_page(p["id"], stage="done", blocks=self.lib.draw(p, save=False)["blocks"])
            for k, i in enumerate(ids):
                self._await(jid, cid, min(total, k + 1))
                p = store.page(i)
                if not p or p["error"]:
                    continue
                if p["stage"] == "translated":
                    drawing.append(pool.submit(draw, p))
                if p["stage"] == "read":
                    if k > termed:                   # collect names a stretch at a time, so long volumes can start early
                        self._await(jid, cid, min(total, k + FIRST))
                        near = [q for q in store.pages(cid)[k:k + 40]]
                        good = []
                        for q in near:
                            if q["stage"] in ("new", "found") and not q["error"]:
                                break
                            good.append(q)
                        termed = k + len(good) - 1
                        texts = [b["ja"] for q in good for b in q["blocks"] if b["ja"]]
                        if texts:
                            series = store.one("SELECT * FROM series WHERE id=?", ch["series_id"])
                            if not series["confirmed"] and not json.loads(series["suggestion"] or "{}").get("checked"):
                                self.tell(jid, message="Looking for the title")
                                self.lib.suggest_title(chat, series, good if k == 0 else store.pages(cid))
                            if s["ocr"] == "model" and chat.model.sees_page:
                                self._read_again(jid, chat, good)
                                p = store.page(i)
                            if s["auto_terms"]:
                                self.tell(jid, message="Collecting names and terms")
                                sid = store.one("SELECT series_id FROM chapters WHERE id=?", cid)["series_id"]
                                for t in find_terms(chat, texts, store.glossary(sid)):
                                    store.add_term(sid, t["ja"], t["en"], t["note"], auto=True)
                    each = (time.time() - t0) / n if n else None
                    self.tell(jid, step="translate", message=f"Translating page {k + 1}", done=done + n, total=total, part=.5 + .5 * n / max(1, len(left)), left=round(each * (len(left) - n)) if each else None)
                    if p["blocks"]:
                        ch = store.one("SELECT c.*, s.notes AS notes FROM chapters c JOIN series s ON s.id=c.series_id WHERE c.id=?", cid)
                        if not ch:
                            raise Cancelled
                        image = Image.open(store.file(p, "src")) if chat.model.sees_page else None
                        en = translate_page(chat, p["blocks"], image, history[-6:], store.glossary(ch["series_id"]), dict(honorifics=s["honorifics"], notes=ch["notes"]))
                        for b, e in zip(p["blocks"], en):
                            b.update(en=e, by=chat.model.id)
                    store.save_page(i, stage="translated", blocks=p["blocks"])
                    drawing.append(pool.submit(draw, p))
                    n += 1
                pairs = [(b["ja"], b.get("en", "")) for b in p["blocks"] if b["ja"]]
                if pairs:
                    history.append(pairs)
            for f in drawing:
                f.result()
        pages = store.pages(cid)
        bad = [p for p in pages if p["error"]]
        if len(bad) == len(pages):
            raise ModelError("None of this chapter's pages could be read. Press Retry, and if it happens again the files may be damaged.", "files")
        store.update("chapters", cid, model=j["model"])
        self.tell(jid, message=f"Done, but {len(bad)} page{'s' if len(bad) > 1 else ''} couldn't be read" if bad else "Done", part=1, done=total - len(bad), total=total)

    def _read_again(self, jid, chat, pages):
        """The optional second reading, by the translator model."""
        for p in pages:
            self.tell(jid, message=f"Reading page {p['idx'] + 1} with the translator")
            im = Image.open(self.store.file(p, "src")).convert("RGB")
            for b in p["blocks"]:
                if self.stopped(jid):
                    raise Cancelled
                if b.get("reader") != chat.model.key:
                    x0, y0, x1, y1 = b["box"]
                    ja = read_text(chat, im.crop((max(0, x0 - 6), max(0, y0 - 6), min(im.width, x1 + 6), min(im.height, y1 + 6))))
                    b.update(ja=ja or b["ja"], reader=chat.model.key)
            self.store.save_page(p["id"], blocks=p["blocks"])
