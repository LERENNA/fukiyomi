import { useEffect, useState } from "react";
import { BookOpen, Download, Languages, MoreHorizontal, Pencil, Search, Sparkles, Trash2, X } from "lucide-react";
import { api, Chapter, chapterName, Job, minutes, picture, Series, Term } from "./api";
import { useApp } from "./App";
import { ExportDialog, from, Menu, ModelDialog, TitleDialog, TitlesDialog, Confirm } from "./dialogs";

const share = (c: Chapter, j?: Job) => j && (j.status === "running" || j.status === "queued") ? j.progress.part ?? 0 : c.pages ? c.done / c.pages : 0;

/** The cover "inks in" from the right, the way manga is read, as pages are finished. */
function Cover({ c, part, name }: { c?: Chapter; part: number; name: string }) {
  if (!c?.cover) return <div className="cover blank" aria-hidden="true">{name.slice(0, 1)}</div>;
  const src = picture({ id: c.cover, version: c.cover_v }, "out");
  return <div className="cover" role="img" aria-label={part >= 1 ? "Translated" : `${Math.round(part * 100)}% translated`}>
    <img src={src} alt="" className="faint" draggable={false} />
    <img src={src} alt="" style={{ clipPath: `inset(0 0 0 ${100 - part * 100}%)` }} draggable={false} />
  </div>;
}

export function LibraryView() {
  const { series, jobs, go, add } = useApp(), [q, setQ] = useState(""), [titles, setTitles] = useState(false), ask = series.filter(s => !s.confirmed && s.suggestion?.title);
  if (!series.length) return <div className="empty">
    <div className="sketch" aria-hidden="true"><i /><i /><i /></div>
    <h1>Add your first manga</h1><p>Choose files or whole folders: PDF, CBZ, CBR, EPUB, pictures and more. You can also drop them here. Your files are copied, never changed.</p>
    <button className="btn main big" onClick={() => add()}>Add manga</button></div>;
  const shown = series.filter(s => (s.title + s.author).toLowerCase().includes(q.toLowerCase()));
  const recent = series.flatMap(s => s.chapters.filter(c => c.opened && c.done && c.read_page < c.pages - 1).map(c => ({ s, c }))).sort((a, b) => b.c.opened - a.c.opened)[0];
  return <div className="page">
    <header className="top"><h1>Library</h1><label className="search"><Search size={15} /><input placeholder="Search" value={q} onChange={e => setQ(e.target.value)} aria-label="Search the library" /></label></header>
    {ask.length > 1 && !q && <div className="banner ask"><Sparkles size={18} /><div className="grow"><strong>{ask.length} new series need their titles checked</strong><small>Look through them once, then say yes to all.</small></div><button className="btn main" onClick={() => setTitles(true)}>Check titles</button></div>}
    {titles && <TitlesDialog list={ask} close={() => setTitles(false)} />}
    {recent && !q && <button className="resume" onClick={() => go({ at: "read", chapter: recent.c.id })}><Cover c={recent.c} part={1} name={recent.s.title} /><span><strong>Continue {recent.s.title}</strong><small>{chapterName(recent.c)}, page {recent.c.read_page + 1} of {recent.c.pages}</small></span><BookOpen size={18} /></button>}
    <div className="shelf">{shown.map(s => {
      const total = s.chapters.reduce((n, c) => n + c.pages, 0), part = total ? s.chapters.reduce((n, c) => n + share(c, jobs.find(j => j.chapter_id === c.id)) * c.pages, 0) / total : 0;
      return <button key={s.id} className="book" onClick={() => go({ at: "series", id: s.id })}>
        <span className={"stack n" + Math.min(3, s.chapters.length)}><Cover c={s.chapters[0]} part={part} name={s.title} /></span>
        <strong>{s.title}</strong><small>{!s.confirmed && s.suggestion?.title ? "Check the title" : s.chapters.length === 1 ? "1 chapter" : `${s.chapters.length} chapters`}</small>
      </button>;
    })}</div>
    {!shown.length && <p className="quiet">Nothing matches “{q}”.</p>}
  </div>;
}

