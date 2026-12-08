"""公開ページの多言語化（日本語＋英語＋ほかの言語）。

- 日本語ページは docs/、ほかの言語は docs/<言語>/（英語は docs/en/、ドイツ語は docs/de/ …）に同じファイル名で置く。
- 英語ページは、日本語ページ（またはその元のテンプレート）の文を、対訳表 web/i18n/en/<名前>.json で
  置き換えて作る。対訳表は {日本語: 英語}。数値などが変わる部分は、組み立てスクリプトが英語の文を直接作る。
- 英語以外の言語（EXTRA）は、英語と同じ日本語の文を鍵にした対訳表 web/i18n/<言語>/<名前>.json で作る（Translator）。
  鍵は「英語の対訳表の鍵」と「組み立てスクリプトが作る文の一覧 web/i18n/gen/<名前>.json」の和。
  gen の鍵の {0} {1} … は数（12、-3.5、1,234 など）にあたり、訳文の同じ番号の場所へそのまま入る。
  訳す人への元の文（日本語と英語の訳）は `py scripts/i18n.py source <言語>`、足りない訳は `py scripts/i18n.py missing <言語>`。
- 書き出す前に、訳したページに日本語が残っていないか確かめ、残っていたら止める（訳し漏れを公開しない）。
  対訳表にあって元の文に無い項目も止める（元の文が変わったのに訳が古いまま、を防ぐ）。

訳し漏れの一覧（対訳表に足す項目のひな形）を出す:
    py scripts/i18n.py todo rules docs/rules.html
    py scripts/i18n.py todo play web/play.html
    py scripts/i18n.py missing de          # ドイツ語の対訳表に足りない項目（鍵と英語の訳）

言語の切り替え（各ページの <head> に入れる。lang_head）:
- 初めて来た人は、ブラウザの言語設定（navigator.languages を上から順に見て、対応している最初の言語）のページへ移す。
  どれにも当たらなければ英語。
- 切り替えのメニュー（🌐）で言語を選ぶと、その言語を localStorage に覚え、以後はそちらを出す。
- 検索エンジンのクローラーは移さない（Google は言語による自動転送を避けるよう勧めている）。
  代わりに hreflang で各言語版の対応を伝える。
  https://developers.google.com/search/docs/specialty/international/managing-multi-regional-sites
  https://developers.google.com/search/docs/specialty/international/localized-versions
"""

from __future__ import annotations

import functools
import hashlib
import json
import posixpath
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "web" / "i18n"
TABLES = I18N / "en"
GEN = I18N / "gen"
SITE = "https://satou-aaaaa.github.io/carcassonne-research/"
STORE_KEY = "site-lang"

# 言語: コード → (自分の言語での名前, og:locale)。コードは hreflang と <html lang> に使い、置き場所は小文字（docs/zh-hans/）
LANG_INFO = {
    "ja": ("日本語", "ja_JP"),
    "en": ("English", "en_US"),
    "de": ("Deutsch", "de_DE"),
    "fr": ("Français", "fr_FR"),
    "es": ("Español", "es_ES"),
    "it": ("Italiano", "it_IT"),
    "pt": ("Português", "pt_BR"),
    "nl": ("Nederlands", "nl_NL"),
    "pl": ("Polski", "pl_PL"),
    "ru": ("Русский", "ru_RU"),
    "zh-Hans": ("简体中文", "zh_CN"),
    "zh-Hant": ("繁體中文", "zh_TW"),
    "ko": ("한국어", "ko_KR"),
    "cs": ("Čeština", "cs_CZ"),
    "sk": ("Slovenčina", "sk_SK"),
    "ro": ("Română", "ro_RO"),
    "el": ("Ελληνικά", "el_GR"),
    "hu": ("Magyar", "hu_HU"),
    "fi": ("Suomi", "fi_FI"),
    "nb": ("Norsk bokmål", "nb_NO"),
    "et": ("Eesti", "et_EE"),
    "lv": ("Latviešu", "lv_LV"),
    "ca": ("Català", "ca_ES"),
    "uk": ("Українська", "uk_UA"),
    "sv": ("Svenska", "sv_SE"),
    "da": ("Dansk", "da_DK"),
    "tr": ("Türkçe", "tr_TR"),
    "bg": ("Български", "bg_BG"),
    "hr": ("Hrvatski", "hr_HR"),
    "lt": ("Lietuvių", "lt_LT"),
    "sl": ("Slovenščina", "sl_SI"),
    "sr": ("Српски", "sr_RS"),
    "ar": ("العربية", "ar_AR"),
    "hi": ("हिन्दी", "hi_IN"),
    "bn": ("বাংলা", "bn_IN"),
    "id": ("Bahasa Indonesia", "id_ID"),
    "ms": ("Bahasa Melayu", "ms_MY"),
    "vi": ("Tiếng Việt", "vi_VN"),
    "th": ("ไทย", "th_TH"),
    "fa": ("فارسی", "fa_IR"),
    "ur": ("اردو", "ur_PK"),
}
# 右から左に書く言語（<html dir="rtl">。盤・数式など左右が意味を持つ部分は各ページで dir="ltr" にする）
RTL = frozenset({"ar", "fa", "ur"})
# 公開している英語以外の言語（対訳表 web/i18n/<言語>/ がそろったものだけ足す）
EXTRA = (
    "de",
    "fr",
    "es",
    "it",
    "pt",
    "nl",
    "pl",
    "ru",
    "zh-Hans",
    "zh-Hant",
    "ko",
    "cs",
    "sk",
    "ro",
    "el",
    "hu",
    "fi",
    "nb",
    "et",
    "lv",
    "ca",
    "uk",
    "sv",
    "da",
    "tr",
    "bg",
    "hr",
    "lt",
    "sl",
    "sr",
    "ar",
    "hi",
    "bn",
    "id",
    "ms",
    "vi",
    "th",
    "fa",
    "ur",
)
LANGS = ("ja", "en", *EXTRA)

