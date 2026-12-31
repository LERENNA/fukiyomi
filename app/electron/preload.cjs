const { contextBridge, ipcRenderer, webUtils } = require("electron");
const call = n => (...a) => ipcRenderer.invoke(n, ...a);
const on = n => fn => { const f = (_e, d) => fn(d); ipcRenderer.on(n, f); return () => ipcRenderer.removeListener(n, f); };
contextBridge.exposeInMainWorld("desktop", {
  pickFiles: call("pick-files"), pickFolder: call("pick-folder"), pickFolders: call("pick-folders"), reveal: call("reveal"), theme: call("theme"), fullScreen: call("full-screen"),
  pathOf: f => webUtils.getPathForFile(f),
  browser: { open: call("browser-open"), place: call("browser-place"), do: call("browser-do"), close: call("browser-close"), outside: call("open-outside"), onState: on("browser-state") },
  onFiles: on("open-files"), onBrowse: on("browse"), onRestart: on("engine-restarted"),
});
