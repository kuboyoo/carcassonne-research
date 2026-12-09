// 対戦ページ（docs/play.html）の重さを測り、版どうしで比べる。
//
//   node scripts/perf_bench.mjs                          # 今の作業ツリーの docs/ を測る
//   node scripts/perf_bench.mjs --rev 1125bc42 --rev HEAD  # git の版ごとに測って並べる（docs/ を git から直接出す）
//   node scripts/perf_bench.mjs --base origin/main --head WORK --check  # 悪化していたら終了コード 1（CI の perf ジョブ）
//
// オプション: --runs N（1版あたりの回数。版を交互に回して中央値）・--moves N（自分の手の数）・
//             --level K（AIの強さ。既定は standard。default ならページの既定＝初めての人と同じ「やさしい」＋初心者モード）・
//             --json FILE（結果を保存）・--only mobile|pc・--no-gpu（WebGPU の無い端末として測る）・
//             --budget MS（1回の対局でAIを待つ合計の上限。超えたらそこで打ち切り「時間切れ」にする。既定 60000。CI が時間切れで止まらないように）・
//             --ort-dir DIR（CDN に出られない所では、npm pack onnxruntime-web@版 の package/dist を DIR に置いてそこから出す）
// WebGPU は既定で有り（今の PC・Android・iOS 26 の多くは WebGPU があり、シャラクソンヌが動く）。ヘッドレスの Chromium では
// SwiftShader（CPU で GPU をまねる）で動かすので、GPU の計算の時間は実機より長く出る。版どうしの比べには使える。
//
// 測るもの（2026-12-09 satou「前の版より重くしない・前の版と比べて」。docs/PERF.md）:
//   - 読み込み: 送る量（gzip 後。GitHub Pages は gzip で送る）・ファイル数・開いてから対局を始められるまでの時間・
//     その間に画面のスレッドが動いた時間（CDP Performance.getMetrics の ScriptDuration・TaskDuration）
//   - 対局: 自分が置いてから AI の手が返ってくるまでの時間（中央値）・その間に画面が固まった時間（50ms を超えた仕事の合計 = Long Tasks）
//   - メモリ: JS ヒープ・DOM の数（対局の後）
// スマホは 390×844・タッチ・CPU を 4 倍遅く（Lighthouse のスマホの測り方と同じ倍率）、PC は 1280×800・そのままの速さ。
//
// Playwright（npm の playwright）と Chromium が要る（scripts/ui_check.mjs と同じ）。

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function loadPlaywright() {
  const require = createRequire(import.meta.url);
  const tries = ["playwright", path.join(process.env.npm_config_prefix || "/opt/node22", "lib/node_modules/playwright")];
  try {
    tries.push(path.join(execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim(), "playwright"));
  } catch {}
  for (const t of tries) {
    try {
      return require(t);
    } catch {}
  }
  console.error("playwright が見つかりません（npm i -g playwright）");
  process.exit(2);
}

// ---- 引数 --------------------------------------------------------------------
const args = process.argv.slice(2);
const opt = { revs: [], runs: 3, moves: 8, level: "standard", json: null, check: false, only: null, base: null, head: null, gpu: true, budget: 60000 };
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  if (a === "--rev") opt.revs.push(args[++i]);
  else if (a === "--runs") opt.runs = +args[++i];
  else if (a === "--moves") opt.moves = +args[++i];
  else if (a === "--level") opt.level = args[++i];
  else if (a === "--json") opt.json = args[++i];
  else if (a === "--only") opt.only = args[++i];
  else if (a === "--base") opt.base = args[++i];
  else if (a === "--head") opt.head = args[++i];
  else if (a === "--check") opt.check = true;
  else if (a === "--no-gpu") opt.gpu = false;
  else if (a === "--ort-dir") opt.ortDir = args[++i];
  else if (a === "--budget") opt.budget = +args[++i];
  else {
    console.error("知らないオプション: " + a);
    process.exit(2);
  }
}
if (opt.base) opt.revs = [opt.base, opt.head || "WORK"];
if (!opt.revs.length) opt.revs = ["WORK"];

