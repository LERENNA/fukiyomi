import { ReactNode, useEffect, useRef, useState } from "react";
import { api, desktop } from "./api";
import { useApp } from "./App";
import { ModelList } from "./dialogs";

const Switch = ({ on, set, title, text }: { on: boolean; set: (v: boolean) => void; title: string; text?: string }) => <label className="switch"><input type="checkbox" role="switch" checked={on} onChange={e => set(e.target.checked)} /><span>{title}{text && <small>{text}</small>}</span></label>;
const Pick = ({ value, set, title, text, options }: { value: string; set: (v: string) => void; title: string; text?: string; options: [string, string][] }) => <label className="pick"><span>{title}{text && <small>{text}</small>}</span><select value={value} onChange={e => set(e.target.value)}>{options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>;
function Part({ id, title, children }: { id: string; title: string; children: ReactNode }) { return <section className="part" id={id}><h2>{title}</h2><div className="panel">{children}</div></section>; }

export default function SettingsView({ part }: { part?: string }) {
  const { settings: s, models, save, loadModels, fail, say, series, openSetup } = useApp(), [key, setKey] = useState(""), [cu, setCu] = useState({ name: "", base: "", model: "", vision: false, ...(s.custom || {}) }), [ck, setCk] = useState(""), look = useRef(s);
  useEffect(() => { loadModels().catch(fail); if (part) document.getElementById(part)?.scrollIntoView(); }, [part]);
  const style = (d: Record<string, unknown>) => save(d);
  const changed = ["caps", "face", "sfx_face", "sfx"].some(k => (look.current as any)[k] !== (s as any)[k]), done = series.flatMap(x => x.chapters).filter(c => c.done);
  return <div className="page settings"><header className="top"><h1>Settings</h1></header>
    <Part id="translator" title="Translator"><p className="quiet">Used for new chapters. You can pick a different one each time you translate.</p><ModelList models={models} value={s.model} set={m => save({ model: m })} />
      <div className="pick"><span>Download translators<small>Sizes for different graphics cards, and Fukiyomi's own models</small></span><button className="btn" onClick={openSetup}>Open setup</button></div>
      <Switch on={s.honorifics} set={v => save({ honorifics: v })} title="Keep honorifics" text="Haru-san instead of Mr. Haru" />
      <Switch on={s.auto_terms} set={v => save({ auto_terms: v })} title="Collect names and terms automatically" text="Keeps spellings the same through a series" />
      <Switch on={s.graphics === "light"} set={v => save({ graphics: v ? "light" : "full" })} title="Leave graphics memory for other apps" text="Frees about 2 GB, but Gemma translates about half as fast. Used the next time a translator loads" />
      <Switch on={s.auto_unload} set={v => save({ auto_unload: v })} title="Unload the translator when it's done" text="Frees your graphics card a minute after the last page. It also unloads when you close the app" />
      <Switch on={s.restore_model} set={v => save({ restore_model: v })} title="Put back the model that was loaded before" text="For when LM Studio is shared with other apps" /></Part>
    <Part id="pages" title="Pages">
      <Pick title="Reading the Japanese" value={s.ocr} set={v => save({ ocr: v })} options={[["hayai", "Hayai OCR (recommended)"], ["model", "The translator model, from the picture"]]} text="The translator model is slower, and only works with models that can see the page" />
      <Pick title="Removing the Japanese" value={s.removal} set={v => save({ removal: v })} options={[["auto", "Smart: rebuilds art behind text (recommended)"], ["fill", "Simple: fills with a plain colour"]]} />
      <Switch on={s.split_spreads} set={v => save({ split_spreads: v })} title="Split two-page scans" text="So each page is read in the right order" />
      <Switch on={s.right_to_left} set={v => save({ right_to_left: v })} title="Read right to left" text="Turn off for comics that read left to right" /></Part>
    <Part id="lettering" title="Lettering">
      <Pick title="Sound effects" value={s.sfx} set={v => style({ sfx: v })} options={[["replace", "Erase and replace with English"], ["keep", "Keep the art, add small English"]]} />
      <Pick title="Speech font" value={s.face} set={v => style({ face: v })} options={["Comic Neue", "Comic Relief", "Patrick Hand"].map(f => [f, f])} />
      <Pick title="Sound effect font" value={s.sfx_face} set={v => style({ sfx_face: v })} options={["Bangers", "Comic Neue", "Comic Relief"].map(f => [f, f])} />
      <Switch on={s.caps} set={v => style({ caps: v })} title="Capital letters" text="The usual style for published manga" />
      {changed && !!done.length && <div className="row"><small className="quiet grow">New pages use this from now on.</small><button className="btn" onClick={async () => { say("Redrawing your finished pages…"); try { for (const c of done) await api(`chapters/${c.id}/redraw`, "POST"); look.current = s; say("All finished pages use the new lettering."); } catch (e) { fail(e); } }}>Redraw finished pages</button></div>}</Part>
    <Part id="online" title="Online">
      <Switch on={s.allow_online} set={v => save({ allow_online: v })} title="Allow online translators" text="Your page pictures and text are sent to the service you pick. Off means nothing leaves this PC." />
      {s.allow_online && <>
        <form className="row" onSubmit={async e => { e.preventDefault(); await save({ anthropic_key: key }); setKey(""); say(key ? "Key saved in Windows Credential Manager." : "Key removed."); }}><label className="field grow">Anthropic key for Claude<input type="password" autoComplete="off" value={key} placeholder={s.has_anthropic ? "Saved. Type a new one to replace it" : "sk-ant-…"} onChange={e => setKey(e.target.value)} /></label><button className="btn end" disabled={!key && !s.has_anthropic}>{key || !s.has_anthropic ? "Save" : "Remove"}</button></form>
        <form onSubmit={async e => { e.preventDefault(); await save({ custom: cu.base && cu.model ? cu : null, ...(ck ? { custom_key: ck } : {}) }); setCk(""); await loadModels(); say("Saved."); }}><h3>Another service</h3><p className="quiet">Anything that works like OpenAI, such as DeepSeek, Gemini or OpenRouter.</p>
          <div className="two"><label className="field">Name<input value={cu.name} onChange={e => setCu({ ...cu, name: e.target.value })} /></label><label className="field">Model<input value={cu.model} onChange={e => setCu({ ...cu, model: e.target.value })} /></label></div>
          <div className="two"><label className="field">Address<input value={cu.base} placeholder="https://…/v1" onChange={e => setCu({ ...cu, base: e.target.value })} /></label><label className="field">Key<input type="password" autoComplete="off" value={ck} placeholder={s.has_custom_key ? "Saved" : ""} onChange={e => setCk(e.target.value)} /></label></div>
          <div className="row"><label className="switch grow"><input type="checkbox" checked={!!cu.vision} onChange={e => setCu({ ...cu, vision: e.target.checked })} /><span>It can see pictures</span></label><button className="btn">Save</button></div></form></>}
      <Switch on={s.lookup} set={v => save({ lookup: v })} title="Look up titles online automatically" text="Sends only a manga's title to AniList, never your pages" /></Part>
    <Part id="app" title="App">
      <Pick title="Appearance" value={s.theme} set={v => save({ theme: v })} options={[["system", "Match Windows"], ["light", "Light"], ["dark", "Dark"]]} />
      <div className="pick"><span>Your library<small className="path">{s.folder}</small></span>{desktop && <button className="btn" onClick={() => desktop.reveal(s.folder + "\\library.db")}>Show folder</button>}</div></Part>
  </div>;
}
