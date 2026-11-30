"""終盤編のクイズ（data/puzzles.json の "exact": true、scripts/endgame_quiz.py）。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_puzzles
import endgame_quiz
import recheck_puzzles

from carcassonne.puzzles import snapshot

PUZ = json.loads((ROOT / "data/puzzles.json").read_text(encoding="utf-8"))
EXACT = [p for p in PUZ if p.get("exact")]


def test_there_are_endgame_puzzles():
    assert len(EXACT) >= 5
    for p in EXACT:
        assert len(p["options"]) == len(p["notes"]) == len(p["en"]["notes"])
        assert all("win" in o for o in p["options"])


def test_position_matches_deck_and_history():
    """問題の盤面・得点・手番のタイルが、山札と着手履歴から作り直したものと同じ（解説の前提）。"""
    for p in EXACT:
        st, meeples = endgame_quiz.replay(p)
        snap = snapshot(st, meeples)
        for k in ("board", "meeples", "scores", "supply", "player", "current", "remaining"):
            assert snap[k] == p[k], (p["id"], k)


def test_answers_are_exact():
    """読み切り直しても、正解（先頭）の勝つ確率がほかの選択肢より厳密に高く、書いてある値と同じ。"""
    for p in EXACT:
        r = recheck_puzzles.recheck_exact(p)
        assert r["best_ok"], p["id"]
        assert r["wins"] == [o["win"] for o in p["options"]], p["id"]


def test_page_data_and_order():
    pages = [build_puzzles.to_page(p) for p in PUZ if not p.get("disputed")]
    ex = [q for q in pages if q.get("exact")]
    assert ex and all("win" in o for q in ex for o in q["options"])
    # 終盤編は AI の世代の一文に混ぜない（読み切りなのでAIに依らない）
    assert "読み切り" not in build_puzzles.ai_note(PUZ)


def test_diff_objective_puzzles():
    """勝ち負けが動かない局面の問題（"obj": "diff"、R-020）は、読み切りの終局の点差で正解が1つに決まる。"""
    diff = [p for p in EXACT if p.get("obj") == "diff"]
    assert diff
    for p in diff:
        r = recheck_puzzles.recheck_exact(p)
        assert r["best_ok"], p["id"]
        assert r["diffs"] == [o["diff"] for o in p["options"]], p["id"]
        q = build_puzzles.to_page(p)
        assert q["obj"] == "diff" and all("diff" in o for o in q["options"])


def test_human_game_puzzles_match_the_record():
    """人の棋譜から作った問題（R-020）は、その対局のその手の局面で、人が実際に指した手は正解ではない。"""
    hum = [p for p in EXACT if str(p.get("source", "")).startswith("human:")]
    assert len(hum) >= 2
    for p in hum:
        _, key, ply = p["source"].split(":")
        r = endgame_quiz.human_record(key, int(ply))
        assert r["deck"] == p["deck"] and r["history"] == p["history"], p["id"]
        h = r["human"]
        assert p["options"][p["human_move"]]["move"] == [h[0], h[1], h[3], h[4]]
        assert p["human_move"] != 0, p["id"]
        # 人の名前は持たない（棋譜のキーと手数だけ）
        assert not any(k in p for k in ("name", "player_name", "author"))


def test_last_tile_facts_do_not_count_final_scoring_as_immediate():
    """最後の1枚の手の「置いた直後の点」に終局の得点（未完成・草原）を入れない（R-020 で +40点と出ていた）。"""
    last = [p for p in EXACT if p["deck_left"] == 0]
    assert last
    for p in last:
        for o in p["options"]:
            f = o["facts"]
            assert f.get("ends_game"), p["id"]
            assert (f["gain_me"], f["gain_opp"]) == (f["proj_me"], f["proj_opp"]), p["id"]
            assert not (f["meeple"] or {}).get("returned"), p["id"]
