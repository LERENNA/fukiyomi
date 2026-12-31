"""The engine's local web API. Only this PC can reach it, and only with the key the app starts it with."""
from __future__ import annotations
import json, os, secrets, sys, time
from pathlib import Path
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import export as exporter, meta
from .library import Library, secret
from .setup import Setup, SetupError
from .llm import CATALOGUE, ModelError, catalogue, free_vram
from .paths import DATA, MODELS, ROOT
from .store import SETTINGS, Store

TOKEN = os.environ.get("MT_TOKEN") or secrets.token_urlsafe(24)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
lib: Library = None  # type: ignore


@app.middleware("http")
async def guard(req: Request, call):
    host = (req.headers.get("host") or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost"):
        return JSONResponse({"error": "no"}, 403)
    if req.url.path.startswith("/api/") and not secrets.compare_digest(req.headers.get("x-token") or req.query_params.get("t") or "", TOKEN):
        return JSONResponse({"error": "no"}, 403)
    return await call(req)


@app.exception_handler(ModelError)
async def model_error(_, e: ModelError):
    return JSONResponse({"error": str(e), "code": e.code}, 409)


def need(row, what="That"):
    if not row:
        raise HTTPException(404, f"{what} isn't there any more.")
    return row


def job_view(j):
    return {**j, "progress": json.loads(j["progress"] or "{}")}


@app.get("/api/library")
def get_library():
    s = lib.store
    chapters = s.all("""SELECT c.id, c.series_id, c.title, c.number, c.volume, c.model, c.read_page, c.opened, c.created, c.imported, CASE WHEN c.imported THEN (SELECT count(*) FROM pages p WHERE p.chapter_id=c.id) ELSE c.expected END AS pages, (SELECT count(*) FROM pages p WHERE p.chapter_id=c.id AND p.stage='done') AS done,
        (SELECT id FROM pages p WHERE p.chapter_id=c.id AND p.error='' ORDER BY idx LIMIT 1) AS cover, (SELECT version FROM pages p WHERE p.chapter_id=c.id AND p.error='' ORDER BY idx LIMIT 1) AS cover_v
        FROM chapters c ORDER BY number IS NULL, number, title, created""")
    series = s.all("SELECT * FROM series ORDER BY title COLLATE NOCASE")
    for x in series:
        x["suggestion"] = json.loads(x["suggestion"]) if x["suggestion"] else None
        x["chapters"] = [c for c in chapters if c["series_id"] == x["id"]]
    mine = lib.studio.mine
    return dict(series=series, jobs=[job_view(j) for j in s.all("SELECT * FROM jobs ORDER BY position")], loaded=next((m.name.split(",")[0] for m in CATALOGUE if m.key == mine), "Your model" if mine else None))


@app.post("/api/unload")
def unload():
    """The user is done: free the graphics card now."""
    if lib.asking or lib.store.one("SELECT id FROM jobs WHERE status='running'"):
        raise ModelError("The translator is still working. Press Stop all in the Queue first, or let it finish.", "busy")
    with lib.card:
        lib.queue.free()
    return {}


@app.get("/api/jobs")
def jobs():
    return [job_view(j) for j in lib.store.all("SELECT * FROM jobs ORDER BY position")]


@app.post("/api/scan")
def scan(paths: list[str] = Body(embed=True)):
    return lib.scan(paths)


@app.post("/api/add")
def add(chapters: list[dict] = Body(), translate: bool = Body(True), model: str | None = Body(None)):
    ids = lib.add(chapters)
    for i in ids:
        lib.enqueue(i, model if translate else "")
    return dict(chapters=ids)


@app.patch("/api/series/{id}")
def edit_series(id: str, d: dict = Body()):
    s = need(lib.store.one("SELECT * FROM series WHERE id=?", id), "That series")
    k = {a: str(d[a]).strip() for a in ("title", "author", "notes") if a in d}
    if "confirmed" in d:
        k["confirmed"] = int(bool(d["confirmed"]))
    if k.get("title") == "":
        k["title"] = "Untitled manga"
    if k.get("confirmed"):
        k["suggestion"] = ""
        twin = lib.store.one("SELECT id FROM series WHERE lower(title)=lower(?) AND id<>?", k.get("title", s["title"]), id)
        if twin:                                     # it turned out to be a series we already have
            for g in lib.store.glossary(id):
                lib.store.add_term(twin["id"], g["ja"], g["en"], g["note"], auto=bool(g["auto"]))
            lib.store.run("UPDATE chapters SET series_id=? WHERE series_id=?", twin["id"], id)
            lib.store.run("DELETE FROM series WHERE id=?", id)
            return dict(id=twin["id"], merged=True)
    lib.store.update("series", id, **k)
    return dict(id=id)


@app.post("/api/titles/accept")
def accept_titles(ids: list[str] = Body(embed=True)):
    """Yes to all the suggested titles at once."""
    for i in ids:
        s = lib.store.one("SELECT * FROM series WHERE id=? AND confirmed=0", i)
        g = json.loads(s["suggestion"] or "{}") if s else {}
        if g.get("title"):
            edit_series(i, dict(title=g["title"], author=g.get("author") or s["author"], confirmed=True))
    return {}


@app.delete("/api/series/{id}")
def delete_series(id: str):
    for j in lib.store.all("SELECT j.id FROM jobs j JOIN chapters c ON c.id=j.chapter_id WHERE c.series_id=?", id):
        lib.cancel(j["id"])
    lib.store.delete_series(id)
    return {}


@app.patch("/api/chapters/{id}")
def edit_chapter(id: str, d: dict = Body()):
    need(lib.store.one("SELECT id FROM chapters WHERE id=?", id), "That chapter")
    k = {a: d[a] for a in ("title", "volume", "read_page") if a in d}
    if "number" in d:
        k["number"] = float(d["number"]) if d["number"] not in (None, "") else None
    if d.get("opened"):
        k["opened"] = time.time()
    if d.get("series"):
        name = str(d["series"]).strip()
        k["series_id"] = lib.store.series_named(name) or lib.store.add_series(name, confirmed=True)
    lib.store.update("chapters", id, **k)
    lib.store.run("DELETE FROM series WHERE id NOT IN (SELECT series_id FROM chapters)")
    return {}


@app.delete("/api/chapters/{id}")
def delete_chapter(id: str):
    for j in lib.store.all("SELECT id FROM jobs WHERE chapter_id=?", id):
        lib.cancel(j["id"])
    lib.store.delete_chapter(id)
    lib.store.run("DELETE FROM series WHERE id NOT IN (SELECT series_id FROM chapters)")
    return {}


@app.get("/api/chapters/{id}")
def chapter(id: str):
    c = need(lib.store.one("SELECT * FROM chapters WHERE id=?", id), "That chapter")
    return dict(chapter=c, series=lib.store.one("SELECT * FROM series WHERE id=?", c["series_id"]), pages=lib.store.pages(id))


@app.get("/api/pages/{id}/{kind}")
def picture(id: str, kind: str):
    p = need(lib.store.page(id), "That page")
    if kind not in ("src", "clean", "out"):
        raise HTTPException(404)
    f = lib.store.file(p, kind)
    if kind != "src" and not f.exists():
        f = lib.store.file(p, "src")
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "private, max-age=86400, immutable"})


