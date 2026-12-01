"""対戦ページの「Xでシェア」のカード（結果×AIの強さで画像が違う。scripts/build_share_pages.py）。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SPEC = json.loads((ROOT / "web" / "share_cards.json").read_text(encoding="utf-8"))
NAMES = [f"{r['id']}-{lv['id']}" for r in SPEC["results"] for lv in SPEC["levels"]]


def result_of(d: int) -> str:
    if d == 0:
        return "draw"
    side = "win" if d > 0 else "lose"
    return (
        f"{side}-close"
        if abs(d) <= SPEC["close"]
        else f"{side}-big"
        if abs(d) >= SPEC["big"]
        else side
    )


def test_every_result_has_a_card():
    assert {result_of(d) for d in range(-60, 61)} == {r["id"] for r in SPEC["results"]}


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("name", NAMES)
def test_card_page(lang, name):
    d = DOCS / ("" if lang == "ja" else "en") / "share"
    html = (d / f"{name}.html").read_text(encoding="utf-8")
    assert '<meta name="twitter:card" content="summary_large_image">' in html
    assert 'http-equiv="refresh"' not in html  # カードを作る側が転送先を追わないように
    assert '<meta name="robots" content="noindex">' in html
    img = re.search(r'<meta property="og:image" content="([^"]+)">', html).group(1)
    local = DOCS / img.split("/carcassonne-research/", 1)[1]
    assert local.exists() and 20_000 < local.stat().st_size < 5_000_000, local
    assert local.read_bytes()[:3] == b"\xff\xd8\xff"  # JPEG


def test_cards_differ():
    """組ごとに別の絵（同じ画像の使い回しになっていない）。"""
    for sub in ("", "en"):
        blobs = {(DOCS / sub / "share" / f"{n}.jpg").read_bytes() for n in NAMES}
        assert len(blobs) == len(NAMES)


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_play_page_picks_same_result():
    """web/play.html の shareResult が、カードを作る側と同じ点差の区切りで結果を選ぶ。"""
    src = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    consts = re.search(r"const SHARE_CLOSE = .*?;", src).group(0)
    fn = re.search(r"function shareResult\(d\) \{.*?\n\}", src, re.DOTALL).group(0)
    js = (
        consts
        + fn
        + "console.log(JSON.stringify(Array.from({length: 121}, (_, i) => shareResult(i - 60))));"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [result_of(d) for d in range(-60, 61)]
