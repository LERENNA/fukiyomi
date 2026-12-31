"""Opens nearly anything manga comes in: pictures, folders, PDF, CBZ/ZIP, CBR/RAR, CB7/7z, CBT/tar, EPUB, Kindle and Office files.

Files are recognised by what's inside them, not by their name. Only ever reads: originals are never changed.
A chapter is described by a small `spec` that can be saved and opened again later, even after a restart."""
from __future__ import annotations
import io, os, re, shutil, struct, subprocess, tempfile, threading, zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator
from urllib.parse import unquote
from xml.etree import ElementTree
import numpy as np
from PIL import Image, ImageOps
from .paths import ROOT

IMAGES = {".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".webp", ".bmp", ".dib", ".avif", ".gif", ".tif", ".tiff", ".heic", ".heif", ".jxl", ".jp2", ".j2k", ".jpx", ".psd", ".tga", ".ppm", ".pgm", ".pbm", ".pcx", ".ico", ".dds"}
BOXES = {".cbz", ".zip", ".cbr", ".rar", ".cb7", ".7z", ".cbt", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".epub", ".pdf", ".mobi", ".azw", ".azw3", ".prc", ".docx", ".pptx", ".odt", ".xps", ".oxps", ".kepub", ".cba", ".lzh", ".lha", ".cab", ".iso", ".arj", ".wim"}
IGNORE = {".txt", ".nfo", ".url", ".db", ".ini", ".json", ".xml", ".html", ".htm", ".css", ".js", ".log", ".md", ".lnk", ".sfv", ".torrent", ".mp3", ".mp4", ".mkv", ".exe", ".dll", ".part", ".tmp", ".opf", ".ncx", ".csv", ".rtf", ".ttf", ".otf"}
MAX_ENTRY = 300 * 2**20
MAX_TOTAL = 12 * 2**30
MAX_PIXELS = 160_000_000
MAX_DEPTH = 8
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
_pdf_lock = threading.RLock()              # PDFium can only do one thing at a time


def _plugins():
    for m, f in (("pillow_heif", "register_heif_opener"), ("pillow_jxl", None)):
        try:
            mod = __import__(m)
            if f:
                getattr(mod, f)()
        except Exception:
            pass


_plugins()


class BadFile(Exception):
    """A file we can't use, with a message fit to show the user."""


@dataclass
class PageRef:
    name: str
    load: Callable[[], Image.Image]


@dataclass
class SourceChapter:
    source: str
    name: str                       # chapter folder or file name, without extension
    spec: dict                      # how to open it again
    parent: str = ""                # folder above it, often the series
    count: int = 0
    info: dict = field(default_factory=dict)


def natural_key(name: str):
    """page2 before page10."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.casefold()) for p in re.split(r"(\d+)", str(name)) if p]


def _hidden(parts) -> bool:
    return any(p.startswith(".") or p in ("__MACOSX", "Thumbs.db") for p in parts)


def _xml(raw: bytes):
    if len(raw) > 4 * 2**20 or b"<!ENTITY" in raw:
        return None
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return None


def comic_info(raw: bytes) -> dict:
    root = _xml(raw)
    if root is None:
        return {}
    keep = {"Series": "series", "Title": "title", "Number": "number", "Volume": "volume", "Writer": "author", "Penciller": "artist"}
    return {keep[e.tag]: e.text.strip() for e in root if e.tag in keep and e.text and e.text.strip()}


# ---- pictures

def to_rgb(im: Image.Image) -> Image.Image:
    im = ImageOps.exif_transpose(im)
    if im.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
        a = np.asarray(im, dtype=np.float32)
        im = Image.fromarray(np.clip(a / (257 if a.max() > 255 else 1), 0, 255).astype(np.uint8))
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
    return im.convert("RGB")


def load_image(raw: bytes, name: str = "page", frame: int = 0) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(raw))
        if frame:
            im.seek(frame)
        im.load()
        return to_rgb(im)
    except Exception as e:
        raise BadFile(f"“{PurePosixPath(name).name}” is damaged and can't be read.") from e


def compact(im: Image.Image) -> Image.Image:
    """Black-and-white pages are kept in one channel: a third of the space, and faster to save."""
    if im.mode != "RGB":
        return im
    a = np.asarray(im)[::3, ::3].astype(np.int16)
    return im.convert("L") if max(np.abs(a[..., 0] - a[..., 1]).max(), np.abs(a[..., 1] - a[..., 2]).max()) <= 6 else im


def split_spread(im: Image.Image) -> list[Image.Image]:
    """A two-page scan as [right page, left page]; anything else as it is. Art that runs across both pages is left whole."""
    w, h = im.size
    if w < h * 1.15 or w > h * 2.2:
        return [im]
    lo, hi = int(w * .44), int(w * .56)
    dark = (255 - np.asarray(im.convert("L"), dtype=np.float32)[:, lo:hi]).mean(0)
    k = max(5, w // 250) | 1
    smooth = np.convolve(dark, np.ones(k) / k, "valid")
    x = lo + k // 2 + int(np.argmin(smooth))
    if smooth.min() > 14:
        # no blank gutter; a solid black one is fine too
        light = np.convolve(255 - dark, np.ones(k) / k, "valid")
        if light.min() > 10:
            return [im]
        x = lo + k // 2 + int(np.argmin(light))
    return [im.crop((x, 0, w, h)), im.crop((0, 0, x, h))]


def split_strip(im: Image.Image) -> list[Image.Image]:
    """A long webtoon strip, cut into pages at the emptiest places."""
    w, h = im.size
    if h < 3.2 * w or h < 2400:
        return [im]
    g = np.asarray(im.convert("L").resize((min(w, 200), h)), dtype=np.float32)
    busy = np.convolve(g.std(1), np.ones(9) / 9, "same")
    want, out, y = int(1.6 * w), [], 0
    while h - y > 2.4 * w:
        a, b = y + int(1.0 * w), min(y + int(2.3 * w), h - int(.3 * w))
        rows = np.arange(a, b)
        cut = int(rows[np.argmin(busy[a:b] + 6 * np.abs(rows - (y + want)) / want)])
        out.append(im.crop((0, y, w, cut)))
        y = cut
    return [*out, im.crop((0, y, w, h))]


# ---- containers

def sniff(path: Path) -> str:
    """zip, rar, 7z, tar, pdf, mobi, image or '' (from the file's first bytes)."""
    try:
        with open(path, "rb") as f:
            head = f.read(600)
    except OSError:
        return ""
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if head[:4] == b"Rar!":
        return "rar"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if b"%PDF-" in head:
        return "pdf"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "mobi"
    if head[257:262] == b"ustar":
        return "tar"
    if head[:2] == b"\x1f\x8b" or head[:3] == b"BZh" or head[:6] == b"\xfd7zXZ\x00":
        import tarfile
        return "tar" if tarfile.is_tarfile(path) else ""
    try:
        with Image.open(path):
            return "image"
    except Exception:
        pass
    return "other" if path.suffix.lower() in (".lzh", ".lha", ".cab", ".iso", ".arj", ".wim") else ""


class Box:
    """Something with pages in it. `names` lists every entry; pictures are read with `load`."""
    info: dict = {}
    ordered = False                  # names are already in reading order

    def __init__(self, path: Path, name: str, tmp: Path):
        self.path, self.label, self.tmp = path, name, tmp

    def names(self) -> list[str]: ...

    def read(self, name: str) -> bytes: ...

    def load(self, name: str) -> Image.Image:
        return load_image(self.read(name), name)


class ZipBox(Box):
    def __init__(self, *a):
        super().__init__(*a)
        try:
            with zipfile.ZipFile(self.path) as z:
                self.items = {i.filename.replace("\\", "/"): i for i in z.infolist() if not i.is_dir()}
        except (zipfile.BadZipFile, OSError, NotImplementedError) as e:
            raise BadFile(f"“{self.label}” is damaged or isn't complete.") from e
        if any(i.flag_bits & 1 for i in self.items.values()):
            raise BadFile(f"“{self.label}” is password protected. Unlock it first, then add it again.")
        if sum(i.file_size for i in self.items.values()) > MAX_TOTAL or any(i.file_size > MAX_ENTRY and PurePosixPath(n).suffix.lower() in IMAGES for n, i in self.items.items()):
            raise BadFile(f"“{self.label}” is too large to open safely.")
        self.order = None
        if "META-INF/container.xml" in self.items:
            self._epub()

    def names(self):
        return self.order if self.order else list(self.items)

    def read(self, name):
        try:
            with zipfile.ZipFile(self.path) as z:
                return z.read(self.items[name])
        except Exception as e:
            raise BadFile(f"“{PurePosixPath(name).name}” is damaged and can't be read.") from e

    def _epub(self):
        """Pictures in the book's own order."""
        if "META-INF/rights.xml" in self.items or "META-INF/sinf.xml" in self.items:
            raise BadFile(f"“{self.label}” is copy protected, so it can't be opened here.")
        root = _xml(self.read("META-INF/container.xml"))
        opf = next((e.get("full-path") for e in (root.iter() if root is not None else []) if e.tag.endswith("rootfile")), None)
        doc = _xml(self.read(opf)) if opf in self.items else None
        if doc is None:
            return
        base = PurePosixPath(opf).parent
        near = lambda b, href: os.path.normpath(str(PurePosixPath(b) / unquote(href.split("#")[0]))).replace("\\", "/")
        text = lambda tag: next((e.text.strip() for e in doc.iter() if e.tag.endswith("}" + tag) and e.text and e.text.strip()), "")
        self.info = {k: v for k, v in (("series", text("title")), ("author", text("creator"))) if v}
        files = {e.get("id"): near(base, e.get("href", "")) for e in doc.iter() if e.tag.endswith("}item") and e.get("href")}
        seen: list[str] = []
        for ref in (e.get("idref") for e in doc.iter() if e.tag.endswith("}itemref")):
            page = files.get(ref)
            if page not in self.items:
                continue
            found = [page] if PurePosixPath(page).suffix.lower() in IMAGES else [near(PurePosixPath(page).parent, h) for h in re.findall(r"""<(?:img|image)\b[^>]*?(?:src|href)\s*=\s*["']([^"']+)""", self.read(page).decode("utf-8", "replace"), re.I)]
            seen += [f for f in found if f in self.items and f not in seen]
        if seen:
            self.order, self.ordered = seen, True


SEVEN = ROOT / "tools" / "7zip" / "7z.exe"


def _seven(*args) -> subprocess.CompletedProcess:
    # the made-up password makes 7-Zip fail on locked files instead of waiting for someone to type
    return subprocess.run([str(SEVEN), *args, "-pnone", "-sccUTF-8", "-bd", "-y"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class PackedBox(Box):
    """RAR, 7z, tar and the like: listed first, and unpacked to a temporary folder only when a page is needed."""

    def __init__(self, path, name, tmp, kind):
        super().__init__(path, name, tmp)
        self.kind, self.out, self.lock = kind, None, threading.Lock()
        if kind == "tar":
            import tarfile
            try:
                with tarfile.open(path) as z:
                    self.sizes = {i.name: i.size for i in z if i.isfile()}
            except (tarfile.TarError, OSError, EOFError) as e:
                raise BadFile(f"“{name}” is damaged or isn't complete.") from e
        else:
            r = _seven("l", "-slt", str(path))
            said = (r.stdout + r.stderr).decode("utf-8", "replace")
            if "\nEncrypted = +" in said or re.search(r"wrong password|encrypted archive", said, re.I):
                raise BadFile(f"“{name}” is password protected. Unlock it first, then add it again.")
            if r.returncode > 1:
                raise BadFile(f"“{name}” is damaged or isn't complete.")
            self.sizes = {}
            for part in said.replace("\r", "").split("\n----------\n")[-1].split("\n\n"):
                f = dict(l.split(" = ", 1) for l in part.split("\n") if " = " in l)
                if f.get("Path") and f.get("Folder") != "+" and not f.get("Attributes", "").startswith("D"):
                    self.sizes[f["Path"].replace("\\", "/")] = int(f.get("Size") or 0)
        if sum(self.sizes.values()) > MAX_TOTAL:
            raise BadFile(f"“{name}” is too large to open safely.")

    def names(self):
        return list(self.sizes)

    def unpack(self) -> Path:
        with self.lock:
            if self.out:
                return self.out
            out = Path(tempfile.mkdtemp(dir=self.tmp))
            if self.kind == "tar":
                import tarfile
                try:
                    with tarfile.open(self.path) as z:
                        z.extractall(out, members=[m for m in z if m.isfile()], filter="data")
                except (tarfile.TarError, OSError, EOFError):
                    pass                               # whatever did come out is still usable
            else:
                _seven("x", "-bso0", f"-o{out}", str(self.path))
            disk = {p.relative_to(out).as_posix(): p for p in out.rglob("*") if p.is_file() and not p.is_symlink()}
            if not disk:
                raise BadFile(f"“{self.label}” couldn't be unpacked. It may be damaged.")
            self.where = {n: disk[n] for n in self.sizes if n in disk}
            # a few characters can't be used in Windows file names, so match the rest by order
            lost, spare = [n for n in self.sizes if n not in disk], [k for k in disk if k not in self.sizes]
            if len(lost) == len(spare):
                self.where |= {n: disk[k] for n, k in zip(sorted(lost, key=natural_key), sorted(spare, key=natural_key))}
            self.out = out
            return out

    def read(self, name):
        self.unpack()
        p = self.where.get(name)
        if not p:
            raise BadFile(f"“{PurePosixPath(name).name}” is damaged and can't be read.")
        return p.read_bytes()


class PdfBox(Box):
    ordered = True

    def __init__(self, *a):
        super().__init__(*a)
        import pypdfium2 as pdfium
        with _pdf_lock:
            try:
                self.doc = pdfium.PdfDocument(str(self.path))
                self.n = len(self.doc)
                meta = self.doc.get_metadata_dict()
            except pdfium.PdfiumError as e:
                raise BadFile(f"“{self.label}” is password protected. Unlock it first, then add it again." if "assword" in str(e) else f"“{self.label}” is damaged and can't be opened.") from e
        title = (meta.get("Title") or "").strip()
        if title and not re.search(r"\.(docx?|indd|pdf|ai|psd)$|untitled|microsoft|^\W*$", title, re.I):
            self.info = {"pdf_title": title}
        if (meta.get("Author") or "").strip() and len(meta["Author"]) < 60:
            self.info = {**self.info, "author": meta["Author"].strip()}

    def names(self):
        return [f"page {i + 1}.pdfpage" for i in range(self.n)]

    def load(self, name):
        import pypdfium2.raw as raw
        i = int(re.search(r"\d+", name)[0]) - 1
        with _pdf_lock:
            try:
                page = self.doc[i]
                w, h = page.get_size()
                # draw it at the size of the scan inside, so nothing is lost or blown up
                best = 0.0
                for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
                    l, b, r, t = o.get_bounds()
                    if (r - l) * (t - b) > .3 * w * h:
                        px = o.get_px_size()
                        best = max(best, max(px) / max(r - l, t - b, 1))
                long = max(w, h)
                scale = min(max(best or 2200 / long, 1200 / long), 4200 / long)
                im = page.render(scale=scale).to_pil()
                page.close()
                return im.convert("RGB")
            except Exception as e:
                raise BadFile(f"Page {i + 1} of “{self.label}” is damaged and can't be read.") from e

    def close(self):
        with _pdf_lock:
            self.doc.close()


class MobiBox(Box):
    """Kindle files without copy protection: the pictures are stored one after another."""
    ordered = True

    def __init__(self, *a):
        super().__init__(*a)
        b = self.path.read_bytes()
        try:
            n = struct.unpack_from(">H", b, 76)[0]
            at = [struct.unpack_from(">I", b, 78 + 8 * i)[0] for i in range(n)] + [len(b)]
            if struct.unpack_from(">H", b, at[0] + 12)[0]:
                raise BadFile(f"“{self.label}” is copy protected, so it can't be opened here.")
            self.parts = {}
            for i in range(n):
                r = b[at[i]:at[i + 1]]
                if r[:3] == b"\xff\xd8\xff" or r[:8] == b"\x89PNG\r\n\x1a\n" or r[:4] == b"GIF8":
                    try:
                        with Image.open(io.BytesIO(r)) as im:
                            if min(im.size) >= 400:        # skips thumbnails and ornaments
                                self.parts[f"{i:05d}.img"] = r
                    except Exception:
                        pass
        except (struct.error, IndexError) as e:
            raise BadFile(f"“{self.label}” is damaged and can't be opened.") from e

    def names(self):
        return list(self.parts)

    def read(self, name):
        return self.parts[name]


def open_box(path: Path, name: str, tmp: Path) -> Box | None:
    k = sniff(path)
    if k == "zip":
        return ZipBox(path, name, tmp)
    if k in ("rar", "7z", "tar", "other"):
        return PackedBox(path, name, tmp, k)
    if k == "pdf":
        return PdfBox(path, name, tmp)
    if k == "mobi":
        return MobiBox(path, name, tmp)
    return None


def _is_page(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in IMAGES | {".pdfpage", ".img"}


def _inside(box: Box) -> tuple[dict[str, list[str]], list[str]]:
    """Pages by folder, and files inside that are books themselves."""
    groups: dict[str, list[str]] = {}
    books = []
    for n in box.names():
        p = PurePosixPath(n)
        if _hidden(p.parts):
            continue
        if _is_page(n):
            groups.setdefault("" if box.ordered or str(p.parent) == "." else str(p.parent), []).append(n)
        elif p.suffix.lower() in BOXES:
            books.append(n)
    if not box.ordered:
        for g in groups.values():
            g.sort(key=natural_key)
    return groups, sorted(books, key=natural_key)


@contextmanager
def _workspace() -> Iterator[Path]:
    d = Path(tempfile.mkdtemp(prefix="manga-"))
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _reach(spec: dict, tmp: Path) -> Box:
    """The box a spec points to, opening boxes inside boxes on the way."""
    path, name = Path(spec["path"]), Path(spec["path"]).name
    if not path.exists():
        raise BadFile(f"“{name}” isn't there any more. Put it back, or add it again from its new place.")
    box = open_box(path, name, tmp)
    for inner in spec.get("inner", []):
        if box is None:
            break
        f = tmp / f"{len(list(tmp.iterdir()))}{PurePosixPath(inner).suffix}"
        f.write_bytes(box.read(inner))
        box = open_box(f, PurePosixPath(inner).name, tmp)
    if box is None:
        raise BadFile(f"“{name}” can't be opened as manga.")
    return box


@contextmanager
def open_pages(spec: dict) -> Iterator[list[PageRef]]:
    """The pages of a chapter, ready to load one by one, in any order and from several threads."""
    if "files" in spec:
        out = []
        for f in map(Path, spec["files"]):
            try:
                with Image.open(f) as im:
                    n = getattr(im, "n_frames", 1) if im.format == "TIFF" else 1
            except Exception:
                n = 1

            def load(f=f, frame=0):
                try:
                    return load_image(f.read_bytes(), f.name, frame)
                except OSError as e:
                    raise BadFile(f"“{f.name}” isn't there any more, or Windows wouldn't open it.") from e
            out += [PageRef(f.name if n == 1 else f"{f.name} ({i + 1})", lambda f=f, i=i, load=load: load(f, i)) for i in range(n)]
        yield out
        return
    with _workspace() as tmp:
        box = _reach(spec, tmp)
        try:
            groups, _ = _inside(box)
            yield [PageRef(n.replace(".pdfpage", ""), lambda n=n: box.load(n)) for n in groups.get(spec.get("group", ""), [])]
        finally:
            if hasattr(box, "close"):
                box.close()


def _chapters_in(path: Path, spec: dict, name: str, parent: str, tmp: Path, problems: list[str], depth=0) -> list[SourceChapter]:
    box = _reach(spec, tmp)
    try:
        groups, books = _inside(box)
        info = dict(box.info)
        xml = next((n for n in box.names() if PurePosixPath(n).name.lower() == "comicinfo.xml"), None)
        if xml:
            try:
                info |= comic_info(box.read(xml))
            except BadFile:
                pass
        out = []
        stem = PurePosixPath(name).stem
        for g in sorted(groups, key=natural_key):
            alone = len(groups) == 1 and not books
            out.append(SourceChapter(str(path), stem if alone or not g else PurePosixPath(g).name, {**spec, "group": g}, parent if alone or not g else stem, len(groups[g]), info))
        if depth < 2:
            for b in books:
                try:
                    out += _chapters_in(path, {"path": spec["path"], "inner": [*spec.get("inner", []), b]}, PurePosixPath(b).name, PurePosixPath(b).parent.name or stem, tmp, problems, depth + 1)
                except BadFile as e:
                    problems.append(str(e))
        return out
    finally:
        if hasattr(box, "close"):
            box.close()


def open_paths(paths: list[str | Path], tell: Callable[[int], None] = lambda n: None) -> tuple[list[SourceChapter], list[str]]:
    """Everything the user picked, as chapters, plus messages about what couldn't be opened."""
    chapters: list[SourceChapter] = []
    problems: list[str] = []
    loose: list[Path] = []
    skipped = 0

    def book(p: Path) -> bool:
        with _workspace() as tmp:
            try:
                found = _chapters_in(p, {"path": str(p)}, p.name, p.parent.name, tmp, problems)
                if not found:
                    problems.append(f"“{p.name}” has no pictures in it.")
                chapters.extend(found)
            except BadFile as e:
                problems.append(str(e))
        tell(len(chapters))
        return True

    def kind(p: Path) -> str:
        s = p.suffix.lower()
        if s in IGNORE:
            return ""
        if s in IMAGES:
            return "image"
        k = sniff(p)
        return "image" if k == "image" else "book" if k else ("bad" if s in BOXES else "")

    def folder(d: Path, depth=0):
        nonlocal skipped
        try:
            items = sorted((x for x in d.iterdir() if not _hidden([x.name])), key=lambda x: natural_key(x.name))
        except OSError:
            problems.append(f"Windows wouldn't let me open the folder “{d.name}”.")
            return
        pics = []
        for x in items:
            if x.is_dir():
                continue
            k = kind(x)
            if k == "image":
                pics.append(x)
            elif k == "book":
                book(x)
            elif k == "bad":
                problems.append(f"“{x.name}” is damaged or isn't complete.")
            else:
                skipped += x.suffix.lower() not in IGNORE
        if pics:
            xml = d / "ComicInfo.xml"
            chapters.append(SourceChapter(str(d), d.name, {"files": [str(p) for p in pics]}, d.parent.name, len(pics), comic_info(xml.read_bytes()) if xml.is_file() else {}))
            tell(len(chapters))
        for x in items:
            if x.is_dir() and not x.is_symlink() and depth < MAX_DEPTH:
                folder(x, depth + 1)

    for raw in paths:
        p = Path(raw).resolve()
        if not p.exists():
            problems.append(f"“{p.name}” isn't there any more.")
        elif p.is_dir():
            before = len(chapters), len(problems)
            folder(p)
            if (len(chapters), len(problems)) == before:
                problems.append(f"The folder “{p.name}” has no manga pages in it.")
        else:
            k = kind(p)
            if k == "image":
                loose.append(p)
            elif k == "book":
                book(p)
            elif k == "bad":
                problems.append(f"“{p.name}” is damaged or isn't complete.")
            else:
                problems.append(f"“{p.name}” isn't something with manga pages in it.")
    if loose:
        chapters.append(SourceChapter(str(loose[0].parent), loose[0].parent.name if len(loose) > 1 else loose[0].stem, {"files": [str(p) for p in loose]}, loose[0].parent.parent.name, len(loose)))
    if skipped:
        problems.append(f"Skipped {skipped} {'file' if skipped == 1 else 'files'} without manga pages.")
    return chapters, problems