# 日本語の文字（ひらがな・カタカナ・漢字・全角の記号と英数字）
JA = re.compile(r"[　-〿぀-ヿ㐀-䶿一-鿿！-｠～]")
# 中国語のページは漢字と全角の記号を使うので、かなだけで日本語の残りを見分ける
KANA = re.compile(r"[぀-ヿ]")
INLINE = {
    "a", "abbr", "b", "br", "code", "em", "i", "kbd", "mark", "small", "span", "strong", "sub",
    "sup", "u", "wbr", "s", "q", "time", "var",
}  # fmt: skip


def ldir(lang: str) -> str:
    """言語の置き場所（docs/ から）。日本語は ""、ほかは "en/" "zh-hans/" など。"""
    return "" if lang == "ja" else lang.lower() + "/"


def ja_re(lang: str) -> re.Pattern:
    return KANA if lang.startswith("zh") else JA


# ---------- ページの置き場所（2026-11-24 構造の整理） ----------
# サイトは「講座」learn/・「研究」research/・「対戦」play.html の3部。組み立てスクリプトとテンプレートは
# 今までどおり "rules.html" のような論理名で書き、書き出すときに relocate() で実際の置き場所への相対リンクに直す。
# 古い置き場所（docs/rules.html など）は scripts/build_redirects.py が転送ページにする。
LOC = {
    "learn/index.html": "learn/index.html",
    "rules.html": "learn/rules.html",
    "strategy.html": "learn/strategy.html",
    "ai_tips.html": "learn/ai_tips.html",
    "quiz.html": "learn/quiz.html",
    "research/index.html": "research/index.html",
    "stats.html": "research/stats.html",
    "games.html": "research/games.html",
}
MOVED = [k for k, v in LOC.items() if k != v]  # 古い URL に転送ページを置くもの
LOGICAL = ["index.html", "play.html", "terms.html", *LOC]
# ページから相対で読むデータ（置き場所が深くなったら ../ を足す）
ASSETS = ("human_games/", "human_games.json", "human_findings.json")
_LINK = re.compile(
    r"(?<=[\"'`])("
    + "|".join(re.escape(x) for x in sorted(LOGICAL, key=len, reverse=True))
    + r")(?=[#?\"'`])"
)
_ASSET = re.compile(r"(?<=[\"'`])((?:\.\./)*)(" + "|".join(re.escape(x) for x in ASSETS) + ")")


def out_path(page: str) -> str:
    """論理名（"rules.html"）から、言語の根からの置き場所（"learn/rules.html"）。"""
    return LOC.get(page, page)


def _rel(target: str, start_dir: str) -> str:
    """start_dir（"" か "learn"）から target（"learn/index.html" など）への相対リンク。index.html は省く。"""
    r = posixpath.relpath(target, start_dir or ".")
    if r == "index.html":
        return "./"
    if r.endswith("/index.html"):
        return r[: -len("index.html")]
    return r


def page_link(target: str, from_page: str) -> str:
    """同じ言語の中で、from_page から target（どちらも論理名）への相対リンク。"""
    return _rel(out_path(target), posixpath.dirname(out_path(from_page)))


