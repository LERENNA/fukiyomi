"""Saves finished chapters as a folder of PNGs or a CBZ."""
from __future__ import annotations
import re, zipfile
from pathlib import Path
from xml.sax.saxutils import escape


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")[:120]
    return ("_" + s if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", s) else s) or "Manga"


def chapter_name(series: dict, chapter: dict) -> str:
    n = chapter["number"]
    bits = [series["title"] or "Manga"]
    if chapter["volume"]:
        bits.append(f"Vol {chapter['volume']}")
    if n is not None:
        bits.append(f"Ch {n:g}")
    elif chapter["title"] and chapter["title"] != series["title"]:
        bits.append(chapter["title"])
    return safe_name(" - ".join([bits[0], " ".join(bits[1:])]) if len(bits) > 1 else bits[0])


def free(path: Path) -> Path:
    """Never overwrites: adds (2), (3)…"""
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not p.exists():
            return p
    raise OSError("too many copies")


def export(series: dict, chapter: dict, files: list[Path], folder: Path, kind: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    name, digits = chapter_name(series, chapter), max(3, len(str(len(files))))
    if kind == "png":
        out = free(folder / name)
        out.mkdir()
        for i, f in enumerate(files, 1):
            (out / f"{i:0{digits}d}.png").write_bytes(f.read_bytes())
        return out
    out = free(folder / f"{name}.cbz")
    tmp = out.with_suffix(".part")
    info = {"Series": series["title"], "Number": f"{chapter['number']:g}" if chapter["number"] is not None else "", "Volume": chapter["volume"], "Title": chapter["title"], "Writer": series["author"], "LanguageISO": "en", "Manga": "YesAndRightToLeft", "PageCount": str(len(files))}
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:
            for i, f in enumerate(files, 1):
                z.write(f, f"{i:0{digits}d}.png")
            z.writestr("ComicInfo.xml", '<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo>' + "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in info.items() if v) + "</ComicInfo>")
        tmp.rename(out)
    finally:
        tmp.unlink(missing_ok=True)
    return out
