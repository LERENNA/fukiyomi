import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Cpu, FolderPlus, Library as Books, ListVideo, Plus, Settings as Gear } from "lucide-react";
import { api, ApiError, Chapter, desktop, Found, Job, Model, Series, Settings, usePoll } from "./api";
import { AddDialog, Browser, Toast } from "./dialogs";
import { LibraryView, SeriesView } from "./Library";
import Editor from "./Editor";
import Reader from "./Reader";
import SettingsView from "./Settings";
import Queue from "./Queue";
import Welcome, { Setup } from "./Welcome";

export type View = { at: "library" } | { at: "series"; id: string } | { at: "edit"; chapter: string; page?: number } | { at: "read"; chapter: string } | { at: "queue" } | { at: "settings"; part?: string };
type Ctx = {
  series: Series[]; jobs: Job[]; models: Model[]; settings: Settings; go: (v: View) => void; refresh: () => Promise<void>; loadModels: () => Promise<void>;
  save: (s: Partial<Settings> & Record<string, unknown>) => Promise<void>; say: (m: string, bad?: boolean, act?: { label: string; run: () => void }) => void; fail: (e: unknown) => void; add: (paths?: string[]) => void; browse: (url: string) => void; openSetup: () => Promise<void>;
};
const C = createContext<Ctx>(null!);
export const useApp = () => useContext(C);
export const findChapter = (series: Series[], id: string): [Series, Chapter] | null => { for (const s of series) { const c = s.chapters.find(c => c.id === id); if (c) return [s, c]; } return null; };

