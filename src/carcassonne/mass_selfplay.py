"""大量の速い自己対戦で NNUE 風の評価を TD(λ) で学ぶ（BACKLOG R-029）。

satou「数が圧倒的に足りていない。数をこなしてほしい」（2026-11-29）。今の自己対戦（MCTS 2000〜12000回）は1局に
数分かかり、1日に数百局しか回らない。ここでは探索をせず「全部の手を評価して一番良い手（ときどき無作為）」で
指す速い自己対戦（1局0.1〜1秒）を、GitHub Actions の多数のジョブで並列に回し、各ジョブが自分の対局から
オンラインで学び、ジョブの終わりに重みを平均する（federated averaging）。TD-Gammon と同じ考え方。

- `play_game`（Numba）: 1局を最後まで指し、各手番の着手後の局面について、両視点の38特徴とトークンを記録する。
- `Learner`: 記録から TD(λ) の目標（今の網の値と終局の得点差）を作り、Adam で網（と線形の部分）を学ぶ。
- 局面はデータとして残さない（容量を使わない）。残るのは重みだけ。
"""

from __future__ import annotations

import numpy as np
from numba import njit

from .fast import (
    NT,
    SC_CUR,
    SC_OVER,
    SC_PL,
    SC_S0,
    SC_S1,
    SC_SUP0,
    apply_move,
    end_points,
    gen_placements,
    piece_free,
)
from .fast_eval import NF, features_with, min_fit
from .fast_mcts import copy_into, next_tile_reply_value
from .nnue import MAXTOK, Net, evaluate, pack, tokens_with, unpack

MAXPOS = NT  # 1局の手番の数の上限


@njit(cache=True)
def _record(S, T, P, F, TK, NK, row, f):
    """局面 S を両視点（0, 1）で記録する。F[row, v] に特徴、TK[row, v] にトークン、NK[row, v] に個数。"""
    NN = NT * P
    pts = np.zeros(NN, np.int32)
    end_points(S, T, P, pts)
    mf = np.empty(NN, np.int32)
    min_fit(S, T, P, mf)
    tok = np.empty(MAXTOK, np.int64)
    for v in range(2):
        features_with(S, T, P, v, f, pts, mf)
        for q in range(NF):
            F[row, v, q] = f[q]
        n = tokens_with(S, T, P, v, tok, pts, mf)
        for q in range(n):
            TK[row, v, q] = tok[q]
        NK[row, v] = n


@njit(cache=True)
def play_game(
    S, Z, T, P, w, mode, w1, mode1, eps, fbuf, stamp, stamp_box, out_cell, out_g, rc, rg, F, TK, NK
):
    """S（init 済み）から終局まで速い自己対戦を指す。各着手のあとの局面を記録し、記録した数を返す。

    手番 0 は (w, mode)、手番 1 は (w1, mode1) の評価で指す（自己対戦では同じものを渡す）。
    手の選び方: 確率 eps で合法手から無作為、それ以外は着手後の局面の評価（手番の人の視点）が最大の手。
    終局する手は実際の得点差で比べる。戻り値の後、S は終局の状態（S[10][SC_S0], S[10][SC_S1] が得点）。
    """
    n = 0
    while S[10][SC_OVER] == 0:
        mover = S[10][SC_PL]
        t = S[10][SC_CUR]
        stamp_box[0] += 1
        k = gen_placements(S, T, t, stamp, stamp_box[0], out_cell, out_g, False)
        for q in range(k):
            rc[q] = out_cell[q]
            rg[q] = out_g[q]
        # 手の一覧（配置×断片）を数える
        nm = 0
        for q in range(k):
            npc = T[1][rg[q]] if S[10][SC_SUP0 + mover] > 0 else 0
            for pi in range(-1, npc):
                if pi >= 0 and not piece_free(S, T, P, rc[q], rg[q], pi):
                    continue
                nm += 1
        pick = -1
        if np.random.random() < eps:
            pick = np.random.randint(0, nm)
        best = -1e30
        bq = 0
        bp = -1
        j = 0
        for q in range(k):
            npc = T[1][rg[q]] if S[10][SC_SUP0 + mover] > 0 else 0
            for pi in range(-1, npc):
                if pi >= 0 and not piece_free(S, T, P, rc[q], rg[q], pi):
                    continue
                if pick >= 0:
                    if j == pick:
                        bq = q
                        bp = pi
                    j += 1
                    continue
                j += 1
                copy_into(Z, S)
                apply_move(Z, T, P, rc[q], rg[q], pi, stamp, stamp_box, out_cell, out_g)
                if Z[10][SC_OVER] != 0:
                    d = float(Z[10][SC_S0] - Z[10][SC_S1])
                    v = d if mover == 0 else -d
                else:
                    if mover == 0:
                        v = evaluate(Z, T, P, mover, fbuf, w, mode)
                    else:
                        v = evaluate(Z, T, P, mover, fbuf, w1, mode1)
                v += np.random.random() * 1e-6  # 同点を無作為に分ける
                if v > best:
                    best = v
                    bq = q
                    bp = pi
        apply_move(S, T, P, rc[bq], rg[bq], bp, stamp, stamp_box, out_cell, out_g)
        if S[10][SC_OVER] == 0 and n < F.shape[0]:
            _record(S, T, P, F, TK, NK, n, fbuf)
            n += 1
    return n


