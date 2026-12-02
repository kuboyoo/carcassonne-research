// シャラクソンヌ（web/deep/）を node で動かして確かめる（tests/test_play_deep.py から呼ぶ）。
//   node tests/play_deep_harness.mjs '{"cmd":"replay","seeds":[1,2]}'
// 網は使わず、決まった評価（方策は一様、価値は 0）を渡す。結果は JSON で標準出力に出す。
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";
import { DeepPlayer } from "../web/deep/deep_player.mjs";

const require = createRequire(import.meta.url);
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const args = JSON.parse(process.argv[2]);
const cc = await loadCcarcassonne();
const engine = new api.Engine(data.tables);
let maxRows = 0;  // 網へ一度に渡した局面の数の最大
const infer = (b) => {
  maxRows = Math.max(maxRows, b.n);
  if (b.tokens.length !== b.n * b.t * 88 || b.coords.length !== b.n * b.t * 2 || b.nTokens.length !== b.n || b.globals.length !== b.n * 60) throw new Error("bad batch");
  return { policy: new Float32Array(b.n * b.t * 56), value: new Float32Array(b.n) };
};
const player = new DeepPlayer({ cc, api, engine, search: args.search || {}, infer });
const sorted = (a) => Array.from(a).sort((x, y) => x - y);

// 乱択で plies 手進めた局面（山札と着手列）
function randomGame(seed, plies) {
  const deck = engine.shuffledDeck(seed), S = engine.newGame(deck), history = [];
  engine.rng = new api.Rng(seed + 1);
  while (history.length < plies && !S.sc[api.SC_OVER]) {
    const m = engine.randomMove(S, 0.5);
    history.push(m);
    engine.applyMove(S, m[0], m[1], m[2]);
  }
  return { deck, history, S };
}

