"""長いページを「一覧カード＋1話題の子ページ」に分けた結果（scripts/page_split.py）を、公開中の docs/ で確かめる。

- 一覧ページのカードと子ページが1対1で、カードのリンク先が全部ある
- 子ページは「要点」が先頭にあり、前後・一覧へのリンクと言語メニューが切れていない
- 古いURLの「ページ#節」を子ページへ送る対応表がある
"""

import posixpath
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from i18n import LANGS, ldir, out_path
from page_split import SPLIT, child_path

DOCS = ROOT / "docs"
CASES = [(page, lg) for page in SPLIT for lg in LANGS]


def _resolve(base: Path, href: str) -> Path:
    href = href.split("#")[0].split("?")[0]
    p = (base.parent / href).resolve()
    return p / "index.html" if href.endswith("/") or p.is_dir() else p


@pytest.mark.parametrize("page,lang", CASES, ids=lambda x: str(x))
def test_hub_cards_match_children(page, lang):
    hub_path = DOCS / ldir(lang) / out_path(page)
    hub = hub_path.read_text(encoding="utf-8")
    cards = re.findall(r'<a class="ucard" href="([^"]+)"', hub)
    assert cards, f"{hub_path} にカードがありません"
    kids_dir = DOCS / ldir(lang) / posixpath.dirname(child_path(page, "x"))
    kids = sorted(p.name for p in kids_dir.glob("*.html"))
    assert sorted(posixpath.basename(c) for c in cards) == kids
    for c in cards:
        assert _resolve(hub_path, c).exists(), c
    # 古いURLの #節 → 子ページ
    m = re.search(r"<script>\(function\(\)\{var m=(\{.*?\}),h=location.hash", hub)
    assert m and all(
        posixpath.basename(v) in kids for v in re.findall(r'"([^"]+\.html)"', m.group(1))
    )


@pytest.mark.parametrize("page,lang", CASES, ids=lambda x: str(x))
def test_children_are_short_and_linked(page, lang):
    kids_dir = DOCS / ldir(lang) / posixpath.dirname(child_path(page, "x"))
    for path in sorted(kids_dir.glob("*.html")):
        html = path.read_text(encoding="utf-8")
        assert 'class="ugist"' in html, f"{path}: 要点の箱がありません"
        # 要点は本文のいちばん上（見出しのすぐ後）
        h1 = html.index('<h1 class="uh1">')
        assert (
            html.index('class="ugist"') < html.find("<details", h1) or "<details" not in html[h1:]
        )
        assert '<a class="up" href=' in html
        for href in re.findall(r'<a [^>]*href="([^"#:]+\.html)(?:#[^"]*)?"', html):
            assert _resolve(path, href).exists(), f"{path}: {href} が切れています"
        # 言語メニューは、ほかの言語の同じ子ページへ
        langs = re.findall(r'<a href="([^"]+)" hreflang="[^"]+"', html)
        assert len(langs) == len(LANGS)
        for href in langs:
            assert _resolve(path, href).name == path.name and _resolve(path, href).exists()
