// シャラクソンヌの1手（docs/PLAY_DEEP.md）。局面・探索は ccarcassonne の WASM、網の計算は呼び出し側が渡す infer が行う。
// ブラウザ（deep_worker.js）と node（tests/play_deep_harness.mjs）の両方から使うので、画面や網の読み込みはここに入れない。
import { TIMEOUT } from "./ccarcassonne.mjs";
import { ResearchBridge } from "./research.mjs";

export class DeepPlayer {
  // cc: loadCcarcassonne() の戻り値、api・engine: carcassonne_engine.js のモジュールと Engine、
  // search: 探索の設定（model.json の search）、
  // infer({ n, t, tokens, coords, nTokens, globals }) → { policy [n,t,56], value [n] }（網の生の出力。Promise でもよい）
  constructor({ cc, api, engine, search, infer }) {
    this.cc = cc;
    this.api = api;
    this.engine = engine;
    this.infer = infer;
    this.bridge = new ResearchBridge(cc, api, engine);
    this.session = new cc.SearchSession({ slots: 1, ...search });
    this.rows = search.leafBatch || 8;  // 網へ一度に渡す局面の数の上限
    this.tokenMultiple = search.tokenMultiple || 32;
  }

  // 束を網で評価する。根の全合法手の評価では束が数百局面になるので、rows 局面ずつに分けて渡す
  // （大きい束は GPU のバッファの上限を超え、形の種類が増えるほど GPU のメモリも増えるため）
  async evaluate(b) {
    const { n, t } = b, policy = new Float32Array(n * t * 56), value = new Float32Array(n);
    for (let i = 0; i < n; i += this.rows) {
      const j = Math.min(n, i + this.rows);
      const out = await this.infer({
        n: j - i, t, tokens: b.tokens.subarray(i * t * 88, j * t * 88), coords: b.coords.subarray(i * t * 2, j * t * 2),
        nTokens: b.nTokens.subarray(i, j), globals: b.globals.subarray(i * 60, j * 60),
      });
      policy.set(out.policy, i * t * 56);
      value.set(out.value, i);
    }
    return { policy, value };
  }

  // 山札と着手列（このサイトの形 [マス, 向きID, 断片]）から、WASM の局面を作る。使い終えたら free() する
  // drawLast が false なら、最後の手のあとのタイルは引かない（次に引くタイルを決める前の局面。readAfter が使う）
  position(deck, history, { drawLast = true } = {}) {
    const { cc, api, engine, bridge } = this;
    const S = engine.newGame(deck), g = new cc.Game();
    let drawn = 0;
    const draw = () => {
      for (const type of bridge.drawsSince(S, drawn)) if (g.phase === 0) g.draw(type);
      drawn = S.sc[api.SC_DRAW];
    };
    draw();
    for (let k = 0; k < history.length; k++) {
      const m = history[k];
      g.applyTrusted(bridge.toMove(m));  // JS エンジンが通した手をそのまま置く（古い棋譜には、いまのルールでは置けない農民の手がありうる）
      engine.applyMove(S, m[0], m[1], m[2]);
      if (drawLast || k < history.length - 1) draw();
    }
    return g;
  }

  // 局面の読み（探索なしで網を1回だけ通す）。対戦ページの「AIの読み」に出す（docs/PLAY_DEEP.md「AIの読み」）。
  // 網の出力の value（勝敗）に加え、網が補助の出力を持っていれば、その分も返す（無ければ null）:
  //   owner [1,t,13,4] の logit（観測と同じトークン順。13 は 辺4→半辺8→修道院1、4 は 誰もいない／自分／相手／両方）
  //   score [1,2]（最終得点の予測。自分・相手）か [1]（自分から見た点差）
  // 返り値は手番に依らない「先手・後手」の向き:
  //   { player: 手番, win: 先手の勝率 [0,1], diff: 予測点差（先手 − 後手）| null, score: [先手, 後手] | null,
  //     owner: [[x, y, 断片, [誰もいない, 先手, 後手, 両方] の確率], ...] | null }。終局した局面は null
  //   （after を頼んだときは、終局でも { win: 終局の勝敗, after, over: true } を返す）。
  // after が true なら、最後の手の直後の先手の勝率（readAfter、次に引くタイルで平均）も after に入れる（無ければ after は null）。
  async read({ deck, history, after = false }) {
    const r = await this.readNow({ deck, history });
    if (!after) return r;
    const a = await this.readAfter({ deck, history });
    return r ? { ...r, after: a } : a === null ? null : { player: null, win: a, diff: null, score: null, owner: null, after: a, over: true };
  }