def relocate(html: str, page: str) -> str:
    """論理名で書いたページ間リンクとデータの読み込み先を、page の実際の置き場所からの相対リンクに直す。"""
    html = _LINK.sub(lambda m: page_link(m.group(1), page), html)
    depth = out_path(page).count("/")
    if depth:
        html = _ASSET.sub(lambda m: "../" * depth + m.group(1) + m.group(2), html)
    return html


def page_url(page: str, lang: str) -> str:
    """公開URL。page は "rules.html" などの論理名。"""
    name = out_path(page)
    if name == "index.html" or name.endswith("/index.html"):
        name = name[: -len("index.html")]
    return SITE + ldir(lang) + name


def rel_href(page: str, from_lang: str, to_lang: str) -> str:
    """from_lang のページから見た、to_lang の同じページへの相対リンク。"""
    path = out_path(page)
    here = ldir(from_lang) + path
    there = ldir(to_lang) + path
    return _rel(there, posixpath.dirname(here))


# 言語メニューの並び: 日本語・英語、ほかはコード順（ar bg bn ca cs …。多くの言語で自分の言語名の頭文字に近い）
MENU_ORDER = ("ja", "en", *sorted(EXTRA, key=str.lower))

# 言語メニューの見出し（そのページの言語で）
MENU_LABEL = {"ja": "言語", "en": "Language"}


def lang_link(page: str, lang: str, cls: str = "") -> str:
    """言語を切り替えるメニュー（🌐 今の言語 ▾ を押すと全言語の一覧）。JavaScript が無くても開ける <details>。"""
    label = MENU_LABEL.get(lang) or T(lang, "site")("言語")
    links = "".join(
        f'<a href="{rel_href(page, lang, lg)}" hreflang="{lg}" lang="{lg}" data-lang="{lg}"'
        + (' aria-current="true"' if lg == lang else "")
        + (' dir="rtl"' if lg in RTL else "")
        + f">{LANG_INFO[lg][0]}</a>"
        for lg in MENU_ORDER
    )
    c = f' class="langs {cls}"' if cls else ' class="langs"'
    return (
        f'<details{c}><summary aria-label="{label}: {LANG_INFO[lang][0]}">'
        f'<span aria-hidden="true">🌐</span>{LANG_INFO[lang][0]}</summary>'
        f'<div class="langmenu" role="group" aria-label="{label}">{links}</div></details>'
    )


# 言語メニューの見た目（全ページの <head> に lang_head が入れる。色は各ページの色トークン）
# 言語が多い（41）ので、一覧は画面の中央に固定して出す（ボタンの位置や親の overflow で画面の外に切れないように）
LANG_CSS = """<style id="lang-menu">
details.langs { position: relative; display: inline-block; }
details.langs > summary { list-style: none; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; min-height: 28px; padding: 3px 10px; border: 1px solid var(--line, #ccc); border-radius: 999px; color: var(--muted, #555); white-space: nowrap; }
details.langs > summary::-webkit-details-marker { display: none; }
details.langs > summary::after { content: "▾"; font-size: .8em; }
details.langs > summary:hover, details.langs > summary:focus-visible { color: var(--ink, #222); border-color: var(--field, #6a8f3a); outline: none; }
details.langs .langmenu { position: fixed; inset-inline: max(16px, calc(50vw - 23em)); top: max(16px, 8vh); z-index: 1000; display: grid; grid-template-columns: repeat(auto-fill, minmax(9.5em, 1fr)); gap: 2px; max-height: calc(100vh - 2 * max(16px, 8vh)); overflow-y: auto; overscroll-behavior: contain; padding: 6px; background: var(--paper, #fff); border: 1px solid var(--line, #ccc); border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,.18); text-align: start; }
details.langs .langmenu a { display: flex; align-items: center; min-height: 36px; padding: 2px 12px; border-radius: 8px; color: var(--ink, #222); text-decoration: none; font-size: 14px; }
details.langs .langmenu a:hover, details.langs .langmenu a:focus-visible { background: var(--line, #eee); outline: none; }
details.langs .langmenu a[aria-current] { font-weight: 700; background: var(--line, #eee); }
@media (pointer: coarse), (max-width: 480px) { details.langs > summary, details.langs .langmenu a { min-height: 44px; } }
html[dir="rtl"] svg, html[dir="rtl"] canvas { direction: ltr; }
</style>"""


