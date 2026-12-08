// 対戦ページを「隔離された」ページにする Service Worker（docs/PLAY_DEEP.md「複数スレッド」）。
// シャラクソンヌLite が WASM の複数スレッド（SharedArrayBuffer）を使うには、ページと Worker のスクリプトに COOP・COEP のヘッダーが要る。
// GitHub Pages はヘッダーを付けられないので、ここで応答に付ける。登録するのは web/play_local.js と計測ページ（Lite が主役の端末だけ）。
// 置き場所はサイトの一番上（Worker のスクリプト deep/deep_worker.js・play_worker.js の読み込みも通るように）。ただし手を入れるのは
// 「対戦ページ・計測ページそのもの」と「Worker のスクリプト」の応答だけで、ほかのページ・ほかの読み込みには何もしない（ブラウザが普通に読む）。
"use strict";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const req = e.request;
  const page = req.mode === "navigate" && /\/(play|measure)\.html$/.test(new URL(req.url).pathname);
  if (!page && req.destination !== "worker") return;
  e.respondWith(fetch(req).then((res) => {
    const headers = new Headers(res.headers);
    headers.set("Cross-Origin-Embedder-Policy", "require-corp");
    headers.set("Cross-Origin-Opener-Policy", "same-origin");
    return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
  }));
});