export default function App() {
  const [series, setSeries] = useState<Series[] | null>(null), [jobs, setJobs] = useState<Job[]>([]), [models, setModels] = useState<Model[]>([]), [settings, setSettings] = useState<Settings | null>(null);
  const [view, setView] = useState<View>({ at: "library" }), [toast, setToast] = useState<{ m: string; bad?: boolean; act?: { label: string; run: () => void }; n: number } | null>(null);
  const [adding, setAdding] = useState<{ chapters: Found[]; problems: string[] } | null>(null), [scanning, setScanning] = useState(false), [url, setUrl] = useState<string | null>(null), [drop, setDrop] = useState(false), [broken, setBroken] = useState(""), [loaded, setLoaded] = useState<string | null>(null), [freeing, setFreeing] = useState(false), [setup, setSetup] = useState<Setup | null>(null);
  const n = useRef(0);

  const say = useCallback((m: string, bad = false, act?: { label: string; run: () => void }) => setToast({ m, bad, act, n: ++n.current }), []);
  const fail = useCallback((e: unknown) => {
    const err = e as ApiError, code = err?.code;
    say(err?.message || "That didn't work. Try again.", true, code === "online-off" || code === "key" ? { label: "Open Settings", run: () => setView({ at: "settings", part: "online" }) } : undefined);
  }, [say]);
  const refresh = useCallback(async () => { const d = await api("library"); setSeries(d.series); setJobs(d.jobs); setLoaded(d.loaded); }, []);
  const loadModels = useCallback(async () => setModels(await api("models")), []);
  const save = useCallback(async (s: object) => { setSettings(o => o && { ...o, ...s }); try { setSettings(await api("settings", "PATCH", s)); } catch (e) { fail(e); } }, [fail]);

  useEffect(() => {
    (async () => {
      try {
        const st = await api("settings"), su: Setup = await api("setup"), ms: Model[] = await api("models");
        if (!su.ready || (!st.setup_done && !ms.some(m => m.installed && !m.online))) setSetup(su);
        setModels(ms); setSettings(st); await refresh();
      } catch (e) { setBroken((e as Error).message); }
    })();
  }, []);
  const active = jobs.some(j => j.status === "running" || j.status === "queued");
  usePoll(refresh, active ? 1200 : 6000, [active]);
  useEffect(() => { if (!settings) return; document.documentElement.dataset.theme = settings.theme; desktop?.theme(settings.theme); }, [settings?.theme]);

  const add = useCallback(async (paths?: string[]) => {
    try {
      if (!paths) paths = desktop ? await desktop.pickFiles() : (prompt("File or folder paths, separated by |") || "").split("|").map(s => s.trim()).filter(Boolean);
      if (!paths?.length) return;
      setScanning(true);
      const d = await api("scan", "POST", { paths });
      d.chapters.length ? setAdding(d) : say(d.problems[0] || "There was nothing to add.", true);
    } catch (e) { fail(e); } finally { setScanning(false); }
  }, []);
  useEffect(() => {
    if (!desktop) return;
    const offs = [desktop.onFiles((f: string[]) => f.length && add(f)), desktop.onBrowse((u: string) => setUrl(u)), desktop.onRestart(() => say("The engine stopped and was started again. Your finished pages are safe."))];
    return () => offs.forEach(o => o());
  }, []);

  const ctx = useMemo<Ctx>(() => ({ series: series || [], jobs, models, settings: settings!, go: setView, refresh, loadModels, save, say, fail, add, browse: setUrl, openSetup: async () => { try { setSetup(await api("setup")); } catch (e) { fail(e); } } }), [series, jobs, models, settings]);
  if (broken && !settings) return <div className="empty full"><h1>Fukiyomi can't start</h1><p>{broken}</p><button className="btn main" onClick={() => location.reload()}>Try again</button></div>;
  if (!settings || !series) return <div className="empty full" aria-busy="true"><span className="spin" /></div>;

  if (setup) return <C.Provider value={ctx}><Welcome first={setup} close={() => setSetup(null)} />{toast && <Toast key={toast.n} {...toast} close={() => setToast(null)} />}</C.Provider>;
  const working = jobs.filter(j => j.status === "running" || j.status === "queued").length, trouble = jobs.filter(j => j.status === "failed").length;
  const full = view.at === "read";
  return <C.Provider value={ctx}>
    <div className={"app" + (full ? " reading" : "") + (url ? " browsing" : "") + (view.at === "edit" ? " slim" : "")}
      onDragOver={e => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrop(true); } }} onDragLeave={e => { if (!e.relatedTarget) setDrop(false); }}
      onDrop={e => { e.preventDefault(); setDrop(false); const p = [...e.dataTransfer.files].map(f => desktop?.pathOf(f)).filter(Boolean); if (p.length) add(p); }}>
      {!full && <nav className="side" aria-label="Main">
        <div className="drag"><img src="./logo.svg" alt="" /><strong className="label">Fukiyomi</strong></div>
        <button className="btn main wide" onClick={() => add()} disabled={scanning}>{scanning ? <span className="spin small" /> : <Plus size={17} />}<span className="label">Add manga</span></button>
        {desktop && <button className="btn wide folder" disabled={scanning} title="Add one or more folders, with everything inside them" onClick={async () => { const f = await desktop.pickFolders(); if (f.length) add(f); }}><FolderPlus size={16} /><span className="label">Add folders</span></button>}
        <div className="navs">
          <Nav on={view.at === "library"} go={() => setView({ at: "library" })} icon={<Books size={17} />}>Library</Nav>
          <Nav on={view.at === "queue"} go={() => setView({ at: "queue" })} icon={<ListVideo size={17} />} count={working || trouble} bad={!working && !!trouble}>Queue</Nav>
          <Nav on={view.at === "settings"} go={() => setView({ at: "settings" })} icon={<Gear size={17} />}>Settings</Nav>
        </div>
        {!!series.length && <><h2 className="side-title">Series</h2><div className="navs scroll">{series.map(s =>
          <Nav key={s.id} on={view.at === "series" && view.id === s.id} go={() => setView({ at: "series", id: s.id })} dot={!s.confirmed && !!s.suggestion?.title}>{s.title}</Nav>)}</div></>}
        {loaded && !jobs.some(j => j.status === "running") && <div className="loaded"><Cpu size={16} /><span className="grow label">{loaded} is loaded</span><button className="btn" disabled={freeing} title={`Unload ${loaded} and free your graphics card`} onClick={async () => { setFreeing(true); try { await api("unload", "POST"); await refresh(); say("Unloaded. Your graphics card is free."); } catch (e) { fail(e); } finally { setFreeing(false); } }}>{freeing ? <span className="spin small" /> : "Unload"}</button></div>}
      </nav>}
      <main className={"main at-" + view.at}>
        {view.at === "library" && <LibraryView />}
        {view.at === "series" && <SeriesView id={view.id} />}
        {view.at === "edit" && <Editor key={view.chapter} id={view.chapter} start={view.page} />}
        {view.at === "read" && <Reader key={view.chapter} id={view.chapter} />}
        {view.at === "queue" && <Queue />}
        {view.at === "settings" && <SettingsView part={view.part} />}
      </main>
      {url && <Browser url={url} close={() => setUrl(null)} />}
      {drop && <div className="dropzone"><strong>Drop to add</strong><span>Folders, PDF, CBZ, CBR, EPUB, pictures and more</span></div>}
      {adding && <AddDialog found={adding} close={() => setAdding(null)} />}
      {toast && <Toast key={toast.n} {...toast} close={() => setToast(null)} />}
    </div>
  </C.Provider>;
}

function Nav({ on, go, icon, children, count, bad, dot }: { on: boolean; go: () => void; icon?: React.ReactNode; children: React.ReactNode; count?: number; bad?: boolean; dot?: boolean }) {
  return <button className={"nav" + (on ? " on" : "")} title={typeof children === "string" ? children : undefined} aria-current={on ? "page" : undefined} onClick={go}>{icon}<span className="grow">{children}</span>{dot && <i className="dot" title="Needs your OK" />}{!!count && <b className={"count" + (bad ? " bad" : "")}>{count}</b>}</button>;
}
