// Drives the real desktop window: node tests/desktop.cjs <output folder>. Uses build/data, never the real library.
const { _electron } = require("playwright-core"), path = require("node:path"), fs = require("node:fs");
(async () => {
  const out = path.resolve(process.argv[2] || "../build/check"), root = path.resolve(__dirname, "..", ".."), t0 = Date.now();
  fs.mkdirSync(out, { recursive: true });
  const app = await _electron.launch({ args: [path.join(root, "app")], env: { ...process.env, MT_DATA: path.join(root, "build", "data") }, timeout: 60000 });
  const win = await app.firstWindow(), errors = [];
  win.on("pageerror", e => errors.push(String(e))); win.on("console", m => m.type() === "error" && errors.push(m.text()));
  await win.waitForSelector(".book, .empty h1", { timeout: 15000 }).catch(async e => { console.log("stuck at", win.url(), errors, (await win.content()).slice(0, 600)); await win.screenshot({ path: path.join(out, "stuck.png") }); throw e; });
  console.log("open and ready in", ((Date.now() - t0) / 1000).toFixed(1), "s");
  await win.screenshot({ path: path.join(out, "d1.png") });
  // the interface can't reach Node or files
  console.log("sandboxed:", await win.evaluate(() => typeof require === "undefined" && typeof process === "undefined"), "| bridge:", await win.evaluate(() => Object.keys(window.desktop).join(",")));
  // a web link opens in the built-in browser, not in this window
  await win.evaluate(() => { window.open("https://example.com/"); });
  await win.waitForSelector(".browser");
  await win.waitForFunction(() => document.querySelector(".browser input")?.value.includes("example.com") && !document.querySelector(".browser .spin"), null, { timeout: 20000 });
  const views = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].contentView.children.map(v => ({ url: v.webContents?.getURL(), b: v.getBounds() })));
  console.log("views:", JSON.stringify(views));
  const web = await app.evaluate(async ({ BrowserWindow }) => { const v = BrowserWindow.getAllWindows()[0].contentView.children.find(v => v.webContents?.getURL().includes("example.com")); return { title: v.webContents.getTitle(), bridge: await v.webContents.executeJavaScript("typeof window.desktop"), img: (await v.webContents.capturePage()).toPNG().length }; });
  console.log("web page:", JSON.stringify(web));
  await win.screenshot({ path: path.join(out, "d2.png") });
  await win.click('[aria-label="Close browser"]');
  console.log("main window still on the app:", (await win.url()).startsWith("http://127.0.0.1"));
  // the engine is stopped by force: the app must bring it back
  const before = win.url(), t1 = Date.now();
  await app.evaluate(() => { const { execSync } = process.mainModule.require("node:child_process"); execSync(`powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \\"ParentProcessId=${process.pid} and Name='python.exe'\\" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"`); });
  while (win.url() === before && Date.now() - t1 < 30000) await new Promise(r => setTimeout(r, 200));
  await win.waitForSelector(".book, .empty h1", { timeout: 20000 });
  console.log("engine killed, app working again after", ((Date.now() - t1) / 1000).toFixed(1), "s:", win.url() !== before);
  await win.screenshot({ path: path.join(out, "d3.png") });
  console.log("errors:", JSON.stringify(errors.filter(e => !/ERR_|Failed to fetch/.test(e))));
  await app.close();
})().catch(e => { console.error("FAILED", e); process.exit(1); });
