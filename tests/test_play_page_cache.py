"""対戦ページ（再生・みんなの対局も同じページ）が読むスクリプトに中身のハッシュが付いている。
ページだけ新しく、ブラウザに残った古い tile_art.js などで描かれるのを防ぐ（2026-12 紋章の位置を変えても再生で古い絵が出た件）。"""

import hashlib
import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def test_play_scripts_carry_content_hash():
    pages = sorted(DOCS.glob("play.html")) + sorted(DOCS.glob("*/play.html"))
    assert len(pages) > 30
    for page in pages:
        html = page.read_text(encoding="utf-8")
        srcs = re.findall(r'<script src="([^":/]+\.js[^"]*)"', html)
        assert any(s.startswith("tile_art.js") for s in srcs), page
        for src in srcs:
            name, _, ver = src.partition("?v=")
            assert ver, f"{page}: {name} にハッシュ（?v=）がない"
            digest = hashlib.sha256((page.parent / name).read_bytes()).hexdigest()[:10]
            assert ver == digest, (
                f"{page}: {name} のハッシュが中身と違う（build_pages.py で作り直す）"
            )
