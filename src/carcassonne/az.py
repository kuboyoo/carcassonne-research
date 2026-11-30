"""AlphaZero 型の自己対戦学習（BACKLOG R-032）。

satou「AlphaZero 型で学習し直す」「一番結果が出そうな方法で」「とにかく数をこなす」（2026-11-30）。
やり方の元: AlphaZero（Silver et al., Science 2018）と KataGo（Wu 2019, arXiv:1902.10565）。

網（方策＋価値、`pack`/`unpack`）:
  NNUE 風の入力（`nnue.tokens_with` のトークンと38特徴）を共有の埋め込み E で H 次元の
  アキュムレータにし、その上に2つの頭を持つ。
    価値 V(s, me) = lin·f(me) + g(a_me, a_op) − g(a_op, a_me)        （点差の予測。視点を入れ替えると反転）
    方策 logit(手) = pa·V(置いた直後, 手番) + q(a_me', a_op')       （置いた直後の局面＝次のタイルを引く前）
  g・q は 2H → H2 → 1 の小さな全結合（crelu）。pa は学ぶ係数で、最初は 1/3
  （今の PUCT の事前確率 softmax(値/3点) と同じ）。最初の重みは「標準」の NNUE（H=16）を幅を広げて写す
  （広げた分は0なので、最初は今の網と同じ値を返す）。

探索（`search`）: PUCT（Q + c·P·√N/(1+n)）の木。配置の節点 → ミープルの節点 → 次のタイル（確率節点）。
  反復ごとに山札の未公開部分を引き直し（決定化）、引いたタイルの種別で子を分ける。葉は網の価値だけで
  評価する（ロールアウトなし）。根の配置の事前確率には、自己対戦の本読みのときだけディリクレ雑音を混ぜる。

自己対戦（`play_game`）: KataGo の「探索回数を手ごとに変える」（playout cap randomization）で、
  確率 p_full の手は本読み（sims_full 回）、それ以外は軽い読み（sims_fast 回）。学びに使うのは本読みの手だけ。
  序盤 temp_moves 手は訪問数に比例して手を選び、以後は最多訪問の手。
  記録は小さく（山札・着手・本読みの手の訪問数）、学習役が局面を再生してトークンを作り直す（`extract`）。

学習（`Learner`）: 価値は終局の点差（各視点）への二乗誤差、方策は訪問数の分布への交差エントロピー。
  Adam（埋め込みは出てきた行だけ動かす LazyAdam。2026-11-30 の点検で、L2 を Adam に通すと
  出てこない行が毎歩0へ引かれて学んだ埋め込みが消えていたため）。
"""

from __future__ import annotations

import numpy as np
from numba import njit

from .fast import (
    NT,
    SC_CUR,
    SC_DRAW,
    SC_END,
    SC_OVER,
    SC_PL,
    SC_S0,
    SC_S1,
    SC_SUP0,
    apply_move,
    copy_state,
    end_points,
    find,
    gen_placements,
    piece_free,
    place_tile,
    score_after_placement,
)
from .fast_eval import NF, features_with, min_fit
from .fast_mcts import copy_into, shuffle_rest
from .nnue import MAXTOK, NTOK, tokens_with

TAG = -31032.0  # パラメータ配列の先頭の目印（勝ち負けの出口つき）
TAG_OLD = -31031.0  # 勝ち負けの出口がない前の形（読むときに足す）
SCORE_UTIL = 0.4  # 探索の報酬での点差の重み（勝率 1 に対して。KataGo の静的0.1＋動的0.3に合わせる）
HEAD = 5  # TAG, H, H2, NTOK, HP
MAXP = 10  # 1つの配置の断片の数の上限＋1（ミープルなし）
MAXMOVES = 4096


# ---- パラメータ --------------------------------------------------------------------


def sizes(H, H2, HP, nt=NTOK):
    return dict(  # noqa: C408
        lin=NF, E=nt * H, b0=H, W1=2 * H * H2, b1=H2, w2=H2, b2=1, Wp=2 * H * HP, bp=HP, wp=HP, pa=1,
        ww=H2, wc=1,
    )  # fmt: skip


# ww・wc は勝ち負けの出口（KataGo と同じく、価値は「勝つ確率」と「点差」の両方を学ぶ）:
#   勝つ確率のロジット = wc·V + ww·crelu(z(x, y)) − ww·crelu(z(y, x))（z は価値の網の隠れ層、V は点差の予測）
NAMES = ("lin", "E", "b0", "W1", "b1", "w2", "b2", "Wp", "bp", "wp", "pa", "ww", "wc")


def pack(d: dict) -> np.ndarray:
    H, H2, HP, nt = d["E"].shape[1], d["W1"].shape[1], d["Wp"].shape[1], d["E"].shape[0]
    head = np.array([TAG, H, H2, nt, HP], float)
    return np.concatenate([head] + [np.asarray(d[k], float).ravel() for k in NAMES])


def unpack(p: np.ndarray) -> dict:
    H, H2, nt, HP = int(p[1]), int(p[2]), int(p[3]), int(p[4])
    shapes = dict(  # noqa: C408
        lin=(NF,), E=(nt, H), b0=(H,), W1=(2 * H, H2), b1=(H2,), w2=(H2,), b2=(1,),
        Wp=(2 * H, HP), bp=(HP,), wp=(HP,), pa=(1,), ww=(H2,), wc=(1,),
    )  # fmt: skip
    d = {}
    o = HEAD
    for k in NAMES:
        if p[0] == TAG_OLD and k in ("ww", "wc"):
            # 前の形: 勝つ確率 σ(V/10) = 0.5 + 0.5·tanh(V/20) から始める（前の探索の報酬と同じ）
            d[k] = np.zeros(H2) if k == "ww" else np.array([0.1])
            continue
        n = int(np.prod(shapes[k]))
        d[k] = np.array(p[o : o + n], float).reshape(shapes[k])
        o += n
    return d


def views(p: np.ndarray) -> dict:
    """今の形の網 p（float64 の1本の配列）の各重みを、写さずに p の中を指す配列として返す（共有メモリで学ぶため）。"""
    assert p[0] == TAG
    H, H2, nt, HP = int(p[1]), int(p[2]), int(p[3]), int(p[4])
    shapes = dict(  # noqa: C408
        lin=(NF,), E=(nt, H), b0=(H,), W1=(2 * H, H2), b1=(H2,), w2=(H2,), b2=(1,),
        Wp=(2 * H, HP), bp=(HP,), wp=(HP,), pa=(1,), ww=(H2,), wc=(1,),
    )  # fmt: skip
    d = {}
    o = HEAD
    for k in NAMES:
        n = int(np.prod(shapes[k]))
        d[k] = p[o : o + n].reshape(shapes[k])
        o += n
    return d


def is_az(p) -> bool:
    return len(p) > HEAD and p[0] in (TAG, TAG_OLD)


def upgrade(p) -> np.ndarray:
    """前の形の網（勝ち負けの出口なし）を今の形にする。今の形ならそのまま返す。"""
    p = np.asarray(p, float)
    return pack(unpack(p)) if p[0] == TAG_OLD else p


def init_from_nnue(nn: np.ndarray, H=64, H2=32, HP=32, seed=0) -> np.ndarray:
    """「標準」の NNUE（`nnue.pack`）を幅を広げて写す。最初は元の網と同じ価値を返す。"""
    from .nnue import unpack as nn_unpack

    lin, E0, b00, W10, b10, w20, b2 = nn_unpack(nn)
    h0, h20 = E0.shape[1], W10.shape[1]
    assert H >= h0 and H2 >= h20
    rng = np.random.default_rng(seed)
    nt = E0.shape[0]
    E = np.zeros((nt, H))
    E[:, :h0] = E0
    E[:, h0:] = rng.normal(0, 0.02, (nt, H - h0))
    b0 = np.zeros(H)
    b0[:h0] = b00
    b0[h0:] = 0.3
    W1 = np.zeros((2 * H, H2))
    W1[:h0, :h20] = W10[:h0]
    W1[H : H + h0, :h20] = W10[h0:]
    W1[:, h20:] = rng.normal(0, 0.5 / np.sqrt(2 * H), (2 * H, H2 - h20))
    b1 = np.zeros(H2)
    b1[:h20] = b10
    b1[h20:] = 0.3
    w2 = np.zeros(H2)
    w2[:h20] = w20
    d = dict(  # noqa: C408
        lin=lin, E=E, b0=b0, W1=W1, b1=b1, w2=w2, b2=np.array([b2]),
        Wp=rng.normal(0, 1 / np.sqrt(2 * H), (2 * H, HP)), bp=np.full(HP, 0.3), wp=np.zeros(HP),
        pa=np.array([1 / 3]), ww=np.zeros(H2), wc=np.array([0.1]),
    )  # fmt: skip
    return pack(d)