  async readNow({ deck, history }) {
    const { cc, engine } = this, g = this.position(deck, history), ob = new cc.Observer();
    try {
      const info = g.info();
      if (info.phase === 2) return null;  // 終局（OVER）
      const v = ob.encode(g, 0, this.tokenMultiple), t = v.t;
      const out = await this.infer({ n: 1, t, tokens: v.tokens, coords: v.coords, nTokens: v.nTokens, globals: v.globals });
      const nTokens = v.nTokens[0];
      const me = info.player, seat = (a, b) => (me === 0 ? [a, b] : [b, a]);  // 自分・相手 → 先手・後手
      const value = ob.postprocess(out.policy, out.value).values[0];  // 手番側から見た [-1, 1]
      const r = { player: me, win: me === 0 ? (1 + value) / 2 : (1 - value) / 2, diff: null, score: null, owner: null };
      const extra = out.extra || {};
      const score = extra.score || extra.final_scores || extra.score_diff || null;
      if (score && score.length === 2) {
        r.score = seat(score[0], score[1]);
        r.diff = r.score[0] - r.score[1];
      } else if (score && score.length === 1) r.diff = me === 0 ? score[0] : -score[0];
      const owner = extra.owner || extra.ownership || extra.aux_owner || null;
      if (owner && owner.length === t * 13 * 4) {
        const tiles = g.tiles(), nTiles = tiles.length / 4, first = nTokens - nTiles;  // タイルのトークンは frontier の後に置いた順
        r.owner = [];
        for (let i = 0; i < nTiles; i++) {
          const [x, y, type, rot] = tiles.subarray(i * 4, i * 4 + 4), gi = engine.vbase[type] + rot;
          for (let pi = 0; pi < engine.npc[gi]; pi++) {
            const slot = cc.slotOfPiece(type, rot, pi);  // 1〜13（0 は無し）
            if (slot < 1) continue;
            const at = ((first + i) * 13 + slot - 1) * 4, l = owner.subarray(at, at + 4), mx = Math.max(...l);
            const e = Array.from(l, (z) => Math.exp(z - mx)), sum = e[0] + e[1] + e[2] + e[3];
            const [none, mine, theirs, both] = e.map((z) => z / sum), [p0, p1] = seat(mine, theirs);
            r.owner.push([x, y, pi, [none, p0, p1, both]]);
          }
        }
      }
      return r;
    } finally {
      ob.free();
      g.free();
    }
  }

  // 最後の手を指した直後の先手の勝率を、次に引くタイルの全種類で平均して出す（山札の残り枚数で重みづけ。置けずに捨てる種類は除く）。
  // 手の良し悪しを「手の前の勝率」と比べるときに、相手が次に引くタイルの運を混ぜないため（チャンス節点の期待値）。
  // 終局していれば最終得点の勝敗（1・0・0.5）。着手が無ければ null。
  async readAfter({ deck, history }) {
    if (!history.length) return null;
    const { cc } = this, g = this.position(deck, history, { drawLast: false });
    try {
      const info = g.info();
      if (info.phase === 2) return info.scores[0] > info.scores[1] ? 1 : info.scores[0] < info.scores[1] ? 0 : 0.5;
      let sum = 0, weight = 0;
      for (let type = 0; type < info.remaining.length; type++) {
        if (!info.remaining[type]) continue;
        const c = g.copy(), ob = new cc.Observer();
        try {
          if (!c.draw(type)) continue;  // 置けないので捨てる種類（ほぼ無い）
          const me = c.info().player, v = ob.encode(c, 0, this.tokenMultiple);
          const out = await this.infer({ n: 1, t: v.t, tokens: v.tokens, coords: v.coords, nTokens: v.nTokens, globals: v.globals });
          const value = ob.postprocess(out.policy, out.value).values[0];
          sum += info.remaining[type] * (me === 0 ? (1 + value) / 2 : (1 - value) / 2);
          weight += info.remaining[type];
        } finally {
          ob.free();
          c.free();
        }
      }
      return weight ? sum / weight : null;
    } finally {
      g.free();
    }
  }

