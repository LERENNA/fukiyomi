import { ArrowUpToLine, RotateCw, X } from "lucide-react";
import { api, chapterName, Job, minutes } from "./api";
import { findChapter, useApp } from "./App";

export function Bar({ part }: { part: number }) {
  return <div className="bar" role="progressbar" aria-valuenow={Math.round(part * 100)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${Math.min(100, part * 100)}%` }} /></div>;
}
export default function Queue() {
  const { jobs, series, models, refresh, fail, go } = useApp();
  const act = async (j: Job, what: string) => { try { await api(`jobs/${j.id}/${what}`, "POST", {}); await refresh(); } catch (e) { fail(e); } };
  const order = { running: 0, failed: 1, queued: 2, cancelled: 3, done: 4 }, list = [...jobs].sort((a, b) => order[a.status] - order[b.status]);
  if (!list.length) return <div className="empty"><h1>The queue is empty</h1><p>Chapters you translate line up here. You can close the app at any time: it carries on from the last finished page when you open it again.</p></div>;
  const all = async (what: string) => { try { await api(`queue/${what}`, "POST"); await refresh(); } catch (e) { fail(e); } }, has = (...x: string[]) => list.filter(j => x.includes(j.status)).length, busy = has("running", "queued"), bad = has("failed", "cancelled");
  const pages = list.filter(j => j.status !== "cancelled").reduce((n, j) => { const c = findChapter(series, j.chapter_id)?.[1]; return c ? [n[0] + c.done, n[1] + c.pages] : n; }, [0, 0]);
  return <div className="page"><header className="top"><h1>Queue</h1>
    {bad > 1 && <button className="btn" onClick={() => all("retry")}><RotateCw size={15} />Continue all {bad}</button>}
    {busy > 1 && <button className="btn" onClick={() => all("stop")}>Stop all</button>}
    {has("done", "cancelled") > 0 && <button className="btn" onClick={() => all("clear")}>Clear finished</button>}</header>
    {list.length > 1 && busy > 0 && <div className="total"><Bar part={pages[1] ? pages[0] / pages[1] : 0} /><p className="quiet">{pages[0]} of {pages[1]} pages translated in {list.length} chapters</p></div>}
    <ul className="jobs">{list.map((j, i) => {
      const f = findChapter(series, j.chapter_id); if (!f) return null;
      const [s, c] = f, p = j.progress, first = list.findIndex(x => x.status === "queued") === i;
      return <li key={j.id} className={j.status}>
        <div className="row"><button className="link grow" onClick={() => go({ at: "edit", chapter: c.id })}><strong>{s.title}</strong><small>{[chapterName(c), j.model && (models.find(m => m.id === j.model)?.name || j.model)].filter(Boolean).join(", ")}</small></button>
          {j.status === "queued" && !first && <button className="btn icon" title="Do this next" aria-label="Do this next" onClick={() => act(j, "first")}><ArrowUpToLine size={16} /></button>}
          {(j.status === "failed" || j.status === "cancelled") && <button className="btn" onClick={() => act(j, "retry")}><RotateCw size={15} />{j.status === "failed" ? "Retry" : "Continue"}</button>}
          {(j.status === "running" || j.status === "queued") && <button className="btn" onClick={() => act(j, "cancel")}>Stop</button>}
          {(j.status === "failed" || j.status === "cancelled" || j.status === "done") && <button className="btn icon plain" title="Remove from this list" aria-label="Remove from this list" onClick={() => act(j, "clear")}><X size={16} /></button>}</div>
        {j.status === "running" && <Bar part={p.part || 0} />}
        <p className={j.status === "failed" ? "bad" : "quiet"} aria-live={j.status === "running" ? "polite" : undefined}>{j.status === "failed" ? j.error : j.status === "running" ? [p.message, p.step === "translate" && p.total && p.done ? `${p.done} of ${p.total} pages done` : "", minutes(p.left)].filter(Boolean).join(", ") : j.status === "queued" ? p.message || "Waiting its turn" : p.message || "Done"}</p>
        {j.status === "running" && p.note && <p className="quiet"><small>{p.note}</small></p>}
      </li>;
    })}</ul></div>;
}
