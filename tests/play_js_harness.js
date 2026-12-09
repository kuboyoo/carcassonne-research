// tests/test_play_js.py から node で呼ぶ検証用スクリプト（公開ページ docs/ の JavaScript を読み込む）。
//
//   node tests/play_js_harness.js '{"cmd": "games", "seeds": [1, 2]}'
//
// games:  ランダムに指した対局の毎手の記録（合法手・着手・着手後の得点など・着手前の特徴量）
// search: 局面を少し進めてから探索し、返した手が合法か
// match:  ブラウザ版のAI同士の対局結果
// record: ランダムに指した対局の棋譜（公開ページが研究用に書き出す形。human_games.py が読む）
// ntv:    ランダムに進めた局面で、候補手ごとの「次のタイルで平均した評価値」（返し手あり・なし）
// replay: 棋譜（records）を再生ページの仕組み（LOCAL_API の /api/replay）で開き、途中と最後の盤・得点
// endgame: ランダムに残り bag 枚まで進めた局面で、終盤の厳密解（endgameBest）の手と値・かかった時間
// move:   山札と着手列 [x, y, 種別, 向き, 断片] の局面で、ブラウザ版のAIが選ぶ手
// legal:  山札と着手列 [x, y, 種別, 向き, 断片] の局面の合法手
// copy:   局面の写し（copyInto。盤は置いたマスだけ書き直す）が、深い局面・浅い局面のどちらからでも元と同じになるか
// review: 初心者モードで対局（ランダムに指し、途中で待ったを1回）して終局まで進め、終局の振り返り（view.review）と各手の手番
// nnue:   NNUE 風の評価（args.nn のJSONファイル）で、ランダムに進めた局面の評価値（両視点）と選び直しの値
// egcap:  時間の上限つきの終盤読み切り（endgameBest の budgetMs）が、時間切れでも合法な手を返すか
// edit:   対局の入力（LOCAL_API の /api/edit_*）で棋譜（record）を一手ずつ並べ直し、途中の待った・入力の続き・振り返りの再生を確かめる
// why:    最強設定の解析で選んだ手を指しながら、各手の理由（moveWhy）と、その手で実際に入った点（自分・相手）
"use strict";
const path = require("path");
const DOCS = path.join(__dirname, "..", "docs");
const C = require(path.join(DOCS, "carcassonne_engine.js"));
const DATA = require(path.join(DOCS, "play_data.js"));
const { aiMove, gameRecord, moveWhy, analyzeMoves } = require(path.join(DOCS, "play_local.js"));

const eng = new C.Engine(DATA.tables);
const args = JSON.parse(process.argv[2]);

function snap(S) {
  const sc = S.sc;
  return {
    scores: [sc[C.SC_S0], sc[C.SC_S0 + 1]],
    supply: [sc[C.SC_SUP0], sc[C.SC_SUP0 + 1]],
    over: !!sc[C.SC_OVER],
    player: sc[C.SC_PL],
    cur: sc[C.SC_CUR],
    disc: sc[C.SC_DISC],
  };
}
const mv = m => { const [x, y] = C.xyOf(m[0]); return [x, y, eng.gTi[m[1]], eng.gVi[m[1]], m[2] < 0 ? null : m[2]]; };

