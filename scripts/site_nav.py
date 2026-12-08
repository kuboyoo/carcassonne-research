"""公開ページ（docs/）の共通ナビゲーション。各ページの組み立てスクリプトが差し込む。

ページは docs/ 直下に並べる（GitHub Pages で docs/ を公開する想定）。
CSS は各ページの色トークン（--paper, --ink, --muted, --line, --field）を使う。
"""

from __future__ import annotations

from i18n import T, lang_link

PAGES = [
    ("index.html", "トップ"),
    ("learn/index.html", "講座"),
    ("research/index.html", "研究"),
    ("rules.html", "ルール入門"),
    ("strategy.html", "戦略ガイド"),
    ("ai_tips.html", "強いAIのコツ"),
    ("quiz.html", "次の一手クイズ"),
    ("stats.html", "データで見る"),
    ("games.html", "みんなの対局"),
    ("play.html", "AIと対戦"),
]
HOME = {"ja": "カルカソンヌ入門", "en": "Carcassonne Primer"}
PAGES_EN = [
    ("index.html", "Home"),
    ("learn/index.html", "Course"),
    ("research/index.html", "Research"),
    ("rules.html", "Rules"),
    ("strategy.html", "Strategy"),
    ("ai_tips.html", "Lessons from the AI"),
    ("quiz.html", "Next-Move Quiz"),
    ("stats.html", "By the Numbers"),
    ("games.html", "Community Games"),
    ("play.html", "Play the AI"),
]

NAV_CSS = """
nav.site { display: flex; flex-wrap: wrap; gap: 4px 6px; align-items: center; padding: 10px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
nav.site .home { font-weight: 700; margin-inline-end: 6px; color: var(--ink); text-decoration: none; }
nav.site .groups { display: contents; }
nav.site a.p { color: var(--muted); text-decoration: none; padding: 3px 10px; border-radius: 999px; }
nav.site a.p:hover, nav.site a.p:focus-visible { color: var(--ink); background: var(--paper); outline: none; }
nav.site a.p[aria-current] { color: var(--ink); font-weight: 700; box-shadow: inset 0 -2px 0 var(--field); border-radius: 0; }
nav.site a.play { margin-inline-start: auto; color: var(--paper); background: var(--field); font-weight: 700; text-decoration: none; padding: 3px 14px; border-radius: 999px; }
nav.site a.play:hover, nav.site a.play:focus-visible { outline: 2px solid var(--field); outline-offset: 2px; }
nav.site a.play[aria-current] { outline: 2px solid var(--ink); outline-offset: 2px; }
nav.site a.lang { border: 1px solid var(--line); border-radius: 999px; }
nav.site .sub { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 4px 6px; padding-top: 6px; margin-top: 4px; border-top: 1px dashed var(--line); font-size: 13.5px; }
nav.site .sub a { color: var(--muted); text-decoration: none; padding: 3px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); }
nav.site .sub a:hover, nav.site .sub a:focus-visible { color: var(--ink); border-color: var(--field); outline: none; }
nav.site .sub a[aria-current="page"] { color: var(--paper); background: var(--field); border-color: var(--field); }
@media (pointer: coarse) { nav.site a { min-height: 44px; display: inline-flex; align-items: center; } }
@media (max-width: 480px) { nav.site { gap: 4px; } nav.site .home { margin-inline-end: 2px; } nav.site a.p { padding-inline: 6px; } nav.site a.play { padding-inline: 10px; } nav.site a.lang { padding-inline: 8px; font-size: 12.5px; } nav.site .sub { gap: 4px; } nav.site .sub a { padding-inline: 9px; } }
/* 共通: 見出しを語の切れ目で折り返す・開閉の見出しを押しやすく */
h1, h2, h3 { word-break: auto-phrase; overflow-wrap: anywhere; hyphens: auto; }
code { overflow-wrap: anywhere; }
summary { padding-block: 6px; }
/* 共通: ページ下の支援リンク（Ko-fi）。目立ちすぎないよう枠線だけのボタンにする */
.support { margin-top: 40px; padding-top: 14px; border-top: 1px solid var(--line); font-size: 13.5px; color: var(--muted); display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
.support a.kofi { display: inline-flex; align-items: center; gap: 6px; min-height: 44px; padding: 0 16px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); color: var(--ink); text-decoration: none; font-weight: 600; }
.support a.kofi:hover, .support a.kofi:focus-visible { border-color: var(--field); }
.support .links { margin-inline-start: auto; display: flex; flex-wrap: wrap; gap: 0 14px; }
.support .links a { color: var(--muted); display: inline-flex; align-items: center; min-height: 44px; }
"""

