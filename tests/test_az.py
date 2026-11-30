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
        v, _ = az.evaluate(S, fast.T, fast.P, me, p, np.zeros(NF), np.empty(MAXTOK, np.int64),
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
    for _ in range(6):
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