@njit(cache=True)
def play_game_search(
    S,
    Z,
    T,
    P,
    w,
    mode,
    topk,
    eps,
    fbuf,
    stamp,
    stamp_box,
    out_cell,
    out_g,
    rc,
    rg,
    F,
    TK,
    NK,
    LB,
    MV,
):
    """将棋・チェスの NNUE の教師作り（elmo 式）に合わせた自己対戦（R-030）。

    各手番で、全部の手を1手読みの評価で並べ、上位 topk 手だけを「相手が次に引くタイルごとの相手の一番良い返し手」
    まで読んで（`next_tile_reply_value`、未公開のタイルの枚数で平均）一番良い手を指す。確率 eps で上位からの無作為。
    着手後の局面を記録し、LB[n] にその手の読みの値（手番の人の視点）、MV[n] に手番の人を書く。記録した数を返す。
    """
    n = 0
    kc = np.empty(topk, np.int32)
    kg = np.empty(topk, np.int16)
    kp = np.empty(topk, np.int32)
    kv = np.empty(topk, np.float64)
    while S[10][SC_OVER] == 0:
        mover = S[10][SC_PL]
        t = S[10][SC_CUR]
        stamp_box[0] += 1
        k = gen_placements(S, T, t, stamp, stamp_box[0], out_cell, out_g, False)
        for q in range(k):
            rc[q] = out_cell[q]
            rg[q] = out_g[q]
        nk = 0
        for q in range(k):
            npc = T[1][rg[q]] if S[10][SC_SUP0 + mover] > 0 else 0
            for pi in range(-1, npc):
                if pi >= 0 and not piece_free(S, T, P, rc[q], rg[q], pi):
                    continue
                copy_into(Z, S)
                apply_move(Z, T, P, rc[q], rg[q], pi, stamp, stamp_box, out_cell, out_g)
                if Z[10][SC_OVER] != 0:
                    d = float(Z[10][SC_S0] - Z[10][SC_S1])
                    v = d if mover == 0 else -d
                else:
                    v = evaluate(Z, T, P, mover, fbuf, w, mode)
                v += np.random.random() * 1e-6
                # 上位 topk を値の大きい順に保つ
                if nk < topk:
                    j = nk
                    nk += 1
                elif v > kv[nk - 1]:
                    j = nk - 1
                else:
                    continue
                while j > 0 and kv[j - 1] < v:
                    kc[j] = kc[j - 1]
                    kg[j] = kg[j - 1]
                    kp[j] = kp[j - 1]
                    kv[j] = kv[j - 1]
                    j -= 1
                kc[j] = rc[q]
                kg[j] = rg[q]
                kp[j] = pi
                kv[j] = v
        vals = next_tile_reply_value(
            S, T, P, kc[:nk], kg[:nk], kp[:nk], w, mode, fbuf, stamp, stamp_box, out_cell, out_g
        )
        b = 0
        bv = -1e30
        for j in range(nk):
            x = vals[j] if not np.isnan(vals[j]) else kv[j]
            vals[j] = x
            if x > bv:
                bv = x
                b = j
        if nk > 1 and np.random.random() < eps:
            b = np.random.randint(0, nk)
        apply_move(S, T, P, kc[b], kg[b], kp[b], stamp, stamp_box, out_cell, out_g)
        if S[10][SC_OVER] == 0 and n < F.shape[0]:
            _record(S, T, P, F, TK, NK, n, fbuf)
            LB[n] = vals[b]
            MV[n] = mover
            n += 1
    return n