def lang_head(page: str, lang: str) -> str:
    """<head> に入れる: 各言語版の対応（hreflang）と、言語の自動切り替え・選択の保存。"""
    alts = "".join(
        f'<link rel="alternate" hreflang="{lg}" href="{page_url(page, lg)}">' for lg in LANGS
    )
    alts += f'<link rel="alternate" hreflang="x-default" href="{page_url(page, "en")}">'
    hrefs = {lg: rel_href(page, lang, lg) for lg in LANGS if lg != lang}
    # ブラウザの言語（"de-AT" "zh-TW" など）を、対応している言語のコードにする。中国語は繁体字の地域だけ zh-Hant
    js = (
        "(function(){var K=__K__,cur=__CUR__,H=__H__,s=null;"
        "function pick(l){l=(l||'').toLowerCase();if(/^zh-(tw|hk|mo|hant)/.test(l))l='zh-hant';"
        "else if(/^zh/.test(l))l='zh-hans';else{l=l.split('-')[0];if(l==='no'||l==='nn')l='nb'}"
        "var c=[cur].concat(Object.keys(H));for(var i=0;i<c.length;i++)if(c[i].toLowerCase()===l)return c[i];return null}"
        "try{s=localStorage.getItem(K)}catch(e){}"
        "if(!/bot|crawl|spider|slurp|lighthouse/i.test(navigator.userAgent)){"
        "var want=s&&(s===cur||H[s])?s:null;"
        "if(!want){var ls=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language];"
        "for(var j=0;j<ls.length&&!want;j++)want=pick(ls[j]);want=want||'en'}"
        "if(want!==cur&&H[want]){location.replace(H[want]+location.search+location.hash);return}}"
        "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[data-lang]');"
        "if(a)try{localStorage.setItem(K,a.getAttribute('data-lang'))}catch(e){}"
        "var d=document.querySelectorAll('details.langs[open]');for(var k=0;k<d.length;k++)if(!d[k].contains(e.target))d[k].open=false})})();"
    )
    js = (
        js.replace("__K__", json.dumps(STORE_KEY))
        .replace("__CUR__", json.dumps(lang))
        .replace("__H__", json.dumps(hrefs))
    )
    return f"{alts}\n<script>{js}</script>\n{LANG_CSS}\n"


# ---------- 文の切り出し ----------


def _strip_comments(text: str) -> str:
    # 3種類のコメントを、前から現れた順に1回で消す。行コメントの中の「web/i18n/*/…」の「/*」を
    # ブロックコメントの始まりと取り違えると、その先の数百行が点検されず、訳し漏れが公開されていた（2026-12-07）
    return re.sub(
        r"<!--.*?-->|/\*.*?\*/|(?<![:\\\"'\w/])//[^\n]*",
        "",
        text,
        flags=re.DOTALL,
    )


def _js_segments(js: str, rx: re.Pattern = JA) -> list[str]:
    """JavaScript の中の日本語（引用符・<>で区切った文の単位）。"""
    out = []
    for m in re.finditer(r"[^\"'`<>\n]+", _strip_comments(js)):
        s = m.group(0).strip()
        if rx.search(s):
            out.append(s)
    return out


def _html_segments(html: str, rx: re.Pattern = JA) -> list[str]:
    """HTML の中の日本語。インラインのタグ（b, a, span など）はまとめて1つの文にする。"""
    out: list[str] = []
    group: list[str] = []

    def flush():
        s = "".join(group).strip()
        if rx.search(s):
            # 前後のインラインタグだけの部分は外す（中身の文だけを対訳の単位にする）
            out.append(s)
        group.clear()

    for tok in re.findall(r"<[^>]*>|[^<]+", html):
        if tok.startswith("<"):
            m = re.match(r"</?\s*([a-zA-Z0-9-]+)", tok)
            name = m.group(1).lower() if m else ""
            if name in INLINE:
                group.append(tok)
                continue
            flush()
            for v in re.findall(r'"([^"]*)"', tok):
                if rx.search(v):
                    out.append(v)
        else:
            group.append(tok)
    flush()
    return out


def segments(text: str, kind: str = "html", rx: re.Pattern = JA) -> list[str]:
    """訳す単位の一覧（出てくる順・重複なし）。kind は "html" か "js"。"""
    if kind == "js":
        segs = _js_segments(text, rx)
    else:
        text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
        text = re.sub(r"<style\b.*?</style\b[^>]*>", "", text, flags=re.DOTALL | re.IGNORECASE)
        segs = []
        pos = 0
        for m in re.finditer(
            r"(<script\b[^>]*>)(.*?)(</script\b[^>]*>)", text, flags=re.DOTALL | re.IGNORECASE
        ):
            segs += _html_segments(text[pos : m.start()] + m.group(1), rx)
            segs += _js_segments(m.group(2), rx)
            pos = m.end(2)
        segs += _html_segments(text[pos:], rx)
    return list(dict.fromkeys(segs))


