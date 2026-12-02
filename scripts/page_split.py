"""長いページを「一覧ページ＋1つの話題だけの短い子ページ」に分ける（2026-12-01）。

人はページを上から順に読み、見出しの階層を飛ばして最初の節の細部まで読み込んでしまう。そこで:
1. 一覧ページ（今までのURL）には、話題ごとのカード（番号・見出し・答え1行）だけを並べる。
2. 子ページは1つの話題だけ。いちばん上に「要点」（答え1行＋学び）、データ・図・細かい説明は
   「くわしく見る」を押すと開く（全部読む人が多い短い中身は畳まない）。
3. 子ページの下に、前後の話題と一覧へ戻るリンク。古いURLの「#節」は一覧ページが子ページへ転送する。

参考: NN/g「Progressive Disclosure」https://www.nngroup.com/articles/progressive-disclosure/
（はじめは大事なものだけ見せ、細部は求められたときに見せる）、「F-Shaped Pattern」
https://www.nngroup.com/articles/f-shaped-pattern-reading-web-content/ と「Layer-Cake Pattern」
https://www.nngroup.com/articles/layer-cake-pattern-scanning/（人は見出しと段落の頭だけを拾い読みする
ので、結論を先に・見出しではっきり区切る）、「Accordions on Desktop」
https://www.nngroup.com/articles/accordions-on-desktop/（ほとんどの人が全部読む中身は畳まない）。

i18n.write_pair が、できあがった各言語のページ（訳したあと・置き場所の相対リンクに直す前）にかける。
話題の単位は、<section id=…> に <p class="gist">（答え1行）がある節、または <article class="tip" id=…>。
答え1行の無い節（「測り方について」など）は一覧ページにそのまま残す。
"""

from __future__ import annotations

import html as _html
import json
import posixpath
import re

# 分けるページ（論理名）→ 子ページを置くフォルダ名（一覧ページと同じ場所の下）と、話題の単位
SPLIT = {
    "stats.html": {"dir": "stats", "unit": "section"},
    "strategy.html": {"dir": "strategy", "unit": "section"},
    "ai_tips.html": {"dir": "ai_tips", "unit": "article"},
}

WORDS = {
    "ja": {"gist": "要点", "more": "くわしく見る", "back": "一覧に戻る", "prev": "前へ",
           "next": "次へ", "pick": "読みたい話題を選んでください", "topics": "話題の一覧"},
    "en": {"gist": "Key point", "more": "Read the details", "back": "Back to the list",
           "prev": "Previous", "next": "Next", "pick": "Pick a topic to read",
           "topics": "Topics"},
}  # fmt: skip

