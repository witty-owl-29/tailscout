// Record the demo video (browser segment). Prints step timestamps (seconds
// from recording start) so make_video.sh can place captions accurately.
// Usage: node scripts/video.mjs
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); }
catch { ({ chromium } = require("/home/hatch/workspace/makefun/shots-tool/node_modules/playwright")); }

const STATIC = new URL("../tailscout/static/", import.meta.url).pathname;
const MIME = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json" };

const server = createServer(async (req, res) => {
  try {
    const rel = req.url === "/" ? "index.html" : normalize(req.url).replace(/^\/+/, "");
    const data = await readFile(join(STATIC, rel));
    res.writeHead(200, { "Content-Type": MIME[extname(rel)] || "application/octet-stream" });
    res.end(data);
  } catch { res.writeHead(404); res.end("not found"); }
});
await new Promise((r) => server.listen(8902, r));

// Browser proxy: TAILSCOUT_BROWSER_PROXY wins (e.g. a local CONNECT shim
// when the egress proxy rejects Chromium's own auth tunneling).
const proxyUrl = process.env.TAILSCOUT_BROWSER_PROXY || process.env.https_proxy || process.env.HTTPS_PROXY;
const ctxOpts = {
  viewport: { width: 1280, height: 800 },
  ignoreHTTPSErrors: true,
  recordVideo: { dir: "/tmp/ts-video", size: { width: 1280, height: 800 } },
};
if (proxyUrl) {
  const u = new URL(proxyUrl);
  ctxOpts.proxy = { server: `${u.protocol}//${u.host}`, username: decodeURIComponent(u.username), password: decodeURIComponent(u.password), bypass: "127.0.0.1,localhost" };
}

const browser = await chromium.launch({ args: ["--no-sandbox"] });
const ctx = await browser.newContext(ctxOpts);
const page = await ctx.newPage();
const t0 = Date.now();
const mark = (label) => console.log(`MARK ${((Date.now() - t0) / 1000).toFixed(1)} ${label}`);

// 1. Scout board
await page.goto("http://127.0.0.1:8902/", { waitUntil: "networkidle" });
await page.waitForSelector(".card", { timeout: 30000 });
mark("board");
await page.waitForTimeout(3500);
await page.mouse.wheel(0, 500);
await page.waitForTimeout(2500);
await page.mouse.wheel(0, 500);
await page.waitForTimeout(2500);
await page.mouse.wheel(0, -1200);
await page.waitForTimeout(800);

// 2. Memo modal
mark("memo-open");
await page.click(".card");
await page.waitForSelector(".memo", { timeout: 10000 });
await page.waitForTimeout(2500);
const modal = await page.$(".modal");
await page.evaluate(() => { document.querySelector(".modal").scrollTop = 500; });
await page.waitForTimeout(2500);
await page.evaluate(() => { document.querySelector(".modal").scrollTop = 1100; });
await page.waitForTimeout(2500);
await page.keyboard.press("Escape");
await page.waitForTimeout(600);

// 3. Live check
mark("check-tab");
await page.click('[data-tab="check"]');
await page.waitForTimeout(800);
await page.type("#checkInput", "BONK", { delay: 120 });
mark("check-run");
await page.click('#checkForm button[type="submit"]');
await page.waitForSelector("#checkResult .memo", { timeout: 120000 });
mark("check-done");
await page.waitForTimeout(2500);
await page.mouse.wheel(0, 450);
await page.waitForTimeout(2500);

// 4. Watchlist
mark("watch-tab");
await page.click('[data-tab="watch"]');
await page.waitForTimeout(800);
await page.type("#watchInput", "BONK", { delay: 100 });
await page.click('#watchForm button[type="submit"]');
await page.waitForSelector("#watchList .watch-row", { timeout: 120000 });
mark("watch-added");
await page.waitForTimeout(1200);
mark("watch-run");
await page.click("#watchRunBtn");
await page.waitForSelector("#watchResults .memo", { timeout: 120000 });
mark("watch-done");
await page.waitForTimeout(3000);

mark("end");
await ctx.close();
await browser.close();
server.close();
console.log("video segment recorded to /tmp/ts-video");
