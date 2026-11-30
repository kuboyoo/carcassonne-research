"""大量の速い自己対戦（R-029）: 記録した局面の網の値が探索用の値と一致し、学びと平均が壊れていない。"""

import json
import subprocess
import sys

import numpy as np

from carcassonne.fast import Fast
from carcassonne.fast_eval import NF, load_eval
from carcassonne.mass_selfplay import Games, Learner, _csr, _record, average, to_rows
from carcassonne.nnue import MAXTOK, Net, nnue_value


def _net():
    lin, mode = load_eval("models/eval_champion.npy")
    assert mode == 1
    net = Net(lin[:NF], H=8, H2=4, seed=1)
    net.E += np.random.default_rng(2).normal(0, 0.3, net.E.shape)
    return net


def test_record_matches_search_value():
    fast = Fast()
    net = _net()
    p = net.pack()
    g = Games(fast, 5)
    S = fast.new_game(g.deck())
    F = np.zeros((1, 2, NF))
    TK = np.zeros((1, 2, MAXTOK), np.int64)
    NK = np.zeros((1, 2), np.int64)
    _record(S, fast.T, fast.P, F, TK, NK, 0, np.zeros(NF))
    for v in range(2):
        tm, om = _csr([TK[0, v, : NK[0, v]]])
        tt, ot = _csr([TK[0, 1 - v, : NK[0, 1 - v]]])
        got, _ = net.forward(F[:, v], tm, om, tt, ot, np.array([0]))
        want = nnue_value(S, fast.T, fast.P, v, np.zeros(NF), p)
        assert abs(got[0] - want) < 1e-9


def test_play_game_finishes_and_records():
    fast = Fast()
    p = _net().pack()
    g = Games(fast, 7)
    n, d = g.play(p, -2, 0.1)
    assert 60 <= n <= 72
    assert np.all(g.NK[:n] >= 2)  # 手持ちミープルの2つは必ずある
    rows = to_rows(g.F, g.TK, g.NK, n, d)
    assert len(rows) == 2 and rows[0][3] == -rows[1][3] == d
    assert len(rows[0][0]) == len(rows[0][1]) == len(rows[0][2]) == n


def test_learner_reduces_loss_and_average():
    fast = Fast()
    p = _net().pack()
    g = Games(fast, 11)
    seqs = []
    for _ in range(4):
        n, d = g.play(p, -2, 0.1)
        seqs += to_rows(g.F, g.TK, g.NK, n, d)
    L = Learner(p, lr=3e-3)
    rng = np.random.default_rng(0)
    first = L.train(seqs, rng=rng)
    for _ in range(5):
        last = L.train(seqs, rng=rng)
    assert last < first
    q = L.packed()
    assert np.allclose(average([q, q]), q)
    assert np.allclose(average([p, q]), (p + q) / 2)


def test_mass_train_cli(tmp_path):
    root = tmp_path / "mass"
    run = [sys.executable, "scripts/mass_train.py"]
    subprocess.run([*run, "init", "--root", str(root)], check=True)
    out = tmp_path / "o" / "j0.npy"
    subprocess.run(
        [
            *run,
            "work",
            "--init",
            str(root / "current.npy"),
            "--minutes",
            "0.05",
            "--workers",
            "1",
            "--batch",
            "2",
            "--out",
            str(out),
        ],
        check=True,
    )
    info = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert info["games"] >= 2
    subprocess.run([*run, "average", "--root", str(root), "--outs", str(out)], check=True)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    assert st["round"] == 1 and st["games"] == info["games"]
    assert np.allclose(np.load(root / "current.npy"), np.load(out))
    subprocess.run([*run, "note", "--root", str(root)], check=True)
    assert "回 1" in (root / "progress.md").read_text(encoding="utf-8")


def test_play_search_labels_and_mix():
    fast = Fast()
    p = _net().pack()
    g = Games(fast, 13)
    n, d = g.play_search(p, -2, 2, 0.0)
    assert 60 <= n <= 72
    assert set(np.unique(g.MV[:n])) <= {0, 1}
    rows = to_rows(g.F, g.TK, g.NK, n, d, g.LB, g.MV)
    assert np.allclose(rows[0][4], -rows[1][4])  # 読みの値は視点で符号が反転する
    L = Learner(p, mix=0.0)
    _, tgt = L.targets(rows)
    assert np.allclose(tgt[:n], rows[0][4])  # mix=0 なら目標は読みの値そのもの


def test_init_args_and_switch(tmp_path):
    root = tmp_path / "mass"
    run = [sys.executable, "scripts/mass_train.py"]
    subprocess.run([*run, "init", "--root", str(root)], check=True)
    out = subprocess.run(
        [*run, "args", "--root", str(root)], check=True, capture_output=True, text=True
    )
    assert out.stdout.strip() == ""
    subprocess.run([*run, "init", "--root", str(root), "--args", "--search --batch 8"], check=True)
    out = subprocess.run(
        [*run, "args", "--root", str(root)], check=True, capture_output=True, text=True
    )
    assert out.stdout.strip() == "--search --batch 8"
    assert (root / "prev1_state.json").exists() and (root / "prev1_current.npy").exists()


def test_extras_picks_fresh_results_once(tmp_path):
    root = tmp_path / "mass"
    run = [sys.executable, "scripts/mass_train.py"]
    subprocess.run([*run, "init", "--root", str(root)], check=True)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    st["round"] = 5
    (root / "state.json").write_text(json.dumps(st), encoding="utf-8")
    src = tmp_path / "ex"
    src.mkdir()
    p = np.load(root / "current.npy")
    for name, base, args in (("ok", 5, ""), ("old", 3, ""), ("other", 5, "--search")):
        np.save(src / f"{name}.npy", p)
        info = {
            "games": 10,
            "positions": 700,
            "loss": 1.0,
            "base_round": base,
            "args": args,
            "id": name,
        }
        (src / f"{name}.json").write_text(json.dumps(info), encoding="utf-8")
    dst = tmp_path / "out"
    cmd = [*run, "extras", "--root", str(root), "--src", str(src), "--dst", str(dst)]
    subprocess.run(cmd, check=True)
    assert sorted(x.name for x in dst.glob("*.npy")) == ["pc_ok.npy"]
    for x in dst.iterdir():
        x.unlink()
    subprocess.run(cmd, check=True)  # 同じ結果は2度使わない
    assert not list(dst.glob("*.npy"))
