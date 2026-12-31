import io, json, time, zipfile
import numpy as np, pytest
from PIL import Image
from mangatl import library, meta, queue
from mangatl.export import chapter_name, export, safe_name
from mangatl.library import Library
from mangatl.llm import Cancelled, ModelError
from mangatl.store import Store
from mangatl.worker import save_masks


def png(c=255):
    b = io.BytesIO()
    Image.fromarray(np.full((300, 200, 3), c, np.uint8)).save(b, "PNG")
    return b.getvalue()


class Studio:
    previous = mine = None
    base = ""

    def loaded(self):
        return []

    def check(self, model):
        pass


class Engine:
    """Stands in for the AI models, and can be told to fail or stop at a page."""

    def __init__(self, monkeypatch, lib):
        self.found, self.seen, self.translated, self.at = [], [], [], {}
        self.lib = lib
        monkeypatch.setattr(lib, "_child", self.child)
        monkeypatch.setattr(lib, "chat", lambda *a, **k: type("C", (), {"model": lib.model("plamo")})())
        monkeypatch.setattr(queue, "free_vram", lambda: 0)
        monkeypatch.setattr(queue, "translate_page", self.page)
        monkeypatch.setattr(queue, "find_terms", lambda *a: [dict(ja="ハル", en="Haru", note="")])

    def child(self, job, stopped=lambda: False):
        for p in job["pages"]:
            if stopped():
                return
            if job["do"] == "find":
                self.found.append(p["id"])
                yield dict(page=p["id"], stage="found", blocks=[])
                continue
            self.seen.append(p["id"])
            Image.new("RGB", (200, 300), "white").save(_made(p["clean"]))
            save_masks(library.Path(p["masks"]), text=np.zeros((1, 300, 200), bool), removed=np.zeros((1, 300, 200), bool), bubbles=np.zeros((0, 300, 200), bool))
            yield dict(page=p["id"], stage="read", blocks=[dict(id="b1", kind="text", box=[50, 50, 80, 150], bubble=None, score=1, ja="ハルだ", en="", glyph=20)])
        yield dict(finished=True)

    def page(self, chat, blocks, *a):
        n = len(self.translated)
        self.translated.append(n)
        if n in self.at:
            self.at.pop(n)()
        return ["It's Haru"] * len(blocks)


def _made(p):
    library.Path(p).parent.mkdir(parents=True, exist_ok=True)
    return p


@pytest.fixture
def setup(tmp_path, monkeypatch):
    f = tmp_path / "in" / "Haru no Hi ch 3.cbz"
    f.parent.mkdir()
    with zipfile.ZipFile(f, "w") as z:
        for i in range(5):
            z.writestr(f"{i}.png", png())
        z.writestr("9.png", b"broken")
    lib = Library(Store(tmp_path / "lib"), Studio(), start=False)
    lib.store.set(model="plamo")
    c = lib.scan([str(f)])["chapters"][0]
    (cid,) = lib.add([dict(id=c["id"], series=c["series"], number=c["number"])])
    return lib, cid, Engine(monkeypatch, lib), f


def job(lib):
    return lib.store.one("SELECT * FROM jobs")


def test_import_guess_and_broken_page(setup):
    lib, cid, _, _ = setup
    assert not lib.store.pages(cid) and lib.store.one("SELECT expected FROM chapters")["expected"] == 6       # adding returns at once
    lib.enqueue(cid, "")
    lib.queue.run_all()
    assert job(lib)["status"] == "done"
    ps = lib.store.pages(cid)
    assert len(ps) == 6 and [bool(p["error"]) for p in ps] == [False] * 5 + [True] and "damaged" in ps[5]["error"]
    assert lib.store.one("SELECT title FROM series")["title"] == "Haru no Hi" and lib.store.one("SELECT number FROM chapters")["number"] == 3


