// 公開ページ（docs/*.html）の UI 点検。スマホ幅とPC幅で開き、機械で分かる問題を探す。
//
//   node scripts/ui_check.mjs                 # 点検だけ（問題があれば終了コード 1）
//   node scripts/ui_check.mjs --shots DIR     # 各ページ・各幅のスクリーンショットも DIR に保存
//   node scripts/ui_check.mjs play.html       # 指定したページだけ
//
// Playwright（npm の playwright）と Chromium が要る。クラウドセッションには入っている。
// CI は .github/workflows/ui-check.yml。目で見る点検の手順は .claude/skills/ui-check/SKILL.md。
//
// 見ること（基準）:
//   - コンソールのエラー・読み込み失敗がない
//   - 横方向にはみ出さない（ページ全体が横にスクロールしない）
//   - ボタン・入力欄・ナビのリンクは 24×24px 以上（WCAG 2.2 達成基準 2.5.8）。
//     スマホ幅では高さ 44px 未満を ✗ にする（Apple HIG の目安。全ページ）
//   - ボタン・入力欄・画像に名前（文字・aria-label・alt・label）がある
//   - 本文の文字が 12px 未満でない、viewport の指定がある（12px 未満は ✗）
//   - 対戦ページは「新しい対局」から1手置くところまで動かす
//   - みんなの対局は、棋譜が5000局あっても一覧を分けて並べ、番号で開いた局を再生できる（スマホでも ◀ ▶ が1画面に見える）
//   - ほかの言語のページ（docs/en/・docs/de/ …、play.html のあるフォルダ）も点検する。その言語のブラウザ（en-US・de-DE …）で開く。
//     対局の途中・終局・棋譜5000局の重い点検は日本語・英語だけ（言語によらない作りなので）
//   - 言語の自動切り替え: en-US のブラウザでトップを開くと英語版へ、ja-JP で英語版を開くと日本語版へ、
//     de-DE ならドイツ語版へ、対応していない言語（sw-KE）なら英語版へ移る。言語メニューで選んだ言語を覚える

import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DOCS = path.join(ROOT, "docs");

function loadPlaywright() {
  const require = createRequire(import.meta.url);
  const tries = [
    "playwright",
    path.join(process.env.npm_config_prefix || "/opt/node22", "lib/node_modules/playwright"),
  ];
  try {
    const g = require("child_process").execSync("npm root -g", { encoding: "utf8" }).trim();
    tries.push(path.join(g, "playwright"));
  } catch {}
  for (const t of tries) {
    try {
      return require(t);
    } catch {}
  }
  console.error("playwright が見つかりません（npm i -g playwright）");
  process.exit(2);
}

let VIEWPORTS = [
  { name: "mobile", width: 390, height: 844, isMobile: true, hasTouch: true },
  { name: "pc", width: 1280, height: 800, isMobile: false, hasTouch: false },
];

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".wasm": "application/wasm",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".css": "text/css",
};

// 言語のフォルダ（docs/en/・docs/de/ …）。対戦ページのあるフォルダを言語のフォルダとみなす
const LANG_DIRS = fs
  .readdirSync(DOCS, { withFileTypes: true })
  .filter((e) => e.isDirectory() && fs.existsSync(path.join(DOCS, e.name, "play.html")))
  .map((e) => e.name)
  .sort();
const LOCALES = {
  en: "en-US", pt: "pt-BR", "zh-hans": "zh-CN", "zh-hant": "zh-TW", ko: "ko-KR", cs: "cs-CZ", el: "el-GR",
  nb: "nb-NO", da: "da-DK", sv: "sv-SE", uk: "uk-UA", et: "et-EE", ca: "ca-ES", sl: "sl-SI", sr: "sr-RS",
  hi: "hi-IN", bn: "bn-BD", fa: "fa-IR", ur: "ur-PK", vi: "vi-VN", ms: "ms-MY", ar: "ar-EG",
};
const langDir = (file) => LANG_DIRS.find((d) => file.startsWith(d + "/")) || "";
// そのページの言語のブラウザ設定
const localeOf = (file) => {
  const d = langDir(file);
  return !d ? "ja-JP" : LOCALES[d] || `${d}-${d.toUpperCase()}`;
};
const isHeavy = (file) => ["", "en"].includes(langDir(file));

// 点検するページ（下のフォルダも見る）。古い URL の転送ページ（meta refresh）と、X のカード用の転送ページ share/（exerciseEndGame で確かめる）は除く
function listPages(prefix) {
  const out = [];
  const walk = (rel) => {
    for (const e of fs.readdirSync(path.join(DOCS, prefix, rel), { withFileTypes: true })) {
      const r = rel + e.name;
      if (e.isDirectory()) {
        if (!LANG_DIRS.includes(r) && r !== "human_games" && r !== "results" && r !== "share" && r !== "diag") walk(r + "/");
      } else if (e.name.endsWith(".html")) {
        const text = fs.readFileSync(path.join(DOCS, prefix, r), "utf8");
        if (!text.includes('http-equiv="refresh"')) out.push(prefix + r);
      }
    }
  };
  walk("");
  return out.sort();
}

function serve() {
  const server = http.createServer((req, res) => {
    const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
    const f = path.join(DOCS, p.endsWith("/") ? p + "index.html" : p);
    if (!f.startsWith(DOCS) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(f)] || "application/octet-stream" });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

// ページ内で実行する点検。結果は { errors: [], warns: [] }
function inspect(isMobile) {
  const errors = [];
  const warns = [];
  const vw = document.documentElement.clientWidth;
  const desc = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += "#" + el.id;
    else if (el.className && typeof el.className === "string")
      s += "." + el.className.trim().split(/\s+/).join(".");
    const t = (el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 20);
    return t ? `${s}「${t}」` : s;
  };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none";
  };

  if (!document.querySelector('meta[name="viewport"]')) errors.push("viewport の指定がない");
  if (!document.title.trim()) errors.push("title が空");

  // 横のはみ出し
  const sw = document.scrollingElement.scrollWidth;
  if (sw > vw + 1) {
    const culprits = [];
    for (const el of document.body.querySelectorAll("*")) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.right > vw + 1 && culprits.length < 5) {
        // 横スクロールできる箱の中身は対象外
        let p = el.parentElement;
        let scrolls = false;
        while (p && p !== document.body) {
          const ox = getComputedStyle(p).overflowX;
          if (ox === "auto" || ox === "scroll" || ox === "hidden") scrolls = true;
          p = p.parentElement;
        }
        if (!scrolls) culprits.push(`${desc(el)} 右端${Math.round(r.right)}px`);
      }
    }
    errors.push(`横にはみ出す（ページ幅${sw}px > 画面${vw}px）: ${culprits.join(" / ")}`);
  }

  // 横スクロールの箱（表など）。中身が切れて見えるので、スマホでは避けたい
  const scrollers = [];
  for (const el of document.body.querySelectorAll("*")) {
    if (!visible(el)) continue;
    const ox = getComputedStyle(el).overflowX;
    if ((ox === "auto" || ox === "scroll") && el.scrollWidth > el.clientWidth + 1)
      scrollers.push(`${desc(el)} 中身${el.scrollWidth}px/幅${el.clientWidth}px`);
  }
  if (scrollers.length) warns.push(`横スクロールしないと見えない箱: ${scrollers.slice(0, 4).join(" / ")}`);

  // 押せるもの: 大きさと名前
  const controls = document.querySelectorAll(
    "button, input:not([type=hidden]), select, textarea, nav a, a.btn, [role=button], summary",
  );
  const small = [];
  const smallWarn = [];
  for (const el of controls) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    // チェックボックスは label ごと押せるので label の大きさで見る
    let box = r;
    const lab = el.closest("label") || (el.id && document.querySelector(`label[for="${el.id}"]`));
    if ((el.type === "checkbox" || el.type === "radio") && lab) box = lab.getBoundingClientRect();
    if (box.width < 24 - 0.5 || box.height < 24 - 0.5)
      small.push(`${desc(el)} ${Math.round(box.width)}×${Math.round(box.height)}`);
    else if (isMobile && box.height < 44 - 0.5)
      smallWarn.push(`${desc(el)} 高さ${Math.round(box.height)}`);
    const name =
      el.getAttribute("aria-label") ||
      el.getAttribute("title") ||
      (el.labels && [...el.labels].map((l) => l.textContent).join("")) ||
      el.textContent ||
      el.value ||
      el.getAttribute("placeholder");
    if (!name || !String(name).trim()) errors.push(`名前のない操作部品: ${desc(el)}`);
  }
  if (small.length) errors.push(`押す場所が 24px 未満: ${small.slice(0, 8).join(" / ")}`);
  if (smallWarn.length)
    warns.push(`スマホで高さ 44px 未満が ${smallWarn.length} 個（例: ${smallWarn.slice(0, 4).join(" / ")}）`);

  for (const img of document.querySelectorAll("img")) {
    if (!img.hasAttribute("alt")) errors.push(`alt のない画像: ${img.src.slice(-40)}`);
  }

  // 小さすぎる文字（本文の文字を持つ要素だけ）
  const tiny = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode;
    if (!n.textContent.trim()) continue;
    const el = n.parentElement;
    if (!el || !visible(el) || el.closest("svg, kbd")) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize);
    if (fs < 12) tiny.add(`${desc(el)} ${fs}px`);
  }
  if (tiny.size) warns.push(`12px 未満の文字が ${tiny.size} か所（例: ${[...tiny].slice(0, 3).join(" / ")}）`);

  return { errors, warns };
}