// ---- docs/ を版ごとに出すサーバー ------------------------------------------------
// GitHub Pages と同じく10分キャッシュさせる（Worker が同じファイルを読み直すのは数えない）。
// WORK は作業ツリーの docs/、それ以外は git の版の docs/（git show で1ファイルずつ。取り出さなくてよい）
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".css": "text/css", ".wasm": "application/wasm", ".onnx": "application/octet-stream" };
const cache = new Map();
const cdn = new Map();
function readDoc(rev, p) {
  const key = rev + ":" + p;
  if (cache.has(key)) return cache.get(key);
  let buf = null;
  try {
    if (rev === "WORK") buf = fs.readFileSync(path.join(ROOT, "docs", p));
    else buf = execFileSync("git", ["show", `${rev}:docs/${p}`], { cwd: ROOT, maxBuffer: 1 << 30, stdio: ["ignore", "pipe", "ignore"] });
  } catch {
    buf = null;
  }
  cache.set(key, buf);
  return buf;
}
function startServer() {
  const server = http.createServer((req, res) => {
    // /<版の番号>/<docs の中のパス>
    const u = new URL(req.url, "http://x");
    const m = u.pathname.match(/^\/r(\d+)\/(.*)$/);
    const rev = m ? opt.revs[+m[1]] : null;
    let p = m ? decodeURIComponent(m[2]) : "";
    if (p === "" || p.endsWith("/")) p += "index.html";
    const buf = rev ? readDoc(rev, p) : null;
    if (!buf) {
      res.writeHead(404);
      return res.end("not found");
    }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(p)] || "application/octet-stream", "Cache-Control": "max-age=600" });
    res.end(buf);
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

const PROFILES = [
  { name: "mobile", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 3, cpu: 4 },
  { name: "pc", viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false, deviceScaleFactor: 1, cpu: 1 },
].filter((p) => !opt.only || p.name === opt.only);

const median = (xs) => {
  const s = xs.filter((x) => x != null && !Number.isNaN(x)).sort((a, b) => a - b);
  if (!s.length) return null;
  const k = s.length >> 1;
  return s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2;
};

// ブラウザ全体（画面・Worker・GPU のプロセス）が使うメモリ（Linux の /proc の PSS の合計、MB）。
// JS ヒープには Worker や WebGPU・WASM の分が入らないので、こちらで見る（iPhone はここが大きいと落ちる）
let browserPid = null;
function treePssMB() {
  if (!browserPid || process.platform !== "linux") return null;
  const kids = new Map();
  for (const d of fs.readdirSync("/proc")) {
    if (!/^\d+$/.test(d)) continue;
    try {
      const ppid = +fs.readFileSync(`/proc/${d}/stat`, "utf8").split(") ")[1].split(" ")[1];
      if (!kids.has(ppid)) kids.set(ppid, []);
      kids.get(ppid).push(+d);
    } catch {}
  }
  let kb = 0;
  const stack = [browserPid];
  while (stack.length) {
    const pid = stack.pop();
    try {
      const m = fs.readFileSync(`/proc/${pid}/smaps_rollup`, "utf8").match(/^Pss:\s+(\d+)/m);
      if (m) kb += +m[1];
    } catch {}
    stack.push(...(kids.get(pid) || []));
  }
  return kb / 1024;
}