# ---------- 置き換えと検査 ----------


def load_table(name: str) -> dict[str, str]:
    p = TABLES / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def leftover(text: str, kind: str = "html", lang: str = "en") -> list[str]:
    """訳したページに残った日本語（コメントと、lang の付いた要素（言語メニューなど）は除く）。"""
    rx = ja_re(lang)
    text = re.sub(
        r'<(?!html\b)(\w+)\b[^>]*\blang="[^"]+"[^>]*>.*?</\1>',
        "",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"<style\b.*?</style\b[^>]*>", "", text, flags=re.DOTALL | re.IGNORECASE)
    if not rx.search(_strip_comments(text)):
        return []
    segs = segments(text, kind, rx)
    return segs or [s for s in _strip_comments(text).splitlines() if rx.search(s)][:20]


def translate(text: str, name: str, kind: str = "html", extra: dict | None = None) -> str:
    """対訳表 name で text を英語にする。訳し漏れ・古い訳があれば止める。"""
    table = {**load_table(name), **(extra or {})}
    unused = [k for k in table if k not in text]
    for k in sorted(table, key=len, reverse=True):
        text = text.replace(k, table[k])
    left = leftover(text, kind)
    msgs = []
    if left:
        todo = json.dumps({s: "" for s in left}, ensure_ascii=False, indent=1)
        msgs.append(
            f"英語ページに日本語が残っています。web/i18n/en/{name}.json に訳を足してください:\n{todo}"
        )
    if unused:
        msgs.append(
            f"web/i18n/en/{name}.json に、元の文に無い項目があります（元の文が変わった？）:\n  "
            + "\n  ".join(unused[:20])
        )
    if msgs:
        raise SystemExit("\n".join(msgs))
    return text


# ---------- 英語以外の言語（EXTRA） ----------

NUM = r"[-+−]?\d[\d,.]*"  # gen の鍵の {0} {1} … にあたる数
_PH = re.compile(r"\{(\d+)\}")


def load_lang_table(name: str, lang: str) -> dict[str, str]:
    p = I18N / lang / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


@functools.cache
def load_gen(name: str) -> dict[str, str]:
    """組み立てスクリプトが作る文（{日本語: 英語の参考訳}）。英語以外の言語の対訳表の鍵になる。"""
    p = GEN / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def source_keys(name: str) -> dict[str, str]:
    """name の対訳表に要る鍵と、その英語の訳（訳す人の参考）。"""
    return {**load_table(name), **load_gen(name)}


def table_names() -> list[str]:
    return sorted({p.stem for p in TABLES.glob("*.json")} | {p.stem for p in GEN.glob("*.json")})