# 作者の Ko-fi ページ（2026-11-03 satou さん設定）。外部スクリプト・外部画像は読み込まない
KOFI_URL = "https://ko-fi.com/satouaaaaa"

# ご意見・不具合のお知らせ（2026-12-02）。satou さんのゲーム全部で使う共通の Google フォーム
# 「ゲームの感想・不具合のお知らせ」。名前・メールは聞かない。「ゲーム」と「付属情報」の欄は事前入力する。
FEEDBACK_FORM = "https://docs.google.com/forms/d/e/1FAIpQLSftS0o3joZDdMLIBL_czoEonBo2tu9_ilndrUc89b2Waktmvw/viewform"
FEEDBACK_GAME = ("entry.443796210", "カルカソンヌ")  # 欄「ゲーム」
FEEDBACK_INFO = "entry.1094269478"
# 欄「種類」（選択肢の文はフォームと一字一句同じにする）と「内容」（必須）。ページの中から送る窓（web/play.html bugReport）で使う。
# 2026-12-07 フォームの FB_PUBLIC_LOAD_DATA_ で確かめた。フォームの欄を変えたらここも直す
FEEDBACK_KIND = "entry.241861188"
FEEDBACK_KINDS = {
    "bug": "不具合（動かない・表示がおかしい）",
    "opinion": "感想",
    "request": "要望",
}
FEEDBACK_TEXT = "entry.1894161961"
FEEDBACK_LABEL = "ご意見・不具合を送る（名前・メール不要）"  # web/play.html も同じ文  # 欄「付属情報（自動で入ります。消してもかまいません）」


def feedback_url(info: str = "") -> str:
    """共通フォームへのリンク（ゲーム名と付属情報を入れておく）。"""
    from urllib.parse import quote

    url = f"{FEEDBACK_FORM}?usp=pp_url&{FEEDBACK_GAME[0]}={quote(FEEDBACK_GAME[1])}"
    return url + (f"&{FEEDBACK_INFO}={quote(info)}" if info else "")


def feedback_post(build: str) -> dict:
    """ページの中から共通フォームへ送るための設定（web/play.html の bugReport が使う）。

    日本語の値はパーセント符号化して渡す（訳すページに日本語の文として残さないため）。"""
    from urllib.parse import quote

    return {
        "post": FEEDBACK_FORM.removesuffix("/viewform") + "/formResponse",
        "open": f"{FEEDBACK_FORM}?usp=pp_url",
        "fields": f"{FEEDBACK_GAME[0]}={quote(FEEDBACK_GAME[1])}",
        "kind": FEEDBACK_KIND,
        "kinds": {k: quote(v) for k, v in FEEDBACK_KINDS.items()},
        "text": FEEDBACK_TEXT,
        "info": FEEDBACK_INFO,
        "build": build,
    }


# 上のナビ（2026-11-24 整理）: サイトを「講座」「研究」「対戦」の3部にし、上のナビは
# 講座・研究と、目立つ「AIと対戦」ボタンだけにする。講座・研究のページでは2段目に、その部のページの切り替えを出す。
# 参考: NN/g「Hamburger Menus and Hidden Navigation」（スマホでは大事な4〜5項目だけ見せる）
#   https://www.nngroup.com/articles/hamburger-menus/ 、階層は1〜2段まで（NN/g IA Study Guide）
GROUPS = [
    ("learn/index.html", ["rules.html", "strategy.html", "ai_tips.html", "quiz.html"]),
    ("research/index.html", ["stats.html", "games.html"]),
]
# 2段目の短い名前（講座は章の番号つき）
SUB = {
    "ja": {"learn/index.html": "目次", "rules.html": "1 ルール", "strategy.html": "2 戦略",
           "ai_tips.html": "3 AIのコツ", "quiz.html": "4 クイズ",
           "research/index.html": "目次", "stats.html": "データで見る", "games.html": "みんなの対局"},
    "en": {"learn/index.html": "Contents", "rules.html": "1 Rules", "strategy.html": "2 Strategy",
           "ai_tips.html": "3 AI lessons", "quiz.html": "4 Quiz",
           "research/index.html": "Contents", "stats.html": "By the Numbers", "games.html": "Community Games"},
}  # fmt: skip
PLAY = "play.html"
_CUR = ' aria-current="page"'


