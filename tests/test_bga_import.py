"""BGA の対局の記録の読み込み（web/bga_import.js、docs/BGA_IMPORT.md）。

node で tests/bga_import_harness.js を実行する。ランダムな対局を BGA の記録の形に書き直して読み込み、
元の棋譜（山札・指し手・得点）に戻るか、途中までの記録・拡張・3人以上を断るかを確かめる。
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node が必要")

# 本物の BGA の終局した対局（2026-12-09、拡張の短い形。名前と BGA の番号は消してある）
REAL_GAME = ROOT / "tests" / "data" / "bga_real_game.json"


def run(args: dict):
    r = subprocess.run(
        [NODE, str(ROOT / "tests" / "bga_import_harness.js"), json.dumps(args)],
        capture_output=True, text=True, check=True, timeout=300,
    )  # fmt: skip
    return json.loads(r.stdout)


def test_real_bga_game_loads_with_final_scores():
    """本物の BGA の対局が、全部の手がルールどおりで、BGA の最終得点（88-90）と同じ得点で開ける。"""
    got = run({"cmd": "convert", "file": str(REAL_GAME)})
    assert "error" not in got, got
    assert got["checked"] and got["rec"]["scores"] == [88, 90]
    assert len(got["rec"]["deck"]) == 71


def test_roundtrip_random_games():
    """BGA と同じ書き方にした記録は、元の棋譜に戻る（捨てたタイル・得点の照合も）。
    pos の番号の表（POS_FEATURES）に無い断片は探して当てるので、得点が同じ別の断片になることだけ許す。"""
    got = run({"cmd": "roundtrip", "seeds": list(range(1, 13)) + [48]})
    for g in got:
        assert "error" not in g, g
        assert g["same_known"] and g["checked"] and g["scores"] == g["want"]
        assert g["meeples"] >= 5
        rec = g["record"]
        assert rec["bga"] and len(rec["deck"]) == 71
        assert "name" not in rec  # 名前は棋譜に入れない


def test_unfinished_game_is_refused():
    """終局していない対局（途中までの記録）は開かない。対局中の局面をAIに聞く使い方をさせない。"""
    for cut in (4, 20, 60):
        got = run({"cmd": "roundtrip", "seeds": [5], "cut": cut})
        assert got[0].get("error", "").startswith("bga:unfinished"), got


def test_extension_copy_is_identical():
    """拡張（extension/bga/）の bga_import.js は web/ のものと同じ。"""
    a = (ROOT / "web" / "bga_import.js").read_text(encoding="utf-8")
    b = (ROOT / "extension" / "bga" / "bga_import.js").read_text(encoding="utf-8")
    assert a == b


def test_extension_runs_only_on_finished_game_pages():
    """拡張は終わった対局のリプレイのページ（/gamereview）だけで動き、対局中のページには入らない。"""
    m = json.loads((ROOT / "extension" / "bga" / "manifest.json").read_text(encoding="utf-8"))
    matches = [u for cs in m["content_scripts"] for u in cs["matches"]]
    assert matches and all("/gamereview" in u for u in matches)
    assert not m.get("permissions") and not m.get("host_permissions")


def test_wrong_final_score_is_refused(tmp_path):
    """BGA の最終得点とこちらの数え直しが合わない記録（拡張・草原の古いルールなど）は開かない。"""
    d = json.loads(REAL_GAME.read_text(encoding="utf-8"))
    d["final"]["p0"] += 1
    f = tmp_path / "g.json"
    f.write_text(json.dumps(d), encoding="utf-8")
    got = run({"cmd": "convert", "file": str(f)})
    assert got.get("error", "").startswith("bga:score"), got