class Games:
    """`play_game` を続けて回し、局面を CSR 形式（`Net.forward` の形）にためる。"""

    def __init__(self, fast, seed: int):
        from .fast import seed_rng

        self.fast = fast
        seed_rng(seed)
        self.rng = np.random.default_rng(seed)
        P = fast.P
        self.Z = None
        self.F = np.zeros((MAXPOS, 2, NF))
        self.TK = np.zeros((MAXPOS, 2, MAXTOK), np.int64)
        self.NK = np.zeros((MAXPOS, 2), np.int64)
        self.f = np.zeros(NF)
        n = 145 * 145 // 4
        self.rc = np.zeros(n, np.int32)
        self.rg = np.zeros(n, np.int16)
        self.P = P
        self.LB = np.zeros(MAXPOS)
        self.MV = np.zeros(MAXPOS, np.int64)

    def deck(self):
        ts = self.fast.ts
        d = [i for i, t in enumerate(ts.types) for _ in range(t.count)]
        d.remove(ts.start)
        self.rng.shuffle(d)
        return d

    def play(self, w, mode, eps, w1=None, mode1=None, deck=None):
        """1局指し、(記録した局面の数, 終局得点差(手番0視点)) を返す。記録は self.F・TK・NK。"""
        from .fast import make_state

        fast = self.fast
        S = fast.new_game(deck if deck is not None else self.deck())
        if self.Z is None:
            self.Z = make_state(self.P)
        sc = fast.scratch
        n = play_game(
            S,
            self.Z,
            fast.T,
            self.P,
            w,
            mode,
            w if w1 is None else w1,
            mode if mode1 is None else mode1,
            eps,
            self.f,
            sc.stamp,
            sc.stamp_box,
            sc.out_cell,
            sc.out_g,
            self.rc,
            self.rg,
            self.F,
            self.TK,
            self.NK,
        )
        d = float(S[10][SC_S0] - S[10][SC_S1])
        return n, d

    def play_search(self, w, mode, topk=3, eps=0.0):
        """`play_game_search` で1局指し、(記録した局面の数, 終局得点差(手番0視点)) を返す。読みの値は self.LB・MV。"""
        from .fast import make_state

        fast = self.fast
        S = fast.new_game(self.deck())
        if self.Z is None:
            self.Z = make_state(self.P)
        sc = fast.scratch
        n = play_game_search(
            S, self.Z, fast.T, self.P, w, mode, topk, eps, self.f, sc.stamp, sc.stamp_box,
            sc.out_cell, sc.out_g, self.rc, self.rg, self.F, self.TK, self.NK, self.LB, self.MV,
        )  # fmt: skip
        return n, float(S[10][SC_S0] - S[10][SC_S1])


def to_rows(F, TK, NK, n, d, LB=None, MV=None):
    """1局の記録を、視点ごとの局面列にする。視点 v の行: 特徴 F[:, v]、自分のトークン TK[:, v]、
    相手のトークン TK[:, 1-v]、終局得点差（v 視点）、読みの値（v 視点、LB が無ければ None）。"""
    out = []
    for v in range(2):
        tm = [TK[i, v, : NK[i, v]] for i in range(n)]
        tt = [TK[i, 1 - v, : NK[i, 1 - v]] for i in range(n)]
        lb = None
        if LB is not None:
            lb = np.where(MV[:n] == v, LB[:n], -LB[:n])
        out.append((F[:n, v].copy(), tm, tt, d if v == 0 else -d, lb))
    return out


def _csr(lists):
    off = np.zeros(len(lists) + 1, np.int64)
    off[1:] = np.cumsum([len(x) for x in lists])
    tok = np.concatenate(lists) if lists else np.zeros(0, np.int64)
    return tok.astype(np.int64), off


