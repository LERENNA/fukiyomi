// After setup.cjs: translates a first chapter on the "new PC" with a chosen translator: node tests/first.cjs <file> [name of the translator] [Fukiyomi.exe]
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs");
const root = path.resolve(__dirname, "..", ".."), exe = path.resolve(process.argv[4] || path.join(root, "build", "installer", "win-unpacked", "Fukiyomi.exe")), data = path.join(root, "build", "newpc"), out = path.join(root, "build", "check"), which = process.argv[3] || "26B";
const T0 = Date.now(), log = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(0) + "s", ...a), nap = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const keep = ["ProgramFiles", "ProgramData", "SystemRoot", "windir", "SystemDrive", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "ComSpec", "PATHEXT"], env = { ...Object.fromEntries(keep.map(k => [k, process.env[k]])), PATH: `${process.env.SystemRoot}\\System32;${process.env.SystemRoot}`, MT_DATA: data };
  const app = await _electron.launch({ executablePath: exe, args: [path.resolve(process.argv[2])], env, timeout: 60000 }), win = await app.firstWindow(); win.on("pageerror", e => console.log("PAGE ERROR", String(e)));
  const api = p => win.evaluate(async p => (await fetch("/api/" + p, { headers: { "x-token": new URLSearchParams(location.hash.slice(1)).get("t") } })).json(), p);
  await win.waitForSelector(".sheet .btn.main", { timeout: 60000 }); await win.click(`.sheet .model:has-text("${which}")`); await win.screenshot({ path: path.join(out, "w3.png") }); await win.click(".sheet .btn.main"); await win.waitForSelector(".sheet", { state: "detached" }); log("added");
  let last = "", j; do { await nap(500); j = (await api("jobs")).at(-1); const l = `${j.status} ${j.progress.message || ""}`; if (l !== last) log(last = l, j.error); } while (["queued", "running"].includes(j.status));
  const c = (await api("library")).series.flatMap(s => s.chapters).find(c => c.id === j.chapter_id); log("done:", c.done, "of", c.pages, "| parts:", JSON.stringify((await api("setup")).card)); await win.waitForTimeout(1500); await win.screenshot({ path: path.join(out, "w4.png") }); await app.close(); log(c.done === c.pages ? "FIRST CHAPTER OK" : "FAILED");
})().catch(e => { console.error("FAILED", String(e).slice(0, 900)); process.exit(1); });