# ---- 評価（Numba） -----------------------------------------------------------------


@njit(cache=True)
def _offsets(p):
    H, H2, nt, HP = int(p[1]), int(p[2]), int(p[3]), int(p[4])
    oL = HEAD
    oE = oL + NF
    ob0 = oE + nt * H
    oW1 = ob0 + H
    ob1 = oW1 + 2 * H * H2
    ow2 = ob1 + H2
    ob2 = ow2 + H2
    oWp = ob2 + 1
    obp = oWp + 2 * H * HP
    owp = obp + HP
    opa = owp + HP
    oww = opa + 1
    owc = oww + H2
    return H, H2, HP, oL, oE, ob0, oW1, ob1, ow2, ob2, oWp, obp, owp, opa, oww, owc


@njit(cache=True)
def _acc(p, oE, ob0, H, tok, n, a):
    for i in range(H):
        a[i] = p[ob0 + i]
    for q in range(n):
        b = oE + tok[q] * H
        for i in range(H):
            a[i] += p[b + i]


@njit(cache=True)
def _mlp(p, oW, ob, ow, H, K, x, y):
    """w·crelu(W·crelu([x, y]) + b)（出力の偏りは含めない）。"""
    z = np.empty(K)
    for j in range(K):
        z[j] = p[ob + j]
    for i in range(H):
        xi = min(x[i], 1.0)
        if xi > 0.0:
            o = oW + i * K
            for j in range(K):
                z[j] += xi * p[o + j]
        yi = min(y[i], 1.0)
        if yi > 0.0:
            o = oW + (H + i) * K
            for j in range(K):
                z[j] += yi * p[o + j]
    v = 0.0
    for j in range(K):
        if z[j] > 0.0:
            v += min(z[j], 1.0) * p[ow + j]
    return v


@njit(cache=True)
def _mlp_pair(p, oW, ob, ow, oww, H, K, x, y):
    """(g(x, y) − g(y, x), h(x, y) − h(y, x)) を1回の走査で。g は出口 ow、h は出口 oww（隠れ層は共通）。

    `_mlp` を2回呼ぶのと足し算の順まで同じなので、結果も完全に同じ。"""
    z1 = np.empty(K)
    z2 = np.empty(K)
    for j in range(K):
        z1[j] = p[ob + j]
        z2[j] = p[ob + j]
    for i in range(H):
        xi = min(x[i], 1.0)
        yi = min(y[i], 1.0)
        ot = oW + i * K
        obt = oW + (H + i) * K
        if xi > 0.0:
            for j in range(K):
                z1[j] += xi * p[ot + j]
        if yi > 0.0:
            for j in range(K):
                z1[j] += yi * p[obt + j]
        if yi > 0.0:
            for j in range(K):
                z2[j] += yi * p[ot + j]
        if xi > 0.0:
            for j in range(K):
                z2[j] += xi * p[obt + j]
    v1 = 0.0
    v2 = 0.0
    w1 = 0.0
    w2 = 0.0
    for j in range(K):
        if z1[j] > 0.0:
            c = min(z1[j], 1.0)
            v1 += c * p[ow + j]
            w1 += c * p[oww + j]
        if z2[j] > 0.0:
            c = min(z2[j], 1.0)
            v2 += c * p[ow + j]
            w2 += c * p[oww + j]
    return v1 - v2, w1 - w2


@njit(cache=True)
def evaluate(S, T, P, me, p, f, tok, am, at, want_policy):
    """(価値 V(S, me), 方策の頭 q(a_me, a_op), me が勝つ確率のロジット) を返す。want_policy=False なら q は0。"""
    H, H2, HP, oL, oE, ob0, oW1, ob1, ow2, _ob2, oWp, obp, owp, _opa, oww, owc = _offsets(p)
    NN = NT * P
    pts = np.zeros(NN, np.int32)
    end_points(S, T, P, pts)
    mf = np.empty(NN, np.int32)
    min_fit(S, T, P, mf)
    features_with(S, T, P, me, f, pts, mf)
    v = 0.0
    for q in range(NF):
        v += p[oL + q] * f[q]
    n = tokens_with(S, T, P, me, tok, pts, mf)
    _acc(p, oE, ob0, H, tok, n, am)
    n = tokens_with(S, T, P, 1 - me, tok, pts, mf)
    _acc(p, oE, ob0, H, tok, n, at)
    dv, dw = _mlp_pair(p, oW1, ob1, ow2, oww, H, H2, am, at)
    v += dv
    w = p[owc] * v + dw
    q = 0.0
    if want_policy:
        q = _mlp(p, oWp, obp, owp, H, HP, am, at)
    return v, q, w


@njit(cache=True)
def apply_nodraw(S, T, P, cell, g, piece):
    """配置＋ミープル＋得点まで（次のタイルは引かない）。方策の頭が見る「置いた直後」の局面。"""
    sc = S[10]
    player = sc[SC_PL]
    place_tile(S, T, P, cell, g)
    if piece >= 0:
        t = S[0][cell] - 1
        r = find(S[3], t * P + piece)
        S[9][r * 2 + player] += 1
        sc[SC_SUP0 + player] -= 1
    score_after_placement(S, T, P, cell, g)
    sc[SC_PL] = 1 - player
    sc[SC_CUR] = -1  # 置いたタイルを残りの数に入れない


@njit(cache=True)
def is_last(S):
    """手元のタイルが最後の1枚か（置いたら終局）。捨て札で終わる場合は置いた後に分かる。"""
    return S[10][SC_DRAW] >= S[10][SC_END]


@njit(cache=True)
def copy_small(dst, src):
    """盤（S[0]、145×145）以外を写す。盤は呼び出し側が、置いたマスだけ戻して同じに保つ（全部写すと遅い）。"""
    dst[1][:] = src[1]
    dst[2][:] = src[2]
    dst[3][:] = src[3]
    dst[4][:] = src[4]
    dst[5][:] = src[5]
    dst[6][:] = src[6]
    dst[7][:] = src[7]
    dst[8][:] = src[8]
    dst[9][:] = src[9]
    dst[10][:] = src[10]
    dst[11][:] = src[11]


@njit(cache=True)
def after_logit(
    X, Y, T, P, mover, cell, g, piece, p, f, tok, am, at, opa, stamp, stamp_box, oc, og
):
    """X から (cell, g, piece) を指した直後の局面の方策 logit（Y は作業用）。終局なら実際の点差を使う。

    前提: Y の盤は X の盤と同じ（最初に copy_into(Y, X) しておく）。置いたマスは最後に戻すので、続けて呼べる。
    """
    copy_small(Y, X)
    if is_last(X):
        apply_move(Y, T, P, cell, g, piece, stamp, stamp_box, oc, og)
        d = float(Y[10][SC_S0] - Y[10][SC_S1])
        v = d if mover == 0 else -d
        Y[0][cell] = X[0][cell]
        return p[opa] * v
    apply_nodraw(Y, T, P, cell, g, piece)
    v, q, _ = evaluate(Y, T, P, mover, p, f, tok, am, at, True)
    Y[0][cell] = X[0][cell]
    return p[opa] * v + q


# ---- 探索（Numba） -----------------------------------------------------------------


@njit(cache=True)
def _softmax_inplace(x, o, n):
    m = -1e30
    for j in range(n):
        m = max(m, x[o + j])
    z = 0.0
    for j in range(n):
        x[o + j] = np.exp(x[o + j] - m)
        z += x[o + j]
    for j in range(n):
        x[o + j] /= z


