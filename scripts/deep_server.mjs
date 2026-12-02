// シャラクソンヌ（web/deep/、docs/PLAY_DEEP.md）を Python から使うための node の小さなサーバー（src/carcassonne/deep_agent.py が起動する）。
// 標準入力に1行1つの JSON を受け取り、1行の JSON を返す。
//   受け取る: {"deck": [種別...], "history": [[x, y, 種別, 向き, 断片|null]...], "maxSims": 3200, "maxMs": 0, "seed": 0}
//   返す:     {"move": [x, y, 向き, 断片|null], "sims", "value", "options": [{"move": [...], "visits", "q"}...]}（訪問数の多い順）
//   {"op": "read", "deck", "history"} なら探索せずに網だけ（対戦ページの「読み」と同じ）:
//     {"now": 今の局面の先手の勝率 | null, "after": 最後の手の直後の先手の勝率（次に引くタイルで平均）| null}
// 局面は Python の State と同じ山札と着手列から作る（種別・向き・断片の番号は対戦ページの JS エンジンと同じ）。
// 網は onnxruntime-node（CPU、外から持ち込むライブラリなので Actions でだけ入れる。
//   npm i --no-save --ignore-scripts onnxruntime-node@1.22.0）。
// 引数 '{"fake": true}' なら網の代わりに一様な方策・価値0を使う（テスト用。onnxruntime-node は要らない）。
import { fileURLToPath } from "node:url";
import { createInterface } from "node:readline";
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";
import { DeepPlayer } from "../web/deep/deep_player.mjs";

const require = createRequire(import.meta.url);
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const model = require("../docs/deep/model.json");
const args = { fake: false, threads: 1, ...JSON.parse(process.argv[2] || "{}") };

const cc = await loadCcarcassonne();
if (cc.fingerprint !== model.observation_fingerprint) throw new Error("observation fingerprint mismatch");
let infer;
if (args.fake) {
  infer = (b) => ({ policy: new Float32Array(b.n * b.t * 56), value: new Float32Array(b.n) });
} else {
  const ort = require("onnxruntime-node");
  const opts = { executionProviders: args.ep ? [args.ep, "cpu"] : ["cpu"], graphOptimizationLevel: "all", intraOpNumThreads: args.threads };
  const session = await ort.InferenceSession.create(fileURLToPath(new URL("../docs/deep/model.onnx", import.meta.url)), opts);
  infer = async (b) => {
    const out = await session.run({
      tokens: new ort.Tensor("float32", b.tokens, [b.n, b.t, 88]), coords: new ort.Tensor("int32", b.coords, [b.n, b.t, 2]),
      n_tokens: new ort.Tensor("int32", b.nTokens, [b.n]), globals: new ort.Tensor("float32", b.globals, [b.n, 60]),
    });
    return { policy: out.policy.data, value: out.value.data };
  };
}
const engine = new api.Engine(data.tables);
const player = new DeepPlayer({ cc, api, engine, search: model.search, infer });

// Python の着手 [x, y, 種別, 向き, 断片|null] ⇔ JS の着手 [マス, 向きID, 断片（-1 はなし）]
const toJs = ([x, y, ti, vi, piece]) => [api.cellOf(x, y), engine.vbase[ti] + vi, piece === null ? -1 : piece];
const toPy = ([cell, g, piece]) => [...api.xyOf(cell), engine.gVi[g], piece < 0 ? null : piece];

async function handle(req) {
  const history = req.history.map(toJs);
  if (req.op === "read") {
    const now = await player.readNow({ deck: req.deck, history });
    const after = await player.readAfter({ deck: req.deck, history });
    return { now: now ? now.win : null, after };
  }
  const r = await player.move(
    { deck: req.deck, history, seed: req.seed || 0 },
    { maxSims: req.maxSims || 3200, maxMs: req.maxMs || 1e12, now: () => Date.now() },
  );
  const out = { move: toPy(r.move), sims: r.sims, value: r.value ?? null, options: [] };
  if (r.moves) {
    const g = player.position(req.deck, history);
    const type = g.info().curType;
    g.free();
    const root = player.session.root(0);
    out.options = Array.from(root.moves, (m, i) => ({ move: toPy(player.bridge.fromMove(m, type)), visits: root.visits[i], q: root.q[i] }))
      .sort((a, b) => b.visits - a.visits);
  }
  return out;
}

const rl = createInterface({ input: process.stdin });
let chain = Promise.resolve();
rl.on("line", (line) => {
  if (!line.trim()) return;
  chain = chain.then(async () => {
    let res;
    try {
      res = await handle(JSON.parse(line));
    } catch (err) {
      res = { error: String(err && err.stack ? err.stack : err) };
    }
    process.stdout.write(JSON.stringify(res) + "\n");
  });
});
process.stdout.write(JSON.stringify({ ready: true, model: model.name, fake: args.fake }) + "\n");
