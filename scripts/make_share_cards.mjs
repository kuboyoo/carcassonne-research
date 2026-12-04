// 対戦ページの「Xでシェア」で貼るリンクのカード画像（1200×630 の JPEG）を、結果×AIの強さの組ごとに作る。
//
//   node scripts/make_share_cards.mjs
//
// 書き出し: docs/share/<結果>-<強さ>.jpg（日本語）・docs/en/share/<結果>-<強さ>.jpg（英語。ほかの言語も英語の絵を使う）
// 結果・強さ・文言は web/share_cards.json。カードを出すページ（og:image を持つ転送ページ）は scripts/build_share_pages.py。
// X のカードは貼られた URL の HTML を読んで静的に作られる（JavaScript は動かない）ので、対局ごとの絵は作れない。
// 代わりに組ごとに別の URL・別の絵を用意し、対戦ページが結果に合う URL を貼る。
// 盤の絵は送ってもらった対局（みんなの対局）の最終盤面で、同じ結果の対局を組ごとに別々に使う。
// 画像は手で作り直すもの（build_pages.py では作らない: 描画の環境で画素が変わり「docs が最新でない」にならないように）。
// X のカード: https://developer.x.com/en/docs/x-for-websites/cards/overview/summary-card-with-large-image（2:1、5MB 未満、JPG/PNG）

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DOCS = path.join(ROOT, "docs");
const SPEC = JSON.parse(fs.readFileSync(path.join(ROOT, "web", "share_cards.json"), "utf8"));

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
    const p = path.join(DOCS, decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (!p.startsWith(DOCS) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(p)] || "application/octet-stream" });
    fs.createReadStream(p).pipe(res);
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

// 点差 → 結果の id（web/play.html の shareResult と同じ区切り）。対戦ページは同点を後手の勝ちとして
// 競り勝ち・惜敗のカードを貼るので draw のカードは新しくは貼られないが、前に貼られたリンクのために残す
function resultOf(d) {
  const a = Math.abs(d);
  if (d === 0) return "draw";
  const side = d > 0 ? "win" : "lose";
  return a <= SPEC.close ? `${side}-close` : a >= SPEC.big ? `${side}-big` : side;
}

// 組ごとに使う対局（みんなの対局の通し番号、1から）。同じ結果の対局を順に割り当て、足りなければ繰り返す
const games = JSON.parse(fs.readFileSync(path.join(DOCS, "human_games", "0.json"), "utf8"));
const byResult = {};
games.forEach((g, i) => {
  const h = g.human_seat, d = g.scores[h] - g.scores[1 - h];
  (byResult[resultOf(d)] ||= []).push(i + 1);
});
const combos = [];
for (const r of SPEC.results) {
  const pool = byResult[r.id] && byResult[r.id].length ? byResult[r.id] : games.map((_, i) => i + 1);
  SPEC.levels.forEach((lv, j) => combos.push({ r, lv, game: pool[j % pool.length] }));
}

