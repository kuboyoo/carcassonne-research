// シャラクソンヌ（web/deep/、docs/PLAY_DEEP.md）と対戦ページの「最強」（web/play_local.js の aiMove）を node で対戦させる。
// 網の実行役は "ep":"cuda" で GPU（onnxruntime-node は --ignore-scripts を付けずに入れると CUDA 版が入る）。既定は CPU。
// 網は onnxruntime-node（CPU）で動かす。外から持ち込んだコードなので Actions（research-run.yml）でだけ動かす。
//   npm i --no-save --ignore-scripts onnxruntime-node@1.22.0  # CUDA 版の追加ダウンロードを飛ばす（CPU 版は同梱）
//   node scripts/deep_match.mjs '{"games":14,"seed0":1000}'  # 結果は $RESEARCH_OUT/deep_match.jsonl
// 1局ごとに1行の JSON（山札の種・シャラクソンヌの席・点・手ごとの探索数と時間）を out に足す。
// 席は局ごとに入れ替える（seed が偶数ならシャラクソンヌが先手）。
// 網どうし（R-035 の採用判定）: '{"model":"out/train/model.onnx","opponentModel":"docs/deep/model.onnx","maxSims":800,"maxMs":600000}'
//   model（既定は docs/deep/model.onnx）が「deep」側、opponentModel を渡すと相手も同じ探索の網になる。探索数をそろえて比べる。
import { fileURLToPath } from "node:url";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";
import { DeepPlayer } from "../web/deep/deep_player.mjs";

const require = createRequire(import.meta.url);
const ort = require("onnxruntime-node");
const api = require("../web/carcassonne_engine.js");
const local = require("../web/play_local.js");
const data = require("../docs/play_data.js");
const model = require("../docs/deep/model.json");

const args = { games: 2, seed0: 0, maxSims: 3200, maxMs: 9000, threads: 0, out: `${process.env.RESEARCH_OUT || "out"}/deep_match.jsonl`, opponent: "strong", ...JSON.parse(process.argv[2] || "{}") };
const cc = await loadCcarcassonne();
if (cc.fingerprint !== model.observation_fingerprint) throw new Error("observation fingerprint mismatch");
const opts = { executionProviders: args.ep ? [args.ep, "cpu"] : ["cpu"], graphOptimizationLevel: "all" };
if (args.threads) opts.intraOpNumThreads = args.threads;
const makeInfer = async (path) => {
  const session = await ort.InferenceSession.create(path, opts);
  return async (b) => {
    const out = await session.run({
      tokens: new ort.Tensor("float32", b.tokens, [b.n, b.t, 88]), coords: new ort.Tensor("int32", b.coords, [b.n, b.t, 2]),
      n_tokens: new ort.Tensor("int32", b.nTokens, [b.n]), globals: new ort.Tensor("float32", b.globals, [b.n, 60]),
    });
    return { policy: out.policy.data, value: out.value.data };
  };
};
const engine = new api.Engine(data.tables);
const modelPath = args.model || fileURLToPath(new URL("../docs/deep/model.onnx", import.meta.url));
const deep = new DeepPlayer({ cc, api, engine: new api.Engine(data.tables), search: model.search, infer: await makeInfer(modelPath) });
const rival = args.opponentModel
  ? new DeepPlayer({ cc, api, engine: new api.Engine(data.tables), search: model.search, infer: await makeInfer(args.opponentModel) })
  : null;
if (rival) args.opponent = `onnx:${args.opponentModel}`;
mkdirSync(dirname(args.out), { recursive: true });

for (let k = 0; k < args.games; k++) {
  // research-run が PR の CI に枠を譲るときに作るファイル。あれば次の局を始めず、ここまでの結果で終わる
  if (process.env.RESEARCH_YIELD_FILE && existsSync(process.env.RESEARCH_YIELD_FILE)) { console.log(`yield: ${k} games done`); break; }
  const seed = args.seed0 + k, deepSeat = seed % 2 === 0 ? 0 : 1;
  const deck = engine.shuffledDeck(seed), S = engine.newGame(deck), history = [];
  const t0 = Date.now(), moves = [];
  let ply = 0;
  while (!S.sc[api.SC_OVER]) {
    const me = S.sc[api.SC_PL];
    let m;
    const t = Date.now();
    if (me === deepSeat) {
      const r = await deep.move({ deck, history, seed: seed * 1000 + ply }, { maxSims: args.maxSims, maxMs: args.maxMs, now: () => Date.now() });
      m = r.move;
      moves.push([r.sims, Date.now() - t]);
    } else if (rival) {
      m = (await rival.move({ deck, history, seed: seed * 1000 + ply }, { maxSims: args.maxSims, maxMs: args.maxMs, now: () => Date.now() })).move;
    } else {
      m = local.aiMove(engine, data, S, args.opponent, seed * 1000 + ply);
    }
    history.push(m);
    engine.applyMove(S, m[0], m[1], m[2]);
    ply++;
  }
  const scores = [S.sc[api.SC_S0], S.sc[api.SC_S0 + 1]];
  const diff = scores[deepSeat] - scores[1 - deepSeat];
  const rec = { seed, deepSeat, scores, diff, win: diff > 0 ? 1 : diff < 0 ? 0 : 0.5, sec: Math.round((Date.now() - t0) / 1000), deepMoves: moves, model: args.model || model.name, opponent: args.opponent, champion: data.eval.champion?.name };
  appendFileSync(args.out, JSON.stringify(rec) + "\n");
  const sims = moves.map((x) => x[0]);
  console.log(`seed ${seed} deep seat ${deepSeat} scores ${scores.join("-")} diff ${diff} ${rec.sec}s sims avg ${Math.round(sims.reduce((a, b) => a + b, 0) / sims.length)}`);
}