def test_whole_chapter(setup):
    lib, cid, e, _ = setup
    lib.enqueue(cid)
    lib.queue.run_all()
    ps = lib.store.pages(cid)
    assert job(lib)["status"] == "done" and all(p["stage"] == "done" for p in ps[:5]) and "1 page couldn't" in job(lib)["progress"]
    assert all(lib.store.file(p, "out").exists() for p in ps[:5]) and ps[0]["blocks"][0]["en"] == "It's Haru"
    assert lib.store.glossary(lib.store.one("SELECT id FROM series")["id"])[0]["auto"] == 1


def test_resume_after_a_crash_repeats_nothing(setup):
    lib, cid, e, _ = setup

    class PowerCut(BaseException):
        """Nothing gets to tidy up after this one."""

    def crash():
        raise PowerCut
    e.at[2] = crash
    lib.enqueue(cid)
    with pytest.raises(PowerCut):
        lib.queue.run_all()
    assert job(lib)["status"] == "running" and [p["stage"] for p in lib.store.pages(cid)[:5]] == ["done", "done", "read", "read", "read"]
    again = Library(Store(lib.store.folder), Studio(), start=False)          # the app is opened again
    assert job(again)["status"] == "queued" and "where it left off" in job(again)["progress"]
    again.chat, again._child = lib.chat, lib._child
    e.found.clear(), e.seen.clear(), e.translated.clear()
    again.queue.run_all()
    assert job(again)["status"] == "done" and not e.seen and not e.found and len(e.translated) == 3


def test_cancel_keeps_finished_pages_then_resumes(setup):
    lib, cid, e, _ = setup
    lib.enqueue(cid)
    e.at[1] = lambda: lib.cancel(job(lib)["id"])
    lib.queue.run_all()
    assert job(lib)["status"] == "cancelled" and sum(p["stage"] == "done" for p in lib.store.pages(cid)) == 2
    lib.retry(job(lib)["id"])
    lib.queue.run_all()
    assert job(lib)["status"] == "done" and len(e.translated) == 5


def test_model_trouble_is_explained_and_retry_works(setup):
    lib, cid, e, _ = setup

    def full():
        raise ModelError("The graphics card ran out of memory.", "memory")
    e.at[3] = full
    lib.enqueue(cid)
    lib.queue.run_all()
    j = job(lib)
    assert j["status"] == "failed" and j["code"] == "memory" and "graphics card" in j["error"]
    lib.retry(j["id"])
    lib.queue.run_all()
    assert job(lib)["status"] == "done"


def test_users_terms_beat_automatic_ones(setup):
    lib, _, _, _ = setup
    sid = lib.store.one("SELECT id FROM series")["id"]
    lib.store.add_term(sid, "ハル", "Hal")
    lib.store.add_term(sid, "ハル", "Haru", auto=True)
    assert [g["en"] for g in lib.store.glossary(sid)] == ["Hal"]


def test_online_models_are_off_until_allowed(setup):
    lib, cid, _, _ = setup
    with pytest.raises(ModelError, match="online"):
        lib.enqueue(cid, "claude-haiku")


def test_deleting_never_touches_the_users_file(setup):
    lib, cid, _, f = setup
    lib.store.delete_series(lib.store.one("SELECT id FROM series")["id"])
    assert f.exists() and not lib.store.dir(cid).exists() and not lib.store.all("SELECT * FROM pages")


def test_export(setup, tmp_path):
    lib, cid, _, _ = setup
    lib.enqueue(cid)
    lib.queue.run_all()
    s, c = lib.store.one("SELECT * FROM series"), lib.store.one("SELECT * FROM chapters")
    fs = [lib.store.file(p, "out") for p in lib.store.pages(cid) if not p["error"]]
    a = export(s, c, fs, tmp_path / "o", "cbz")
    b = export(s, c, fs, tmp_path / "o", "cbz")
    assert a.name == "Haru no Hi - Ch 3.cbz" and b != a
    with zipfile.ZipFile(a) as z:
        assert z.namelist() == ["001.png", "002.png", "003.png", "004.png", "005.png", "ComicInfo.xml"] and b"<Series>Haru no Hi</Series>" in z.read("ComicInfo.xml")
    assert len(list(export(s, c, fs, tmp_path / "o", "png").iterdir())) == 5


