import hashlib, io, shutil, subprocess, zipfile
import numpy as np
import pytest
from PIL import Image, ImageDraw
from mangatl.files import SEVEN, BadFile, comic_info, compact, load_image, natural_key, open_pages, open_paths, split_spread, split_strip


def png(size=(60, 90), color="white"):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def cbz(path, names, extra=()):
    with zipfile.ZipFile(path, "w") as z:
        for n in names:
            z.writestr(n, png())
        for n, d in extra:
            z.writestr(n, d)
    return path


def test_natural_sort():
    assert sorted(["p10.png", "p2.png", "P1.png"], key=natural_key) == ["P1.png", "p2.png", "p10.png"]


def test_cbz_pages_in_order_and_junk_skipped(tmp_path):
    f = cbz(tmp_path / "Chapter 3.cbz", ["10.png", "2.png", "1.png", "__MACOSX/1.png", ".x.png"], [("notes.txt", b"hi")])
    (c,), problems = open_paths([f])
    with open_pages(c.spec) as ps:
        names = [p.name for p in ps]
    assert names == ["1.png", "2.png", "10.png"] and not problems and c.name == "Chapter 3"


def test_archive_with_several_chapters(tmp_path):
    f = cbz(tmp_path / "Series.zip", ["ch2/1.png", "ch1/1.png", "ch10/1.png"])
    cs, _ = open_paths([f])
    assert [c.name for c in cs] == ["ch1", "ch2", "ch10"] and cs[0].parent == "Series"


def test_folder_of_chapters(tmp_path):
    for c in ("c1", "c2"):
        (tmp_path / "My Manga" / c).mkdir(parents=True)
        (tmp_path / "My Manga" / c / "1.png").write_bytes(png())
    cbz(tmp_path / "My Manga" / "c3.cbz", ["1.png"])
    cs, _ = open_paths([tmp_path / "My Manga"])
    assert sorted(c.name for c in cs) == ["c1", "c2", "c3"]


def test_originals_are_never_changed(tmp_path):
    f = cbz(tmp_path / "a.cbz", ["1.png"])
    before, t = hashlib.sha256(f.read_bytes()).hexdigest(), f.stat().st_mtime_ns
    (c,), _ = open_paths([f])
    split_spread(images(c)[0])
    assert hashlib.sha256(f.read_bytes()).hexdigest() == before and f.stat().st_mtime_ns == t


def test_clear_messages_for_bad_files(tmp_path):
    (tmp_path / "broken.cbz").write_bytes(b"not a zip")
    (tmp_path / "x.docx").write_bytes(b"?")
    cs, problems = open_paths([tmp_path / "broken.cbz", tmp_path / "x.docx", tmp_path / "gone.png"])
    assert not cs and len(problems) == 3 and "damaged" in problems[0] and "isn't there" in problems[2]


def test_corrupt_image():
    with pytest.raises(BadFile, match="p1.png.*damaged"):
        load_image(png()[:40], "folder/p1.png")


def test_path_tricks_in_archives_stay_harmless(tmp_path):
    f = cbz(tmp_path / "evil.cbz", ["../../evil.png"])
    cs, _ = open_paths([f])
    assert not list(tmp_path.parent.glob("evil.png")) and len(cs) <= 1


def test_comic_info_and_xml_bombs():
    assert comic_info(b"<ComicInfo><Series>Haru</Series><Number>3</Number><Writer>A</Writer></ComicInfo>") == {"series": "Haru", "number": "3", "author": "A"}
    assert comic_info(b'<!DOCTYPE x [<!ENTITY a "b">]><ComicInfo><Series>&a;</Series></ComicInfo>') == {}


