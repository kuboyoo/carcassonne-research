"""シャラクソンヌ同士の自己対戦（scripts/deep_selfplay.mjs）の記録の形。網は使わず fake で動かす。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from carcassonne.state import Move, State

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node が必要")


def test_selfplay_record_replays_in_python(tmp_path):
    out = tmp_path / "sp.jsonl"
    args = {
        "games": 2,
        "seed0": 5,
        "full": 16,
        "fast": 8,
        "pFull": 0.5,
        "fake": True,
        "out": str(out),
    }
    subprocess.run([NODE, str(ROOT / "scripts/deep_selfplay.mjs"), json.dumps(args)], check=True, timeout=600,
                   capture_output=True, text=True)  # fmt: skip
    games = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [g["seed"] for g in games] == [5, 6]
    for g in games:
        st = State(g["deck"])
        for x, y, ti, vi, piece in g["moves"]:
            assert st.current == ti
            st.apply(Move(x, y, vi, piece))
        assert st.over and list(st.scores) == g["scores"]
        assert g["targets"] and all(len(t["moves"]) == len(t["visits"]) for t in g["targets"])
        assert all(sum(t["visits"]) >= 16 for t in g["targets"])


def test_dataset_from_selfplay(tmp_path):
    """自己対戦の記録から学習用の配列を作る（scripts/deep_dataset.mjs）。形と目標の確率の和を確かめる。"""
    import numpy as np

    sp = tmp_path / "sp.jsonl"
    args = {
        "games": 1,
        "seed0": 9,
        "full": 16,
        "fast": 8,
        "pFull": 0.3,
        "fake": True,
        "out": str(sp),
    }
    subprocess.run([NODE, str(ROOT / "scripts/deep_selfplay.mjs"), json.dumps(args)], check=True, timeout=600,
                   capture_output=True, text=True)  # fmt: skip
    out = tmp_path / "ds"
    subprocess.run([NODE, str(ROOT / "scripts/deep_dataset.mjs"), json.dumps({"inputs": [str(sp)], "out": str(out)})],
                   check=True, timeout=600, capture_output=True, text=True)  # fmt: skip
    idx = json.loads((out / "index.json").read_text(encoding="utf-8"))
    game = json.loads(sp.read_text(encoding="utf-8").splitlines()[0])
    n, t = idx["n"], np.array(idx["t"])
    assert n == len(game["targets"]) > 0
    assert np.fromfile(out / "tokens.f16", np.float16).size == int(t.sum()) * 88
    assert np.fromfile(out / "coords.i16", np.int16).size == int(t.sum()) * 2
    assert np.fromfile(out / "glob.f16", np.float16).size == n * 60
    loff = np.fromfile(out / "loff.i32", np.int32)
    legal, pi = np.fromfile(out / "legal.i32", np.int32), np.fromfile(out / "pi.f32", np.float32)
    assert loff.size == n + 1 and loff[-1] == legal.size == pi.size
    for i in range(n):
        assert abs(pi[loff[i] : loff[i + 1]].sum() - 1) < 1e-5
        assert legal[loff[i] : loff[i + 1]].max() < t[i] * 56
    z = np.fromfile(out / "z.f32", np.float32)
    assert set(np.unique(z)) <= {-1.0, 0.0, 1.0}
    assert idx["g"] == [0] * n  # 対局の通し番号（学習の検証用を対局ごとに分ける）


def test_game_stats_from_selfplay(tmp_path):
    """自己対戦の記録をデータページ用の形に並べ直す（scripts/deep_game_stats.py）。得点の内訳が終局の点と合う。"""
    sp = tmp_path / "sp.jsonl"
    args = {
        "games": 1,
        "seed0": 3,
        "full": 8,
        "fast": 4,
        "pFull": 0.5,
        "fake": True,
        "out": str(sp),
    }
    subprocess.run([NODE, str(ROOT / "scripts/deep_selfplay.mjs"), json.dumps(args)], check=True, timeout=600,
                   capture_output=True, text=True)  # fmt: skip
    out = tmp_path / "stats" / "selfplay.jsonl"
    subprocess.run([sys.executable, str(ROOT / "scripts/deep_game_stats.py"), str(sp), str(sp), "--out", str(out)],
                   check=True, timeout=600, capture_output=True, text=True)  # fmt: skip
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1  # 同じ山札は1回だけ
    g = rows[0]
    assert len(g["moves"]) == 71 and g["moves"][-1]["sc"] == g["scores"]
    assert sum(g["scores"]) == sum(p * len(pl) for pl, _k, p, _e, _ in g["awards"])


def test_gumbel_selfplay(tmp_path):
    """Gumbel AlphaZero の自己対戦（scripts/gumbel.mjs）。全部の手が目標になり、目標の方策は和がほぼ1。"""
    sp = tmp_path / "g.jsonl"
    args = {
        "games": 1,
        "seed0": 11,
        "fake": True,
        "gumbel": True,
        "gn": 16,
        "gm": 8,
        "out": str(sp),
    }
    subprocess.run([NODE, str(ROOT / "scripts/deep_selfplay.mjs"), json.dumps(args)], check=True, timeout=600,
                   capture_output=True, text=True)  # fmt: skip
    g = json.loads(sp.read_text(encoding="utf-8").splitlines()[0])
    assert g["gumbel"] == {"n": 16, "m": 8}
    st = State(g["deck"])
    for x, y, ti, vi, piece in g["moves"]:
        st.apply(Move(x, y, vi, piece))
    assert st.over and list(st.scores) == g["scores"]
    assert len(g["targets"]) >= len(g["moves"]) - 5  # 合法手が1つだけの手のほかは全部
    assert all(0.95 <= sum(t["visits"]) <= 1.01 for t in g["targets"])
    out = tmp_path / "ds"
    subprocess.run([NODE, str(ROOT / "scripts/deep_dataset.mjs"), json.dumps({"inputs": [str(sp)], "out": str(out)})],
                   check=True, timeout=600, capture_output=True, text=True)  # fmt: skip
