"""人がAIと指した棋譜（対戦ページから送ってもらうもの）の検査・受け取り・学習データ化。"""

from __future__ import annotations

import json
import random

import numpy as np
import pytest

from carcassonne import human_games as hg
from carcassonne.fast import Fast
from carcassonne.fast_eval import NF
from carcassonne.selfplay_loop import Config, Loop
from carcassonne.state import State
from carcassonne.tiles import load_tileset

TS = load_tileset()


def make_record(seed: int, human_seat: int = 0) -> dict:
    """Python 版でランダムに1局指し、対戦ページが書き出すのと同じ形の棋譜にする。"""
    rng = random.Random(seed)
    deck = [i for i, t in enumerate(TS.types) for _ in range(t.count)]
    deck.remove(TS.start)
    rng.shuffle(deck)
    st = State(deck, TS)
    moves = []
    while not st.over:
        m = st.random_move(rng, 0.5)
        moves.append([m.x, m.y, m.variant, -1 if m.piece is None else m.piece])
        st.apply(m)
    return {
        "v": 1, "deck": deck, "moves": moves, "human_seat": human_seat, "level": "strong",
        "ai": "gen1", "coach": False, "hints": 0, "undos": 0, "scores": list(st.scores),
        "name": "山田",
    }  # fmt: skip


def issue_body(rec: dict) -> str:
    return f"<!-- {hg.MARK} -->\n説明\n\n```json\n{json.dumps(rec)}\n```\n"


def test_normalize_accepts_valid_game_and_drops_name():
    rec = hg.normalize(make_record(1), TS)
    assert "name" not in rec and rec["ai"] == "gen1"
    assert set(rec) == set(hg.KEEP)


@pytest.mark.parametrize(
    ("change", "msg"),
    [
        (lambda r: r["moves"].__setitem__(3, [40, 40, 0, -1]), "置けない"),
        (lambda r: r.__setitem__("scores", [999, 0]), "得点"),
        (
            lambda r: r.__setitem__("deck", r["deck"][:-1] + [(r["deck"][-1] + 1) % len(TS.types)]),
            "71枚",
        ),
        (lambda r: r.__setitem__("moves", r["moves"][:-5]), "最後まで"),
        (lambda r: r.__setitem__("level", "god"), "level"),
        (lambda r: r.__setitem__("v", 2), "版"),
    ],
)
def test_normalize_rejects_broken_records(change, msg):
    rec = make_record(2)
    change(rec)
    with pytest.raises(hg.RecordError, match=msg):
        hg.normalize(rec, TS)


def test_ingest_issue_adds_once(tmp_path):
    path = tmp_path / "games.jsonl"
    body = issue_body(make_record(3))
    assert hg.ingest_issue(body, path, TS)[0] == "added"
    assert hg.ingest_issue(body, path, TS)[0] == "duplicate"
    assert len(hg.load(path)) == 1
    assert hg.ingest_issue("ただの Issue", path, TS)[0] == "invalid"
    assert hg.ingest_issue(f"<!-- {hg.MARK} -->\n```json\n{{壊れた\n```", path, TS)[0] == "invalid"
    assert len(hg.load(path)) == 1


def test_to_data_and_report(tmp_path):
    games = [hg.normalize(make_record(s, s % 2), TS) for s in (4, 5)]
    X, y, p, g = hg.to_data(Fast(), games)
    n = sum(len(r["moves"]) for r in games)
    assert X.shape == (n, NF) and len(y) == len(p) == len(g) == n
    # 終局得点差は手番の視点（先手の差の符号を、後手の局面では反転）
    s0 = games[0]["scores"]
    assert y[0] == s0[0] - s0[1]
    w = np.load("models/eval_champion.npy")
    text = hg.report_md(Fast(), games, np.concatenate([w, np.zeros(NF - len(w))]))
    assert "受け取った対局: 2局" in text and "| strong | 2 |" in text
    # 各局・各「大きく下がった手」から対戦ページの再生へ飛べる（番号は1始まり、手はその直前から）
    assert f"[1局目]({hg.replay_url(1)})" in text and f"[2局目]({hg.replay_url(2)})" in text
    assert hg.replay_url(2, 5).endswith("play.html#replay=2&ply=5")


