// Capture README screenshots from the static demo (snapshot mode).
// Usage: node scripts/shots.mjs   (serves tailscout/static on :8901 itself)
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright")); }
catch { ({ chromium } = require("/home/hatch/workspace/makefun/shots-tool/node_modules/playwright")); }

const STATIC = new URL("../tailscout/static/", import.meta.url).pathname;
const OUT = new URL("../docs/screenshots/", import.meta.url).pathname;
const MIME = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json" };

const server = createServer(async (req, res) => {
  try {
    const rel = req.url === "/" ? "index.html" : normalize(req.url).replace(/^\/+/, "");
    const data = await readFile(join(STATIC, rel));
    res.writeHead(200, { "Content-Type": MIME[extname(rel)] || "application/octet-stream" });
    res.end(data);
  } catch {
    res.writeHead(404); res.end("not found");
  }
});
await new Promise((r) => server.listen(8901, r));

const browser = await chromium.launch({ args: ["--no-sandbox"] });
// Browser proxy: TAILSCOUT_BROWSER_PROXY wins (e.g. a local CONNECT shim
// when the egress proxy rejects Chromium's own auth tunneling).
const proxyUrl = process.env.TAILSCOUT_BROWSER_PROXY || process.env.https_proxy || process.env.HTTPS_PROXY;
const ctxOpts = { viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2, ignoreHTTPSErrors: true };
if (proxyUrl) {
  const u = new URL(proxyUrl);
  ctxOpts.proxy = { server: `${u.protocol}//${u.host}`, username: decodeURIComponent(u.username), password: decodeURIComponent(u.password), bypass: "127.0.0.1,localhost" };
}
const page = await browser.newPage(ctxOpts);
await page.goto("http://127.0.0.1:8901/", { waitUntil: "networkidle" });
await page.waitForSelector(".card", { timeout: 20000 });
await page.waitForTimeout(600);
await page.screenshot({ path: join(OUT, "scout-board.png") });
console.log("scout-board.png");

// Memo modal from the first card
await page.click(".card");
await page.waitForSelector(".memo", { timeout: 10000 });
await page.waitForTimeout(400);
await page.screenshot({ path: join(OUT, "memo.png") });
console.log("memo.png");
await page.keyboard.press("Escape");

// How-it-works tab
await page.click('[data-tab="how"]');
await page.waitForTimeout(300);
await page.screenshot({ path: join(OUT, "how-it-works.png") });
console.log("how-it-works.png");

// Live check tab (browser queries CoinGecko + Solana RPC + Jupiter)
await page.click('[data-tab="check"]');
await page.fill("#checkInput", "BONK");
await page.click('#checkForm button[type="submit"]');
await page.waitForSelector("#checkResult .memo", { timeout: 180000 });
await page.waitForTimeout(500);
await page.screenshot({ path: join(OUT, "live-check.png") });
console.log("live-check.png");

await browser.close();
server.close();
