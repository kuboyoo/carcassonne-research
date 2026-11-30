"""AlphaZero 型（R-032）: 網の写し・探索・自己対戦の記録・再生・学習が壊れていない。"""

import json
import subprocess
import sys

import numpy as np

from carcassonne import az
from carcassonne.fast import Fast
from carcassonne.fast_eval import NF, load_eval
from carcassonne.nnue import MAXTOK, nnue_value


def _p():
    return az.init_from_nnue(np.load("models/nnue_standard.npy"), H=24, H2=20, HP=8)


def test_init_keeps_nnue_value():
    fast = Fast()
    sp = az.SelfPlay(fast, 3)
    S = fast.new_game(sp.deck())
    w, _ = load_eval("models/nnue_standard.npy")
    p = _p()
    H = int(p[1])
    for me in range(2):
        v, _, _ = az.evaluate(S, fast.T, fast.P, me, p, np.zeros(NF), np.empty(MAXTOK, np.int64),
                           np.empty(H), np.empty(H), False)  # fmt: skip
        want = nnue_value(S, fast.T, fast.P, me, np.zeros(NF), w)
        assert abs(v - want) < 1e-8


def test_search_visits_and_game():
    fast = Fast()
    sp = az.SelfPlay(fast, 5, sims_full=24, sims_fast=6)
    p = _p()
    S = fast.new_game(sp.deck())
    k = sp.think(S, p, 24, 0.25)
    assert k > 0 and sp.out_n[:k].sum() == 24
    assert sp.out_m[:k].sum() == 24  # 配置の下のミープルの訪問の和
    g = sp.play(p)
    assert 60 <= len(g["moves"]) <= 72
    assert len(g["full_t"]) == len(g["pv"]) == len(g["mv"])


def test_replay_and_learn(tmp_path):
    fast = Fast()
    sp = az.SelfPlay(fast, 7, sims_full=16, sims_fast=4, p_full=0.5)
    p = _p()
    games = [sp.play(p) for _ in range(3)]
    az.save_games(tmp_path / "g.npz", games, {})
    b = az.Batch(200, 40000)
    assert az.load_positions(fast, tmp_path / "g.npz", b) == 3
    assert b.n == sum(len(g["full_t"]) for g in games)
    # 方策の目標はまとまりごとに和1
    gs = b.gstart + [b.r]
    for i in range(len(b.gstart)):
        assert abs(b.PI[gs[i] : gs[i + 1]].sum() - 1) < 1e-9
    L = az.Learner(p, lr=3e-3)
    rng = np.random.default_rng(0)
    first = L.train(b, bs=16, rng=rng)
    for _ in range(20):
        last = L.train(b, bs=16, rng=rng)
    assert last[0] < first[0] and last[1] < first[1]
    q = L.packed()
    assert az.is_az(q) and len(q) == len(p)


def test_cli(tmp_path):
    run = [sys.executable, "scripts/az_train.py"]
    root = tmp_path / "az"
    subprocess.run(
        [*run, "init", "--root", str(root), "--H", "16", "--H2", "16", "--HP", "8"], check=True
    )
    out = tmp_path / "o" / "g0.npz"
    cfg = json.dumps({"sims_full": 8, "sims_fast": 2})
    subprocess.run([*run, "selfplay", "--net", str(root / "current.npy"), "--minutes", "0.05",
                    "--workers", "1", "--out", str(out), "--cfg", cfg], check=True)  # fmt: skip
    subprocess.run(
        [*run, "train", "--root", str(root), "--games", str(out), "--workers", "1"], check=True
    )
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    assert st["gen"] == 1 and st["games"] >= 1
    assert "世代 1" in (root / "progress.md").read_text(encoding="utf-8")
    # 記録が無ければ世代を進めない（取り消した回）
    r = subprocess.run(
        [*run, "train", "--root", str(root), "--games", str(tmp_path / "none.npz")],
        check=False, capture_output=True,
    )  # fmt: skip
    assert r.returncode != 0
    assert json.loads((root / "state.json").read_text(encoding="utf-8"))["gen"] == 1


