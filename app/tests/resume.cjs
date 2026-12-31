// Kills the INSTALLED app in the middle of a batch, opens it again and checks nothing finished is redone: node tests/resume.cjs "<folder>"
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs"), os = require("node:os"), { execSync } = require("node:child_process");
const root = path.resolve(__dirname, "..", ".."), A = path.join(os.homedir(), "Manga Translator", "App"), data = path.join(root, "build", "resume");
const T0 = Date.now(), log = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(0) + "s", ...a), nap = ms => new Promise(r => setTimeout(r, ms));
const open = async (...files) => {
  const app = await _electron.launch({ executablePath: path.join(A, "runtime", "Fukiyomi.exe"), args: [path.join(A, "app"), ...files], env: { ...process.env, MT_DATA: data }, timeout: 60000 });
  const win = await app.firstWindow(); win.on("pageerror", e => console.log("PAGE ERROR", String(e))); await win.waitForSelector(".side", { timeout: 60000 });
  return [app, win, p => win.evaluate(async p => { const t = new URLSearchParams(location.hash.slice(1)).get("t"); return (await fetch("/api/" + p, { headers: { "x-token": t } })).json(); }, p)];
};
const state = async api => { const { series, jobs } = await api("library"), cs = series.flatMap(s => s.chapters), pages = (await Promise.all(cs.map(c => api("chapters/" + c.id)))).flatMap(c => c.pages); return { jobs, pages, done: pages.filter(p => p.stage === "done").length }; };
const stamp = id => { for (const c of fs.readdirSync(path.join(data, "chapters"))) for (const k of ["out", "done", "final"]) { const f = path.join(data, "chapters", c, k, id + ".png"); if (fs.existsSync(f)) return fs.statSync(f).mtimeMs; } return 0; };
(async () => {
  fs.rmSync(data, { recursive: true, force: true });
  let [app, win, api] = await open(path.resolve(process.argv[2]));
  await win.waitForSelector(".sheet .btn.main"); await win.click(`.sheet .model:has-text("${process.argv[3] || "31B, fast"}")`); await win.click(".sheet .btn.main"); await win.waitForSelector(".sheet", { state: "detached" }); log("added");
  let s; do { await nap(700); s = await state(api); } while (s.done < 4 && !s.jobs.some(j => j.status === "failed"));
  const before = Object.fromEntries(s.pages.filter(p => p.stage === "done").map(p => [p.id, stamp(p.id)])); log("pulling the plug at", s.done, "of", s.pages.length, JSON.stringify(s.pages.map(p => p.stage[0]).join("")));
  execSync(`taskkill /F /T /PID ${app.process().pid}`); await nap(1500);
  [app, win, api] = await open(); log("opened again");
  do { await nap(1000); s = await state(api); } while (s.jobs.some(j => ["queued", "running"].includes(j.status)));
  const redone = Object.entries(before).filter(([id, t]) => stamp(id) !== t).length; log("ended:", JSON.stringify(s.jobs.map(j => [j.status, j.error])), s.done, "of", s.pages.length, "pages; redone:", redone, "; known times:", Object.values(before).filter(Boolean).length);
  await app.close(); log(s.done === s.pages.length && !redone && Object.values(before).every(Boolean) ? "RESUME OK" : "RESUME FAILED");
})().catch(e => { console.error("FAILED", String(e).slice(0, 900)); process.exit(1); });
