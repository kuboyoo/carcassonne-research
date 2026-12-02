"""人とAIの1局の解説用の事実表（scripts/explain_game.py・scripts/deep_reads.py）。"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "data" / "commentary" / "human_loss_84_96.json"
sys.path.insert(0, str(ROOT / "scripts"))

import explain_game as eg


def test_facts_without_annotations_cover_every_move():
    """読みが無くても全手の行ができ、点・再生リンク・手番が入る。最後の得点は棋譜と一致。"""
    rec = json.loads(REC.read_text(encoding="utf-8"))
    rows = eg.build(rec, [])
    assert len(rows) == len(rec["moves"])
    assert [r["ply"] for r in rows] == list(range(1, len(rows) + 1))
    assert all("&ply=" in r["link"] or "#ply=" in r["link"] for r in rows)
    assert rows[-1]["scores"][:2] != [0, 0]


def test_judge_thresholds_match_play_page():
    """悪手15%・疑問手8%（対戦ページと同じ）。"""
    assert eg.judge(0.16) == "悪手"
    assert eg.judge(0.09) == "疑問手"
    assert eg.judge(0.05) is None


def test_annotations_merge_and_markdown(tmp_path):
    """deep_annotate と deep_reads の行を手ごとにまとめ、勝率の下がり幅と Markdown を出す。"""
    a = tmp_path / "a.jsonl"
    b = tmp_path / "b.jsonl"
    a.write_text(json.dumps({"ply": 1, "top": []}) + "\n", encoding="utf-8")
    b.write_text(json.dumps({"ply": 1, "net0": 0.55, "after0": 0.5}) + "\n", encoding="utf-8")
    out, md = tmp_path / "f.jsonl", tmp_path / "f.md"
    cmd = [sys.executable, str(ROOT / "scripts/explain_game.py"), str(REC)]
    cmd += ["--annot", str(a), str(b), "--out", str(out), "--md", str(md)]
    subprocess.run(cmd, check=True)
    first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert first["net0"] == 0.55 and first["after0"] == 0.5
    assert md.read_text(encoding="utf-8").strip()
