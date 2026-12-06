"""対戦ページの「シャラクソンヌ」のAI（web/deep/、docs/PLAY_DEEP.md）の検証。

node で tests/play_deep_harness.mjs を実行する。網は使わない（決まった評価を渡す）ので、GPU もブラウザも要らない。
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from carcassonne import Move, State, load_tileset

from .test_joined_fields import POSITIONS, full_deck

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node が必要")
DEEP = ROOT / "docs" / "deep"


def run_js(args: dict):
    r = subprocess.run(
        [NODE, str(ROOT / "tests" / "play_deep_harness.mjs"), json.dumps(args)],
        capture_output=True, text=True, check=True, timeout=300,
    )  # fmt: skip
    return json.loads(r.stdout)


def play_data(lang: str = "") -> dict:
    text = (ROOT / "docs" / lang / "play_data.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("{") : text.rindex("};") + 1])


def test_wasm_positions_match_js_engine():
    """山札と着手列から作り直した WASM の局面は、毎手、JS エンジンと同じタイルを持ち同じ合法手になる。"""
    res = run_js({"cmd": "replay", "seeds": [1, 2, 3]})
    assert res["positions"] > 150
    assert res["mismatches"] == []


@pytest.mark.parametrize("ids, moves, forbidden", POSITIONS)
def test_wasm_agrees_on_fields_joined_around_the_board(ids, moves, forbidden):
    """同じタイルの2つの草原が盤を回り込んで繋がる局面（docs/RULES.md「手番」3）でも、WASM と JS エンジンの合法手は同じ。
    直す前の棋譜にありうる置けない農民の手を含む着手列も、止まらずに再生できる。"""
    ts = load_tileset()
    deck = full_deck(ids)
    st, history = State(deck, ts), []
    for x, y, vi, piece in moves:
        history.append([x, y, st.current, vi, piece])
        st.apply(Move(x, y, vi, piece))
    bad = [[x, y, st.current, vi, piece] for x, y, vi, piece in forbidden]
    res = run_js({"cmd": "joined", "deck": deck, "history": history, "forbidden": bad})
    assert res["same"] and res["after"] == [True] * len(bad)


def test_move_is_legal_and_stops_at_the_limits():
    """1手は合法手で、探索は回数の上限か時間の上限の早いほうで止まる。時間で打ち切った後も続けて使える。"""
    search = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))["search"]
    limits = [[400, 1e9], [100000, 0], [200, 1e9]]
    res = run_js({"cmd": "move", "seed": 5, "plies": 20, "search": search, "limits": limits})
    full, cut, again = res["runs"]
    assert all(r["isLegal"] and r["increasing"] for r in res["runs"])
    assert full["sims"] == 400 == full["visits"] and full["progress"] > 10
    # 時間切れ（上限 0 ミリ秒）でも根の評価だけは済ませて手を返す
    assert cut["evals"] >= 1 and cut["sims"] <= res["legal"]
    assert again["sims"] == 200
    # 根では全合法手（この局面は192手）を一度に評価するが、網へは小さい束に分けて渡す（GPU のメモリを抑える）
    assert res["legal"] > 100 and search["rootExpandAll"]
    assert res["maxRows"] == search["leafBatch"]


def test_page_data_has_the_deep_level():
    """公開ページのデータにシャラクソンヌの強さがあり、網のファイルが model.json のとおり（大きさ・SHA-256）。"""
    meta = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))
    model = DEEP / meta["file"]
    assert (
        model.stat().st_size == meta["bytes"] < 50_000_000
    )  # GitHub の1ファイルの上限（100MB）と読み込みの重さ
    assert hashlib.sha256(model.read_bytes()).hexdigest() == meta["sha256"]
    langs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/play_data.js"))
    for lang, base in (("", "deep/"), *((lg, "../deep/") for lg in langs)):
        lv = play_data(lang)["levels"]["deep"]
        assert lv["label"]
        assert lv["deep"]["base"] == base and lv["deep"]["model"] == meta
        assert lv["deep"]["maxMs"] < 10000 and lv["deep"]["maxSims"] == 3200
        assert not {"sims", "eg"} & lv.keys()  # JS エンジンの探索の設定は持たない
    for name in (
        "deep_worker.js",
        "deep_player.mjs",
        "ccarcassonne.mjs",
        "ccarcassonne_core.mjs",
        "ccarcassonne_core.wasm",
        "research.mjs",
    ):
        assert (DEEP / name).read_bytes() == (ROOT / "web" / "deep" / name).read_bytes()
    assert not (
        ROOT / "docs" / "en" / "deep"
    ).exists()  # 英語版は日本語版と同じものを読む（網を2つ置かない）


def test_deep_level_is_left_out_without_the_model(tmp_path, monkeypatch):
    """網（docs/deep/model.json）が無ければ、この強さを選択肢に出さない（ページは作れる）。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_play_page

    monkeypatch.setattr(build_play_page, "DEEP_MODEL", tmp_path / "model.json")
    assert "deep" not in build_play_page.play_data()["levels"]
    assert "strong" in build_play_page.play_data()["levels"]


