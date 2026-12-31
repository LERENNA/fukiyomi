import { ReactNode, useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Cloud, ExternalLink, FolderOpen, RotateCw, X } from "lucide-react";
import { api, desktop, Found, Match, Model, picture, Series } from "./api";
import { useApp } from "./App";

export function Sheet({ children, close, className = "" }: { children: ReactNode; close: () => void; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const was = document.activeElement as HTMLElement;
    (ref.current?.querySelector("[autofocus],input,.btn.main") as HTMLElement)?.focus();
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
      if (e.key === "Tab" && ref.current) { const f = [...ref.current.querySelectorAll<HTMLElement>("button:not(:disabled),input,textarea,select,a[href]")]; const a = f[0], z = f.at(-1); if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z?.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a?.focus(); } }
    };
    addEventListener("keydown", k, true);
    return () => { removeEventListener("keydown", k, true); was?.focus?.(); };
  }, []);
  return <div className="veil" onMouseDown={e => e.target === e.currentTarget && close()}><div ref={ref} role="dialog" aria-modal="true" className={"sheet " + className}>{children}</div></div>;
}

export function Toast({ m, bad, act, close }: { m: string; bad?: boolean; act?: { label: string; run: () => void }; close: () => void }) {
  useEffect(() => { const t = setTimeout(close, bad ? 9000 : 4000); return () => clearTimeout(t); }, []);
  return <div className={"toast" + (bad ? " bad" : "")} role={bad ? "alert" : "status"}><span>{m}</span>{act && <button className="btn" onClick={() => { act.run(); close(); }}>{act.label}</button>}<button className="btn icon plain" aria-label="Dismiss" onClick={close}><X size={15} /></button></div>;
}

export function Menu({ items, icon, label }: { items: [string, () => void, boolean?][]; icon: ReactNode; label: string }) {
  const [open, set] = useState(false), ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!open) return; const c = (e: Event) => { if (!(e instanceof KeyboardEvent) ? !ref.current?.contains(e.target as Node) : e.key === "Escape") set(false); }; addEventListener("mousedown", c); addEventListener("keydown", c); return () => { removeEventListener("mousedown", c); removeEventListener("keydown", c); }; }, [open]);
  return <div className="menu" ref={ref}><button className="btn icon plain" aria-label={label} aria-expanded={open} onClick={() => set(!open)}>{icon}</button>{open && <div role="menu">{items.map(([t, f, bad]) => <button key={t} role="menuitem" className={bad ? "bad" : ""} onClick={() => { set(false); f(); }}>{t}</button>)}</div>}</div>;
}

export function Confirm({ title, text, action, run, close }: { title: string; text: string; action: string; run: () => void; close: () => void }) {
  return <Sheet close={close} className="narrow"><h2>{title}</h2><p>{text}</p><footer><button className="btn" onClick={close}>Cancel</button><button className="btn danger" onClick={run}>{action}</button></footer></Sheet>;
}

const Quality = ({ n }: { n: number }) => n ? <span className="quality" title={`Quality ${n} of 5 in our tests`} aria-label={`Quality ${n} of 5`}>{[1, 2, 3, 4, 5].map(i => <i key={i} className={i <= n ? "on" : ""} />)}</span> : <span className="tag">untested</span>;
export function ModelList({ models, value, set }: { models: Model[]; value: string; set: (id: string) => void }) {
  const { settings, go } = useApp();
  return <div className="models" role="radiogroup" aria-label="Translator">{models.map(m => {
    const off = m.online && !settings.allow_online, gone = !m.installed;
    return <button key={m.id} role="radio" aria-checked={value === m.id} disabled={gone || off} className={"model" + (value === m.id ? " on" : "")} onClick={() => set(m.id)}>
      <span className="row"><strong className="grow">{m.name}</strong>{m.online && <Cloud size={15} aria-label="Online" />}<Quality n={m.tested ? m.quality : 0} /></span>
      <b>{m.tagline}</b><span>{m.good_for}</span>
      <small>{gone ? "Not in LM Studio yet" : off ? "Online translators are turned off in Settings" : [m.speed === "Unknown" || m.speed === "Not timed here" ? "Speed not measured" : m.speed, m.cost].join(", ")}</small></button>;
  })}</div>;
}
export function ModelDialog({ title, note, models, start, pick, close }: { title: string; note?: string; models: Model[]; start: string; pick: (id: string) => Promise<void>; close: () => void }) {
  const { settings, loadModels, openSetup } = useApp(), usable = models.filter(m => m.installed && (!m.online || settings.allow_online));
  const [chosen, set] = useState(start), [busy, setBusy] = useState(false), v = usable.some(m => m.id === chosen) ? chosen : usable[0]?.id || "";
  useEffect(() => { loadModels().catch(() => {}); }, []);
  return <Sheet close={close}><h2>{title}</h2>{note && <p className="quiet">{note}</p>}<div className="sheet-scroll"><ModelList models={models} value={v} set={set} /></div>
    <footer>{!usable.length && <button className="btn" onClick={() => { close(); openSetup(); }}>Open setup</button>}<button className="btn" onClick={close}>Cancel</button><button className="btn main" disabled={busy || !v} onClick={async () => { setBusy(true); await pick(v); setBusy(false); }}>Translate</button></footer></Sheet>;
}

