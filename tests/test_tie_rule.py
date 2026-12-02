"""同点は引き分けだが、大会ルールと同じく後手（席1）の勝ちとする（対戦ページ・みんなの対局・棋譜の集計で同じ）。"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from carcassonne.human_games import human_won

ROOT = Path(__file__).resolve().parents[1]
CASES = [([10, 5], 0), ([5, 10], 1), ([7, 7], 1), ([0, 0], 1)]


@pytest.mark.parametrize(("scores", "winner"), CASES)
def test_human_won(scores, winner):
    assert human_won(scores, winner)
    assert not human_won(scores, 1 - winner)


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_play_page_winner_seat():
    src = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    fn = re.search(r"function winnerSeat\(sc\) \{.*?\}", src).group(0)
    js = fn + f"console.log(JSON.stringify({[c[0] for c in CASES]}.map(winnerSeat)));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert out.strip() == str([c[1] for c in CASES]).replace(" ", "")


def test_games_page_uses_same_rule():
    src = (ROOT / "web" / "games_template.html").read_text(encoding="utf-8")
    assert "diff(r) === 0 && r[1] === 1" in src
