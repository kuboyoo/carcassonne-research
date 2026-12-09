"""人が勝った局を「引きの運」と「手の良し悪し」に分ける集計（scripts/luck_skill.py）。"""

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import human_games as hgs
import luck_skill as ls

from .test_human_games import make_record


def fake_reads(rec: dict, seed: int) -> list[dict]:
    """先手の勝率の読み（でたらめ）。終局の after は結果（勝ち1・負け0・引き分け0.5）。"""
    rng = random.Random(seed)
    n = len(rec["moves"])
    rows = [{"n": rng.random(), "a": rng.random()} for _ in range(n)]
    s = rec["scores"]
    rows[-1]["a"] = 1.0 if s[0] > s[1] else (0.0 if s[0] < s[1] else 0.5)
    return rows


def test_split_sums_to_result_for_both_seats():
    for seat in (0, 1):
        rec = make_record(3, human_seat=seat)
        row = ls.split(rec, fake_reads(rec, 5))
        h = rec["scores"][seat] - rec["scores"][1 - seat]
        result = 100 if h > 0 else (0 if h < 0 else 50)
        # 最初の見込み＋引き＋両者の手 = 結果（四捨五入の誤差だけ）
        assert abs(row["start"] + row["luck"] + row["skill"] - result) < 0.5
        assert abs(row["skill"] - row["human_moves"] - row["ai_moves"]) < 0.2
        assert 0 <= row["turned"] <= row["doubt"]


def test_kind_and_summary_counts():
    rows = [
        {"level": "deep", "margin": 10, "luck": 60, "skill": -10, "human_moves": -5,
         "ai_moves": -5, "peak_ai": 90, "doubt": 2, "turned": 1},
        {"level": "deep", "margin": 0, "luck": -5, "skill": 30, "human_moves": 25,
         "ai_moves": 5, "peak_ai": 40, "doubt": 0, "turned": 0},
        {"level": "deep", "margin": -20, "luck": -10, "skill": -30, "human_moves": -30,
         "ai_moves": 0, "peak_ai": 99, "doubt": 4, "turned": 1},
    ]  # fmt: skip
    s = ls.summarize(rows)["deep"]
    assert (s["games"], s["human_wins"], s["draws"]) == (3, 1, 1)
    assert s["win_kinds"] == {"luck": 1, "skill": 1}
    assert (s["turned_win"], s["turned_loss"]) == (50, 25)
    assert s["win_after_ai_80"] == 1


def test_swings_tags_moves():
    rec = make_record(4)
    reads = [{"n": 0.5, "a": 0.5} for _ in rec["moves"]]
    reads[10] = {"n": 0.5, "a": 0.9}  # 11手目（先手＝人）で人の勝率が40%上がった
    sw = ls.swings(rec, reads)
    assert [(s["ply"], s["who"], s["phase"]) for s in sw] == [(11, "human", "early")]
    assert sw[0]["tags"] and all(isinstance(t, str) for t in sw[0]["tags"])


def test_luck_summary_reads_deep_part(tmp_path):
    assert hgs.luck_summary(tmp_path / "none.json") is None
    p = tmp_path / "luck.json"
    rows = [{"level": "deep", "margin": 5, "luck": 1, "skill": 0, "human_moves": 0,
             "ai_moves": 0, "peak_ai": 50, "doubt": 0, "turned": 0}]  # fmt: skip
    p.write_text(ls.json.dumps({"summary": ls.summarize(rows)}), encoding="utf-8")
    s = hgs.luck_summary(p)
    assert s["human_wins"] == 1 and s["win_kinds"] == {"luck": 1, "skill": 0}


def _row(no, margin, luck, skill, loss, slips=()):
    return {"no": no, "gid": f"g{no}", "level": "deep", "margin": margin, "luck": luck,
            "skill": skill, "human_moves": skill, "ai_moves": 0, "start": 50,
            "coach_loss": loss, "ai_slips": list(slips)}  # fmt: skip


def test_clean_losses_compares_halves_with_wins():
    rows = [_row(i, -5 - i, -30 + i, -10, 20 + i) for i in range(8)]  # AIが勝った8局
    rows.append(_row(9, 12, 60, -20, 25))  # 人の勝ち
    c = ls.clean_losses(rows)
    assert (c["losses"], c["half"], c["wins"]) == (8, 4, 1)
    assert c["coach_loss"] == [21.5, 25.5, 25.0]
    assert c["by_luck"] == [4, 4]  # 引きの方が大きく負けた局（luck < skill）
    assert c["close"] == [4, 2]  # 10点差以内の負け
    assert ls.clean_losses(rows[:3]) is None


def test_slips_counts_and_hides_named_games():
    s1 = {
        "ply": 60,
        "pp": 12.0,
        "phase": "late",
        "tags": ["見送り"],
        "no": 1,
        "gid": "g1",
        "margin": -3,
        "check": {"sims": 12800, "same": True, "share": 0.9, "loss": 0.0},
    }
    s2 = {"ply": 66, "pp": 9.0, "phase": "late", "tags": ["置く:草原"], "no": 2, "gid": "g2",
          "margin": 4, "check": {"sims": 12800, "same": False, "share": 0.2, "loss": 1.5}}  # fmt: skip
    rows = [_row(1, -3, 0, 0, 20, [s1]), _row(2, 4, 0, 0, 20, [s2])]
    s = ls.slips(rows, {}, 100, hide={"g1"})
    assert (s["ai_moves"], s["count"], s["games"], s["first_ply"]) == (100, 2, 2, 60)
    assert (s["no_meeple"], s["farm"]) == (1, 1)
    assert s["result"] == {"loss": 1, "win": 1}
    assert (s["checked"], s["check_same"], s["check_loss"]) == (2, 1, [1.5])
    assert [x["no"] for x in s["list"]] == [2]  # ハンドルネームのある局は例に出さない


def test_ai_slip_plies_only_ai_moves():
    rec = make_record(4, human_seat=0)
    reads = [{"n": 0.5, "a": 0.5} for _ in rec["moves"]]
    reads[3] = {"n": 0.5, "a": 0.6}  # 4手目（後手＝AI）で先手＝人の勝率が10%上がった
    reads[4] = {"n": 0.5, "a": 0.9}  # 5手目は人の手なので数えない
    assert ls.ai_slip_plies(rec, reads) == [4]