def test_deep_games_are_accepted_as_records():
    """シャラクソンヌとの対局の棋譜（level が "deep"）も受け取れる。"""
    from carcassonne.human_games import LEVELS

    assert "deep" in LEVELS


def test_read_maps_aux_outputs_to_the_board():
    """局面の読み（AIの読み）: 網の補助の出力（地物の帰属・最終得点）を、盤のタイルの断片と先手・後手の向きへ正しく移す。

    網の代わりの評価は、トークン k の欄 j で類 (k + j) % 4 が最大の帰属と、[自分 10, 相手 3] の得点を返す。
    タイルのトークンは frontier の後に置いた順に並び、欄は WASM の slot − 1（辺4→半辺8→修道院1）。"""
    res = run_js({"cmd": "read", "seed": 5, "plies": [0, 7, 8, 30], "aux": True})
    for x in res["reads"]:
        r, me = x["r"], x["player"]
        assert r["player"] == me
        assert len(r["owner"]) == len(x["board"]) > 0
        for (ox, oy, opi, probs), (bx, by, bpi, tok, _, _), slot in zip(
            r["owner"], x["board"], x["slots"]
        ):
            assert (ox, oy, opi) == (bx, by, bpi) and 1 <= slot <= 13
            assert abs(sum(probs) - 1) < 1e-5
            cls = (tok + slot - 1) % 4  # 0 誰もいない / 1 自分 / 2 相手 / 3 両方
            seat_cls = cls if cls in (0, 3) or me == 0 else 3 - cls  # 先手・後手の向きへ
            assert max(range(4), key=lambda i: probs[i]) == seat_cls
        assert r["score"] == ([10, 3] if me == 0 else [3, 10])
        assert r["diff"] == (7 if me == 0 else -7)
        assert (r["win"] > 0.5) == (me == 0)  # 手番の勝ちの見込み（value > 0）を先手の勝率へ


def test_read_without_aux_outputs():
    """補助の出力が無い網（今の model.onnx）でも、勝率だけは読める。"""
    res = run_js({"cmd": "read", "seed": 5, "plies": [3], "aux": False})
    r = res["reads"][0]["r"]
    assert r["owner"] is None and r["score"] is None and r["diff"] is None
    assert 0 < r["win"] < 1