// 対戦ページ: 新しい対局を始め、置ける場所に1枚置いて確定するまで
async function exercisePlay(page, shotDir, vpName, moveProblems = []) {
  // 開いた直後に「新しい対局」の窓が出る。出ていなければボタンで開く
  let dlg = page.locator("dialog[open]");
  if (!(await dlg.count())) {
    await page.click("#btnNew");
    dlg = page.locator("dialog[open]");
  }
  // 山札1の初手は3マスに置けるので、仮置きしていない候補の表示も確かめられる。
  await dlg.locator("#fSeed").evaluate(el => { el.value = "1"; });
  await dlg.locator("button.primary").click();
  // 先手なので自分の番から始まる
  await page.waitForTimeout(1000);
  await page.waitForFunction(() => typeof G !== "undefined" && G && G.placements && G.placements.length, null, {
    timeout: 15000,
  });
  // 置ける場所の真ん中を押す（盤面の座標はページの関数で求める）
  const pt = await page.evaluate(() => {
    const p = G.placements[0];
    const r = document.getElementById("board").getBoundingClientRect();
    return { x: r.left + cellLeft(p.x) + view.s / 2, y: r.top + cellTop(p.y) + view.s / 2 };
  });
  const boardH = () => page.evaluate(() => Math.round(document.getElementById("board").getBoundingClientRect().height));
  const otherColor = () => page.evaluate(() => {
    const [, { x, y }] = placeCells();
    const px = Math.floor((cellLeft(x) + view.s / 2) * devicePixelRatio);
    const py = Math.floor((cellTop(y) + view.s / 2) * devicePixelRatio);
    return ctx.getImageData(px, py, 1, 1).data.join(",");
  });
  const highlight = await otherColor();
  const h0 = await boardH();
  if (vpName === "mobile") await page.touchscreen.tap(pt.x, pt.y);
  else await page.mouse.click(pt.x, pt.y);
  await page.waitForTimeout(300);
  // 仮置きしても盤の高さが変わらないこと（変わると、押そうとしたタイルや円が指の下から動く）
  const h1 = await boardH();
  if (Math.abs(h1 - h0) > 2) moveProblems.push(`仮置きすると盤の高さが ${h0}px → ${h1}px に変わる`);
  if (await otherColor() !== highlight) moveProblems.push("仮置きすると他の候補マスの色が消える");
  // 仮置きすると、上の帯に「配置を確定」が出る（BGA と同じ。盤の上には ⟳・✕・✓ などの操作の印を重ねない。2026-12 satou「BGA に無い印で違和感」）
  if (!(await page.locator("#turnBar #tileBar:not([hidden]) #tbOk").count())) return false;
  const marks = await page.evaluate(() => [...document.querySelectorAll("#stage button")].filter(b => b.offsetParent && !b.closest("#turnBar, #viewBtns, #pieceDock")).map(b => b.id || b.textContent));
  if (marks.length) moveProblems.push(`仮置き中に盤の上へ操作のボタンが重なっている: ${marks.join(", ")}`);
  if (shotDir) await page.screenshot({ path: path.join(shotDir, `play_pending_${vpName}.png`) });
  // タイルを押すと向きが変わり、仮置きは消えない（BGA と同じ「タイルを押して回す」）
  // 盤が動いている途中（仮置きで盤を寄せる動き）に場所を測ると、押す場所がずれる（Firefox は動きが遅い。2026-12-08 ui-pc-firefox）
  await page.waitForFunction(() => !viewAnim, null, { timeout: 3000 }).catch(() => {});
  await page.evaluate(() => {
    window.__evs = [];
    for (const t of ["pointerdown", "pointerup", "click"]) window.addEventListener(t, (e) => window.__evs.push(`${t}:${e.pointerType || ""}:${e.target && (e.target.id || e.target.tagName)}:${e.button}`), true);
  });
  const rot = await page.evaluate(() => {
    const p = pending, n = cellPlacements(p.x, p.y).length, r = document.getElementById("board").getBoundingClientRect();
    return { n, v: p.v, x: r.left + cellLeft(p.x) + view.s / 2, y: r.top + cellTop(p.y) + view.s / 2 };
  });
  if (rot.n > 1) {
    // スマホ幅は指で押す（1回目の仮置きと同じ）。Playwright の Firefox はタッチありの窓でマウスのクリックに
    // pointerdown・pointerup を出さず click だけを出す（2026-12-08 ui-pc-firefox で確認。本物の Firefox の動きではない）
    if (vpName === "mobile") await page.touchscreen.tap(rot.x, rot.y);
    else await page.mouse.click(rot.x, rot.y);
    await page.waitForTimeout(300);
    const after = await page.evaluate(() => (pending ? pending.v : null));
    if (after === null || after === rot.v) {
      // 原因を探す手がかり（押している指の数・2本指の途中か・ドラッグの途中か・押せない時間か）
      const st = await page.evaluate(({ x, y }) => {
        const r = document.getElementById("board").getBoundingClientRect();
        return { touches: touches.size, pinch: !!pinch, drag: !!drag, stage: pending && pending.stage, anim: !!viewAnim, at: [pending && pending.x, pending && pending.y], hit: cellAt(x - r.left, y - r.top), top: document.elementFromPoint(x, y)?.id, evs: window.__evs };
      }, rot);
      moveProblems.push(`仮置きのタイルを押しても向きが変わらない ${JSON.stringify(st)}`);
    }
  }
  // 「配置を確定」はタイルだけを確定し、ミープルの段（戻る・置かない、円を押すと置いて手番が終わる）に進む（BGA と同じ2段階）
  await page.click("#tbOk");
  await page.waitForTimeout(300);
  const stage = await page.evaluate(() => (pending ? pending.stage : null));
  if (stage === "meeple") {
    if (await otherColor() === highlight) moveProblems.push("ミープルの段でもタイルの候補マスの色が残っている");
    const bar = await page.evaluate(() => ({ back: !!$("tbCancel").offsetParent, ok: $("tbOk").textContent, dock: $("pieceDock").childElementCount }));
    if (!bar.back) moveProblems.push("ミープルの段で「戻る」（タイルの置き方に戻る）が出ない");
    if (!bar.dock) moveProblems.push("ミープルの段で、置く場所のボタン（都市・道…・置かない）が出ない");
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `play_meeple_${vpName}.png`) });
    // 置かない（ミープルの段に入って 0.35 秒は二度押し対策で受け付けないので待つ）
    await page.waitForTimeout(400);
    await page.click("#tbOk");
    if (await page.evaluate(() => !!(pending && pending.stage === "meeple"))) moveProblems.push("ミープルの段で「置かない」を押しても手番が終わらない");
  }
  // AI の返し手を待つ（自分の番に戻り、置ける場所が出るまで）
  await page.waitForFunction(() => G && G.board.length >= 3 && myTurn(), null, { timeout: 30000 });
  await page.waitForTimeout(300);
  // 対局中の「新しい対局」は「確定」と違う色にし、押したら対局が消えることを知らせてキャンセルを選んでおく
  // （2026-11 利用者の声「新しい対局と確定が同じ色で押し間違えそう」の再発防止）
  const look = await page.evaluate(() => {
    const bg = (id) => getComputedStyle(document.getElementById(id)).backgroundColor;
    return { same: bg("btnNew") === bg("btnOk") };
  });
  if (look.same) moveProblems.push("対局中の「新しい対局」が「確定」と同じ色");
  // 引いたタイルが誰のものか分かる（2026-12 satou「右上のタイルが自分のか相手のか分からない」）:
  // 自分の番は自分の色の枠と「あなたのタイル」、AIが考えている間は AI の色と「AIのタイル」
  const who = await page.evaluate(() => {
    const ts = $("tileSec"), me = ts.dataset.who, t1 = $("tileWho").textContent;
    const p = G.placements[0]; inflight = {x: p.x, y: p.y, v: p.v, t: G.current, piece: null}; refresh(); const ai = ts.dataset.who, t2 = $("tileWho").textContent; inflight = null; refresh();
    return { me, ai, same: t1 === t2 };
  });
  if (who.me !== "me" || who.ai !== "ai" || who.same) moveProblems.push(`引いたタイルが自分のものか AI のものか見分けられない（自分の番 ${who.me}、AIの番 ${who.ai}）`);
  await page.click("#btnNew");
  const warn = await page.evaluate(() => ({
    warn: !document.getElementById("newWarn").hidden,
    cancel: document.activeElement && document.activeElement.id === "btnCancel",
  }));
  if (!warn.warn) moveProblems.push("対局中に「新しい対局」を押しても、対局が消える注意が出ない");
  if (!warn.cancel) moveProblems.push("対局中に「新しい対局」を押したとき、キャンセルが選ばれていない");
  if (shotDir) await page.screenshot({ path: path.join(shotDir, `play_newdlg_${vpName}.png`) });
  // hidden を付けた部品が見えていない（CSS の display で hidden が効かず、出ないはずの選択肢が出た、2026-12）
  const shown = await page.evaluate(() => [...document.querySelectorAll("[hidden]")].filter(e => e.getClientRects().length).map(e => e.id || e.className || e.tagName));
  if (shown.length) moveProblems.push(`hidden の部品が見えている: ${shown.slice(0, 5).join(", ")}`);
  await page.click("#btnCancel");
  if (await page.evaluate(() => !(G && !G.over && G.board.length >= 3))) moveProblems.push("「新しい対局」をキャンセルしたら対局が消えた");
  // AIの考え中の印と、得点の浮き上がり（+4 など）が重ならない（2026-11 の点検で「考え中+4」と重なって読めなかった）
  const lap = await page.evaluate(() => {
    const box = $("boxAi"), el = document.createElement("span");
    box.classList.add("thinking"); el.className = "pop"; el.textContent = "+12"; el.style.animation = "none"; box.querySelector(".corner").prepend(el);
    const a = $("thinkAi").getBoundingClientRect(), b = el.getBoundingClientRect();
    el.remove(); box.classList.remove("thinking");
    return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  });
  if (lap) moveProblems.push("AIの得点欄で「考え中」と得点の浮き上がり（+点）が重なる");
  // サイト内リンクは得点・引いたタイルより下（2026-11 の点検: PCでリンクが欄の上に並び、得点が下がって見えた）
  const homeFirst = await page.evaluate(() => {
    const h = document.getElementById("home");
    return !!h && h.offsetParent !== null && h.getBoundingClientRect().top < $("scoreSec").getBoundingClientRect().top;
  });
  if (homeFirst) moveProblems.push("サイト内リンクが得点の欄より上にある（得点・引いたタイルを先に見せる）");
  return true;
}

// 対戦ページの対局の途中（盤が広がって画面に入りきらない頃）を、小さいスマホ（iPhone SE 320×568）で確かめる。
// 2026-11 の点検で見つかった問題の再発防止:
//   - 置ける緑のマスが右下のボタン（陣地・全体を表示）の下に隠れて押せない
//   - 画面の外にある置ける場所が分からない（緑の矢印が出ない・矢印がボタンの下で押せない）
//   - 案内文の行数が変わるたびに盤が上下に動く（押そうとしたマスが指の下からずれる）／案内文が切れる
//   - 読み込み直す（スマホでアプリを切り替えるとよく起きる）と、途中の対局が消える
const MID_TURNS = 24;
// シャラクソンヌ（WebGPU の網。PC）・シャラクソンヌLite（WASM の網。スマホでも）を動かせない端末でも対局が止まらない
// （2026-12-07 iPhone 16 で「エラーが多く動かない」）。Worker の中で失敗させる（iOS の Safari で起きたことの再現）。
// AIの手は小江戸くんで出て、エラーの窓（alert）は出ず、棋譜の欄に替えたことの1行が出る。
// あわせて端末の区分を確かめる: スマホでは WebGPU があっても「最強」を選べず「とても強い」（Lite）を選べる。計算中に落ちた端末ではその網を選べない
async function exerciseDeepFallback(browser, base, file) {
  const problems = [];
  const fakeGpu = () => Object.defineProperty(navigator, "gpu", { configurable: true, value: { requestAdapter: async () => ({}) } });
  // スマホは UA で見分ける（docs/PLAY_DEEP.md「端末の区分」）ので、スマホの UA を名乗らせる
  // どの端末でも「シャラクソンヌ → Lite → 小江戸くん」の順（2026-12-09 satou）。PC はシャラクソンヌ、スマホは WebGPU の無い Android で Lite を確かめ、
  // WebGPU のある iPhone ではシャラクソンヌも Lite も選べることを下で別に確かめる
  const UA = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36";
  const IPHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1";
  const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1, userAgent: UA, nets: true }, PC = { viewport: { width: 1280, height: 800 }, nets: true };
  const usable = (page, level) => page.evaluate((lv) => { const o = $("fLevel").querySelector(`option[value="${lv}"]`); return !o ? null : !o.disabled; }, level);
  {
    const ctx = await browser.newContext({ ...PHONE, userAgent: IPHONE_UA, locale: localeOf(file) });
    await ctx.addInitScript(fakeGpu);
    const page = await ctx.newPage();
    await page.goto(base + file, { waitUntil: "load" });
    await page.waitForSelector("#dlg[open]");
    for (const [lv, nm] of [["deep", "シャラクソンヌ"], ["lite", "シャラクソンヌLite"]]) {
      if ((await usable(page, lv)) === false) problems.push(`WebGPU のある iPhone で${nm}を選べない（iPhone でもできる限りシャラクソンヌ、だめなら Lite）`);
    }
    await ctx.close();
  }
  for (const [level, name, device] of [["deep", "シャラクソンヌ", PC], ["lite", "シャラクソンヌLite", PHONE]]) {
    const ctx = await browser.newContext({ ...device, locale: localeOf(file) });
    if (device === PC) await ctx.addInitScript(fakeGpu);  // スマホは WebGPU の無い端末（Lite が一番上）
    await ctx.route(/\/deep\/deep_worker\.js$/, (r) =>
      r.fulfill({ contentType: "text/javascript", body: 'self.onmessage = (e) => self.postMessage({ id: e.data.id, error: "it does not run in the worker" });' }));
    const page = await ctx.newPage();
    page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
    page.on("dialog", (d) => { problems.push(`エラーの窓が出た: ${d.message().slice(0, 120)}`); d.dismiss().catch(() => {}); });
    await page.goto(base + file, { waitUntil: "load" });
    await page.waitForSelector("#dlg[open]");
    const can = await usable(page, level);
    if (can === null) { await ctx.close(); continue; }  // その強さの無い版
    if (device === PHONE && (await usable(page, "deep")) !== false) problems.push("WebGPU の無いスマホで「最強」（シャラクソンヌ）を選べてしまう");
    if (!can) { problems.push(`${device === PHONE ? "スマホ" : "PC"}で${name}を選べない`); await ctx.close(); continue; }
    await page.evaluate((lv) => { $("fSeed").value = "3"; $("fSeat").value = "1"; $("fLevel").value = lv; $("fCoach").checked = true; }, level);
    await page.locator("#dlg button.primary").click();
    for (let t = 0; t < 2; t++) {
      try {
        await page.waitForFunction(() => G && G.board && (G.over || myTurn()), null, { timeout: 60000 });
      } catch {
        problems.push(`${name}が動かないとき、AIの${t + 1}手目が出ず対局が止まる`);
        break;
      }
      await page.evaluate(() => { const p = G.placements[0]; sendMove(p.x, p.y, p.v, null); });
    }
    const log = await page.evaluate(() => document.body.innerText);
    if (!/小江戸くんが指します|Koedo-kun plays from here/.test(log)) problems.push(`${name}から小江戸くんに替えたことが棋譜の欄に出ない`);
    // シャラクソンヌが動かなければ、まず Lite に替える（この点検では Lite も動かないので、その後で小江戸くん）
    if (level === "deep" && !/シャラクソンヌLite が指します|Sharakussonne Lite plays from here/.test(log)) problems.push("シャラクソンヌから Lite に替えたことが棋譜の欄に出ない（シャラクソンヌ → Lite → 小江戸くん の順）");
    await ctx.close();
    // 前回その網の計算中にページが落ちた端末（cc_<網>_busy が残っている）では、その強さを選べない
    const c = await browser.newContext({ ...device, locale: localeOf(file) });
    await c.addInitScript(fakeGpu);
    await c.addInitScript((key) => { if (!sessionStorage.getItem("x")) { sessionStorage.setItem("x", "1"); localStorage.setItem(key, "1"); } }, `cc_${level}_busy`);
    const p = await c.newPage();
    await p.goto(base + file, { waitUntil: "load" });
    await p.waitForSelector("#dlg[open]");
    if (await usable(p, level)) problems.push(`前回計算中に落ちた端末で${name}を選べてしまう（メモリが足りずブラウザが落ちる）`);
    await c.close();
  }
  return problems;
}