  // 候補手ごとの評価（対戦ページのヒント・初心者モードの採点・再生の採点）。move と同じ探索で、訪問した手だけを
  // carcassonne_engine.js の analyze と同じ形で返す: [{ cell, g, piece, visits, diff }]（訪問数の多い順）。
  // diff は手番側から見た予想の点差で、根の手ごとの Q（手番側の [-1, 1]）を JS エンジンと同じ式 scale·atanh(Q) で点に直す
  // 山札の残りが3枚以下なら、探索の前に読み切る（solveMs が 0 なら読み切らない）: 勝つ確率が最善の手と、played（人が指した手
  // [マス, 向きID, 断片]。採点のとき）の2手だけを { ..., diff: 50 × 勝つ確率, exact: true, win: 勝つ確率 } で返す
  // 山札の残りが4〜6枚で rereadSims が 1 以上（シャラクソンヌLite）なら、reread が true のとき（「深く読む」）だけ探索の上位3手（と played）を
  // 読み直して並べ直し、どの手にも reread: true を付ける。reread が false なら読み直さず、どの手にも late: true を付ける（画面に「読み直しなし」と出す）。
  // onProgress({ evals, total }) は読み直しの進み具合（total は見込みの評価数）、探索中は onProgress({})（Worker が生きている合図）
  async analyze({ deck, history, played = null, seed = 0, reread = false }, { maxSims, maxMs, solveMs = 0, rereadSims = 0, onProgress = null, scale = 30, now = () => performance.now() }) {
    const g = this.position(deck, history), s = this.session;
    try {
      const type = g.info().curType, legal = g.legalMoves();
      if (legal.length === 1) return [{ ...this.moveDict(legal[0], type), visits: 1, diff: 0 }];
      const solved = solveMs > 0 ? this.solved(g, type, legal, played, solveMs, now) : null;
      if (solved) return solved;
      const t0 = now();  // 読み切れなかったときも、探索の持ち時間は maxMs まるごと
      s.setRoot(0, g, maxSims, { noise: false, seed });
      let evals = 0;
      while (!s.allDone() && (evals === 0 || now() - t0 < maxMs)) {
        const b = s.collect(), n = b.n, out = await this.evaluate(b);
        s.applyLogits(out.policy, out.value);
        evals += n;
        if (onProgress) onProgress({});
      }
      const r = s.root(0), opts = this.rootOpts(r, type, scale), left = g.info().remaining.reduce((a, b) => a + b, 0);
      if (rereadSims < 1 || left < 4 || left > 6) return opts;
      if (!reread) return opts.map((o) => ({ ...o, late: true }));
      return (await this.reread(g, r, opts, played, type, { sims: rereadSims, seed, scale, onProgress })).map((o) => ({ ...o, reread: true }));
    } finally {
      g.free();
    }
  }

  // 探索の上位3手と played（人が指した手）を読み直した候補手の一覧（docs/PLAY_DEEP.md「深く読む」）。手を置いた後の局面を、次に引くタイルの
  // 種類ごとに sims 回探索し、相手から見た値（訪問数が最大の手の Q）を山札の残り枚数で重みづけて平均し（置けずに捨てる種類は除く）、符号を返して diff を
  // 置き換える。置いて終局する手は探索の値のまま。上位3手を読み直した diff の高い順に並べ、played はその次、残りは opts の順のまま。
  // 時間の上限は無い（やめるときは呼び出し側が Worker ごと止める）
  async reread(g, r, opts, played, type, { sims, seed, scale, onProgress }) {
    const s = this.session, key = (o) => `${o.cell},${o.g},${o.piece}`;
    const order = Array.from(r.moves.keys()).filter((i) => r.visits[i] >= 1).sort((a, b) => r.visits[b] - r.visits[a] || r.q[b] - r.q[a]);
    const moves = order.slice(0, 3).map((i) => r.moves[i]), mine = played ? this.bridge.toMove(played) : -1;
    // 人の手は、浅い探索で1度も訪れなかった手でも読み直す（採点で損を出すため。2026-12-09 Codex の指摘）
    if (mine >= 0 && !moves.includes(mine) && Array.from(r.moves).includes(mine)) moves.push(mine);
    const kinds = g.info().remaining.filter((n) => n > 0).length, total = moves.length * kinds * sims;  // 見込み（置く手は同じ種類を引かないので、種類の数は変わらない）
    const again = new Map();  // 手 → 読み直した diff
    let evals = 0;
    for (const move of moves) {
      const after = g.copy();
      try {
        after.apply(move);
        const info = after.info();
        if (info.phase === 2) continue;
        let sum = 0, weight = 0;
        for (let t = 0; t < info.remaining.length; t++) {
          if (!info.remaining[t]) continue;
          const c = after.copy();
          try {
            if (!c.draw(t)) continue;  // 置けないので捨てる種類（ほぼ無い）
            s.setRoot(0, c, sims, { noise: false, seed });
            while (!s.allDone()) {
              const b = s.collect(), out = await this.evaluate(b);
              s.applyLogits(out.policy, out.value);
              evals += b.n;
              if (onProgress) onProgress({ evals, total: Math.max(total, evals) });
            }
            const child = s.root(0);
            sum -= info.remaining[t] * child.q[child.moves.indexOf(child.bestMove)];
            weight += info.remaining[t];
          } finally {
            c.free();
          }
        }
        if (weight) again.set(key(this.moveDict(move, type)), scale * Math.atanh(Math.min(Math.max(sum / weight, -1 + 1e-6), 1 - 1e-6)));
      } finally {
        after.free();
      }
    }
    const read = (o) => (again.has(key(o)) ? { ...o, diff: again.get(key(o)) } : o);
    const top = opts.slice(0, 3).map(read).sort((a, b) => b.diff - a.diff), rest = opts.slice(3);
    const k = played ? rest.findIndex((o) => o.cell === played[0] && o.g === played[1] && o.piece === played[2]) : -1;
    if (k >= 0) return [...top, read(rest[k]), ...rest.slice(0, k), ...rest.slice(k + 1)];
    // 訪れなかった人の手（opts に無い）は、読み直した値で足す
    const p = played && { cell: played[0], g: played[1], piece: played[2] };
    if (p && !top.some((o) => key(o) === key(p)) && again.has(key(p))) return [...top, { ...this.moveDict(mine, type), visits: 0, diff: again.get(key(p)) }, ...rest];
    return [...top, ...rest];
  }