def test_light_copy_same_as_full_copy():
    """盤を丸ごと写さず、置いたマスだけ戻す速い写し方でも、方策の値は毎回丸ごと写すのと同じ。"""
    from carcassonne.fast import copy_state, gen_placements
    from carcassonne.fast_mcts import copy_into

    fast = Fast()
    sp = az.SelfPlay(fast, 9, sims_full=8, sims_fast=4)
    p = _p()
    S = fast.new_game(sp.deck())
    sc = fast.scratch
    for _ in range(20):
        k = sp.think(S, p, 4, 0.0)
        j, pc = sp.pick(k, False)
        fast_apply = (int(sp.out_cell[j]), int(sp.out_g[j]), pc)
        from carcassonne.fast import apply_move

        apply_move(S, fast.T, fast.P, *fast_apply, sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g)
    sc.stamp_box[0] += 1
    k = gen_placements(S, fast.T, S[10][8], sc.stamp, sc.stamp_box[0], sc.out_cell, sc.out_g, False)
    cells, gs = sc.out_cell[:k].copy(), sc.out_g[:k].copy()
    H = int(p[1])
    args = (np.zeros(NF), np.empty(MAXTOK, np.int64), np.empty(H), np.empty(H), az._offsets(p)[13])
    Y = copy_state(S)
    mover = int(S[10][1])
    light = []
    for c, g in zip(cells, gs, strict=True):
        light.append(az.after_logit(S, Y, fast.T, fast.P, mover, c, g, -1, p, *args,
                                    sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g))  # fmt: skip
    full = []
    for c, g in zip(cells, gs, strict=True):
        copy_into(Y, S)
        full.append(az.after_logit(S, Y, fast.T, fast.P, mover, c, g, -1, p, *args,
                                   sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g))  # fmt: skip
    assert light == full
    assert np.array_equal(Y[0], S[0])


def test_tree_reuse_keeps_subtree():
    """指した手の先の部分木を次の手の根として引き継ぐ（AlphaZero と同じ）。訪問数はそのまま足されていく。"""
    from carcassonne.fast import apply_move

    fast = Fast()
    sp = az.SelfPlay(fast, 21, sims_full=60, sims_fast=10)
    p = _p()
    S = fast.new_game(sp.deck())
    sc = fast.scratch
    reused = 0
    for _ in range(8):
        k = sp.think(S, p, 60, 0.0)
        j, piece = sp.pick(k, False)
        apply_move(S, fast.T, fast.P, int(sp.out_cell[j]), int(sp.out_g[j]), piece,
                   sc.stamp, sc.stamp_box, sc.out_cell, sc.out_g)  # fmt: skip
        sp.advance(j, piece, int(S[10][8]))
        r = int(sp.tree.meta[0])
        if r >= 0:
            reused += 1
            before = int(sp.tree.a[4][r])
            k = sp.think(S, p, 10, 0.0)
            assert int(sp.tree.a[4][r]) == before + 10
            assert sp.out_n[:k].sum() == before + 10 - 1  # 根を作ったときの1回は辺に乗らない
    assert reused >= 1


def test_lazy_expansion_only_on_second_visit():
    """配置の節点は、2回目に着いたときに展開する（1回だけの節点は辺を持たない）。根はすぐ展開する。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 5, sims_full=80, sims_fast=10)
    S = fast.new_game(sp.deck())
    k = sp.think(S, _p(), 80, 0.0)
    ntype, _, _, ecnt, nvis = sp.tree.a[:5]
    nn = int(sp.tree.meta[1])
    root = int(sp.tree.meta[0])
    assert ecnt[root] == k > 0
    d = np.flatnonzero(ntype[:nn] == 0)
    lazy = d[ecnt[d] < 0]
    assert len(lazy) > 0
    assert (nvis[lazy] <= 1).all()
    assert (nvis[d[ecnt[d] >= 0]] >= 1).all()


def test_adam_state_round_trip(tmp_path):
    """Adam の状態を保存して読み直すと、同じ続きの1歩になる（世代をまたいで学習を続ける）。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 3, sims_full=16, sims_fast=4, p_full=0.5)
    p = _p()
    az.save_games(tmp_path / "g.npz", [sp.play(p) for _ in range(2)], {})
    b = az.Batch(200, 40000)
    az.load_positions(fast, tmp_path / "g.npz", b)
    A = az.Learner(p)
    A.train(b, bs=16, rng=np.random.default_rng(0))
    A.save_opt(tmp_path / "adam.npz")
    B = az.Learner(A.packed())
    assert B.load_opt(tmp_path / "adam.npz") and B.step == A.step > 0
    A.train(b, bs=16, rng=np.random.default_rng(1))
    B.train(b, bs=16, rng=np.random.default_rng(1))
    assert np.allclose(A.packed(), B.packed())