const out = {};
if (args.cmd === "replay") {
  // 毎手、着手列から作り直した WASM の局面の合法手が JS エンジンと同じか
  out.positions = 0;
  out.mismatches = [];
  for (const seed of args.seeds) {
    const { deck, history } = randomGame(seed, 999);
    const S = engine.newGame(deck);
    for (let k = 0; k < history.length; k++) {
      const g = player.position(deck, history.slice(0, k));
      const theirs = sorted(engine.legalMoves(S).map((m) => player.bridge.toMove(m))), ours = sorted(g.legalMoves());
      if (theirs.length !== ours.length || theirs.some((m, i) => m !== ours[i]) || g.info().curType !== S.sc[api.SC_CUR]) out.mismatches.push([seed, k]);
      g.free();
      out.positions++;
      engine.applyMove(S, ...history[k]);
    }
  }
} else if (args.cmd === "move") {
  const { deck, history, S } = randomGame(args.seed, args.plies);
  const legal = engine.legalMoves(S);
  out.legal = legal.length;
  out.maxRows = () => maxRows;
  out.runs = [];
  for (const [maxSims, maxMs] of args.limits) {
    const progress = [];
    const r = await player.move({ deck, history, seed: 1 }, { maxSims, maxMs, onProgress: (p) => progress.push(p.sims) });
    out.runs.push({
      move: r.move, isLegal: legal.some((m) => m[0] === r.move[0] && m[1] === r.move[1] && m[2] === r.move[2]),
      sims: r.sims, evals: r.evals, visits: r.visits.reduce((a, b) => a + b, 0), progress: progress.length,
      increasing: progress.every((s, i) => i === 0 || s >= progress[i - 1]),
    });
  }
} else if (args.cmd === "analyze") {
  // 候補手ごとの評価: 形は JS エンジンの analyze と同じで、最善（先頭）は同じ設定の move の手と同じ
  const { deck, history, S } = randomGame(args.seed, args.plies);
  const legal = engine.legalMoves(S), key = (m) => [m.cell ?? m[0], m.g ?? m[1], m.piece ?? m[2]].join();
  const opts = await player.analyze({ deck, history, seed: 1 }, { maxSims: args.sims, maxMs: 1e9 });
  const mv = await player.move({ deck, history, seed: 1 }, { maxSims: args.sims, maxMs: 1e9 });
  out.n = opts.length;
  out.allLegal = opts.every((o) => legal.some((m) => key(m) === key(o)));
  out.keys = Object.keys(opts[0]).sort();
  out.sorted = opts.every((o, i) => i === 0 || o.visits <= opts[i - 1].visits);
  out.visits = opts.reduce((a, o) => a + o.visits, 0);
  out.sameAsMove = key(opts[0]) === key(mv.move);
  out.finite = opts.every((o) => Number.isFinite(o.diff));
  const js = engine.analyze(S, { sims: 50, depth: 1, c: 0.5, scale: 30, meepleProb: 0.3, w: Float64Array.from(data.eval.w), rsel: 0, rk: 6, rr: 0, rb: 3, rb2: 1, rsm: 0 });
  out.jsKeys = Object.keys(js[0]).sort();
} else if (args.cmd === "read") {
  // 局面の読み（read）。網の代わりに、補助の出力の中身が分かる値を返す:
  // owner はトークン k の欄 j で「(k + j) % 4」の類が確率最大、score は [自分 10, 相手 3]、value は 0.5（手番の勝率 0.75）
  out.reads = [];
  for (const plies of args.plies) {
    const { deck, history, S } = randomGame(args.seed, plies);
    let first = -1;
    const mock = (b) => {
      const owner = new Float32Array(b.t * 52);
      first = b.nTokens[0] - S.sc[api.SC_N];
      for (let k = 0; k < b.t; k++) for (let j = 0; j < 13; j++) owner[(k * 13 + j) * 4 + ((k + j) % 4)] = 5;
      return { policy: new Float32Array(b.t * 56), value: Float32Array.of(Math.atanh(0.5)), extra: args.aux ? { owner, score: Float32Array.of(10, 3) } : {} };
    };
    const p = new DeepPlayer({ cc, api, engine, search: {}, infer: mock });
    const r = await p.read({ deck, history });
    // 期待する owner: 置いたタイル（置いた順）の断片ごとに、こちらの断片 → WASM の slot
    const board = [];
    for (let t = 0; t < S.sc[api.SC_N]; t++) {
      const [x, y] = api.xyOf(S.tcell[t]), gi = S.tg[t];
      for (let pi = 0; pi < engine.npc[gi]; pi++) board.push([x, y, pi, first + t, engine.gTi[gi], engine.gVi[gi]]);
    }
    out.reads.push({ plies, player: S.sc[api.SC_PL], r, board, slots: board.map(([, , pi, , ti, vi]) => cc.slotOfPiece(ti, vi, pi)) });
  }
} else if (args.cmd === "after") {
  // 手の直後の勝率（readAfter）: 次に引くタイルの種類ごとに網を1回ずつ通し、残り枚数で平均する。終局なら最終得点の勝敗
  out.cases = [];
  const { deck, history, S } = randomGame(args.seed, 999);
  for (const plies of [...args.plies, history.length]) {
    const S2 = engine.newGame(deck);
    for (const m of history.slice(0, plies)) engine.applyMove(S2, ...m);
    let calls = 0;
    const p = new DeepPlayer({ cc, api, engine, search: {}, infer: (b) => { calls++; return { policy: new Float32Array(b.t * 56), value: Float32Array.of(Math.atanh(0.5)) }; } });
    const r = await p.read({ deck, history: history.slice(0, plies), after: true });
    const plain = await p.read({ deck, history: history.slice(0, plies) });
    out.cases.push({ plies, over: !!S2.sc[api.SC_OVER], scores: [S2.sc[api.SC_S0], S2.sc[api.SC_S0 + 1]], next: S2.sc[api.SC_PL], r, plainHasAfter: !!plain && "after" in plain, calls });
  }
}
if (out.maxRows) out.maxRows = maxRows;
console.log(JSON.stringify(out));
