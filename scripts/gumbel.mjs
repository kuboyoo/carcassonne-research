// R-035: Gumbel AlphaZero の根の選び方（Danihelka ほか 2022「Policy improvement by planning with Gumbel」、
// DeepMind の mctx の gumbel_muzero_policy と同じ考え方）。少ない読み（例: 1手64回）でも方策が良くなる。
//   1. 根を網で1回評価し、合法手の logit に Gumbel の乱数を足して上位 m 手を選ぶ（重複なしの抽選）。
//   2. 逐次半減（sequential halving）: 候補ごとに読みを配り、g + logit + σ(q) の上位半分を残す。最後の1手を指す。
//   3. 学習の目標の方策は softmax(logit + σ(補完した q))。読んでいない手の q は根の価値と読んだ手の q を混ぜた値で埋める。
// 候補の手を指した後は次のタイルが運で決まるので、読みのたびに残りの山札から1枚引いた局面を ccarcassonne の探索（PUCT）で
// 読み、その根の価値を手番を入れ替えて q にする（読みの回数 = その探索の回数）。候補どうしは探索の slot に並べて同時に読む。
import { OVER } from "../web/deep/ccarcassonne.mjs";

const gumbelNoise = (rand) => -Math.log(-Math.log(Math.max(rand(), 1e-12)));

// σ(q): mctx の qtransform_completed_by_mix_value と同じ（q を [0,1] に直してから (c_visit + 最大訪問数)·c_scale 倍）
function sigma(q, maxN, { cVisit = 50, cScale = 1.0 } = {}) {
  return (cVisit + maxN) * cScale * q;
}

// ctx: { cc, session（slots >= m、rootExpandAll: false）, evaluate（束 → {policy, value}）, observer }
// 返り値: { move（packMove）, moves（合法手）, pi（目標の方策、moves の並び）, value（根の価値の推定）, sims }
export async function gumbelMove(ctx, g, { n = 64, m = 16, rand = Math.random, cVisit = 50, cScale = 1.0 } = {}) {
  const { session, evaluate, observer } = ctx;
  const moves = g.legalMoves(), A = moves.length;
  const me = g.info().player;
  // 1. 根の評価
  const b = observer.encode(g, 0, 32);
  const out = await evaluate(b);
  const logits = Float64Array.from(b.legalIds, (id) => out.policy[id]);
  const v0 = Math.tanh(out.value[0]);
  if (A === 1) return { move: moves[0], moves, pi: Float32Array.from([1]), value: v0, sims: 0 };
  const gn = Float64Array.from({ length: A }, () => gumbelNoise(rand));
  const N = new Float64Array(A), Qsum = new Float64Array(A);
  let cand = Array.from({ length: A }, (_, i) => i).sort((i, j) => gn[j] + logits[j] - (gn[i] + logits[i])).slice(0, Math.min(m, A));
  const phases = Math.max(1, Math.ceil(Math.log2(cand.length)));
  let used = 0;
  const qhat = (i) => (Qsum[i] / N[i] + 1) / 2;  // [0,1]
  for (let ph = 0; ph < phases && cand.length > 1; ph++) {
    const per = Math.max(1, Math.floor(n / (phases * cand.length)));
    // 候補ごとに、指した後に1枚引いた局面を per 回読む（slot を並べて同時に）
    const games = [], slots = [];
    for (const [k, i] of cand.entries()) {
      const c = g.copy();
      c.apply(moves[i]);
      if (c.phase !== OVER) c.drawRandom(rand);
      if (c.phase === OVER) {
        const s = c.info().scores, d = s[me] - s[1 - me];
        Qsum[i] += Math.sign(d) * per; N[i] += per;
        c.free();
        continue;
      }
      session.setRoot(k, c, per, { noise: false, seed: Math.floor(rand() * 2 ** 31) });
      games.push(c); slots.push([k, i]);
    }
    while (slots.length && !session.allDone()) {
      const bb = session.collect();
      const o = await evaluate(bb);
      session.applyLogits(o.policy, o.value);
    }
    for (const [k, i] of slots) {
      const r = session.root(k);
      Qsum[i] += -r.value * per;  // 次の手番（相手）から見た価値なので入れ替える
      N[i] += per;
    }
    for (const c of games) c.free();
    used += per * cand.length;
    const maxN = Math.max(...N);
    cand = cand.sort((i, j) => (gn[j] + logits[j] + sigma(qhat(j), maxN, { cVisit, cScale })) - (gn[i] + logits[i] + sigma(qhat(i), maxN, { cVisit, cScale })))
      .slice(0, Math.max(1, Math.ceil(cand.length / 2)));
  }
  const maxN = Math.max(...N);
  const best = cand.length === 1 ? cand[0]
    : cand.reduce((a, i) => (gn[i] + logits[i] + sigma(qhat(i), maxN, { cVisit, cScale }) > gn[a] + logits[a] + sigma(qhat(a), maxN, { cVisit, cScale }) ? i : a));
  // 3. 補完した q（mctx の _compute_mixed_value）で目標の方策を作る
  const mx = Math.max(...logits);
  const prior = Array.from(logits, (l) => Math.exp(l - mx));
  const ps = prior.reduce((a, x) => a + x, 0);
  for (let i = 0; i < A; i++) prior[i] /= ps;
  let sumN = 0, sumPV = 0, sumPQ = 0;
  for (let i = 0; i < A; i++) if (N[i] > 0) { sumN += N[i]; sumPV += prior[i]; sumPQ += prior[i] * (Qsum[i] / N[i]); }
  const vmix = (v0 + (sumPV > 0 ? (sumN * sumPQ) / sumPV : 0)) / (1 + sumN);
  const z = Array.from({ length: A }, (_, i) => logits[i] + sigma(((N[i] > 0 ? Qsum[i] / N[i] : vmix) + 1) / 2, maxN, { cVisit, cScale }));
  const zm = Math.max(...z);
  const pi = Float32Array.from(z, (x) => Math.exp(x - zm));
  const pz = pi.reduce((a, x) => a + x, 0);
  for (let i = 0; i < A; i++) pi[i] /= pz;
  return { move: moves[best], moves, pi, value: vmix, sims: used };
}
