"""Turns a page of Japanese into English: whole page at once, with earlier pages and the series glossary, and checked line by line."""
from __future__ import annotations
import difflib, json, re
from PIL import Image
from .llm import Chat, ModelError

JAPANESE = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u30fc\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9d]")
ONLY_MARKS = re.compile(r"^[\s.…・。、！？!?~〜ー―—\-♪♥♡★☆()（）「」『』\"']*$")

SYSTEM = """You translate Japanese manga into natural, idiomatic English, as a professional manga translator would for publication.
You get one page's texts in the order they're read{see}. Use the whole page and the earlier pages to work out who is speaking, to whom, and which pronouns to use.
- Make every line sound like something that person would really say. Keep each speaker's tone: rough, polite, childish, old-fashioned.
- {honorifics}
- Sentences are often split across several texts. Split the English the same way, so each text holds its own part.
- Keep lines short enough for a speech bubble.
- Texts marked [sound effect] become a short English sound effect or action word, such as WHOOSH, THUD, STARE. No asterisks.
- Names and terms in the glossary must be written exactly as given.
- The Japanese was read by a computer. If a character is clearly misread, translate what was meant.
- Never leave Japanese in the answer, never add notes, never merge, skip or reorder texts."""


def marks(ja: str) -> str:
    """Texts with no words in them, such as ？ or ……, don't need a model."""
    t = ja.translate(str.maketrans({"！": "!", "？": "?", "…": ".", "・": ".", "。": ".", "、": ",", "〜": "~", "ー": "—", "―": "—", "（": "(", "）": ")"}))
    return re.sub(r"\.{2,}", "...", t).strip()


def system_prompt(chat: Chat, style: dict) -> str:
    return SYSTEM.format(
        see=" and a picture of the page" if chat.model.sees_page else "",
        honorifics="Keep Japanese honorifics (-san, -kun, -sama, -senpai) exactly where the Japanese has them, and never add one it doesn't have." if style.get("honorifics", True) else "Drop Japanese honorifics and show respect or closeness through wording instead.",
    ) + (f"\nAbout this series: {style['notes'].strip()}" if (style.get("notes") or "").strip() else "")


def used_terms(glossary: list[dict], texts: list[str]) -> list[dict]:
    joined = "\n".join(texts)
    return [g for g in glossary if g["ja"] and g["ja"] in joined]


def _context(glossary, history, texts, limit=2600) -> str:
    out = []
    terms = used_terms(glossary, texts + [ja for page in history for ja, _ in page])
    if terms:
        out.append("Glossary:\n" + "\n".join(f"{g['ja']} = {g['en']}" + (f" ({g['note']})" if g.get("note") else "") for g in terms))
    pages, size = [], 0
    for page in reversed(history):                  # newest pages matter most
        t = "\n".join(f"{ja} => {en}" for ja, en in page if en)
        size += len(t)
        if size > limit:
            break
        pages.append(t)
    if pages:
        out.append("Earlier pages:\n" + "\n\n".join(reversed(pages)))
    return "\n\n".join(out) + ("\n\n" if out else "")


def problems(asked: dict[str, str], answer: dict, echo: bool) -> dict[str, str]:
    """What's wrong with an answer, by key. Catches skipped, shifted and untranslated lines."""
    bad = {}
    for k, ja in asked.items():
        v = answer.get(k)
        en = (v.get("en") if isinstance(v, dict) else v) if v is not None else None
        if not isinstance(en, str) or not en.strip():
            bad[k] = "missing"
        elif JAPANESE.search(en):
            bad[k] = "still Japanese"
        elif len(_bare(ja)) >= 10 and (len(_bare(ja)) >= 16 and len(en.strip()) < 1.5 * len(_bare(ja)) or ja.strip().endswith(("？", "?")) and "?" not in en):
            bad[k] = "cut short"                     # whole sentences this long run to twice as many letters or more
        elif echo and isinstance(v, dict):
            want, got = _bare(ja)[:8], _bare(LABEL.sub("", v.get("ja") or ""))[:8]       # it often copies our label too
            if len(got) > 1:                         # "the first few characters" can be as few as two
                want = want[:len(got)]
            if want and difflib.SequenceMatcher(None, want, got).ratio() < .5:
                bad[k] = "answers a different text"
    if not bad and len(asked) > 3:
        en = [(answer[k]["en"] if isinstance(answer[k], dict) else answer[k]).strip().lower() for k in asked]
        ja = list(asked.values())
        for i in range(1, len(en)):                  # the same long line twice for different Japanese
            if en[i] == en[i - 1] and len(en[i]) > 14 and ja[i] != ja[i - 1]:
                bad[list(asked)[i]] = "repeats the line before"
    return bad


LABEL = re.compile(r"^\s*\[?\s*(sound(\s*effect)?|sfx)\s*\]\s*", re.I)      # small models copy it in pieces


def _bare(s: str) -> str:
    return re.sub(r"[\s.…・。、！？!?「」『』ー―]", "", s)