type Row = Found & { on: boolean; group: string };
export function AddDialog({ found, close }: { found: { chapters: Found[]; problems: string[] }; close: () => void }) {
  const { series, models, settings, refresh, fail, say, go, loadModels, openSetup } = useApp(), usable = models.filter(m => m.installed && (!m.online || settings.allow_online));
  const [cs, set] = useState<Row[]>(found.chapters.map(c => ({ ...c, on: true, group: c.series || "\0" + c.source }))), [want, setNow] = useState(true), [chosen, setModel] = useState(settings.model), [busy, setBusy] = useState(false), [open, setOpen] = useState<string[]>([]);
  const now = want && !!usable.length, model = usable.some(m => m.id === chosen) ? chosen : usable[0]?.id || "";
  useEffect(() => { loadModels().catch(() => {}); }, []);
  const groups = [...new Set(cs.map(c => c.group))], pick = cs.filter(c => c.on), pages = pick.reduce((n, c) => n + c.pages, 0), up = (f: (c: Row) => boolean, d: object) => set(cs.map(c => f(c) ? { ...c, ...d } : c));
  const add = async () => {
    setBusy(true);
    try {
      const r = await api("add", "POST", { chapters: pick, translate: now, model });
      await refresh(); close(); say(now ? "Added and lined up for translation." : "Adding to your library.");
      if (groups.length === 1) go({ at: "series", id: (await api(`chapters/${r.chapters[0]}`)).series.id }); else go({ at: now ? "queue" : "library" });
    } catch (e) { fail(e); setBusy(false); }
  };
  return <Sheet close={close} className="wide"><h2>{cs.length === 1 ? "Add this manga" : `Add ${cs.length} chapters`}</h2>
    {!!found.problems.length && <details className="problems" open={found.problems.length < 4}><summary>{found.problems.length === 1 ? "One note" : `${found.problems.length} notes`} about files that weren't added</summary>{found.problems.slice(0, 200).map((p, i) => <p key={i}>{p}</p>)}</details>}
    <div className="sheet-scroll">
      <datalist id="known">{series.map(s => <option key={s.id} value={s.title} />)}</datalist>
      {groups.map(g => { const list = cs.filter(c => c.group === g), show = open.includes(g) || list.length <= (groups.length > 1 ? 1 : 8), a = list[0]; return <section className="pack" key={g}>
        <div className="two"><label className="field">Series<input list="known" value={a.series} placeholder="Read it from the cover" onChange={e => up(c => c.group === g, { series: e.target.value })} /></label>
          <label className="field">Author<input value={a.author} placeholder="Read it from the cover" onChange={e => up(c => c.group === g, { author: e.target.value })} /></label></div>
        {!show ? <button className="btn" onClick={() => setOpen([...open, g])}>Show {list.length} chapters</button> : <ul className="found">{list.map(c => <li key={c.id}>
          {cs.length > 1 && <input type="checkbox" checked={c.on} aria-label={"Add " + c.name} onChange={e => up(x => x.id === c.id, { on: e.target.checked })} />}
          <span className="grow"><strong>{c.name}</strong><small>{c.pages} {c.pages === 1 ? "page" : "pages"}</small></span>
          <label className="inline">Chapter<input type="number" step="any" className="tiny" value={c.number ?? ""} onChange={e => up(x => x.id === c.id, { number: e.target.value === "" ? null : Number(e.target.value) })} /></label></li>)}</ul>}</section>; })}
      {usable.length ? <label className="switch"><input type="checkbox" role="switch" checked={now} onChange={e => setNow(e.target.checked)} /><span>Translate straight away</span></label>
        : <div className="banner ask"><div className="grow"><strong>There's no translator on this PC yet</strong><small>You can add this now and translate it later.</small></div><button className="btn" onClick={() => { close(); openSetup(); }}>Open setup</button></div>}
      {now && <ModelList models={usable} value={model} set={setModel} />}
    </div>
    <footer><small className="grow quiet">{pick.length} {pick.length === 1 ? "chapter" : "chapters"}, {pages} pages</small><button className="btn" onClick={close}>Cancel</button><button className="btn main" disabled={busy || !pick.length} onClick={add}>{busy && <span className="spin small" />}{now ? "Add and translate" : "Add"}</button></footer></Sheet>;
}

type Sug = NonNullable<Series["suggestion"]>;
export const from = (g: Sug) => [g.source === "online" ? "Matched on AniList." : g.source === "cover" ? "Read from the cover on this PC." : "Taken from the file.", g.checked ? "" : "The cover is checked when this is translated.", g.note].filter(Boolean).join(" ");

const others = (g: Sug, now: string) => (g.options || []).filter((o, i, a) => o.title !== now && a.findIndex(x => x.title === o.title) === i);

export function TitlesDialog({ list, close }: { list: Series[]; close: () => void }) {
  const { refresh, fail, say } = useApp(), [d, set] = useState<Record<string, { title: string; author: string; on: boolean }>>(Object.fromEntries(list.map(s => [s.id, { title: s.suggestion!.title, author: s.suggestion!.author || s.author, on: true }]))), [rows] = useState(list), [busy, setBusy] = useState(false);
  const yes = rows.filter(s => d[s.id].on), up = (id: string, x: object) => set({ ...d, [id]: { ...d[id], ...x } });
  const save = async () => { setBusy(true); try { for (const s of yes) await api(`series/${s.id}`, "PATCH", { title: d[s.id].title, author: d[s.id].author, confirmed: true }); await refresh(); close(); say(`Saved ${yes.length} ${yes.length === 1 ? "title" : "titles"}.`); } catch (e) { fail(e); setBusy(false); } };
  return <Sheet close={close} className="wide"><h2>Are these right?</h2><p className="quiet">Change anything that's wrong. Untick a series to decide later.</p>
    <div className="sheet-scroll"><ul className="titles">{rows.map(s => <li key={s.id}><input type="checkbox" checked={d[s.id].on} aria-label={"Save " + d[s.id].title} onChange={e => up(s.id, { on: e.target.checked })} />
      {s.chapters[0]?.cover ? <img src={picture({ id: s.chapters[0].cover, version: s.chapters[0].cover_v })} alt="" /> : <span />}
      <div className="grow"><div className="two"><input aria-label="Title" value={d[s.id].title} onChange={e => up(s.id, { title: e.target.value })} /><input aria-label="Author" placeholder="Author" value={d[s.id].author} onChange={e => up(s.id, { author: e.target.value })} /></div><small>{s.suggestion!.native && <span lang="ja">{s.suggestion!.native}. </span>}{from(s.suggestion!)}</small>
        {!!others(s.suggestion!, d[s.id].title).length && <div className="row wrap"><small>Use instead:</small>{others(s.suggestion!, d[s.id].title).map(o => <button key={o.title} className="chip" title={o.source === "file" ? "From the file" : "From the cover"} onClick={() => up(s.id, { title: o.title })}>{o.title}</button>)}</div>}</div></li>)}</ul></div>
    <footer><button className="btn" onClick={close}>Later</button><button className="btn main" disabled={busy || !yes.length} onClick={save}>{busy && <span className="spin small" />}Yes to {yes.length === rows.length ? "all" : yes.length}</button></footer></Sheet>;
}

export function TitleDialog({ s, close }: { s: Series; close: () => void }) {
  const { refresh, fail, go, browse, say } = useApp(), g = s.suggestion;
  const [d, set] = useState({ title: g?.title || (s.title === "Untitled manga" ? "" : s.title), author: g?.author || s.author }), [found, setFound] = useState<Match[] | null>(g?.matches?.length ? g.matches : null), [busy, setBusy] = useState(false);
  const choices = (g?.options || []).filter((o, i, a) => a.findIndex(x => x.title === o.title) === i);
  const save = async () => { try { const r = await api(`series/${s.id}`, "PATCH", { ...d, confirmed: true }); await refresh(); close(); go({ at: "series", id: r.id }); if (r.merged) say("Added to the series you already have."); } catch (e) { fail(e); } };
  const look = async () => { setBusy(true); try { setFound((await api("lookup", "POST", { title: g?.native || d.title })).matches); } catch (e) { fail(e); } finally { setBusy(false); } };
  return <Sheet close={close}><h2>Title and author</h2>
    <div className="two"><label className="field">Title<input value={d.title} onChange={e => set({ ...d, title: e.target.value })} /></label><label className="field">Author<input value={d.author} onChange={e => set({ ...d, author: e.target.value })} /></label></div>
    {choices.length > 1 && <div className="row wrap"><small>Also found:</small>{choices.map(o => <button key={o.title} className={"chip" + (o.title === d.title ? " on" : "")} title={o.source === "file" ? "From the file" : "From the cover"} onClick={() => set({ title: o.title, author: d.author || o.author })}>{o.title}</button>)}</div>}
    <div className="row"><button className="btn" disabled={busy || !(d.title || g?.native)} onClick={look}>{busy && <span className="spin small" />}Look it up online</button><small className="quiet">Sends only the title to AniList, never your pages.</small></div>
    {found && <div className="sheet-scroll"><ul className="matches">{found.map(m => <li key={m.url}><button className="link grow" onClick={() => set({ title: m.title, author: m.author || d.author })}><strong>{m.title}</strong><small>{[m.native, m.author, m.year].filter(Boolean).join(", ")}</small></button><button className="btn icon plain" aria-label={`Open ${m.title} on AniList`} title="See it on AniList" onClick={() => browse(m.url)}><ExternalLink size={15} /></button></li>)}{!found.length && <li className="quiet">No matches. You can type the title yourself.</li>}</ul></div>}
    <footer><button className="btn" onClick={close}>Cancel</button><button className="btn main" disabled={!d.title.trim()} onClick={save}>Save</button></footer></Sheet>;
}

export function ExportDialog({ chapters, close }: { chapters: string[]; close: () => void }) {
  const { fail, say } = useApp(), [kind, setKind] = useState("cbz"), [busy, setBusy] = useState(false);
  const run = async () => {
    const folder = desktop ? await desktop.pickFolder("Where should it be saved?") : prompt("Folder"); if (!folder) return;
    setBusy(true);
    try { const r = await api("export", "POST", { chapters, folder, kind }); close(); say((chapters.length > 1 ? `Exported ${chapters.length} chapters.` : "Exported.") + (r.untranslated ? ` ${r.untranslated} pages aren't translated yet, so they're in Japanese.` : ""), false, desktop && { label: "Show in folder", run: () => desktop.reveal(r.files[0]) }); } catch (e) { fail(e); setBusy(false); }
  };
  return <Sheet close={close} className="narrow"><h2>Export {chapters.length > 1 ? `${chapters.length} chapters` : "chapter"}</h2>
    <div className="models" role="radiogroup" aria-label="Format">{[["cbz", "CBZ", "One file per chapter, for comic readers on a phone, tablet or PC."], ["png", "PNG pictures", "A folder with one picture per page, at full quality."]].map(([k, t, d]) => <button key={k} role="radio" aria-checked={kind === k} className={"model" + (kind === k ? " on" : "")} onClick={() => setKind(k)}><strong>{t}</strong><span>{d}</span></button>)}</div>
    <footer><button className="btn" onClick={close}>Cancel</button><button className="btn main" disabled={busy} onClick={run}><FolderOpen size={16} />Choose folder</button></footer></Sheet>;
}

export function Browser({ url, close }: { url: string; close: () => void }) {
  const box = useRef<HTMLDivElement>(null), [s, set] = useState<{ url: string; title: string; back?: boolean; forward?: boolean; loading?: boolean; error?: string }>({ url, title: "" }), [text, setText] = useState(url);
  const place = () => { const r = box.current!.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) }; };
  useEffect(() => {
    if (!desktop) return;
    desktop.browser.open(url, place()); setText(url);
    const off = desktop.browser.onState((x: typeof s) => { set(x); setText(x.url); }), o = new ResizeObserver(() => desktop.browser.place(place()));
    o.observe(box.current!); addEventListener("resize", () => box.current && desktop.browser.place(place()));
    return () => { off(); o.disconnect(); };
  }, [url]);
  useEffect(() => () => { desktop?.browser.close(); }, []);
  const go = () => { const t = text.trim(); if (t) desktop?.browser.open(/^https?:\/\//i.test(t) ? t : /^[^\s]+\.[^\s]+$/.test(t) ? "https://" + t : "https://duckduckgo.com/?q=" + encodeURIComponent(t), place()); };
  return <aside className="browser" aria-label="Browser">
    <header><button className="btn icon plain" aria-label="Back" disabled={!s.back} onClick={() => desktop.browser.do("back")}><ArrowLeft size={16} /></button><button className="btn icon plain" aria-label="Forward" disabled={!s.forward} onClick={() => desktop.browser.do("forward")}><ArrowRight size={16} /></button><button className="btn icon plain" aria-label="Reload" onClick={() => desktop?.browser.do("reload")}>{s.loading ? <span className="spin small" /> : <RotateCw size={15} />}</button>
      <form className="grow" onSubmit={e => { e.preventDefault(); go(); }}><input aria-label="Address" value={text} onChange={e => setText(e.target.value)} onFocus={e => e.target.select()} /></form>
      <button className="btn icon plain" title="Open in my usual browser" aria-label="Open in my usual browser" onClick={() => desktop ? desktop.browser.outside(s.url) : window.open(s.url)}><ExternalLink size={15} /></button><button className="btn icon plain" aria-label="Close browser" onClick={close}><X size={17} /></button></header>
    {s.error && <p className="banner bad">{s.error}</p>}<div className="web" ref={box}>{!desktop && <p className="quiet">Web pages open here in the desktop app.</p>}</div></aside>;
}
