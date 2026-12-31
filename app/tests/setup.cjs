// The first start on a new PC, with the packed app: node tests/setup.cjs [path to Fukiyomi.exe]. Really downloads Fukiyomi's own models (about 2 GB).
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs"), { execSync } = require("node:child_process");
const root = path.resolve(__dirname, "..", ".."), exe = path.resolve(process.argv[2] || path.join(root, "build", "installer", "win-unpacked", "Fukiyomi.exe")), data = path.join(root, "build", "newpc"), out = path.join(root, "build", "check");
const T0 = Date.now(), log = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(0) + "s", ...a), nap = ms => new Promise(r => setTimeout(r, ms));
const env = { ProgramFiles: process.env.ProgramFiles, ProgramData: process.env.ProgramData, SystemRoot: process.env.SystemRoot, windir: process.env.windir, SystemDrive: process.env.SystemDrive, USERPROFILE: process.env.USERPROFILE, HOMEDRIVE: process.env.HOMEDRIVE, HOMEPATH: process.env.HOMEPATH, APPDATA: process.env.APPDATA, LOCALAPPDATA: process.env.LOCALAPPDATA, TEMP: process.env.TEMP, TMP: process.env.TMP, ComSpec: process.env.ComSpec, PATHEXT: process.env.PATHEXT, PATH: `${process.env.SystemRoot}\\System32;${process.env.SystemRoot}`, MT_DATA: data };      // no Python, Node or other tools to lean on
const open = async (...files) => { const app = await _electron.launch({ executablePath: exe, args: files, env, timeout: 60000 }), win = await app.firstWindow(); win.on("pageerror", e => console.log("PAGE ERROR", String(e))); await win.waitForSelector(".welcome, .side", { timeout: 60000 }); return [app, win, p => win.evaluate(async p => (await fetch("/api/" + p, { headers: { "x-token": new URLSearchParams(location.hash.slice(1)).get("t") } })).json(), p)]; };
(async () => {
  fs.rmSync(data, { recursive: true, force: true }); fs.mkdirSync(out, { recursive: true });
  let [app, win, api] = await open(); log("welcome screen:", await win.locator(".welcome").count() === 1, "|", (await win.innerText(".welcome > footer")).replace(/\n/g, " "));
  await win.click(".welcome footer .btn.main"); let s, last = "";
  const until = async f => { for (;;) { s = await api("setup"); const l = s.now.part || (s.busy ? "" : "stopped"); if (l !== last) log("->", last = l, s.error); if (f(s)) return; await nap(600); } };
  await until(s => s.now.part === "reader" && s.now.done > 150e6); await win.screenshot({ path: path.join(out, "w1.png") }); const at = s.now.done;
  log("pulling the plug at", (at / 1e6).toFixed(0), "MB"); execSync(`taskkill /F /T /PID ${app.process().pid}`); await nap(1500);
  [app, win, api] = await open(); log("opened again; button:", (await win.innerText(".welcome footer .btn.main")).trim()); await win.click(".welcome footer .btn.main"); await nap(1500);
  s = await api("setup"); log("continued from", ((s.now.done || 0) / 1e6).toFixed(0), "MB"); await until(s => !s.busy); if (s.error) throw new Error(s.error);
  await win.waitForSelector('.welcome footer .btn.main:has-text("Start using")', { timeout: 15000 }); await win.screenshot({ path: path.join(out, "w2.png") }); log("all downloaded; ready:", s.ready); await win.click(".welcome footer .btn.main"); await win.waitForSelector(".side"); log("in the library; CUDA files:", fs.readdirSync(path.join(data, "models", "cuda")).length);
  await app.close(); log("SETUP OK");
})().catch(e => { console.error("FAILED", String(e).slice(0, 900)); process.exit(1); });