def _tx(lang: str, ja: str, en: str) -> str:
    """日本語・英語はそのまま、ほかの言語は対訳表 web/i18n/<言語>/site.json（鍵は日本語）。"""
    if lang == "ja":
        return ja
    if lang == "en":
        return en
    return T(lang, "site")(ja)


def _home(lang: str) -> str:
    return _tx(lang, HOME["ja"], HOME["en"])


def _sub(lang: str, page: str) -> str:
    return _tx(lang, SUB["ja"][page], SUB["en"][page])


def group_of(page: str) -> str | None:
    for hub, pages in GROUPS:
        if page == hub or page in pages:
            return hub
    return None


def nav_html(current: str, lang: str = "ja") -> str:
    """current はそのページの論理名（例 "rules.html"）。lang は "ja" か "en"。
    リンクは論理名で書く（i18n.relocate が置き場所に合わせて直す）。最後に、もう一方の言語へのリンク。"""
    aria = _tx(lang, "サイト内のページ", "Site pages")
    sub_aria = _tx(lang, "この部のページ", "Pages in this section")
    cur_group = group_of(current)
    links = []
    for hub, _ in GROUPS:
        cur = ' aria-current="true"' if hub == cur_group else ""
        links.append(f'<a class="p" href="{hub}"{cur}>{_title(hub, lang)}</a>')
    cur = _CUR if current == PLAY else ""
    play = f'<a class="play" href="{PLAY}"{cur}>{_title(PLAY, lang)}</a>'
    sub = ""
    if cur_group:
        tabs = "".join(
            f'<a href="{pg}"{_CUR if pg == current else ""}>{_sub(lang, pg)}</a>'
            for pg in [cur_group, *dict(GROUPS)[cur_group]]
        )
        sub = f'<div class="sub" role="group" aria-label="{sub_aria}">{tabs}</div>'
    return (
        f'<nav class="site" aria-label="{aria}">'
        f'<a class="home" href="index.html">{_home(lang)}</a>'
        + "".join(links)
        + play
        + lang_link(current, lang, "p lang")
        + sub
        + "</nav>"
    )


def support_html(lang: str = "ja") -> str:
    """ページ下に置く支援リンク。全ページで同じものを使う（web/play.html は手で合わせる）。"""
    text = _tx(
        lang,
        "このサイトが役に立ったら、作者を応援できます。",
        "If this site helped you, you can support the author.",
    )
    label = _tx(lang, "Ko-fiで応援する", "Support on Ko-fi")
    terms = _tx(lang, "利用規約・データの扱い", "Terms & data policy")
    # フォームは日本語だけなので、ほかの言語の訳ではそのことも書く（対訳表の値）
    fb = _tx(
        lang,
        FEEDBACK_LABEL,
        "Send feedback or report a bug (no name or email needed;"
        " the form is in Japanese, but any language is fine)",
    )
    return (
        f'<div class="support">{text}'
        f'<a class="kofi" href="{KOFI_URL}" target="_blank" rel="noopener">'
        f'<span aria-hidden="true">☕</span>{label}</a>'
        f'<span class="links"><a class="fb" href="{feedback_url(f"site {lang}").replace("&", "&amp;")}"'
        f' target="_blank" rel="noopener">{fb}</a>'
        f'<a class="terms" href="terms.html">{terms}</a></span></div>'
    )


# ---------- 長いページを「ペライチ」にしない工夫（2026-11-24） ----------
# i18n.write_pair が全ページに自動でかける（新しいページを足しても入れ忘れない）。
# 1. 目次: 見出し（<section id=…><h2>）が4つ以上あるページに、ページ上部の目次を作る（手書きの目次があればそれを使う）。
# 2. 「目次へ」ボタン: 目次のあるページで、1画面以上スクロールしたら右下に出す。
# 3. 「次に読む」: ページの下に、学ぶ順の前後のページへのリンクを置く。
# 参考: NN/g「Back-to-Top Button Design Guidelines」（4画面を超える長いページに、スクロール後に右下へ出す）
#   https://www.nngroup.com/articles/back-to-top/ と「In-Page Links」 https://www.nngroup.com/articles/in-page-links/

import html as _html
import re as _re

TOC_MIN = 4  # 目次を作る見出しの数
NO_ENHANCE = {"play.html", "index.html"}  # 対戦ページは画面そのものが道具なので入れない

