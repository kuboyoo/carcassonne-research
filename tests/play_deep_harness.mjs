// シャラクソンヌ（web/deep/）を node で動かして確かめる（tests/test_play_deep.py から呼ぶ）。
//   node tests/play_deep_harness.mjs '{"cmd":"replay","seeds":[1,2]}'
// 網は使わず、決まった評価（方策は一様、価値は 0）を渡す。結果は JSON で標準出力に出す。
import { createRequire } from "node:module";
import { loadCcarcassonne, TIMEOUT } from "../web/deep/ccarcassonne.mjs";
import { DeepPlayer } from "../web/deep/deep_player.mjs";

const require = createRequire(import.meta.url);
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const args = JSON.parse(process.argv[2]);
const cc = await loadCcarcassonne();
const engine = new api.Engine(data.tables);
let maxRows = 0, evals = 0;  // 網へ一度に渡した局面の数の最大と、評価した局面の数
const infer = (b) => {
  maxRows = Math.max(maxRows, b.n);
  if (b.tokens.length !== b.n * b.t * 88 || b.coords.length !== b.n * b.t * 2 || b.nTokens.length !== b.n || b.globals.length !== b.n * 60) throw new Error("bad batch");
  evals += b.n;
  return { policy: new Float32Array(b.n * b.t * 56), value: new Float32Array(b.n).fill(args.value || 0) };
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
} else if (args.cmd === "joined") {
  // 山札と着手列 [x, y, 種別, 向き, 断片] の局面で、WASM の合法手が JS エンジンと同じか（same）。
  // そのあと、いまのルールでは置けない手 forbidden を1つずつ足した着手列も再生でき、次の局面の合法手が同じか（after）
  const cell = ([x, y, ti, vi, piece]) => [api.cellOf(x, y), engine.vbase[ti] + vi, piece === null ? -1 : piece];
  const same = (history) => {
    const S = engine.newGame(args.deck);
    for (const m of history) engine.applyMove(S, m[0], m[1], m[2]);
    const g = player.position(args.deck, history);
    const theirs = sorted(engine.legalMoves(S).map((m) => player.bridge.toMove(m))), ours = sorted(g.legalMoves());
    g.free();
    return theirs.length === ours.length && theirs.every((m, i) => m === ours[i]);
  };
  const history = args.history.map(cell);
  out.same = same(history);
  out.after = args.forbidden.map((m) => same([...history, cell(m)]));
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
} else if (args.cmd === "reread") {
  // 「深く読む」: 山札の残りが left 枚の局面で、analyze が探索の上位3手（と人の手）だけを読み直して並べ直すか。頼まれなければ late の印だけ付けるか
  out.cases = [];
  for (const seed of args.seeds) {
    const { deck, history: all } = randomGame(seed, 999);
    for (const left of args.left) {
      const history = all.slice(0, all.length - 1 - left), g = player.position(deck, history);
      const stack = g.info().remaining.reduce((a, b) => a + b, 0), legal = g.legalMoves().length;
      g.free();
      if (legal < 5 || stack !== left) continue;
      const key = (o) => [o.cell, o.g, o.piece].join(), keys = (a) => a.map(key), bare = (a) => JSON.stringify(a.map(({ late, reread, ...o }) => o));
      const run = async (played, reread, o) => {
        const e0 = evals, progress = [];
        const r = await player.analyze({ deck, history, played, seed: 1, reread }, { maxSims: 50, maxMs: 1e9, onProgress: (p) => { if (p.total) progress.push(p); }, ...o });
        return { opts: r, evals: evals - e0, progress };
      };
      const off = await run(null, true, {}), shallow = await run(null, false, { rereadSims: 50 }), on = await run(null, true, { rereadSims: 50 });
      const mine = off.opts[4], withMine = await run([mine.cell, mine.g, mine.piece], true, { rereadSims: 50 });
      // 浅い探索で1度も訪れなかった人の手も読み直して4番目に置く（2026-12-09 Codex の指摘）
      const S = engine.newGame(deck);
      for (const m of history) engine.applyMove(S, ...m);
      const seen = new Set(off.opts.map(key)), cold = engine.legalMoves(S).find((m) => !seen.has([m[0], m[1], m[2]].join()));
      const withCold = cold ? await run([cold[0], cold[1], cold[2]], true, { rereadSims: 50 }) : null;
      const top = on.opts.slice(0, 3), last = on.progress[on.progress.length - 1];
      out.cases.push({
        seed, left, moreEvals: on.evals > off.evals, evenMore: withMine.evals > on.evals,
        offPlain: off.opts.every((o) => !("late" in o) && !("reread" in o)),
        shallowSame: bare(shallow.opts) === bare(off.opts) && shallow.evals === off.evals, shallowLate: shallow.opts.every((o) => o.late === true && !o.reread),
        onMarked: on.opts.every((o) => o.reread === true && !o.late), same: bare(on.opts) === bare(off.opts),
        progress: on.progress.length, progressGrows: on.progress.every((p, i) => i === 0 || p.evals > on.progress[i - 1].evals),
        progressEnds: !!last && last.evals === on.evals - off.evals && last.total >= last.evals,
        sameTop: keys(top).sort().join("|") === keys(off.opts.slice(0, 3)).sort().join("|"),
        sameRest: keys(on.opts.slice(3)).join("|") === keys(off.opts.slice(3)).join("|"),
        topSorted: top.every((o, i) => i === 0 || o.diff <= top[i - 1].diff),
        topDiffs: top.map((o) => o.diff), restDiffs: on.opts.slice(3).map((o) => o.diff),
        mineFourth: key(withMine.opts[3]) === key(mine), mineDiff: withMine.opts[3].diff,
        mineTop: keys(withMine.opts.slice(0, 3)).join("|") === keys(top).join("|"),
        mineRest: keys(withMine.opts.slice(4)).join("|") === keys(off.opts.filter((o) => key(o) !== key(mine)).slice(3)).join("|"),
        coldFourth: !cold || (key(withCold.opts[3]) === [cold[0], cold[1], cold[2]].join() && Number.isFinite(withCold.opts[3].diff) && withCold.opts[3].visits === 0),
        hasCold: !!cold,
      });
    }
  }
} else if (args.cmd === "solve") {
  // おすすめの手の読み切り: 山札の残りが left 枚の局面（手番に合法手が2つ以上）で、analyze が読み切りの2手だけを返すか
  out.cases = [];
  for (const seed of args.seeds) {
    const { deck, history: all } = randomGame(seed, 999);
    for (const left of args.left) {
      const history = all.slice(0, all.length - 1 - left), g = player.position(deck, history), S = engine.newGame(deck);
      for (const m of history) engine.applyMove(S, ...m);
      const legal = engine.legalMoves(S), info = g.info(), stack = info.remaining.reduce((a, b) => a + b, 0);
      if (legal.length < 2 || stack !== left) { g.free(); continue; }
      const key = (m) => [m.cell ?? m[0], m.g ?? m[1], m.piece ?? m[2]].join();
      const wins = legal.map((m) => cc.solve(g, { moves: [player.bridge.toMove(m)], scoreDiff: false }).winProb);
      const worst = legal[wins.indexOf(Math.min(...wins))];
      const opts = await player.analyze({ deck, history, played: worst, seed: 1 }, { maxSims: 50, maxMs: 1e9, solveMs: 60000 });
      const hint = await player.analyze({ deck, history, seed: 1 }, { maxSims: 50, maxMs: 1e9, solveMs: 60000 });
      const off = await player.analyze({ deck, history, played: worst, seed: 1 }, { maxSims: 50, maxMs: 1e9 });
      const mine = opts.find((o) => key(o) === key(worst));
      // 時間切れ: 最善手の読み切り（slow "best"）か人の手の読み切り（"mine"）が TIMEOUT なら、読み切りの手は1つも返さず探索で出す
      const timedOut = {};
      for (const slow of ["best", "mine"]) {
        const solve = (game, o = {}) => ((o.moves || []).length ? slow === "mine" : slow === "best")
          ? { status: TIMEOUT, bestMove: -1, winProb: NaN, expectedScoreDiff: NaN } : cc.solve(game, o);
        const p = new DeepPlayer({ cc: { ...cc, solve }, api, engine, search: args.search || {}, infer });
        const r = await p.analyze({ deck, history, played: worst, seed: 1 }, { maxSims: 50, maxMs: 1e9, solveMs: 60000 });
        timedOut[slow] = { exact: r.some((o) => o.exact), finite: r.every((o) => Number.isFinite(o.diff)), n: r.length };
      }
      out.cases.push({
        seed, left, timedOut, twoSolves: key(worst) !== key(opts[0]), n: opts.length, hintN: hint.length, exact: opts.every((o) => o.exact === true), offExact: off.some((o) => o.exact),
        bestWin: opts[0].win, maxWin: Math.max(...wins), mineWin: mine ? mine.win : null, minWin: Math.min(...wins),
        legalBest: legal.some((m) => key(m) === key(opts[0])), diff: opts.map((o) => o.diff), keys: Object.keys(opts[0]).sort(),
      });
      g.free();
    }
  }
} else if (args.cmd === "solveSnapshot") {
  // 読み切りの値そのもの: Python の Game.snapshot() のバイト列（base64）から局面を作って読み切る
  const g = cc.Game.fromSnapshot(new Uint8Array(Buffer.from(args.snapshot, "base64")));
  const r = cc.solve(g, { scoreDiff: true });
  out.solved = { status: r.status, bestMove: r.bestMove, winProb: r.winProb, expectedScoreDiff: r.expectedScoreDiff };
  g.free();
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