@pytest.mark.parametrize("name,parent,series,number,volume", [
    ("One Piece ch 1044", "", "One Piece", 1044, ""), ("Chapter 12.5", "Haru", "Haru", 12.5, ""), ("[Miyama Suzu] 追放の賢者 第03話", "", "追放の賢者", 3, ""),
    ("Haru v02 c005 (Digital)", "", "Haru", 5, "2"), ("005", "My Manga", "My Manga", 5, ""), ("images", "Downloads", "", None, ""), ("追放の賢者 第1巻", "", "追放の賢者", None, "1"), ("Vinland Saga - 7", "", "Vinland Saga", 7, "")])
def test_names(name, parent, series, number, volume):
    g = meta.parse_name(name, parent)
    assert (g["series"], g["number"], g["volume"]) == (series, number, volume)


def test_safe_names():
    assert safe_name('a/b:c*?"') == "a b c" and safe_name("con") == "_con" and safe_name("...") == "Manga"
    assert chapter_name(dict(title="X"), dict(number=None, volume="", title="")) == "X"


def test_nothing_readable_is_a_failure_not_done(setup, monkeypatch):
    lib, cid, _, _ = setup

    def broken(job, stopped=None):
        for p in job["pages"]:
            yield dict(page=p["id"], error="This page couldn't be read.")
    monkeypatch.setattr(lib, "_child", broken)
    lib.enqueue(cid)
    lib.queue.run_all()
    assert job(lib)["status"] == "failed" and job(lib)["code"] == "files"


def test_library_folder_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert Store("somewhere").folder.is_absolute()


def bulk(tmp_path, n, pages=3):
    d = tmp_path / "bulk"
    for i in range(1, n + 1):
        (d / f"Series {i % 2} ch {i}").mkdir(parents=True)
        for k in range(pages):
            (d / f"Series {i % 2} ch {i}" / f"{k}.png").write_bytes(png())
    return d


def add_all(lib, path):
    cs = lib.scan([str(path)])["chapters"]
    ids = lib.add([dict(id=c["id"], series=c["series"], number=c["number"]) for c in cs])
    for i in ids:
        lib.enqueue(i)
    return ids


def test_many_chapters_share_one_finding_run(setup, tmp_path, monkeypatch):
    lib, _, e, _ = setup
    runs = []
    monkeypatch.setattr(lib, "_child", lambda job, stopped=None: (runs.append((job["do"], len(job["pages"]))), e.child(job, stopped or (lambda: False)))[1])
    ids = add_all(lib, bulk(tmp_path, 8))
    lib.queue.run_all()
    assert runs == [("find", 24), ("read", 24)] and len(e.translated) == 24
    assert all(j["status"] == "done" for j in lib.store.all("SELECT * FROM jobs")) and len(ids) == 8
    assert sorted(s["title"] for s in lib.store.all("SELECT * FROM series"))[-2:] == ["Series 0", "Series 1"]


def test_big_batches_are_split_into_rounds(setup, tmp_path, monkeypatch):
    lib, _, e, _ = setup
    monkeypatch.setattr(queue, "ROUND", 7)
    add_all(lib, bulk(tmp_path, 5))
    lib.queue.run_all()
    assert all(j["status"] == "done" for j in lib.store.all("SELECT * FROM jobs")) and len(e.translated) == 15