async function exerciseMidGame(browser, base, file) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: { width: 320, height: 568 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1,
    locale: localeOf(file),
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  await page.goto(base + file, { waitUntil: "load" });
  await page.waitForSelector("#dlg[open]");
  await page.evaluate(() => {
    $("fSeed").value = "1";
    $("fLevel").value = "greedy";
    $("fCoach").checked = false;
  });
  await page.locator("#dlg button.primary").click();
  const myTurnNow = () => page.waitForFunction(() => G && G.board && (G.over || myTurn()), null, { timeout: 30000 });
  const tops = new Set();
  let covered = 0, noArrow = 0, badArrow = 0, clipped = 0;
  for (let t = 1; t <= MID_TURNS; t++) {
    await myTurnNow();
    await page.waitForTimeout(400); // 盤を寄せる動き（260ms）が終わるまで
    const r = await page.evaluate(() => {
      const c = cv.getBoundingClientRect(), s = view.s, a = safeArea();
      let cov = 0, off = 0;
      for (const p of placeCells()) {
        const x = cellLeft(p.x) + s / 2, y = cellTop(p.y) + s / 2;
        const L = x - s / 2, T = y - s / 2;
        if (L + s <= 0 || L >= a.w || T + s <= a.top || T >= a.bottom) { off++; continue; } // まったく見えない（矢印で示す）
        if (x < 0 || x > a.w || y < a.top || y > a.bottom) continue; // 端だけ見えている（見えている所を押せる）
        if (document.elementFromPoint(c.left + x, c.top + y) !== cv) cov++;
      }
      const marks = typeof offMarks === "undefined" ? [] : offMarks;
      const badMarks = marks.filter((m) => document.elementFromPoint(c.left + m.px, c.top + m.py) !== cv).length;
      const h = $("hint");
      return { cov, off, marks: marks.length, badMarks, top: Math.round(c.top), clip: h.scrollHeight > h.clientHeight + 1 };
    });
    covered += r.cov;
    if (r.off && !r.marks) noArrow++;
    badArrow += r.badMarks;
    if (r.clip) clipped++;
    tops.add(r.top);
    // 置いた直後（AIの考え中）も盤の上端が変わらないこと
    tops.add(await page.evaluate(() => { const p = G.placements[0]; sendMove(p.x, p.y, p.v, null); return Math.round(cv.getBoundingClientRect().top); }));
  }
  await myTurnNow();
  if (covered) problems.push(`置ける緑のマスが盤の上のボタンの下に隠れて押せない（${covered} マス）`);
  if (noArrow) problems.push(`置ける場所が画面の外にあるのに緑の矢印が出ない（${noArrow} 手）`);
  if (badArrow) problems.push(`緑の矢印がボタンの下に隠れて押せない（${badArrow} 個）`);
  if (clipped) problems.push(`案内文が2行に収まらず切れる（${clipped} 手）`);
  if (tops.size > 1) problems.push(`手番ごとに盤の上端が動く（${[...tops].join(", ")}px）`);
  // 「枚数」（空きマスに入るタイルの残り枚数）: 残りタイルのタブのチェックで出せ、盤に接する空きマスすべてに数が付く
  await page.evaluate(() => showTab("remain"));
  const holesLbl = page.locator("#holesLbl");
  if (!(await holesLbl.isVisible())) problems.push("残りタイルのタブに「枚数」のチェックが出ない");
  else {
    await holesLbl.click();
    const h = await page.evaluate(() => {
      const list = showHoles ? holes() : [];
      const filled = new Set(G.board.map((b) => keyOf(b.x, b.y))), open = new Set();
      for (const b of G.board) for (const [dx, dy] of DIRS) if (!filled.has(keyOf(b.x + dx, b.y + dy))) open.add(keyOf(b.x + dx, b.y + dy));
      return { on: showHoles, pressed: $("btnHoles").getAttribute("aria-pressed"), n: list.length, open: open.size,
               wrong: list.filter((c) => c.n !== fitsAt(c.x, c.y).n || c.n < 0).length };
    });
    if (!h.on || h.pressed !== "true") problems.push("「枚数」のチェックを入れても盤に枚数が出ない");
    else if (h.n !== h.open || h.wrong) problems.push(`「枚数」が空きマス ${h.open} 個のうち ${h.n} 個にしか出ないか、数が合わない（${h.wrong} 個）`);
    await holesLbl.click();
  }
  await page.evaluate(() => showTab("log"));
  // 読み込み直しても途中の対局が続けられる（待ったも使える）
  const before = await page.evaluate(() => G.board.length);
  await page.reload({ waitUntil: "load" });
  try {
    await page.waitForFunction(() => G && G.board && myTurn(), null, { timeout: 30000 });
    const after = await page.evaluate(() => ({ n: G.board.length, undo: G.can_undo }));
    if (after.n !== before || !after.undo) problems.push(`読み込み直すと途中の対局が戻らない（盤 ${before} 枚 → ${after.n} 枚、待った ${after.undo}）`);
  } catch {
    problems.push("読み込み直すと途中の対局が消える");
  }
  await ctx.close();
  return problems;
}

// 投了（2026-12-09 satou「途中で投了でき、投了までの棋譜が残るとよい」）: 2手指してから「投了」→ 確認の窓（「続ける」を
// 選んだ状態で開く）→ 続けると対局はそのまま → もう一度押して「投了する」で終局の窓が開き、結果のシェアは出さず、
// 棋譜が最近の対局に残り、読み込み直しても投了したまま。押せる大きさ（スマホ44px）と確認の窓もここで見る
async function exerciseResign(browser, base, file, isMobile, shotDir = null) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: isMobile ? { width: 390, height: 844 } : { width: 1280, height: 800 }, isMobile, hasTouch: isMobile, deviceScaleFactor: 1,
    locale: localeOf(file),
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  await page.goto(base + file, { waitUntil: "load" });
  await page.waitForSelector("#dlg[open]");
  await page.evaluate(() => { $("fSeed").value = "2"; $("fLevel").value = "greedy"; });
  await page.locator("#dlg button.primary").click();
  const myTurnNow = () => page.waitForFunction(() => G && G.board && !busy && (G.over || myTurn()), null, { timeout: 30000 });
  for (let t = 0; t < 2; t++) {
    await myTurnNow();
    await page.evaluate(() => { const p = G.placements[0]; sendMove(p.x, p.y, p.v, null); });
  }
  await myTurnNow();
  const btn = page.locator("#btnResign");
  if (!(await btn.isVisible())) { problems.push("対局中に「投了」のボタンが見えない"); await ctx.close(); return problems; }
  await btn.scrollIntoViewIfNeeded();
  const box = await btn.boundingBox();
  if (isMobile && box && box.height < 44) problems.push(`「投了」のボタンが低い（${Math.round(box.height)}px、44px 未満）`);
  if (await btn.isDisabled()) problems.push("自分の手番なのに「投了」が押せない");
  await btn.click();
  const dlgOk = await page.evaluate(() => $("resignDlg").open && document.activeElement === $("resignNo"));
  if (!dlgOk) problems.push("「投了」を押しても確認の窓が出ない、または「続ける」が選ばれていない");
  if (shotDir) await page.screenshot({ path: `${shotDir}/${file.replace(/[\/]/g, "_")}_resign_confirm_${isMobile ? "mobile" : "pc"}.png` });
  await page.locator("#resignNo").click();
  if (await page.evaluate(() => G.over || $("resignDlg").open)) problems.push("「続ける」を押したのに対局が終わった、または窓が閉じない");
  await btn.click();
  await page.locator("#resignYes").click();
  try {
    await page.waitForSelector("#endDlg[open]", { timeout: 5000 });
  } catch { problems.push("投了しても終局の窓が開かない"); }
  const r = await page.evaluate(() => ({
    over: G.over, resigned: G.resigned, human: G.human_seat, share: $("endShare").hidden, btn: $("btnResign").hidden,
    recent: recentGames().length ? recentGames()[0].rec.resigned : undefined, moves: G.record && G.record.moves.length,
  }));
  if (!r.over || r.resigned !== r.human) problems.push(`投了しても投了の終局にならない（over ${r.over}, resigned ${r.resigned}）`);
  if (!r.share) problems.push("投了した対局で結果のシェアが出ている");
  if (!r.btn) problems.push("終局後も「投了」のボタンが出ている");
  if (r.recent !== r.human) problems.push("投了した棋譜が最近の対局（棋譜を再生）に残らない");
  if (r.moves !== 4) problems.push(`投了した棋譜の手数が違う（${r.moves} 手、4手のはず）`);
  if (shotDir) await page.screenshot({ path: `${shotDir}/${file.replace(/[\/]/g, "_")}_resign_end_${isMobile ? "mobile" : "pc"}.png` });
  await page.reload({ waitUntil: "load" });
  try {
    await page.waitForFunction(() => G && G.board && G.over, null, { timeout: 30000 });
  } catch { problems.push("読み込み直すと投了した対局が終局のままにならない"); }
  await ctx.close();
  return problems;
}

// 終局の「振り返り」（初心者モードの採点から、損の大きかった手を並べる）を、スマホ幅で終局まで指して確かめる。
// 2026-11 の点検で見つかった問題の再発防止:
//   - 終局後に学びが残らない（振り返りの欄・損の大きかった手のボタン・学習ページへの案内が無い）
//   - 結果の欄（ページの下の方）から再生を始めても画面が下のままで、盤が見えない
//   - 1手目の盤の欄が空白ばかり（タイルが小さい。MAX_TOUCH_TILE）
//   - 終局後も「山札に残るタイル」が全部 ×0 のまま場所を取る
// 欄の並べ替え（「見た目」→「並べ替える」、2026-12 satou）: 帯をドラッグしてかたまりの順番が変わるか・↑↓ でも動くか・
// 読み込み直しても順番が残るか・「元の並びに戻す」で戻るか・スマホで得点と引いたタイルが盤のすぐ下のままか
async function exercisePanelOrder(browser, base, file, isMobile, shotDir = null) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: isMobile ? { width: 390, height: 844 } : { width: 1280, height: 800 }, isMobile, hasTouch: isMobile, deviceScaleFactor: 1,
    locale: localeOf(file),
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  await page.goto(base + file, { waitUntil: "load" });
  await page.waitForSelector("#dlg[open]");
  await page.evaluate(() => { $("fSeed").value = "2"; $("fLevel").value = "greedy"; });
  await page.locator("#dlg button.primary").click();
  await page.waitForFunction(() => G && G.board && !busy, null, { timeout: 30000 });
  // 並び = 帯（.mvBar）の DOM 上の順番
  const order = () => page.evaluate(() => [...document.querySelectorAll("aside .mvBar")].map((b) => b.dataset.blk).join());
  const def = await order();
  if (await page.locator(".mvBar").first().isVisible()) problems.push("並べ替えを始める前から帯（⠿）が見えている");
  await page.locator("#btnLook").click();
  await page.locator("#arrStart").click();
  if (!(await page.locator("#arrHead").isVisible())) { problems.push("「並べ替える」を押しても並べ替えの案内が出ない"); await ctx.close(); return problems; }
  // 「棋譜・残りタイル・ルール」（info）の帯を、すぐ上の動かせる帯の上までドラッグする（指でもマウスでも同じ pointer の操作）。
  // 2つとも画面の中に見えている帯にする（Firefox は画面の外の座標へのマウス操作を届けないので、離れた帯だと落ちた）
  const movable = await page.evaluate(() => [...document.querySelectorAll("aside .mvBar")].filter((b) => b.getClientRects().length).map((b) => b.dataset.blk));
  const target = movable[movable.indexOf("info") - 1];
  const src = page.locator('.mvBar[data-blk="info"] b');
  await page.evaluate((t) => document.querySelector(`.mvBar[data-blk="${t}"]`).scrollIntoView({ block: "center" }), target);
  const to = await page.locator(`.mvBar[data-blk="${target}"]`).boundingBox();
  const fb = await src.boundingBox();
  const from = fb;
  const vh = page.viewportSize().height;
  if (!fb || !to || fb.y + fb.height > vh || to.y < 2) problems.push(`ドラッグを試す帯が画面に収まらない（${target} y=${to && Math.round(to.y)}, info y=${fb && Math.round(fb.y)}）`);
  const x0 = fb.x + 10, y0 = fb.y + fb.height / 2, y1 = to.y + 2;
  if (isMobile) {
    // 指のドラッグ。Playwright の Firefox はタッチありの窓でマウス操作に pointer の出来事を出さないので（exercisePlay の注）、
    // 指の pointer の出来事（pointerType "touch"）をページの中で順に出す
    await page.evaluate(({ x0, y0, y1 }) => {
      const fire = (type, y) => {
        const t = type === "pointerdown" ? document.querySelector('.mvBar[data-blk="info"] b') : document.elementFromPoint(x0, y) || document.body;
        t.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 7, pointerType: "touch", isPrimary: true, clientX: x0, clientY: y, button: type === "pointermove" ? -1 : 0, buttons: type === "pointerup" ? 0 : 1 }));
      };
      fire("pointerdown", y0);
      for (let k = 1; k <= 8; k++) fire("pointermove", y0 + (y1 - y0) * k / 8);
      fire("pointerup", y1);
    }, { x0, y0, y1 });
  } else {
    await page.mouse.move(x0, y0);
    await page.mouse.down();
    for (let k = 1; k <= 8; k++) await page.mouse.move(x0, y0 + (y1 - y0) * k / 8);
    await page.mouse.up();
  }
  const dragged = await order();
  if (dragged.split(",").indexOf("info") >= dragged.split(",").indexOf(target))
    problems.push(`帯をドラッグしても順番が変わらない（${def} → ${dragged}、from y=${Math.round(from.y)}）`);
  if (shotDir) await page.screenshot({ path: `${shotDir}/${file.replace(/[\/]/g, "_")}_arrange_${isMobile ? "mobile" : "pc"}.png` });
  // ↑↓ のボタン（ドラッグできない人・キーボード向け）
  const before = await order();
  await page.locator('.mvBar[data-blk="info"] .mvUp').click();
  const after = await order();
  if (before === after) problems.push("帯の ↑ を押しても順番が変わらない");
  for (const b of await page.locator(".mvBar button").all()) {
    if (!(await b.isVisible())) continue;
    const bb = await b.boundingBox();
    if (bb && (bb.width < 24 || bb.height < (isMobile ? 44 : 24))) { problems.push(`帯の ↑↓ のボタンが小さい（${Math.round(bb.width)}×${Math.round(bb.height)}px）`); break; }
  }
  await page.locator("#arrDone").click();
  if (await page.locator(".mvBar").first().isVisible()) problems.push("「完了」を押しても帯が消えない");
  await page.reload({ waitUntil: "load" });
  await page.waitForFunction(() => G && G.board, null, { timeout: 30000 });
  if ((await order()) !== after) problems.push(`読み込み直すと欄の順番が戻ってしまう（${after} → ${await order()}）`);
  if (isMobile) {
    // スマホは得点・引いたタイルが盤のすぐ下（欄の一番上）のまま
    const top = await page.evaluate(() => {
      const vis = [...document.querySelector("aside").children].filter((e) => e.getClientRects().length && e.offsetHeight > 0);
      vis.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
      return vis.slice(0, 2).map((e) => e.id).join();
    });
    if (!top.includes("scoreSec")) problems.push(`スマホで並べ替えると得点が盤のすぐ下から外れた（上から ${top}）`);
  }
  await page.locator("#btnLook").click();
  if (!(await page.locator("#arrReset2").isVisible())) problems.push("並びを変えたのに「見た目」に「元の並びに戻す」が出ない");
  else await page.locator("#arrReset2").click();
  if ((await order()) !== def) problems.push("「元の並びに戻す」で元の順番に戻らない");
  await ctx.close();
  return problems;
}

