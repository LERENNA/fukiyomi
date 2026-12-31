// The app window. Starts the Python engine, shows the interface, and hosts the built-in browser panel.
const { app, BrowserWindow, WebContentsView, dialog, ipcMain, nativeTheme, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..", "..");
const TOKEN = crypto.randomBytes(24).toString("base64url");
let win, engine, port, quitting = false, restarts = 0, view = null;

app.setPath("userData", process.env.MT_DATA ? path.join(path.resolve(process.env.MT_DATA), "window") : path.join(app.getPath("appData"), "Manga Translator"));      // the first name: keeps sign-ins from before. Tests get their own
app.setAppUserModelId("Fukiyomi");
if (!app.requestSingleInstanceLock()) app.quit();
app.on("second-instance", (_e, argv) => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); send("open-files", filesIn(argv)); } });

const filesIn = argv => argv.slice(1).filter(a => !a.startsWith("-") && path.isAbsolute(a) && path.resolve(a) !== path.resolve(__dirname, "..") && fs.existsSync(a));
const send = (channel, data) => win && !win.isDestroyed() && win.webContents.send(channel, data);
const isWeb = u => { try { return ["http:", "https:"].includes(new URL(u).protocol); } catch { return false; } };

function logFile() {
  const home = app.getPath("home"), first = path.join(home, "Manga Translator"), dir = process.env.MT_DATA || (fs.existsSync(first) ? first : path.join(home, "Fukiyomi"));      // same choice as paths.py
  fs.mkdirSync(dir, { recursive: true });
  const f = path.join(dir, "engine.log");
  try { if (fs.statSync(f).size > 2e6) fs.renameSync(f, f + ".old"); } catch {}
  return fs.openSync(f, "a");
}

function startEngine() {
  return new Promise((resolve, reject) => {
    const py = [path.join(ROOT, "python", "python.exe"), path.join(ROOT, ".venv", "Scripts", "python.exe")].find(f => fs.existsSync(f));
    if (!py) return reject(new Error("The app's Python engine is missing. Reinstall the app."));
    const log = logFile();
    engine = spawn(py, ["-X", "utf8", "-m", "mangatl.server"], { cwd: path.join(ROOT, "engine"), env: { ...process.env, MT_TOKEN: TOKEN, PYTHONUTF8: "1" }, stdio: ["ignore", "pipe", log], windowsHide: true });
    let buf = "", ready = false;
    const slow = setTimeout(() => reject(new Error("The engine took too long to start.")), 60000);
    engine.stdout.on("data", d => {
      buf += d;
      const line = buf.split("\n").find(l => l.includes('"ready"'));
      if (line && !ready) { ready = true; clearTimeout(slow); port = JSON.parse(line).port; resolve(); }
      if (buf.length > 1e5) buf = "";
    });
    engine.on("error", reject);
    engine.on("exit", async code => {
      clearTimeout(slow);
      fs.close(log, () => {});
      if (!ready) return reject(new Error("The engine couldn't start. Details are in engine.log in your library folder."));
      if (quitting) return;
      if (++restarts > 3) return dialog.showErrorBox("Fukiyomi", "The engine keeps stopping. Close other heavy apps and open Fukiyomi again. Your finished pages are safe.");
      try { await startEngine(); await show(); send("engine-restarted", code); } catch (e) { dialog.showErrorBox("Fukiyomi", e.message); }
    });
  });
}
async function show() {                       // a slow PC may need a moment even after the engine says it's ready
  for (let i = 0; ; i++) {
    try { return await win.loadURL(url()); }
    catch (e) { if (i >= 20 || !win) throw new Error("The engine isn't answering. Restart Fukiyomi, and if it happens again, restart your PC."); await new Promise(r => setTimeout(r, 300)); }
  }
}
const url = () => `http://127.0.0.1:${port}/#t=${TOKEN}`;

function colours() {
  const dark = nativeTheme.shouldUseDarkColors;
  return { color: "#00000000", symbolColor: dark ? "#e8e8ed" : "#3a3a3f", height: 44 };
}

async function open() {
  win = new BrowserWindow({
    width: 1440, height: 920, minWidth: 980, minHeight: 640, show: false, title: "Fukiyomi",
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#161618" : "#f4f5f8", icon: path.join(__dirname, "icon.ico"),
    titleBarStyle: "hidden", titleBarOverlay: colours(),
    webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: true },
  });
  win.removeMenu();
  win.once("ready-to-show", () => win.show());
  // the interface never leaves the engine's own address; links go to the browser panel
  win.webContents.setWindowOpenHandler(({ url: u }) => { if (isWeb(u)) send("browse", u); return { action: "deny" }; });
  win.webContents.on("will-navigate", (e, u) => { if (!u.startsWith(`http://127.0.0.1:${port}/`)) { e.preventDefault(); if (isWeb(u)) send("browse", u); } });
  win.webContents.on("before-input-event", (e, i) => { if (i.key === "F11" && i.type === "keyDown") win.setFullScreen(!win.isFullScreen()); });
  win.on("closed", () => { win = null; });
  await show();
  const files = filesIn(process.argv.slice(app.isPackaged ? 0 : 1));
  if (files.length) send("open-files", files);
}