export function SeriesView({ id }: { id: string }) {
  const { series, jobs, models, settings, go, refresh, fail, say } = useApp(), s = series.find(x => x.id === id);
  const [tab, setTab] = useState<"chapters" | "words">("chapters"), [title, setTitle] = useState(false), [exp, setExp] = useState<string[] | null>(null), [tr, setTr] = useState<Chapter[] | null>(null), [del, setDel] = useState<Series | Chapter | null>(null), [ren, setRen] = useState<Chapter | null>(null);
  if (!s) return <div className="empty"><h1>This series isn't here any more</h1><button className="btn" onClick={() => go({ at: "library" })}>Go to Library</button></div>;
  const unfinished = s.chapters.filter(c => c.done < c.pages && !jobs.some(j => j.chapter_id === c.id && ["queued", "running", "done"].includes(j.status)));
  const remove = async () => { try { if ("chapters" in del!) { await api(`series/${del.id}`, "DELETE"); go({ at: "library" }); } else await api(`chapters/${del!.id}`, "DELETE"); setDel(null); await refresh(); } catch (e) { fail(e); } };
  return <div className="page">
    <header className="hero">
      <Cover c={s.chapters[0]} part={1} name={s.title} />
      <div className="grow"><h1>{s.title}</h1><p className="quiet">{s.author || "Author not set"}</p>
        <div className="row">
          {s.chapters.some(c => c.done) && <button className="btn main" onClick={() => go({ at: "read", chapter: (s.chapters.find(c => c.opened && c.read_page < c.pages - 1) || s.chapters.find(c => c.done)!).id })}><BookOpen size={16} />Read</button>}
          {!!unfinished.length && <button className="btn" onClick={() => setTr(unfinished)}><Languages size={16} />Translate {unfinished.length > 1 ? `${unfinished.length} chapters` : "chapter"}</button>}
          {s.chapters.some(c => c.done) && <button className="btn" onClick={() => setExp(s.chapters.filter(c => c.done).map(c => c.id))}><Download size={16} />Export</button>}
          <button className="btn icon" aria-label="Edit title and author" title="Edit title and author" onClick={() => setTitle(true)}><Pencil size={16} /></button>
          <button className="btn icon" aria-label="Remove series" title="Remove from library" onClick={() => setDel(s)}><Trash2 size={16} /></button>
        </div></div>
    </header>
    {!s.confirmed && s.suggestion?.title && <div className="banner ask"><Sparkles size={18} /><div className="grow"><strong>Is this “{s.suggestion.title}”{s.suggestion.author ? ` by ${s.suggestion.author}` : ""}?</strong><small>{from(s.suggestion)}</small></div>
      <button className="btn main" onClick={async () => { try { const r = await api(`series/${s.id}`, "PATCH", { title: s.suggestion!.title, author: s.suggestion!.author || s.author, confirmed: true }); await refresh(); go({ at: "series", id: r.id }); if (r.merged) say("Added to the series you already have."); } catch (e) { fail(e); } }}>Yes</button><button className="btn" onClick={() => setTitle(true)}>Change it</button></div>}
    <div className="tabs" role="tablist"><button role="tab" aria-selected={tab === "chapters"} onClick={() => setTab("chapters")}>Chapters</button><button role="tab" aria-selected={tab === "words"} onClick={() => setTab("words")}>Names and terms</button></div>
    {tab === "chapters" ? <ul className="chapters">{s.chapters.map(c => {
      const j = jobs.find(j => j.chapter_id === c.id), on = j && (j.status === "running" || j.status === "queued"), ready = c.done >= c.pages && c.pages > 0;
      return <li key={c.id}>
        <button className="chapter" disabled={!c.imported} onClick={() => go(c.done ? { at: "read", chapter: c.id } : { at: "edit", chapter: c.id })}>
          <Cover c={c} part={share(c, j)} name={s.title} />
          <span className="grow"><strong>{chapterName(c)}</strong><small className={j?.status === "failed" ? "bad" : ""}>{j?.status === "failed" ? j.error : on ? (j.status === "queued" ? j.progress.message || "Waiting its turn" : [j.progress.message, minutes(j.progress.left)].filter(Boolean).join(", ")) : !c.imported ? `${c.pages} pages, not added yet` : ready ? `${c.pages} pages, ready to read` : c.done ? `${c.done} of ${c.pages} pages translated` : `${c.pages} pages, not translated yet`}</small></span></button>
        <button className="btn" disabled={!c.imported} onClick={() => go({ at: "edit", chapter: c.id })}><Pencil size={15} />Edit</button>
        <Menu label={"More for " + chapterName(c)} icon={<MoreHorizontal size={17} />} items={[
          [ready ? "Translate again" : "Translate", () => setTr([c])], ["Export", () => setExp([c.id])], ["Rename or move", () => setRen(c)], ["Remove from library", () => setDel(c), true]]} /></li>;
    })}</ul> : <Glossary s={s} />}
    {title && <TitleDialog s={s} close={() => setTitle(false)} />}
    {exp && <ExportDialog chapters={exp} close={() => setExp(null)} />}
    {ren && <RenameDialog c={ren} s={s} close={() => setRen(null)} />}
    {tr && <ModelDialog title={tr.length > 1 ? `Translate ${tr.length} chapters` : tr[0].done >= tr[0].pages ? "Translate this chapter again" : "Translate this chapter"} note={tr.length === 1 && tr[0].done ? "Text you typed yourself on this chapter will be replaced." : ""} start={settings.model} models={models} close={() => setTr(null)} pick={async m => {
      try { for (const c of tr) await api(`chapters/${c.id}/translate`, "POST", { model: m, again: tr.length === 1 && c.done >= c.pages }); setTr(null); await refresh(); say(tr.length > 1 ? `Added ${tr.length} chapters to the queue.` : "Added to the queue."); } catch (e) { fail(e); } }} />}
    {del && <Confirm title={"chapters" in del ? `Remove “${del.title}”?` : `Remove ${chapterName(del)}?`} text="The translation and your edits are deleted. The original files on your PC stay where they are." action="Remove" run={remove} close={() => setDel(null)} />}
  </div>;
}