// ---- 1回の計測 -----------------------------------------------------------------
async function measure(browser, base, ri, prof) {
  const mem0 = treePssMB();
  let memPeak = mem0;
  const sampler = setInterval(() => {
    const v = treePssMB();
    if (v != null && v > memPeak) memPeak = v;
  }, 250);
  const ctx = await browser.newContext({ viewport: prof.viewport, isMobile: prof.isMobile, hasTouch: prof.hasTouch, deviceScaleFactor: prof.deviceScaleFactor, locale: "ja-JP", serviceWorkers: "block" });
  // 外のサイト（フォーム・Ko-fi など）には出ない。測るのはこのサイトのファイルだけ
  // ONNX Runtime Web だけは CDN（jsDelivr）から読む（docs/PLAY_DEEP.md）。一度読んだら覚えておく
  await ctx.route((url) => !url.href.startsWith(base), async (route) => {
    const u = route.request().url();
    if (!u.startsWith("https://cdn.jsdelivr.net/")) return route.abort();
    const local = opt.ortDir && u.match(/\/npm\/onnxruntime-web@[^/]+\/dist\/([^/?]+)$/);
    if (!cdn.has(u) && local && fs.existsSync(path.join(opt.ortDir, local[1]))) {
      const f = local[1];
      cdn.set(u, { status: 200, headers: { "content-type": TYPES[path.extname(f)] || "application/octet-stream", "access-control-allow-origin": "*" }, body: fs.readFileSync(path.join(opt.ortDir, f)) });
    }
    if (!cdn.has(u)) {
      try {
        const r = await route.fetch();
        cdn.set(u, { status: r.status(), headers: r.headers(), body: await r.body() });
      } catch {
        return route.abort();
      }
    }
    return route.fulfill(cdn.get(u));
  });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("Performance.enable");
  if (prof.cpu > 1) await cdp.send("Emulation.setCPUThrottlingRate", { rate: prof.cpu });
  // 50ms を超えた画面のスレッドの仕事（Long Tasks）を数える
  await page.addInitScript(() => {
    window.__long = [];
    try {
      new PerformanceObserver((l) => {
        for (const e of l.getEntries()) window.__long.push([e.startTime, e.duration]);
      }).observe({ type: "longtask", buffered: true });
    } catch {}
  });
  // 送った量（gzip 後）
  const files = [];
  const seen = new Set();
  page.on("response", async (r) => {
    if (seen.has(r.url())) return;
    seen.add(r.url());
    if (!r.url().startsWith(base) && !r.url().startsWith("https://cdn.jsdelivr.net/")) return;
    try {
      const b = await r.body();
      files.push({ url: r.url().replace(base, ""), raw: b.length, gz: zlib.gzipSync(b, { level: 6 }).length });
    } catch {
      // Worker の中の fetch など、中身を受け取れない応答は大きさだけ数える（網などの圧縮の効かないファイル）
      const n = +(r.headers()["content-length"] || 0);
      if (n) files.push({ url: r.url().replace(base, ""), raw: n, gz: n });
    }
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message || e)));
  const metrics = async () => Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map((m) => [m.name, m.value]));

  const t0 = Date.now();
  await page.goto(`${base}r${ri}/play.html`, { waitUntil: "load" });
  // 開いて「新しい対局」を始められるようになるまで（AIの強さの一覧が入る）
  await page.waitForFunction(() => document.querySelectorAll("#fLevel option").length > 0, null, { timeout: 60000 });
  const readyMs = Date.now() - t0;
  await page.waitForTimeout(500);
  const mLoad = await metrics();
  const longLoad = await page.evaluate(() => window.__long.reduce((s, [, d]) => s + d, 0));

  // 対局を始める（先手・山札は決めた番号・AIの強さ）。どの版にもある「新しい対局」の窓で始める
  const level = await page.evaluate((lv) => {
    if (!document.querySelector("dialog#dlg[open]")) document.getElementById("btnNew").click();
    document.getElementById("fSeed").value = "12345";
    document.getElementById("fSeat").value = "0";
    const sel = document.getElementById("fLevel");
    if (lv !== "default" && [...sel.options].some((o) => o.value === lv && !o.disabled)) sel.value = lv;
    return sel.value;
  }, opt.level);
  await page.locator("dialog#dlg[open] button.primary").first().click();
  await page.waitForFunction(() => typeof G !== "undefined" && G && G.placements && G.placements.length && myTurn(), null, { timeout: 120000 });
  const mStart = await metrics();
  const longStart = await page.evaluate(() => window.__long.length);

  // 自分の手を置く（置ける場所の最初・ミープルなし）→ AIが返すまでの時間
  const replies = [];
  let waited = 0, timedOut = false;
  for (let k = 0; k < opt.moves; k++) {
    const done = await page.evaluate(() => !G || G.over || !G.placements || !G.placements.length);
    if (done) break;
    const t = Date.now();
    await page.evaluate(() => {
      const p = G.placements[0];
      sendMove(p.x, p.y, p.v, null);
    });
    try {
      await page.waitForFunction(() => G && (G.over || (myTurn() && G.placements && G.placements.length)), null, { timeout: Math.max(1000, opt.budget - waited), polling: 50 });
    } catch {
      timedOut = true;
    }
    replies.push(Date.now() - t);
    waited += Date.now() - t;
    if (timedOut || waited >= opt.budget) {
      timedOut = timedOut || k + 1 < opt.moves;
      break;
    }
  }
  // おすすめの手の解析（初心者モード）が裏で終わるのを少し待ってから測る
  await page.waitForTimeout(1000);
  const mEnd = await metrics();
  const longGame = await page.evaluate((n) => window.__long.slice(n), longStart);
  await page.evaluate(() => window.gc && window.gc());
  const mGc = await metrics();  // DOM の数・ヒープは片付けの後（捨てた要素も片付くまで数に入るため）
  const heap = mGc.JSHeapUsedSize;
  clearInterval(sampler);
  await ctx.close();

  const gz = files.reduce((s, f) => s + f.gz, 0);
  if (timedOut) errors.push(`時間切れ: AIの手を ${opt.budget}ms 待っても ${opt.moves} 手が終わらない`);
  return {
    level,
    errors,
    timedOut,
    load: {
      gzKB: gz / 1024,
      rawKB: files.reduce((s, f) => s + f.raw, 0) / 1024,
      files: files.length,
      readyMs,
      scriptMs: mLoad.ScriptDuration * 1000,
      taskMs: mLoad.TaskDuration * 1000,
      longMs: longLoad,
    },
    game: {
      replyMs: median(replies),
      firstReplyMs: replies[0],
      replies,
      // 1手あたり（前の版が時間切れで途中までしか指せなかったときも、同じ物差しで比べられるように）
      moves: replies.length,
      taskMs: ((mEnd.TaskDuration - mStart.TaskDuration) * 1000) / Math.max(1, replies.length),
      longMs: longGame.reduce((s, [, d]) => s + d, 0) / Math.max(1, replies.length),
      maxLongMs: longGame.reduce((m, [, d]) => Math.max(m, d), 0),
    },
    mem: { heapMB: heap / 1e6, nodes: mGc.Nodes, peakMB: memPeak == null ? null : memPeak - mem0 },
    files: files.sort((a, b) => b.gz - a.gz).slice(0, 8),
  };
}