CSS = """<style id="page-split">
.hubhint { margin: 22px 0 8px; font-size: 14px; font-weight: 700; letter-spacing: .06em; color: var(--muted); }
ol.ucards { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 10px; grid-template-columns: minmax(0, 1fr); }
@media (min-width: 900px) { ol.ucards { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
ol.ucards > li { display: flex; }
a.ucard { flex: 1; display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 2px 12px; align-items: start; padding: 14px 14px 14px 16px; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); color: var(--ink); text-decoration: none; }
a.ucard:hover, a.ucard:focus-visible { border-color: var(--field); outline: none; box-shadow: 0 0 0 1px var(--field); }
a.ucard .n { grid-row: span 2; min-width: 26px; text-align: center; font-weight: 700; font-size: 13px; line-height: 22px; color: var(--paper); background: var(--field); border-radius: 4px; padding: 0 6px; margin-top: 3px; }
a.ucard .n.dot { background: none; color: var(--field); font-size: 18px; }
a.ucard .t { font-weight: 700; font-size: 17px; line-height: 1.5; }
a.ucard .g { grid-column: 2; font-size: 14px; line-height: 1.65; color: var(--muted); }
a.ucard .g b { color: var(--ink); font-weight: 700; }
a.ucard .ar { grid-row: span 2; grid-column: 3; grid-row-start: 1; align-self: center; color: var(--field); font-size: 22px; line-height: 1; }
.crumbs { margin: 18px 0 0; font-size: 13.5px; color: var(--muted); display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; }
.crumbs a { color: var(--muted); display: inline-flex; align-items: center; min-height: 32px; }
.crumbs .pos { margin-inline-start: auto; font-weight: 700; color: var(--field); }
h1.uh1 { font-size: clamp(24px, 5vw, 30px); line-height: 1.35; margin: 6px 0 14px; display: flex; gap: 12px; align-items: baseline; }
h1.uh1 .no, h1.uh1 .tag { font-family: var(--font-body, inherit); font-size: 13px; font-weight: 700; letter-spacing: .06em; color: var(--paper); background: var(--field); padding: 2px 8px; border-radius: 4px; flex: none; position: relative; top: -3px; }
.ugist { border-inline-start: 4px solid var(--field); background: var(--paper); border-start-end-radius: 10px; border-end-end-radius: 10px; padding: 12px 16px 14px; display: grid; gap: 8px; margin: 0 0 14px; }
.ugist > .k { font-size: 12.5px; font-weight: 700; letter-spacing: .08em; color: var(--field); }
.ugist > p.gist { font-size: 17.5px; font-weight: 700; line-height: 1.65; margin: 0; max-width: none; }
.ugist > p.lead { margin: 0; max-width: none; }
.ugist .box { border: 0; padding: 0; background: none; margin: 0; }
.ugist .box > .k { display: none; }
details.umore { border: 1px solid var(--line); border-radius: 10px; background: var(--paper); margin: 0 0 14px; }
details.umore > summary { cursor: pointer; list-style: none; min-height: 48px; display: flex; align-items: center; gap: 10px; padding: 6px 16px; font-weight: 700; color: var(--field); }
details.umore > summary::-webkit-details-marker { display: none; }
details.umore > summary::before { content: ""; width: 8px; height: 8px; border-right: 2px solid currentColor; border-bottom: 2px solid currentColor; transform: rotate(-45deg); transition: transform .15s; flex: none; }
details.umore[open] > summary::before { transform: rotate(45deg); }
/* 右から左の言語（ar・fa・ur）: 矢印の向きを左右反転 */
html[dir="rtl"] details.umore:not([open]) > summary::before { transform: rotate(135deg); }
html[dir="rtl"] .arw, html[dir="rtl"] a.ucard .ar, html[dir="rtl"] .crumbs > span[aria-hidden] { display: inline-block; transform: scaleX(-1); }
details.umore > summary:focus-visible { outline: 2px solid var(--field); outline-offset: 2px; border-radius: 10px; }
details.ufold { margin-top: 8px; }
details.ufold > summary .h2 { font-size: 18px; color: var(--ink); }
details.umore > .in { padding: 4px 16px 16px; display: grid; gap: 14px; grid-template-columns: minmax(0, 1fr); border-top: 1px dashed var(--line); padding-top: 14px; }
details.umore h3, .ubody h3 { font-size: 15.5px; color: var(--muted); padding-inline-start: 10px; border-inline-start: 3px solid var(--line); margin: 8px 0 0; }
.ubody { display: grid; gap: 14px; grid-template-columns: minmax(0, 1fr); }
nav.upager { margin-top: 28px; display: grid; gap: 10px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
nav.upager a { display: block; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); color: var(--ink); text-decoration: none; font-size: 14.5px; line-height: 1.5; min-height: 44px; }
nav.upager a .k { display: block; font-size: 12.5px; font-weight: 700; color: var(--muted); }
nav.upager a:hover, nav.upager a:focus-visible { border-color: var(--field); outline: none; }
nav.upager a.nx { grid-column: 2; text-align: right; border-color: var(--field); }
nav.upager a.up { grid-column: 1 / -1; text-align: center; font-weight: 700; }
@media (max-width: 480px) { nav.upager { grid-template-columns: minmax(0, 1fr); } nav.upager a.nx { grid-column: 1; } }
</style>"""

