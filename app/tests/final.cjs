// The whole journey in the INSTALLED app, with a separate test library: node tests/final.cjs start|resume|finish
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs"), os = require("node:os"), { execSync } = require("node:child_process");
const root = path.resolve(__dirname, "..", ".."), A = path.join(os.homedir(), "Manga Translator", "App"), data = path.join(root, "build", "final"), out = path.join(root, "build", "check"), step = process.argv[2];
const T0 = Date.now(), log = (...a) => console.log(((Date.now() - T0) / 1000).toFixed(0) + "s", ...a), nap = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  if (step === "start") fs.rmSync(data, { recursive: true, force: true });
  const app = await _electron.launch({ executablePath: path.join(A, "runtime", "Fukiyomi.exe"), args: [path.join(A, "app"), ...(step === "start" ? [path.join(root, "build", "Exiled Sage ch 1.cbz")] : [])], env: { ...process.env, MT_DATA: data }, timeout: 60000 });
  const win = await app.firstWindow(), errors = []; win.on("pageerror", e => errors.push(String(e)));
  await win.waitForSelector(".side", { timeout: 30000 });
  const api = (p, m = "GET", b) => win.evaluate(async ([p, m, b]) => { const t = new URLSearchParams(location.hash.slice(1)).get("t"); return (await fetch("/api/" + p, { method: m, headers: { "x-token": t, "content-type": "application/json" }, body: b && JSON.stringify(b) })).json(); }, [p, m, b]);
  const follow = async until => { let last = ""; for (;;) { const j = (await api("jobs"))[0], p = j.progress, s = `${j.status} ${p.message || ""} ${p.done ?? ""}/${p.total ?? ""} ${Math.round((p.part || 0) * 100)}%`; if (s !== last) log(last = s, j.error); if (until(j) || j.status === "failed") return j; await nap(400); } };
  if (step === "start") {
    await win.waitForSelector(".sheet"); log("dialog:", await win.inputValue(".sheet .field input"), "chapter", await win.inputValue(".sheet .tiny"));
    await win.click('.sheet .model:has-text("fast")'); await win.screenshot({ path: path.join(out, "f1.png") });
    await win.click('.sheet .btn.main'); await win.waitForSelector(".sheet", { state: "detached" }); log("added");
    await follow(j => j.progress.step === "translate" && j.progress.done >= 3); await win.screenshot({ path: path.join(out, "f2.png") });
    log("pulling the plug"); execSync(`taskkill /F /T /PID ${app.process().pid}`); process.exit(0);
  }
  if (step === "resume") { const j = await follow(j => j.status === "done"); log("finished:", j.status); log("glossary:", JSON.stringify((await api(`series/${(await api("library")).series[0].id}/glossary`)).map(g => g.ja + "=" + g.en))); }
  if (step === "finish") {
    const c = (await api("library")).series[0].chapters[0]; await win.click(".book"); await win.click('.chapters .btn:has-text("Edit")'); await win.click('[aria-label="Page 9"]'); await win.waitForSelector(".line");
    const n0 = await win.locator(".line").count(); log("lines on page 9:", n0);
    await win.click(".line >> nth=2"); const was = await win.inputValue(".line.open textarea"); await win.fill('.line.open input', "make it one short word"); await win.click('.line.open .btn:has-text("Retranslate")');
    await win.waitForFunction(w => { const t = document.querySelector(".line.open textarea"); return t && t.value && t.value !== w; }, was, { timeout: 90000 }); log("retranslated:", was, "->", await win.inputValue(".line.open textarea"));
    await win.click('.btn:has-text("Add text")'); await win.click('.chip:has-text("Sound")');
    const p = (await api("chapters/" + c.id)).pages[8], b = await win.locator(".sheet-of-paper >> nth=1").boundingBox(), k = b.width / p.w;
    await win.mouse.move(b.x + 45 * k, b.y + 812 * k); await win.mouse.down(); await win.mouse.move(b.x + 200 * k, b.y + 1000 * k, { steps: 4 }); await win.mouse.move(b.x + 298 * k, b.y + 1110 * k, { steps: 4 }); await win.mouse.up();
    await win.waitForFunction(n => document.querySelectorAll(".line").length > n && !document.querySelector(".over-page"), n0, { timeout: 90000 }); const nb = (await api("chapters/" + c.id)).pages[8].blocks.at(-1); log("added:", nb.ja, "->", nb.en);
    await win.waitForTimeout(700); await win.screenshot({ path: path.join(out, "f3.png") });
    log("export:", JSON.stringify(await api("export", "POST", { chapters: [c.id], folder: path.join(data, "exported"), kind: "cbz" })));
    await win.click('.btn:has-text("Read")'); await win.waitForSelector(".book-open img"); await win.waitForTimeout(3200); await win.keyboard.press("End"); await win.waitForTimeout(900); await win.screenshot({ path: path.join(out, "f4.png") });
  }
  log("page errors:", JSON.stringify(errors)); await app.close();
})().catch(e => { console.error("FAILED", String(e).slice(0, 900)); process.exit(1); });