class Translator:
    """日本語の文を、言語 lang の対訳表 web/i18n/<lang>/<name>.json で置き換える。

    左から順に読み、その位置で当てはまる一番長い鍵で置き換える（置き換えた訳文をもう一度置き換えることはない）。
    gen の鍵の {0} {1} … は数に当たる。page() は日本語が残っていたら覚えておき、finish() でまとめて止める。"""

    def __init__(self, lang: str, *names: str):
        self.lang, self.names = lang, names
        self.missing: list[str] = []
        self.used: set[str] = set()
        allowed: dict[str, str] = {}
        table: dict[str, str] = {}
        for n in names:
            allowed |= source_keys(n)
            table |= load_lang_table(n, lang)
        stale = [k for k in table if k not in allowed]
        if stale:
            raise SystemExit(
                f"web/i18n/{lang}/ の {names} に、元の文に無い項目があります（元の文が変わった？訳し直してください）:\n  "
                + "\n  ".join(stale[:20])
            )
        # 英語の訳が空の項目（「に」など、訳すと消える語）は、ほかの言語でも空でよい
        empty_ok = {k for n in names for k, v in load_table(n).items() if v == ""}
        self.table = {k: v for k, v in table.items() if v or k in empty_ok}
        self.first: dict[str, list] = {}
        for k, v in self.table.items():
            if _PH.search(k):
                parts = _PH.split(k)
                size = len(
                    _PH.sub("", k)
                )  # 決まった文字の数（同じ位置なら、決まった文字の多い鍵を先に）
                rx = "".join(
                    re.escape(p) if i % 2 == 0 else f"(?P<n{p}>{NUM})" for i, p in enumerate(parts)
                )
                entry = (size, k, v, re.compile(rx))
                heads = "0123456789+-−" if k.startswith("{") else k[0]
            else:
                entry = (len(k), k, v, None)
                heads = k[0]
            for h in heads:
                self.first.setdefault(h, []).append(entry)
        for lst in self.first.values():
            lst.sort(key=lambda e: -e[0])
        self._heads = (
            re.compile("[" + "".join(re.escape(h) for h in self.first) + "]")
            if self.first
            else None
        )

    def text(self, text: str) -> str:
        """置き換えるだけ（日本語が残っても止めない）。"""
        if self.lang == "ja" or not self._heads:
            return text
        out, i, n = [], 0, len(text)
        while i < n:
            m = self._heads.search(text, i)
            if not m:
                break
            j = m.start()
            out.append(text[i:j])
            for _, k, v, rx in self.first[text[j]]:
                if rx is None:
                    if text.startswith(k, j):
                        out.append(v)
                        self.used.add(k)
                        i = j + len(k)
                        break
                else:
                    mm = rx.match(text, j)
                    if mm:
                        out.append(_PH.sub(lambda p, mm=mm: mm.group("n" + p.group(1)), v))
                        self.used.add(k)
                        i = mm.end()
                        break
            else:
                out.append(text[j])
                i = j + 1
        out.append(text[i:])
        return "".join(out)

    def page(self, text: str, kind: str = "html") -> str:
        """置き換えて、日本語が残っていたら覚えておく（finish で止める）。"""
        text = self.text(text)
        self.missing += [s for s in leftover(text, kind, self.lang) if s not in self.missing]
        return text

    def __call__(self, ja: str) -> str:
        """組み立てスクリプトの文1つ（鍵そのもの）を訳す。日本語のページでは ja のまま。"""
        if self.lang == "ja":
            return ja
        if not any(ja in load_gen(n) for n in self.names):
            raise SystemExit(
                f"web/i18n/gen/{self.names[0]}.json に「{ja}」がありません（英語の参考訳と一緒に足してください）"
            )
        if ja in self.table:
            self.used.add(ja)
            return self.table[ja]
        if ja not in self.missing:
            self.missing.append(ja)
        return ja

    def finish(self) -> None:
        if self.missing:
            todo = json.dumps(
                {_abstract(s): "" for s in self.missing}, ensure_ascii=False, indent=1
            )
            raise SystemExit(
                f"{self.lang} のページに日本語が残っています。web/i18n/{self.lang}/{self.names[0]}.json に訳を足してください"
                f"（組み立てスクリプトが作る文なら web/i18n/gen/{self.names[0]}.json にも。数は {{0}} に）:\n{todo}"
            )


def _abstract(s: str) -> str:
    """数を {0} {1} … にする（gen の鍵のひな形）。"""
    it = iter(range(1000))
    return re.sub(NUM, lambda m: "{" + str(next(it)) + "}", s)


_T: dict[tuple[str, str], Translator] = {}


def T(lang: str, name: str) -> Translator:
    """組み立てスクリプトの文を訳す関数（言語・対訳表ごとに1つ）。日本語なら何もしない。"""
    if (lang, name) not in _T:
        _T[(lang, name)] = Translator(lang, name)
    return _T[(lang, name)]


def to_lang_page(html: str, page: str, name: str, lang: str, tr: Translator | None = None) -> str:
    """日本語ページの HTML を、英語以外の言語 lang のページにする（lang・ナビ・支援リンク・対訳表）。"""
    from site_nav import nav_html, support_html

    nav_ja = nav_html(page)
    if nav_ja in html:
        html = html.replace(nav_ja, nav_html(page, lang))
    html = html.replace('<html lang="ja">', f'<html lang="{lang}">', 1)
    html = html.replace(support_html("ja"), support_html(lang))
    own = tr is None
    tr = tr or Translator(lang, name)
    html = tr.page(html)
    if own:
        tr.finish()
    return html


def to_english_page(html: str, page: str, name: str, nav_ja: str = "", nav_en: str = "") -> str:
    """日本語ページの HTML を英語ページにする（lang・ナビ・対訳表・相対パス）。"""
    if nav_ja:
        if nav_ja not in html:
            raise SystemExit(f"{page}: ナビが見つかりません")
        html = html.replace(nav_ja, nav_en)
    html = html.replace('<html lang="ja">', '<html lang="en">', 1)
    from site_nav import support_html  # site_nav が i18n を使うので、ここで読み込む

    html = html.replace(support_html("ja"), support_html("en"))
    return translate(html, name)