// ---- 版を交互に回して中央値 -------------------------------------------------------
const KEYS = [
  ["load.gzKB", "読み込み量 gzip KB", 0],
  ["load.files", "ファイル数", 0],
  ["load.readyMs", "開いて始められるまで ms", 0],
  ["load.scriptMs", "読み込み中のJS ms", 0],
  ["load.longMs", "読み込み中に固まった ms", 0],
  ["game.firstReplyMs", "最初の手が返るまで ms", 0],
  ["game.replyMs", "AIの手が返るまで ms（中央値）", 0],
  ["game.moves", "指せた手の数", 0],
  ["game.taskMs", "対局中の画面スレッド ms（1手あたり）", 0],
  ["game.longMs", "対局中に固まった ms（1手あたり）", 0],
  ["game.maxLongMs", "一番長く固まった ms", 0],
  ["mem.heapMB", "JSヒープ MB", 1],
  ["mem.nodes", "DOM の数", 0],
  ["mem.peakMB", "ブラウザ全体のメモリの増え MB（最大）", 0],
];
const get = (o, k) => k.split(".").reduce((a, s) => (a == null ? a : a[s]), o);

// 悪化とみなす幅（CI の --check）。時間は同じ機械で交互に測っても揺れるので広め、量は決まった値なので狭め
const LIMITS = {
  "load.gzKB": { rel: 0.05, abs: 20 },
  "load.files": { rel: 0, abs: 2 },
  "load.readyMs": { rel: 0.25, abs: 300 },
  "load.scriptMs": { rel: 0.25, abs: 100 },
  "load.longMs": { rel: 0.3, abs: 150, spread: true },
  "game.replyMs": { rel: 0.25, abs: 300 },
  "game.taskMs": { rel: 0.3, abs: 60 },
  "game.longMs": { rel: 0.35, abs: 100, spread: true },
  "mem.heapMB": { rel: 0.15, abs: 5 },
  "mem.nodes": { rel: 0.15, abs: 300 },
  "mem.peakMB": { rel: 0.2, abs: 40 },
  "game.firstReplyMs": { rel: 0.3, abs: 500 },
};