def _old_format(p):
    """勝ち負けの出口がない前の形（TAG_OLD）に戻す。"""
    d = az.unpack(p)
    head = np.array([az.TAG_OLD, *p[1 : az.HEAD]])
    return np.concatenate([head] + [d[k].ravel() for k in az.NAMES if k not in ("ww", "wc")])


def test_old_net_upgrades_to_same_win_curve():
    """前の形の網は σ(V/10) の勝率で始まる（= 前の探索の報酬 0.5+0.5·tanh(V/20)）。"""
    p = _p()
    old = _old_format(p)
    assert az.is_az(old)
    q = az.upgrade(old)
    assert q[0] == az.TAG and np.array_equal(q, p)
    fast = Fast()
    S = fast.new_game(az.SelfPlay(fast, 4).deck())
    H = int(p[1])
    v, _, w = az.evaluate(S, fast.T, fast.P, 0, q, np.zeros(NF), np.empty(MAXTOK, np.int64),
                          np.empty(H), np.empty(H), False)  # fmt: skip
    assert abs(1 / (1 + np.exp(-w)) - (0.5 + 0.5 * np.tanh(v / 20))) < 1e-12


def test_win_head_gradient_matches_numeric(tmp_path):
    """勝ち負けの出口を足した勾配を数値微分で確かめる（ww・wc・W1・b0）。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 9, sims_full=8, sims_fast=4, p_full=0.5)
    p = _p()
    d = az.unpack(p)
    d["ww"] = np.random.default_rng(0).normal(0, 0.3, d["ww"].shape)
    p = az.pack(d)
    az.save_games(tmp_path / "g.npz", [sp.play(p)], {})
    b = az.Batch(200, 40000)
    az.load_positions(fast, tmp_path / "g.npz", b)
    pos = np.arange(min(6, b.n))
    L = az.Learner(p, cv=0.0, cw=1.0)
    _, _, g, _, _ = L.losses(b, pos)

    def loss():  # 勾配は 点差(cv=0)＋方策の KL＋勝ち負け の和に対するもの
        r = L.losses(b, pos)
        return r[1] + r[4]

    for k, idx in (("ww", 3), ("wc", 0), ("W1", 5), ("W1", 777), ("b0", 2)):
        x = L.d[k].reshape(-1)
        old = x[idx]
        x[idx] = old + 1e-6
        up = loss()
        x[idx] = old - 1e-6
        dn = loss()
        x[idx] = old
        num = (up - dn) / 2e-6
        assert abs(num - g[k].reshape(-1)[idx]) < 1e-5 + 1e-3 * abs(num), k


def _mctx_sequence(m, n):
    """mctx（DeepMind）の get_sequence_of_considered_visits をそのまま写した参照。"""
    if m <= 1:
        return list(range(n))
    log2max = int(np.ceil(np.log2(m)))
    seq, visits, k = [], [0] * m, m
    while len(seq) < n:
        extra = max(1, int(n / (log2max * k)))
        for _ in range(extra):
            seq.extend(visits[:k])
            for i in range(k):
                visits[i] += 1
        k = max(2, k // 2)
    return seq[:n]


def test_gumbel_halving_schedule_matches_mctx():
    for m, n in ((1, 5), (2, 8), (4, 16), (16, 32), (16, 200), (5, 7), (32, 32)):
        out = np.zeros(n + 1, np.int64)
        az._considered_visits(m, n, out)
        assert list(out[:n]) == _mctx_sequence(m, n), (m, n)


def test_gumbel_selfplay_records_improved_policy():
    """Gumbel の自己対戦: 根の訪問は sims 回ぶん、目標は改善した方策（和 ≈ 10000）、指す手は候補のうち最多訪問。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 13, sims_full=24, sims_fast=24, p_full=1.0, gumbel_m=8)
    p = _p()
    S = fast.new_game(sp.deck())
    k = sp.think(S, p, 24, 0.0)
    assert abs(int(sp.out_n[:k].sum()) - 10000) <= k
    j = int(sp.tree.meta[3])
    assert 0 <= j < k
    e = sp.tree.a[11][sp.tree.a[2][int(sp.tree.a[0].size and 0)] :][:k]  # 根の辺の訪問数
    assert int(e.sum()) == 24 and e[j] == e.max()
    assert int(sp.tree.meta[0]) == -1  # 木は引き継がない
    g = sp.play(p)
    assert len(g["full_t"]) == len(g["moves"])


