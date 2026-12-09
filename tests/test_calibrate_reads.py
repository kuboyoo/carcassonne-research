"""対戦ページの勝率の読みを人との対局の結果で較正する集計（scripts/calibrate_reads.py、R-042）。"""

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import calibrate_reads as cr


def synth(n_games: int, a: float, b: float, seed: int = 0) -> list[list[dict]]:
    """本当の勝率が sig(a·logit p + b) になる局（1局の局面は同じ結果を持つ）。"""
    rng = random.Random(seed)
    games = []
    for _ in range(n_games):
        rows = []
        for k in range(20):
            p = rng.uniform(0.05, 0.95)
            rows.append({"p": p, "t": k / 72, "y": 0.0})
        # 局の結果は最初の局面の本当の勝率で引く
        q = cr._sig(a * cr._logit(rows[0]["p"]) + b)
        y = 1.0 if rng.random() < q else 0.0
        for r in rows:
            r["y"] = y
        games.append(rows)
    return games


def test_fit_recovers_temperature_on_independent_rows():
    rng = random.Random(1)
    rows = []
    for _ in range(4000):
        p = rng.uniform(0.02, 0.98)
        q = cr._sig(1.5 * cr._logit(p) - 0.8)
        rows.append({"p": p, "t": 0.5, "y": 1.0 if rng.random() < q else 0.0})
    a, b = cr.fit(rows, "temp")
    assert abs(a - 1.5) < 0.2
    assert abs(b + 0.8) < 0.2


def test_raw_prediction_is_the_read_itself():
    g = synth(3, 1.0, 0.0)
    preds = cr.loo(g, "raw")
    assert preds[0][0] == g[0][0]["p"]


def test_table_bins_by_raw_read_and_counts_games():
    games = [
        [{"p": 0.42, "t": 0, "y": 1.0}, {"p": 0.95, "t": 0.1, "y": 1.0}],
        [{"p": 0.47, "t": 0, "y": 0.0}],
    ]
    rows = {r["bin"]: r for r in cr.table(games, boot=50)}
    assert rows["40-50"]["positions"] == 2
    assert rows["40-50"]["games"] == 2
    assert rows["40-50"]["actual"] == 0.5
    assert math.isclose(rows["40-50"]["read"], 0.445)
    assert rows["90-100"]["actual"] == 1.0
    lo, hi = rows["40-50"]["actual_ci95"]
    assert 0.0 <= lo <= hi <= 1.0


def test_run_reports_loo_losses_and_intervals():
    res = cr.run(synth(12, 1.0, -1.0), boot=50)
    assert set(res["logloss_loo"]) == {"raw", "temp", "phase"}
    lo, hi = res["diff_vs_raw_ci95"]["temp"]
    assert lo <= hi
    assert res["games"] == 12


def test_load_keeps_only_deep_games_and_flips_to_human_view():
    games = [
        {
            "level": "deep",
            "human_seat": 1,
            "scores": [50, 60],
            "moves": [[0, 0, 0, -1]] * 2,
            "deck": [1],
        },
        {
            "level": "strong",
            "human_seat": 0,
            "scores": [50, 60],
            "moves": [[0, 0, 0, -1]] * 2,
            "deck": [2],
        },
    ]
    keys = [cr.hg.key(g) for g in games]
    cache = {k: [{"n": 0.3, "a": 0.3}, {"n": 0.2, "a": 0.2}] for k in keys}
    out = cr.load(cache, games)
    assert len(out) == 1
    assert math.isclose(out[0][0]["p"], 0.7)
    assert out[0][0]["y"] == 1.0