_UNIT = {
    "section": re.compile(r'<section\b([^>]*)\bid="([^"]+)"([^>]*)>(.*?)</section>', re.DOTALL),
    "article": re.compile(
        r'<article\b([^>]*)\bclass="tip"[^>]*\bid="([^"]+)"([^>]*)>(.*?)</article>', re.DOTALL
    ),
}
_FIGURE = re.compile(r"<(svg|table|figure|img)\b|class=\"(chartbox|gallery|board|pair|cards)\"")


def words(lang: str) -> dict[str, str]:
    from site_nav import _tx

    return {k: _tx(lang, v, WORDS["en"][k]) for k, v in WORDS["ja"].items()}


def child_path(page: str, uid: str) -> str:
    """子ページの置き場所（言語の根から）。例: research/stats/first.html"""
    from i18n import out_path

    base = posixpath.dirname(out_path(page))
    return posixpath.join(base, SPLIT[page]["dir"], uid + ".html")


def _plain(s: str) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", "", s)).split())


def _heading(body: str, tag: str) -> re.Match:
    m = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", body, re.DOTALL)
    if not m:
        raise SystemExit(f"話題に <{tag}> の見出しがありません: {body[:80]}")
    return m


def units(html: str, page: str) -> list[dict]:
    """ページの話題（子ページにするもの）を上から順に。"""
    kind = SPLIT[page]["unit"]
    out = []
    for m in _UNIT[kind].finditer(html):
        body = m.group(4)
        gist = re.search(r'<p class="gist">(.*?)</p>', body, re.DOTALL)
        if kind == "section" and not gist:
            continue  # 答え1行の無い節（測り方・このページについて）は一覧に残す
        h = _heading(body, "h2" if kind == "section" else "h3")
        no = re.search(r'<span class="no">(.*?)</span>', h.group(1))
        title_html = re.sub(r'<span class="no">.*?</span>', "", h.group(1)).strip()
        out.append(
            {
                "id": m.group(2),
                "span": (m.start(), m.end()),
                "no": no.group(1).strip() if no else "",
                "title_html": title_html,
                "title": _plain(title_html),
                "h": h,
                "gist": gist.group(1).strip() if gist else "",
                "body": body,
            }
        )
    if not out:
        raise SystemExit(f"{page}: 子ページにする話題が見つかりません")
    if kind == "article":  # 読む順の目印に通し番号をつける
        for i, u in enumerate(out, 1):
            u["no"] = u["no"] or str(i)
    return out


def _card(u: dict, href: str, lang: str) -> str:
    n = f'<span class="n">{u["no"]}</span>' if u["no"] else '<span class="n dot">●</span>'
    g = f'<span class="g">{u["gist"]}</span>' if u["gist"] else ""
    return (
        f'<li><a class="ucard" href="{href}">{n}<span class="t">{u["title_html"]}</span>'
        f'<span class="ar" aria-hidden="true">›</span>{g}</a></li>'
    )


