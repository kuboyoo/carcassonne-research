// 「シャラクソンヌ」のAIの思考を画面とは別のスレッドで行う（docs/PLAY_DEEP.md。web/play_local.js が作る）。
// 局面と探索は ccarcassonne の WASM（deep_player.mjs）、網の計算は ONNX Runtime Web。
// mode が "gpu" ならシャラクソンヌ（E12、WebGPU）、"lite" ならシャラクソンヌLite（小さい網、WASM。threads が true で隔離されていれば複数スレッド）。
// Worker は最初の頼みの mode で網を読み、以後は変えない（変えるときは play_local.js が Worker を作り直す）。
// 受け取る: { id, mode, threads, kind: "move" | "read" | "analyze", deck, history, seed, played, reread }（read は探索なしの局面の読み、analyze は候補手ごとの評価、reread は「深く読む」）。
// 返す: 途中経過 { id, progress } と、結果 { id, result, rate }（rate は直前の頼みでの網の速さ ＝ 1秒あたりの評価数）か { id, error }。
// 画面に出す文はここに書かない（言語ごとの文は play_local.js が持つ）。
"use strict";
importScripts("../play_data.js", "../carcassonne_engine.js");
const DEEP = self.PLAY_DATA.levels.deep.deep;
let CONFIG = null;  // この Worker の mode の設定（lite は DEEP に DEEP.lite を重ねたもの）
const stat = { evals: 0, ms: 0 };  // 網で評価した局面の数とかかった時間（頼みごとに 0 に戻す）

const hex = (buf) => Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
// 読み込んで SHA-256 を確かめる。onProgress(読んだバイト数) は読み込みの進み具合
async function fetchChecked(url, sha256, onProgress) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const chunks = [];
  let loaded = 0;
  for (const reader = res.body.getReader(); ;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    loaded += value.length;
    if (onProgress) onProgress(loaded);
  }
  const bytes = new Uint8Array(loaded);
  let at = 0;
  for (const c of chunks) { bytes.set(c, at); at += c.length; }
  if (hex(await crypto.subtle.digest("SHA-256", bytes)) !== sha256) throw new Error(`${url}: SHA-256 mismatch`);
  return bytes;
}

// 網と探索の用意（最初の1回だけ）。report({ stage, loaded, total }) で進み具合を知らせる
async function load(mode, threads, report) {
  CONFIG = mode === "lite" ? { ...DEEP, ...DEEP.lite } : DEEP;
  const { model, ort: lib } = CONFIG;
  report({ stage: "runtime" });
  const [{ loadCcarcassonne }, { DeepPlayer }, ortJs, ortWasm] = await Promise.all([
    import("./ccarcassonne.mjs"), import("./deep_player.mjs"),
    fetchChecked(lib.base + lib.js, lib.jsSha256), fetchChecked(lib.base + lib.wasm, lib.wasmSha256),
  ]);
  const cc = await loadCcarcassonne();
  if (cc.fingerprint !== model.observation_fingerprint) throw new Error("the network was trained on another observation than the engine's");
  const blob = URL.createObjectURL(new Blob([ortJs], { type: "text/javascript" }));
  const ort = await import(blob);
  // 複数スレッドは Lite だけ。ページが隔離されている（crossOriginIsolated。coi-serviceworker.js）ときに使える
  const nThreads = mode === "lite" && threads && self.crossOriginIsolated ? Math.min(CONFIG.threads, self.navigator.hardwareConcurrency || 1) : 1;
  if (nThreads === 1) URL.revokeObjectURL(blob);  // スレッド用の Worker はこの URL から作られるので、複数スレッドでは残す
  ort.env.wasm.numThreads = nThreads;
  ort.env.wasm.wasmBinary = ortWasm.buffer;
  // 網を差し替えてもファイル名は同じなので、URL に SHA-256 の頭を付ける（付けないと、前の網がブラウザに残っている間は照合に失敗して動かない）
  const weights = await fetchChecked(new URL(`${model.file}?v=${model.sha256.slice(0, 16)}`, self.location.href), model.sha256, (loaded) => report({ stage: "model", loaded, total: model.bytes }));
  report({ stage: "start" });
  const session = await ort.InferenceSession.create(weights, { executionProviders: [mode === "lite" ? "wasm" : "webgpu"] });
  const infer = async (b) => {
    const t0 = performance.now();
    const out = await session.run({
      tokens: new ort.Tensor("float32", b.tokens, [b.n, b.t, 88]), coords: new ort.Tensor("int32", b.coords, [b.n, b.t, 2]),
      n_tokens: new ort.Tensor("int32", b.nTokens, [b.n]), globals: new ort.Tensor("float32", b.globals, [b.n, 60]),
    });
    // 補助の出力（予測点差・地物の帰属。網が持っていれば）は extra に入れる（deep_player.mjs の read が使う）
    const extra = {};
    for (const k of session.outputNames) if (k !== "policy" && k !== "value") extra[k] = out[k].data;
    stat.evals += b.n;
    stat.ms += performance.now() - t0;
    return { policy: out.policy.data, value: out.value.data, extra };
  };
  // 最初の計算はシェーダーの用意で遅いので、対局の前に空の束で一度動かしておく
  const n = model.search.leafBatch, t = model.search.tokenMultiple;
  await infer({ n, t, tokens: new Float32Array(n * t * 88), coords: new Int32Array(n * t * 2), nTokens: new Int32Array(n).fill(1), globals: new Float32Array(n * 60) });
  report({ stage: "ready" });
  return new DeepPlayer({ cc, api: self.Carcassonne, engine: new self.Carcassonne.Engine(self.PLAY_DATA.tables), search: model.search, infer });
}

let player = null;  // Promise<DeepPlayer>
let chain = Promise.resolve();  // 1手ずつ順に計算する（WASM の束を使い回すので、重ねて動かさない）
self.onmessage = (e) => {
  const job = e.data, id = job.id;
  chain = chain.then(async () => {
    try {
      const onProgress = (p) => self.postMessage({ id, progress: p.total ? { stage: "reread", ...p, rate: 1000 * stat.evals / stat.ms } : { stage: "search" } });
      if (!player) player = load(job.mode, job.threads, (progress) => self.postMessage({ id, progress }));
      const p = await player;
      stat.evals = stat.ms = 0;
      const result = job.kind === "move" ? await p.move(job, { maxSims: CONFIG.maxSims, maxMs: CONFIG.maxMs, onProgress })
        : job.kind === "read" ? await p.read(job)
        : job.kind === "analyze" ? await p.analyze(job, { maxSims: CONFIG.analyzeSims, maxMs: CONFIG.analyzeMs, solveMs: CONFIG.solveMs, rereadSims: CONFIG.rereadSims || 0, onProgress }) : null;
      self.postMessage({ id, result, rate: stat.ms ? 1000 * stat.evals / stat.ms : null });
    } catch (err) {
      // 失敗したら play_local.js がこの Worker を捨てて作り直す
      self.postMessage({ id, error: String(err && err.message ? err.message : err) });
    }
  });
};
