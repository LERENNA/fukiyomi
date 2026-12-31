"""Works out a manga's title, author and chapter: from the file first, then (only if allowed) by searching a title online."""
from __future__ import annotations
import re
import requests

NOISE = re.compile(r"\((?:digital|raw|jpn?|ja|eng?|scan[^)]*|\d{4})\)|\[(?:raw|digital|jpn?|\d{3,4}p?x?)\]|\b(?:raw|dl-raw(?:\.net)?|rawkuma|digital)\b", re.I)
GENERIC = re.compile(r"^(?:images?|pages?|scans?|new folder(?: \(\d+\))?|downloads?|desktop|documents|pictures|untitled|manga|temp|tmp|img|samples?|comics?|[\d\W_]*)$", re.I)
CHAPTER = [r"第\s*(\d+(?:\.\d+)?)\s*[話回章]", r"(?:chapter|chap|ch|ep|episode)[\s._-]*(\d+(?:\.\d+)?)", r"\bc(\d{2,4}(?:\.\d+)?)\b", r"#\s*(\d+(?:\.\d+)?)", r"(\d+(?:\.\d+)?)\s*話"]
VOLUME = [r"第\s*(\d+)\s*巻", r"(?:volume|vol|v)[\s._-]*(\d+)", r"(\d+)\s*巻"]


def parse_name(name: str, parent: str = "") -> dict:
    """{'series','author','number','volume','sure'} from a file or folder name."""
    s = NOISE.sub(" ", name).replace("_", " ")
    out = dict(series="", author="", number=None, volume="", sure=False)
    if m := re.match(r"\s*\[([^\]]{2,60})\]\s*(.+)", s):
        out["author"], s = m[1].strip(), m[2]
    for key, pats in (("volume", VOLUME), ("number", CHAPTER)):
        for p in pats:
            if m := re.search(p if p.startswith(("第", "(", r"\b", "#")) else r"(?<![A-Za-z])" + p, s, re.I):
                out[key] = float(m[1]) if key == "number" else m[1].lstrip("0") or "0"
                s = s[:m.start()] + " | " + s[m.end():]
                break
    title = next((t for t in (x.strip(" -–—_.,·|") for x in s.split("|")) if t), "")
    if out["number"] is None and not out["volume"] and (m := re.match(r"(.+?)[\s-]+(\d{1,4}(?:\.\d+)?)$", title)):
        title, out["number"] = m[1].strip(" -–—"), float(m[2])
    if out["number"] is None and re.fullmatch(r"\d{1,4}(?:\.\d+)?", name.strip()):
        out["number"] = float(name.strip())
    if GENERIC.match(title) or len(title) < 2:
        title = ""
    if title:
        out["series"], out["sure"] = title, out["number"] is not None or bool(out["volume"])
    elif parent and not GENERIC.match(parent):
        up = parse_name(parent)
        out["series"], out["author"], out["sure"] = up["series"], out["author"] or up["author"], bool(up["series"])
        out["volume"] = out["volume"] or up["volume"]
    return out


# what scanners and printers put in a PDF's title when nobody chose one
JUNK = re.compile(r"^(untitled|scan|scanned|document|img|image|page|microsoft |print|new )|\.(pdf|docx?|jpe?g|png|tiff?|indd|psd)$|^[\W\d_]*$", re.I)


def guess(chapter) -> dict:
    g = parse_name(chapter.name, chapter.parent)
    i = chapter.info or {}
    if i.get("series"):
        g.update(series=i["series"], sure=True)
    if i.get("author") or i.get("artist"):
        g["author"] = i.get("author") or i["artist"]
    if i.get("volume"):
        g["volume"] = i["volume"]
    if i.get("number"):
        try:
            g["number"] = float(i["number"])
        except ValueError:
            pass
    if not g.get("series") and (t := i.get("pdf_title", "").strip()) and not JUNK.search(t):
        g["series"] = parse_name(t, "").get("series") or t
    g["title"] = i.get("title", "")
    return g


QUERY = """query($q:String){Page(perPage:6){media(search:$q,type:MANGA){id siteUrl startDate{year} format coverImage{medium} title{romaji english native} staff(perPage:4){edges{role node{name{full}}}}}}}"""


def look_up(title: str) -> list[dict]:
    """Closest matches on AniList. Sends only the title text, never a page."""
    r = requests.post("https://graphql.anilist.co", json={"query": QUERY, "variables": {"q": title[:120]}}, timeout=12)
    r.raise_for_status()
    out = []
    for m in r.json()["data"]["Page"]["media"]:
        t = m["title"]
        who = [e["node"]["name"]["full"] for e in m["staff"]["edges"] if re.match(r"(story|art|original)", e["role"], re.I)]
        out.append(dict(title=t["english"] or t["romaji"] or t["native"], romaji=t["romaji"] or "", native=t["native"] or "", author=", ".join(dict.fromkeys(who)), year=(m["startDate"] or {}).get("year"), url=m["siteUrl"]))
    return out
