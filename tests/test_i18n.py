"""公開ページのほかの言語の版（docs/en/・docs/de/ …）の点検。

- 日本語ページと各言語のページが1対1でそろい、互いに hreflang で指し合っている（Google の決まり）
- ほかの言語のページに日本語の文が残っていない（言語メニューなど lang の付いた要素とコメントは除く）
- ほかの言語のページのスクリプトが文法エラーにならない（訳文の引用符でスクリプトが壊れるのを防ぐ。node が要る）
- 英語以外の対訳表が、元の文（英語の対訳表の鍵＋web/i18n/gen）とそろい、訳文の HTML・{0}・{{x}} が元と同じ
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from i18n import (
    EXTRA,
    I18N,
    LANG_INFO,
    LANGS,
    LOGICAL,
    MOVED,
    RTL,
    check_lang,
    ldir,
    leftover,
    out_path,
    page_url,
)

DOCS = ROOT / "docs"
# ページは論理名（"rules.html"）で数え、置き場所は out_path（"learn/rules.html"）で引く
JA_PAGES = sorted(LOGICAL)
EN_PAGES = JA_PAGES
OTHER = [lg for lg in LANGS if lg != "ja"]
LANG_PAGES = [(lg, p) for lg in OTHER for p in JA_PAGES]


def _html_files(root: Path) -> list[str]:
    # share/: Xのカード用の転送ページ（tests/test_share_cards.py）
    # deep/: シャラクソンヌの部品と計測ページ（どこからもリンクしない道具。docs/PLAY_DEEP.md「計測ページ」）
    # exam/: カルカソンヌ模試。日本語だけで出す（scripts/exam.py、tests/test_exam.py）
    # diag/: 対戦ページの動作点検（scripts/ios_sim/selftest.html の写し。実機・iPhone シミュレーターで開く点検用で、サイトのページではない）
    skip = {
        "human_games",
        "results",
        "share",
        "exam",
        "diag",
        "deep",
        *(ldir(lg).rstrip("/") for lg in OTHER),
    }
    return sorted(
        str(p.relative_to(root))
        for p in root.rglob("*.html")
        if p.relative_to(root).parts[0] not in skip
    )


@pytest.mark.parametrize("lang", OTHER)
def test_every_page_has_each_language(lang):
    ja = set(_html_files(DOCS)) - set(MOVED)  # 古い URL の転送ページは日本語と英語だけ
    got = set(_html_files(DOCS / ldir(lang))) - set(MOVED)
    assert ja == got


def test_language_folders_are_known():
    """docs/ の言語のフォルダ（対戦ページのあるフォルダ）は、公開している言語だけ（消し忘れ・足し忘れを防ぐ）。"""
    dirs = {p.parent.name for p in DOCS.glob("*/play.html")}
    assert dirs == {ldir(lg).rstrip("/") for lg in OTHER}


def test_every_html_file_is_a_page_or_redirect():
    """docs/ の HTML は、LOGICAL のページか、古い置き場所の転送ページのどちらか（入れ忘れを防ぐ）。"""
    import posixpath

    from page_split import SPLIT, child_path

    known = {out_path(p) for p in LOGICAL} | set(MOVED)
    kid_dirs = {posixpath.dirname(child_path(p, "x")) for p in SPLIT}  # 長いページを分けた子ページ
    files = {f for f in _html_files(DOCS) if posixpath.dirname(f) not in kid_dirs}
    assert files == known


@pytest.mark.parametrize("page", MOVED)
def test_old_urls_redirect(page):
    for d in (DOCS, DOCS / "en"):
        html = (d / page).read_text(encoding="utf-8")
        target = out_path(page)
        assert f'content="0; url={target}"' in html, (d, page)
        assert (d / target).exists(), (d, target)


@pytest.mark.parametrize("page", JA_PAGES)
def test_hreflang_reciprocal(page):
    for lang in LANGS:
        path = DOCS / ldir(lang) / out_path(page)
        html = path.read_text(encoding="utf-8")
        want = f'<html lang="{lang}" dir="rtl">' if lang in RTL else f'<html lang="{lang}">'
        assert want in html, path
        for lg in LANGS:
            assert f'hreflang="{lg}" href="{page_url(page, lg)}"' in html, (path, lg)
            assert f'data-lang="{lg}"' in html, f"{path}: 言語メニューに {lg} がない"
        assert f'hreflang="x-default" href="{page_url(page, "en")}"' in html, path


@pytest.mark.parametrize("page", JA_PAGES)
def test_social_card(page):
    """SNS にリンクを貼るとカードが出る（全ページ・全言語。画像は scripts/make_og_card.mjs）。"""
    for lang in LANGS:
        path = DOCS / ldir(lang) / out_path(page)
        html = path.read_text(encoding="utf-8")
        assert '<meta name="twitter:card" content="summary_large_image">' in html, path
        assert f'<meta property="og:url" content="{page_url(page, lang)}">' in html, path
        img = re.search(r'<meta property="og:image" content="([^"]+)">', html)
        assert img, path
        local = DOCS / img.group(1).split("/carcassonne-research/", 1)[1]
        assert local.exists() and local.stat().st_size < 5_000_000, (path, local)
        title = re.search(r'<meta property="og:title" content="([^"]+)">', html)
        assert title and title.group(1).strip(), path
        if lang != "ja":
            assert leftover(title.group(1), "html", lang) == [], path
        assert f'<meta property="og:locale" content="{LANG_INFO[lang][1]}">' in html, path


@pytest.mark.parametrize("lang,page", LANG_PAGES)
def test_no_japanese_left(lang, page):
    html = (DOCS / ldir(lang) / out_path(page)).read_text(encoding="utf-8")
    assert leftover(html, "html", lang) == []


@pytest.mark.parametrize("lang", OTHER)
def test_no_japanese_left_in_scripts(lang):
    for js in (DOCS / ldir(lang)).glob("*.js"):
        assert leftover(js.read_text(encoding="utf-8"), "js", lang) == [], js


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
@pytest.mark.parametrize("lang,page", LANG_PAGES)
def test_scripts_parse(lang, page, tmp_path):
    html = (DOCS / ldir(lang) / out_path(page)).read_text(encoding="utf-8")
    scripts = re.findall(
        r"<script\b([^>]*)>(.*?)</script\b[^>]*>", html, flags=re.DOTALL | re.IGNORECASE
    )
    for i, (attrs, src) in enumerate(scripts):
        if "application/json" in attrs:  # データの埋め込みはスクリプトではない
            continue
        f = tmp_path / f"s{i}.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], check=False, capture_output=True, text=True)
        assert r.returncode == 0, f"{ldir(lang)}{page} のスクリプト{i}: {r.stderr[:400]}"


@pytest.mark.parametrize("lang", EXTRA)
def test_lang_tables_match_source(lang):
    """英語以外の対訳表: 鍵が元の文とそろい（足りない・古い項目が無い）、訳文の HTML や差し込み口が元と同じ。"""
    probs = check_lang(lang)
    assert not probs, "\n".join(probs[:10]) + f"\n（py scripts/i18n.py check {lang}）"


def test_lang_tables_folders():
    """web/i18n/ の言語のフォルダは、公開している言語（と作りかけ）だけ。"""
    for d in I18N.iterdir():
        assert d.name in {"en", "gen", *LANG_INFO}, d
