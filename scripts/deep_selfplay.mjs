// シャラクソンヌ同士の自己対戦（R-035）。記録は学習（網を強くする）とデータのページの集計の両方に使う。
// 網は "model" で差し替えられる（既定は docs/deep/model.onnx）。網の実行役は "ep":"cuda" で GPU（onnxruntime-node は --ignore-scripts を付けずに入れると CUDA 版が入る）。既定は CPU。
// AlphaZero / KataGo の標準どおり、根にディリクレの揺らぎを入れ、序盤は訪問数に比例して手を選ぶ（温度1）。
// 読む量は KataGo の playout cap randomization: 手の pFull の割合だけ full 回読んで学習に使い、残りは fast 回で速く進める。
// 網は onnxruntime-node（CPU、外から持ち込むライブラリなので Actions でだけ入れる:
//   npm i --no-save --ignore-scripts onnxruntime-node@1.22.0）。
//   node scripts/deep_selfplay.mjs '{"games":4,"seed0":0,"out":"out/sp.jsonl"}'
// Gumbel AlphaZero（scripts/gumbel.mjs）: "gumbel":true で全部の手を gn 回（既定64）読み、候補は gm 手（既定16）。targets の visits は目標の方策（和が1）。
// 1局を1行の JSON で out に足す:
//   {seed, deck, moves: [[x, y, 種別, 向き, 断片|null]...], scores, model,
//    targets: [{ply, moves: [packMove...], visits: [...], value}]}（full で読んだ手だけ。moves は ccarcassonne の手の番号）
import { fileURLToPath } from "node:url";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";
import { gumbelMove } from "./gumbel.mjs";
import { DeepPlayer } from "../web/deep/deep_player.mjs";

const require = createRequire(import.meta.url);
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const model = require("../docs/deep/model.json");
const args = {
  games: 2, seed0: 0, full: 800, fast: 160, pFull: 0.25, tempPlies: 12, threads: 1, fake: false, minutes: 0, gumbel: false, gn: 64, gm: 16,
  out: `${process.env.RESEARCH_OUT || "out"}/selfplay.jsonl`, ...JSON.parse(process.argv[2] || "{}"),
};

const cc = await loadCcarcassonne();
if (cc.fingerprint !== model.observation_fingerprint) throw new Error("observation fingerprint mismatch");
let infer;
if (args.fake) {
  infer = (b) => ({ policy: new Float32Array(b.n * b.t * 56), value: new Float32Array(b.n) });
} else {
  const ort = require("onnxruntime-node");
  const opts = { executionProviders: args.ep ? [args.ep, "cpu"] : ["cpu"], graphOptimizationLevel: "all", intraOpNumThreads: args.threads };
  const session = await ort.InferenceSession.create(args.model || fileURLToPath(new URL("../docs/deep/model.onnx", import.meta.url)), opts);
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
const session = player.session;
// Gumbel AlphaZero（"gumbel":true）: どの手も n 回だけ読み、目標の方策は補完した q で良くした方策（scripts/gumbel.mjs）
const gctx = args.gumbel
  ? { cc, session: new cc.SearchSession({ ...model.search, slots: args.gm, rootExpandAll: false }), evaluate: (b) => player.evaluate(b), observer: new cc.Observer() }
  : null;
mkdirSync(dirname(args.out), { recursive: true });

// 再現できる乱数（mulberry32）
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

async function search(g, sims, seed) {
  session.setRoot(0, g, sims, { noise: true, seed });
  while (!session.allDone()) {
    const b = session.collect();
    const out = await player.evaluate(b);
    session.applyLogits(out.policy, out.value);
  }
  return session.root(0);
}

const t0 = Date.now();
for (let k = 0; k < args.games; k++) {
  // research-run が PR の CI に枠を譲るときに作るファイル。あれば次の局を始めず、ここまでの結果で終わる
  if (process.env.RESEARCH_YIELD_FILE && existsSync(process.env.RESEARCH_YIELD_FILE)) { console.log(`yield: ${k} games done`); break; }
  if (args.minutes && Date.now() - t0 > args.minutes * 60000) break;
  const seed = args.seed0 + k, rand = rng(seed * 7919 + 17);
  const deck = engine.shuffledDeck(seed), S = engine.newGame(deck), history = [], moves = [], targets = [];
  const tg = Date.now();
  while (!S.sc[api.SC_OVER]) {
    const ply = history.length;
    const legal = engine.legalMoves(S);
    let m;
    if (legal.length === 1) {
      m = legal[0];
    } else {
      const g = player.position(deck, history);
      const type = g.info().curType;
      if (gctx) {
        const r = await gumbelMove(gctx, g, { n: args.gn, m: args.gm, rand });
        g.free();
        const keep = Array.from(r.moves.keys()).filter((i) => r.pi[i] >= 1e-4);  // 小さい確率は捨てて記録を軽く（deep_dataset で和を1に直す）
        targets.push({ ply, moves: keep.map((i) => r.moves[i]), visits: keep.map((i) => +r.pi[i].toFixed(5)), value: +r.value.toFixed(4) });
        m = player.bridge.fromMove(r.move, type);
      } else {
      const full = rand() < args.pFull;
      const r = await search(g, full ? args.full : args.fast, seed * 1000 + ply);
      g.free();
      let pick = r.moves.indexOf(r.bestMove);
      if (ply < args.tempPlies) {  // 序盤は訪問数に比例して選ぶ（同じ対局ばかりにならないように）
        const total = r.visits.reduce((a, b) => a + b, 0);
        let x = rand() * total;
        for (pick = 0; pick < r.visits.length - 1 && x >= r.visits[pick]; pick++) x -= r.visits[pick];
      }
      if (full) targets.push({ ply, moves: Array.from(r.moves), visits: Array.from(r.visits), value: r.value });
      m = player.bridge.fromMove(r.moves[pick], type);
      }
    }
    history.push(m);
    const [x, y] = api.xyOf(m[0]);
    moves.push([x, y, engine.gTi[m[1]], engine.gVi[m[1]], m[2] < 0 ? null : m[2]]);
    engine.applyMove(S, m[0], m[1], m[2]);
  }
  const scores = [S.sc[api.SC_S0], S.sc[api.SC_S0 + 1]];
  appendFileSync(args.out, JSON.stringify({ seed, deck: Array.from(deck), moves, scores, model: model.name, full: args.full, fast: args.fast, gumbel: gctx ? { n: args.gn, m: args.gm } : undefined, targets }) + "\n");
  console.log(`seed ${seed} ${scores.join("-")} ${Math.round((Date.now() - tg) / 1000)}s targets ${targets.length}`);
}