def social_head(page: str, lang: str, html: str) -> str:
    """<head> に入れる: SNS にリンクを貼ったときのカード（Open Graph と X のカード）。
    題と説明はページの <title>・<meta name="description"> から取る。画像は scripts/make_og_card.mjs が作る
    （日本語と英語の2枚。ほかの言語は英語の画像を使う）。
    X のカード: https://developer.x.com/en/docs/x-for-websites/cards/overview/markup"""
    import html as _h

    def attr(s: str) -> str:
        return _h.escape(_h.unescape(" ".join(s.split())), quote=True)

    t = re.search(r"<title>(.*?)</title>", html, re.DOTALL)
    if not t:
        raise SystemExit(f"{page}: <title> がありません")
    d = re.search(r'<meta name="description" content="([^"]*)"', html)
    site = {"ja": "カルカソンヌ入門", "en": "Carcassonne Primer"}.get(lang) or T(lang, "site")(
        "カルカソンヌ入門"
    )
    tags = [
        ("property", "og:type", "website"),
        ("property", "og:site_name", site),
        ("property", "og:title", attr(t.group(1))),
        ("property", "og:url", page_url(page, lang)),
        ("property", "og:image", SITE + ("" if lang == "ja" else "en/") + "og-card.png"),
        ("property", "og:image:width", "1200"),
        ("property", "og:image:height", "630"),
        ("property", "og:locale", LANG_INFO[lang][1]),
        ("name", "twitter:card", "summary_large_image"),
    ]
    if d:
        tags.insert(3, ("property", "og:description", attr(d.group(1))))
    return "".join(f'<meta {k}="{n}" content="{v}">' for k, n, v in tags) + "\n"


def add_head(html: str, page: str, lang: str) -> str:
    if html.count("</head>") != 1:
        raise SystemExit(f"{page}: </head> が1つではありません")
    head = social_head(page, lang, html) + lang_head(page, lang)
    if lang in RTL:
        tag = f'<html lang="{lang}">'
        if html.count(tag) != 1:
            raise SystemExit(f"{page}: {tag} が1つではありません")
        html = html.replace(tag, f'<html lang="{lang}" dir="rtl">', 1)
    return html.replace("</head>", head + "</head>", 1)


def write_pair(
    page: str,
    html_ja: str,
    html_en: str,
    others: dict[str, str] | None = None,
    name: str | None = None,
) -> None:
    """docs/<置き場所>・docs/en/<置き場所>・docs/<言語>/<置き場所> を書き出す（置き場所は out_path）。

    英語以外の言語のページは others（{言語: HTML}）で渡すか、name（対訳表の名前）を渡して日本語ページから作る。"""
    from page_split import SPLIT, child_path, split
    from site_nav import enhance  # 長いページの目次・「目次へ」・「次に読む」（全ページ共通）

    if others is None:
        if name is None:
            raise SystemExit(
                f"{page}: 英語以外の言語のページ（others）か対訳表の名前（name）を渡してください"
            )
        others = {lg: to_lang_page(html_ja, page, name, lg) for lg in EXTRA}
    if set(others) != set(EXTRA):
        raise SystemExit(f"{page}: 言語がそろっていません {sorted(others)} != {sorted(EXTRA)}")
    pages = {"ja": html_ja, "en": html_en, **others}
    for lang, html in pages.items():
        # 長いページは一覧ページ＋短い子ページに分ける（page_split.SPLIT のページだけ）
        hub, kids = split(html, page, lang)
        for pname, h in [(page, enhance(hub, page, lang)), *kids.items()]:
            if lang != "ja" and leftover(h, "html", lang):
                raise SystemExit(
                    f"{ldir(lang)}{pname} に日本語が残っています: {leftover(h, 'html', lang)[:5]}"
                )
            h = relocate(h, pname)
            out = ROOT / "docs" / ldir(lang) / out_path(pname)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(add_head(h, pname, lang), encoding="utf-8")
        if page in SPLIT:  # 話題が減ったときに古い子ページを残さない
            d = ROOT / "docs" / ldir(lang) / posixpath.dirname(child_path(page, "x"))
            for f in d.glob("*.html"):
                if posixpath.join(posixpath.dirname(child_path(page, "x")), f.name) not in kids:
                    f.unlink()


def marks(s: str) -> list:
    """訳しても変えてはいけない部分: タグ、{0}・{name}・{{x}}・${…}・__X__、" と ` の数。"""
    tags = sorted(re.findall(r"<[^>]+>", s))
    phs = sorted(re.findall(r"\{\{\w+\}\}|\{\w+\}|\$\{[^}]*\}|__[A-Z_]+__", s))
    return [tags, phs, [s.count(q) for q in '"`']]