  // 根の訪問した手ごとの { cell, g, piece, visits, diff }（analyze の説明）。move も返す（対戦ページの「手の理由」に使う）
  rootOpts(r, type, scale = 30) {
    const out = [];
    for (let i = 0; i < r.moves.length; i++) {
      if (r.visits[i] < 1) continue;
      const q = Math.min(Math.max(r.q[i], -1 + 1e-6), 1 - 1e-6);
      out.push({ ...this.moveDict(r.moves[i], type), visits: r.visits[i], diff: scale * Math.atanh(q) });
    }
    // 訪問数が同じなら Q の高い順（探索の最善手 bestMove と同じ決め方）
    return out.sort((a, b) => b.visits - a.visits || b.diff - a.diff);
  }

  // 読み切りの答え（analyze の説明）。山札が4枚以上、または時間内（2手合わせて maxMs）に読み切れなければ null（探索で出す）
  solved(g, type, legal, played, maxMs, now) {
    const { cc } = this, left = g.info().remaining.reduce((a, b) => a + b, 0), t0 = now();
    if (left > 3) return null;
    const best = cc.solve(g, { maxMs, scoreDiff: left <= 2 });
    if (best.status === TIMEOUT) return null;
    const entry = (move, win) => ({ ...this.moveDict(move, type), visits: 1, diff: 50 * win, exact: true, win });
    const out = [entry(best.bestMove, best.winProb)];
    const mine = played ? this.bridge.toMove(played) : -1;
    if (mine !== best.bestMove && legal.includes(mine)) {
      const r = cc.solve(g, { moves: [mine], scoreDiff: false, maxMs: Math.max(1, maxMs - (now() - t0)) });
      if (r.status === TIMEOUT) return null;  // 物差しを混ぜない: 人の手が読み切れなければ、最善手も探索の値で比べる
      out.push(entry(mine, r.winProb));
    }
    return out;
  }

  moveDict(move, type) {
    const [cell, g, piece] = this.bridge.fromMove(move, type);
    return { cell, g, piece };
  }

  // 1手を選ぶ。探索は maxSims 回か maxMs ミリ秒の早いほうで打ち切り、訪問数が最大の手を返す。
  // 返り値: { move: [マス, 向きID, 断片], sims: 探索数, evals: 網で評価した局面の数, ms }
  async move({ deck, history, seed = 0 }, { maxSims, maxMs, onProgress = null, now = () => performance.now() }) {
    const g = this.position(deck, history), s = this.session, t0 = now();
    try {
      const type = g.info().curType, legal = g.legalMoves();
      if (legal.length === 1) return { move: this.bridge.fromMove(legal[0], type), sims: 0, evals: 0, ms: 0 };
      s.setRoot(0, g, maxSims, { noise: false, seed });
      let evals = 0;
      // 根の評価が済むまでは時間切れでもやめない（手を選べないため）
      while (!s.allDone() && (evals === 0 || now() - t0 < maxMs)) {
        const b = s.collect(), n = b.n;
        const out = await this.evaluate(b);
        s.applyLogits(out.policy, out.value);
        evals += n;
        if (onProgress) onProgress({ sims: s.simulations(0), evals, ms: now() - t0 });
      }
      const r = s.root(0);
      return { move: this.bridge.fromMove(r.bestMove, type), sims: r.simulations, evals, ms: now() - t0, visits: Array.from(r.visits), moves: Array.from(r.moves), value: r.value, opts: this.rootOpts(r, type) };
    } finally {
      g.free();
    }
  }
}