def test_az_lines_config():
    """az.yml の系統の設定（scripts/az_lines.json）: main は az-state、ほかは az-state-<名前>、cfg は SelfPlay に渡せる。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("az_line", "scripts/az_line.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from pathlib import Path

    lines = json.loads(Path("scripts/az_lines.json").read_text(encoding="utf-8"))
    total = 0
    for name in (k for k in lines if not k.startswith("_")):
        o = m.outputs(name)
        assert o["state"] == ("az-state" if name == "main" else f"az-state-{name}")
        cfg = json.loads(o["cfg"])
        az.SelfPlay(Fast(), 0, **cfg)  # 知らない名前があれば落ちる
        total += len(json.loads(o["shards"]))
    assert total <= 15  # 無料の同時実行20本から、学習役・判定・CI の分を残す
    assert m.outputs("main", jobs="3")["shards"] == "[0, 1, 2]"


def test_load_positions_sample(tmp_path):
    """sample=0.25 なら1局の記録した局面の約4分の1だけを学びに使う（局数を多く使うため）。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 17, sims_full=8, sims_fast=8, p_full=1.0, gumbel_m=4)
    p = _p()
    games = [sp.play(p) for _ in range(2)]
    az.save_games(tmp_path / "g.npz", games, {})
    full = az.Batch(400, 80000)
    az.load_positions(fast, tmp_path / "g.npz", full)
    part = az.Batch(400, 80000)
    assert az.load_positions(fast, tmp_path / "g.npz", part, sample=0.25) == 2
    want = sum(max(1, round(len(g["full_t"]) * 0.25)) for g in games)
    assert part.n == want < full.n


def test_ranges_same_as_concat():
    rng = np.random.default_rng(1)
    lo = rng.integers(0, 50, 30)
    hi = lo + rng.integers(0, 5, 30)
    ref = np.concatenate([np.arange(a, b) for a, b in zip(lo, hi, strict=True)])
    assert np.array_equal(az._ranges(lo, hi), ref)
    assert len(az._ranges([3], [3])) == 0