def _child(html: str, page: str, lang: str, us: list[dict], i: int) -> str:
    from i18n import _rel, lang_link, out_path

    w = words(lang)
    u = us[i]
    me = child_path(page, u["id"])
    here = posixpath.dirname(me)
    hub_href = _rel(out_path(page), here)
    ids = {x["id"] for x in us}

    body = u["body"]
    body = body[: u["h"].start()] + body[u["h"].end() :]
    body = re.sub(r'<p class="gist">.*?</p>', "", body, count=1, flags=re.DOTALL)
    learn = re.search(r'<div class="box learn">.*?</div>', body, re.DOTALL)
    learn_html = ""
    if learn:
        learn_html = learn.group(0)
        body = body.replace(learn_html, "", 1)
    # ページ内リンク: 別の話題は兄弟の子ページへ、一覧に残った節は一覧ページへ
    body = re.sub(
        r'href="#([\w-]+)"',
        lambda m: (
            f'href="./{m.group(1)}.html"'
            if m.group(1) in ids
            else f'href="{hub_href}#{m.group(1)}"'
        ),
        body,
    )
    legend = re.search(r'<p class="legend"[^>]*>.*?</p>', html, re.DOTALL)
    if legend and 'class="board"' in body:
        fig = re.search(r"<figure\b", body)
        if fig:
            body = body[: fig.start()] + legend.group(0) + body[fig.start() :]
    body = body.strip()
    lead = ""
    if (
        not u["gist"] and not learn_html
    ):  # 答え1行が無い話題（AIのコツ）は、見出しが答え。最初の段落を説明として出す
        m = re.match(r"<p\b[^>]*>.*?</p>", body, re.DOTALL)
        if m:
            lead, body = m.group(0).replace("<p", '<p class="lead"', 1), body[m.end() :].strip()
    gist_box = ""
    if u["gist"] or learn_html or lead:
        gp = f'<p class="gist">{u["gist"]}</p>' if u["gist"] else lead
        gist_box = f'<div class="ugist"><span class="k">{w["gist"]}</span>{gp}{learn_html}</div>'
    detail = ""
    if _plain(body):
        if _FIGURE.search(body) or len(_plain(body)) > 160:
            detail = (
                f'<details class="umore"><summary>{w["more"]}</summary>'
                f'<div class="in">{body}</div></details>'
            )
        else:
            detail = f'<div class="ubody">{body}</div>'

    head_title = re.search(r"<title>(.*?)</title>", html, re.DOTALL).group(1).strip()
    page_title = _plain(head_title)
    num = f'<span class="no">{u["no"]}</span>' if u["no"] else ""
    pos = f"{i + 1} / {len(us)}"
    crumbs = (
        f'<p class="crumbs"><a href="{hub_href}">{_html.escape(page_title, quote=False)}</a>'
        f'<span aria-hidden="true">›</span><span class="pos">{pos}</span></p>'
    )
    pager = []
    if i > 0:
        p = us[i - 1]
        pager.append(
            f'<a class="pv" href="./{p["id"]}.html"><span class="k"><span class="arw" aria-hidden="true">‹</span> {w["prev"]}</span>{p["title_html"]}</a>'
        )
    if i + 1 < len(us):
        n = us[i + 1]
        pager.append(
            f'<a class="nx" href="./{n["id"]}.html"><span class="k">{w["next"]} <span class="arw" aria-hidden="true">›</span></span>{n["title_html"]}</a>'
        )
    pager.append(f'<a class="up" href="{hub_href}">≡ {w["back"]}</a>')
    main = (
        f'{crumbs}<article class="unit" id="{u["id"]}"><h1 class="uh1">{num}{u["title_html"]}</h1>'
        f'{gist_box}{detail}</article><nav class="upager" aria-label="{w["topics"]}">'
        + "".join(pager)
        + "</nav>"
    )
    # ページの骨組み（<head>・上のナビ・下の支援リンク）は一覧ページのものを使う
    start = html.index('<header class="hero">')
    sup = html.index('<div class="support">')
    out = html[:start] + main + "\n" + html[sup:]
    out = re.sub(
        r"<title>.*?</title>",
        f"<title>{_html.escape(u['title'], quote=False)} | {head_title}</title>",
        out,
        count=1,
        flags=re.DOTALL,
    )
    desc = _plain(u["gist"]) or u["title"]
    out = re.sub(
        r'<meta name="description" content="[^"]*">',
        f'<meta name="description" content="{_html.escape(desc, quote=True)}">',
        out,
        count=1,
    )
    # 言語メニューは子ページどうしをつなぐ
    old = lang_link(page, lang, "p lang")
    if old not in out:
        raise SystemExit(f"{page}: 子ページの言語メニューを置き換えられません")
    out = out.replace(old, lang_link(me, lang, "p lang"))
    out = out.replace("</head>", CSS + "</head>", 1)
    # 一覧ページで消したものの残り（「目次へ」ボタンなど）は入れない
    out = re.sub(r'<a class="totop".*?</a>', "", out, flags=re.DOTALL)
    return out