def test_stopping_one_chapter_leaves_the_others(setup, tmp_path):
    lib, _, e, _ = setup
    ids = add_all(lib, bulk(tmp_path, 3))
    second = lib.store.one("SELECT id FROM jobs WHERE chapter_id=?", ids[1])["id"]
    e.at[1] = lambda: lib.cancel(second)
    lib.queue.run_all()
    st = {j["chapter_id"]: j["status"] for j in lib.store.all("SELECT * FROM jobs")}
    assert [st[i] for i in ids] == ["done", "cancelled", "done"]


def test_shared_trouble_stops_the_round_with_one_reason(setup, tmp_path):
    lib, _, e, _ = setup
    add_all(lib, bulk(tmp_path, 3))

    def full():
        raise ModelError("The graphics card ran out of memory.", "memory")
    e.at[1] = full
    lib.queue.run_all()
    js = lib.store.all("SELECT * FROM jobs")
    assert all(j["status"] == "failed" and j["code"] == "memory" for j in js) and len(e.translated) == 2
    for j in js:
        lib.retry(j["id"])
    lib.queue.run_all()
    assert all(j["status"] == "done" for j in lib.store.all("SELECT * FROM jobs"))


def test_moved_file_is_explained(setup):
    lib, cid, _, f = setup
    f.unlink()
    lib.enqueue(cid)
    lib.queue.run_all()
    assert job(lib)["status"] == "failed" and "isn't there any more" in job(lib)["error"]


def test_version_1_libraries_still_open(tmp_path):
    import sqlite3
    d = sqlite3.connect(tmp_path / "library.db")
    d.execute("CREATE TABLE chapters(id TEXT PRIMARY KEY, series_id TEXT, title TEXT, number REAL, volume TEXT DEFAULT '', source TEXT, model TEXT DEFAULT '', read_page INTEGER DEFAULT 0, opened REAL DEFAULT 0, created REAL)")
    d.execute("INSERT INTO chapters(id,title) VALUES('a','old')")
    d.commit(), d.close()
    assert Store(tmp_path).one("SELECT * FROM chapters")["imported"] == 1


# ---- freeing the graphics card

def test_the_model_is_unloaded_after_a_quiet_minute(setup):
    lib, _, _, _ = setup
    st, freed, now = lib.studio, [], time.time()
    st.mine, st.clear, st.restore = "gemma", lambda: freed.append("unloaded"), lambda: freed.append("put back")
    lib.queue._tidy(now - 5)                         # only just finished
    lib.used = now - 5
    lib.queue._tidy(now - 500)                       # a line was retranslated a moment ago
    lib.used, lib.asking = 0, 1
    lib.queue._tidy(now - 500)                       # a line is being translated right now
    assert not freed
    lib.asking = 0
    lib.queue._tidy(now - 61)
    st.previous = ["qwen"]
    lib.queue._tidy(now - 61)
    assert freed == ["unloaded", "put back"]
    lib.store.set(auto_unload=False)                 # the user would rather press the button
    lib.queue._tidy(now - 500)
    assert len(freed) == 2
    lib.queue.free()
    assert freed[2:] == ["put back"]


def test_a_crash_doesnt_leave_the_model_running(tmp_path, monkeypatch):
    from mangatl.llm import LMStudio
    LMStudio(mark=tmp_path / "m.txt").mine = "gemma"                       # ...and the app dies here
    again = LMStudio(mark=tmp_path / "m.txt")
    monkeypatch.setattr(again, "loaded", lambda: [dict(modelKey="gemma")])
    again.adopt()
    assert again.mine == "gemma"
    monkeypatch.setattr(again, "loaded", lambda: [dict(modelKey="someone-elses")])
    again.adopt()
    assert again.mine is None and not (tmp_path / "m.txt").exists()


# ---- titles

def cover(monkeypatch, lib, found, matches=()):
    monkeypatch.setattr(library, "read_cover", lambda chat, im: found)
    monkeypatch.setattr(meta, "look_up", lambda q: list(matches))
    monkeypatch.setattr(library.Image, "open", lambda p: None)
    s = lib.store.one("SELECT * FROM series")
    lib.suggest_title(None, s, [dict(id="x", chapter_id="y")])
    return json.loads(lib.store.one("SELECT suggestion FROM series")["suggestion"])