@app.patch("/api/pages/{id}/blocks/{block}")
def edit_block(id: str, block: str, d: dict = Body()):
    p = need(lib.store.page(id), "That page")
    b = need(next((b for b in p["blocks"] if b["id"] == block), None), "That text")
    for k in ("en", "ja", "frame", "size", "sfx", "hidden", "face", "angle", "kind"):
        if k in d:
            if d[k] is None:
                b.pop(k, None)
            else:
                b[k] = d[k]
    if "en" in d:
        b["edited"] = True
    if p["stage"] in ("new", "found"):
        raise HTTPException(409, "This page is still being read.")
    return lib.draw(p)


@app.delete("/api/pages/{id}/blocks/{block}")
def delete_block(id: str, block: str):
    p = need(lib.store.page(id), "That page")
    for b in p["blocks"]:
        if b["id"] == block:
            b["hidden"] = True
    return lib.draw(p)


@app.post("/api/pages/{id}/blocks/{block}/redo")
def redo(id: str, block: str, model: str | None = Body(None), wish: str = Body("")):
    need(lib.store.page(id), "That page")
    return lib.redo_block(id, block, model, wish)


@app.post("/api/pages/{id}/add")
def add_block(id: str, box: list[float] = Body(), kind: str = Body("text"), translate: bool = Body(True)):
    need(lib.store.page(id), "That page")
    p = lib.add_block(id, box, "sfx" if kind == "sfx" else "text")
    b = p["blocks"][-1]
    if translate and b["ja"]:
        try:
            p = lib.redo_block(id, b["id"], None, "")
        except ModelError as e:
            return dict(page=p, block=b["id"], note=str(e))
    return dict(page=p, block=b["id"])


@app.post("/api/chapters/{id}/translate")
def translate(id: str, model: str | None = Body(None), again: bool = Body(False)):
    need(lib.store.one("SELECT id FROM chapters WHERE id=?", id), "That chapter")
    return dict(job=lib.enqueue(id, model, again))


@app.post("/api/chapters/{id}/redraw")
def redraw(id: str):
    for p in lib.store.pages(id):
        if p["stage"] == "done" and not p["error"]:
            lib.draw(p)
    return {}


@app.post("/api/queue/{what}")
def whole_queue(what: str):
    for j in lib.store.all("SELECT * FROM jobs ORDER BY position"):
        if what == "stop" and j["status"] in ("queued", "running"):
            lib.cancel(j["id"])
        elif what == "retry" and j["status"] in ("failed", "cancelled"):
            lib.retry(j["id"])
        elif what == "clear" and j["status"] in ("done", "cancelled"):
            lib.store.run("DELETE FROM jobs WHERE id=?", j["id"])
    return {}


@app.post("/api/close")
def closing():
    """The window is closing: stop work (it resumes next time) and free the graphics card."""
    lib.close()
    return {}


