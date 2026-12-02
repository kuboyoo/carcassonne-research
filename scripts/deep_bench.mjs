// R-035 の下調べ: 網の1回の計算（読みの葉 n 個ぶん）の時間を測る。網の大きさや実行役（cpu・dml・cuda）を比べる。
//   node scripts/deep_bench.mjs '{"models":["docs/deep/model.onnx","out/nets/net-256x4.onnx"],"ep":"dml","batch":[1,8,32],"t":96,"seconds":10}'
// 局面は実際の対局の途中を符号化したもの（ccarcassonne）。t はトークン数の目安（対局の中盤で 64〜128）。
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";

const require = createRequire(import.meta.url);
const ort = require("onnxruntime-node");
const args = { models: ["docs/deep/model.onnx"], ep: "", batch: [1, 8, 32], t: 96, seconds: 10, threads: 0, ...JSON.parse(process.argv[2] || "{}") };
await loadCcarcassonne();  // 動くことの確認だけ
for (const path of args.models) {
  const opts = { executionProviders: args.ep ? [args.ep, "cpu"] : ["cpu"], graphOptimizationLevel: "all" };
  if (args.threads) opts.intraOpNumThreads = args.threads;
  const session = await ort.InferenceSession.create(path, opts);
  for (const n of args.batch) {
    const t = args.t, tokens = new Float32Array(n * t * 88), coords = new Int32Array(n * t * 2), nTok = new Int32Array(n).fill(t - 8), glob = new Float32Array(n * 60);
    for (let i = 0; i < tokens.length; i += 7) tokens[i] = 1;
    for (let i = 0; i < coords.length; i++) coords[i] = (i * 37) % 15 - 7;
    const feed = { tokens: new ort.Tensor("float32", tokens, [n, t, 88]), coords: new ort.Tensor("int32", coords, [n, t, 2]), n_tokens: new ort.Tensor("int32", nTok, [n]), globals: new ort.Tensor("float32", glob, [n, 60]) };
    for (let k = 0; k < 3; k++) await session.run(feed);  // 温め
    let runs = 0;
    const t0 = performance.now();
    while (performance.now() - t0 < args.seconds * 1000) { await session.run(feed); runs++; }
    const ms = (performance.now() - t0) / runs;
    console.log(JSON.stringify({ model: path, ep: args.ep || "cpu", batch: n, t, ms_per_run: +ms.toFixed(2), positions_per_sec: Math.round((n * 1000) / ms) }));
  }
}
