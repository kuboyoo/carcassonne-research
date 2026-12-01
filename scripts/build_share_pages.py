"""対戦ページの「Xでシェア」で貼るリンクの行き先（docs/share/<結果>-<強さ>.html、各言語にも）を書く。

    py scripts/build_share_pages.py

X のカードは、貼られた URL の HTML にある og:・twitter: のタグから静的に作られる（JavaScript は動かない）。
そこで、結果（圧勝・勝利・競り勝ち・引き分け・惜敗・敗北・完敗）×AIの強さの組ごとに、別の画像を指すページを置き、
対戦ページは結果に合うページの URL を貼る。人が開くと JavaScript ですぐ対戦ページへ移る。
  - X のカード: https://developer.x.com/en/docs/x-for-websites/cards/overview/summary-card-with-large-image
  - meta refresh は使わない。カードを作る側が転送先まで追って、転送先の共通カードを出すことがあるため
    （https://ws-dl.blogspot.com/2021/11/2021-11-19-html-meta-redirects.html）。
  - 検索結果には出さない（noindex、canonical は対戦ページ）。
画像は node scripts/make_share_cards.mjs が作る（日本語と英語。ほかの言語は英語の画像と文を使う）。
組と文言は web/share_cards.json。点差のしきい値は web/play.html と同じか確かめる。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from i18n import LANGS, SITE

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "web" / "share_cards.json").read_text(encoding="utf-8"))

TEMPLATE = """<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="__DESC__">
<meta name="robots" content="noindex">
<link rel="canonical" href="__PLAY__">
<meta property="og:type" content="website">
<meta property="og:title" content="__TITLE__">
<meta property="og:description" content="__DESC__">
<meta property="og:url" content="__URL__">
<meta property="og:image" content="__IMG__">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="__TITLE__">
<meta name="twitter:card" content="summary_large_image">
<script>location.replace("../play.html"+location.hash)</script>
<style>body{font-family:system-ui,sans-serif;margin:24px 16px;line-height:1.7;background:#f4efe4;color:#222}img{max-width:100%;height:auto;border-radius:8px}a{color:#2f6b2f;font-weight:bold}</style>
</head>
<body>
<p><a href="../play.html">__GO__</a></p>
<p><img src="__IMGREL__" width="1200" height="630" alt="__TITLE__"></p>
</body>
</html>
"""


def ldir(lang: str) -> str:
    return "" if lang == "ja" else lang.lower() + "/"


def check_play() -> None:
    """web/play.html の点差のしきい値と強さの一覧が share_cards.json と同じか。"""
    src = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    want = f"const SHARE_CLOSE = {SPEC['close']}, SHARE_BIG = {SPEC['big']};"
    if want not in src:
        raise SystemExit(
            f"web/play.html に「{want}」がありません（web/share_cards.json と合わせる）"
        )
    m = re.search(r"const SHARE_LEVELS = (\[[^\]]*\]);", src)
    levels = [lv["id"] for lv in SPEC["levels"]]
    if not m or json.loads(m.group(1)) != levels:
        raise SystemExit(f"web/play.html の SHARE_LEVELS を {json.dumps(levels)} にしてください")


def main() -> None:
    check_play()
    for lang in LANGS:
        tl = "ja" if lang == "ja" else "en"  # 文と画像（日本語以外は英語）
        t = SPEC["text"][tl]
        out = ROOT / "docs" / ldir(lang) / "share"
        out.mkdir(parents=True, exist_ok=True)
        for r in SPEC["results"]:
            for lv in SPEC["levels"]:
                name = f"{r['id']}-{lv['id']}"
                img = ROOT / "docs" / ldir(tl) / "share" / f"{name}.jpg"
                if not img.exists():
                    raise SystemExit(
                        f"{img.relative_to(ROOT)} がありません（node scripts/make_share_cards.mjs）"
                    )
                head, sub = r[tl]
                rep = {
                    "__LANG__": lang,
                    "__TITLE__": t["title"].format(head=head, level=lv[tl]),
                    "__DESC__": t["desc"].format(sub=sub),
                    "__PLAY__": SITE + ldir(lang) + "play.html",
                    "__URL__": SITE + ldir(lang) + f"share/{name}.html",
                    "__IMG__": SITE + ldir(tl) + f"share/{name}.jpg",
                    "__IMGREL__": (
                        "" if tl == lang else "../" * (1 + (lang != "ja")) + ldir(tl) + "share/"
                    )
                    + f"{name}.jpg",
                    "__GO__": t["go"],
                }
                page = TEMPLATE
                for k, v in rep.items():
                    page = page.replace(k, html.escape(v, quote=True))
                (out / f"{name}.html").write_text(page, encoding="utf-8")
    print("シェア用のカードのページを書き出しました")


if __name__ == "__main__":
    main()
