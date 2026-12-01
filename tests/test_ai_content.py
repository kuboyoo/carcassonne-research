"""学習ページ（コツ集・クイズ）を最新AIで作り直す仕組みの確認。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_puzzles
import build_tips_page
import recheck_puzzles
import refresh_ai_content

from carcassonne.webplay import champion_eval_path, champion_info


def test_champion_is_used_everywhere():
    # 対戦ページ・ローカル対戦・コツ集・クイズは、どれも最新チャンピオンの評価関数を使う
    assert champion_eval_path().endswith("eval_champion.npy")
    assert champion_info()["name"]


def test_tips_and_quiz_name_the_ai_they_were_made_with():
    summ = json.loads((ROOT / "docs/results/habits_summary.json").read_text(encoding="utf-8"))
    assert summ["ai"]["name"]
    puzzles = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))
    assert all(p.get("checked_by", {}).get("name") for p in puzzles)
    html = (ROOT / "docs/learn/ai_tips.html").read_text(encoding="utf-8")
    assert summ["ai"]["name"] in html


def test_captions_cover_every_example():
    ex = json.loads((ROOT / "docs/results/habits_examples.json").read_text(encoding="utf-8"))
    caps = build_tips_page.captions(ex)
    assert set(caps) == {f"cap_{k}" for k in ex}
    assert all("実戦の例" in c for c in caps.values())


EXAMPLE_KINDS = ["skip", "farm", "merge", "block", "monastery"]


@pytest.mark.parametrize("missing", EXAMPLE_KINDS)
def test_tips_page_builds_when_an_example_is_missing(missing, monkeypatch):
    """AI が変わって pick_examples.py が例を見つけられなくても、その図だけ省いてページを作る。

    2026-11-24 gen1518 で「あえて置かない」の例が無く、未定義キー svg_skip で AI content が落ちた。
    """
    real = build_tips_page._load
    ex = real("habits_examples.json")
    assert set(ex) == set(EXAMPLE_KINDS), "例の種類が変わったら EXAMPLE_KINDS も直す"
    ex.pop(missing)
    monkeypatch.setattr(
        build_tips_page, "_load", lambda n: ex if n == "habits_examples.json" else real(n)
    )
    out = {}
    monkeypatch.setattr(
        build_tips_page,
        "write_pair",
        lambda page, ja, en, others=None: out.update(ja=ja, en=en, **(others or {})),
    )
    build_tips_page.main()
    for html in out.values():
        assert f"cap_{missing}" not in html and "{{" not in html
        assert html.count("<figure>") == len(EXAMPLE_KINDS) - 1


def test_every_example_kind_has_a_figure_in_the_template():
    tpl = (ROOT / "web" / "ai_tips_template.html").read_text(encoding="utf-8")
    for k in EXAMPLE_KINDS:
        assert f"{{{{svg_{k}}}}}" in tpl
    assert build_tips_page.drop_missing_figures(tpl, {}).count("<figure>") == 0


def test_claims_stop_the_build_when_the_trend_flips():
    summ = json.loads((ROOT / "docs/results/habits_summary.json").read_text(encoding="utf-8"))
    s, g = summ["habits_strong"], summ["habits_greedy"]
    lead = {k: s["winner_points_by_kind"][k] - s["loser_points_by_kind"][k] for k in "CRMF"}
    build_tips_page.check_claims(s, g, lead)  # いまの集計は本文と合っている
    flipped = copy.deepcopy(s)
    flipped["skip_meeple_with_supply"] = g["skip_meeple_with_supply"] - 0.01
    with pytest.raises(SystemExit, match="#keep"):
        build_tips_page.check_claims(flipped, g, lead)


def test_claims_ignore_order_within_noise():
    """得点源の順位が数点の差で入れ替わっただけでは止めない。

    gen576 で草原と道が逆になり（#83）、gen836 で都市が3位になって（#105）止まった。
    """
    summ = json.loads((ROOT / "docs/results/habits_summary.json").read_text(encoding="utf-8"))
    s, g = summ["habits_strong"], summ["habits_greedy"]
    # 集計の更新に左右されないよう、得点源ごとの差は固定値にする
    for lead in (
        {"C": 6.0, "F": 3.0, "R": 3.5, "M": 2.0},
        {"C": 5.7, "F": 6.4, "R": 1.4, "M": 0.8},
        {"C": 4.1, "F": 5.6, "R": 2.4, "M": 5.2},
    ):
        build_tips_page.check_claims(s, g, lead)
    # 勝った側が都市で負けているなら、本文の言い切りは成り立たない
    with pytest.raises(SystemExit, match="#citywins"):
        build_tips_page.check_claims(s, g, {"C": -1.0, "F": 6.0, "R": 3.0, "M": 5.0})


HISTORY = sorted((ROOT / "tests/data/habits_history").glob("*.json"))


@pytest.mark.parametrize("path", HISTORY, ids=[p.stem for p in HISTORY])
def test_claims_hold_on_every_past_generation(path):
    """本文の言い切りは、過去の世代の集計でもすべて成り立つこと（48局のぶれで止まらない言い方か）。

    言い切りを足す・変えるときは、ここが通る言い方にする。学習ページを作り直した世代は
    tests/data/habits_history/ に足していく（AI content の PR に入れなくてよい。止まったときに足す）。
    """
    d = json.loads(path.read_text(encoding="utf-8"))
    s, g = d["habits_strong"], d["habits_greedy"]
    lead = {k: s["winner_points_by_kind"][k] - s["loser_points_by_kind"][k] for k in "CRMF"}
    build_tips_page.check_claims(s, g, lead)


def test_history_has_enough_generations():
    assert len(HISTORY) >= 8


def test_disputed_puzzle_is_marked_and_left_out_of_the_page():
    puzzles = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))[:2]
    res = [
        {"id": puzzles[0]["id"], "diffs": [1.0, 5.0, None, 0.0][: len(puzzles[0]["options"])],
         "visits": [0.1] * len(puzzles[0]["options"]), "best_ok": False, "top": 1},
        {"id": puzzles[1]["id"], "diffs": [None] * len(puzzles[1]["options"]),
         "visits": [0.0] * len(puzzles[1]["options"]), "best_ok": True, "top": 0},
    ]  # fmt: skip
    old_diff = puzzles[1]["options"][0]["diff"]
    bad = recheck_puzzles.apply_results(puzzles, res, {"name": "genX", "date": "2026-01-01"})
    assert bad == [puzzles[0]["id"]]
    assert "genX" in puzzles[0]["disputed"]
    assert "disputed" not in puzzles[1]
    assert puzzles[1]["options"][0]["diff"] == old_diff  # 探索されなかった手は前の値を残す
    assert puzzles[0]["checked_by"]["name"] == "genX"
    note = build_puzzles.ai_note([puzzles[1]])
    assert "genX" in note and "2026-01-01" in note


def test_recheck_rebuilds_the_puzzle_position():
    p = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))[0]
    r = recheck_puzzles.recheck(p, sims=40)
    assert r["id"] == p["id"] and len(r["diffs"]) == len(p["options"])
    assert any(d is not None for d in r["diffs"])


def test_disputed_when_ai_top_is_outside_the_options():
    p = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))[:1]
    n = len(p[0]["options"])
    res = [{"id": p[0]["id"], "diffs": [1.0] * n, "visits": [0.1] * n,
            "best_ok": False, "top": 0, "ai_top_listed": False}]  # fmt: skip
    assert recheck_puzzles.apply_results(p, res, {"name": "genX"}) == [p[0]["id"]]
    assert "選択肢の外" in p[0]["disputed"]


def test_dispute_reason_names_both_problems():
    r = {"top": 1, "ai_top_listed": False}
    assert recheck_puzzles.reason(r) == "選択肢2の点差が最大、一番よく選ぶ手は選択肢の外"
    assert recheck_puzzles.reason({"top": 2, "ai_top_listed": True}) == "選択肢3の点差が最大"


def test_flipped_claim_holds_the_tips_page_instead_of_failing(tmp_path, monkeypatch):
    """言い切りが1つ外れても、ジョブを止めずにコツ集を前の版で残し、同じAIでは作り直さない。

    以前は止めていたので、文を直すまで毎日赤になった（gen419・gen576・gen836・gen926、2026-10-24〜11-03 に 11 回）。
    """
    summ = json.loads((ROOT / "docs/results/habits_summary.json").read_text(encoding="utf-8"))
    assert build_tips_page.summary_failed_claims(summ) == []
    flipped = copy.deepcopy(summ)
    s = flipped["habits_strong"]
    s["winner_points_by_kind"]["C"] = s["loser_points_by_kind"]["C"] - 1  # 勝った側が都市で負けた
    flipped["ai"] = {"name": "genX"}
    bad = build_tips_page.summary_failed_claims(flipped)
    assert any("#citywins" in m for m in bad)

    monkeypatch.setattr(refresh_ai_content, "BLOCKED", tmp_path / "tips_blocked.json")
    monkeypatch.setattr(refresh_ai_content, "current_ai", lambda: {"name": "genX"})
    monkeypatch.setattr(
        refresh_ai_content, "content_ai", lambda: {"tips": "gen1", "quiz": ["genX"]}
    )
    assert refresh_ai_content.is_stale()  # コツ集が古い
    refresh_ai_content.hold(flipped, bad)
    held = json.loads((tmp_path / "tips_blocked.json").read_text(encoding="utf-8"))
    assert held["ai"]["name"] == "genX" and held["failed_claims"] == bad
    assert set(held) >= {
        "habits_strong",
        "habits_greedy",
    }  # 直すときに tests/data/habits_history/ へ足せる
    assert not refresh_ai_content.is_stale()  # 同じAIでは毎日作り直さない
    monkeypatch.setattr(refresh_ai_content, "current_ai", lambda: {"name": "genY"})
    assert refresh_ai_content.is_stale()  # 次のAIが出たら、また試す


def test_no_held_tips_left_in_the_repository():
    """data/tips_blocked.json が main に残っていたら、言い切りの直しが済んでいない（Issue が開いている）。

    ここでは失敗にしない（自動の PR を止めないため）。中身が直し方どおりの形かだけ見る。
    """
    p = ROOT / "data" / "tips_blocked.json"
    if p.exists():
        held = json.loads(p.read_text(encoding="utf-8"))
        assert held["failed_claims"] and held["ai"]["name"]


def test_puzzle_disputed_by_two_generations_is_retired_without_an_issue():
    """世代ごとに答えが入れ替わる問題は2世代目で外し、人への知らせ（返す一覧）に入れない（s7t11、2026-11-20）。"""
    p = copy.deepcopy(json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))[:1])
    p[0].pop("disputes", None)
    n = len(p[0]["options"])
    res = [{"id": p[0]["id"], "diffs": [1.0] + [2.0] * (n - 1), "visits": [0.1] * n,
            "best_ok": False, "top": 1}]  # fmt: skip
    assert recheck_puzzles.apply_results(p, res, {"name": "genA"}) == [p[0]["id"]]
    assert "retired" not in p[0]
    # 同じ世代でもう一度確かめても外さない（世代が違うときだけ数える）
    assert recheck_puzzles.apply_results(p, res, {"name": "genA"}) == [p[0]["id"]]
    assert "retired" not in p[0]
    # 間に正解へ戻っても、別の世代でまた食い違ったら外す
    ok = [{**res[0], "best_ok": True, "top": 0}]
    recheck_puzzles.apply_results(p, ok, {"name": "genB"})
    assert "disputed" not in p[0]
    assert recheck_puzzles.apply_results(p, res, {"name": "genC"}) == []
    assert "disputed" not in p[0] and "genA" in p[0]["retired"] and "genC" in p[0]["retired"]


def test_retired_puzzles_stay_off_the_page_and_do_not_make_content_stale():
    puzzles = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))
    gone = [p["id"] for p in puzzles if p.get("retired")]
    assert "s7t11" in gone
    page = (
        (ROOT / "web/puzzles.json").read_text(encoding="utf-8")
        if (ROOT / "web/puzzles.json").exists()
        else ""
    )
    html = (ROOT / "docs/learn/quiz.html").read_text(encoding="utf-8")
    for pid in gone:
        assert f'"{pid}"' not in html and f'"{pid}"' not in page
    # 外した問題の checked_by は古いままでも、作り直しの判定（最新AIかどうか）に入れない
    names = refresh_ai_content.content_ai()["quiz"]
    live = {
        (p.get("checked_by") or {}).get("name")
        for p in puzzles
        if not p.get("exact") and not p.get("retired")
    }
    assert set(names) == live


def test_last_turn_claims_use_the_human_games():
    """#last（R-009）: 最後の6手番の言い切りは、強いAIの集計と人の棋譜の集計の両方で確かめる。"""
    summ = json.loads((ROOT / "docs/results/habits_summary.json").read_text(encoding="utf-8"))
    s = copy.deepcopy(summ["habits_strong"])
    assert "last6" in s
    assert build_tips_page.summary_failed_claims(summ) == []
    s["last6"]["final_turn_skip"] = (
        0.99  # 人より置かないことが多ければ、本文の言い切りは成り立たない
    )
    bad = build_tips_page.summary_failed_claims({**summ, "habits_strong": s})
    assert any("#last" in m for m in bad)


def test_last_turns_counts_unused_meeples_like_the_human_games():
    """使い残しは、人の棋譜の集計と同じく「最後の1手の前に手元に残っていた数」で数える。"""
    import summarize_habits

    def mv(left, supply, kind=None):
        return {"left": left, "supply": supply, "meeple": {"kind": kind} if kind else None}

    games = [{"moves": [mv(20, [3, 2], "C"), mv(11, [1, 0], "R"), mv(1, [0, 1]), mv(0, [1, 0])]}]
    lives = [{"left": 11, "kind": "R", "points": 3}, {"left": 20, "kind": "C", "points": 8}]
    r = summarize_habits.last_turns(games, lives)
    assert r["unused_mean"] == 0.5 and r["unused_rate"] == 0.5
    assert r["meeples_per_player"] == 0.5 and r["kind_share"]["R"] == 1.0
    assert r["points_per_meeple"] == 3 and r["place_rate_with_supply"] == 0.5