def _schema(keys, echo):
    v = {"type": "object", "properties": {"ja": {"type": "string"}, "en": {"type": "string"}}, "required": ["ja", "en"], "additionalProperties": False} if echo else {"type": "string"}
    return {"type": "object", "properties": {k: v for k in keys}, "required": list(keys), "additionalProperties": False}


def _parse(raw: str) -> dict:
    try:
        d = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def translate_page(chat: Chat, blocks: list[dict], image: Image.Image | None = None, history: list[list[tuple[str, str]]] = (), glossary: list[dict] = (), style: dict | None = None) -> list[str]:
    """English for every block, in order. Raises ModelError only if the model can't do it at all."""
    style = style or {}
    out = [marks(b["ja"]) if ONLY_MARKS.match(b["ja"]) else "" for b in blocks]
    todo = [i for i, b in enumerate(blocks) if not ONLY_MARKS.match(b["ja"])]
    if not todo:
        return out
    if chat.model.kind == "plamo":
        return _plamo(chat, blocks, out, todo, history, glossary)
    keys = {f"{n:03d}": i for n, i in enumerate(todo, 1)}
    label = lambda i: ("[sound effect] " if blocks[i]["kind"] == "sfx" else "") + blocks[i]["ja"]
    asked = {k: blocks[i]["ja"] for k, i in keys.items()}
    echo = not chat.model.thinking and chat.model.kind != "claude"     # quick answers slip a line now and then
    system, context = system_prompt(chat, style), _context(list(glossary), list(history), list(asked.values()))
    shape = 'For each key give "ja", the first few characters of that text copied exactly, and "en", its complete English on one line, without line breaks.' if echo else "Return a JSON object with the same keys and the English as values."
    got: dict[str, str] = {}
    note = ""
    for attempt in range(3):
        left = {k: label(i) for k, i in keys.items() if k not in got}
        ask = context + "This page:\n" + json.dumps({k: label(i) for k, i in keys.items()}, ensure_ascii=False, indent=0)
        if len(left) < len(keys):
            ask += "\n\nAlready done:\n" + "\n".join(f"{k}: {v}" for k, v in got.items()) + "\n\nTranslate only these keys: " + ", ".join(left)
        answer = _parse(chat.ask(system, f"{ask}\n\n{shape}{note}", image, _schema(left, echo), temperature=.3 + .2 * attempt))
        bad = problems({k: asked[k] for k in left}, answer, echo)
        shifted = "answers a different text" in bad.values()
        for k in left:
            if k not in bad and not shifted:
                v = answer[k]
                got[k] = (v["en"] if isinstance(v, dict) else v).strip()
        if len(got) == len(keys):
            break
        note = "\nTake care: the last answer skipped or mixed up some texts. Every key needs the English of its own Japanese."
    for k, i in keys.items():                        # anything still missing is asked for by itself
        if k not in got:
            v = _parse(chat.ask(system, context + f"This page:\n{json.dumps(asked, ensure_ascii=False)}\n\nTranslate only this text: {label(i)}\nReturn JSON with the key en.", image,
                                {"type": "object", "properties": {"en": {"type": "string"}}, "required": ["en"], "additionalProperties": False})).get("en", "")
            got[k] = v.strip() if isinstance(v, str) and not JAPANESE.search(v) else ""
        out[i] = tidy(got[k], blocks[i]["kind"])
    if not any(out[i] for i in todo):
        raise ModelError("The model gave no usable translation for this page. Try again, or pick another model.", "empty")
    return out


def tidy(en: str, kind: str) -> str:
    en = re.sub(r"\s+", " ", LABEL.sub("", en)).strip()      # smaller models add line breaks and long rows of dots
    en = re.sub(r"\.{4,}|…+", "...", en)
    if kind == "sfx":
        en = en.strip("*[]() ").strip()
    if len(en) > 1 and en[0] == en[-1] == '"' and en.count('"') == 2:
        en = en[1:-1]
    return en


def _plamo(chat, blocks, out, todo, history, glossary):
    terms = used_terms(list(glossary), [blocks[i]["ja"] for i in todo])
    system = "[plamo-translate]\ntarget_lang=en\nsource_lang=ja" + "".join(f"\nglossary={g['ja']} => {g['en']}" for g in terms) + "\n---\nDialogue from a manga."
    turns = [m for p in list(history)[-2:] for ja, en in p if en for m in ({"role": "user", "content": ja}, {"role": "assistant", "content": en})][-24:]
    for i in todo:
        ja = blocks[i]["ja"]
        en = chat.ask(system, ja, max_tokens=300, temperature=0, turns=turns).strip()
        out[i] = tidy("" if JAPANESE.search(en) else en, blocks[i]["kind"])
        turns += [{"role": "user", "content": ja}, {"role": "assistant", "content": en}]
    return out