class Learner:
    """Adam で網（と、train_lin なら線形の部分）を学ぶ。目標は TD(λ)（同じ視点の局面列なので符号はそのまま）。"""

    NAMES = ("E", "b0", "W1", "b1", "w2")

    def __init__(self, p, lr=3e-4, lam=0.7, l2=1e-5, train_lin=True, lin_lr=1e-5, mix=0.3):
        self.net = Net.from_packed(p)
        self.lr, self.lam, self.l2 = lr, lam, l2
        self.mix = mix  # 読みの値があるとき: 目標 = (1−mix)·読みの値 + mix·TD(λ)（elmo 式）
        self.train_lin, self.lin_lr = train_lin, lin_lr
        names = list(self.NAMES) + (["lin"] if train_lin else [])
        self.m1 = {k: np.zeros_like(getattr(self.net, k)) for k in names}
        self.m2 = {k: np.zeros_like(getattr(self.net, k)) for k in names}
        self.step = 0
        self.names = names

    def targets(self, seqs):
        """seqs: [(F, tm, tt, y[, 読みの値])] の列（各要素が1局の1視点）。TD(λ) の目標と、まとめた入力を返す。"""
        F = np.concatenate([s[0] for s in seqs])
        tm, om = _csr([t for s in seqs for t in s[1]])
        tt, ot = _csr([t for s in seqs for t in s[2]])
        rows = np.arange(len(F))
        v, _ = self.net.forward(F, tm, om, tt, ot, rows)
        tgt = np.empty(len(F))
        o = 0
        for s in seqs:
            m = len(s[0])
            g = s[3]
            for i in range(m - 1, -1, -1):
                tgt[o + i] = g
                g = (1 - self.lam) * v[o + i] + self.lam * g
            if len(s) > 4 and s[4] is not None:
                tgt[o : o + m] = (1 - self.mix) * s[4] + self.mix * tgt[o : o + m]
            o += m
        return (F, tm, om, tt, ot), tgt

    def train(self, seqs, bs=256, rng=None):
        args, tgt = self.targets(seqs)
        rng = rng or np.random.default_rng()
        perm = rng.permutation(len(tgt))
        loss = 0.0
        net = self.net
        for i in range(0, len(perm), bs):
            rows = perm[i : i + bs]
            v, c = net.forward(*args, rows)
            err = v - tgt[rows]
            loss += float((err**2).sum())
            dv = 2 * err / len(rows)
            gr = net.backward(dv, c)
            if self.train_lin:
                gr["lin"] = args[0][rows].T @ dv
            self.step += 1
            b1c, b2c = 1 - 0.9**self.step, 1 - 0.999**self.step
            # 埋め込み E は、この組に出てきたトークンの行だけ動かす（LazyAdam）。
            # 2026-11-30 点検: L2 を勾配に足して全部の行を Adam に通していたため、出てこないトークンの行が
            # 毎歩ほぼ lr ずつ0へ引かれ（Adam は勾配の大きさで割るので L2 が小さくても効く）、学んだ埋め込みが消えていた。
            # L2 は Adam の外で小さく掛ける（AdamW と同じ考え方）。
            tok = np.unique(np.concatenate([c[3], c[5]]))
            for k in self.names:
                lr = self.lin_lr if k == "lin" else self.lr
                x = getattr(net, k)
                if k == "E":
                    g, m1, m2 = gr[k][tok], self.m1[k][tok], self.m2[k][tok]
                else:
                    g, m1, m2 = gr[k], self.m1[k], self.m2[k]
                m1 = 0.9 * m1 + 0.1 * g
                m2 = 0.999 * m2 + 0.001 * g**2
                upd = lr * (m1 / b1c) / (np.sqrt(m2 / b2c) + 1e-8)
                if k == "E":
                    self.m1[k][tok], self.m2[k][tok] = m1, m2
                    x[tok] -= upd + lr * self.l2 * x[tok]
                else:
                    self.m1[k], self.m2[k] = m1, m2
                    if k == "W1":
                        upd = upd + lr * self.l2 * x
                    setattr(net, k, x - upd)
        return loss / max(1, len(tgt))

    def packed(self):
        return self.net.pack()


def average(params: list[np.ndarray]) -> np.ndarray:
    """ジョブごとの重み（同じ形の packed）を平均する。"""
    lin, E, b0, W1, b1, w2, _ = unpack(params[0])
    acc = [np.zeros_like(x) for x in (lin, E, b0, W1, b1, w2)]
    sb2 = 0.0
    for p in params:
        parts = unpack(p)
        for a, x in zip(acc, parts[:6], strict=True):
            a += x
        sb2 += parts[6]
    k = len(params)
    return pack(*[a / k for a in acc], sb2 / k)