def test_spread_splits_right_page_first():
    im = Image.new("RGB", (2000, 1400), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((40, 40, 940, 1360), fill="black")
    d.rectangle((1060, 40, 1960, 1360), fill="red")
    right, left = split_spread(im)
    assert right.getpixel((500, 700)) == (255, 0, 0) and left.getpixel((500, 700)) == (0, 0, 0)


def test_single_page_and_joined_art_stay_whole():
    assert len(split_spread(Image.new("RGB", (1000, 1400), "white"))) == 1
    assert len(split_spread(Image.new("RGB", (2000, 1400), (120, 120, 120)))) == 1


# ---- every kind of file

COLORS = [(250, 10, 10), (10, 250, 10), (10, 10, 250)]


def pics(size=(420, 600)):
    return [png(size, c) for c in COLORS]


def images(chapter):
    with open_pages(chapter.spec) as ps:
        return [p.load() for p in ps]


def order(chapter):
    """Which colour each page is, to prove the pages come out whole and in order."""
    return [max(range(3), key=lambda i: im.getpixel((im.width // 2, im.height // 2))[i]) for im in images(chapter)]


def pack7(path, items, *options):
    d = path.parent / (path.name + ".src")
    for n, b in items.items():
        (d / n).parent.mkdir(parents=True, exist_ok=True)
        (d / n).write_bytes(b)
    subprocess.run([str(SEVEN), "a", "-t7z", str(path), ".", *options], cwd=d, check=True, capture_output=True)
    shutil.rmtree(d)


def make(kind, path):
    names = ["p1.png", "p2.png", "p10.png"]
    if kind == "pdf":
        ims = [Image.open(io.BytesIO(p)) for p in pics()]
        ims[0].save(path, "PDF", save_all=True, append_images=ims[1:], title="Haru no Hi", author="Miyama")
    elif kind in ("cbz", "docx"):
        with zipfile.ZipFile(path, "w") as z:
            for n, d in zip(names, pics()):
                z.writestr(("word/media/" if kind == "docx" else "") + n, d)
    elif kind == "7z":
        pack7(path, {"章/" + n: d for n, d in zip(names, pics())})
    elif kind == "tar":
        import tarfile
        with tarfile.open(path, "w:gz") as z:
            for n, d in zip(names, pics()):
                t = tarfile.TarInfo(n)
                t.size = len(d)
                z.addfile(t, io.BytesIO(d))
    elif kind == "tiff":
        ims = [Image.open(io.BytesIO(p)) for p in pics()]
        ims[0].save(path, "TIFF", save_all=True, append_images=ims[1:])
    elif kind == "epub":                 # the book's order differs from the file names
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/c.opf"/></rootfiles></container>')
            z.writestr("OEBPS/c.opf", '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>Haru</dc:title><dc:creator>Miyama</dc:creator></metadata><manifest>'
                       + "".join(f'<item id="i{i}" href="t{i}.xhtml"/>' for i in range(3)) + '</manifest><spine>' + "".join(f'<itemref idref="i{i}"/>' for i in range(3)) + "</spine></package>")
            for i, d in enumerate(pics()):
                z.writestr(f"OEBPS/t{i}.xhtml", f'<!DOCTYPE html><html><body><img alt="" src="img/z{9 - i}%20a.png"/></body></html>')
                z.writestr(f"OEBPS/img/z{9 - i} a.png", d)
    elif kind == "mobi":
        import struct
        recs = [b"\0" * 16, *pics(), png((50, 50))]
        head = b"book".ljust(60, b"\0") + b"BOOKMOBI" + b"\0" * 8 + struct.pack(">H", len(recs))
        at = len(head) + 8 * len(recs)
        table = b""
        for r in recs:
            table += struct.pack(">II", at, 0)
            at += len(r)
        path.write_bytes(head + table + b"".join(recs))


@pytest.mark.parametrize("kind", ["pdf", "cbz", "docx", "7z", "tar", "tiff", "epub", "mobi"])
def test_every_kind_opens_in_order(tmp_path, kind):
    f = tmp_path / f"Haru ch 2.{kind}"
    make(kind, f)
    cs, problems = open_paths([f])
    assert len(cs) == 1 and not problems and order(cs[0]) == [0, 1, 2]
    if kind in ("pdf", "epub"):
        assert cs[0].info["author"] == "Miyama"


def test_wrong_file_extensions_dont_matter(tmp_path):
    make("pdf", tmp_path / "a.cbz")
    make("7z", tmp_path / "b.cbr")
    make("cbz", tmp_path / "c.unknown")
    cs, problems = open_paths([tmp_path])
    assert len(cs) == 3 and all(order(c) == [0, 1, 2] for c in cs) and not problems


def test_mixed_folder_tree_and_a_zip_full_of_books(tmp_path):
    a = tmp_path / "bulk" / "Series A"
    (a / "Vol 1").mkdir(parents=True)
    make("pdf", a / "Series A ch 1.pdf")
    make("cbz", a / "Series A ch 2.cbz")
    (a / "Vol 1" / "1.png").write_bytes(png())
    (a / "readme.txt").write_text("x")
    make("pdf", tmp_path / "x.pdf")
    make("7z", tmp_path / "y.7z")
    with zipfile.ZipFile(tmp_path / "bulk" / "many.zip", "w") as z:
        z.write(tmp_path / "x.pdf", "B/B ch 1.pdf")
        z.write(tmp_path / "y.7z", "B/B ch 2.7z")
    cs, problems = open_paths([tmp_path / "bulk"])
    assert sorted(c.name for c in cs) == ["B ch 1", "B ch 2", "Series A ch 1", "Series A ch 2", "Vol 1"] and not problems
    assert all(order(c) == [0, 1, 2] for c in cs if c.count == 3)


def test_specs_survive_a_restart(tmp_path):
    import json
    make("7z", tmp_path / "a.7z")
    spec = json.loads(json.dumps(open_paths([tmp_path / "a.7z"])[0][0].spec))
    with open_pages(spec) as ps:
        assert len(ps) == 3 and ps[2].load().getpixel((5, 5)) == COLORS[2]
    (tmp_path / "a.7z").unlink()
    with pytest.raises(BadFile, match="isn't there any more"):
        with open_pages(spec):
            pass


def test_locked_and_broken_books_are_explained(tmp_path):
    pack7(tmp_path / "l.7z", {"1.png": png()}, "-psecret")
    pack7(tmp_path / "m.7z", {"1.png": png()}, "-psecret", "-mhe=on")
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.7 nonsense")
    (tmp_path / "c.rar").write_bytes(b"Rar!\x1a\x07\x00garbage")
    cs, problems = open_paths([tmp_path])
    assert not cs and len(problems) == 4 and sum("password" in p for p in problems) == 2


def test_pdf_scans_keep_their_full_size(tmp_path):
    Image.effect_noise((1400, 2000), 60).convert("RGB").save(tmp_path / "s.pdf", "PDF", resolution=72)
    assert abs(images(open_paths([tmp_path / "s.pdf"])[0][0])[0].height - 2000) <= 2


def test_webtoon_strips_are_cut_at_the_gaps():
    a = np.full((9000, 700, 3), 255, np.uint8)
    for y in range(0, 9000, 1000):
        a[y + 60:y + 940] = np.random.default_rng(1).integers(0, 255, (880, 700, 3))
    parts = split_strip(Image.fromarray(a))
    assert sum(p.height for p in parts) == 9000 and len(parts) > 4
    assert all(np.asarray(p)[-5:].min() == 255 for p in parts[:-1])
    assert len(split_strip(Image.new("RGB", (1000, 1500)))) == 1


def test_gray_pages_are_stored_small():
    assert compact(Image.new("RGB", (9, 9), (80, 80, 80))).mode == "L" and compact(Image.new("RGB", (9, 9), (200, 20, 20))).mode == "RGB"
