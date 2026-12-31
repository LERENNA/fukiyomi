"""First-time setup, against a small local server: nothing here goes online."""
import hashlib, http.server, io, threading, time, zipfile
import pytest
from mangatl import setup
from mangatl.setup import Setup, SetupError, fetch, suggest

BIG = bytes(range(256)) * 20000                       # 5 MB


@pytest.fixture
def web(monkeypatch):
    """Serves files, and can be told to hang up halfway."""
    state = dict(files={}, cut=0, ranges=[], resume=True)

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            d = state["files"].get(self.path)
            if d is None:
                return self.send_error(404)
            at = int((self.headers.get("Range") or "bytes=0-")[6:-1]) if state["resume"] else 0
            state["ranges"].append(at)
            self.send_response(206 if at else 200)
            self.send_header("Content-Length", str(len(d) - at))
            self.end_headers()
            if state["cut"]:
                state["cut"] -= 1
                self.wfile.write(d[at:at + (len(d) - at) // 2])
                self.connection.close()
            else:
                self.wfile.write(d[at:])

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(setup, "BLOCK", 1 << 16)
    yield state
    s.shutdown()


@pytest.fixture
def file(web, tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "MODELS", tmp_path / "models")
    monkeypatch.setattr(setup, "lmstudio_models", lambda: tmp_path / "lm")
    web["files"]["/big"] = BIG
    return {"url": web["url"] + "/big", "size": len(BIG), "sha256": hashlib.sha256(BIG).hexdigest(), "to": "a/big.bin", "in": "app"}


def test_a_dropped_connection_continues_where_it_stopped(web, file):
    web["cut"] = 2
    fetch(file)
    assert setup.target(file).read_bytes() == BIG and web["ranges"][0] == 0 and web["ranges"][1] > 0 and web["ranges"][2] > web["ranges"][1]
    assert not setup.partial(file).exists()


def test_a_server_that_cant_continue_starts_over(web, file):
    web["resume"] = False
    p = setup.partial(file)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"half of something")
    fetch(file)
    assert setup.target(file).read_bytes() == BIG


def test_a_wrong_file_is_never_put_in_place(web, file):
    web["files"]["/big"] = BIG[:-1] + b"!"
    with pytest.raises(SetupError, match="damaged"):
        fetch(file, tries=2)
    assert not setup.target(file).exists() and not setup.partial(file).exists()


def test_a_file_that_is_gone_is_explained(web, file):
    with pytest.raises(SetupError, match="no longer offers"):
        fetch({**file, "url": web["url"] + "/nothing"})


def test_nvidia_packages_are_unpacked(web, file):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("nvidia/bin/x64/cublas64_13.dll", "dll"), z.writestr("../../evil.dll", "still inside"), z.writestr("nvidia/readme.txt", "no")
    d = b.getvalue()
    web["files"]["/w"] = d
    fetch({"url": web["url"] + "/w", "size": len(d), "sha256": hashlib.sha256(d).hexdigest(), "to": "cuda", "in": "app", "unpack": ".dll", "marker": "cublas64_13.dll"})
    assert sorted(p.name for p in (setup.MODELS / "cuda").iterdir()) == ["cublas64_13.dll", "evil.dll"]


def test_the_whole_run_reports_and_finishes(web, file, monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "PARTS", {k: dict(name=k, files=[file]) for k in ("finder", "reader", "eraser")})
    monkeypatch.setattr(setup, "graphics", lambda: dict(name="RTX 4070", gb=12.0, driver=591.0))
    s = Setup(type("S", (), {"exe": str(tmp_path / "no.exe")})())
    a = s.status()
    assert not a["ready"] and not a["lmstudio"] and a["suggestion"] == "gemma12" and a["needed"][-1] == "cuda"
    s.start(["finder"])
    s.thread.join(10)
    b = s.status()
    assert b["ready"] and not b["busy"] and not b["error"] and all(p["left"] == 0 for p in b["parts"])


def test_too_little_space_is_said_before_downloading(web, file, monkeypatch):
    monkeypatch.setattr(setup, "PARTS", {"finder": dict(name="f", files=[file])})
    monkeypatch.setattr(setup, "free_gb", lambda p: 3.0)
    s = Setup(None)
    with pytest.raises(SetupError, match="enough free space"):
        s.start(["finder"])
    assert not web["ranges"] and not s.queue


def test_suggestions_fit_the_card():
    card = lambda gb: dict(name="x", gb=gb, driver=600.0)
    assert suggest(card(24.0)) == "gemma31" and suggest(card(20.0)) == "gemma26" and suggest(card(16.0)) == "gemma12" and suggest(card(12.0)) == "gemma12" and suggest(card(8.0)) == "gemma4b" and suggest(card(6.0)) == "gemma2b" and suggest(card(4.0)) == "" and suggest(None) == ""


def test_every_pinned_file_is_complete():
    for p in setup.PARTS.values():
        for f in p["files"]:
            assert f["url"].startswith(("https://huggingface.co/", "https://files.pythonhosted.org/")) and len(f["sha256"]) == 64 and f["size"] > 0 and ".." not in f["to"]


def test_other_brands_get_a_suggestion_but_no_nvidia_files(web, file, monkeypatch):
    monkeypatch.setattr(setup, "PARTS", {k: dict(name=k, files=[file]) for k in ("finder", "reader", "eraser", "cuda")})
    monkeypatch.setattr(setup, "graphics", lambda: dict(name="AMD Radeon RX 7600", gb=8.0, driver=0.0))
    a = Setup(type("S", (), {"exe": "nowhere"})()).status()
    assert a["suggestion"] == "gemma4b" and "cuda" not in a["needed"] and not a["old_driver"] and not a["nvidia"]
