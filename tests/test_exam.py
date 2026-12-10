"""カルカソンヌ模試（scripts/exam.py）: 受付中のページに答えが入らないこと・採点・順位・棋譜の取り込みとの分け方。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import exam

from carcassonne import human_games as hg
from carcassonne.state import Move, State

EXAM = exam.load_exam("exam1")
P1, P2 = EXAM["puzzles"][:2]


def answer(client, picks, name="", exam_id="exam1"):
    return json.dumps(
        {"exam": exam_id, "client": client, "name": name, "answers": picks}, ensure_ascii=False
    )


def best_key(p):
    return exam.opt_key(exam.best_move(p))


def worst_key(p):
    return exam.opt_key(min(p["moves"], key=lambda m: m["diff"])["move"])


def test_points_and_grades():
    assert [exam.points_for(x) for x in (0, 0.9, 1.0, 2.9, 3.0, 5.9, 6.0, 20)] == [
        10,
        10,
        5,
        5,
        2,
        2,
        0,
        0,
    ]
    assert [exam.grade(x) for x in (100, 90, 89, 70, 50, 49, 0)] == [
        "S",
        "S",
        "A",
        "A",
        "B",
        "C",
        "C",
    ]


def test_exam_puzzles_have_every_legal_move_and_a_clear_answer():
    """問題の "moves" は局面で置けるすべての手で、正解は2番目の手より2点以上よい（際どい問題にしない）。"""
    assert len(EXAM["puzzles"]) == 10
    # 序盤（15手目まで）・中盤（40手目まで）・終盤を混ぜる（satou 2026-12-07: 終盤も2問ほど）
    turns = [p["turn"] for p in EXAM["puzzles"]]
    assert min(turns) <= 15 and any(15 < t <= 40 for t in turns) and sum(t > 40 for t in turns) >= 2
    for p in EXAM["puzzles"]:
        st = State.new_game(p["seed"])
        for x, y, _t, v, pc in p["history"]:
            st.apply(Move(x, y, v, pc))
        assert len(st.history) + 1 == p["turn"]
        assert {tuple(m) for m in st.legal_moves()} == {tuple(m["move"]) for m in p["moves"]}, p[
            "id"
        ]
        d = sorted((m["diff"] for m in p["moves"]), reverse=True)
        assert d[0] - d[1] >= 2.0, p["id"]
        assert p["title"] and p["explain"] and p["lesson"]


def test_open_page_has_no_answers():
    d = exam.page_data(EXAM, None)
    blob = json.dumps(d, ensure_ascii=False)
    for q in d["puzzles"]:
        assert set(q) == set(exam.BOARD_KEYS) | {"moves"}
        assert all(isinstance(m, list) and len(m) == 4 for m in q["moves"])
    for p in EXAM["puzzles"]:
        assert p["explain"][0] not in blob and p["title"] not in blob
    assert '"diff"' not in blob


def test_score_counts_first_answer_in_period_only():
    rows = [
        (
            "2026/12/08 10:00:00",
            answer("a", {P1["id"]: best_key(P1), P2["id"]: best_key(P2)}, "名人"),
        ),
        ("2026/12/08 11:00:00", answer("a", {P1["id"]: worst_key(P1)})),  # 2回目は数えない
        (
            "2026/12/09 10:00:00",
            answer("b", {P1["id"]: best_key(P1)}, "a@b.com"),
        ),  # 名前は使えない→匿名
        (
            "2026/12/09 11:00:00",
            answer("c", {P1["id"]: best_key(P1), P2["id"]: "99,99,0,n"}),
        ),  # 置けない手は0点
        ("2026/12/15 10:00:00", answer("d", {P1["id"]: best_key(P1)})),  # 締め切り後
        ("2026/12/07 17:59:00", answer("e", {P1["id"]: best_key(P1)})),  # 受付の前
        ("2026/12/09 12:00:00", answer("f", {P1["id"]: best_key(P1)}, exam_id="other")),
        ("2026/12/09 12:00:00", '{"v": 1, "moves": []}'),  # 棋譜は数えない
    ]
    res = exam.score(EXAM, rows)
    assert res["count"] == 3
    assert [
        (e["client"], e["points"], e["rank"], e["name"], e["grade"]) for e in res["ranking"]
    ] == [
        ("a", 20, 1, "名人", "C"),
        ("b", 10, 2, "", "C"),
        ("c", 10, 2, "", "C"),
    ]
    assert res["share"][P1["id"]] == {best_key(P1): 3}
    assert res["answered"][P2["id"]] == 1


def test_results_page_has_answers_and_shares():
    res = exam.score(EXAM, [("2026/12/08 10:00:00", answer("a", {P1["id"]: best_key(P1)}))])
    q = exam.page_data(EXAM, res)["puzzles"][0]
    assert q["best"] == exam.best_move(P1)
    assert q["scores_of"][best_key(P1)] == {"points": 10, "loss": 0.0, "share": 100}
    assert q["explain"] == P1["explain"]


def test_form_ingest_skips_exam_answers(tmp_path):
    out = hg.ingest_rows([answer("a", {})], tmp_path / "g.jsonl")
    assert out["exam"] == 1 and out["invalid"] == 0 and out["added"] == 0


def test_page_move_key_matches_python():
    tpl = (ROOT / "web" / "exam_template.html").read_text(encoding="utf-8")
    assert 'const moveKey = m => m.map(v => v === null ? "n" : v).join(",");' in tpl
    assert exam.opt_key([1, -2, 3, None]) == "1,-2,3,n"


def test_banner_is_inserted_once(tmp_path):
    page = tmp_path / "index.html"
    page.write_text('<body><nav class="site">x</nav><h1>t</h1>', encoding="utf-8")
    for _ in range(2):
        exam.put_banner(page, exam.banner_html(EXAM, "exam/"))
    h = page.read_text(encoding="utf-8")
    assert h.count(exam.B0) == 1 and h.index(exam.B0) > h.index("</nav>")


def test_intro_video_is_shown_only_after_it_goes_public():
    # 紹介動画は公開時刻を過ぎてから出す（ページの JS が EX.video.from を見る）。受付より前に公開しない
    v = exam.page_data(EXAM, None)["exam"].get("video")
    if v is None:
        return
    assert v["url"].startswith("https://youtu.be/") or v["url"].startswith(
        "https://www.youtube.com/"
    )
    assert exam.parse_time(v["from"]) >= exam.parse_time(EXAM["open"])
    assert "EX.video.from" in exam.TEMPLATE.read_text(encoding="utf-8")


def test_answers_are_sent_inside_the_page():
    """答えはページの中で formResponse へ直接送る。フォームを開いただけで「送りました」にしない（2026-12-07 の不具合）。"""
    src = (ROOT / "web" / "exam_template.html").read_text(encoding="utf-8")
    send = src[src.index('const send = $("btnSend")') : src.index("function renderProgress()")]
    assert "/formResponse" in send and 'mode: "no-cors"' in send
    assert "window.open" not in send
    # 送信済みにするのは POST が届いたあと（then の中）だけ
    assert send.count("st.sent = true") == 1
    assert "submitForm(body).then(() => { st.sent = true;" in send


def test_results_wait_for_announced_time():
    """X で告知した結果発表の時刻（results_at）より前は、採点が済んでいても結果を出さない（2026-12-07）。"""
    at = EXAM.get("results_at")
    if at is None:
        return
    assert exam.parse_time(at) > exam.parse_time(EXAM["close"])
    assert exam.page_data(EXAM, None)["exam"]["results_at"] == at
    src = exam.TEMPLATE.read_text(encoding="utf-8")
    assert "RES && NOW >= RESULTS_AT" in src
    assert exam.jst(at) in exam.banner_html(EXAM, "exam/")


def test_count_shows_only_the_number(tmp_path, monkeypatch, capsys):
    """途中経過（X の「◯人が受験」）は人数だけ。答え・点数・名前は出さない。"""
    import csv

    rows = [
        ("2026/12/08 10:00:00", answer("a", {P1["id"]: best_key(P1)}, "名人")),
        ("2026/12/08 11:00:00", answer("a", {P1["id"]: worst_key(P1)})),  # 同じ人の2回目
        ("2026/12/09 10:00:00", answer("b", {P1["id"]: best_key(P1)})),
        ("2026/12/09 12:00:00", '{"v": 1, "moves": []}'),  # 棋譜は数えない
    ]
    f = tmp_path / "form.csv"
    with f.open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows([("タイムスタンプ", "棋譜"), *rows])
    monkeypatch.setattr(exam, "load_exam", lambda _id: EXAM)
    out = tmp_path / "count.json"
    monkeypatch.setattr(
        sys, "argv", ["exam.py", "count", "x", "--csv", str(f), "--result", str(out)]
    )
    assert exam.main() == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["count"] == 2
    printed = capsys.readouterr().out
    assert "名人" not in printed and best_key(P1) not in printed and "points" not in printed