nativeTheme.on("updated", () => { if (win) { win.setTitleBarOverlay(colours()); win.setBackgroundColor(nativeTheme.shouldUseDarkColors ? "#161618" : "#f4f5f8"); } });

// --- things the interface may ask for
const handle = (name, fn) => ipcMain.handle(name, (e, ...a) => { if (!win || e.sender !== win.webContents) throw new Error("no"); return fn(...a); });
handle("pick-files", async () => (await dialog.showOpenDialog(win, { title: "Add manga", properties: ["openFile", "multiSelections"], filters: [{ name: "All files", extensions: ["*"] }, { name: "Books and archives", extensions: ["pdf", "cbz", "cbr", "cb7", "cbt", "zip", "rar", "7z", "tar", "epub", "mobi", "azw3"] }, { name: "Pictures", extensions: ["png", "jpg", "jpeg", "webp", "avif", "tif", "tiff", "heic", "jxl", "bmp", "gif", "psd"] }] })).filePaths);
handle("pick-folder", async title => (await dialog.showOpenDialog(win, { title, properties: ["openDirectory", "createDirectory"] })).filePaths[0] || null);
handle("pick-folders", async () => (await dialog.showOpenDialog(win, { title: "Add folders of manga", properties: ["openDirectory", "multiSelections"] })).filePaths);
handle("reveal", p => { if (typeof p === "string" && fs.existsSync(p)) shell.showItemInFolder(path.resolve(p)); });
handle("theme", t => { nativeTheme.themeSource = ["light", "dark"].includes(t) ? t : "system"; });
handle("full-screen", on => win.setFullScreen(!!on));

// --- the built-in browser: its own storage, no access to the app
function browser() {
  if (view) return view;
  const ses = session.fromPartition("persist:browser");
  ses.setPermissionRequestHandler((_w, _p, cb) => cb(false));
  view = new WebContentsView({ webPreferences: { session: ses, contextIsolation: true, sandbox: true, nodeIntegration: false } });
  const w = view.webContents, tell = () => send("browser-state", { url: w.getURL(), title: w.getTitle(), back: w.navigationHistory.canGoBack(), forward: w.navigationHistory.canGoForward(), loading: w.isLoading() });
  for (const ev of ["did-navigate", "did-navigate-in-page", "page-title-updated", "did-start-loading", "did-stop-loading"]) w.on(ev, tell);
  w.on("did-fail-load", (_e, code, text, u, main) => { if (main && code !== -3) send("browser-state", { url: u, title: "", error: "This page couldn't be opened. Check the address and your internet connection." }); });
  w.setWindowOpenHandler(({ url: u }) => { if (isWeb(u)) w.loadURL(u); return { action: "deny" }; });
  w.on("will-navigate", (e, u) => { if (!isWeb(u)) e.preventDefault(); });
  return view;
}
handle("browser-open", (u, box) => { if (!isWeb(u)) return; const v = browser(); win.contentView.addChildView(v); if (box) v.setBounds(box); v.webContents.loadURL(u).catch(() => {}); });
handle("browser-place", box => { if (view) view.setBounds(box); });
handle("browser-do", what => { if (!view) return; const w = view.webContents; if (what === "back") w.navigationHistory.goBack(); if (what === "forward") w.navigationHistory.goForward(); if (what === "reload") w.reload(); });
handle("browser-close", () => { if (view) { win.contentView.removeChildView(view); view.webContents.close(); view = null; } });
handle("open-outside", u => { if (isWeb(u)) shell.openExternal(u); });

app.whenReady().then(async () => {
  try { await startEngine(); await open(); } catch (e) { dialog.showErrorBox("Fukiyomi couldn't start", e.message); app.quit(); }
});
app.on("window-all-closed", () => app.quit());
let told = false;
app.on("before-quit", e => {
  quitting = true;
  if (told || !engine || !port) { if (engine) engine.kill(); return; }
  e.preventDefault(); told = true;                 // let the engine stop its work and free the graphics card first
  fetch(`http://127.0.0.1:${port}/api/close`, { method: "POST", headers: { "x-token": TOKEN }, signal: AbortSignal.timeout(2500) }).catch(() => {}).finally(() => { engine.kill(); app.quit(); });
});
