// Draws packaging/icon.icns (Mac) and packaging/icon.png (Linux) from web/icon.svg. Needed only when the drawing changes: node tools/icons.cjs
const fs = require('fs'), path = require('path'), { chromium } = require('playwright');
const root = path.join(__dirname, '..'), svg = 'data:image/svg+xml;base64,' + fs.readFileSync(path.join(root, 'web/icon.svg')).toString('base64');
const KINDS = { ic11: 32, ic12: 64, ic07: 128, ic13: 256, ic08: 256, ic14: 512, ic09: 512, ic10: 1024 };

(async () => {
  const b = await chromium.launch();
  const draw = async (size, part) => {
    const p = await b.newPage({ viewport: { width: size, height: size } });
    await p.setContent(`<body style="margin:0;height:100vh;display:grid;place-items:center"><img src="${svg}" style="width:${part * 100}%;aspect-ratio:1">`);
    await p.waitForFunction(() => document.images[0].complete && document.images[0].naturalWidth);
    const png = await p.screenshot({ omitBackground: true });
    await p.close();
    return png;
  };
  const part = (kind, data) => { const h = Buffer.alloc(8); h.write(kind, 0, 'latin1'); h.writeUInt32BE(data.length + 8, 4); return Buffer.concat([h, data]); };
  const all = [];
  for (const [kind, size] of Object.entries(KINDS)) all.push(part(kind, await draw(size, 824 / 1024)));  // the tile of a Mac icon fills 824 of 1024
  fs.writeFileSync(path.join(root, 'packaging/icon.icns'), part('icns', Buffer.concat(all)));
  fs.writeFileSync(path.join(root, 'packaging/icon.png'), await draw(512, 1));
  await b.close();
})();
