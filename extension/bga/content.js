// BGA（Board Game Arena）の「終わった対局のリプレイ」のページ（/gamereview）にだけ、
// 「AIで振り返る」ボタンを足す。押したときだけ、その対局の記録を BGA から1回読み、
// 名前を消した短い形にして、カルカソンヌ入門の対戦ページ（振り返り）を新しいタブで開く。
// 対局中のページ（/<番号>/carcassonne?table=…）では動かない（manifest.json の matches が /gamereview だけ）。
// 説明: docs/BGA_IMPORT.md
(function () {
  "use strict";
  const SITE = "https://satou-aaaaa.github.io/carcassonne-research/play.html";
  const LABEL = { ja: "AIで振り返る（カルカソンヌ入門）", en: "Review with AI (Carcassonne guide)" };
  const SAVE = { ja: "記録を保存", en: "Save record" };
  const lang = (document.documentElement.lang || navigator.language || "en").slice(0, 2) === "ja" ? "ja" : "en";
  const table = new URLSearchParams(location.search).get("table");
  if (!/^[1-9]\d*$/.test(table || "")) return;
  // カルカソンヌ（基本）の対局のときだけ（ページの題・ゲームへのリンクで確かめる）
  const isCarc = () => /carcassonne/i.test(document.title) || !!document.querySelector("a[href*='game=carcassonne'], a[href*='/carcassonne']");

  async function getJson(path, headers) {
    const r = await fetch(path, { credentials: "same-origin", headers });
    if (!r.ok) throw new Error("BGA HTTP " + r.status);
    return r.json();
  }
  async function fetchLogs() {
    // BGA のページの要求の印（ページの中の設定に書かれている）。BGA の外へは送らない
    const token = [...document.querySelectorAll("script:not([src])")]
      .map(s => (s.textContent.match(/requestToken["']?\s*:\s*["']([^"']+)/) || [])[1]).find(Boolean);
    const headers = { "X-Requested-With": "XMLHttpRequest" };
    if (token) headers["X-Request-Token"] = token;
    const path = `/archive/archive/logs.html?table=${table}&translated=true`;
    let res = await getJson(path, headers);
    if (String(res.status) === "0" && /gamenotifs/i.test(String(res.error))) {
      await getJson(`/gamereview/gamereview/requestTableArchive.html?table=${table}`, headers);
      res = await getJson(path, headers);
    }
    if (String(res.status) === "0") throw new Error(String(res.error || "BGA error"));
    return res;
  }
  // 名前を消し、BGA のプレイヤー番号も p0・p1 に置き換えた短い形（web/bga_import.js の compactOf）
  async function anonymized() {
    const cm = self.BgaImport.compactOf(await fetchLogs());
    if (!Object.keys(cm.final).length) throw new Error(lang === "ja" ? "終局した対局だけ振り返れます" : "Only finished games can be reviewed");
    const alias = {};
    cm.players.forEach((p, i) => { alias[p.id] = "p" + i; });
    for (const m of cm.moves) if (m.pid !== undefined) m.pid = alias[m.pid] || "";
    const final = {};
    for (const [id, s] of Object.entries(cm.final)) if (alias[id]) final[alias[id]] = s;
    return { v: cm.v, moves: cm.moves, players: cm.players.map((p, i) => ({ id: "p" + i, name: "" })), final };
  }
  async function run(btn, act) {
    const label = btn.textContent;
    btn.disabled = true;
    try { await act(await anonymized()); btn.textContent = label; }
    catch (err) { btn.title = String(err.message || err); btn.textContent = (lang === "ja" ? "読み込めませんでした: " : "Could not load: ") + btn.title; }
    finally { btn.disabled = false; }
  }
  // 対戦ページの振り返りを新しいタブで開く（# の後ろはサーバーへ送られない）
  function openReview(cm) {
    const bytes = new TextEncoder().encode(JSON.stringify(cm));
    let bin = "";
    for (const b of bytes) bin += String.fromCharCode(b);
    window.open(`${SITE}#bga=` + btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""), "_blank", "noopener");
  }
  // 記録をファイルに保存する（対戦ページの「BGA の対局を読み込む」で開ける）
  function saveFile(cm) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(cm)], { type: "application/json" }));
    a.download = `bga-carcassonne-${table}.json`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }
  function addButton() {
    if (document.getElementById("koedo-bga-review") || !isCarc()) return false;
    const box = document.createElement("div");
    box.id = "koedo-bga-review";
    box.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;display:flex;gap:8px";
    const mk = (text, bg, act) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = text;
      b.style.cssText = `padding:10px 14px;border-radius:8px;border:0;background:${bg};color:#fff;font-size:14px;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.25)`;
      b.addEventListener("click", () => run(b, act));
      box.appendChild(b);
    };
    mk(LABEL[lang], "#2f6fd6", openReview);
    mk(SAVE[lang], "#555", saveFile);
    document.body.appendChild(box);
    return true;
  }
  if (!addButton()) {
    const mo = new MutationObserver(() => { if (addButton()) mo.disconnect(); });
    mo.observe(document.body, { childList: true, subtree: true });
    setTimeout(() => mo.disconnect(), 20000);
  }
})();