async function main() {
  const { chromium } = loadPlaywright();
  const server = await startServer();
  const base = `http://127.0.0.1:${server.address().port}/`;
  const gpuArgs = ["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-angle=swiftshader", "--use-webgpu-adapter=swiftshader"];
  // 1回ごとにブラウザを起こし直す。GPU のプロセスはブラウザで1つなので、前の回（重い版）の GPU の計算が残ると
  // 次の回の盤の描画まで遅くなる（2026-12-09 CI で、軽い版の「固まった時間」が前の重い版の直後だけ増えた）
  const launch = async () => {
    const browser = await chromium.launch({ args: ["--js-flags=--expose-gc", "--enable-precise-memory-info", ...(opt.gpu ? gpuArgs : [])] });
    // Playwright が起こしたブラウザのプロセス（メモリを測る根）
    browserPid = null;
    try {
      const ps = execFileSync("ps", ["-eo", "pid,ppid,args"], { encoding: "utf8" }).split("\n").map((l) => l.trim().split(/\s+/));
      const root = ps.filter((c) => +c[1] === process.pid && /chrom/i.test(c.slice(2).join(" "))).pop();
      if (root) browserPid = +root[0];
    } catch {}
    return browser;
  };
  const results = {}; // results[prof][ri] = [run, ...]
  for (const prof of PROFILES) {
    results[prof.name] = opt.revs.map(() => []);
    for (let run = 0; run < opt.runs; run++) {
      // 版の順番を回ごとに入れ替える（後に測る方が有利・不利にならないように）
      const order = opt.revs.map((_, i) => i);
      if (run % 2) order.reverse();
      for (const ri of order) {
        const browser = await launch();
        try {
          const r = await measure(browser, base, ri, prof);
          results[prof.name][ri].push(r);
          process.stderr.write(`${prof.name} ${opt.revs[ri]} #${run + 1}: AI ${Math.round(r.game.replyMs)}ms 固まり ${Math.round(r.game.longMs)}ms/手 読み込み ${Math.round(r.load.gzKB)}KB\n`);
        } catch (e) {
          process.stderr.write(`${prof.name} ${opt.revs[ri]} #${run + 1}: 失敗 ${e.message.split("\n")[0]}\n`);
        }
        await browser.close();
      }
    }
  }
  server.close();

  // 表にする
  const summary = {};
  let out = `対戦ページの重さ（WebGPU ${opt.gpu ? "あり" : "なし"}・AIの強さ ${opt.level}・自分の手 ${opt.moves} 回・各 ${opt.runs} 回の中央値）\n`;
  const bad = [];
  for (const prof of PROFILES) {
    summary[prof.name] = opt.revs.map((rev, ri) => {
      const runs = results[prof.name][ri];
      const s = { rev, level: runs[0] && runs[0].level, n: runs.length, errors: [...new Set(runs.flatMap((r) => r.errors))], files: runs[0] && runs[0].files };
      for (const [k] of KEYS) s[k] = median(runs.map((r) => get(r, k)));
      return s;
    });
    out += `\n## ${prof.name === "mobile" ? "スマホ（390px・CPU 4倍遅く）" : "PC（1280px）"}\n\n| 項目 | ${opt.revs.map((r) => r.slice(0, 10)).join(" | ")} |\n|---|${opt.revs.map(() => "---:").join("|")}|\n`;
    for (const [k, label, dp] of KEYS) {
      out += `| ${label} | ${summary[prof.name].map((s) => (s[k] == null ? "-" : s[k].toFixed(dp))).join(" | ")} |\n`;
    }
    const errs = summary[prof.name].filter((s) => s.errors.length);
    for (const s of errs) out += `\n${s.rev} のエラー: ${s.errors.slice(0, 3).join(" / ")}\n`;
    if (opt.check) {
      const [b, h] = summary[prof.name];
      if (!h.n) bad.push(`${prof.name}: 今の版を測れなかった`);
      // 前の版だけ時間切れなら、対局中の数字（AIを待つ間は画面が暇なので少なく出る）は比べない。今の版の方が速いのは明らか
      const baseOut = results[prof.name][0].some((r) => r.timedOut) && !results[prof.name][1].some((r) => r.timedOut);
      if (baseOut) out += `\n${prof.name}: 前の版は時間切れだったので、対局中の数字は比べない\n`;
      for (const [k, label] of KEYS) {
        const L = LIMITS[k];
        if (!L || b[k] == null || h[k] == null) continue;
        if (baseOut && k.startsWith("game.")) continue;
        // 「固まった ms」は同じ版でも回ごとに 0 と数百 ms に分かれる（長い処理が 50ms の線をまたぐかどうか。2026-12-09 の main は
        // 0・131・310ms）。中央値どうしでは、たまたま前の版が小さい回に寄ると止まるので、前の版の一番大きい回を基準にする
        const base = L.spread ? Math.max(...results[prof.name][0].map((r) => get(r, k)).filter((v) => v != null)) : b[k];
        const lim = (Number.isFinite(base) ? base : b[k]) * (1 + L.rel) + L.abs;
        if (h[k] > lim) bad.push(`${prof.name}: ${label} ${b[k].toFixed(1)} → ${h[k].toFixed(1)}（上限 ${lim.toFixed(1)}）`);
      }
      if (h.errors.length && !b.errors.length) bad.push(`${prof.name}: 前の版に無いエラー: ${h.errors[0]}`);
      if (results[prof.name][1].some((r) => r.timedOut) && !results[prof.name][0].some((r) => r.timedOut)) bad.push(`${prof.name}: 今の版だけ時間切れ`);
    }
  }
  console.log(out);
  if (opt.json) fs.writeFileSync(opt.json, JSON.stringify({ opt, summary, results }, null, 1));
  if (opt.check) {
    if (bad.length) {
      console.log("\n✗ 前の版より重くなっています:\n" + bad.map((s) => "  - " + s).join("\n"));
      console.log("\n意図した変更なら、理由を docs/PERF.md の「重くしてよいと決めたこと」に書き、PR に perf-ok ラベルを付ける。");
      process.exit(1);
    }
    console.log("\n✓ 前の版より重くなっていません");
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(2);
});
