"""棋譜を送るときの任意のハンドルネーム（2026-12-03）: 検査・置き場所・公開・消し方、ブラウザ側と同じ決まりか。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pytest

from carcassonne import human_games as hg
from tests.test_human_games import TS, make_record

ROOT = Path(__file__).resolve().parents[1]

CASES = {
    "satou": "satou",
    "  ｓａｔｏｕ  ": "satou",  # 全角は NFKC で半角に、前後の空白は落とす
    "山田  太郎": "山田 太郎",
    "\u200bhi\u202e": "hi",  # 見えない文字・向きを変える文字は落とす
    "<b>x</b>": "bx/b",  # HTML に効く記号は落とす
    "あいうえおかきくけこさしすせそたちつ": "あいうえおかきくけこさしすせそた",  # 16文字まで
    "Yoshitaka": "Yoshitaka",  # 英語の不適切な言葉は単語で見る（shit を含む名前を止めない）
    "コロ助": "コロ助",
    "": None,
    "   ": None,
    "a@b.com": None,
    "@coedo": None,  # SNS の ID は入れない
    "https://x.com/a": None,
    "x.com/a": None,
    "www.foo": None,
    "090-1234-5678": None,
    "Fuck you": None,
    "死ねよ": None,
    123: None,
}


@pytest.mark.parametrize("raw,want", list(CASES.items()))
def test_clean_name(raw, want):
    assert hg.clean_name(raw) == want


def test_browser_uses_same_rules():
    """対戦ページ（web/play.html）の上限・言葉の一覧が Python と同じ（送る前の注意と受け取る側の検査を食い違わせない）。"""
    html = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    assert f"HANDLE_MAX = {hg.NAME_MAX}" in html
    en = re.search(r"const NG_EN = (\[.*?\]);", html).group(1)
    ja = re.search(r"const NG_JA = (\[.*?\]);", html).group(1)
    assert tuple(json.loads(en)) == hg.NG_EN and tuple(json.loads(ja)) == hg.NG_JA


def _form(tmp_path, recs):
    path = tmp_path / "g.jsonl"
    return path, hg.ingest_rows([json.dumps(r) for r in recs], path, TS)


def test_name_is_kept_apart_from_record_and_published(tmp_path):
    a, b, c = make_record(21), make_record(22), make_record(23)
    a["name"], c["name"] = "かるか", "mail@example.com"
    del b["name"]  # 名前の欄が無い棋譜（今までの送り方）
    path, got = _form(tmp_path, [a, b, c])
    assert got["added"] == 3 and got["named"] == 1
    # 棋譜のファイル（CC BY のデータ）には名前を入れない
    assert "かるか" not in path.read_text(encoding="utf-8")
    names = hg.load_names(path)["names"]
    assert list(names.values()) == ["かるか"]
    games = hg.load(path)
    idx = hg.public_index(games, names)
    assert idx[0][6] == "かるか" and len(idx[1]) == 6 and len(idx[2]) == 6
    chunk = hg.public_chunks(games, names=names)[0]
    assert chunk[0]["name"] == "かるか" and "name" not in chunk[1]


def test_hide_name_keeps_game_and_blocks_resend(tmp_path):
    a = make_record(24)
    a["name"] = "けす"
    path, _ = _form(tmp_path, [a])
    games = hg.load(path)
    assert hg.hide_names(path, games, name="けす") == [1]
    d = hg.load_names(path)
    assert d["names"] == {} and len(d["hidden"]) == 1 and len(hg.load(path)) == 1
    # 消した局は、名前を付け直さない
    assert hg.set_name(path, games[0], "けす") is None


def test_hide_name_command_rewrites_public_files(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import human_games as cli

    a = make_record(25)
    a["name"] = "なまえ"
    path, _ = _form(tmp_path, [a])
    out, dl = tmp_path / "pub", tmp_path / "all.json"
    cli.write_public(hg.load(path), out, dl, names=hg.load_names(path)["names"])
    assert json.loads((out / "index.json").read_text())[0][6] == "なまえ"
    assert "なまえ" not in dl.read_text(encoding="utf-8")  # 全局のダウンロードは匿名のまま
    monkeypatch.setattr(cli, "PUBLIC", out)
    monkeypatch.setattr(cli, "DOWNLOAD", dl)
    assert cli.cmd_hide_name(argparse.Namespace(games=str(path), number=[1], name=None)) == 0
    assert len(json.loads((out / "index.json").read_text())[0]) == 6
    assert "name" not in json.loads((out / "0.json").read_text())[0]


def test_issue_name_is_kept(tmp_path):
    a = make_record(26)
    a["name"] = "issue さん"
    body = f"<!-- {hg.MARK} -->\n```json\n{json.dumps(a)}\n```\n"
    path = tmp_path / "g.jsonl"
    assert hg.ingest_issue(body, path, TS)[0] == "added"
    assert list(hg.load_names(path)["names"].values()) == ["issue さん"]


def test_auto_pr_may_change_names_file():
    sh = (ROOT / "scripts" / "merge_via_pr.sh").read_text(encoding="utf-8")
    pat = re.search(r"AUTO_PATHS:-'(.*?)'", sh).group(1)
    assert re.search(pat, "data/human_game_names.json")
    yml = (ROOT / ".github" / "workflows" / "human-games.yml").read_text(encoding="utf-8")
    assert yml.count("data/human_game_names.json") == yml.count("git add data/human_games.jsonl")
