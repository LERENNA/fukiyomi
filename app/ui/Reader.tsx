import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, BookOpen, File, Maximize, Pencil, Scroll, StretchHorizontal } from "lucide-react";
import { api, chapterName, desktop, Page, picture } from "./api";
import { findChapter, useApp } from "./App";

/** Reads right to left. The left side of the screen goes forward, as in a printed manga. */
export default function Reader({ id }: { id: string }) {
  const { series, settings, save, go, fail } = useApp(), found = findChapter(series, id);
  const [pages, setPages] = useState<Page[]>([]), [at, setAt] = useState(0), [quiet, setQuiet] = useState(false), [shift, setShift] = useState(false), [jp, setJp] = useState(false), [end, setEnd] = useState(false);
  const timer = useRef(0), scroller = useRef<HTMLDivElement>(null), mode = settings.reader, rtl = settings.right_to_left;
  useEffect(() => { api(`chapters/${id}`).then(d => { const ps = (d.pages as Page[]).filter(p => !p.error); setPages(ps); setAt(d.chapter.read_page >= ps.length - 1 ? 0 : d.chapter.read_page); }).catch(fail); api(`chapters/${id}`, "PATCH", { opened: true }).catch(() => {}); }, [id]);
  const spreads = useMemo(() => {
    if (mode !== "double") return pages.map((_, i) => [i]);
    const out: number[][] = []; let i = 0; if (shift && pages.length) { out.push([0]); i = 1; }
    while (i < pages.length) { const wide = (n: number) => pages[n] && pages[n].w > pages[n].h; if (wide(i) || i + 1 >= pages.length || wide(i + 1)) out.push([i++]); else { out.push([i, i + 1]); i += 2; } }
    return out;
  }, [pages, mode, shift]);
  const cur = Math.max(0, spreads.findIndex(s => s.includes(at))), show = spreads[cur] || [];
  const s = found?.[0], c = found?.[1], next = s && c && s.chapters[s.chapters.findIndex(x => x.id === c.id) + 1];
  const turn = (d: number) => { if (mode === "scroll") { scroller.current?.scrollBy({ top: d * innerHeight * .85, behavior: "smooth" }); return; } const n = cur + d; if (n >= spreads.length) setEnd(true); else if (n >= 0) { setEnd(false); setAt(spreads[n][0]); } };
  const wake = () => { setQuiet(false); clearTimeout(timer.current); timer.current = window.setTimeout(() => setQuiet(true), 2600); };
  useEffect(() => { wake(); return () => clearTimeout(timer.current); }, []);
  useEffect(() => { if (!pages.length) return; const t = setTimeout(() => api(`chapters/${id}`, "PATCH", { read_page: Math.max(at, ...show) }).catch(() => {}), 400); return () => clearTimeout(t); }, [at, pages.length]);
  useEffect(() => { [1, 2].forEach(d => spreads[cur + d]?.forEach(i => { new Image().src = picture(pages[i]); })); }, [cur, spreads]);
  const leave = () => { desktop?.fullScreen(false); s ? go({ at: "series", id: s.id }) : go({ at: "library" }); };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const f: Record<string, () => void> = { ArrowLeft: () => turn(rtl ? 1 : -1), ArrowRight: () => turn(rtl ? -1 : 1), " ": () => turn(e.shiftKey ? -1 : 1), PageDown: () => turn(1), PageUp: () => turn(-1), ArrowDown: () => turn(1), ArrowUp: () => turn(-1), Home: () => setAt(0), End: () => setAt(pages.length - 1), Escape: leave, o: () => setJp(j => !j) };
      if (f[e.key] && !(mode === "scroll" && /Arrow(Up|Down)/.test(e.key))) { e.preventDefault(); f[e.key](); }
    };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  });
  useEffect(() => { if (mode === "scroll") scroller.current?.querySelector(`[data-i="${at}"]`)?.scrollIntoView(); }, [mode, pages.length]);
  if (!found || !pages.length) return <div className="reader"><button className="btn icon plain solo" aria-label="Back" onClick={leave}><ArrowLeft size={18} /></button><div className="empty full"><span className="spin" /></div></div>;
  const last = Math.max(...show, at);
  return <div className={"reader" + (quiet ? " quiet-ui" : "")} onMouseMove={wake}>
    <header><button className="btn icon plain" aria-label="Back" onClick={leave}><ArrowLeft size={18} /></button><span className="grow title"><strong>{s!.title}</strong><small>{chapterName(c!)}</small></span>
      <span className="group" role="radiogroup" aria-label="Page layout">{([["double", "Two pages", <BookOpen size={16} />], ["single", "One page", <File size={16} />], ["scroll", "Scroll", <Scroll size={16} />]] as const).map(([m, t, i]) => <button key={m} role="radio" aria-checked={mode === m} className={"btn icon" + (mode === m ? " on" : "")} title={t} aria-label={t} onClick={() => save({ reader: m })}>{i}</button>)}</span>
      {mode === "double" && <button className={"btn icon" + (shift ? " on" : "")} aria-pressed={shift} title="Shift by one page, if the pairs don't match" aria-label="Shift by one page" onClick={() => setShift(!shift)}><StretchHorizontal size={16} /></button>}
      <button className={"btn" + (jp ? " on" : "")} aria-pressed={jp} title="Show the original (O)" onClick={() => setJp(!jp)}>Japanese</button>
      <button className="btn icon" title="Edit this page" aria-label="Edit this page" onClick={() => { desktop?.fullScreen(false); go({ at: "edit", chapter: id, page: at }); }}><Pencil size={16} /></button>
      <button className="btn icon" title="Full screen (F11)" aria-label="Full screen" onClick={() => desktop ? desktop.fullScreen(innerHeight < screen.height - 4) : document.documentElement.requestFullscreen?.()}><Maximize size={16} /></button></header>
    {mode === "scroll" ? <div className="scroll-pages" ref={scroller} onScroll={e => { const el = e.currentTarget, m = el.scrollTop + el.clientHeight / 2; for (const x of el.children as any) if (x.offsetTop <= m && x.offsetTop + x.offsetHeight > m) { const i = +x.dataset.i; if (i >= 0 && i !== at) setAt(i); } }}>
      {pages.map((p, i) => <img key={p.id} data-i={i} loading={Math.abs(i - at) < 3 ? "eager" : "lazy"} src={picture(p, jp ? "src" : "out")} width={p.w} height={p.h} alt={`Page ${i + 1}`} />)}{next && <button className="btn main next" data-i={-1} onClick={() => go({ at: "read", chapter: next.id })}>Next: {chapterName(next)}</button>}</div>
      : <div className={"book-open" + (rtl ? " rtl" : "")}>
        <button className="edge l" aria-label={rtl ? "Next page" : "Previous page"} onClick={() => turn(rtl ? 1 : -1)} /><button className="edge r" aria-label={rtl ? "Previous page" : "Next page"} onClick={() => turn(rtl ? -1 : 1)} />
        {end ? <div className="the-end"><h1>End of {chapterName(c!).toLowerCase()}</h1>{next ? <button className="btn main big" onClick={() => go({ at: "read", chapter: next.id })}>Read {chapterName(next)}</button> : <p>That's the last chapter in your library.</p>}<button className="btn" onClick={leave}>Back to {s!.title}</button></div>
          : show.map(i => <img key={pages[i].id} src={picture(pages[i], jp ? "src" : "out")} alt={`Page ${i + 1}`} draggable={false} className={show.length > 1 ? "half" : ""} />)}</div>}
    <footer><span>{show.length > 1 ? `${show[0] + 1}–${last + 1}` : at + 1} of {pages.length}</span><input type="range" dir={rtl ? "rtl" : "ltr"} min={0} max={pages.length - 1} value={at} aria-label="Page" onChange={e => { setEnd(false); const n = +e.target.value; setAt(n); if (mode === "scroll") scroller.current?.querySelector(`[data-i="${n}"]`)?.scrollIntoView(); }} /></footer>
  </div>;
}
