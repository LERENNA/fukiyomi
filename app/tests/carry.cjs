// Opens the installed app on the "new PC" library and waits for the queue to finish: node tests/carry.cjs
const { _electron } = require("playwright-core"), path = require("node:path"), os = require("node:os");
const root = path.resolve(__dirname, "..", ".."), A = path.join(os.homedir(), "Manga Translator", "App");
(async () => {
  const app = await _electron.launch({ executablePath: path.join(A, "runtime", "Fukiyomi.exe"), args: [path.join(A, "app")], env: { ...process.env, MT_DATA: path.join(root, "build", "newpc") }, timeout: 60000 }), win = await app.firstWindow(); await win.waitForSelector(".side", { timeout: 60000 });
  const api = p => win.evaluate(async p => (await fetch("/api/" + p, { headers: { "x-token": new URLSearchParams(location.hash.slice(1)).get("t") } })).json(), p); let j;
  do { await new Promise(r => setTimeout(r, 700)); j = await api("jobs"); } while (j.some(x => ["queued", "running"].includes(x.status)));
  console.log(JSON.stringify(j.map(x => [x.status, x.model, x.error])), JSON.stringify((await api("library")).series.flatMap(s => s.chapters).map(c => `${c.done}/${c.pages}`))); await app.close();
})().catch(e => { console.error("FAILED", String(e).slice(0, 600)); process.exit(1); });