@app.post("/api/jobs/{id}/{what}")
def job_action(id: str, what: str, model: str | None = Body(None, embed=True)):
    need(lib.store.one("SELECT id FROM jobs WHERE id=?", id), "That job")
    if what == "cancel":
        lib.cancel(id)
    elif what == "retry":
        lib.retry(id, model)
    elif what == "clear":
        lib.store.run("DELETE FROM jobs WHERE id=? AND status NOT IN('running','queued')", id)
    elif what == "first":
        first = lib.store.one("SELECT min(position) AS p FROM jobs WHERE status='queued'")
        lib.store.update("jobs", id, position=(first["p"] or time.time()) - 1)
    else:
        raise HTTPException(404)
    return {}


@app.get("/api/series/{id}/glossary")
def glossary(id: str):
    return lib.store.glossary(id)


@app.post("/api/series/{id}/glossary")
def add_term(id: str, d: dict = Body()):
    ja, en = str(d.get("ja", "")).strip(), str(d.get("en", "")).strip()
    if not ja or not en:
        raise HTTPException(422, "A term needs both the Japanese and the English.")
    if d.get("id"):
        lib.store.update("glossary", d["id"], ja=ja, en=en, note=str(d.get("note", "")), auto=0)
    else:
        lib.store.add_term(id, ja, en, str(d.get("note", "")))
    return lib.store.glossary(id)


@app.delete("/api/glossary/{id}")
def delete_term(id: str):
    lib.store.run("DELETE FROM glossary WHERE id=?", id)
    return {}


@app.get("/api/models")
def models():
    return catalogue(lib.studio, lib.store.settings().get("custom"))


@app.get("/api/settings")
def settings():
    return {**lib.store.settings(), "has_anthropic": bool(secret("anthropic")), "has_custom_key": bool(secret("custom")), "folder": str(lib.store.folder)}


@app.patch("/api/settings")
def set_settings(d: dict = Body()):
    for k in ("anthropic", "custom"):
        if k + "_key" in d:
            secret(k, str(d.pop(k + "_key")).strip())
    lib.store.set(**{k: v for k, v in d.items() if k in SETTINGS})
    return settings()


@app.post("/api/lookup")
def lookup(title: str = Body(embed=True)):
    """Only ever called when the user presses the button or has turned lookup on. Sends the title text, nothing else."""
    try:
        return dict(matches=meta.look_up(title))
    except Exception as e:
        raise HTTPException(502, "Couldn't reach AniList. Check your internet connection.") from e


@app.post("/api/export")
def do_export(chapters: list[str] = Body(), folder: str = Body(), kind: str = Body("cbz")):
    out, skipped = [], 0
    for id in chapters:
        c = need(lib.store.one("SELECT * FROM chapters WHERE id=?", id), "That chapter")
        ps = [p for p in lib.store.pages(id) if not p["error"]]
        fs = [f if (f := lib.store.file(p, "out")).exists() else lib.store.file(p, "src") for p in ps]
        skipped += sum(p["stage"] != "done" for p in ps)
        try:
            out.append(str(exporter.export(lib.store.one("SELECT * FROM series WHERE id=?", c["series_id"]), c, fs, Path(folder), "png" if kind == "png" else "cbz")))
        except OSError as e:
            raise HTTPException(409, "Couldn't save there. The disk may be full, or Windows doesn't allow writing to that folder.") from e
    return dict(files=out, untranslated=skipped)


@app.get("/api/setup")
def setup_status():
    return setup.status()


@app.post("/api/setup/start")
def setup_start(parts: list[str] = Body(embed=True)):
    try:
        setup.start(parts)
    except SetupError as e:
        raise HTTPException(409, str(e)) from e
    return setup.status()


@app.post("/api/setup/stop")
def setup_stop():
    setup.stop()
    return {}


@app.get("/api/health")
def health():
    need_files = ["layout/koharu-layout-highres.onnx", "layout/koharu-layout-highres-mask-head.onnx", "hayai/model.safetensors", "lama/lama-manga.safetensors", "siglip2-config/config.json"]
    return dict(ok=True, gpu=(MODELS / "cuda" / "cublas64_13.dll").exists() and free_vram() > 0, missing=[f for f in need_files if not (MODELS / f).exists()])


@app.exception_handler(HTTPException)
async def http_error(_, e: HTTPException):
    return JSONResponse({"error": e.detail}, e.status_code)


def main():
    global lib, setup
    import socket, uvicorn
    sys.stdout.reconfigure(encoding="utf-8")
    lib = Library(Store(DATA))
    setup = Setup(lib.studio)
    ui = ROOT / "app" / "ui-dist"
    if ui.exists():
        app.mount("/", StaticFiles(directory=ui, html=True))
    s = socket.socket()
    s.bind(("127.0.0.1", int(os.environ.get("MT_PORT", "0"))))
    s.listen(128)                                    # accept connections before saying we're ready
    print(json.dumps(dict(ready=True, port=s.getsockname()[1])), flush=True)
    try:
        uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False)).run(sockets=[s])
    finally:
        lib.close()


if __name__ == "__main__":
    main()
