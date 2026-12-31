import { useCallback, useEffect, useState } from "react";
import { Check, Download, ExternalLink } from "lucide-react";
import { api, desktop, usePoll } from "./api";
import { useApp } from "./App";

export type Part = { id: string; name: string; size: number; left: number; have: boolean; translator: boolean };
export type Setup = {
  card: { name: string; gb: number; driver: number } | null; memory: number; cuda: boolean; nvidia: boolean; old_driver: boolean; free: number; lmstudio: boolean; parts: Part[]; needed: string[]; ready: boolean; suggestion: string;
  busy: boolean; now: { part?: string; done?: number; total?: number; speed?: number; checking?: boolean }; waiting: string[]; error: string;
};
const ABOUT: Record<string, { gb: number; text: string }> = {
  gemma31: { gb: 24, text: "The best translations. Needs a card with 24 GB." },
  gemma26: { gb: 20, text: "Close to the best and about four times faster. Needs a card with about 20 GB." },
  gemma12: { gb: 12, text: "Good, with more mistakes. Needs a card with about 12 GB." },
  gemma4b: { gb: 8, text: "Easy to follow, made for ordinary gaming PCs. Needs a card with 8 GB." },
  gemma2b: { gb: 6, text: "Only for getting the gist: it can get meanings wrong. Needs a card with 6 GB." },
};
const gb = (n: number) => n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`;
const wait = (s: number) => s < 90 ? "about a minute left" : s < 5400 ? `about ${Math.round(s / 60)} minutes left` : `about ${(s / 3600).toFixed(1)} hours left`;

export default function Welcome({ first, close }: { first: Setup; close: () => void }) {
  const { fail, save, loadModels, settings } = useApp(), [s, set] = useState(first), [pick, setPick] = useState<string>(() => first.parts.find(p => p.translator && p.have)?.id || first.suggestion || ""), [started, setStarted] = useState(first.busy), [paused, setPaused] = useState(false), [whole, setWhole] = useState(() => first.parts.filter(p => first.now.part === p.id || first.waiting.includes(p.id)).reduce((n, p) => n + p.size, 0));
  const load = useCallback(async () => { try { set(await api("setup")); } catch { /* the engine may be restarting */ } }, []);
  usePoll(load, s.busy ? 700 : 3000, [s.busy]);
  const part = (id: string) => s.parts.find(p => p.id === id)!, want = [...s.needed, ...(pick ? [pick] : [])].filter(id => !part(id).have), size = want.reduce((n, id) => n + part(id).left, 0), done = !want.length && s.ready;
  const start = async () => { setStarted(true); setPaused(false); setWhole(want.reduce((n, id) => n + part(id).size, 0)); try { set(await api("setup/start", "POST", { parts: want })); } catch (e) { fail(e); } };
  const stop = async () => { setPaused(true); try { await api("setup/stop", "POST"); await load(); } catch (e) { fail(e); } };
  const finish = async () => { await save({ setup_done: true, ...(pick ? { model: pick === "gemma31" ? "gemma-careful" : pick + "-fast" } : {}) }); await loadModels(); close(); };
  const line = s.now.part ? `${s.now.checking ? "Checking" : "Downloading"} ${part(s.now.part).name}${s.now.speed ? `, ${gb(s.now.speed)} a second, ${wait(size / s.now.speed)}` : ""}` : "Starting";
  const share = whole ? Math.max(0, Math.min(1, 1 - size / whole)) : 0, base = s.parts.filter(p => s.needed.includes(p.id));
  return <div className="welcome"><div className="drag" /><div className="welcome-in">
    <header><img src="./logo.svg" alt="" /><div><h1>Welcome to Fukiyomi</h1><p className="quiet">Reads Japanese manga and letters it in English, on this PC. Your pages stay here.</p></div></header>
    <ol>
      <li className="ok"><h2>Your PC</h2><p>{s.card ? `${s.card.name} with ${s.card.gb} GB of its own memory` : "No graphics card with its own memory found"}, {Math.round(s.memory)} GB of normal memory, {Math.round(s.free)} GB free on disk.</p>
        {!s.card && <p className="note">Fukiyomi works without one, but slowly: expect one to five minutes for each page, depending on your processor. The smallest translator is the best fit, or you can turn on an online one in Settings.</p>}
        {s.card && !s.nvidia && <p className="note">Translating can use this card. Finding the text needs an NVIDIA card to be quick, so here it runs on your processor: from 15 seconds to over a minute a page. We haven't tried your brand of card yet.</p>}
        {s.old_driver && <p className="note">Your NVIDIA driver is too old for the fast text finder. Update it with the NVIDIA app, then open this screen again from Settings. Everything else works.</p>}</li>
      <li className={base.every(p => p.have) ? "ok" : ""}><h2>Fukiyomi's own models</h2><p>They find, read and erase the Japanese{s.cuda ? ", with NVIDIA's files to do it on your graphics card" : ""}. {base.every(p => p.have) ? "All here." : `${gb(base.reduce((n, p) => n + p.left, 0))} to download.`}</p></li>
      <li className={s.lmstudio ? "ok" : ""}><h2>LM Studio</h2>{s.lmstudio ? <p>Installed. It runs the translator.</p> : <><p>A free app that runs the translator on your PC. Install it, open it once, then come back here. This screen notices by itself.</p>
        <button className="btn" onClick={() => desktop ? desktop.browser.outside("https://lmstudio.ai/download") : window.open("https://lmstudio.ai/download")}><ExternalLink size={15} />Get LM Studio from lmstudio.ai</button></>}</li>
      <li className={pick && part(pick).have ? "ok" : ""}><h2>Your translator</h2>
        <div className="models" role="radiogroup" aria-label="Translator">{s.parts.filter(p => p.translator).map(p => { const big = (s.card?.gb || 0) + 1 < ABOUT[p.id].gb; return <button key={p.id} role="radio" aria-checked={pick === p.id} disabled={s.busy} className={"model" + (pick === p.id ? " on" : "")} onClick={() => setPick(p.id)}>
          <span className="row"><strong className="grow">{p.name}</strong>{p.have ? <small>On this PC</small> : <small>{gb(p.left)}</small>}</span>{p.id === s.suggestion && <b>Suggested for your card</b>}<span>{ABOUT[p.id].text}</span>{big && <small className="bad">{s.card ? "Too big for your card, so it will be slow." : "Made for a graphics card, so it will be slow here."}</small>}</button>; })}
          <button role="radio" aria-checked={!pick} disabled={s.busy} className={"model" + (!pick ? " on" : "")} onClick={() => setPick("")}><strong>None for now</strong><span>Choose one later in Settings, or use an online translator.</span></button></div></li>
    </ol></div>
    <footer aria-live="polite">{s.busy ? <><div className="grow"><div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(100 * share)}><i style={{ width: `${100 * share}%` }} /></div><small>{line}</small></div><button className="btn" onClick={stop}>Pause</button></>
      : <><small className={"grow" + (s.error ? " bad" : "")}>{s.error || (done ? s.lmstudio || !pick ? "Everything is ready." : "Your files are ready. LM Studio is still missing, so translating won't work yet." : paused ? "Paused. Everything downloaded so far is kept." : "You can pause at any time. Downloads continue where they stopped.")}</small>
        {(s.ready || settings.setup_done) && !done && <button className="btn" onClick={finish}>Skip for now</button>}
        {done ? <button className="btn main" onClick={finish}><Check size={16} />Start using Fukiyomi</button> : <button className="btn main" onClick={start}><Download size={16} />{started ? "Continue" : "Download"} {gb(size)}</button>}</>}</footer>
  </div>;
}