# 学ぶ順（前後のリンク）。ほかのページはおすすめの次のページだけ出す
PATH = ["rules.html", "strategy.html", "ai_tips.html", "quiz.html", "play.html"]
NEXT_EXTRA = {
    "stats.html": "games.html",
    "games.html": "play.html",
    "terms.html": "games.html",
    "learn/index.html": "rules.html",
    "research/index.html": "stats.html",
}
BLURB = {
    "ja": {
        "rules.html": "手番の流れと点の数え方を、図で順に覚える。",
        "strategy.html": "何を考えて置くか。序盤・中盤・終盤の方針とよくある失敗。",
        "ai_tips.html": "強いAIの打ち方を数字で確かめたコツ。",
        "quiz.html": "この局面ならどこに置く？AIの答えつきの練習問題。",
        "play.html": "ブラウザでそのまま強いAIと対戦する。",
        "stats.html": "先手有利・得点源・逆転など、AIどうしの対局の集計。",
        "games.html": "人とAIの対局を再生して、悪手の傾向を見る。",
    },
    "en": {
        "rules.html": "Learn turn flow and scoring step by step, with diagrams.",
        "strategy.html": "What to think about: plans for each phase and common mistakes.",
        "ai_tips.html": "How the strong AI plays, checked with numbers.",
        "quiz.html": "Where would you place it? Practice positions with the AI's answer.",
        "play.html": "Play the strong AI right in your browser.",
        "stats.html": "First-player edge, scoring sources and comebacks, from AI games.",
        "games.html": "Replay human-vs-AI games and see common mistakes.",
    },
}
WORDS = {
    "ja": {"toc": "このページの目次", "top": "目次へ", "next": "次へ", "prev": "前へ",
           "nav": "前後のページ"},
    "en": {"toc": "On this page", "top": "Contents", "next": "Next", "prev": "Previous",
           "nav": "Previous and next pages"},
}  # fmt: skip

ENHANCE_CSS = """<style id="page-aids">
nav.pagetoc { margin: 18px 0 8px; padding: 12px 0; border-block: 1px solid var(--line); }
nav.pagetoc .h { font-size: 12.5px; font-weight: 700; letter-spacing: .08em; color: var(--muted); margin: 0 0 8px; }
nav.pagetoc ol { display: flex; flex-wrap: wrap; gap: 6px 8px; margin: 0; padding: 0; list-style: none; font-size: 14px; }
nav.pagetoc a { display: inline-flex; align-items: center; min-height: 32px; padding: 2px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); color: var(--ink); text-decoration: none; }
nav.pagetoc a:hover, nav.pagetoc a:focus-visible { border-color: var(--field); outline: none; }
@media (pointer: coarse) { nav.pagetoc a { min-height: 44px; } }
section[id], [id="page-toc"] { scroll-margin-top: 12px; }
a.totop { position: fixed; inset-inline-end: max(16px, env(safe-area-inset-right)); bottom: max(16px, env(safe-area-inset-bottom)); z-index: 50; display: inline-flex; align-items: center; gap: 4px; min-height: 44px; padding: 0 16px; border: 1px solid var(--line); border-radius: 999px; background: var(--paper); color: var(--ink); font-size: 14px; font-weight: 600; text-decoration: none; box-shadow: 0 2px 10px rgba(0,0,0,.15); opacity: 0; visibility: hidden; transform: translateY(8px); transition: opacity .2s, transform .2s, visibility .2s; }
a.totop.on { opacity: 1; visibility: visible; transform: none; }
a.totop:hover, a.totop:focus-visible { border-color: var(--field); outline: none; }
@media print { a.totop { display: none; } }
@media (prefers-reduced-motion: reduce) { a.totop { transition: none; } html { scroll-behavior: auto; } }
nav.nextread { margin-top: 40px; display: grid; gap: 10px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
nav.nextread a { display: block; padding: 14px 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--paper); color: var(--ink); text-decoration: none; }
nav.nextread a:hover, nav.nextread a:focus-visible { border-color: var(--field); outline: none; }
nav.nextread .k { display: block; font-size: 12.5px; font-weight: 700; letter-spacing: .06em; color: var(--muted); }
nav.nextread .t { display: block; font-size: 17px; font-weight: 700; margin: 2px 0 4px; }
nav.nextread .d { display: block; font-size: 14px; color: var(--muted); }
nav.nextread a.next { border-color: var(--field); }
</style>"""

# 目次のあるページだけ: 1画面以上下がったら「目次へ」を出す（JS が無くてもリンクとして動く）
TOTOP_JS = (
    "<script>(function(){var b=document.querySelector('a.totop');if(!b)return;"
    "function f(){b.classList.toggle('on',window.scrollY>window.innerHeight)}"
    "addEventListener('scroll',f,{passive:true});f()})()</script>"
)