function RenameDialog({ c, s, close }: { c: Chapter; s: Series; close: () => void }) {
  const { series, refresh, fail } = useApp(), [d, set] = useState({ number: c.number?.toString() ?? "", title: c.title, volume: c.volume, series: s.title });
  return <dialog open className="veil"><form className="sheet narrow" onSubmit={async e => { e.preventDefault(); try { await api(`chapters/${c.id}`, "PATCH", { ...d, number: d.number === "" ? null : Number(d.number), series: d.series !== s.title ? d.series : undefined }); await refresh(); close(); } catch (x) { fail(x); } }}>
    <h2>Rename or move</h2>
    <label className="field">Series<input list="all-series" value={d.series} onChange={e => set({ ...d, series: e.target.value })} /><datalist id="all-series">{series.map(x => <option key={x.id} value={x.title} />)}</datalist></label>
    <div className="two"><label className="field">Chapter number<input type="number" step="any" value={d.number} onChange={e => set({ ...d, number: e.target.value })} /></label><label className="field">Volume<input value={d.volume} onChange={e => set({ ...d, volume: e.target.value })} /></label></div>
    <label className="field">Chapter title<input value={d.title} onChange={e => set({ ...d, title: e.target.value })} /></label>
    <footer><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn main">Save</button></footer></form></dialog>;
}

function Glossary({ s }: { s: Series }) {
  const { fail, refresh, say } = useApp(), [terms, set] = useState<Term[] | null>(null), [n, setN] = useState({ ja: "", en: "", note: "" }), [notes, setNotes] = useState(s.notes);
  useEffect(() => { api(`series/${s.id}/glossary`).then(set).catch(fail); }, [s.id]);
  const put = async (t: object) => { try { set(await api(`series/${s.id}/glossary`, "POST", t)); } catch (e) { fail(e); } };
  return <section className="words">
    <p className="quiet">These spellings are used on every page of this series. Names marked “found” were collected automatically, so check them once.</p>
    <form className="term new" onSubmit={async e => { e.preventDefault(); if (n.ja.trim() && n.en.trim()) { await put(n); setN({ ja: "", en: "", note: "" }); } }}>
      <input lang="ja" placeholder="Japanese" aria-label="Japanese" value={n.ja} onChange={e => setN({ ...n, ja: e.target.value })} /><input placeholder="English" aria-label="English" value={n.en} onChange={e => setN({ ...n, en: e.target.value })} /><input placeholder="Note, such as “girl, Haru's friend”" aria-label="Note" value={n.note} onChange={e => setN({ ...n, note: e.target.value })} /><button className="btn">Add</button></form>
    {terms?.map(t => <div className="term" key={t.id}>
      {(["ja", "en", "note"] as const).map(k => <input key={k} lang={k === "ja" ? "ja" : undefined} aria-label={k === "ja" ? "Japanese" : k === "en" ? "English" : "Note"} defaultValue={t[k]} onKeyDown={e => e.key === "Enter" && e.currentTarget.blur()} onBlur={e => e.target.value !== t[k] && put({ ...t, [k]: e.target.value })} />)}
      {t.auto ? <span className="tag">found</span> : <span />}<button className="btn icon plain" aria-label={`Remove ${t.en}`} onClick={async () => { try { await api(`glossary/${t.id}`, "DELETE"); set(terms.filter(x => x.id !== t.id)); } catch (e) { fail(e); } }}><X size={15} /></button></div>)}
    {terms && !terms.length && <p className="quiet">No terms yet. Translate a chapter and the names in it appear here.</p>}
    <label className="field">Notes for the translator<textarea rows={3} value={notes} placeholder="Anything that helps, such as “Haru is a boy who speaks casually. Set in a fantasy world.”" onChange={e => setNotes(e.target.value)} onBlur={async () => { if (notes !== s.notes) try { await api(`series/${s.id}`, "PATCH", { notes }); await refresh(); say("Notes saved."); } catch (e) { fail(e); } }} /></label>
  </section>;
}