const only = process.argv[2]; // 例: node scripts/make_share_cards.mjs win-big-deep（1枚だけ作り直す）
const { chromium } = loadPlaywright();
const server = await serve();
const base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, locale: "ja-JP" });
for (const c of combos) {
  const name = `${c.r.id}-${c.lv.id}`;
  if (only && only !== name) continue;
  await page.goto(`${base}play.html#replay=${c.game}&ply=999`);
  await page.reload(); // # だけ変わると読み直さないので
  await page.waitForFunction(() => typeof G !== "undefined" && G && G.replay && G.board.length > 60, null, { timeout: 60000 });
  for (const lang of ["ja", "en"]) {
    const url = await page.evaluate(
      ({ r, lv, t, lang }) => {
        const W = 1200, H = 630, cv = document.createElement("canvas");
        cv.width = W; cv.height = H;
        const g = cv.getContext("2d");
        const font = (px, b = "bold ") => `${b}${px}px system-ui, "Hiragino Sans", "Noto Sans CJK JP", "Noto Sans JP", sans-serif`;
        const [bg, ac] = r.theme;
        const win = r.id.startsWith("win");
        g.fillStyle = bg; g.fillRect(0, 0, W, H);
        // 飾り: 勝ちは紙吹雪、ほかは淡い斜めの帯（結果ごとに見た目を変える）
        let seed = [...r.id + lv.id].reduce((s, ch) => (s * 31 + ch.charCodeAt(0)) >>> 0, 7);
        const rnd = () => ((seed = (seed * 1103515245 + 12345) >>> 0) / 4294967296);
        if (win) {
          const cols = [ac, "#e0b000", "#3a7bd5", "#d2452f", "#2f8f4f"];
          for (let i = 0; i < (r.id === "win-big" ? 90 : 45); i++) {
            g.save(); g.translate(620 + rnd() * 580, rnd() * H); g.rotate(rnd() * 3.14);
            g.fillStyle = cols[i % cols.length]; g.globalAlpha = 0.4; g.fillRect(-7, -3, 14, 6); g.restore();
          }
        } else {
          g.save(); g.globalAlpha = 0.07; g.fillStyle = ac;
          for (let x = 600; x < W + H; x += 70) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x + 30, 0); g.lineTo(x + 30 - H, H); g.lineTo(x - H, H); g.fill(); }
          g.restore();
        }
        // 左: 最終盤面（白い枠の中）
        g.fillStyle = "#fffdf7"; g.fillRect(24, 24, 582, 582);
        g.strokeStyle = ac; g.lineWidth = 6; g.strokeRect(24, 24, 582, 582);
        const xs = G.board.map((b) => b.x), ys = G.board.map((b) => b.y);
        const x0 = Math.min(...xs), x1 = Math.max(...xs), y1 = Math.max(...ys), y0 = Math.min(...ys);
        const cols = x1 - x0 + 1, rows = y1 - y0 + 1, box = 550;
        const S = Math.floor(box / Math.max(cols, rows));
        const ox = 40 + Math.round((box - cols * S) / 2), oy = 40 + Math.round((box - rows * S) / 2);
        for (const b of G.board) g.drawImage(tileCanvas(b.t, b.v), ox + (b.x - x0) * S, oy + (y1 - b.y) * S, S, S);
        const ms = G.end_meeples && G.end_meeples.length ? G.end_meeples : G.meeples, keep = ctx;
        ctx = g;
        try {
          for (const m of ms) {
            const b = G.board.find((q) => q.x === m.x && q.y === m.y);
            if (!b) continue;
            const [ax, ay] = anchors(b.t, b.v)[m.piece];
            meepleGlyph(ox + (m.x - x0 + ax) * S, oy + (y1 - m.y + ay) * S, Math.max(12, S * 0.3), PCOL[m.player], LIB[b.t].variants[b.v].pieces[m.piece].kind === "F");
            TileArt.shields(g, ox + (m.x - x0) * S, oy + (y1 - m.y) * S, S, LIB[b.t].variants[b.v]);
          }
        } finally { ctx = keep; }
        // 右: 題・結果・相手の強さ・誘い
        const L = 650, R = W - 40;
        const fit = (s, px, maxW, b) => { let p = px; do { g.font = font(p, b); } while (g.measureText(s).width > maxW && (p -= 2) > 12); };
        g.fillStyle = "#333"; fit(t.brand, 30, R - L); g.fillText(t.brand, L, 80);
        g.fillStyle = ac; g.fillRect(L, 96, 64, 6);
        g.fillStyle = ac; fit(r[lang][0], 112, R - L); g.fillText(r[lang][0], L, 230);
        g.fillStyle = "#222"; fit(r[lang][1], 34, R - L, "600 "); g.fillText(r[lang][1], L, 290);
        // 相手の強さ: 札と星（4段）
        g.fillStyle = "#444"; g.font = font(24, "500 "); g.fillText(t.vs, L, 366);
        const vsW = g.measureText(t.vs).width + 12;
        fit(lv[lang], 30, R - L - vsW); g.fillStyle = "#222"; g.fillText(lv[lang], L + vsW, 366);
        g.font = font(34, ""); let sx = L;
        for (let i = 0; i < 4; i++) { g.fillStyle = i < lv.stars ? "#e0a800" : "rgba(0,0,0,.18)"; g.fillText("★", sx, 414); sx += 40; }
        // 誘い（ボタン風）
        g.fillStyle = ac; const bw = R - L, by = 470;
        g.beginPath(); g.roundRect(L, by, bw, 76, 14); g.fill();
        g.fillStyle = "#fff"; fit(t.cta, 40, bw - 40); g.fillText(t.cta, L + 22, by + 52);
        g.fillStyle = "#333"; fit(t.cta2, 24, bw, "500 "); g.fillText(t.cta2, L, 586);
        return cv.toDataURL("image/jpeg", 0.86);
      },
      { r: c.r, lv: c.lv, t: SPEC.text[lang], lang },
    );
    const dir = path.join(DOCS, lang === "en" ? "en" : "", "share");
    fs.mkdirSync(dir, { recursive: true });
    const out = path.join(dir, `${name}.jpg`);
    fs.writeFileSync(out, Buffer.from(url.split(",")[1], "base64"));
    console.log(`${path.relative(ROOT, out)}（みんなの対局 ${c.game} 局目の盤）`);
  }
}
// 絵に描いた文言の写し。web/share_cards.json の文言を変えて絵を作り直し忘れると tests/test_share_cards.py が止める
fs.writeFileSync(
  path.join(DOCS, "share", "cards_text.json"),
  JSON.stringify({ results: SPEC.results, levels: SPEC.levels, text: SPEC.text }, null, 1) + "\n",
);
await browser.close();
server.close();
