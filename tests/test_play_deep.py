"""対戦ページの「シャラクソンヌ」のAI（web/deep/、docs/PLAY_DEEP.md）の検証。

node で tests/play_deep_harness.mjs を実行する。網は使わない（決まった評価を渡す）ので、GPU もブラウザも要らない。
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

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
    for lang, base in (("", "deep/"), ("en", "../deep/")):
        lv = play_data(lang)["levels"]["deep"]
        assert "シャラクソンヌ" in lv["label"] or "Sharakusonne" in lv["label"]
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