// 対局の入力（play.html#edit、BGA や盤で遊んだ対局を並べ直す）: スマホで、引いたタイルを一覧から選ぶ → 盤の緑のマスを押して
// 置く → 次の手番の人の番になる、を3手。タイルを選ぶ欄が1画面に見えるか・選ぶ前は置けないか・振り返りから入力に戻れるか
async function exerciseEditGame(browser, base, file, shotDir = null) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1, locale: localeOf(file),
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  page.on("dialog", (d) => { problems.push(`窓が出た: ${d.message().slice(0, 80)}`); d.dismiss(); });
  await page.goto(base + file + "#edit", { waitUntil: "load" });
  // 対局の入力は非公開（EDIT_PUBLIC = false、2026-12-08）。その間は入口が出ていないことだけ確かめる
  if (!(await page.evaluate(() => EDIT_PUBLIC))) {
    await page.waitForTimeout(1500);
    const leak = await page.evaluate(() => ({ btn: !document.getElementById("btnEdit").hidden, open: !!(G && G.edit) }));
    if (leak.btn) problems.push("非公開の「対局を入力」ボタンが出ている");
    if (leak.open) problems.push("非公開なのに play.html#edit で対局の入力が開く");
    await ctx.close();
    return problems;
  }
  try { await page.waitForSelector("#editPick:not([hidden])", { timeout: 15000 }); }
  catch (e) { problems.push("#edit で入力の画面（引いたタイルを選ぶ欄）が開かない"); await ctx.close(); return problems; }
  for (let k = 0; k < 3; k++) {
    const st = await page.evaluate(() => {
      const r = document.getElementById("editPick").getBoundingClientRect();
      return { bottom: r.bottom, vh: innerHeight, placements: G.placements.length, player: G.player };
    });
    if (st.bottom > st.vh) problems.push(`${k + 1}手目: 引いたタイルを選ぶ欄が1画面に入らない（下端 ${Math.round(st.bottom)}px）`);
    if (st.placements) problems.push(`${k + 1}手目: タイルを選ぶ前に置ける場所が出ている`);
    await page.locator("#edTiles button:not([disabled])").first().tap();
    await page.waitForFunction(() => G && G.edit && !G.edit.pick && G.placements.length, null, { timeout: 10000 }).catch(() => problems.push(`${k + 1}手目: タイルを選んでも置ける場所が出ない`));
    const pt = await page.evaluate(() => {
      const p = G.placements[0], r = document.getElementById("board").getBoundingClientRect();
      return { x: r.left + cellLeft(p.x) + view.s / 2, y: r.top + cellTop(p.y) + view.s / 2 };
    });
    await page.touchscreen.tap(pt.x, pt.y);
    await page.waitForTimeout(300);
    await page.click("#tbOk");
    await page.waitForTimeout(450);
    if (await page.evaluate(() => !!(pending && pending.stage === "meeple"))) await page.click("#tbOk");
    await page.waitForFunction((n) => G && G.board.length === n, k + 2, { timeout: 10000 }).catch(() => problems.push(`${k + 1}手目: 置いても盤に入らない`));
    if (await page.evaluate((p0) => G.player === p0, st.player)) problems.push(`${k + 1}手目: 置いたあと手番が替わらない`);
  }
  if (shotDir) await page.screenshot({ path: path.join(shotDir, "play_edit_mobile.png") });
  // 読みの欄の相手側の呼び名: 入力中は先手・後手で、「AI有利」「AIが取りそう」と出さない（12/8 の見落とし）
  const rd = await page.evaluate(() => {
    try { renderRead(); } catch (e) { return { err: String(e).slice(0, 120) }; }
    return { me: sideName(G.human_seat), op: sideName(1 - G.human_seat), dn: $("readDn").textContent, up: $("readUp").textContent };
  });
  if (rd.err) problems.push(`入力中に読みの欄を描けない: ${rd.err}`);
  else if (!rd.up.includes(rd.me) || !rd.dn.includes(rd.op)) problems.push(`入力中の読みのグラフの札が先手・後手になっていない（「${rd.up}」「${rd.dn}」）`);
  await page.click("#edReview");
  await page.waitForSelector("#replayBar:not([hidden])", { timeout: 15000 }).catch(() => problems.push("「振り返る」で再生が開かない"));
  await page.click("#rpClose");
  await page.waitForTimeout(400);
  if (!(await page.evaluate(() => G && G.edit && G.board.length === 4))) problems.push("再生を終えても、入力の続きに戻らない");
  await ctx.close();
  return problems;
}

