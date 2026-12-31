import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, BookOpen, Columns2, Download, Eye, EyeOff, Languages, Minus, Plus, RefreshCw, RotateCcw, SquareDashedMousePointer } from "lucide-react";
import { api, Block, chapterName, Page, picture, useSize } from "./api";
import { findChapter, useApp } from "./App";
import { ExportDialog, ModelDialog } from "./dialogs";

const area = (b: Block) => b.frame || b.set?.area || [b.box[0], b.box[1], b.box[2] - b.box[0], b.box[3] - b.box[1]];
type Drag = { id: string; how: string; x: number; y: number; from: number[]; now: number[]; moved: boolean };

export default function Editor({ id, start }: { id: string; start?: number }) {
  const { series, jobs, models, settings, go, fail, say, refresh } = useApp();
  const [pages, setPages] = useState<Page[]>([]), [at, setAt] = useState(start || 0), [sel, setSel] = useState<string | null>(null), [mode, setMode] = useState<"both" | "en">("both"), [zoom, setZoom] = useState(1);
  const [drag, setDrag] = useState<Drag | null>(null), [draw, setDraw] = useState<"text" | "sfx" | null>(null), [box, setBox] = useState<number[] | null>(null), [busy, setBusy] = useState<string | null>(null), [tr, setTr] = useState(false), [exp, setExp] = useState(false);
  const [stage, size] = useSize<HTMLDivElement>(), list = useRef<HTMLDivElement>(null), found = findChapter(series, id), job = jobs.find(j => j.chapter_id === id), on = job && (job.status === "running" || job.status === "queued");
  const load = useCallback(async () => setPages((await api(`chapters/${id}`)).pages), [id]);
  const tick = found?.[1].done;
  useEffect(() => { load().catch(fail); }, [load, tick, job?.status, job?.progress.done]);
  useEffect(() => { api(`chapters/${id}`, "PATCH", { opened: true }).catch(() => {}); }, [id]);
  const p = pages[at], shown = useMemo(() => p?.blocks.filter(b => b.ja || b.en) || [], [p]);
  const put = (np: Page) => setPages(ps => ps.map(x => x.id === np.id ? { ...np, version: np.version + Math.random() } : x));
  const edit = async (b: Block, d: object) => { setBusy(b.id); try { put(await api(`pages/${p.id}/blocks/${b.id}`, "PATCH", d)); } catch (e) { fail(e); } finally { setBusy(null); } };
  const turn = (d: number) => { setAt(a => Math.max(0, Math.min(pages.length - 1, a + d))); setSel(null); };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement; if (/INPUT|TEXTAREA|SELECT/.test(t.tagName) || document.querySelector(".veil")) return;
      if (e.key === "ArrowLeft" || e.key === "PageDown") { e.preventDefault(); turn(1); } if (e.key === "ArrowRight" || e.key === "PageUp") { e.preventDefault(); turn(-1); }
      if (e.key === "Escape") { setDraw(null); setSel(null); } if (e.key === "Delete" && sel) { const b = shown.find(b => b.id === sel); if (b) edit(b, { hidden: true }); }
    };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  });
  useEffect(() => { if (sel) list.current?.querySelector(`[data-id="${sel}"]`)?.scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion:reduce)").matches ? "auto" : "smooth" }); }, [sel]);
  if (!found) return null;
  const [s, c] = found, cols = mode === "both" ? 2 : 1, fit = p?.w ? Math.min((size.w - 32 - (cols - 1) * 16) / cols / p.w, (size.h - 56) / p.h) : 0, k = Math.max(.05, fit) * zoom;

  const down = (e: React.PointerEvent, b: Block, how: string) => { e.stopPropagation(); if (draw) return; (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); setSel(b.id); const a = area(b); setDrag({ id: b.id, how, x: e.clientX, y: e.clientY, from: a, now: a, moved: false }); };
  const move = (e: React.PointerEvent) => {
    if (!drag) return;
    const dx = (e.clientX - drag.x) / k, dy = (e.clientY - drag.y) / k; let [x, y, w, h] = drag.from;
    if (drag.how === "move") { x += dx; y += dy; } else { if (drag.how.includes("e")) w += dx; if (drag.how.includes("s")) h += dy; if (drag.how.includes("w")) { x += dx; w -= dx; } if (drag.how.includes("n")) { y += dy; h -= dy; } }
    w = Math.max(20, w); h = Math.max(14, h); x = Math.max(0, Math.min(p.w - w, x)); y = Math.max(0, Math.min(p.h - h, y));
    setDrag({ ...drag, now: [x, y, w, h], moved: drag.moved || Math.hypot(dx, dy) * k > 3 });
  };
  const up = () => {
    if (!drag) return;
    const b = shown.find(b => b.id === drag.id)!, d = drag;
    if (d.moved) {
      // a moved text keeps its size; a resized one is fitted again
      const pad = b.frame ? 0 : 5, f = d.how === "move" ? [d.now[0] - pad, d.now[1] - pad, d.now[2] + 2 * pad, d.now[3] + 2 * pad] : d.now;
      put({ ...p, blocks: p.blocks.map(x => x.id === b.id ? { ...x, frame: f } : x), version: p.version });
      edit(b, d.how === "move" ? { frame: f, size: b.size ?? b.set?.size ?? null } : { frame: f, size: null });
    }
    setDrag(null);
  };
  const spot = (e: React.PointerEvent) => { const r = (e.currentTarget as HTMLElement).getBoundingClientRect(); return [(e.clientX - r.x) / k, (e.clientY - r.y) / k]; };
  const drawn = async () => {
    const b = box, kind = draw; setBox(null); setDraw(null); if (!b) return;
    const r = [Math.min(b[0], b[2]), Math.min(b[1], b[3]), Math.max(b[0], b[2]), Math.max(b[1], b[3])]; if (r[2] - r[0] < 12 || r[3] - r[1] < 12) return;
    setBusy("new"); say("Reading that area…");
    try { const d = await api(`pages/${p.id}/add`, "POST", { box: r, kind }); put(d.page); setSel(d.block); d.note ? say(d.note, true) : say("Text added."); } catch (e) { fail(e); } finally { setBusy(null); }
  };
  const ready = p && !["new", "found"].includes(p.stage) && !p.error;

  return <div className="editor">
    <header className="tool">
      <button className="btn icon plain" aria-label="Back" onClick={() => go({ at: "series", id: s.id })}><ArrowLeft size={18} /></button>
      <span className="grow title"><strong>{s.title}</strong><small>{chapterName(c)}{on && `, ${job!.progress.message || "in the queue"}`}</small></span>
      <button className={"btn icon" + (mode === "both" ? " on" : "")} aria-pressed={mode === "both"} title="Show the original beside it" aria-label="Show the original beside it" onClick={() => setMode(mode === "both" ? "en" : "both")}><Columns2 size={17} /></button>
      <span className="group"><button className="btn icon" aria-label="Zoom out" onClick={() => setZoom(z => Math.max(.5, z / 1.25))}><Minus size={16} /></button><button className="btn zoom" title="Fit the page" onClick={() => setZoom(1)}>{Math.round(zoom * 100)}%</button><button className="btn icon" aria-label="Zoom in" onClick={() => setZoom(z => Math.min(5, z * 1.25))}><Plus size={16} /></button></span>
      <button className={"btn" + (draw ? " on" : "")} disabled={!ready || !!busy} title="Draw a box around text that was missed" onClick={() => setDraw(draw ? null : "text")}><SquareDashedMousePointer size={16} />Add text</button>
      <button className="btn" onClick={() => setTr(true)} disabled={on}><Languages size={16} />{c.done ? "Translate again" : "Translate"}</button>
      <button className="btn" onClick={() => setExp(true)} disabled={!c.done}><Download size={16} />Export</button>
      <button className="btn main" onClick={() => go({ at: "read", chapter: id })} disabled={!c.done}><BookOpen size={16} />Read</button>
    </header>
    <div className="bench">
      <div className={"stage" + (draw ? " drawing" : "")} ref={stage} onPointerDown={() => !draw && setSel(null)}>
        {draw && <div className="hint">Draw a box around the missed text. <button className={"chip" + (draw === "text" ? " on" : "")} onClick={() => setDraw("text")}>Speech or caption</button><button className={"chip" + (draw === "sfx" ? " on" : "")} onClick={() => setDraw("sfx")}>Sound effect</button></div>}
        {p?.error ? <div className="empty"><h1>This page couldn't be opened</h1><p>{p.error}</p></div> : p && k > 0 && size.w > 0 && <div className="pair" onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)}>
          {(mode === "both" ? ["src", "out"] : ["out"]).map(kind => <figure key={kind} style={{ width: p.w * k }}>
            <figcaption>{kind === "src" ? "Original" : ready ? "Translation" : on ? "Not translated yet" : "Translation"}</figcaption>
            <div className="sheet-of-paper" style={{ width: p.w * k, height: p.h * k }}
              onPointerDown={e => { if (draw) { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); const [x, y] = spot(e); setBox([x, y, x, y]); } }}
              onPointerMove={e => { if (draw && box) { const [x, y] = spot(e); setBox([box[0], box[1], x, y]); } }} onPointerUp={() => draw && box && drawn()}>
              <img src={picture(p, kind as "src" | "out")} alt={`${kind === "src" ? "Original" : "Translated"} page ${at + 1}`} draggable={false} />
              {ready && !draw && shown.map(b => {
                const live = drag?.id === b.id ? drag.now : area(b), a = kind === "src" ? [b.box[0], b.box[1], b.box[2] - b.box[0], b.box[3] - b.box[1]] : live, me = sel === b.id;
                if (b.hidden && kind === "out" && !me) return null;
                return <div key={b.id} className={"spot" + (me ? " sel" : "") + (b.set?.overflow && kind === "out" ? " over" : "") + (b.frame && kind === "out" ? " free" : "")} style={{ left: a[0] * k, top: a[1] * k, width: a[2] * k, height: a[3] * k }}
                  onPointerDown={e => kind === "out" ? down(e, b, "move") : (e.stopPropagation(), setSel(b.id))} title={kind === "src" ? b.ja : undefined}>
                  {me && kind === "out" && (Math.min(a[2], a[3]) * k > 62 ? ["nw", "ne", "sw", "se", "e", "w", "n", "s"] : ["nw", "se"]).map(h => <i key={h} className={"grip " + h} onPointerDown={e => down(e, b, h)} />)}</div>;
              })}
              {box && draw && <div className="lasso" style={{ left: Math.min(box[0], box[2]) * k, top: Math.min(box[1], box[3]) * k, width: Math.abs(box[2] - box[0]) * k, height: Math.abs(box[3] - box[1]) * k }} />}
              {busy && kind === "out" && <span className="spin over-page" />}
            </div></figure>)}
        </div>}
      </div>
      <aside className="lines" ref={list} aria-label="Text on this page">
        {!ready && !p?.error && <p className="quiet pad">{on ? "The text appears here when this page has been read." : "Translate this chapter to see its text here."}</p>}
        {ready && !shown.length && <p className="quiet pad">No text was found on this page. Use “Add text” if something was missed.</p>}
        {ready && shown.map((b, i) => <Line key={b.id + p.id} b={b} n={i + 1} open={sel === b.id} busy={busy === b.id} pick={() => setSel(b.id)} edit={d => edit(b, d)} sfx={settings.sfx}
          redo={async w => { setBusy(b.id); try { put(await api(`pages/${p.id}/blocks/${b.id}/redo`, "POST", { wish: w })); } catch (e) { fail(e); } finally { setBusy(null); } }} />)}
      </aside>
    </div>
    <nav className="strip" aria-label="Pages">{pages.map((q, i) => <button key={q.id} aria-label={`Page ${i + 1}`} aria-current={i === at} className={(i === at ? "on " : "") + (q.stage === "done" ? "" : "wait")} onClick={() => { setAt(i); setSel(null); }} ref={el => { if (i === at) el?.scrollIntoView({ block: "nearest", inline: "center" }); }}>
      {q.error ? <span className="torn">!</span> : <img loading="lazy" src={picture(q, "out")} alt="" draggable={false} />}{q.blocks.some(b => b.set?.overflow && !b.hidden) && <i className="dot" title="Some text is too long for its bubble" />}<small>{i + 1}</small></button>)}</nav>
    {tr && <ModelDialog title={c.done ? "Translate this chapter again" : "Translate this chapter"} note={c.done ? "Text you typed yourself on this chapter will be replaced." : ""} start={c.model || settings.model} models={models} close={() => setTr(false)} pick={async m => { try { await api(`chapters/${id}/translate`, "POST", { model: m, again: c.done >= c.pages }); setTr(false); await refresh(); say("Added to the queue."); } catch (e) { fail(e); } }} />}
    {exp && <ExportDialog chapters={[id]} close={() => setExp(false)} />}
  </div>;
}

