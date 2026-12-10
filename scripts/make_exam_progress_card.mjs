// カルカソンヌ模試の受付中の途中経過を X に出す画像（「締切まであと◯日・◯人が受験」＋その日の1問の盤面）を作る。
//
//   node scripts/make_exam_progress_card.mjs --days 4 --count 12 --q 2 --out /tmp/progress.png
//   （--today で「本日18時締切」の版。人数は Actions の exam-count.yml → scripts/exam.py count）
//
// 絵は模試のページ（docs/exam/index.html）そのまま。上に途中経過の帯を差し込み、--q 番の問題を開いて撮る。
// 画像は X の投稿用で、リポジトリには入れない（/mnt/project-files/x-posts/<日付>/ に置く）。

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DOCS = path.join(ROOT, "docs");

const arg = (k, d) => {
  const i = process.argv.indexOf(`--${k}`);
  return i < 0 ? d : process.argv[i + 1];
};
const days = Number(arg("days", "0"));
const count = Number(arg("count", "-1"));
const q = Number(arg("q", "1"));
const today = process.argv.includes("--today");
const out = arg("out", "exam-progress.png");
if (count < 0 || (!today && !(days > 0))) {
  console.error("--count と --days（または --today）を指定してください");
  process.exit(2);
}

function loadPlaywright() {
  const require = createRequire(import.meta.url);
  const tries = ["playwright"];
  try {
    tries.push(path.join(require("child_process").execSync("npm root -g", { encoding: "utf8" }).trim(), "playwright"));
  } catch {}
  for (const t of tries) {
    try {
      return require(t);
    } catch {}
  }
  console.error("playwright が見つかりません（npm i -g playwright）");
  process.exit(2);
}

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json" };
function serve() {
  const server = http.createServer((req, res) => {
    let p = path.join(DOCS, decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (p.startsWith(DOCS) && fs.existsSync(p) && fs.statSync(p).isDirectory()) p = path.join(p, "index.html");
    if (!p.startsWith(DOCS) || !fs.existsSync(p)) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(p)] || "application/octet-stream" });
    fs.createReadStream(p).pipe(res);
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

const { chromium } = loadPlaywright();
const server = await serve();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 1.5, locale: "ja-JP" });
// 受験の記録が無い新しい端末として開く（答えは入れない）
await page.goto(`http://127.0.0.1:${server.address().port}/exam/`);
await page.waitForSelector("#btnStart");
await page.click("#btnStart");
await page.waitForTimeout(400);
if (q > 1) {
  await page.locator("#progress button").nth(q - 1).click();
  await page.waitForTimeout(400);
}
await page.evaluate(
  ({ days, count, today, q }) => {
    const big = today ? "本日18時締切！" : `締切まであと${days}日！`;
    const div = document.createElement("div");
    div.style.cssText =
      "margin:10px 0 4px;padding:14px 18px;border-radius:14px;background:var(--gold);color:#1d2820;display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 18px";
    div.innerHTML =
      `<span style="font-family:var(--display);font-size:34px;line-height:1.2">${big}</span>` +
      `<span style="font-size:22px;font-weight:700">${count}人が受験しました</span>` +
      `<span style="font-size:15px;width:100%">受付 12/14(月) 18:00 まで・下は第${q}問</span>`;
    document.querySelector("header > div").appendChild(div);
    document.getElementById("progress").style.display = "none";
    document.querySelector(".top").style.display = "none";
  },
  { days, count, today, q }
);
await page.waitForTimeout(300);
// PC幅（盤と問題の欄が横並び）の横長で撮る: X の画像欄・ブラウザでの貼り付けで縮んでも字が読める
const box = await page.locator(".boardbox").boundingBox();
await page.screenshot({ path: out, clip: { x: 0, y: 0, width: 1200, height: Math.ceil(box.y + box.height + 16) } });
await browser.close();
server.close();
console.log(out);
