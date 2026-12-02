"""解説動画用のシャラクソンヌ同士の対局（data/showcase/）と、1手ずつ調べるスクリプト（scripts/deep_annotate.py）。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from carcassonne import human_games as hg

ROOT = Path(__file__).resolve().parents[1]
RECS = sorted((ROOT / "data" / "showcase").glob("*.json"))
node = pytest.mark.skipif(shutil.which("node") is None, reason="node が必要")


def test_showcase_records_are_valid_ai_vs_ai_games():
    """どの局もルールどおり最後まで再生でき、AI同士の印（ai_vs_ai）が付いている。"""
    assert RECS
    for p in RECS:
        rec = json.loads(p.read_text(encoding="utf-8"))
        assert rec["ai_vs_ai"] is True and rec["human_seat"] == 0
        assert hg.normalize(rec)["scores"] == rec["scores"]


@node
def test_browser_replay_marks_ai_vs_ai():
    """再生ページの ReplayGame が ai_vs_ai を ava で返す（ページは人・AIでなく先手・後手と呼ぶ）。普通の棋譜は false。"""
    from tests.test_play_js import run_js

    rec = json.loads(RECS[0].read_text(encoding="utf-8"))
    plain = {k: v for k, v in rec.items() if k != "ai_vs_ai"}
    got = run_js({"cmd": "replay", "records": [rec, plain], "ply": 5})
    assert [r["mid"]["replay"]["ava"] for r in got["out"]] == [True, False]
    assert got["out"][0]["end"]["scores"] == rec["scores"]


@node
def test_annotate_writes_one_row_per_move(tmp_path):
    """deep_annotate.py が1手1行で、先手の勝率・候補手・実際の手の順位・得点の推移を書く（網なしの fake で）。"""
    out = tmp_path / "a.jsonl"
    subprocess.run(
        [sys.executable, "scripts/deep_annotate.py", str(RECS[0]), "--out", str(out)]
        + ["--fake", "--sims", "8"],
        check=True,
        cwd=ROOT,
        capture_output=True,
    )
    rec = json.loads(RECS[0].read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [r["ply"] for r in rows] == list(range(1, len(rec["moves"]) + 1))
    assert rows[-1]["scores"] == rec["scores"]
    for r, m in zip(rows, rec["moves"], strict=True):
        assert r["move"] == [m[0], m[1], m[2], None if m[3] < 0 else m[3]]
        assert 0 <= r["win0"] <= 1 and r["top"] and (r["rank"] is None or r["rank"] >= 1)