def test_a_title_from_the_file_name_is_still_asked_about(setup, monkeypatch):
    lib, _, _, _ = setup
    s = lib.store.one("SELECT * FROM series")
    assert s["confirmed"] == 0 and json.loads(s["suggestion"])["title"] == "Haru no Hi"
    sug = cover(monkeypatch, lib, dict(title_japanese="ハルの日", title_english="Haru's Day", author="深山 鈴"))
    assert sug["title"] == "Haru no Hi" and sug["author"] == "深山 鈴" and sug["checked"] and "Haru's Day" in [o["title"] for o in sug["options"]]


def test_an_online_match_fills_title_and_author(setup, monkeypatch):
    lib, _, _, _ = setup
    m = dict(title="The Day of Haru", romaji="Haru no Hi", native="ハルの日", author="Suzu Miyama", year=2020, url="u")
    lib.store.set(lookup=True)
    sug = cover(monkeypatch, lib, dict(title_japanese="ハルの日", title_english="", author=""), [dict(m, title="Other", romaji="Other", native="別"), m])
    assert (sug["title"], sug["author"], sug["source"]) == ("The Day of Haru", "Suzu Miyama", "online")


def test_a_wrong_online_match_isnt_picked(setup, monkeypatch):
    lib, _, _, _ = setup
    lib.store.set(lookup=True)
    sug = cover(monkeypatch, lib, {}, [dict(title="Naruto", romaji="Naruto", native="ナルト", author="K", year=1999, url="u")])
    assert sug["title"] == "Haru no Hi" and len(sug["matches"]) == 1


@pytest.mark.parametrize("name,title,want", [("001", "Haru no Hi", "Haru no Hi"), ("001", "scan0004.pdf", ""), ("001", "Untitled", ""), ("Real Name ch 2", "Other", "Real Name")])
def test_a_pdf_title_is_used_only_when_the_file_name_has_none(name, title, want):
    from types import SimpleNamespace
    g = meta.guess(SimpleNamespace(name=name, parent="", info=dict(pdf_title=title, author="A B")))
    assert (g.get("series") or "") == want and g["author"] == "A B"


def test_getting_a_translator_ready_for_real(tmp_path, monkeypatch):
    """The other tests use a stand-in for this step, which once hid a missing import."""
    lib = Library(Store(tmp_path / "lib"), Studio(), start=False)
    monkeypatch.setattr(lib.studio, "ensure", lambda m, say, cancelled: m.key, raising=False)
    before = time.time()
    chat = lib.chat("gemma-fast")
    assert chat.model.id == "gemma-fast" and lib.used >= before
    monkeypatch.setattr(lib, "_redo_block", lambda *a: "page")
    assert lib.redo_block("p", "b", None, "") == "page" and lib.asking == 0


def test_a_missing_translator_is_said_before_any_work(setup, monkeypatch):
    """On a new PC without LM Studio this used to work for minutes and then blame something unexpected."""
    from mangatl.llm import LMStudio
    lib, cid, e, _ = setup
    st = LMStudio()
    st.exe = "Z:/nowhere/lms.exe"
    monkeypatch.setattr(lib.studio, "check", st.check, raising=False)
    lib.enqueue(cid, "gemma4b-fast")
    lib.queue.run_all()
    assert job(lib)["code"] == "no-lmstudio" and "lmstudio.ai" in job(lib)["error"] and not e.found and not e.seen
    with pytest.raises(ModelError, match="lmstudio.ai"):
        st.ensure(lib.model("gemma4b-fast"))
    st.installed = lambda: [dict(modelKey="something-else")]
    with pytest.raises(ModelError, match="Open setup"):
        st.check(lib.model("gemma4b-fast"))