PUZZLE_KEYS = ("title", "prompt", "explain", "lesson", "notes")


def puzzle_hash(p: dict) -> str:
    """クイズの問題の日本語の文の指紋（ほかの言語の訳が、今の日本語の文から訳したものかを確かめる）。"""
    text = json.dumps({k: p.get(k) for k in PUZZLE_KEYS}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def check_puzzles(lang: str) -> list[str]:
    """クイズの問題文の訳 web/i18n/<lang>/puzzles.json の問題（公開している問題だけ見る）。"""
    f = I18N / lang / "puzzles.json"
    have = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    probs = []
    rx = ja_re(lang)
    for p in json.loads((ROOT / "data" / "puzzles.json").read_text(encoding="utf-8")):
        if p.get("disputed") or p.get("retired"):
            continue
        tx = have.get(p["id"])
        if not tx or tx.get("src") != puzzle_hash(p):
            probs.append(f"puzzles: {p['id']} の訳が無いか古い（src {puzzle_hash(p)}）")
            continue
        for k in PUZZLE_KEYS:
            ja, v = p[k], tx.get(k)
            if isinstance(ja, list):
                if not isinstance(v, list) or len(v) != len(ja):
                    probs.append(f"puzzles: {p['id']}.{k} は {len(ja)} 個の文の並び")
                    continue
            elif not isinstance(v, str) or not v.strip():
                probs.append(f"puzzles: {p['id']}.{k} が無い")
                continue
            for x in v if isinstance(v, list) else [v]:
                if rx.search(x) or (lang == "ko" and JA.search(x)):
                    probs.append(f"puzzles: {p['id']}.{k} に日本語（全角の記号）が残る {x!r}")
    return probs


def check_lang(lang: str) -> list[str]:
    """言語 lang の対訳表の問題（足りない・古い項目、訳文の形が元と違う、日本語が残る、' が増えた）。"""
    probs = []
    rx = ja_re(lang)
    for name in table_names():
        src, en = source_keys(name), load_table(name)
        have = load_lang_table(name, lang)
        for k in sorted(set(src) - set(have)):
            probs.append(f"{name}: 足りない {k!r}")
        for k in sorted(set(have) - set(src)):
            probs.append(f"{name}: 古い（元に無い） {k!r}")
        for k, v in have.items():
            if k not in src or (k in en and en[k] == ""):
                continue
            ref = src[k] or k
            want = marks(ref)
            # 組み立てスクリプトの文: タグと差し込み口は日本語の鍵に合わせる（英語は参考）
            if k not in en:
                want = [*marks(k)[:2], want[2]]
            if not v.strip():
                probs.append(f"{name}: 空 {k!r}")
            elif marks(v) != want:
                probs.append(
                    f"{name}: タグ・差し込み口・引用符が元と違う {k!r} -> {v!r}（元: {ref!r}）"
                )
            elif rx.search(v) or (lang == "ko" and JA.search(v)):
                probs.append(f"{name}: 日本語（または全角の記号）が残る {k!r} -> {v!r}")
            elif v.count("'") > ref.count("'"):
                probs.append(f"{name}: ' が増えた（’ を使う） {k!r} -> {v!r}")
    return probs + check_puzzles(lang)


def _missing(lang: str) -> dict[str, dict[str, str]]:
    """言語 lang の対訳表に足りない項目 {名前: {日本語: 英語の参考訳}}。"""
    out = {}
    for n in table_names():
        have = load_lang_table(n, lang)
        need = {k: v for k, v in source_keys(n).items() if not have.get(k)}
        if need:
            out[n] = need
    return out


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "check":
        probs = check_lang(sys.argv[2])
        print("\n".join(probs[:200]) or "問題なし")
        raise SystemExit(1 if probs else 0)
    if len(sys.argv) == 3 and sys.argv[1] in ("missing", "source"):
        lang = sys.argv[2]
        data = (
            _missing(lang)
            if sys.argv[1] == "missing"
            else {n: source_keys(n) for n in table_names()}
        )
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return
    if len(sys.argv) != 4 or sys.argv[1] != "todo":
        raise SystemExit(__doc__)
    name, path = sys.argv[2], Path(sys.argv[3])
    kind = "js" if path.suffix == ".js" else "html"
    table = load_table(name)
    segs = [s for s in segments(path.read_text(encoding="utf-8"), kind) if s not in table]
    print(json.dumps({s: "" for s in segs}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