if (args.cmd === "games") {
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const deck = eng.shuffledDeck(seed);
    const S = eng.newGame(deck);
    const steps = [];
    const f = new Float64Array(C.NF);
    while (!S.sc[C.SC_OVER]) {
      const legal = eng.legalMoves(S).map(mv);
      // 置ける場所の列挙の順番（ロールアウトの乱数がどの手を選ぶかに効く。Python の gen_placements と同じ順か）
      const k = eng.genPlacements(S, S.sc[C.SC_CUR], false);
      const order = [];
      for (let q = 0; q < k; q++) { const [x, y] = C.xyOf(eng.outCell[q]); order.push([x, y, eng.gVi[eng.outG[q]]]); }
      eng.features(S, S.sc[C.SC_PL], f);
      const feats = Array.from(f);
      const m = eng.randomMove(S, args.meeple_prob ?? 0.5);
      eng.applyMove(S, m[0], m[1], m[2]);
      steps.push({ legal, order, move: mv(m), snap: snap(S), projected: eng.projected(S), feats });
    }
    out.push({ seed, deck, start: snap(eng.newGame(deck)), steps });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "record") {
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const deck = eng.shuffledDeck(seed);
    const S = eng.newGame(deck);
    const history = [];
    while (!S.sc[C.SC_OVER]) {
      const m = eng.randomMove(S, 0.5);
      eng.applyMove(S, m[0], m[1], m[2]);
      history.push(m);
    }
    out.push(gameRecord(C, eng, DATA, { S, deck, history, human_seat: seed % 2, level: "strong", coach: false, hints: 0, undos: 1 }));
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "replay") {
  // 画面用の部分（LOCAL_API）は、ブラウザに似せた入れ物の中で読み込む
  const vm = require("vm"), fs = require("fs");
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  (async () => {
    const out = [];
    for (const rec of args.records) {
      try {
        const v0 = await LOCAL_API("/api/replay", { record: rec, ply: args.ply });
        const va = args.analyze ? await LOCAL_API("/api/replay_analyze", { ply: args.ply }) : null;
        const v1 = await LOCAL_API("/api/replay_goto", { ply: 9999 });
        out.push({ mid: { board: v0.board.length, replay: v0.replay, over: v0.over, placements: v0.placements.length },
          discardNotes: v0.events.filter(e => e.text.includes("置ける場所が無いので捨て")).map(e => [e.player, e.text]),
          end: { scores: v1.scores, over: v1.over, total: v1.replay.total, curve: v1.replay.curve },
          analysis: va && { a: va.replay.analysis, coach: va.last_coach } });
      } catch (e) { out.push({ error: e.message }); }
    }
    const closed = await LOCAL_API("/api/replay_close", {});
    console.log(JSON.stringify({ out, closed }));
  })();
} else if (args.cmd === "breakdown") {
  // 勝敗の内訳（/api/replay_breakdown）を全部の手の採点が済むまで呼び、進み具合の回数と結果
  const vm = require("vm"), fs = require("fs");
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  (async () => {
    const out = [];
    for (const rec of args.records) {
      const v = await LOCAL_API("/api/replay", { record: rec, ply: 0 });
      let st, steps = 0;
      do { st = await LOCAL_API("/api/replay_breakdown", {}); steps++; } while (!st.result && !st.unavailable && steps < 500);
      out.push({ complete: v.replay.complete, steps, st });
    }
    console.log(JSON.stringify(out));
  })();
} else if (args.cmd === "bdfixed") {
  // 勝敗の内訳の採点がいつも同じ採点役（moveValues）か: 内訳を2回出す（2回目は先に1手ごとのAIの評価を乱数の種を変えて
  // 何手か出してから）。最後の手の採点（指した手 a・一番良い手 v）と、その手で終局した実際の点差（手番側視点）も返す
  const vm = require("vm"), fs = require("fs");
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  const { moveValues } = require(path.join(DOCS, "play_local.js"));
  (async () => {
    const rec = args.record, results = [];
    for (const pre of [[], args.analyzeFirst || []]) {
      await LOCAL_API("/api/replay", { record: rec, ply: 0 });
      for (const ply of pre) await LOCAL_API("/api/replay_analyze", { ply });
      let st, steps = 0;
      do { st = await LOCAL_API("/api/replay_breakdown", {}); steps++; } while (!st.result && !st.unavailable && steps < 500);
      results.push(st.result);
    }
    const S = eng.newGame(rec.deck), plays = [];
    for (const [x, y, v, p] of rec.moves) { const cell = C.cellOf(x, y), g = eng.vbase[S.sc[C.SC_CUR]] + v, pc = p === null || p < 0 ? -1 : p; plays.push([cell, g, pc]); eng.applyMove(S, cell, g, pc); }
    // 採点役を直接呼んだ各手のミス（手番側が失った点）の合計。内訳の「人のミス」「相手のミス」と一致するはず
    const W = eng.newGame(rec.deck), h = rec.human_seat === 1 ? 1 : 0, loss = [0, 0];
    let last = null, mover = 0;
    for (const m of plays) {
      mover = W.sc[C.SC_PL];
      last = moveValues(eng, DATA, W, m);
      if (last.v !== null && last.a !== null) loss[mover === h ? 0 : 1] += last.v - last.a;
      eng.applyMove(W, m[0], m[1], m[2]);
    }
    const margin = S.sc[C.SC_S0 + mover] - S.sc[C.SC_S0 + 1 - mover];
    console.log(JSON.stringify({ results, last, margin, lossMe: Math.round(loss[0] * 10) / 10, lossOp: Math.round(loss[1] * 10) / 10 }));
  })();
} else if (args.cmd === "review") {
  const vm = require("vm"), fs = require("fs");
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  (async () => {
    let v = await LOCAL_API("/api/new", { seed: args.seed, human_seat: args.seat, level: "greedy", name: "", coach: true });
    let k = 0;
    while (!v.over) {
      const p = v.placements[(k * 7) % v.placements.length];
      v = await LOCAL_API("/api/move", { x: p.x, y: p.y, variant: p.v, piece: null });
      k++;
      if (k === args.undoAt) v = await LOCAL_API("/api/undo", {});
    }
    const S = eng.newGame(v.record.deck), who = [];
    for (const [x, y, v2, p] of v.record.moves) {
      who.push(S.sc[C.SC_PL]);
      const cell = C.cellOf(x, y), g = eng.vbase[S.sc[C.SC_CUR]] + v2;
      eng.applyMove(S, cell, g, p === null ? -1 : p);
    }
    console.log(JSON.stringify({ review: v.review, who, human_seat: v.human_seat }));
  })();
} else if (args.cmd === "resign") {
  // 投了: 自分の手を args.moves 手指してから投了し、そのあとの画面・棋譜・再生・開き直し（localStorage）を返す
  const vm = require("vm"), fs = require("fs");
  const store = {};
  const localStorage = { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
  const load = () => {
    const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout, localStorage };
    box.self = box;
    vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
    return box.LOCAL_API;
  };
  const LOCAL_API = load();
  (async () => {
    let v = await LOCAL_API("/api/new", { seed: args.seed, human_seat: args.seat, level: "greedy", name: "", coach: true });
    for (let k = 0; k < args.moves; k++) {
      const p = v.placements[(k * 5) % v.placements.length];
      v = await LOCAL_API("/api/move", { x: p.x, y: p.y, variant: p.v, piece: null });
    }
    const before = { player: v.player, over: v.over };
    const r = await LOCAL_API("/api/resign", {});
    const errs = [];
    for (const [pth, body] of [["/api/resign", {}], ["/api/undo", {}], ["/api/hint", {}], ["/api/move", { x: 0, y: 1, variant: 0, piece: null }]]) {
      try { await LOCAL_API(pth, body); errs.push(null); } catch (e) { errs.push(e.message); }
    }
    const reopened = await load()("/api/state");  // ページを開き直したとき（このブラウザに残した対局）
    const rp = await LOCAL_API("/api/replay", { record: r.record, ply: 9999 });
    console.log(JSON.stringify({ before, view: { over: r.over, resigned: r.resigned, placements: r.placements.length, current: r.current, can_undo: r.can_undo, review: r.review, events: r.events.slice(-1) },
      record: r.record, errs, reopened: { over: reopened.over, resigned: reopened.resigned, moves: reopened.record && reopened.record.moves.length },
      replay: { over: rp.over, resigned: rp.replay.resigned, ply: rp.replay.ply, total: rp.replay.total } }));
  })();
} else if (args.cmd === "predraw") {
  // predraw: やさしいAIと終局まで指し、自分の手の直後（AIの番）の view.next と、AIの手のあとに配られた自分のタイルを集める
  const vm = require("vm"), fs = require("fs");
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  const steps = [];
  let interim = null;
  box.onInterimState = v => { interim = v; };
  (async () => {
    let v = await LOCAL_API("/api/new", { seed: args.seed, human_seat: args.seat, level: "greedy", name: "", coach: false });
    let k = 0;
    while (!v.over) {
      const p = v.placements[(k * 5) % v.placements.length];
      interim = null;
      v = await LOCAL_API("/api/move", { x: p.x, y: p.y, variant: p.v, piece: null });
      steps.push({ next: interim && interim.next, nextRem: interim && interim.next !== null ? interim.remaining[interim.next] : null,
        cur: v.current, over: v.over, discardNote: v.events.some(e => e.text.startsWith("先引きしたタイル")), afterNext: v.next });
      k++;
    }
    console.log(JSON.stringify({ steps }));
  })();
} else if (args.cmd === "edit") {
  const vm = require("vm"), fs = require("fs");
  const mem = {};
  const box = { Carcassonne: C, PLAY_DATA: DATA, document: {}, console, setTimeout,
    localStorage: { getItem: k => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); }, removeItem: k => { delete mem[k]; } } };
  box.self = box;
  vm.runInNewContext(fs.readFileSync(path.join(DOCS, "play_local.js"), "utf8"), box);
  const LOCAL_API = box.LOCAL_API;
  (async () => {
    const rec = args.record, out = { errors: [] };
    let v = await LOCAL_API("/api/edit_new", { resume: false });
    out.start = { pick: v.edit.pick, current: v.current, placements: v.placements.length, left: v.deck_left };
    // 選ぶ前に置こうとすると断る
    try { await LOCAL_API("/api/move", { x: 1, y: 0, variant: 0, piece: null }); } catch (e) { out.errors.push(e.message); }
    const n = Math.min(rec.moves.length, args.n || rec.moves.length);
    // 入力の途中でページを開き直した（resume）ことにする手数
    const S = eng.newGame(rec.deck);
    for (let k = 0; k < n; k++) {
      const t = S.sc[C.SC_CUR];
      v = await LOCAL_API("/api/edit_pick", { tile: t });
      if (v.current !== t || v.edit.pick) throw new Error("pick failed at " + k);
      const [x, y, vi, p] = rec.moves[k];
      v = await LOCAL_API("/api/move", { x, y, variant: vi, piece: p === null || p < 0 ? null : p });
      eng.applyMove(S, C.cellOf(x, y), eng.vbase[t] + vi, p === null || p < 0 ? -1 : p);
      if (k === 4) {  // 1手戻して、同じ手を置き直す（タイルは選んだまま）
        v = await LOCAL_API("/api/undo", {});
        out.undo = { ply: v.edit.ply, pick: v.edit.pick, current: v.current };
        v = await LOCAL_API("/api/move", { x, y, variant: vi, piece: p === null || p < 0 ? null : p });
      }
      if (k === args.resumeAt) {
        await LOCAL_API("/api/edit_close", {});
        v = await LOCAL_API("/api/edit_new", { resume: true });
        out.resumed = { ply: v.edit.ply, scores: v.scores };
      }
    }
    out.end = { scores: v.scores, over: v.over, ply: v.edit.ply, pick: v.edit.pick, events: v.events.map(e => e.text), want: [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]] };
    // 選べないタイル（もう残っていない）
    const gone = LIB_GONE(rec.deck, n, v.remaining);
    if (gone !== null && !v.over) { try { await LOCAL_API("/api/edit_pick", { tile: gone }); } catch (e) { out.errors.push(e.message); } }
    const r = await LOCAL_API("/api/edit_record", {});
    out.record = { moves: r.moves, deckHead: r.deck.slice(0, n), ava: r.ai_vs_ai, entered: r.entered, human_seat: r.human_seat };
    const rv = await LOCAL_API("/api/replay", { record: r, ply: 9999 });
    out.replay = { total: rv.replay.total, scores: rv.scores, ava: rv.replay.ava };
    const back = await LOCAL_API("/api/replay_close", {});
    out.back = back && back.edit ? back.edit.ply : null;
    const closed = await LOCAL_API("/api/edit_close", {});
    out.closed = closed;
    console.log(JSON.stringify(out));
  })().catch(e => { console.log(JSON.stringify({ fatal: e.message })); });
  // 残りが0枚のタイル（選べない）
  function LIB_GONE(deck, n, remaining) { const i = remaining.findIndex(c => c === 0); return i < 0 ? null : i; }
} else if (args.cmd === "ntv") {
  const out = [];
  const w = Float64Array.from(DATA.eval.w);
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const deck = eng.shuffledDeck(seed);
    const S = eng.newGame(deck);
    const history = [];
    for (let i = 0; i < args.plies && !S.sc[C.SC_OVER]; i++) {
      const m = eng.randomMove(S, 0.5);
      history.push(mv(m));
      eng.applyMove(S, m[0], m[1], m[2]);
    }
    if (S.sc[C.SC_OVER]) continue;
    const cands = eng.legalMoves(S).slice(0, 4);
    out.push({ deck, history, cands, plain: eng.nextTileValue(S, cands, w, 0), reply: eng.nextTileValue(S, cands, w, 1), reply2: eng.nextTileValue(S, cands.slice(0, 2), w, 2, 2), reply3: eng.nextTileValue(S, cands.slice(0, 2), w, 3, 1, 1, 2), reply3all: eng.nextTileValue(S, cands.slice(0, 1), w, 3, 1, 1, 0) });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "nnue") {
  const raw = JSON.parse(require("fs").readFileSync(args.nn, "utf8"));
  const nn = { H: raw.H, H2: raw.H2, E: Float64Array.from(raw.E), b0: Float64Array.from(raw.b0), W1: Float64Array.from(raw.W1), b1: Float64Array.from(raw.b1), w2: Float64Array.from(raw.w2), b2: raw.b2 };
  const w = Float64Array.from(raw.lin), fbuf = new Float64Array(C.NF || 38);
  eng.nn = nn;
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const deck = eng.shuffledDeck(seed);
    const S = eng.newGame(deck);
    const history = [], vals = [], both = [];
    for (let i = 0; i < args.plies && !S.sc[C.SC_OVER]; i++) {
      vals.push([eng.nnueValue(S, 0, w, fbuf), eng.nnueValue(S, 1, w, fbuf)]);
      both.push(eng.nnueBoth(S, w, fbuf));
      const m = eng.randomMove(S, 0.6);
      history.push(mv(m));
      eng.applyMove(S, m[0], m[1], m[2]);
    }
    const cands = S.sc[C.SC_OVER] ? [] : eng.legalMoves(S).slice(0, 2);
    const reply2 = cands.length ? eng.nextTileValue(S, cands, w, 2, 2) : [];
    // 探索（選び直しつき）が NNUE 風の評価で合法な手を返す
    let legal = true;
    if (!S.sc[C.SC_OVER]) {
      const m = eng.search(S, { sims: 200, c: 0.5, scale: 30, meepleProb: 0.3, w, nn, rsel: 0.5, rk: 6, rr: 2, rb: 1 });
      legal = eng.legalMoves(S).some(x => x[0] === m[0] && x[1] === m[1] && x[2] === m[2]);
    }
    out.push({ deck, history, vals, both, cands, reply2, legal });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "endgame") {
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const deck = eng.shuffledDeck(seed);
    const S = eng.newGame(deck);
    const history = [];
    while (!S.sc[C.SC_OVER] && eng.bagLeft(S) > args.bag) {
      const m = eng.randomMove(S, 0.5);
      history.push(mv(m));
      eng.applyMove(S, m[0], m[1], m[2]);
    }
    if (S.sc[C.SC_OVER]) continue;
    const prefer = eng.legalMoves(S)[0];
    const t = Date.now();
    const [m, v] = eng.endgameBest(S, prefer);
    out.push({ deck, history, prefer, move: m, value: v, ms: Date.now() - t });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "search") {
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const S = eng.newGame(eng.shuffledDeck(seed));
    eng.rollout(S, 0.3, args.plies, null);
    if (S.sc[C.SC_OVER]) continue;
    const legal = new Set(eng.legalMoves(S).map(m => m.join(",")));
    const t = Date.now();
    const m = aiMove(eng, DATA, S, args.level, seed);
    out.push({ legal: legal.has(m.join(",")), ms: Date.now() - t });
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "match") {
  // args.a / args.b: 強さ。席を入れ替えて各シード2局
  const res = [];
  for (const seed of args.seeds) {
    for (const aSeat of [0, 1]) {
      const S = eng.newGame(eng.shuffledDeck(seed));
      let ply = 0;
      while (!S.sc[C.SC_OVER]) {
        const level = S.sc[C.SC_PL] === aSeat ? args.a : args.b;
        const m = aiMove(eng, DATA, S, level, seed * 1000 + ply++);
        eng.applyMove(S, m[0], m[1], m[2]);
      }
      const s = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
      res.push({ seed, a_seat: aSeat, diff_a: s[aSeat] - s[1 - aSeat] });
    }
  }
  console.log(JSON.stringify(res));
} else if (args.cmd === "move") {
  const S = eng.newGame(args.deck);
  for (const [x, y, ti, vi, piece] of args.history) eng.applyMove(S, C.cellOf(x, y), eng.vbase[ti] + vi, piece === null ? -1 : piece);
  console.log(JSON.stringify(mv(aiMove(eng, DATA, S, args.level, args.seed))));
} else if (args.cmd === "legal") {
  const S = eng.newGame(args.deck);
  for (const [x, y, ti, vi, piece] of args.history) eng.applyMove(S, C.cellOf(x, y), eng.vbase[ti] + vi, piece === null ? -1 : piece);
  console.log(JSON.stringify(eng.legalMoves(S).map(mv)));
} else if (args.cmd === "copy") {
  const KEYS = ["grid", "tg", "tcell", "parent", "kind", "opn", "pen", "t0", "t1", "t2", "meep", "sc", "deck", "fr", "fp"];
  const same = (a, b) => KEYS.every(k => a[k].length === b[k].length && a[k].every((v, i) => v === b[k][i]));
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const S = eng.newGame(eng.shuffledDeck(seed));
    const snaps = [C.copyState(S)];
    while (!S.sc[C.SC_OVER]) { const m = eng.randomMove(S, 0.5); eng.applyMove(S, m[0], m[1], m[2]); snaps.push(C.copyState(S)); }
    // 作業用の局面に、深い局面と浅い局面を順不同に写す（探索・読み切りと同じ使い方）
    const W = C.makeState(eng.P);
    let ok = true;
    for (let i = 0; i < 200; i++) {
      const src = snaps[eng.rng.randint(0, snaps.length)];
      C.copyInto(W, src);
      if (!same(W, src)) ok = false;
      if (!src.sc[C.SC_OVER]) { const m = eng.randomMove(W, 0.5); eng.applyMove(W, m[0], m[1], m[2]); } // 写した後に進めても次の写しに残らない
    }
    out.push(ok);
  }
  console.log(JSON.stringify(out));
} else if (args.cmd === "egcap") {
  const out = [];
  for (const seed of args.seeds) {
    eng.rng.seed(seed);
    const S = eng.newGame(eng.shuffledDeck(seed));
    while (!S.sc[C.SC_OVER] && eng.bagLeft(S) > 3) { const m = eng.randomMove(S, 0.5); eng.applyMove(S, m[0], m[1], m[2]); }
    if (S.sc[C.SC_OVER]) continue;
    const legal = new Set(eng.legalMoves(S).map(m => m.join(",")));
    const prefer = eng.legalMoves(S).slice(-1)[0];
    const t = Date.now();
    const [m] = eng.endgameBest(S, prefer, args.budget);
    out.push({ legal: legal.has(m.join(",")), timedOut: eng.egTimedOut, ms: Date.now() - t });
  }
  console.log(JSON.stringify(out));
}
if (args.cmd === "why") {
  const out = [];
  for (const seed of args.seeds) {
    const S = eng.newGame(eng.shuffledDeck(seed));
    for (let k = 0; !S.sc[C.SC_OVER] && k < args.plies; k++) {
      const opts = analyzeMoves(eng, DATA, S, seed * 1000 + k), b = opts[0], me = S.sc[C.SC_PL];
      const why = moveWhy(eng, C, S, opts, [b.cell, b.g, b.piece]);
      const missing = moveWhy(eng, C, S, opts, [-1, b.g, b.piece]);  // 候補に無い手には理由を出さない
      const before = [S.sc[C.SC_S0 + me], S.sc[C.SC_S0 + 1 - me]];
      eng.applyMove(S, b.cell, b.g, b.piece);
      out.push({ why, missing, gain: S.sc[C.SC_S0 + me] - before[0], opp: S.sc[C.SC_S0 + 1 - me] - before[1], piece: b.piece });
    }
  }
  console.log(JSON.stringify(out));
}