function Line({ b, n, open, busy, pick, edit, redo, sfx }: { b: Block; n: number; open: boolean; busy: boolean; pick: () => void; edit: (d: object) => void; redo: (wish: string) => Promise<void>; sfx: string }) {
  const [en, setEn] = useState(b.en), [wish, setWish] = useState(""), ta = useRef<HTMLTextAreaElement>(null);
  useEffect(() => setEn(b.en), [b.en]);
  useEffect(() => { if (ta.current) { ta.current.style.height = "0"; ta.current.style.height = ta.current.scrollHeight + "px"; } }, [en, open]);
  const commit = () => { if (en !== b.en) edit({ en }); }, size = b.size ?? b.set?.size ?? 20, keep = (b.sfx || sfx) === "keep";
  return <div className={"line" + (open ? " open" : "") + (b.hidden ? " gone" : "")} data-id={b.id} onClick={pick}>
    <div className="row"><span className="num">{n}</span><p lang="ja" className="grow">{b.ja}</p>{b.kind === "sfx" && <span className="tag">sound</span>}{b.set?.overflow && !b.hidden && <span className="tag bad" title="Shorten it, or make its box larger">too long</span>}{busy && <span className="spin small" />}</div>
    <textarea ref={ta} rows={1} spellCheck value={en} aria-label={`English for text ${n}`} placeholder={b.hidden ? "Original shown" : "Type the English"} onFocus={pick} onChange={e => setEn(e.target.value)} onBlur={commit} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.blur(); } if (e.key === "Escape") { setEn(b.en); } }} />
    {open && <div className="more">
      <form className="row" onSubmit={e => { e.preventDefault(); redo(wish).then(() => setWish("")); }}><input className="grow" placeholder="How should it change? (optional)" aria-label="How should it change?" value={wish} onChange={e => setWish(e.target.value)} /><button className="btn" disabled={busy}><RefreshCw size={14} />Retranslate</button></form>
      <div className="row">
        <span className="group" role="group" aria-label="Text size"><button className="btn icon" aria-label="Smaller text" onClick={() => edit({ size: Math.max(8, size - 1) })}><Minus size={14} /></button><button className="btn zoom" title="Fit the size automatically" onClick={() => edit({ size: null })}>{b.size ? b.size : "Auto"}</button><button className="btn icon" aria-label="Larger text" onClick={() => edit({ size: size + 1 })}><Plus size={14} /></button></span>
        {b.frame && <button className="btn" title="Put it back where it was" onClick={() => edit({ frame: null, size: null })}><RotateCcw size={14} />Reset place</button>}
        {b.kind === "sfx" && <button className="btn" onClick={() => edit({ sfx: keep ? "replace" : "keep" })}>{keep ? "Replace the art" : "Keep the art"}</button>}
        <button className="btn icon" title={b.hidden ? "Show the English" : "Show the original here"} aria-label={b.hidden ? "Show the English" : "Show the original here"} onClick={() => edit({ hidden: b.hidden ? null : true })}>{b.hidden ? <Eye size={15} /> : <EyeOff size={15} />}</button>
      </div></div>}
  </div>;
}
