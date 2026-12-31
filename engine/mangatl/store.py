"""The library: series, chapters, pages, jobs, glossaries and settings, in one SQLite file. Every step is saved as it finishes."""
from __future__ import annotations
import json, shutil, sqlite3, threading, time, uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS series(id TEXT PRIMARY KEY, title TEXT, author TEXT DEFAULT '', notes TEXT DEFAULT '', confirmed INTEGER DEFAULT 0, suggestion TEXT DEFAULT '', created REAL);
CREATE TABLE IF NOT EXISTS chapters(id TEXT PRIMARY KEY, series_id TEXT REFERENCES series(id) ON DELETE CASCADE, title TEXT, number REAL, volume TEXT DEFAULT '', source TEXT, model TEXT DEFAULT '', read_page INTEGER DEFAULT 0, opened REAL DEFAULT 0, created REAL, spec TEXT DEFAULT '', imported INTEGER DEFAULT 1, expected INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS pages(id TEXT PRIMARY KEY, chapter_id TEXT REFERENCES chapters(id) ON DELETE CASCADE, idx INTEGER, name TEXT, w INTEGER, h INTEGER, stage TEXT DEFAULT 'new', error TEXT DEFAULT '', blocks TEXT DEFAULT '[]', version INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, chapter_id TEXT REFERENCES chapters(id) ON DELETE CASCADE, model TEXT, status TEXT, progress TEXT DEFAULT '{}', error TEXT DEFAULT '', code TEXT DEFAULT '', position REAL, started REAL, finished REAL);
CREATE TABLE IF NOT EXISTS glossary(id TEXT PRIMARY KEY, series_id TEXT REFERENCES series(id) ON DELETE CASCADE, ja TEXT, en TEXT, note TEXT DEFAULT '', auto INTEGER DEFAULT 0, UNIQUE(series_id, ja));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS pages_by_chapter ON pages(chapter_id, idx);
CREATE INDEX IF NOT EXISTS pages_by_stage ON pages(chapter_id, stage);
"""
SETTINGS = dict(model="gemma-careful", ocr="hayai", removal="auto", caps=True, face="Comic Neue", sfx_face="Bangers", sfx="replace", honorifics=True, split_spreads=True, right_to_left=True,
                allow_online=False, lookup=False, auto_terms=True, restore_model=True, auto_unload=True, setup_done=False, graphics="full", custom=None, theme="system", reader="double")
STAGES = ["new", "found", "read", "translated", "done"]


def uid() -> str:
    return uuid.uuid4().hex[:12]


class Store:
    def __init__(self, folder: Path):
        self.folder = Path(folder).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.folder / "library.db", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA)
            have = {r["name"] for r in self.db.execute("PRAGMA table_info(chapters)")}      # libraries made by version 1.0
            for c, t in (("spec", "TEXT DEFAULT ''"), ("imported", "INTEGER DEFAULT 1"), ("expected", "INTEGER DEFAULT 0")):
                if c not in have:
                    self.db.execute(f"ALTER TABLE chapters ADD COLUMN {c} {t}")

    def all(self, sql, *a) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, a)]

    def one(self, sql, *a) -> dict | None:
        r = self.all(sql, *a)
        return r[0] if r else None

    def run(self, sql, *a):
        with self.lock:
            self.db.execute(sql, a)

    def update(self, table: str, id: str, **k):
        assert table in ("series", "chapters", "pages", "jobs", "glossary") and all(c.isidentifier() for c in k)
        if k:
            self.run(f"UPDATE {table} SET {', '.join(c + '=?' for c in k)} WHERE id=?", *k.values(), id)

    # settings
    def settings(self) -> dict:
        return SETTINGS | {r["key"]: json.loads(r["value"]) for r in self.all("SELECT * FROM settings") if r["key"] in SETTINGS}

    def set(self, **k):
        for a, v in k.items():
            if a in SETTINGS:
                self.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", a, json.dumps(v))

    # files
    def dir(self, chapter_id: str) -> Path:
        return self.folder / "chapters" / chapter_id

    def file(self, page: dict, kind: str) -> Path:
        ext = "npz" if kind == "masks" else "png"
        return self.dir(page["chapter_id"]) / kind / f"{page['id']}.{ext}"

    # library
    def add_series(self, title, author="", confirmed=False) -> str:
        i = uid()
        self.run("INSERT INTO series(id,title,author,confirmed,created) VALUES(?,?,?,?,?)", i, title, author, int(confirmed), time.time())
        return i

    def series_named(self, title: str) -> str | None:
        r = self.one("SELECT id FROM series WHERE lower(title)=lower(?)", title.strip())
        return r["id"] if r else None

    def add_chapter(self, series_id, title, number, source, volume="", spec=None, expected=0) -> str:
        i = uid()
        self.run("INSERT INTO chapters(id,series_id,title,number,volume,source,created,spec,imported,expected) VALUES(?,?,?,?,?,?,?,?,?,?)", i, series_id, title, number, volume, source, time.time(), json.dumps(spec) if spec else "", int(not spec), expected)
        return i

    def add_page(self, chapter_id, idx, name, w=0, h=0, error="", id=None) -> str:
        i = id or uid()
        self.run("INSERT INTO pages(id,chapter_id,idx,name,w,h,error) VALUES(?,?,?,?,?,?,?)", i, chapter_id, idx, name, w, h, error)
        return i

    def pages(self, chapter_id) -> list[dict]:
        ps = self.all("SELECT * FROM pages WHERE chapter_id=? ORDER BY idx", chapter_id)
        for p in ps:
            p["blocks"] = json.loads(p["blocks"])
        return ps

    def page(self, id) -> dict | None:
        p = self.one("SELECT * FROM pages WHERE id=?", id)
        if p:
            p["blocks"] = json.loads(p["blocks"])
        return p

    def save_page(self, id, stage=None, blocks=None, error=None):
        k = {}
        if stage:
            k["stage"] = stage
        if blocks is not None:
            k["blocks"] = json.dumps(blocks, ensure_ascii=False)
        if error is not None:
            k["error"] = error
        with self.lock:
            self.update("pages", id, **k)
            self.run("UPDATE pages SET version=version+1 WHERE id=?", id)

    def delete_chapter(self, id):
        self.run("DELETE FROM chapters WHERE id=?", id)
        d = self.dir(id)
        if d.parent == self.folder / "chapters" and d.is_dir():
            shutil.rmtree(d, ignore_errors=True)      # only our copies; the user's own files are elsewhere

    def delete_series(self, id):
        for c in self.all("SELECT id FROM chapters WHERE series_id=?", id):
            self.delete_chapter(c["id"])
        self.run("DELETE FROM series WHERE id=?", id)

    def glossary(self, series_id) -> list[dict]:
        return self.all("SELECT * FROM glossary WHERE series_id=? ORDER BY auto, en COLLATE NOCASE", series_id)

    def add_term(self, series_id, ja, en, note="", auto=False) -> str:
        """The user's own terms always win over automatic ones."""
        i = uid()
        with self.lock:
            old = self.one("SELECT * FROM glossary WHERE series_id=? AND ja=?", series_id, ja)
            if old:
                if not auto:
                    self.update("glossary", old["id"], en=en, note=note, auto=0)
                return old["id"]
            self.run("INSERT INTO glossary(id,series_id,ja,en,note,auto) VALUES(?,?,?,?,?,?)", i, series_id, ja, en, note, int(auto))
        return i
