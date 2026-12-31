import json
import numpy as np, pytest
from PIL import Image
from mangatl import vision, worker


@pytest.fixture
def job(tmp_path, monkeypatch, capsys):
    img = np.full((400, 300, 3), 255, np.uint8)
    img[100:200, 100:120] = 0
    Image.fromarray(img).save(tmp_path / "s.png")
    text, bubble = np.zeros((400, 300), bool), np.zeros((400, 300), bool)
    text[100:200, 100:120], bubble[60:260, 60:200] = True, True
    found = [dict(label="text", score=.9, box=[100., 100., 120., 200.], mask=text), dict(label="bubble", score=.9, box=[60., 60., 200., 260.], mask=bubble)]
    monkeypatch.setattr(vision, "Detector", lambda: lambda rgb: found)
    monkeypatch.setattr(vision, "Reader", lambda: lambda crops: ["ハル！"] * len(crops))
    p = dict(id="p1", stage="new", blocks=[], **{k: str(tmp_path / f"{k}.{e}") for k, e in (("src", "png"), ("clean", "png"), ("masks", "npz"))})
    p["src"] = str(tmp_path / "s.png")

    def run(j, fn=worker.main):
        fn(j)
        return [d for d in map(json.loads, capsys.readouterr().out.splitlines()) if "gpu" not in d]
    return p, run


def test_find_read_and_clean(job):
    p, run = job
    out = run(dict(pages=[p], removal="fill"))
    assert [o.get("stage") for o in out] == ["found", "read"] and out[1]["blocks"][0]["ja"] == "ハル！" and out[1]["blocks"][0]["bubble"] == 0
    assert (np.asarray(Image.open(p["clean"])) == 255).all() and worker.load_masks(p["masks"])["removed"].shape == (1, 400, 300)


def test_carries_on_from_a_found_page(job):
    p, run = job
    blocks = run(dict(pages=[dict(p)], removal="fill"))[0]["blocks"]
    assert [o.get("stage") for o in run(dict(pages=[dict(p, stage="found", blocks=blocks)], removal="fill"))] == ["read"]


def test_one_bad_page_doesnt_stop_the_rest(job):
    p, run = job
    out = run(dict(pages=[dict(p, id="bad", src=p["src"] + "x"), p], removal="fill"))
    assert any("couldn't be read" in o.get("error", "") for o in out) and out[-1]["stage"] == "read"


def test_hand_drawn_area(job):
    p, run = job
    run(dict(pages=[p], removal="fill"))
    out = run(dict(box=[90, 90, 130, 210], kind="text", removal="fill", **{k: p[k] for k in ("src", "clean", "masks")}), worker.region)
    assert out[0]["ja"] == "ハル！" and out[0]["bubble"] == 0 and len(worker.load_masks(p["masks"])["removed"]) == 2


def test_hand_drawn_sound_effect_spares_a_caption_box(job):
    p, run = job
    run(dict(pages=[p], removal="fill"))
    img = np.asarray(Image.open(p["src"])).copy()
    img[60:63, 60:200] = 0                           # the caption's border
    img[20:90, 210:260] = 0                          # the effect
    Image.fromarray(img).save(p["src"]), Image.fromarray(img).save(p["clean"])
    run(dict(box=[150, 10, 270, 100], kind="sfx", removal="fill", **{k: p[k] for k in ("src", "clean", "masks")}), worker.region)
    out = np.asarray(Image.open(p["clean"]))
    assert (out[60:63, 150:196] == 0).all() and (out[30:80, 220:250] == 255).all()


def test_finding_and_reading_can_run_apart(job):
    p, run = job
    found = run(dict(do="find", pages=[dict(p)], removal="fill"))
    assert [o["stage"] for o in found] == ["found"]
    assert [o["stage"] for o in run(dict(do="read", pages=[dict(p, stage="found", blocks=found[0]["blocks"])], removal="fill"))] == ["read"]


def test_masks_survive_packing(tmp_path):
    m = np.random.default_rng(1).random((3, 37, 53)) > .5
    worker.save_masks(tmp_path / "m.npz", text=m, none=np.zeros((0, 37, 53), bool))
    z = worker.load_masks(tmp_path / "m.npz")
    assert (z["text"] == m).all() and z["none"].shape == (0, 37, 53)
