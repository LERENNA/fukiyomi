// A messy folder through the INSTALLED app: node tests/bulk.cjs "<folder>"
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs"), os = require("node:os");
const root = path.resolve(__dirname, "..", ".."), A = path.join(os.homedir(), "Manga Translator", "App"), data = path.join(root, "build", "bulk"), out = path.join(root, "build", "check");
const T0 = Date.now(), log = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(0) + "s", ...a), nap = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  fs.rmSync(data, { recursive: true, force: true });
  const app = await _electron.launch({ executablePath: path.join(A, "runtime", "Fukiyomi.exe"), args: [path.join(A, "app"), path.resolve(process.argv[2])], env: { ...process.env, MT_DATA: data }, timeout: 60000 });
  const win = await app.firstWindow(); win.on("pageerror", e => console.log("PAGE ERROR", String(e)));
  await win.waitForSelector(".sheet", { timeout: 60000 }); log("sheet:", (await win.locator(".sheet footer small").innerText())); await win.click(".problems summary").catch(() => {}); await win.screenshot({ path: path.join(out, "b1.png") });
  const api = p => win.evaluate(async p => { const t = new URLSearchParams(location.hash.slice(1)).get("t"); return (await fetch("/api/" + p, { headers: { "x-token": t } })).json(); }, p);
  await win.click('.sheet .model:has-text("fast")'); await win.click(".sheet .btn.main"); await win.waitForSelector(".sheet", { state: "detached" }); log("added");
  let last = "", shot = 0;
  for (;;) {
    const { series, jobs } = await api("library"), cs = series.flatMap(s => s.chapters), s = jobs.map(j => (j.progress.step || j.status)[0] + ":" + (j.progress.message || "").replace(/ of \d+/, "").slice(0, 34)).join(" | ");
    const done = cs.reduce((n, c) => n + c.done, 0), total = cs.reduce((n, c) => n + c.pages, 0);
    if (s !== last) { last = s; log(done + "/" + total, s); }
    if (done > 14 && !shot++) await win.screenshot({ path: path.join(out, "b2.png") });
    if (jobs.length && jobs.every(j => !["queued", "running"].includes(j.status))) { log("ALL ENDED", JSON.stringify(jobs.map(j => [j.status, j.error])), JSON.stringify(series.map(s => [s.title, s.chapters.length, s.suggestion]))); break; }
    await nap(900);
  }
  await win.click('.nav:has-text("Library")'); await win.click('.btn:has-text("Check titles")'); await win.waitForTimeout(800); await win.screenshot({ path: path.join(out, "b3.png") });
  await win.click(".sheet .btn.main"); await win.waitForSelector(".sheet", { state: "detached" }); await win.waitForTimeout(1500); await win.screenshot({ path: path.join(out, "b4.png") }); log("titles saved:", JSON.stringify((await api("library")).series.map(s => [s.title, s.author, s.confirmed])));
  await app.close(); log("closed");
})().catch(e => { console.error("FAILED", String(e).slice(0, 900)); process.exit(1); });