async function exerciseEndGame(browser, base, file, shotDir = null) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 1,
    locale: localeOf(file),
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  await page.goto(base + file, { waitUntil: "load" });
  await page.waitForSelector("#dlg[open]");
  await page.evaluate(() => { $("fSeed").value = "2"; $("fLevel").value = "greedy"; $("fCoach").checked = true; });
  await page.locator("#dlg button.primary").click();
  for (let k = 0; ; k++) {
    await page.waitForFunction(() => G && G.board && (G.over || myTurn()), null, { timeout: 60000 });
    if (await page.evaluate(() => G.over)) break;
    if (k === 0) {
      await page.waitForTimeout(400);
      const s0 = await page.evaluate(() => Math.round(view.s));
      if (s0 < 96) problems.push(`1手目の盤のタイルが小さく、盤の欄が空白ばかり（${s0}px、96px 以上にしたい）`);
    }
    await page.evaluate((k) => { const ps = G.placements, p = ps[(k * 7) % ps.length]; sendMove(p.x, p.y, p.v, null); }, k);
  }
  await page.waitForTimeout(500);
  if ((await page.locator("#remainSec").isVisible()) || (await page.locator("#tabRemain").isVisible())) problems.push("終局後も「山札に残るタイル」（全部 ×0）が出たまま");
  if (await page.locator("#btnHint").isVisible()) problems.push("終局後も空の「引いたタイル」と押せないヒント・待ったが場所を取る");
  // 終局したら盤の正面に終局の窓（#endDlg）が開き、次の対局の「始める」と棋譜を送るボタン（規約の案内つき）が
  // スクロールせずに見える（2026-12 satou「終局後に右端にいろいろ出すぎ。正面のポップアップで次の対局・見直しを選びたい」
  // 「棋譜を送る仕組みを一番見やすく」）。小さいスマホ（320px）は窓の中のスクロールを許す
  await page.waitForFunction(() => $("endDlg").open, null, { timeout: 5000 }).catch(() => {});
  const endAt = () => page.evaluate(() => {
    const d = $("endDlg");
    if (!d.open) return "closed";
    const inView = (el) => { if (!el || !el.offsetParent) return false; const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth; };
    if (!inView($("btnNext"))) return "next";
    const k = document.querySelector("#recPop #btnFormRec") || document.querySelector("#recPop #btnSendRec");
    if (!k || !k.offsetParent) return "rec";
    if (!document.querySelector('#recPop .alt a[href*="terms"]')) return "terms";
    if (innerHeight >= 700 && !inView(k)) return "recout";
    if (d.scrollWidth > d.clientWidth + 1) {
      // どの部品がはみ出しているかも書く（Safari だけで起きたときに、手元で開けなくても直せるように）
      const dr = d.getBoundingClientRect().right;
      const over = [...d.querySelectorAll("*")].filter((el) => el.getBoundingClientRect().right > dr + 1 && el.getClientRects().length)
        .slice(0, 3).map((el) => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.split(" ")[0] : ""} ${Math.round(el.getBoundingClientRect().width)}px`);
      // 部品の箱は収まっていて文字だけがはみ出すこともあるので、文字も調べる
      const tw = document.createTreeWalker(d, NodeFilter.SHOW_TEXT);
      for (let n; (n = tw.nextNode()) && over.length < 4;) {
        const r = document.createRange(); r.selectNodeContents(n);
        const b = r.getBoundingClientRect();
        if (b.width && b.right > dr + 1) over.push(`文字「${n.textContent.trim().slice(0, 24)}」(${n.parentElement.tagName.toLowerCase()}${n.parentElement.id ? "#" + n.parentElement.id : ""}) ${Math.round(b.width)}px`);
      }
      const kids = [...d.children].map((el) => `${el.id || el.tagName.toLowerCase()}:${el.scrollWidth}/${Math.round(el.getBoundingClientRect().width)}`).join(" ");
      // 中身が自分の幅より広い部品のうち、いちばん内側のもの（どこで広がっているか）
      const wideEls = [...d.querySelectorAll("*")].filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0);
      const inner = wideEls.filter((el) => !wideEls.some((o) => o !== el && el.contains(o))).slice(0, 3)
        .map((el) => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${typeof el.className === "string" && el.className ? "." + el.className.split(" ")[0] : ""}:${el.scrollWidth}/${el.clientWidth} [${[...el.children].map((c) => `${c.tagName.toLowerCase()}${c.id ? "#" + c.id : ""} ${Math.round(c.getBoundingClientRect().width)}`).slice(0, 6).join(", ")}]`);
      return `wide ${d.scrollWidth}/${d.clientWidth} ${over.join(", ")} [${kids}] 内側: ${inner.join(" ; ")}`;
    }
    return "ok";
  });
  let endPos = await endAt();
  for (const [w, hh] of endPos === "ok" ? [[320, 568], [1280, 720], [390, 844]] : []) {
    await page.setViewportSize({ width: w, height: hh });
    await page.evaluate(() => layoutMobile());
    await page.waitForTimeout(200);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `${file.replace(/\W+/g, "_")}_end_${w}.png`) });
    const k = await endAt();
    if (k !== "ok") { endPos = `${k} @${w}px`; break; }
  }
  const endMsg = { closed: "終局しても終局の窓が開かない", next: "終局の窓で「この設定で始める」が画面の外", rec: "終局の窓に棋譜を送るボタンが無い",
    terms: "棋譜を送る欄に、公開されること・規約の案内が無い", recout: "終局の窓で棋譜を送るボタンが画面の外（スクロールしないと見えない）", wide: "終局の窓が横にはみ出す" };
  if (endPos !== "ok") problems.push(`${endMsg[endPos.split(" ")[0]] || endMsg[endPos.split(/[ @]/)[0]] || endPos}（${endPos}）`);
  // 同じ山札で席替え再戦は、終局の窓に説明つきで見える（2026-12 satou「いい機能なのに気づいていない人もいそう」）
  if (await page.evaluate(() => $("endDlg").open) && !(await page.locator("#endRematch").isVisible())) problems.push("終局の窓に「同じ山札で席替え再戦」が出ない");
  // 終局の窓にも「Xでシェア」（右の結果欄と同じ投稿リンク。bragButtons を使い回す）
  if (await page.evaluate(() => $("endDlg").open)) {
    const ex = page.locator("#endBragX");
    if (!(await ex.isVisible())) problems.push("終局の窓に「Xでシェア」が出ない");
    else if ((await ex.getAttribute("href")) !== (await page.evaluate(() => bragXUrl()))) problems.push("終局の窓の「Xでシェア」が結果欄と違うリンク");
  }
  // 応援（Ko-fi）は終局の窓の下の控えめな1行（公開版だけ）。行き先と ✕ を確かめる
  const kofi = await page.evaluate(() => { const k = document.getElementById("btnKofi"); return !k || !k.offsetParent ? "none" : /^https:\/\/ko-fi\.com\//.test(k.href) ? "ok" : "href"; });
  if (kofi === "none") problems.push("終局の窓に応援（Ko-fi）の1行が出ない");
  else if (kofi === "href") problems.push("応援ボタンの行き先が Ko-fi でない");
  else {
    await page.locator("#btnKofiHide").click();
    if (await page.locator("#kofiBox").count()) problems.push("応援の1行の ✕ で閉じられない");
  }
  // ✕ で閉じると盤が見え、上の帯の「結果と次の対局」で開き直せる。「盤面を見る」でも閉じる
  if (await page.evaluate(() => $("endDlg").open)) {
    await page.locator("#endClose").click();
    if (await page.evaluate(() => $("endDlg").open)) problems.push("終局の窓の ✕ で閉じられない");
    else if (!(await page.locator("#btnEndOpen").isVisible())) problems.push("終局の窓を閉じたあと、開き直す「結果と次の対局」が出ない");
    else {
      await page.locator("#btnEndOpen").click();
      if (!(await page.evaluate(() => $("endDlg").open))) problems.push("「結果と次の対局」で終局の窓が開かない");
      await page.locator("#endBoard").click();
      if (await page.evaluate(() => $("endDlg").open)) problems.push("「盤面を見る」で終局の窓が閉じない");
    }
  }
  // 結果のシェア: X の投稿画面（Web Intent）を開くリンク。点数とページのURLとハッシュタグだけを入れる（名前・棋譜は入れない）
  const bx = page.locator("#btnBragX");
  if (!(await bx.count())) problems.push("終局の欄に「Xでシェア」が無い");
  else {
    const u = new URL(await bx.getAttribute("href"));
    const t = u.searchParams.get("text") || "";
    if (u.origin !== "https://x.com" || u.pathname !== "/intent/tweet") problems.push(`シェアの行き先が X の投稿画面でない（${u.href.slice(0, 60)}）`);
    // リンクは結果×強さで画像が違うカードのページ（docs/share/、scripts/build_share_pages.py）。中身と画像があるかも確かめる
    const su = u.searchParams.get("url") || "";
    const want = await page.evaluate(() => `share/${shareResult(G.record.scores[G.record.human_seat] - G.record.scores[1 - G.record.human_seat], G.record.human_seat)}-${G.record.level}.html`);
    const sm = su.match(/^https:\/\/satou-aaaaa\.github\.io\/carcassonne-research\/((?:[a-z-]+\/)?share\/[a-z-]+\.html)$/);
    if (!sm || !sm[1].endsWith(want)) problems.push(`シェアのリンクが結果に合うカードのページでない（${su}、${want} のはず）`);
    else {
      const res = await page.request.get(base + sm[1]);
      const body = res.ok() ? await res.text() : "";
      const im = body.match(/<meta property="og:image" content="https:\/\/satou-aaaaa\.github\.io\/carcassonne-research\/([^"]+)">/);
      if (!im || !(await page.request.get(base + im[1])).ok()) problems.push(`カードのページ ${sm[1]} が無いか、画像が無い`);
      if (body.includes('http-equiv="refresh"')) problems.push("カードのページに meta refresh がある（X が転送先の共通カードを出す）");
      // カードのページを開くと「新しい対局」の画面になる。このブラウザに残る終わった対局（今シェアした対局）や履歴の棋譜は出さない
      // （2026-12-04 satou「Xで共有したリンクが対戦履歴の棋譜につながる。新しく対戦を始めるところに飛んだ方がいい」）
      const p2 = await page.context().newPage();
      try {
        await p2.goto(base + sm[1]);
        await p2.waitForFunction(() => { const d = document.getElementById("dlg"); return !!(d && d.open); }, null, { timeout: 15000 });
        const st = await p2.evaluate(() => ({ path: location.pathname + location.hash, shown: typeof G !== "undefined" && !!(G && (G.over || G.replay)) }));
        if (!/play\.html$/.test(st.path)) problems.push(`カードのページから対戦ページへ移らない（${st.path}）`);
        if (st.shown) problems.push("シェアのリンクを開くと、新しい対局でなく前の対局・棋譜が出る");
      } catch (e) { problems.push(`シェアのリンクを開いても「新しい対局」の画面が出ない（${e.message.split("\n")[0]}）`); }
      finally { await p2.close(); }
    }
    if (!u.searchParams.get("hashtags") || u.searchParams.get("hashtags").includes("#")) problems.push("シェアのハッシュタグが無いか # 付き");
    if (!/\d+ − \d+/.test(t)) problems.push("シェアの文に点数が入らない");
    if (t.includes("{") || t.includes("rec=")) problems.push("シェアの文に棋譜が入っている");
    // 最終盤面の画像（X の投稿リンクには画像を付けられないので「盤面の画像を保存」で渡す）
    const img = await page.evaluate(async () => {
      const el = new Image();
      el.src = bragImage().url;
      await el.decode();
      return { w: el.naturalWidth, h: el.naturalHeight, src: el.src };
    });
    if (!(await page.locator("#btnBragSave").count())) problems.push("盤面の画像を保存するボタンが無い");
    if (img.w < 600 || img.h < 300) problems.push(`盤面の画像が小さい（${img.w}×${img.h}px）`);
    if (img.w > 2000 || img.h > 2000) problems.push(`盤面の画像が大きすぎる（${img.w}×${img.h}px）`);
    // 共有シート: リンク（カードが出る対戦ページ）とハッシュタグ入りの文を渡す
    const sh = await page.evaluate(() => {
      const keep = navigator.share;
      let got = null;
      navigator.share = async (d) => { got = d; };
      try { bragShare(); } finally { navigator.share = keep; }
      return got;
    });
    if (!sh || sh.url !== su || !/#/.test(sh.text || "")) problems.push("共有シートにXと同じカードのリンクかハッシュタグを渡さない");
    if (shotDir) fs.writeFileSync(path.join(shotDir, `${file.replace(/\W+/g, "_")}_brag.png`), Buffer.from(img.src.split(",")[1], "base64"));
    if (await bx.isVisible()) {
      if (shotDir) await page.locator("#result").screenshot({ path: path.join(shotDir, `${file.replace(/\W+/g, "_")}_result_mobile.png`) });
      const box = await bx.boundingBox();
      if (box.width > (page.viewportSize().width - 16)) problems.push("「Xでシェア」が画面幅からはみ出す");
    } else problems.push("「Xでシェア」が見えない");
  }
  const go = page.locator("#result .review .rvGo");
  if (!(await page.locator("#result .review").count())) problems.push("終局の欄に振り返りが無い");
  else if (!(await go.count())) problems.push("振り返りに損の大きかった手のボタンが無い");
  else if (!(await page.locator('#result .review a[href$="ai_tips.html"]').count())) problems.push("振り返りに学習ページへの案内が無い");
  else {
    const ply = Number(await go.first().getAttribute("data-ply"));
    await go.first().scrollIntoViewIfNeeded();
    await go.first().click();
    await page.waitForFunction(() => G && G.replay, null, { timeout: 30000 });
    await page.waitForTimeout(1200); // スクロールの動きが終わるまで
    const r = await page.evaluate(() => ({ ply: G.replay.ply, y: Math.round(scrollY), top: Math.round(cv.getBoundingClientRect().top) }));
    if (r.ply !== ply) problems.push(`振り返りの手を押しても、その手から再生しない（${ply}手目 → ${r.ply}手目）`);
    if (r.y > 5 || r.top < 0) problems.push(`振り返りから再生しても盤が画面の上に見えない（scrollY ${r.y}px、盤の上端 ${r.top}px）`);
    // 残りタイルはタブの1つ（2026-12 の作り直し）。再生中はタブが出て、押すと見える
    if (!(await page.locator("#tabRemain").isVisible())) problems.push("棋譜の再生中に「山札に残るタイル」のタブが出ない");
    else { await page.locator("#tabRemain").click(); if (!(await page.locator("#remainSec").isVisible())) problems.push("棋譜の再生中に「山札に残るタイル」が出ない"); await page.locator("#tabLog").click(); }
    await page.click("#rpClose");
    await page.waitForFunction(() => G && G.over && !G.replay, null, { timeout: 30000 });
    if (!(await page.locator("#result .review .rvGo").count())) problems.push("再生を終えると振り返りが消える");
  }
  // 棋譜を送る画面を開いたら「送信済み」になり、開き直してもそのまま（同じ対局を何度も送れてしまった、2026-11-19）
  await page.evaluate(() => { window.open = () => null; });
  if (await page.locator("#btnEndOpen").isVisible()) await page.locator("#btnEndOpen").click();
  else problems.push("再生を終えて戻ったあと、「結果と次の対局」が出ない");
  const sendBtn = (await page.locator("#btnFormRec").count()) ? "#btnFormRec" : "#btnSendRec";
  // 任意のハンドルネーム（2026-12-03）: 欄が見えて打てる、打っている途中で欄が作り直されない、
  // メールのような名前は注意が出て匿名で送る、使える名前は送る棋譜に入る
  const nameBox = page.locator("#recPop #recName").or(page.locator("#result #recName")).first();
  if (!(await nameBox.isVisible())) problems.push("棋譜を送る欄にハンドルネームの欄が出ない");
  else {
    const bb = await nameBox.boundingBox();
    if (bb && bb.height < 36) problems.push(`ハンドルネームの欄が小さすぎる（高さ ${Math.round(bb.height)}px）`);
    await nameBox.fill("a@b.com");
    if (!(await page.locator("#recNameNote.bad").isVisible())) problems.push("メールアドレスのようなハンドルネームに注意が出ない");
    if (await page.evaluate(() => "name" in JSON.parse(recordJson()))) problems.push("使えないハンドルネームが送る棋譜に入る");
    await nameBox.fill("");
    await nameBox.pressSequentially("てすと太郎", { delay: 20 });
    await page.evaluate(() => refresh());  // 打っている途中に画面が更新されても、欄と文字が消えない
    if ((await nameBox.inputValue()) !== "てすと太郎") problems.push("ハンドルネームを打っている途中で欄が消える・作り直される");
    if (await page.evaluate(() => JSON.parse(recordJson()).name !== "てすと太郎")) problems.push("ハンドルネームが送る棋譜に入らない");
    if (await page.locator("#recNameNote.bad").count()) problems.push("使える名前に注意が出たまま");
    if (!(await page.locator("#recNameNote").isVisible())) problems.push("ハンドルネームを入れても「公開されます」の注意が出ない");
  }
  await page.locator(sendBtn).click();
  if (!(await page.locator("#sentNote").isVisible())) problems.push("棋譜を送る画面を開いても「送信済み」と出ない");
  if (await page.locator("#recPop .share .primary, #result .share .primary").count()) problems.push("送信済みの対局に、目立つ「送る」ボタンが残る");
  await page.reload({ waitUntil: "load" });
  await page.waitForFunction(() => G && G.over, null, { timeout: 30000 }).catch(() => {});
  await page.waitForFunction(() => $("endDlg").open, null, { timeout: 5000 }).catch(() => {});
  if ((await page.evaluate(() => !!(G && G.over && G.record))) && !(await page.locator("#sentNote").isVisible()))
    problems.push("ページを開き直すと、送った対局がまた「送る」に戻る");
  await page.evaluate(() => { window.open = () => null; });
  // 対局の途中で棋譜の再生を開き、再生中に「新しい対局」を押しても、裏の途中の対局が消える注意が出る
  // （2026-11 の点検: 再生中は注意が出ず、そのまま始めると途中の対局が黙って消えた）
  const rec = await page.evaluate(() => G.record);
  // 終局したら、次の対局の設定（席・AIの強さ）がその場に出て、そのまま始められる
  // （2026-12 satou「先手後手やAIの強さの設定を対局のたびに出してほしい。今は『新しい対局』を押さないと出ない」）
  if (!(await page.locator("#nextBox #nSeat").isVisible()) || !(await page.locator("#nextBox #nLevel").isVisible())) problems.push("終局後に次の対局の設定（席・AIの強さ）が出ない");
  else {
    const seat = await page.evaluate(() => 1 - G.human_seat);
    if ((await page.locator("#nSeat").inputValue()) !== String(seat)) problems.push("次の対局の席が、前の対局と入れ替わっていない");
    await page.locator("#btnNext").click();
    try {
      await page.waitForFunction((s) => G && !G.over && G.human_seat === s && G.board.length, seat, { timeout: 30000 });
      if (await page.locator("#nextBox").isVisible()) problems.push("次の対局を始めても、設定の欄が出たまま");
    } catch { problems.push("終局後の「この設定で始める」で次の対局が始まらない"); }
  }
  // 「新しい対局」の窓でも同じ山札・入れ替えた席を選べ、再戦すると山札（シード）が同じで席だけ入れ替わる
  {
    const f0 = await page.evaluate(() => ({ seed: lastForm.seed, seat: lastForm.human_seat }));
    await page.evaluate(() => $("btnNew").click());
    if (!(await page.locator("#fSame").isVisible())) problems.push("「新しい対局」の窓に「同じ山札で席を入れ替えて再戦」が出ない");
    else {
      await page.locator("#fSame").check();
      const v = await page.evaluate(() => ({ seed: +$("fSeed").value, seat: +$("fSeat").value }));
      if (v.seed !== f0.seed || v.seat !== 1 - f0.seat) problems.push("「同じ山札で再戦」を選んでも、山札のシードか席が入らない");
    }
    await page.click("#btnCancel");
    await page.evaluate(() => rematch());
    await page.waitForFunction((s) => G && G.board && G.human_seat === s, 1 - f0.seat, { timeout: 30000 }).catch(() => {});
    const g = await page.evaluate(() => ({ seed: G && G.seed, seat: G && G.human_seat }));
    if (g.seed !== f0.seed || g.seat !== 1 - f0.seat) problems.push(`同じ山札で席替え再戦が、同じ山札・入れ替えた席で始まらない（${JSON.stringify(g)}）`);
  }
  await page.evaluate(() => start({ ...lastForm, seed: 3 }));
  await page.waitForFunction(() => G && G.board && myTurn(), null, { timeout: 30000 });
  await page.evaluate(() => { const p = G.placements[0]; sendMove(p.x, p.y, p.v, null); });
  await page.waitForFunction(() => G && G.board.length >= 3 && myTurn(), null, { timeout: 30000 });
  const n0 = await page.evaluate(() => G.board.length);
  await page.evaluate((r) => replayOpen(r, 0), rec);
  await page.waitForFunction(() => G && G.replay, null, { timeout: 30000 });
  if (await page.locator("#log").isVisible()) problems.push("棋譜の再生の0手目に、空の棋譜ログ欄が場所を取る");
  await page.evaluate(() => $("btnNew").click());
  if (await page.locator("#newWarn").isHidden()) problems.push("棋譜の再生中に「新しい対局」を押しても、裏の途中の対局が消える注意が出ない");
  await page.click("#btnCancel");
  await page.click("#rpClose");
  await page.waitForFunction(() => G && !G.replay, null, { timeout: 30000 });
  if ((await page.evaluate(() => G.board.length)) !== n0) problems.push("棋譜の再生を終えても途中の対局に戻らない");
  await page.evaluate(() => $("btnNew").click());
  if (await page.locator("#newWarn").isHidden()) problems.push("再生から戻った途中の対局で「新しい対局」の注意が出ない");
  await page.click("#btnCancel");
  // 再生中の棋譜と同じ山札で対局できる（2026-12 satou「過去の棋譜・みんなの対局から同じ山札で対戦できるといい」）。
  // 「この山札で対局する」→ 窓に同じ山札のチェック → 始めると棋譜の山札・人の席で始まり、もう一度の再戦も同じ山札
  await page.evaluate((r) => replayOpen(r, 0), rec);
  await page.waitForFunction(() => G && G.replay, null, { timeout: 30000 });
  if (!(await page.locator("#rpDeck").isVisible())) problems.push("棋譜の再生中に「この山札で対局する」が出ない");
  else {
    await page.locator("#rpDeck").click();
    if (!(await page.locator("#fRec").isVisible()) || !(await page.locator("#fRec").isChecked())) problems.push("「この山札で対局する」の窓に、同じ山札のチェックが出ない");
    await page.evaluate(() => $("newForm").requestSubmit());
    const want = JSON.stringify(rec.deck);
    try {
      await page.waitForFunction((s) => G && !G.replay && G.human_seat === s && G.board.length && myTurn(), rec.human_seat, { timeout: 30000 });
      const d = await page.evaluate(() => JSON.stringify(G.deck));
      if (d !== want) problems.push("「この山札で対局する」で始めた対局の山札が棋譜と違う");
      await page.evaluate(() => rematch());
      await page.waitForFunction((s) => G && G.human_seat === s && G.board.length, 1 - rec.human_seat, { timeout: 30000 });
      if ((await page.evaluate(() => JSON.stringify(G.deck))) !== want) problems.push("棋譜の山札で始めた対局から再戦すると、山札が変わる");
    } catch { problems.push("「この山札で対局する」で対局が始まらない"); }
  }
  await ctx.close();
  return problems;
}

// 英語のページで、文と文の間の空白が抜けていないか（日本語の文をつないだ所を訳すと抜けやすい）
function englishJoins(text) {
  const bad = [];
  for (const m of text.matchAll(/[a-z)][.!?][“"A-Z][a-z]|\w \.(?:\s|$)/g)) bad.push(text.slice(Math.max(0, m.index - 25), m.index + 10));
  return bad;
}

// 棋譜が何千局になっても「みんなの対局」が崩れない・重くならないか。一覧（human_games/index.json）を
// MANY 局分のにせものに差し替えて開き、一覧が分けて並ぶこと、番号で開いた局が再生でき、
// スマホでも ◀ ▶ が盤と同じ1画面に見えることを確かめる（棋譜の本体は届いている1局目を使い回す）
const MANY = 5000;
const window_h = (isMobile) => (isMobile ? 844 : 800);
async function exerciseManyGames(ctx, base, file, isMobile) {
  const problems = [];
  const first = path.join(DOCS, "human_games", "0.json");
  if (!fs.existsSync(first)) return problems; // まだ届いた棋譜がない
  const sample = JSON.parse(fs.readFileSync(path.join(DOCS, "human_games", "0.json"), "utf8"))[0];
  const h = sample.human_seat;
  const row = [sample.level, h, sample.scores[h], sample.scores[1 - h], sample.moves.length, 0];
  const page = await ctx.newPage();
  page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
  await page.route("**/human_games/index.json", (r) =>
    r.fulfill({ contentType: "application/json", body: JSON.stringify(Array.from({ length: MANY }, () => row)) }));
  await page.route(/human_games\/\d+\.json$/, (r) =>
    r.fulfill({ contentType: "application/json", body: JSON.stringify(Array.from({ length: 100 }, () => sample)) }));
  await page.goto(base + file, { waitUntil: "load" });
  await page.waitForSelector("#games li", { timeout: 15000 });
  const g = await page.evaluate(() => ({
    li: document.querySelectorAll("#games li").length,
    height: document.documentElement.scrollHeight,
    over: document.documentElement.scrollWidth > window.innerWidth + 1,
  }));
  if (g.li > 50) problems.push(`棋譜${MANY}局で一覧に ${g.li} 局を一度に並べている（分けて並べる）`);
  // 1局1行・一覧が先・ほかは畳む作り（2026-12-03）。前は1局のカードが大きく、スマホで約11画面あった
  if (g.height > 6 * window_h(isMobile)) problems.push(`棋譜${MANY}局でページの高さが ${g.height}px（${(g.height / window_h(isMobile)).toFixed(1)}画面。6画面まで。1局1行・ほかは畳む）`);
  if (g.over) problems.push(`棋譜${MANY}局でページが横にはみ出す`);
  await page.click("#pgNext");
  await page.fill("#jumpNo", String(MANY - 1));
  await Promise.all([page.waitForURL(/play\.html#replay=/), page.click("#jump button")]);
  try {
    await page.waitForSelector("#replayBar:not([hidden])", { timeout: 20000 });
    await page.waitForTimeout(500);
    // ◀ ▶・形勢グラフ・その手の説明までが1画面に入ること（評価の切り替え・リンクのボタンは下にあってよい）
    const bar = await page.evaluate(() => ["rpNext", "rpGraph", "rpNote"].every(id => document.getElementById(id).getBoundingClientRect().bottom <= window.innerHeight));
    if (isMobile && !bar) problems.push("再生の ◀ ▶ が最初の画面に見えない（スクロールしないと押せない）");
    // 今の手が見分けられること: 人の手もAIの手も盤で枠を付け（lastMark）、何手目の下に誰の手かを出し、
    // スマホでは右下のボタン（陣地・全体を表示）の下に今の手のマスが隠れない（2026-11-20「リプレイを見やすく」）
    for (const step of [1, 2]) {
      await page.click("#rpNext");
      await page.waitForTimeout(700);
      const m = await page.evaluate(() => {
        const lm = lastMark(), vb = document.getElementById("viewBtns"), c = cv.getBoundingClientRect(), r = vb.getBoundingClientRect();
        const shown = getComputedStyle(vb).display !== "none" && vb.offsetWidth > 0;
        const L = lm ? c.left + cellLeft(lm.x) : 0, T = lm ? c.top + cellTop(lm.y) : 0;
        const under = !!lm && shown && L + view.s > r.left && T + view.s > r.top && L < r.right && T < r.bottom;
        return { mark: !!lm, who: document.getElementById("rpWho").textContent, under, ply: G.replay.ply };
      });
      if (!m.mark) problems.push(`再生の${m.ply}手目で、今の手の枠が盤に出ない`);
      if (!m.who) problems.push(`再生の${m.ply}手目で、誰の手か（#rpWho）が出ない`);
      if (isMobile && m.under) problems.push(`再生の${m.ply}手目で、今の手のマスが盤の右下のボタンの下に隠れる`);
    }
    // 自動再生で手が進み、ほかのボタンを押すと止まること
    const p0 = await page.evaluate(() => G.replay.ply);
    await page.click("#rpPlay");
    await page.waitForTimeout(4500);
    const p1 = await page.evaluate(() => G.replay.ply);
    if (p1 <= p0) problems.push("自動再生（#rpPlay）を押しても手が進まない");
    await page.click("#rpPrev");
    await page.waitForTimeout(2500);
    const p2 = await page.evaluate(() => ({ ply: G.replay.ply, on: document.getElementById("rpPlay").getAttribute("aria-pressed") }));
    if (p2.on !== "false") problems.push("◀ を押しても自動再生が止まらない");
    if (isMobile) {
      // 終局まで進めても、スマホではタイルが小さくなりすぎず（MIN_AUTO_TILE 以上）、直前に置いたマスが盤の中に見えること
      await page.click("#rpLast");
      await page.waitForTimeout(800);
      // 盤の動き（viewAnim）と採点が落ち着くまで待つ（CI は遅く、決まった待ち時間だけだと動いている途中を測ることがあった、#252）
      await page.waitForFunction(() => G.replay.ply === G.replay.total && !viewAnim && !rpThinking, null, { timeout: 15000 }).catch(() => {});
      await page.waitForTimeout(300);
      const v = await page.evaluate(() => {
        const r = cv.getBoundingClientRect(), l = G.replay.last;
        const inside = !!l && cellLeft(l.x) >= 0 && cellTop(l.y) >= 0 && cellLeft(l.x) + view.s <= r.width && cellTop(l.y) + view.s <= r.height;
        const at = l ? `マス(${l.x},${l.y}) 左${Math.round(cellLeft(l.x))} 上${Math.round(cellTop(l.y))} 盤${Math.round(r.width)}×${Math.round(r.height)} ${G.replay.ply}/${G.replay.total}手 動き${!!viewAnim}` : "なし";
        return { s: Math.round(view.s), min: typeof MIN_AUTO_TILE === "number" ? MIN_AUTO_TILE : 36, inside, h: Math.round(r.height), at };
      });
      if (v.s < v.min) problems.push(`終盤の盤のタイルが ${v.s}px（スマホは ${v.min}px 以上にする）`);
      if (!v.inside) problems.push(`終盤に再生で進めると、直前に置いたマスが盤の外になる（${v.at}）`);
      if (v.h < 300) problems.push(`再生中の盤の高さが ${v.h}px しかない`);
    }
  } catch (e) {
    problems.push(`番号で開いた局が再生できない: ${String(e).slice(0, 120)}`);
  }
  await page.close();
  return problems;
}

// 不具合のお知らせ（web/play.html の bugReport）: エラーが起きたら下に帯が出て、押すとページの中の窓から
// Google フォームの formResponse へ送る。「送りました」は送信が終わってから出す（satou の決まり 2026-12-07）。
// 送り先は横取りして、本物のフォームには送らない
async function exerciseBugReport(browser, base, file, isMobile, shotDir = null) {
  const problems = [];
  const ctx = await browser.newContext({
    viewport: isMobile ? { width: 390, height: 844 } : { width: 1280, height: 800 }, isMobile, hasTouch: isMobile,
    deviceScaleFactor: 1, locale: localeOf(file),
  });
  const page = await ctx.newPage();
  let posted = null, release;
  const gate = new Promise((r) => (release = r));
  await page.route("https://docs.google.com/forms/**", async (route) => {
    posted = { url: route.request().url(), method: route.request().method(), body: route.request().postData() || "" };
    await gate;
    await route.fulfill({ status: 200, body: "ok" });
  });
  await page.goto(base + file, { waitUntil: "load" });
  if (await page.locator("#bugBar").count()) problems.push("エラーが無いのに不具合の帯が出ている");
  // ページのスクリプトのエラーとして起こす（Playwright の evaluate の中で投げると、WebKit ではファイル名が別物になり、
  // ページのものと数えられない。Safari の実際のエラーはページのファイル名で届く）
  await page.addScriptTag({ content: 'setTimeout(() => { throw new Error("ui_check bug probe"); }, 0);' });
  const bar = page.locator("#bugBar");
  await bar.waitFor({ timeout: 3000 }).catch(() => problems.push("エラーのあとに「不具合を送る」の帯が出ない"));
  if (!problems.length) {
    const box = await bar.boundingBox();
    const W = isMobile ? 390 : 1280;
    if (box.x < 0 || box.x + box.width > W + 1) problems.push(`不具合の帯が画面からはみ出す（${Math.round(box.x)}〜${Math.round(box.x + box.width)}px）`);
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `${file.replace(/\//g, "_").replace(".html", "")}_bugbar_${isMobile ? "mobile" : "pc"}.png`) });
    await page.locator("#bugOpen").click();
    await page.waitForSelector("#bugDlg[open]");
    const info = await page.locator("#bugInfo").textContent();
    for (const w of ["ui_check bug probe", "build ", navigatorUA(isMobile)]) if (!info.includes(w)) problems.push(`一緒に送る情報に「${w}」がない`);
    await page.locator("#bugText").fill("probe");
    await page.locator("#bugSend").click();
    await page.waitForTimeout(300);
    if (!posted) problems.push("送るを押しても formResponse へ送らない");
    else {
      const q = new URLSearchParams(posted.body);
      if (posted.method !== "POST" || !posted.url.endsWith("/formResponse")) problems.push(`送り先が違う: ${posted.method} ${posted.url}`);
      const want = { "entry.241861188": "不具合（動かない・表示がおかしい）", "entry.443796210": "カルカソンヌ", "entry.1894161961": "probe" };
      for (const [k, v] of Object.entries(want)) if (q.get(k) !== v) problems.push(`送る欄 ${k} が「${q.get(k)}」（「${v}」のはず）`);
      if (!(q.get("entry.1094269478") || "").includes("ui_check bug probe")) problems.push("付属情報にエラーの内容が入っていない");
    }
    if (await page.locator("#bugDlg .done").count()) problems.push("送信が終わる前に「送りました」が出ている");
    release();
    await page.waitForSelector("#bugDlg .done", { timeout: 3000 }).catch(() => problems.push("送信が終わっても「送りました」が出ない"));
    if (shotDir) await page.screenshot({ path: path.join(shotDir, `${file.replace(/\//g, "_").replace(".html", "")}_bugsent_${isMobile ? "mobile" : "pc"}.png`) });
    const dlgBox = await page.locator("#bugDlg").boundingBox();
    if (dlgBox && dlgBox.x + dlgBox.width > (isMobile ? 390 : 1280) + 1) problems.push("不具合を送る窓が画面からはみ出す");
    if (await page.locator("#bugBar").count()) problems.push("送ったあとも不具合の帯が残っている");
  }
  release();
  await ctx.close();
  return problems;
}
const navigatorUA = () => "Mozilla/";
// iPhone の Safari 以外のブラウザの名乗り（2026-12 時点の各ブラウザの UA の形。中身はどれも iPhone の WebKit）
const IOS = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)";
const UAS = {
  "edge-ios": `${IOS} Version/18.0 EdgiOS/143.3650.51 Mobile/15E148 Safari/605.1.15`,
  "chrome-ios": `${IOS} CriOS/143.0.7499.92 Mobile/15E148 Safari/604.1`,
  "firefox-ios": `${IOS} FxiOS/146.0 Mobile/15E148 Safari/605.1.15`,
};

// スマホでは対戦ページを複数スレッド用に隔離する（coi_sw.js が COEP: require-corp を付ける）。隔離したページからの
// 別ドメインへの no-cors の POST（「ご意見・不具合を送る」の Google フォーム）は、届いても返事に CORP が無いとブラウザがエラーにする
// → 「送れませんでした」と出て二重に送られる（2026-12-09 #419 の取り込みで見つけた）。本物の Service Worker を入れたスマホで、
// 別のサーバー（別ドメインの代わり）へ送れて、エラーにならないことを確かめる。通信が切れている先はエラーのまま
async function exerciseIsolatedPost(browser, base, file) {
  const problems = [];
  let got = 0;
  const sink = http.createServer((q, r) => { got++; r.end("ok"); });
  await new Promise((r) => sink.listen(0, "127.0.0.1", r));
  const ctx = await browser.newContext({ serviceWorkers: "allow", viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
    userAgent: "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36" });
  const page = await ctx.newPage();
  // 別ドメインにするため、ページは localhost で開く（送り先は 127.0.0.1）
  await page.goto(base.replace("127.0.0.1", "localhost") + file, { waitUntil: "load" });
  const iso = await page.waitForFunction(() => self.crossOriginIsolated && navigator.serviceWorker.controller, null, { timeout: 20000 }).then(() => true, () => false);
  if (!iso) problems.push("スマホで対戦ページが隔離されない（coi_sw.js が入らない。Lite が1スレッドになる）");
  else {
    const r = await page.evaluate(async (url) => {
      const post = (u) => fetch(u, { method: "POST", mode: "no-cors", body: new URLSearchParams({ probe: "1" }) }).then(() => "ok", (e) => String(e));
      return { ok: await post(url), down: await post("http://127.0.0.1:1/x") };
    }, `http://127.0.0.1:${sink.address().port}/formResponse`);
    if (r.ok !== "ok" || got !== 1) problems.push(`隔離したページから別ドメインへの送信がエラーになる（${r.ok}、届いた数 ${got}）。「ご意見・不具合を送る」が「送れませんでした」と出て二重に送られる`);
    if (r.down === "ok") problems.push("通信できない送り先でも送れたことになる");
  }
  await ctx.close();
  sink.close();
  return problems;
}

async function main() {
  const args = process.argv.slice(2);
  const shotDir = args.includes("--shots") ? args[args.indexOf("--shots") + 1] : null;
  if (shotDir) fs.mkdirSync(shotDir, { recursive: true });
  const only = args.filter((a) => a.endsWith(".html"));
  // --langs ja,en: 点検する言語を絞る（tests/test_ui.py は日英だけ。CI の ui ジョブは全言語）
  const langs = args.includes("--langs") ? args[args.indexOf("--langs") + 1].split(",") : null;
  // --shard k/n: ページを n 組に分けた k 組目（0 から）だけ点検する。CI の ui ジョブは41言語で1台40分かかり、
  // 自動マージの検査待ち（merge_via_pr.sh の30分）を超えたので、4台に分けて並べる（2026-12-02）。
  // 言語の自動切り替えの点検は 0 組目だけで行う。
  const [shardK, shardN] = args.includes("--shard") ? args[args.indexOf("--shard") + 1].split("/").map(Number) : [0, 1];
  const firstShard = shardK === 0;
  const pages = (
    only.length
      ? only
      : [
          ...(!langs || langs.includes("ja") ? listPages("") : []),
          ...LANG_DIRS.filter((d) => !langs || langs.includes(d)).flatMap((d) => listPages(d + "/")),
        ]
  ).filter((_, i) => i % shardN === shardK);

  const pw = loadPlaywright();
  // --browser webkit --device "iPhone 16": iPhone の Safari と同じ WebKit・画面・UA で点検する（CI の ui-browsers の iphone-safari）。
  // 2026-12-07「iPhone 16 だとエラーが多く対戦ページが動かない」は Chromium だけの点検では見つからなかった
  const engine = args.includes("--browser") ? args[args.indexOf("--browser") + 1] : "chromium";
  const deviceName = args.includes("--device") ? args[args.indexOf("--device") + 1] : null;
  if (deviceName) {
    const d = pw.devices[deviceName] || pw.devices[deviceName.replace(/16/, "15")];
    if (!d) throw new Error(`Playwright に端末 ${deviceName} がありません`);
    const { defaultBrowserType, ...opts } = d;
    VIEWPORTS = [{ name: deviceName.replace(/\s+/g, ""), width: d.viewport.width, height: d.viewport.height, isMobile: true, hasTouch: true, device: opts }];
  }
  // --ua edge-ios など: iPhone の Safari 以外のブラウザの名乗り（UA）で点検する（CI の ui-browsers ジョブ）。
  // 2026-12-08 落ちる動画のブラウザは iPhone の Edge だった。iPhone のブラウザは中身が全部 WebKit で、違うのは名乗りと周りの作り
  const uaName = args.includes("--ua") ? args[args.indexOf("--ua") + 1] : null;
  if (uaName) {
    if (!UAS[uaName]) throw new Error(`--ua は ${Object.keys(UAS).join("・")} のどれか`);
    if (!deviceName) throw new Error("--ua は --device と一緒に使う（例 --device \"iPhone 16\" --ua edge-ios）");
    for (const vp of VIEWPORTS) vp.device = { ...(vp.device || {}), userAgent: UAS[uaName] };
  }
  // --channel msedge: Playwright の Chromium ではなく、入っている本物の Microsoft Edge で開く（PC の Edge）
  const launchOpts = args.includes("--channel") ? { channel: args[args.indexOf("--channel") + 1] } : {};
  if (args.includes("--probe")) {
    // Playwright と Chromium が使えるかだけ確かめる（tests/test_ui.py が使う）
    const b = await pw[engine].launch(launchOpts);
    await b.close();
    return;
  }
  const browser = await pw[engine].launch(launchOpts);
  // Linux 版の WebKit は、長い通し対局の途中でページの処理ごと落ちることがまれにある（2026-12-07・12-09 の ui-iphone-safari で
  // 終局の振り返りの途中に1回ずつ。iPhone の本物の WebKit とメモリは ios-sim で別に確かめている）。
  // 落ちたときだけ1回やり直し、2回続けて落ちたら止める（たまたまの1回で点検全体を止めないため）
  const crashRetry = async (label, fn) => {
    try {
      return await fn();
    } catch (e) {
      if (engine === "chromium" || !/has been closed|crash/i.test(String(e))) throw e;
      console.log(`::warning::${label} の途中で ${engine} のページが落ちた（${String(e).split("\n")[0]}）。1回だけやり直す`);
      return await fn();
    }
  };
  // 点検のどこで作る窓も、ここで1か所でそろえる:
  // (1) Service Worker を入れさせない: シャラクソンヌLite が主役の端末では、対戦ページが複数スレッド用の Service Worker（coi_sw.js）を入れて
  //     1度だけ読み直す（docs/PLAY_DEEP.md「複数スレッド」）。操作の途中で読み直されると結果がぶれる。
  // (2) シャラクソンヌ・Lite の網を使わせない（「落ちた端末」の印 cc_<網>_off を立てる）: 網と ONNX Runtime（外の CDN）の読み込みに点検が左右されないように。
  //     網の出し分けと動かせないときは exerciseDeepFallback が nets: true で確かめる。
  // (3) Firefox は Playwright で isMobile を使えない（使うと newContext が失敗する）ので外し、画面の大きさとタッチだけ合わせる
  //     （2026-12-08 ui-pc-firefox で途中の窓が失敗した）
  const newContext = browser.newContext.bind(browser);
  browser.newContext = async ({ nets = false, ...opts } = {}) => {
    if (engine === "firefox") delete opts.isMobile;
    const c = await newContext({ serviceWorkers: "block", ...opts });
    if (!nets) await c.addInitScript(() => { try { for (const net of ["deep", "lite"]) localStorage.setItem(`cc_${net}_off`, String(Date.now())); } catch { /* 保存できないページ */ } });
    return c;
  };
  const server = await serve();
  const base = `http://127.0.0.1:${server.address().port}/`;
  let failed = 0;

  // 言語の自動切り替え（初めて来た人。選んだ言語は localStorage に覚える）
  for (const [locale, from, to] of !firstShard || deviceName ? [] : [
    ["en-US", "", "en/"],
    ["en-US", "learn/rules.html", "en/learn/rules.html"],
    ["ja-JP", "en/learn/quiz.html", "learn/quiz.html"],
    ["ja-JP", "index.html", "index.html"],
    ["ja-JP", "learn/", "learn/"],
    ["sw-KE", "learn/strategy.html", "en/learn/strategy.html"],
    // ノルウェー語は no・nn と送るブラウザもある（ブークモール版へ）
    ...(LANG_DIRS.includes("nb") ? [["no-NO", "learn/rules.html", "nb/learn/rules.html"]] : []),
    ...LANG_DIRS.filter((d) => d !== "en").map((d) => [localeOf(d + "/"), "learn/strategy.html", `${d}/learn/strategy.html`]),
    ...LANG_DIRS.filter((d) => d !== "en").map((d) => [localeOf(d + "/"), "en/play.html", `${d}/play.html`]),
    // 古い URL（2026-11-24 に講座 learn/・研究 research/ へ移した）は転送ページで新しい置き場所へ
    ["ja-JP", "rules.html", "learn/rules.html"],
    ["ja-JP", "games.html#findings", "research/games.html#findings"],
    ["en-US", "en/stats.html", "en/research/stats.html"],
    ["en-US", "quiz.html?x=1#today", "en/learn/quiz.html?x=1#today"],
  ]) {
    const ctx = await browser.newContext({ locale });
    const page = await ctx.newPage();
    await page.goto(base + from, { waitUntil: "load" });
    await page.waitForLoadState("load");
    const got = page.url().replace(base, "");
    const ok = got === to;
    console.log(`${ok ? "✓" : "✗"} 言語の自動切り替え ${locale} ${from || "/"} → ${got || "/"}`);
    if (!ok) failed++;
    if (ok && locale === "en-US" && from === "") {
      // 「日本語」を押すと日本語版に移り、以後は英語版に移されない
      await page.click("nav.site details.langs summary");
      await page.click('nav.site a[data-lang="ja"]');
      await page.waitForLoadState("load");
      await page.goto(base + "learn/rules.html", { waitUntil: "load" });
      const stay = page.url().replace(base, "") === "learn/rules.html";
      console.log(`${stay ? "✓" : "✗"} 選んだ言語（日本語）を覚える`);
      if (!stay) failed++;
    }
    await ctx.close();
  }

  for (const vp of VIEWPORTS) {
    const ctxs = {};
    const ctxFor = async (locale) => {
      if (ctxs[locale]) return ctxs[locale];
      const c = await browser.newContext(vp.device ? { ...vp.device, deviceScaleFactor: 1, locale } : {
        viewport: { width: vp.width, height: vp.height },
        isMobile: vp.isMobile,
        hasTouch: vp.hasTouch,
        deviceScaleFactor: 1,
        locale,
      });
      // UI_CHECK_BREAK_FONTS=1: Google Fonts が切れたときを再現する（外のフォントの失敗で ✗ にならないことの確かめ。Issue #350）
      if (process.env.UI_CHECK_BREAK_FONTS) await c.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (r) => r.abort("connectionclosed"));
      return (ctxs[locale] = c);
    };
    for (const file of pages) {
      const ctx = await ctxFor(localeOf(file));
      const page = await ctx.newPage();
      const problems = [];
      // Google Fonts（外のサーバー）が一時的に切れても ✗ にしない。字は代わりの字で出て、ページは壊れない。
      // 2026-12-02 main の test が fonts.gstatic.com の ERR_CONNECTION_CLOSED だけで落ちた（Issue #350）。
      // 自分のサイトのファイルの読み込み失敗は今までどおり ✗。外のフォントの失敗は数だけ △ で出す。
      const fontHost = (u) => /^https:\/\/fonts\.(googleapis|gstatic)\.com\//.test(u || "");
      let fontFails = 0;
      page.on("console", (m) => {
        if (m.type() !== "error") return;
        if (fontHost(m.location()?.url)) return void fontFails++;
        problems.push(`コンソールエラー: ${m.text().slice(0, 160)}`);
      });
      page.on("pageerror", (e) => problems.push(`スクリプトエラー: ${String(e).slice(0, 160)}`));
      page.on("requestfailed", (r) => {
        if (fontHost(r.url())) return void fontFails++;
        problems.push(`読み込み失敗: ${r.url().replace(base, "")}`);
      });
      page.on("response", (r) => {
        if (r.status() >= 400) problems.push(`読み込み失敗 ${r.status()}: ${r.url().replace(base, "")}`);
      });
      await page.goto(base + file, { waitUntil: "load" });
      await page.waitForTimeout(300);
      let res = await page.evaluate(inspect, vp.isMobile);
      if (shotDir)
        await page.screenshot({ path: path.join(shotDir, `${file.replace(".html", "").replace(/\//g, "_")}_${vp.name}.png`), fullPage: true });
      if (page.url() !== base + file) problems.push(`別のページに移された: ${page.url().replace(base, "")}`);
      if (file.endsWith("play.html")) {
        try {
          const placed = await exercisePlay(page, shotDir, vp.name, problems);
          if (!placed) problems.push("対戦ページ: 最初の1枚を置ける場所が見つからない");
          const r2 = await page.evaluate(inspect, vp.isMobile);
          res = { errors: [...res.errors, ...r2.errors], warns: [...res.warns, ...r2.warns] };
          if (shotDir)
            await page.screenshot({ path: path.join(shotDir, `${file.replace("play.html", "").replace(/\//g, "_")}play_ingame_${vp.name}.png`), fullPage: true });
        } catch (e) {
          problems.push(`対戦ページの操作に失敗: ${String(e).slice(0, 160)}`);
        }
      }
      if (file.startsWith("en/")) {
        // 終局の欄（棋譜を送る説明）は対局が終わるまで出ないので、組み立てる関数の文も確かめる
        const text = await page.evaluate(() => document.body.innerText + "\n" +
          (() => {
            if (typeof shareHtml !== "function") return "";
            // 振り返りの文（終局まで出ない）は、にせものの採点で組み立てる
            const keep = G, best = { x: 0, y: 1, v: 0, piece: 0, kind: "City" };
            G = { review: [{ ply: 3, loss: 4.2, best }, { ply: 5, loss: 0.3, best }, { ply: 7, loss: 2.5, best: { ...best, piece: null, kind: null } }, { ply: 9, loss: 2.1, best }] };
            const rv = reviewHtml();
            G = keep;
            const d = Object.assign(document.createElement("div"), { innerHTML: rv + shareHtml() + shareHtml({ via: "form" }) });
            d.style.cssText = "position:absolute;left:-9999px;width:600px";
            document.body.appendChild(d);
            const t = d.innerText;
            d.remove();
            return t;
          })());
        for (const b of englishJoins(text)) problems.push(`英文の空白が抜けている: 「${b}」`);
      }
      if (file.endsWith("play.html") && vp.isMobile && isHeavy(file)) {
        const mid = await crashRetry("MidGame", () => exerciseMidGame(browser, base, file));
        console.log(`${mid.length ? "✗" : "✓"} ${file} 対局の途中 ${MID_TURNS}手 [iPhone SE 320px]`);
        for (const e of mid) console.log(`    ✗ ${e}`);
        failed += mid.length ? 1 : 0;
        const fb = await crashRetry("DeepFallback", () => exerciseDeepFallback(browser, base, file));
        console.log(`${fb.length ? "✗" : "✓"} ${file} シャラクソンヌ・Lite を動かせない端末でも対局が続く [PC・スマホ 390px]`);
        for (const e of fb) console.log(`    ✗ ${e}`);
        failed += fb.length ? 1 : 0;
        if (engine === "chromium" && file === "play.html") {
          const ip = await exerciseIsolatedPost(browser, base, file);
          console.log(`${ip.length ? "✗" : "✓"} ${file} 隔離したスマホのページから不具合を送れる [スマホ 390px]`);
          for (const e of ip) console.log(`    ✗ ${e}`);
          failed += ip.length ? 1 : 0;
        }
        const ed = await crashRetry("EditGame", () => exerciseEditGame(browser, base, file, shotDir));
        console.log(`${ed.length ? "✗" : "✓"} ${file} 対局の入力 [スマホ 390px]`);
        for (const e of ed) console.log(`    ✗ ${e}`);
        failed += ed.length ? 1 : 0;
        for (const m of [true, false]) {
          const bug = await crashRetry("BugReport", () => exerciseBugReport(browser, base, file, m, shotDir));
          console.log(`${bug.length ? "✗" : "✓"} ${file} 不具合のお知らせ [${m ? "スマホ 390px" : "PC 1280px"}]`);
          for (const e of bug) console.log(`    ✗ ${e}`);
          failed += bug.length ? 1 : 0;
        }
        for (const m of [true, false]) {
          const rs = await crashRetry("Resign", () => exerciseResign(browser, base, file, m, shotDir));
          console.log(`${rs.length ? "✗" : "✓"} ${file} 投了 [${m ? "スマホ 390px" : "PC 1280px"}]`);
          for (const e of rs) console.log(`    ✗ ${e}`);
          failed += rs.length ? 1 : 0;
        }
        for (const m of [true, false]) {
          const po = await crashRetry("PanelOrder", () => exercisePanelOrder(browser, base, file, m, shotDir));
          console.log(`${po.length ? "✗" : "✓"} ${file} 欄の並べ替え [${m ? "スマホ 390px" : "PC 1280px"}]`);
          for (const e of po) console.log(`    ✗ ${e}`);
          failed += po.length ? 1 : 0;
        }
        const end = await crashRetry("EndGame", () => exerciseEndGame(browser, base, file, shotDir));
        console.log(`${end.length ? "✗" : "✓"} ${file} 終局の振り返り [スマホ 390px]`);
        for (const e of end) console.log(`    ✗ ${e}`);
        failed += end.length ? 1 : 0;
      }
      // スマホで高さ 44px 未満の部品は全ページ ✗ にする（2026-11 の点検で、対戦ページの新しい対局・設定の選択欄が
      // 31〜35px、クイズの問題番号が 30px、コツ集の目次が 39px だった。△ のままだと残り続けたので ✗ で止める）
      if (vp.isMobile)
        for (const w of res.warns.filter((w) => w.includes("高さ 44px 未満"))) problems.push(w);
      // 12px 未満の文字も同じ理由で ✗ にする（残りタイルの ×N・難しさのラベルが 11px のまま残っていた）
      for (const w of res.warns.filter((w) => w.startsWith("12px 未満"))) problems.push(w);
      // 縦に長すぎるページは △ で知らせる（2026-12-03「みんなの対局」がスマホで約11画面になっていた）。
      // 8画面を超えたら、一覧＋子ページ・要点が先・詳しくは折りたたみ（page_split.py の作り）を考える
      // hidden 属性なのに見えている部品は ✗（2026-12-03 CSS の display が hidden に勝ち、名前のない間も「名前で探す」が出ていた）
      for (const h of await page.evaluate(() => [...document.querySelectorAll("[hidden]")].filter((e) => e.getClientRects().length).map((e) => e.id || e.className || e.tagName)))
        problems.push(`hidden なのに見えている: ${h}（CSS の display が hidden 属性に勝っている）`);
      if (vp.isMobile) {
        const H = await page.evaluate(() => document.documentElement.scrollHeight);
        if (H > 8 * vp.height) res.warns.push(`縦に長い: ${(H / vp.height).toFixed(1)}画面（8画面まで。分ける・畳むを考える）`);
      }
      const errs = [...new Set([...problems, ...res.errors])];
      const warns = [...new Set(res.warns.filter((w) => !problems.includes(w)))];
      if (fontFails) warns.push(`外のフォント（Google Fonts）の読み込み失敗 ${fontFails} 件（代わりの字で表示。続くなら Google 側を確かめる）`);
      const mark = errs.length ? "✗" : "✓";
      console.log(`${mark} ${file} [${vp.name} ${vp.width}px]`);
      for (const e of errs) console.log(`    ✗ ${e}`);
      for (const w of warns) console.log(`    △ ${w}`);
      failed += errs.length ? 1 : 0;
      await page.close();
    }
    for (const file of pages.filter((f) => f.endsWith("games.html") && isHeavy(f))) {
      const errs = await exerciseManyGames(await ctxFor(localeOf(file)), base, file, vp.isMobile);
      console.log(`${errs.length ? "✗" : "✓"} ${file} 棋譜${MANY}局 [${vp.name} ${vp.width}px]`);
      for (const e of errs) console.log(`    ✗ ${e}`);
      failed += errs.length ? 1 : 0;
    }
    for (const c of Object.values(ctxs)) await c.close();
  }
  await browser.close();
  server.close();
  if (failed) {
    console.log(`\n${failed} 件のページ×幅で問題があります（✗）。△ は目で見て判断する注意です。`);
    process.exit(1);
  }
  console.log("\nすべてのページで ✗ はありません（△ は目で見て判断）。");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
