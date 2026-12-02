"""ミープル1個あたりの点（summarize_habits.meeple_lives）が数えすぎていないこと。

1個あたりの点 × 置いた個数 = その種類の得点源の合計、になるはず。同じ草原に自分の農民が2個いると、
草原の点を2個それぞれに丸ごと数えてしまい、コツ集に「農民1個あたり10.4点」（本当は約5.8点）と出ていた
（2026-12-02）。修道院は相乗りしないので、どちらの数え方でも同じ値になる。
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import record_habits
from summarize_habits import KINDS, meeple_lives


def kind_totals(s: dict) -> dict[str, float]:
    """集計の points_by_source（1人1局あたり）から、種類ごとの得点の合計を出す。"""
    ps = s["points_by_source"]
    return {k: (ps.get(f"{k}_done", 0) + ps.get(f"{k}_end", 0)) * 2 * s["games"] for k in KINDS}


def test_points_per_meeple_add_up_to_what_was_scored():
    """対局を再生して、ミープルごとの点の合計が、実際に入った点の合計と同じになる。"""
    shared_own = 0
    for seed in (3, 7):
        g = record_habits.play(("greedy", seed))
        lives = meeple_lives(g)
        got, want = Counter(), Counter()
        for life in lives:
            got[life["kind"]] += life["points"]
        for a in g["awards"]:
            want[a["kind"]] += a["points"]
        for k in KINDS:
            assert got[k] == pytest.approx(want[k]), (seed, k)
        shared_own += sum(1 for life in lives if life["points"] != int(life["points"]))
    # 自分のミープルが2個以上いる特徴が実際に出てくる対局で確かめる（出なければ試す意味がない）
    assert shared_own > 0


SUMMARIES = [
    ROOT / "docs/results/habits_summary.json",
    *sorted((ROOT / "tests/data/habits_history").glob("*.json")),
]


@pytest.mark.parametrize("path", SUMMARIES, ids=[p.stem for p in SUMMARIES])
def test_published_points_per_meeple_times_count_is_the_source_total(path):
    """公開している集計でも、1個あたりの点 × 個数 = 得点源の合計（コツ集の数字が数えすぎていない）。"""
    d = json.loads(path.read_text(encoding="utf-8"))
    for side in ("habits_strong", "habits_greedy"):
        s = d[side]
        total = kind_totals(s)
        for k, life in s["meeple_life"].items():
            assert life["points"] * life["n"] == pytest.approx(total[k], rel=1e-6), (side, k)
