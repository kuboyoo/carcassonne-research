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

# 本物の BGA の記録で確かめた読み方（bga_import.js の CONVENTIONS の先頭）
REAL = {"ysign": -1, "dir": 1, "swap": False, "grid": "read1", "turn": False}


def run(args: dict):
    r = subprocess.run(
        [NODE, str(ROOT / "tests" / "bga_import_harness.js"), json.dumps(args)],
        capture_output=True, text=True, check=True, timeout=300,
    )  # fmt: skip
    return json.loads(r.stdout)


def test_roundtrip_real_convention():
    """本物と同じ読み方で書いた記録は、元の棋譜にそのまま戻る（捨てたタイル・ミープル・得点の照合も）。"""
    got = run({"cmd": "roundtrip", "seeds": list(range(1, 13)) + [48], "conv": REAL})
    for g in got:
        assert "error" not in g, g
        assert g["same"] and g["checked"] and g["scores"] == g["want"]
        assert g["meeples"] >= 5
        rec = g["record"]
        assert rec["bga"] and len(rec["deck"]) == 71
        assert "name" not in rec  # 名前は棋譜に入れない


def test_other_conventions_still_load():
    """向き・y 軸・点の番号の振り方が違っても、ルールどおりで得点の合う読み方を見つけて開ける。"""
    for conv in (
        {"ysign": 1, "dir": -1, "swap": True, "grid": "numpad", "turn": True, "base11": 2},
        {"ysign": -1, "dir": 1, "swap": False, "grid": "read0", "turn": True, "base11": 1},
    ):
        got = run({"cmd": "roundtrip", "seeds": [1, 2, 3, 48], "conv": conv})
        for g in got:
            assert "error" not in g, (conv, g)
            assert g["scores"] == g["want"]


def test_unfinished_game_is_refused():
    """終局していない対局（途中までの記録）は開かない。対局中の局面をAIに聞く使い方をさせない。"""
    for cut in (4, 20, 60):
        got = run({"cmd": "roundtrip", "seeds": [5], "conv": REAL, "cut": cut})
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