def test_selfplay_loop_mixes_human_games(tmp_path):
    games = tmp_path / "human.jsonl"
    hg.add(games, hg.normalize(make_record(6), TS))
    cfg = Config(games=1, chunk=1, sims=10, depth=2, window=1, workers=1, human_games=str(games))
    loop = Loop(tmp_path / "loop", cfg, "models/eval_v6_lin.npy")
    loop.step()  # 自己対戦
    _, y, _, g = loop.load_window()
    n_h = len(hg.load(games)[0]["moves"])
    assert loop.n_human == n_h and len(y) > n_h
    assert (g[:n_h] == 0).all() and g[n_h:].min() == 1  # 人の局は先頭、自己対戦はその後
    loop.cfg.human_weight = 0
    assert len(loop.load_window()[1]) == len(y) - n_h


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node が必要")
def test_browser_record_is_accepted():
    """公開ページ（JavaScript）が書き出す棋譜を、Python 側がそのまま受け取れる。"""
    from tests.test_play_js import run_js

    for rec in run_js({"cmd": "record", "seeds": [1, 2]}):
        out = hg.normalize(rec, TS)
        assert out["undos"] == 1 and out["moves"] == rec["moves"]


def test_form_rows_are_checked_and_added(tmp_path):
    """Google フォームの回答（公開 CSV）から、正しい棋譜だけを足す。"""
    import csv
    import io

    good = json.dumps(make_record(7))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["タイムスタンプ", "棋譜"])
    w.writerows(
        [["2026/11/12 3:00:00", good], ["2026/11/12 3:01:00", good], ["x", "test"], ["y", ""]]
    )
    texts = hg.form_texts(buf.getvalue())
    assert len(texts) == 3
    got = hg.ingest_rows(texts, tmp_path / "g.jsonl", TS)
    assert {k: got[k] for k in ("added", "duplicate", "invalid")} == {
        "added": 1,
        "duplicate": 1,
        "invalid": 1,
    }
    assert len(got["errors"]) == 1


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node が必要")
def test_browser_replay_steps_through_record():
    """対戦ページの再生（play_local.js の ReplayGame）が、受け取った棋譜を一手ずつ正しくたどる。"""
    from tests.test_play_js import run_js

    good = [hg.normalize(make_record(s, s % 2), TS) for s in (8, 9)]
    bad = make_record(10)
    bad["moves"][3] = [40, 40, 0, -1]
    short_deck = make_record(11)
    short_deck["deck"] = short_deck["deck"][:-1]
    got = run_js({"cmd": "replay", "records": [*good, bad, short_deck], "ply": 10, "analyze": True})
    for rec, r in zip(good, got["out"], strict=False):
        assert r["mid"] == {
            "board": 11, "replay": r["mid"]["replay"], "over": False, "placements": 0
        }  # fmt: skip
        assert r["mid"]["replay"]["ply"] == 10 and r["mid"]["replay"]["total"] == len(rec["moves"])
        assert r["end"]["over"] and r["end"]["scores"] == rec["scores"]
        # 形勢の線は 0 手目から終局まで。終局では見込みの点差 = 本当の点差（人 − AI）
        h = rec["human_seat"]
        curve = r["end"]["curve"]
        assert (
            len(curve) == len(rec["moves"]) + 1
            and curve[-1] == rec["scores"][h] - rec["scores"][1 - h]
        )
        # 10手目の採点: AIの最善手と損した点（損が1点以上なら紫の点線のおすすめも出す）
        a = r["analysis"]["a"]
        assert a["human"] == ((9 % 2) == h) and set(a["best"]) >= {"x", "y", "v"}
        assert a["loss"] is None or a["loss"] >= 0
        assert (r["analysis"]["coach"] is not None) == (a["loss"] is None or a["loss"] >= 1)
    assert "4手目" in got["out"][2]["error"]
    assert "71枚" in got["out"][3]["error"]
    assert got["closed"] is None  # 再生の前に対局がなければ、閉じると何もない


