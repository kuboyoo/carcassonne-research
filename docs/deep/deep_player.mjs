// シャラクソンヌの1手（docs/PLAY_DEEP.md）。局面・探索は ccarcassonne の WASM、網の計算は呼び出し側が渡す infer が行う。
// ブラウザ（deep_worker.js）と node（tests/play_deep_harness.mjs）の両方から使うので、画面や網の読み込みはここに入れない。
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
  position(deck, history) {
    const { cc, api, engine, bridge } = this;
    const S = engine.newGame(deck), g = new cc.Game();
    let drawn = 0;
    const draw = () => {
      for (const type of bridge.drawsSince(S, drawn)) if (g.phase === 0) g.draw(type);
      drawn = S.sc[api.SC_DRAW];
    };
    draw();
    for (const m of history) {
      g.apply(bridge.toMove(m));
      engine.applyMove(S, m[0], m[1], m[2]);
      draw();
    }
    return g;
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
      return { move: this.bridge.fromMove(r.bestMove, type), sims: r.simulations, evals, ms: now() - t0, visits: Array.from(r.visits), moves: Array.from(r.moves), value: r.value };
    } finally {
      g.free();
    }
  }
}