def test_read_after_averages_over_the_next_tile():
    """手の良し悪しの印に使う「手の直後の勝率」（read の after）: 次に引くタイルの種類ごとに網を1回ずつ通して平均し、
    向きは先手の勝率。終局した局面は最終得点の勝敗。after を頼まない read には付かない。"""
    res = run_js({"cmd": "after", "seed": 5, "plies": [1, 2, 20]})
    for c in res["cases"]:
        r = c["r"]
        assert not c["plainHasAfter"]
        if c["over"]:
            a, b = c["scores"]
            assert (
                r["over"]
                and r["after"] == (1 if a > b else 0 if a < b else 0.5)
                and c["calls"] == 0
            )
            continue
        # 価値が一定の網: 次の手番（引いた人）から見た勝率が同じなので、平均も同じ（先手の向きへ直した値）
        assert abs(r["after"] - r["win"]) < 1e-6
        assert (r["after"] > 0.5) == (c["next"] == 0)
        # 今の局面の読み 2回（after あり・なし）+ 次に引きうる種類の数（基本セットは24種類まで）
        assert 3 <= c["calls"] <= 2 + 24


def test_analyze_has_the_js_engine_form():
    """おすすめの手（ヒント・採点）用の analyze は、JS エンジンの analyze と同じ形で、先頭は同じ探索の move の手。"""
    search = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))["search"]
    res = run_js({"cmd": "analyze", "seed": 5, "plies": 12, "sims": 300, "search": search})
    assert res["keys"] == res["jsKeys"] == ["cell", "diff", "g", "piece", "visits"]
    assert res["allLegal"] and res["sorted"] and res["finite"] and res["sameAsMove"]
    assert res["n"] > 1 and res["visits"] >= 300 - 1


def test_page_data_has_the_analyze_budget():
    """おすすめの手の探索の上限（回数・時間）が公開ページのデータにある。"""
    lv = play_data()["levels"]["deep"]["deep"]
    assert lv["analyzeSims"] == 3200 and 0 < lv["analyzeMs"] <= lv["maxMs"]


def test_analyze_solves_the_last_three_tiles():
    """山札の残りが3枚以下なら、おすすめの手は読み切りの最善手で、人の手と2手だけを勝つ確率つきで返す（docs/PLAY_DEEP.md）。"""
    res = run_js({"cmd": "solve", "seeds": [5, 6, 7], "left": [0, 1, 2, 3]})
    assert len(res["cases"]) >= 6 and {c["left"] for c in res["cases"]} >= {1, 2, 3}
    for c in res["cases"]:
        assert c["exact"] and not c["offExact"] and c["legalBest"]
        assert c["bestWin"] == c["maxWin"]
        assert c["hintN"] == 1 and c["n"] in (1, 2)  # 人の手が最善手そのものなら1手だけ
        assert c["mineWin"] == c["minWin"] and (c["n"] == 2 or c["minWin"] == c["maxWin"])
        assert c["diff"] == [50 * w for w in [c["bestWin"], c["mineWin"]][: c["n"]]]
        assert c["keys"] == ["cell", "diff", "exact", "g", "piece", "visits", "win"]
        # 時間切れなら読み切りの手を返さず、探索で出す（人の手だけ時間切れでも、物差しを混ぜない）
        assert not c["timedOut"]["best"]["exact"] and c["timedOut"]["best"]["finite"]
        assert c["timedOut"]["mine"]["finite"] and c["timedOut"]["mine"]["exact"] == (
            not c["twoSolves"]
        )
    assert any(c["twoSolves"] for c in res["cases"])


def test_page_data_has_the_solve_budget():
    """おすすめの手の読み切りの上限（1回1秒）が公開ページのデータにある。"""
    assert play_data()["levels"]["deep"]["deep"]["solveMs"] == 1000


def test_the_page_passes_the_played_move_to_the_worker_and_reads_the_model_by_its_hash():
    """採点では人の手を Worker に渡す（渡さないと読み切りの損が出ない）。網の URL は中身ごとに変わる（差し替えたあと、ブラウザに残った前の網を読まない）。"""
    assert "played: job.played || null" in (ROOT / "web" / "play_local.js").read_text(
        encoding="utf-8"
    )
    assert "${model.file}?v=${model.sha256.slice(0, 16)}" in (
        ROOT / "web" / "deep" / "deep_worker.js"
    ).read_text(encoding="utf-8")