def test_embedding_gradient_matches_numeric(tmp_path):
    """埋め込みの勾配は出てきた行だけ詰めて計算する。数値微分と合い、出てこない行は 0。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 11, sims_full=8, sims_fast=4, p_full=0.5)
    p = _p()
    az.save_games(tmp_path / "g.npz", [sp.play(p)], {})
    b = az.Batch(200, 40000)
    az.load_positions(fast, tmp_path / "g.npz", b)
    pos = np.arange(min(6, b.n))
    L = az.Learner(p, cv=0.5, cw=1.0)
    _, _, g, touched, _ = L.losses(b, pos)
    other = np.setdiff1d(np.arange(g["E"].shape[0]), touched)
    assert len(other) and not g["E"][other].any()

    def loss():
        r = L.losses(b, pos)
        return 0.5 * r[0] + r[1] + r[4]

    for row in (touched[0], touched[len(touched) // 2], touched[-1]):
        x = L.d["E"]
        old = x[row, 1]
        x[row, 1] = old + 1e-6
        up = loss()
        x[row, 1] = old - 1e-6
        dn = loss()
        x[row, 1] = old
        num = (up - dn) / 2e-6
        assert abs(num - g["E"][row, 1]) < 1e-5 + 1e-3 * abs(num)


def test_parallel_train(tmp_path):
    """手伝い2プロセスで学ぶ（データ並列）。世代が進み、全部の局を使い、共有メモリを残さない。"""
    import glob

    fast = Fast()
    sp = az.SelfPlay(fast, 5, sims_full=8, sims_fast=2, p_full=0.5)
    p = az.init_from_nnue(np.load("models/nnue_standard.npy"), H=16, H2=16, HP=8)
    root = tmp_path / "az"
    run = [sys.executable, "scripts/az_train.py"]
    subprocess.run(
        [*run, "init", "--root", str(root), "--H", "16", "--H2", "16", "--HP", "8"], check=True
    )
    for i in range(2):
        az.save_games(tmp_path / f"g{i}.npz", [sp.play(p) for _ in range(3)], {})
    before = set(glob.glob("/dev/shm/psm_*"))
    subprocess.run([*run, "train", "--root", str(root), "--games", str(tmp_path / "g0.npz"),
                    str(tmp_path / "g1.npz"), "--workers", "2", "--chunk", "2", "--sample", "1",
                    "--bs", "16"], check=True)  # fmt: skip
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    assert st["gen"] == 1 and st["games"] == 6
    q = np.load(root / "current.npy")
    assert az.is_az(q) and np.isfinite(q).all()
    assert set(glob.glob("/dev/shm/psm_*")) <= before


def test_split_games_file_keeps_every_game(tmp_path):
    """PC の大きな記録を局の切れ目で分ける（GitHub は1ファイル100MBまで、2026-12-01）。分けても同じ局面が読める。"""
    fast = Fast()
    sp = az.SelfPlay(fast, 13, sims_full=8, sims_fast=2, p_full=0.5)
    p = _p()
    path = tmp_path / "big.npz"
    az.save_games(path, [sp.play(p) for _ in range(5)], {"x": 1})
    assert az.split_games_file(path, 10**9) == [path]
    parts = az.split_games_file(path, path.stat().st_size // 3)
    assert len(parts) >= 3 and all(q.stat().st_size < path.stat().st_size for q in parts)
    whole, split = az.Batch(400, 80000), az.Batch(400, 80000)
    assert az.load_positions(fast, path, whole) == 5
    assert sum(az.load_positions(fast, q, split) for q in parts) == 5
    assert whole.n == split.n and whole.r == split.r
    assert np.array_equal(whole.PI[: whole.r], split.PI[: split.r])
    assert np.array_equal(whole.Z[: whole.n], split.Z[: split.n])


def test_worker_jobs_cover_all_and_group_by_file():
    """塊はちょうど1回ずつ配られ、各手伝いはファイルを1つずつ順に読む（展開を使い回すため、2026-12-01）。"""
    sys.path.insert(0, "scripts")
    import az_train

    rng = np.random.default_rng(0)
    jobs = [(f"f{f}.npz", [g], 1.0, 0) for f in range(5) for g in range(7)]
    rng.shuffle(jobs)
    work = az_train._worker_jobs(jobs, 3, rng)
    assert sorted(j for w in work for j in w) == sorted(jobs)
    for w in work:
        seen = [j[0] for j in w]
        runs = [f for i, f in enumerate(seen) if i == 0 or seen[i - 1] != f]
        assert len(runs) == len(set(runs))  # 一度離れたファイルに戻らない
    assert len({w[0][0] for w in work}) > 1  # 手伝いごとに始めのファイルがずれる
