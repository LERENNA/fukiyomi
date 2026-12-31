// Draws the app icon from ui/public/logo.svg: node make-icon.cjs. Small sizes get fewer, thicker lines so they stay clear.
const { chromium } = require("playwright-core"), fs = require("node:fs"), path = require("node:path");
const svg = fs.readFileSync(path.join(__dirname, "ui/public/logo.svg"), "utf8"), small = svg.replace("M24 36H41M24 44H41M24 52H35M75 35V54M67 35V54M59 37V47", "M26 39H40M26 51H37M74 37V54M62 37V49").replace('stroke-width="4"', 'stroke-width="6"');
(async () => {
  const b = await chromium.launch({ channel: "msedge" }), sizes = [16, 24, 32, 48, 64, 128, 256], pngs = [];
  for (const s of [...sizes, 512]) {
    const p = await b.newPage({ viewport: { width: s, height: s } });
    await p.setContent(`<style>*{margin:0}svg{display:block;width:${s}px;height:${s}px}</style>${s <= 32 ? small : svg}`);
    pngs.push(await p.screenshot({ omitBackground: true })); await p.close();
  }
  await b.close(); fs.writeFileSync(path.join(__dirname, "../assets/logo.png"), pngs.pop());
  const head = Buffer.alloc(6 + 16 * sizes.length); head.writeUInt16LE(1, 2); head.writeUInt16LE(sizes.length, 4); let at = head.length;
  sizes.forEach((s, i) => { const o = 6 + 16 * i; head[o] = head[o + 1] = s % 256; head.writeUInt16LE(1, o + 4); head.writeUInt16LE(32, o + 6); head.writeUInt32LE(pngs[i].length, o + 8); head.writeUInt32LE(at, o + 12); at += pngs[i].length; });
  fs.writeFileSync(path.join(__dirname, "electron/icon.ico"), Buffer.concat([head, ...pngs]));
})();