def translate_one(chat: Chat, blocks: list[dict], i: int, image=None, history=(), glossary=(), style=None, wish: str = "") -> str:
    """A fresh translation of one block, knowing the rest of the page."""
    b = blocks[i]
    if ONLY_MARKS.match(b["ja"]):
        return marks(b["ja"])
    if chat.model.kind == "plamo":
        return translate_page(chat, [b], None, history, glossary, style)[0]
    page = "\n".join(f"{n + 1}. {x['ja']} => {x.get('en') or '?'}" for n, x in enumerate(blocks))
    ask = _context(list(glossary), list(history), [x["ja"] for x in blocks]) + f"This page so far:\n{page}\n\nGive a better translation of text {i + 1} only{' (a sound effect)' if b['kind'] == 'sfx' else ''}: {b['ja']}\nIt must differ from the current one." + (f"\nThe editor asks: {wish.strip()}" if wish.strip() else "") + "\nReturn JSON with the key en."
    schema = {"type": "object", "properties": {"en": {"type": "string"}}, "required": ["en"], "additionalProperties": False}
    same = lambda x: re.sub(r"\W+", "", x).lower()
    tried = [b.get("en") or ""]
    for t in (.6, .9, 1.1):
        extra = "\nAlready tried: " + "; ".join(tried) if any(tried) else ""
        en = _parse(chat.ask(system_prompt(chat, style or {}), ask + extra, image, schema, temperature=t)).get("en", "")
        if isinstance(en, str) and en.strip() and not JAPANESE.search(en):
            en = tidy(en, b["kind"])
            if same(en) not in map(same, tried):
                return en
            tried.append(en)
    raise ModelError("The model didn't come up with a new translation. Try again, or type your own.", "empty")


def find_terms(chat: Chat, texts: list[str], known: list[dict]) -> list[dict]:
    """Names and special terms in a chapter, so they're spelled the same way on every page."""
    if chat.model.kind == "plamo":
        return []
    have, found = {g["ja"] for g in known}, {}
    joined, chunk, chunks = "\n".join(texts), "", []
    for t in texts:
        if len(chunk) + len(t) > 2200:
            chunks.append(chunk)
            chunk = ""
        chunk += t + "\n"
    chunks.append(chunk)
    item = {"type": "object", "properties": {k: {"type": "string"} for k in ("ja", "en", "note")}, "required": ["ja", "en", "note"], "additionalProperties": False}
    schema = {"type": "object", "properties": {"terms": {"type": "array", "items": item, "maxItems": 40}}, "required": ["terms"], "additionalProperties": False}
    for c in chunks[:8]:
        if not c.strip():
            continue
        spelled = "\n".join(f"{g['ja']} = {g['en']}" for g in [*known, *found.values()][:80])
        raw = chat.ask("You prepare glossaries for manga translators.", f"Text from a manga chapter:\n{c}\n" + (f"\nAlready decided:\n{spelled}\n" if spelled else "") +
                       "\nList the names of people and places, and special terms such as skills, spells, ranks and organisations, that need one fixed English spelling. Copy the Japanese exactly, without honorifics. "
                       "A katakana name that is also an everyday Japanese name keeps its Japanese spelling (ハル = Haru, ナナ = Nana); a Western name gets its usual Western spelling. In note, say briefly what it is, with a person's gender if the text shows it. Leave out ordinary words. If there are none, return an empty list.", None, schema, max_tokens=3000, thinking=False)
        for t in _parse(raw).get("terms", []):
            ja, en = str(t.get("ja", "")).strip(), str(t.get("en", "")).strip()
            if 1 < len(ja) <= 20 and en and ja in joined and ja not in have and JAPANESE.search(ja) and not JAPANESE.search(en):
                found.setdefault(ja, dict(ja=ja, en=en, note=str(t.get("note", ""))[:80]))
    return list(found.values())[:60]


def read_text(chat: Chat, crop: Image.Image) -> str:
    """Reads one piece of lettering with the translator model instead of the OCR model."""
    k = max(1, 280 / max(crop.size))
    big = crop.resize((round(crop.width * k), round(crop.height * k)), Image.LANCZOS) if k > 1 else crop
    schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}
    raw = chat.ask("You read Japanese lettering from manga.", "Copy the Japanese in this picture exactly, column by column from right to left, as one line. Leave out the small furigana beside kanji. If there is no text, return an empty string.", big, schema, max_tokens=400, temperature=0, thinking=False)
    return re.sub(r"\s+", "", str(_parse(raw).get("text", "")))


def read_cover(chat: Chat, image: Image.Image) -> dict:
    """The series title and author as printed on a cover, or {} if this page isn't one."""
    if not chat.model.sees_page:
        return {}
    keys = ("title_japanese", "title_english", "author", "volume_or_chapter")
    schema = {"type": "object", "properties": {"is_cover": {"type": "boolean"}, **{k: {"type": "string"} for k in keys}}, "required": ["is_cover", *keys], "additionalProperties": False}
    d = _parse(chat.ask("You read manga covers.", "Is this the cover or title page of a manga, with the large designed logo of the series on it? A story page with speech bubbles and a small chapter heading is not a cover. "
                        "If it is, copy the series title exactly in Japanese (the big logo, not a subtitle or chapter name), give a natural English title, the author and artist as printed, and any volume or chapter number. Use an empty string for anything the page doesn't show.",
                        image, schema, max_tokens=800, thinking=False))
    return {k: str(d.get(k, "")).strip() for k in keys} if d.get("is_cover") is True else {}