def test_form_ingest_has_backup_runs_and_detects_missed_days():
    """朝の取り込みが動かなくても、その日のうちに取り込み、動かなかったことに気づく。

    2026-11-13: GitHub の schedule が朝 6:17 の回を出さず、届いた4局がページに出なかった。
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    wf = (root / ".github/workflows/human-games.yml").read_text(encoding="utf-8")
    crons = re.findall(r'cron:\s*"([^"]+)"', wf)
    assert "17 21 * * *" in crons, "朝 6:17 JST の回が要る"
    assert len({c.split()[1] for c in crons}) >= 3, "同じ日に予備の回を（別の時刻で）2つ以上"
    assert "取り込みが止まっていなかったか" in wf


def test_late_rows_flags_games_waiting_too_long():
    from datetime import datetime, timedelta, timezone

    jst = timezone(timedelta(hours=9))
    now = datetime(2026, 11, 13, 7, 0, tzinfo=jst)
    rec = json.dumps(make_record(7))
    rows = [
        ("2026/11/11 6:00:00", rec),
        ("2026/11/12 20:00:00", rec),
        ("x", rec),
        ("2026/11/10 1:00:00", "壊れた"),
    ]
    late = hg.late_rows(rows, set(), now)
    assert len(late) == 1 and late[0].startswith("2026/11/11 6:00:00")
    assert hg.late_rows(rows, {hg.key(json.loads(rec))}, now) == []  # 取り込み済みなら数えない


def test_ingest_rows_reports_why_rows_were_rejected(tmp_path):
    """受け取れなかった行は理由を返す（黙って捨てると、ページに出ない理由が分からない）。"""
    out = hg.ingest_rows(["{壊れた", '{"v": 1}'], tmp_path / "g.jsonl")
    assert out["invalid"] == 2 and out["added"] == 0
    assert len(out["errors"]) == 2 and out["errors"][0].startswith("1件目")


def test_same_game_sent_twice_is_counted_once(tmp_path):
    """同じ対局を何度送っても（フォーム2回・GitHub・ヒント数などの付け足しが違っても）1局として数える。"""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from check_data_append_only import game_key

    rec = make_record(11)
    path = tmp_path / "g.jsonl"
    other = dict(rec, hints=3, coach=True, level="standard", ai="gen9")
    got = hg.ingest_rows([json.dumps(rec), json.dumps(rec), json.dumps(other)], path, TS)
    assert (got["added"], got["duplicate"]) == (1, 2)
    status, msg = hg.ingest_issue(issue_body(rec), path, TS)
    assert status == "duplicate" and "ありがとう" in msg  # 責めずにお礼を言う
    assert len(hg.load(path)) == 1
    # numba の要らない data ジョブの検査（check_data_append_only.py）も同じ見出しを使う
    assert game_key(hg.load(path)[0]) == hg.key(hg.load(path)[0])


def _resigned_record(n: int = 10, seat: int = 0) -> dict:
    """人（seat）の手番まで n 手ランダムに指して投了した棋譜。"""
    rng = random.Random(3)
    st = State.new_game(5)
    moves = []
    while len(moves) < n or st.player != seat:
        m = rng.choice(st.legal_moves())
        st.apply(m)
        moves.append([m.x, m.y, m.variant, -1 if m.piece is None else m.piece])
    return {"v": 1, "deck": list(st.deck), "moves": moves, "human_seat": seat, "level": "strong",
            "ai": "x", "coach": False, "hints": 0, "undos": 0, "scores": list(st.scores),
            "resigned": seat}  # fmt: skip


def test_resigned_game_is_accepted_and_kept_out_of_training():
    """投了した棋譜（2026-12-09）: 投了した人の手番で止まっていれば受け取り、人の負けと数え、
    終局得点差を答えにする学習（to_data）には使わない。終局まで指した局の形は変えない。"""
    rec = hg.normalize(_resigned_record())
    assert rec["resigned"] == 0 and len(rec["moves"]) >= 10
    assert not hg.rec_human_won(rec)
    assert hg.summary([rec])["strong"]["human_wins"] == 0
    assert list(hg.replay(Fast(), rec))  # 再生（弱点探し）はできる
    X, y, _, _ = hg.to_data(Fast(), [rec])
    assert len(X) == 0 and len(y) == 0
    row = hg.public_index([rec])[0]
    assert row[6:] == ["", 1]  # 名前なしでも8つ目に投了の印
    bad = dict(_resigned_record(), resigned=1)  # 投了できるのは人だけ
    with pytest.raises(hg.RecordError):
        hg.normalize(bad)
    nores = {k: v for k, v in _resigned_record().items() if k != "resigned"}
    with pytest.raises(hg.RecordError, match="最後まで"):
        hg.normalize(nores)
    ai_turn = _resigned_record()
    ai_turn["moves"] = ai_turn["moves"][:-1]  # AIの手番で止まった投了は受け取らない
    with pytest.raises(hg.RecordError):
        hg.normalize(ai_turn)