def split(html: str, page: str, lang: str) -> tuple[str, dict[str, str]]:
    """(一覧ページ, {子ページの置き場所: HTML})。page が SPLIT に無ければそのまま。"""
    if page not in SPLIT:
        return html, {}
    from i18n import _rel, out_path

    w = words(lang)
    us = units(html, page)
    hub_dir = posixpath.dirname(out_path(page))
    hrefs = {u["id"]: _rel(child_path(page, u["id"]), hub_dir) for u in us}
    children = {
        child_path(page, u["id"]): _child(html, page, lang, us, i) for i, u in enumerate(us)
    }

    hub = html
    # 手書きの目次はカードと同じ役なので外す
    hub = re.sub(r'\s*<(ul|nav|ol)\b[^>]*\bclass="toc"[^>]*>.*?</\1>', "", hub, flags=re.DOTALL)
    if SPLIT[page]["unit"] == "section":
        cards = "".join(_card(u, hrefs[u["id"]], lang) for u in us)
        block = (
            f'<nav class="uhub" aria-label="{w["topics"]}"><p class="hubhint">{w["pick"]}</p>'
            f'<ol class="ucards">{cards}</ol></nav>'
        )
        first, last = us[0]["span"][0], us[-1]["span"][1]
        between = html[first:last]
        # 子ページにしない節（話題のあいだにあるもの）は、カードの後ろに残す
        kept = (
            _UNIT["section"]
            .sub(lambda m: "" if m.group(2) in hrefs else m.group(0), between)
            .strip()
        )
        hub = hub.replace(between, block + ("\n" + kept if kept else ""), 1)

        # 一覧に残した節（測り方・このページについて）は、見出しだけ見せて畳む
        def fold(m: re.Match) -> str:
            if m.group(2) in hrefs:
                return m.group(0)
            h = _heading(m.group(4), "h2")
            rest = m.group(4)[h.end() :].strip()
            return (
                f'<section{m.group(1)}id="{m.group(2)}"{m.group(3)}><details class="umore ufold">'
                f'<summary><span class="h2">{h.group(1)}</span></summary><div class="in">{rest}</div>'
                "</details></section>"
            )

        hub = _UNIT["section"].sub(fold, hub)
    else:  # 話題は節の中の <article>。節の見出しと前置きは残し、記事をカードの並びにする
        pieces = []
        pos = 0
        groups = list(re.finditer(r"<section\b[^>]*>.*?</section>", html, re.DOTALL))
        for g in groups:
            inner = [u for u in us if g.start() <= u["span"][0] < g.end()]
            if not inner:
                continue
            sec = g.group(0)
            off = g.start()
            a, b = inner[0]["span"][0] - off, inner[-1]["span"][1] - off
            cards = "".join(_card(u, hrefs[u["id"]], lang) for u in inner)
            sec = sec[:a] + f'<ol class="ucards">{cards}</ol>' + sec[b:]
            pieces.append(html[pos : g.start()] + sec)
            pos = g.end()
        pieces.append(html[pos:])
        hub = "".join(pieces)
        hub = re.sub(r'\s*<nav class="toc".*?</nav>', "", hub, flags=re.DOTALL)
        hint = f'<p class="hubhint">{w["pick"]}</p>'
        hub = hub.replace("</header>", "</header>\n" + hint, 1)
    hub = re.sub(r'\s*<p class="legend"[^>]*>.*?</p>', "", hub, flags=re.DOTALL)
    hub = re.sub(
        r'<aside class="note">\s*<h2>(.*?)</h2>(.*?)</aside>',
        lambda m: (
            f'<aside class="note"><details class="umore ufold"><summary><span class="h2">{m.group(1)}</span>'
            f'</summary><div class="in">{m.group(2).strip()}</div></details></aside>'
        ),
        hub,
        flags=re.DOTALL,
    )
    # 一覧に残った文の中の「#話題」へのリンクは子ページへ
    hub = re.sub(
        r'href="#([\w-]+)"',
        lambda m: f'href="{hrefs[m.group(1)]}"' if m.group(1) in hrefs else m.group(0),
        hub,
    )
    # 古いURLの「ページ#節」は子ページへ（JavaScript が無ければ一覧のまま）
    js = (
        "<script>(function(){var m=" + json.dumps(hrefs) + ",h=location.hash.slice(1);"
        "if(m[h])location.replace(m[h])})()</script>"
    )
    hub = hub.replace("</head>", CSS + js + "</head>", 1)
    return hub, children