@njit(cache=True)
def _expand(
    W, Y, T, P, mover, p, f, tok, am, at, opa, stamp, stamp_box, oc, og,
    ea, eb, ep, en, ew, ech, o, EMAX,
):  # fmt: skip
    """W（手元のタイルが決まった局面）の配置を辺 o.. に並べ、方策の確率を入れる。戻り値は辺の数。"""
    stamp_box[0] += 1
    k = gen_placements(W, T, W[10][SC_CUR], stamp, stamp_box[0], oc, og, False)
    k = min(k, EMAX - o - 16)
    for j in range(k):
        ea[o + j] = oc[j]
        eb[o + j] = og[j]
        en[o + j] = 0
        ew[o + j] = 0.0
        ech[o + j] = -1
    copy_into(Y, W)
    for j in range(k):  # after_logit は oc/og を書き換えることがあるので、写してから
        ep[o + j] = after_logit(
            W, Y, T, P, mover, ea[o + j], eb[o + j], -1, p, f, tok, am, at, opa,
            stamp, stamp_box, oc, og,
        )  # fmt: skip
    _softmax_inplace(ep, o, k)
    return k


@njit(cache=True)
def _considered_visits(m, n, out):
    """Gumbel の根の「順に半分にする」予定（mctx の get_sequence_of_considered_visits と同じ）。

    out[s] は s 回目の探索で、候補の手が持つべき訪問数。m は候補の数、n は探索の回数。"""
    if m <= 1:
        for s in range(n):
            out[s] = s
        return
    log2m = int(np.ceil(np.log2(m)))
    visits = np.zeros(m, np.int64)
    k = m
    L = 0
    while L < n:
        extra = max(1, int(n / (log2m * k)))
        for _ in range(extra):
            for i in range(k):
                if L < n:
                    out[L] = visits[i]
                L += 1
            for i in range(k):
                visits[i] += 1
        k = max(2, k // 2)


@njit(cache=True)
def _completed_sigma(node, o, n_e, ep, en, ew, nraw, c_visit, c_scale, out):
    """σ(完成させた Q) を out[:n_e] に（mctx の qtransform_completed_by_mix_value と同じ）。

    訪れた手は Q、まだの手は「網の価値と訪れた手の Q の混ぜ値」。最小〜最大で 0〜1 に直し、
    (c_visit + 最大の訪問数)·c_scale を掛ける。Q は節点の手番側の視点（0〜1）。"""
    sum_n = 0
    max_n = 0
    sp = 0.0
    spq = 0.0
    for j in range(n_e):
        e = o + j
        sum_n += en[e]
        max_n = max(max_n, en[e])
        if en[e] > 0:
            sp += ep[e]
            spq += ep[e] * ew[e] / en[e]
    raw = nraw[node]
    mixed = raw
    if sum_n > 0 and sp > 0.0:
        mixed = (raw + sum_n * (spq / sp)) / (sum_n + 1)
    lo = 1e30
    hi = -1e30
    for j in range(n_e):
        e = o + j
        c = ew[e] / en[e] if en[e] > 0 else mixed
        out[j] = c
        lo = min(lo, c)
        hi = max(hi, c)
    sc = (c_visit + max_n) * c_scale / max(hi - lo, 1e-8)
    for j in range(n_e):
        out[j] = (out[j] - lo) * sc


@njit(cache=True)
def search_tree(
    root, T, P, p, sims, cpuct, scale, fpu, noise_eps, noise_alpha, stamp, stamp_box, oc, og,
    out_cell, out_g, out_n, out_m, out_q,
    ntype, nmover, estart, ecnt, nvis, nw, ktile, sib, ea, eb, ep, en, ew, ech, nraw, meta, gum,
):  # fmt: skip
    """根 root（手番側が指す局面）から sims 回の PUCT 探索をする。

    gum = [候補の数 m, c_visit, c_scale]。m > 0 なら Gumbel AlphaZero（Danihelka ら ICLR 2022、mctx と同じ）:
    根は Gumbel で m 手を選んで「順に半分にする」で読み、根より下は改善した方策に訪問数を合わせる。
    このときの out_n[:k] は改善した方策（学びの目標）×10000、meta[3] は指す手（根の j）。木は引き継がない。

    戻り値 k（根の配置の数）。out_cell/out_g[:k] は配置（`gen_placements` の順）、out_n[:k] は訪問数、
    out_m[:k, piece+1] はその配置の下のミープルの選択肢の訪問数、out_q は根の平均報酬（手番側、0〜1）。
    """
    H = int(p[1])
    opa = _offsets(p)[13]
    f = np.zeros(NF)
    tok = np.empty(MAXTOK, np.int64)
    am = np.empty(H)
    at = np.empty(H)
    # 節点: 0 = 配置の節点（手元のタイルが決まった局面）、1 = ミープルの節点
    # 木は呼び出しをまたいで使う（AlphaZero と同じく、指した手の先の部分木を次の手の根にする）。
    # meta = [根の節点（-1 なら新しく作る）, 使った節点の数, 使った辺の数]。入りきらないときは作り直す。
    nn = meta[1]
    ne = meta[2]
    root_node = meta[0]
    gm = int(gum[0])
    if gm > 0:
        nn = 0
        ne = 0
        root_node = -1
    if nn + 2 * sims + 4 > len(ntype) or ne + (2 * sims + 4) * 64 + 4096 > len(ea):
        nn = 0
        ne = 0
        root_node = -1
    EMAX = len(ea)
    W = copy_state(root)
    copy_state(root)
    Y = copy_state(root)
    pe = np.zeros(4 * NT + 8, np.int32)  # 経路の辺
    pn = np.zeros(4 * NT + 8, np.int32)  # 経路の節点

    gam = np.zeros(MAXMOVES)
    gmb = np.zeros(MAXMOVES)  # 根の Gumbel(0,1)＋ロジット（Gumbel のとき）
    cons = np.zeros(MAXMOVES, np.bool_)  # 根の候補
    sig = np.zeros(MAXMOVES)
    table = np.zeros(sims + 1, np.int64)
    placed = np.zeros(4 * NT + 8, np.int32)  # 前の反復で W の盤に置いたマス（戻す）
    npl = 0
    if root_node >= 0 and noise_eps > 0.0 and ecnt[root_node] > 1:
        # 引き継いだ根にも、自己対戦の本読みではディリクレ雑音を混ぜる
        o = estart[root_node]
        k = ecnt[root_node]
        z = 0.0
        for j in range(k):
            gam[j] = np.random.gamma(noise_alpha, 1.0)
            z += gam[j]
        for j in range(k):
            ep[o + j] = (1 - noise_eps) * ep[o + j] + noise_eps * gam[j] / z
    first = 0 if root_node < 0 else 1
    for it in range(first, sims + 1):
        copy_small(W, root)
        for q in range(npl):
            W[0][placed[q]] = root[0][placed[q]]
        npl = 0
        if it > 0:
            shuffle_rest(W)
        node = root_node if it > 0 else -1  # -1: 新しい配置の節点を作る（最初の反復は根）
        plen = 0
        leaf_v0 = 0.0
        leaf_w0 = 0.5
        while True:
            if node < 0:
                # 新しい配置の節点を作って葉にする（価値は網）
                new = nn
                nn += 1
                if root_node < 0:
                    root_node = new
                ntype[new] = 0
                nvis[new] = 0
                nw[new] = 0.0
                sib[new] = -1
                mover = W[10][SC_PL]
                nmover[new] = mover
                ktile[new] = W[10][SC_CUR]
                if new == root_node:
                    # 根だけは作ったときに展開する。ほかは次に着いたとき（KataGo などと同じ遅い展開、結果は同じ）
                    k = _expand(
                        W, Y, T, P, mover, p, f, tok, am, at, opa, stamp, stamp_box, oc, og,
                        ea, eb, ep, en, ew, ech, ne, EMAX,
                    )  # fmt: skip
                    if noise_eps > 0.0 and k > 1:
                        z = 0.0
                        for j in range(k):
                            gam[j] = np.random.gamma(noise_alpha, 1.0)
                            z += gam[j]
                        for j in range(k):
                            ep[ne + j] = (1 - noise_eps) * ep[ne + j] + noise_eps * gam[j] / z
                    estart[new] = ne
                    ecnt[new] = k
                    ne += k
                else:
                    estart[new] = 0
                    ecnt[new] = -1  # まだ展開していない
                if plen > 0:
                    # 親のミープルの辺の確率節点の鎖につなぐ
                    par_e = pe[plen - 1]
                    sib[new] = ech[par_e]
                    ech[par_e] = new
                v, _, wl = evaluate(W, T, P, 0, p, f, tok, am, at, False)
                leaf_v0 = v
                leaf_w0 = 1.0 / (1.0 + np.exp(-wl))
                rr = (leaf_w0 + SCORE_UTIL * (0.5 + 0.5 * np.tanh(v / scale))) / (1.0 + SCORE_UTIL)
                nraw[new] = rr if mover == 0 else 1.0 - rr
                if gm > 0 and new == root_node:
                    # 根の手に Gumbel(0,1) を足し、上位 m 手を候補にする
                    k = ecnt[new]
                    o = estart[new]
                    for j in range(k):
                        gmb[j] = np.log(ep[o + j] + 1e-30) - np.log(
                            -np.log(np.random.random() + 1e-300)
                        )
                        cons[j] = False
                    mm = min(gm, k)
                    for _ in range(mm):
                        bj = -1
                        for j in range(k):
                            if not cons[j] and (bj < 0 or gmb[j] > gmb[bj]):
                                bj = j
                        cons[bj] = True
                    _considered_visits(mm, sims, table)
                pn[plen] = new
                pe[plen] = -1
                plen += 1
                break
            if ecnt[node] < 0:
                # 2回目に着いた配置の節点を、ここで展開する
                k = _expand(
                    W, Y, T, P, nmover[node], p, f, tok, am, at, opa, stamp, stamp_box, oc, og,
                    ea, eb, ep, en, ew, ech, ne, EMAX,
                )  # fmt: skip
                if node == root_node and noise_eps > 0.0 and k > 1:
                    z = 0.0
                    for j in range(k):
                        gam[j] = np.random.gamma(noise_alpha, 1.0)
                        z += gam[j]
                    for j in range(k):
                        ep[ne + j] = (1 - noise_eps) * ep[ne + j] + noise_eps * gam[j] / z
                estart[node] = ne
                ecnt[node] = k
                ne += k
            t = ntype[node]
            n_e = ecnt[node]
            o = estart[node]
            best = -1
            bv = -1e30
            if gm > 0 and node == root_node:
                # 根: 候補のうち、予定の訪問数に届いていない手から g + ロジット + σ(Q) が最大の手
                _completed_sigma(node, o, n_e, ep, en, ew, nraw, gum[1], gum[2], sig)
                want = table[it - 1]
                for j in range(n_e):
                    if cons[j] and en[o + j] == want:
                        u = gmb[j] + sig[j]
                        if u > bv:
                            bv = u
                            best = o + j
                if best < 0:  # 念のため（予定から外れたら候補の中で一番少ない手）
                    for j in range(n_e):
                        if cons[j] and (best < 0 or en[o + j] < en[best]):
                            best = o + j
            elif gm > 0:
                # 根より下: 改善した方策 π' に訪問数の割合を合わせる（π'(a) − N(a)/(1+ΣN) が最大の手）
                _completed_sigma(node, o, n_e, ep, en, ew, nraw, gum[1], gum[2], sig)
                mx = -1e30
                tot = 0
                for j in range(n_e):
                    sig[j] += np.log(ep[o + j] + 1e-30)
                    mx = max(mx, sig[j])
                    tot += en[o + j]
                z = 0.0
                for j in range(n_e):
                    sig[j] = np.exp(sig[j] - mx)
                    z += sig[j]
                for j in range(n_e):
                    u = sig[j] / z - en[o + j] / (1.0 + tot)
                    if u > bv:
                        bv = u
                        best = o + j
            else:
                sq = np.sqrt(nvis[node] + 1.0)
                mq = nw[node] / nvis[node] if nvis[node] > 0 else 0.5
                for j in range(n_e):
                    e = o + j
                    q = ew[e] / en[e] if en[e] > 0 else mq - fpu
                    u = q + cpuct * ep[e] * sq / (1.0 + en[e])
                    if u > bv:
                        bv = u
                        best = e
            pn[plen] = node
            pe[plen] = best
            plen += 1
            if t == 0:
                if ech[best] < 0:
                    # ミープルの節点を作る（選択肢: 置かない＋置ける断片）
                    new = nn
                    nn += 1
                    ntype[new] = 1
                    nvis[new] = 0
                    nw[new] = 0.0
                    sib[new] = -1
                    nraw[new] = nraw[node]  # 同じ局面・同じ手番（ミープルを決める前）
                    mover = W[10][SC_PL]
                    nmover[new] = mover
                    cell = ea[best]
                    g = eb[best]
                    o2 = ne
                    cnt = 1
                    ea[o2] = -1
                    if W[10][SC_SUP0 + mover] > 0:
                        for pi in range(T[1][g]):
                            if piece_free(W, T, P, cell, g, pi):
                                ea[o2 + cnt] = pi
                                cnt += 1
                    for j in range(cnt):
                        eb[o2 + j] = g
                        en[o2 + j] = 0
                        ew[o2 + j] = 0.0
                        ech[o2 + j] = -1
                    if cnt == 1:
                        ep[o2] = 1.0
                    else:
                        copy_into(Y, W)
                        for j in range(cnt):
                            ep[o2 + j] = after_logit(
                                W, Y, T, P, mover, cell, g, ea[o2 + j], p, f, tok, am, at, opa,
                                stamp, stamp_box, oc, og,
                            )  # fmt: skip
                        _softmax_inplace(ep, o2, cnt)
                    estart[new] = o2
                    ecnt[new] = cnt
                    ne += cnt
                    ech[best] = new
                node = ech[best]
                continue
            # ミープルの辺: 指して、次のタイル（確率節点）へ
            pcell = ea[pe[plen - 2]]
            pg = eb[pe[plen - 2]]
            apply_move(W, T, P, pcell, pg, ea[best], stamp, stamp_box, oc, og)
            placed[npl] = pcell
            npl += 1
            if W[10][SC_OVER] != 0:
                leaf_v0 = float(W[10][SC_S0] - W[10][SC_S1])
                leaf_w0 = 1.0 if leaf_v0 > 0 else (0.0 if leaf_v0 < 0 else 0.5)
                break
            tile = W[10][SC_CUR]
            ch = ech[best]
            while ch >= 0 and ktile[ch] != tile:
                ch = sib[ch]
            node = ch  # 無ければ -1（作る）
        # 逆伝播（報酬は勝つ確率と点差の tanh の重み付き平均、KataGo と同じ。手番側の視点）
        r0 = (leaf_w0 + SCORE_UTIL * (0.5 + 0.5 * np.tanh(leaf_v0 / scale))) / (1.0 + SCORE_UTIL)
        for q in range(plen):
            nd = pn[q]
            r = r0 if nmover[nd] == 0 else 1.0 - r0
            nvis[nd] += 1
            nw[nd] += r
            e = pe[q]
            if e >= 0:
                en[e] += 1
                ew[e] += r
    k = ecnt[root_node]
    o = estart[root_node]
    for j in range(k):
        e = o + j
        out_cell[j] = ea[e]
        out_g[j] = eb[e]
        out_n[j] = en[e]
        for c in range(MAXP):
            out_m[j, c] = 0
        m = ech[e]
        if m >= 0:
            for jj in range(ecnt[m]):
                e2 = estart[m] + jj
                out_m[j, ea[e2] + 1] = en[e2]
    out_q[0] = nw[root_node] / max(1, nvis[root_node])
    if gm > 0:
        # 指す手: 候補のうち一番多く読んだ手の中で g + ロジット + σ(Q) が最大。目標: softmax(ロジット + σ(完成 Q))
        _completed_sigma(root_node, o, k, ep, en, ew, nraw, gum[1], gum[2], sig)
        mxn = 0
        for j in range(k):
            if cons[j]:
                mxn = max(mxn, en[o + j])
        bj = -1
        bv = -1e30
        for j in range(k):
            if cons[j] and en[o + j] == mxn and gmb[j] + sig[j] > bv:
                bv = gmb[j] + sig[j]
                bj = j
        meta[3] = bj
        mx = -1e30
        for j in range(k):
            sig[j] += np.log(ep[o + j] + 1e-30)
            mx = max(mx, sig[j])
        z = 0.0
        for j in range(k):
            sig[j] = np.exp(sig[j] - mx)
            z += sig[j]
        for j in range(k):
            out_n[j] = round(10000.0 * sig[j] / z)
        root_node = -1  # Gumbel では木を引き継がない
    meta[0] = root_node
    meta[1] = nn
    meta[2] = ne
    return k


class Tree:
    """`search_tree` の木（呼び出しをまたいで使う）。cap は節点の数の上限。"""

    def __init__(self, cap: int):
        self.a = (
            np.zeros(cap, np.int8), np.zeros(cap, np.int8), np.zeros(cap, np.int32),
            np.zeros(cap, np.int32), np.zeros(cap, np.int32), np.zeros(cap, np.float64),
            np.zeros(cap, np.int16), np.full(cap, -1, np.int32),
            np.zeros(cap * 64 + 8192, np.int32), np.zeros(cap * 64 + 8192, np.int16),
            np.zeros(cap * 64 + 8192, np.float64), np.zeros(cap * 64 + 8192, np.int32),
            np.zeros(cap * 64 + 8192, np.float64), np.full(cap * 64 + 8192, -1, np.int32),
            np.zeros(cap, np.float64),
        )  # fmt: skip
        self.meta = np.array([-1, 0, 0, -1], np.int64)  # 根・節点の数・辺の数・Gumbel で指す手

    def reset(self):
        self.meta[:] = (-1, 0, 0, -1)


@njit(cache=True)
def advance(meta, estart, ecnt, ech, ea, ktile, sib, j, piece, tile):
    """根の j 番目の配置・ミープル piece を指し、次のタイル tile を引いたあとの局面を根にする（無ければ -1）。"""
    r = meta[0]
    new = -1
    if r >= 0:
        m = ech[estart[r] + j]
        if m >= 0:
            for q in range(ecnt[m]):
                e2 = estart[m] + q
                if ea[e2] == piece:
                    ch = ech[e2]
                    while ch >= 0 and ktile[ch] != tile:
                        ch = sib[ch]
                    new = ch
                    break
    meta[0] = new


def search(
    root, T, P, p, sims, cpuct, scale, fpu, noise_eps, noise_alpha, stamp, stamp_box, oc, og,
    out_cell, out_g, out_n, out_m, out_q, gum=None,
):  # fmt: skip
    """木を引き継がない1回の探索（`search_tree` を新しい木で呼ぶ）。"""
    t = Tree(2 * sims + 8)
    gum = np.zeros(3) if gum is None else gum
    return search_tree(
        root, T, P, p, sims, cpuct, scale, fpu, noise_eps, noise_alpha, stamp, stamp_box, oc, og,
        out_cell, out_g, out_n, out_m, out_q, *t.a, t.meta, gum,
    )  # fmt: skip


# ---- 自己対戦（記録は小さく） -------------------------------------------------------


class SelfPlay:
    """1プロセスぶんの自己対戦。`play` が1局指して、小さな記録（dict）を返す。"""

    def __init__(self, fast, seed: int, sims_full=400, sims_fast=80, p_full=0.25, temp_moves=8,
                 cpuct=1.5, scale=20.0, fpu=0.1, noise_eps=0.25, noise_alpha=0.3,
                 gumbel_m=0, c_visit=50.0, c_scale=0.1):  # fmt: skip
        from .fast import seed_rng

        self.fast = fast
        seed_rng(seed)
        self.rng = np.random.default_rng(seed)
        if gumbel_m > 0:
            noise_eps = 0.0
        self.cfg = (
            sims_full,
            sims_fast,
            p_full,
            temp_moves,
            cpuct,
            scale,
            fpu,
            noise_eps,
            noise_alpha,
        )
        # gumbel_m > 0: Gumbel AlphaZero（雑音・温度は使わず、Gumbel が手の散らばりを作る。mctx の既定値）
        self.gum = np.array([gumbel_m, c_visit, c_scale], float)
        n = 145 * 145 // 4
        self.out_cell = np.zeros(MAXMOVES, np.int32)
        self.out_g = np.zeros(MAXMOVES, np.int16)
        self.out_n = np.zeros(MAXMOVES, np.int32)
        self.out_m = np.zeros((MAXMOVES, MAXP), np.int32)
        self.out_q = np.zeros(1)
        self.oc = np.zeros(n, np.int32)
        self.og = np.zeros(n, np.int16)
        # 木は手をまたいで引き継ぐ（入りきらなくなったら作り直す。1手の最大の読みの4倍の大きさ）
        self.tree = Tree(4 * (2 * max(sims_full, sims_fast) + 4))

    def deck(self):
        ts = self.fast.ts
        d = [i for i, t in enumerate(ts.types) for _ in range(t.count)]
        d.remove(ts.start)
        self.rng.shuffle(d)
        return d

    def think(self, S, p, sims, noise_eps):
        _sims_full, _sims_fast, _p_full, _temp_moves, cpuct, scale, fpu, _, alpha = self.cfg
        sc = self.fast.scratch
        k = search_tree(
            S, self.fast.T, self.fast.P, p, sims, cpuct, scale, fpu, noise_eps, alpha,
            sc.stamp, sc.stamp_box, self.oc, self.og,
            self.out_cell, self.out_g, self.out_n, self.out_m, self.out_q, *self.tree.a, self.tree.meta,
            self.gum,
        )  # fmt: skip
        return k

    def advance(self, j, piece, tile):
        """指した手（根の j 番目の配置・ミープル piece）と次に引いたタイルの先を、次の手の根にする。"""
        a = self.tree.a
        advance(self.tree.meta, a[2], a[3], a[13], a[8], a[6], a[7], j, piece, tile)

    def pick(self, k, sample: bool):
        if self.gum[0] > 0:
            # Gumbel: 探索が選んだ手を指す。ミープルはその下で一番多く読んだもの
            j = int(self.tree.meta[3])
            m = self.out_m[j]
            return j, (int(np.argmax(m)) - 1 if m.sum() > 0 else -1)
        n = self.out_n[:k].astype(float)
        if sample and n.sum() > 0:
            j = int(self.rng.choice(k, p=n / n.sum()))
        else:
            j = int(np.flatnonzero(n == n.max())[self.rng.integers((n == n.max()).sum())])
        m = self.out_m[j].astype(float)
        if m.sum() == 0:
            piece = -1
        elif sample:
            piece = int(self.rng.choice(MAXP, p=m / m.sum())) - 1
        else:
            piece = int(np.argmax(m)) - 1
        return j, piece

    def play(self, p):
        p = upgrade(p)
        sims_full, sims_fast, p_full, temp_moves, *_ = self.cfg
        noise = self.cfg[7]
        fast = self.fast
        deck = self.deck()
        S = fast.new_game(deck)
        self.tree.reset()
        sc = fast.scratch
        moves, full_t, pv, mv = [], [], [], []
        t = 0
        while S[10][SC_OVER] == 0:
            full = self.rng.random() < p_full
            k = self.think(S, p, sims_full if full else sims_fast, noise if full else 0.0)
            j, piece = self.pick(k, sample=full and t < temp_moves)
            if full:
                full_t.append(t)
                pv.append(self.out_n[:k].copy())
                mv.append(self.out_m[j].copy())
            cell, g = int(self.out_cell[j]), int(self.out_g[j])
            moves.append((cell, g, piece))
            apply_move(
                S, fast.T, fast.P, cell, g, piece, sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g
            )
            self.advance(j, piece, int(S[10][SC_CUR]))
            t += 1
        return dict(  # noqa: C408
            deck=np.array(deck, np.int8), moves=np.array(moves, np.int32).reshape(-1, 3),
            full_t=np.array(full_t, np.int16), pv=pv, mv=np.array(mv, np.int32).reshape(-1, MAXP),
            z=float(S[10][SC_S0] - S[10][SC_S1]),
        )  # fmt: skip


def save_games(path, games: list[dict], meta: dict) -> None:
    """自己対戦の記録をまとめて npz に書く（1局 数KB）。"""
    import json

    G = len(games)
    moff = np.zeros(G + 1, np.int64)
    foff = np.zeros(G + 1, np.int64)
    for i, g in enumerate(games):
        moff[i + 1] = moff[i] + len(g["moves"])
        foff[i + 1] = foff[i] + len(g["full_t"])
    pvs = [v for g in games for v in g["pv"]]
    poff = np.zeros(len(pvs) + 1, np.int64)
    for i, v in enumerate(pvs):
        poff[i + 1] = poff[i] + len(v)
    np.savez_compressed(
        path,
        decks=np.array([g["deck"] for g in games], np.int8).reshape(G, -1),
        moves=np.concatenate([g["moves"] for g in games]) if G else np.zeros((0, 3), np.int32),
        moff=moff,
        z=np.array([g["z"] for g in games]),
        full_t=np.concatenate([g["full_t"] for g in games]) if G else np.zeros(0, np.int16),
        foff=foff,
        pv=np.concatenate(pvs).astype(np.int32) if pvs else np.zeros(0, np.int32),
        poff=poff,
        mv=np.concatenate([g["mv"] for g in games]) if G else np.zeros((0, MAXP), np.int32),
        meta=np.array(json.dumps(meta)),
    )


def split_games_file(path, max_bytes: int) -> list:
    """記録 path が max_bytes を超えるなら、局の切れ目でほぼ同じ大きさに分けて <名前>-p<i>.npz に書き、その一覧を返す。
    超えなければ [path]。GitHub は1ファイル100MBまでなので、PC の記録（az_local.py）を分けて置くのに使う。"""
    from pathlib import Path

    path = Path(path)
    size = path.stat().st_size
    if size <= max_bytes:
        return [path]
    d = dict(np.load(path))
    G = len(d["z"])
    k = min(G, -(-size // max_bytes))
    cuts = [round(G * i / k) for i in range(k + 1)]
    moff, foff, poff = d["moff"], d["foff"], d["poff"]
    outs = []
    for i in range(k):
        a, b = cuts[i], cuts[i + 1]
        fa, fb = foff[a], foff[b]
        part = dict(  # noqa: C408
            decks=d["decks"][a:b],
            moves=d["moves"][moff[a] : moff[b]],
            moff=moff[a : b + 1] - moff[a],
            z=d["z"][a:b],
            full_t=d["full_t"][fa:fb],
            foff=foff[a : b + 1] - fa,
            pv=d["pv"][poff[fa] : poff[fb]],
            poff=poff[fa : fb + 1] - poff[fa],
            mv=d["mv"][fa:fb],
            meta=d["meta"],
        )
        q = path.with_name(f"{path.stem}-p{i}.npz")
        np.savez_compressed(q, **part)
        outs.append(q)
    return outs


# ---- 学習用に局面を作り直す ----------------------------------------------------------

TW = 80  # 記録するトークンの幅（1局面で実際は多くても60ほど）


@njit(cache=True)
def _write_after(Y, T, P, mover, f, tok, F, TK, NK, TV, TM, r):
    """置いた直後の局面 Y を行 r に書く（手番 mover の視点の特徴と、両視点のトークン）。"""
    NN = NT * P
    pts = np.zeros(NN, np.int32)
    end_points(Y, T, P, pts)
    mf = np.empty(NN, np.int32)
    min_fit(Y, T, P, mf)
    features_with(Y, T, P, mover, f, pts, mf)
    for q in range(NF):
        F[r, q] = f[q]
    for v in range(2):
        n = tokens_with(Y, T, P, mover if v == 0 else 1 - mover, tok, pts, mf)
        n = min(n, TW)
        for q in range(n):
            TK[r, v, q] = tok[q]
        NK[r, v] = n
    TM[r] = 0
    TV[r] = 0.0


@njit(cache=True)
def extract(
    S, T, P, chosen_cell, chosen_g, stamp, stamp_box, oc, og, VF, VT, VN, F, TK, NK, TV, TM, r0
):
    """局面 S の学習用の行を作る。VF/VT/VN[2] に両視点の価値の入力、F/TK/NK/TV/TM[r0:] に
    根の配置（ミープルなし、`gen_placements` の順）とその後に選んだ配置のミープルの選択肢（置かない・断片の順）の
    置いた直後の局面を書く。戻り値 (配置の数, ミープルの選択肢の数, 選択肢の断片番号の並び)。"""
    f = np.zeros(NF)
    tok = np.empty(MAXTOK, np.int64)
    NN = NT * P
    pts = np.zeros(NN, np.int32)
    end_points(S, T, P, pts)
    mf = np.empty(NN, np.int32)
    min_fit(S, T, P, mf)
    for v in range(2):
        features_with(S, T, P, v, f, pts, mf)
        for q in range(NF):
            VF[v, q] = f[q]
        n = min(tokens_with(S, T, P, v, tok, pts, mf), TW)
        for q in range(n):
            VT[v, q] = tok[q]
        VN[v] = n
    mover = S[10][SC_PL]
    stamp_box[0] += 1
    k = gen_placements(S, T, S[10][SC_CUR], stamp, stamp_box[0], oc, og, False)
    cells = oc[:k].copy()
    gs = og[:k].copy()
    Y = copy_state(S)
    last = is_last(S)
    r = r0
    for j in range(k):
        copy_small(Y, S)  # 盤は置いたマスだけ戻す（下）
        if last:
            apply_move(Y, T, P, cells[j], gs[j], -1, stamp, stamp_box, oc, og)
            d = float(Y[10][SC_S0] - Y[10][SC_S1])
            TV[r] = d if mover == 0 else -d
            TM[r] = 1
            NK[r, 0] = 0
            NK[r, 1] = 0
        else:
            apply_nodraw(Y, T, P, cells[j], gs[j], -1)
            _write_after(Y, T, P, mover, f, tok, F, TK, NK, TV, TM, r)
        Y[0][cells[j]] = S[0][cells[j]]
        r += 1
    pieces = np.zeros(MAXP, np.int64)
    cnt = 1
    pieces[0] = -1
    if S[10][SC_SUP0 + mover] > 0:
        for pi in range(T[1][chosen_g]):
            if piece_free(S, T, P, chosen_cell, chosen_g, pi):
                pieces[cnt] = pi
                cnt += 1
    for j in range(cnt):
        copy_small(Y, S)
        if last:
            apply_move(Y, T, P, chosen_cell, chosen_g, pieces[j], stamp, stamp_box, oc, og)
            d = float(Y[10][SC_S0] - Y[10][SC_S1])
            TV[r] = d if mover == 0 else -d
            TM[r] = 1
            NK[r, 0] = 0
            NK[r, 1] = 0
        else:
            apply_nodraw(Y, T, P, chosen_cell, chosen_g, pieces[j])
            _write_after(Y, T, P, mover, f, tok, F, TK, NK, TV, TM, r)
        Y[0][chosen_cell] = S[0][chosen_cell]
        r += 1
    return k, cnt, pieces


class Batch:
    """学習の材料（局面の価値の行と、方策の行のまとまり）。"""

    def __init__(self, cap_pos, cap_rows):
        self.VF = np.zeros((cap_pos, 2, NF))
        self.VT = np.zeros((cap_pos, 2, TW), np.int16)
        self.VN = np.zeros((cap_pos, 2), np.int16)
        self.Z = np.zeros(cap_pos)
        self.F = np.zeros((cap_rows, NF), np.float32)
        self.TK = np.zeros((cap_rows, 2, TW), np.int16)
        self.NK = np.zeros((cap_rows, 2), np.int16)
        self.TV = np.zeros(cap_rows)
        self.TM = np.zeros(cap_rows, np.int8)
        self.PI = np.zeros(cap_rows)  # 方策の目標（まとまりの中で和1）
        self.gstart = []  # まとまりの開始行
        self.gpos = []  # まとまりの局面
        self.n = 0
        self.r = 0


def load_positions(fast, path, batch: Batch, games=None, rng=None, sample=1.0):
    """npz の記録を再生して batch に足す（入りきらない局は残す）。戻り値は使った局の数。

    sample < 1 なら、1局の記録した局面からその割合だけ無作為に選んで学ぶ（AlphaZero・KataGo と同じく、
    ためた記録から局面を抜き出して学ぶ。同じ学習の量でより多くの局を使い、1局の中の似た局面の偏りを減らす）。"""
    rng = rng or np.random.default_rng(0)
    d = path if isinstance(path, dict) else np.load(path)  # 展開済みの記録（dict）も受け取る
    decks, moves, moff, z = d["decks"], d["moves"], d["moff"], d["z"]
    full_t, foff, pv, poff, mv = d["full_t"], d["foff"], d["pv"], d["poff"], d["mv"]
    sc = fast.scratch
    T, P = fast.T, fast.P
    idx = range(len(decks)) if games is None else games
    used = 0
    vt = np.zeros((2, NF))
    for gi in idx:
        need_pos = int(foff[gi + 1] - foff[gi])
        need_rows = int(poff[foff[gi + 1]] - poff[foff[gi]]) + need_pos * MAXP
        if batch.n + need_pos > len(batch.Z) or batch.r + need_rows > len(batch.TV):
            break
        S = fast.new_game(list(decks[gi]))
        fl = {int(full_t[q]): q for q in range(foff[gi], foff[gi + 1])}
        if sample < 1.0 and fl:
            keep = max(1, round(len(fl) * sample))
            ts = sorted(fl)
            pick = set(rng.choice(len(ts), size=keep, replace=False).tolist())
            fl = {ts[i]: fl[ts[i]] for i in range(len(ts)) if i in pick}
        for t in range(int(moff[gi + 1] - moff[gi])):
            cell, g, piece = (int(x) for x in moves[moff[gi] + t])
            if t in fl:
                q = fl[t]
                b = batch
                k, cnt, pieces = extract(
                    S, T, P, cell, g, sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g,
                    vt, b.VT[b.n], b.VN[b.n], b.F, b.TK, b.NK, b.TV, b.TM, b.r,
                )  # fmt: skip
                b.VF[b.n] = vt
                b.Z[b.n] = z[gi]
                visits = pv[poff[q] : poff[q + 1]].astype(float)
                if len(visits) != k or visits.sum() <= 0:
                    # 記録と再生が食い違う局面は学びに使わない（1局面の不一致で学習役全体を止めない）
                    print(
                        f"記録の配置の数が合いません（局 {gi} 手 {t}: {len(visits)} と {k}）。飛ばします"
                    )
                    apply_move(
                        S, T, P, cell, g, piece, sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g
                    )
                    continue
                b.PI[b.r : b.r + k] = visits / visits.sum()
                b.gstart.append(b.r)
                b.gpos.append(b.n)
                mvis = np.array([mv[q, pieces[j] + 1] for j in range(cnt)], float)
                if cnt > 1 and mvis.sum() > 0:
                    b.PI[b.r + k : b.r + k + cnt] = mvis / mvis.sum()
                    b.gstart.append(b.r + k)
                    b.gpos.append(b.n)
                    b.r += k + cnt
                else:
                    b.r += k
                b.n += 1
            apply_move(S, T, P, cell, g, piece, sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g)
        used += 1
    return used


# ---- 学習（numpy・scipy の疎行列） -----------------------------------------------------


def _crelu(x):
    return np.clip(x, 0.0, 1.0)


def _mlp_fwd(W, b, w, x, y):
    h = np.concatenate([x, y], 1)
    hc = _crelu(h)
    z = hc @ W + b
    zc = _crelu(z)
    return zc @ w, (h, hc, z, zc)


def _mlp_bwd(W, w, c, dout, g, kW, kb, kw, extra=()):
    """逆伝播。extra は同じ隠れ層の別の出口 (dout2, w2, kw2) の並び（勝ち負けの出口）。"""
    h, hc, z, zc = c
    g[kw] += zc.T @ dout
    dzc = np.outer(dout, w)
    for d2, w2, k2 in extra:
        g[k2] += zc.T @ d2
        dzc = dzc + np.outer(d2, w2)
    dz = dzc * ((z > 0) & (z < 1))
    g[kW] += hc.T @ dz
    g[kb] += dz.sum(0)
    dh = (dz @ W.T) * ((h > 0) & (h < 1))
    H = dh.shape[1] // 2
    return dh[:, :H], dh[:, H:]


def _csr(tok, cnt, nt):
    import scipy.sparse as sp

    cnt = cnt.astype(np.int64)
    mask = np.arange(tok.shape[1])[None, :] < cnt[:, None]
    indptr = np.concatenate([[0], np.cumsum(cnt)])
    ind = tok[mask].astype(np.int64)
    return sp.csr_matrix((np.ones(len(ind)), ind, indptr), shape=(len(cnt), nt))


def _groups(b):
    """Batch のまとまりの開始行と局面を配列で（作り直すたびに写さないよう、長さが変わるまで使い回す）。"""
    c = getattr(b, "_gcache", None)
    if c is None or c[0] != len(b.gpos):
        c = (len(b.gpos), np.array([*b.gstart, b.r]), np.array(b.gpos))
        b._gcache = c
    return c[1], c[2]


def _ranges(lo, hi):
    """[lo[i], hi[i]) を順につないだ番号（np.concatenate([np.arange(l, h) ...]) と同じ）。"""
    lo = np.asarray(lo, np.int64)
    n = np.asarray(hi, np.int64) - lo
    tot = int(n.sum())
    if tot == 0:
        return np.zeros(0, np.int64)
    starts = np.cumsum(n) - n
    return np.repeat(lo - starts, n) + np.arange(tot)


def _remap(m, touched):
    """疎行列 m の列番号を touched（昇順・一意）の中の位置に詰め直す。"""
    import scipy.sparse as sp

    return sp.csr_matrix(
        (m.data, np.searchsorted(touched, m.indices), m.indptr), shape=(m.shape[0], len(touched))
    )


class Learner:
    """Adam で方策と価値を学ぶ。埋め込みは出てきた行だけ動かす（LazyAdam）。"""

    def __init__(self, p, lr=1e-3, lin_lr=1e-4, l2=1e-6, cv=0.01, cw=1.0):
        self.d = unpack(np.asarray(p, float))
        self.lr, self.lin_lr, self.l2, self.cv, self.cw = lr, lin_lr, l2, cv, cw
        self.m1 = {k: np.zeros_like(v) for k, v in self.d.items()}
        self.m2 = {k: np.zeros_like(v) for k, v in self.d.items()}
        self.step = 0

    def packed(self):
        return pack(self.d)

    def save_opt(self, path) -> None:
        """Adam の状態（1次・2次の平均と歩数）を保存する。世代をまたいで引き継ぐ（AlphaZero・KataGo と同じく、学習は1本の続き）。"""
        arrs = {f"m1_{k}": v for k, v in self.m1.items()} | {
            f"m2_{k}": v for k, v in self.m2.items()
        }
        np.savez(path, step=np.array(self.step), **arrs)

    def load_opt(self, path) -> bool:
        """save_opt の状態を読む。網の形が変わっていたら読まずに False（新しく始める）。"""
        z = np.load(path)
        for k, v in self.d.items():
            if f"m1_{k}" in z.files and z[f"m1_{k}"].shape != v.shape:
                return False
        for k in self.d:
            if f"m1_{k}" in z.files:  # 新しく足した重み（勝ち負けの出口など）は0から
                self.m1[k] = z[f"m1_{k}"].astype(float)
                self.m2[k] = z[f"m2_{k}"].astype(float)
        self.step = int(z["step"])
        return True

    def _value(self, F, M1, M2):
        d = self.d
        a1 = M1 @ d["E"] + d["b0"]
        a2 = M2 @ d["E"] + d["b0"]
        o1, c1 = _mlp_fwd(d["W1"], d["b1"], d["w2"], a1, a2)
        o2, c2 = _mlp_fwd(d["W1"], d["b1"], d["w2"], a2, a1)
        return F @ d["lin"] + o1 - o2, (a1, a2, c1, c2)

    def _win(self, v, cache):
        """勝つ確率のロジット（評価の evaluate と同じ式）。"""
        d = self.d
        c1, c2 = cache[2], cache[3]
        return d["wc"][0] * v + c1[3] @ d["ww"] - c2[3] @ d["ww"]

    def _value_bwd(self, F, M1, M2, cache, dv, g, dw=None):
        """dv は点差の予測への勾配、dw は勝つ確率のロジットの「網の部分」への勾配。"""
        d = self.d
        _a1, _a2, c1, c2 = cache
        g["lin"] += F.T @ dv
        e1 = () if dw is None else ((dw, d["ww"], "ww"),)
        e2 = () if dw is None else ((-dw, d["ww"], "ww"),)
        dx1, dy1 = _mlp_bwd(d["W1"], d["w2"], c1, dv, g, "W1", "b1", "w2", e1)
        dx2, dy2 = _mlp_bwd(d["W1"], d["w2"], c2, -dv, g, "W1", "b1", "w2", e2)
        return dx1 + dy2, dy1 + dx2  # d a1, d a2

    def losses(self, b: Batch, pos):
        """局面 pos（Batch の番号）の (点差の損失, 方策の損失, 勾配, 動かす埋め込みの行, 勝ち負けの損失)。"""
        d = self.d
        nt = d["E"].shape[0]
        g = {k: np.zeros(v.shape) for k, v in d.items() if k != "E"}
        # 価値: 両視点
        F = np.concatenate([b.VF[pos, 0], b.VF[pos, 1]])
        M1 = _csr(
            np.concatenate([b.VT[pos, 0], b.VT[pos, 1]]),
            np.concatenate([b.VN[pos, 0], b.VN[pos, 1]]),
            nt,
        )
        M2 = _csr(
            np.concatenate([b.VT[pos, 1], b.VT[pos, 0]]),
            np.concatenate([b.VN[pos, 1], b.VN[pos, 0]]),
            nt,
        )
        y = np.concatenate([b.Z[pos], -b.Z[pos]])
        v, cache = self._value(F, M1, M2)
        err = v - y
        lv = float(np.mean(err**2))
        dv = 2 * err * self.cv / len(y)
        # 勝ち負け（引き分けは 0.5）の交差エントロピー
        t = (y > 0) + 0.5 * (y == 0)
        wl = self._win(v, cache)
        pw = 1 / (1 + np.exp(-np.clip(wl, -30, 30)))
        lw = float(-np.mean(t * np.log(pw + 1e-12) + (1 - t) * np.log(1 - pw + 1e-12)))
        dwl = (pw - t) * self.cw / len(y)
        g["wc"][0] += float((dwl * v).sum())
        dv = dv + dwl * d["wc"][0]
        da1, da2 = self._value_bwd(F, M1, M2, cache, dv, g, dwl)
        g["b0"] += da1.sum(0) + da2.sum(0)
        da_v = (da1, da2)
        # 方策: 局面に属するまとまり（まとまりは局面の順に並ぶので、二分探索で範囲を取る）
        gs, gp = _groups(b)
        ps = np.unique(np.asarray(pos))
        sel = _ranges(np.searchsorted(gp, ps, "left"), np.searchsorted(gp, ps, "right"))
        lens = gs[sel + 1] - gs[sel]
        rows = _ranges(gs[sel], gs[sel + 1])
        seg = np.repeat(np.arange(len(sel)), lens)
        Fp = b.F[rows].astype(float)
        P1 = _csr(b.TK[rows, 0], b.NK[rows, 0], nt)
        P2 = _csr(b.TK[rows, 1], b.NK[rows, 1], nt)
        term = b.TM[rows] == 1
        va, cv_ = self._value(Fp, P1, P2)
        va = np.where(term, b.TV[rows], va)
        a1, a2 = cv_[0], cv_[1]
        q, cq = _mlp_fwd(d["Wp"], d["bp"], d["wp"], a1, a2)
        q = np.where(term, 0.0, q)
        pa = d["pa"][0]
        logit = pa * va + q
        starts = np.concatenate([[0], np.cumsum(lens)[:-1]])
        mx = np.maximum.reduceat(logit, starts)
        e = np.exp(logit - mx[seg])
        s = np.add.reduceat(e, starts)
        prob = e / s[seg]
        pi = b.PI[rows]
        lp = float(-(pi * np.log(prob + 1e-12)).sum() / len(sel))
        ent = float(-(pi * np.log(pi + 1e-12)).sum() / len(sel))
        dl = (prob - pi) / len(sel)
        g["pa"][0] += float((dl * va).sum())
        dva = np.where(term, 0.0, dl * pa)
        dq = np.where(term, 0.0, dl)
        dp1, dp2 = _mlp_bwd(d["Wp"], d["wp"], cq, dq, g, "Wp", "bp", "wp")
        dpa1, dpa2 = self._value_bwd(Fp, P1, P2, cv_, dva, g)
        da1 = dp1 + dpa1
        da2 = dp2 + dpa2
        g["b0"] += da1.sum(0) + da2.sum(0)
        # 埋め込みの勾配は、出てきた行だけを詰めて計算する（全行の密な行列を作らない。足す順は同じなので値も同じ）
        mats = (M1, M2, P1, P2)
        touched = np.unique(np.concatenate([m.indices for m in mats]))
        gc = None
        for m, da in zip(mats, (*da_v, da1, da2), strict=True):
            mc = _remap(m, touched)
            gc = mc.T @ da if gc is None else gc + mc.T @ da
        g["E"] = np.zeros(d["E"].shape)  # 出てこない行は 0（calloc なので確保は安い）
        g["E"][touched] = gc
        return lv, lp - ent, g, touched, lw

    def train(self, b: Batch, bs=64, rng=None, epochs=1):
        """Batch の局面を bs 個ずつ学ぶ。戻り値 (点差の二乗誤差, 方策の KL, 勝ち負けの交差エントロピー) の平均。"""
        rng = rng or np.random.default_rng()
        LV, LP, LW = [], [], []
        for _ in range(epochs):
            perm = rng.permutation(b.n)
            for i in range(0, len(perm), bs):
                lv, lp, g, touched, lw = self.losses(b, perm[i : i + bs])
                self._adam(g, touched)
                LV.append(lv)
                LP.append(lp)
                LW.append(lw)

        def mean(x):
            return float(np.mean(x)) if x else float("nan")

        return mean(LV), mean(LP), mean(LW)

    def _adam(self, g, touched):
        self.step += 1
        b1c, b2c = 1 - 0.9**self.step, 1 - 0.999**self.step
        for k, x in self.d.items():
            if k == "b2":
                continue
            lr = self.lin_lr if k in ("lin", "pa", "wc") else self.lr
            if k == "E":
                gk, m1, m2 = g[k][touched], self.m1[k][touched], self.m2[k][touched]
            else:
                gk, m1, m2 = g[k], self.m1[k], self.m2[k]
            m1 = 0.9 * m1 + 0.1 * gk
            m2 = 0.999 * m2 + 0.001 * gk**2
            upd = lr * (m1 / b1c) / (np.sqrt(m2 / b2c) + 1e-8)
            if k == "E":
                self.m1[k][touched], self.m2[k][touched] = m1, m2
                x[touched] -= upd + lr * self.l2 * x[touched]
            else:
                self.m1[k], self.m2[k] = m1, m2
                if k in ("W1", "Wp"):
                    upd = upd + lr * self.l2 * x
                x -= upd


class AZAgent:
    """対戦用（`run_match.py` の az:sims=800,eval=網.npy）。雑音なし、最多訪問の手を指す。"""

    def __init__(self, n_sims: int = 800, eval_path: str | None = None, seed: int = 0, **_):
        from .fast import Fast

        self.fast = Fast()
        self.p = np.load(eval_path or "models/az_champion.npy")
        assert is_az(self.p), "AlphaZero 型の網ではありません"
        self.p = upgrade(self.p)
        self.sims = int(n_sims)
        self.sp = SelfPlay(self.fast, seed, sims_full=self.sims, noise_eps=0.0)
        self.name = f"az:sims={self.sims}"

    def choose(self, S):
        self.sp.tree.reset()  # 対戦では局面を毎回作り直すので、木は引き継がない
        k = self.sp.think(S, self.p, self.sims, 0.0)
        j, piece = self.sp.pick(k, sample=False)
        return int(self.sp.out_cell[j]), int(self.sp.out_g[j]), piece

    def act(self, state, rng):
        from .fast import C0, G, seed_rng
        from .state import Move

        moves = state.legal_moves()
        if len(moves) == 1:
            return moves[0]
        seed_rng(rng.getrandbits(31))
        self.sp.rng = np.random.default_rng(rng.getrandbits(31))
        S = self.fast.new_game(state.deck, getattr(state, "komi", 0))
        for x, y, ti, vi, piece in state.history:
            self.fast.apply(S, x, y, ti, vi, piece)
        cell, g, piece = self.choose(S)
        vi = g - int(self.fast.T[11][state.current])
        return Move(cell // G - C0, cell % G - C0, vi, None if piece < 0 else piece)