_SECTION_H2 = _re.compile(
    r'<section\b[^>]*\bid="([^"]+)"[^>]*>\s*<h2\b[^>]*>(.*?)</h2>', _re.DOTALL
)


def _plain(fragment: str) -> str:
    """見出しの HTML から文字だけにする（番号の <span class="no">1</span> は「1. 」にする）。"""
    fragment = _re.sub(r'<span class="no">\s*(\d+)\s*</span>', r"\1. ", fragment)
    text = _html.unescape(_re.sub(r"<[^>]+>", "", fragment))
    return _html.escape(" ".join(text.split()), quote=False)


def page_sections(html: str) -> list[tuple[str, str]]:
    """(id, 見出しの文字) の一覧。"""
    return [(sid, _plain(h)) for sid, h in _SECTION_H2.findall(html)]


def _title(page: str, lang: str) -> str:
    return _tx(lang, dict(PAGES)[page], dict(PAGES_EN)[page])


def _words(lang: str) -> dict[str, str]:
    return {k: _tx(lang, v, WORDS["en"][k]) for k, v in WORDS["ja"].items()}


def _blurb(lang: str, page: str) -> str:
    return _tx(lang, BLURB["ja"][page], BLURB["en"][page])


def _card(page: str, lang: str, key: str, cls: str) -> str:
    w = _words(lang)
    return (
        f'<a class="{cls}" href="{page}"><span class="k">{w[key]}</span>'
        f'<span class="t">{_title(page, lang)}</span><span class="d">{_blurb(lang, page)}</span></a>'
    )


def next_read_html(page: str, lang: str) -> str:
    """ページ下の「次に読む」。学ぶ順の前後（次を目立たせる）。"""
    cards = []
    if page in PATH:
        i = PATH.index(page)
        if i > 0:
            cards.append(_card(PATH[i - 1], lang, "prev", "prev"))
        if i + 1 < len(PATH):
            cards.append(_card(PATH[i + 1], lang, "next", "next"))
    elif page in NEXT_EXTRA:
        cards.append(_card(NEXT_EXTRA[page], lang, "next", "next"))
    if not cards:
        return ""
    aria = _words(lang)["nav"]
    return f'<nav class="nextread" aria-label="{aria}">' + "".join(cards) + "</nav>"


def enhance(html: str, page: str, lang: str) -> str:
    """長いページに目次・「目次へ」ボタン・「次に読む」を足す。何度かけても同じ結果になる。"""
    if page in NO_ENHANCE or 'id="page-aids"' in html:
        return html
    w = _words(lang)
    secs = page_sections(html)
    has_toc = False
    m = _re.search(r'<(nav|ul|ol)\b([^>]*)\bclass="toc"', html)
    if m:  # 手書きの目次に飛び先の id を付ける
        has_toc = True
        if "id=" not in m.group(2):
            html = html[: m.end()] + ' id="page-toc"' + html[m.end() :]
    elif len(secs) >= TOC_MIN and 'class="ucards"' not in html:  # 分けた一覧ページはカードが目次
        if html.count("</header>") != 1:
            raise SystemExit(f"{page}: 目次を入れる </header> が1つではありません")
        items = "".join(f'<li><a href="#{sid}">{t}</a></li>' for sid, t in secs)
        toc = (
            f'<nav class="pagetoc" id="page-toc" aria-labelledby="page-toc-h">'
            f'<p class="h" id="page-toc-h">{w["toc"]}</p><ol>{items}</ol></nav>'
        )
        html = html.replace("</header>", "</header>\n" + toc, 1)
        has_toc = True
    nr = next_read_html(page, lang)
    if nr:
        if '<div class="support">' not in html:
            raise SystemExit(f"{page}: 「次に読む」を入れる支援リンクが見つかりません")
        html = html.replace('<div class="support">', nr + '\n<div class="support">', 1)
    if has_toc:
        btn = f'<a class="totop" href="#page-toc"><span aria-hidden="true">↑</span>{w["top"]}</a>'
        if html.count("</body>") != 1:
            raise SystemExit(f"{page}: </body> が1つではありません")
        html = html.replace("</body>", btn + TOTOP_JS + "</body>", 1)
    if html.count("</head>") != 1:
        raise SystemExit(f"{page}: </head> が1つではありません")
    return html.replace("</head>", ENHANCE_CSS + "</head>", 1)
