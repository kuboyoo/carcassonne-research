"""「利用規約・データの扱い」ページ（docs/terms.html）を組み立てる。

    py scripts/build_terms_page.py

本文は web/terms_template.html に手で書く（送ってもらう棋譜の公開・利用への同意、削除しないこと、データのライセンス
CC BY 4.0、個人情報、免責、商標、変更の扱い）。英語版は対訳表 web/i18n/en/terms.json。
対戦ページの「棋譜を送る」とみんなの対局ページからリンクする。
"""

from __future__ import annotations

from pathlib import Path

from i18n import EXTRA, to_english_page, to_lang_page, write_pair
from site_nav import NAV_CSS, feedback_url, nav_html, support_html

ROOT = Path(__file__).resolve().parents[1]
PAGE = "terms.html"
# Creative Commons の説明ページ（deed）の言語コード（https://creativecommons.org/licenses/by/4.0/deed.<コード>）
CC_DEED = {"zh-Hans": "zh-hans", "zh-Hant": "zh-hant"}


def main() -> None:
    tpl = (ROOT / "web" / "terms_template.html").read_text(encoding="utf-8")
    ja = (
        tpl.replace("__NAV_CSS__", NAV_CSS)
        .replace("__NAV__", nav_html(PAGE))
        .replace("__SUPPORT__", support_html())
    )
    en = to_english_page(ja, PAGE, "terms", nav_html(PAGE), nav_html(PAGE, "en"))
    # 英語版から見たデータと CC の日本語の説明は、英語の版へ
    en = (
        en.replace('href="human_games.json"', 'href="../human_games.json"')
        .replace("deed.ja", "deed.en")
        .replace("legalcode.ja", "legalcode.en")
    )
    others = {}
    for lg in EXTRA:
        h = to_lang_page(ja, PAGE, "terms", lg)
        others[lg] = h.replace('href="human_games.json"', 'href="../human_games.json"')
        # CC の説明（deed）はその言語の版、法的な本文は英語の版へ
        others[lg] = (
            others[lg]
            .replace("deed.ja", "deed." + CC_DEED.get(lg, lg))
            .replace("legalcode.ja", "legalcode.en")
        )

    # フォームのリンクは訳したあとに入れる（対訳表の鍵に長い URL を入れないため）
    def fb(h: str, lg: str) -> str:
        return h.replace("__FEEDBACK__", feedback_url(f"terms {lg}").replace("&", "&amp;"))

    ja, en = fb(ja, "ja"), fb(en, "en")
    others = {lg: fb(h, lg) for lg, h in others.items()}
    write_pair(PAGE, ja, en, others)
    print("docs/terms.html と docs/en/terms.html を書き出しました")


if __name__ == "__main__":
    main()
