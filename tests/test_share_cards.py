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
    # 開いた人は「新しい対局」の画面へ（そのブラウザに残る前の対局や履歴の棋譜を出さない。2026-12-04 の不具合）
    assert 'location.replace("../play.html#new")' in html
    assert (
        re.findall(r'(?:href="|location\.replace\(")(\.\./play\.html[^"]*)"', html)
        == ["../play.html#new"] * 2
    )
    img = re.search(r'<meta property="og:image" content="([^"]+)">', html).group(1)
    local = DOCS / img.split("/carcassonne-research/", 1)[1]
    assert local.exists() and 20_000 < local.stat().st_size < 5_000_000, local
    assert local.read_bytes()[:3] == b"\xff\xd8\xff"  # JPEG


def test_cards_differ():
    """組ごとに別の絵（同じ画像の使い回しになっていない）。"""
    for sub in ("", "en"):
        blobs = {(DOCS / sub / "share" / f"{n}.jpg").read_bytes() for n in NAMES}
        assert len(blobs) == len(NAMES)


def play_result_of(d: int, seat: int) -> str:
    """対戦ページが貼るカード。同点は後手の勝ち（後手の人は競り勝ち、先手の人は惜敗）。"""
    if d == 0:
        return "win-close" if seat == 1 else "lose-close"
    return result_of(d)


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_play_page_picks_same_result():
    """web/play.html の shareResult が、カードを作る側と同じ点差の区切りで結果を選び、同点は後手の勝ちにする。"""
    src = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    consts = re.search(r"const SHARE_CLOSE = .*?;", src).group(0)
    fn = re.search(r"function shareResult\(d, humanSeat\) \{.*?\n\}", src, re.DOTALL).group(0)
    js = (
        consts
        + fn
        + "console.log(JSON.stringify([0, 1].map(s => Array.from({length: 121}, (_, i) => shareResult(i - 60, s)))));"
    )
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [[play_result_of(d, s) for d in range(-60, 61)] for s in (0, 1)]


def test_card_images_were_made_from_the_current_text():
    """絵の文言（web/share_cards.json）を変えたら、絵も作り直す（node scripts/make_share_cards.mjs）。

    絵は手で作り直すもので build_pages.py では作られないため、文言だけ直して絵が古いまま残ったことがある（#383 の綴りの修正）。
    """
    drawn = json.loads((DOCS / "share" / "cards_text.json").read_text(encoding="utf-8"))
    assert drawn == {k: SPEC[k] for k in ("results", "levels", "text")}, (
        "web/share_cards.json の文言が絵と違う。node scripts/make_share_cards.mjs で絵を作り直す"
    )
