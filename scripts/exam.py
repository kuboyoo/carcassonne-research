"""カルカソンヌ模試: 全員が同じ局面の問題を解き、AIの最善手との損で採点して全国順位を出す（R-043）。

    py scripts/exam.py [build]            # data/exam/*.json から docs/exam/<id>.html と docs/exam/index.html（最新の回）を作る
    py scripts/exam.py count exam1        # 受付中の受験者数だけ（X の途中経過用。Actions の exam-count.yml）
    py scripts/exam.py score exam1        # 締め切った回の答えを Google フォームの表から集めて採点する（--csv で手元の表）

問題は data/exam/<id>.json の "puzzles"（局面は data/puzzles.json と同じ形、"moves" は置けるすべての手と
AIの予想点差 diff。scripts/exam_eval.py が作る）。答える人は対戦ページと同じくタイルを置いて回し、ミープルを置く。
受付中のページには答え（diff・解説）を入れない（ページの中身を見ても答えが分からないように）。
締め切ったあと score が data/exam/<id>_results.json を書き、build し直すと答え・解説・全国順位が出る。
答えは棋譜と同じ Google フォーム（data/human_games_form.json）で受け取る。行の先頭が {"exam" のものが模試の答えで、
棋譜の取り込み（human_games.ingest_rows）は数えずに飛ばす。日本語だけのページ（i18n の LOC には入れない）。
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from i18n import SITE

from carcassonne import human_games as hg
from carcassonne.webplay import tile_library

EXAM_DIR = ROOT / "data" / "exam"
OUT_DIR = ROOT / "docs" / "exam"
FORM = ROOT / "data" / "human_games_form.json"
QUIZ = ROOT / "web" / "quiz_template.html"
TEMPLATE = ROOT / "web" / "exam_template.html"
# 採点（satou 2026-12-07）: 置けるすべての手をAIが評価した予想点差（scripts/exam_eval.py）で、一番の手との差が
# 1点未満なら正解10点、3点未満は5点、6点未満は2点、それより大きい差は0点。1問10点、10問で100点満点。
# 問題は、正解と2番目にいい手の差が大きい（はっきりした）局面だけを選ぶ（data/exam/<id>.json に入れるとき）。
POINTS = ((1.0, 10), (3.0, 5), (6.0, 2))
# 合計点のランク（下限, 名前）
GRADES = ((90, "S"), (70, "A"), (50, "B"), (0, "C"))
BOARD_KEYS = (
    "id", "turn", "deck_left", "player", "scores", "supply", "current", "remaining", "board", "meeples",
)  # fmt: skip


def points_for(loss: float) -> int:
    return next((pts for lim, pts in POINTS if loss < lim), 0)


def grade(points: int) -> str:
    return next(g for lim, g in GRADES if points >= lim)


def opt_key(move) -> str:
    """選択肢の手の文字列（ページの optKey と同じ。ミープルを置かない手は n）。"""
    return ",".join("n" if v is None else str(v) for v in move)


def load_exam(exam_id: str) -> dict:
    return json.loads((EXAM_DIR / f"{exam_id}.json").read_text(encoding="utf-8"))


def exams() -> list[dict]:
    out = [
        json.loads(f.read_text(encoding="utf-8"))
        for f in sorted(EXAM_DIR.glob("*.json"))
        if not f.stem.endswith("_results")
    ]
    return sorted(out, key=lambda e: e["open"])


def move_scores(p: dict) -> dict[str, dict]:
    """置けるすべての手（"moves"、予想点差 diff 付き）の {手の文字列: {points, loss}}。"""
    best = max(m["diff"] for m in p["moves"])
    out = {}
    for m in p["moves"]:
        loss = round(best - m["diff"], 1)
        out[opt_key(m["move"])] = {"points": points_for(loss), "loss": loss}
    return out


def best_move(p: dict) -> list:
    return max(p["moves"], key=lambda m: m["diff"])["move"]


def page_data(exam: dict, results: dict | None) -> dict:
    puzzles = []
    for p in exam["puzzles"]:
        q = {k: p[k] for k in BOARD_KEYS}
        q["moves"] = [m["move"] for m in p["moves"]]  # 置ける手（受付中も要る。評価は入れない）
        if results is not None:
            sc = move_scores(p)
            share = results["share"].get(p["id"], {})
            n = max(1, results["answered"].get(p["id"], 0))
            for k, v in sc.items():
                v["share"] = round(100 * share.get(k, 0) / n)
            q["scores_of"] = sc
            q["best"] = best_move(p)
            q.update({k: p[k] for k in ("title", "explain", "lesson")})
        puzzles.append(q)
    form = json.loads(FORM.read_text(encoding="utf-8"))
    return {
        # 紹介動画（任意）: from より前は非公開なので、ページは from を過ぎてからリンクを出す
        # results_at（任意）: X などで告知した結果発表の時刻。採点が早く済んでも、ページはこの時刻まで結果を出さない
        "exam": {
            k: exam[k] for k in ("id", "title", "open", "close", "results_at", "video") if k in exam
        },
        "tiles": tile_library(),
        "puzzles": puzzles,
        "results": results,
        "form": {"url": form["form"], "entry": form["entry"]},
        "grades": [list(g) for g in GRADES],
        "ng_en": list(hg.NG_EN),
        "ng_ja": list(hg.NG_JA),
    }


def quiz_parts() -> tuple[str, str]:
    """次の一手クイズのテンプレートから、見た目（CSS）と盤面の描き方（JS）を取り出す（同じ絵で描くため）。"""
    q = QUIZ.read_text(encoding="utf-8")
    css = q[q.index("<style>") + len("<style>") : q.index("</style>")]
    css = css.replace("__SITE_NAV_CSS__", "")
    a, b = "// ---------- タイル描画", "// ---------- 盤面"
    return css, q[q.index(a) : q.index(b)]


def build_page(exam: dict, url: str) -> str:
    rf = EXAM_DIR / f"{exam['id']}_results.json"
    results = json.loads(rf.read_text(encoding="utf-8")) if rf.exists() else None
    css, draw = quiz_parts()
    blob = json.dumps(page_data(exam, results), ensure_ascii=False, separators=(",", ":"))
    body = TEMPLATE.read_text(encoding="utf-8")
    body = body.replace("__QUIZ_CSS__", css).replace("__DRAW_JS__", draw)
    body = body.replace("__TITLE__", html.escape(exam["title"])).replace(
        "__DESC__", html.escape(exam["desc"])
    )
    body = body.replace("__URL__", url).replace("__SITE__", SITE)
    body = body.replace("__TILE_ART__", (ROOT / "web" / "tile_art.js").read_text(encoding="utf-8"))
    body = body.replace("__EXAM_DATA__", blob.replace("</", "<\\/"))
    head, rest = body.split("</style>", 1)
    return (
        '<!doctype html>\n<html lang="ja">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<link rel="canonical" href="{url}">\n'
        + head
        + "</style>\n</head>\n<body>"
        + rest
        + "</body>\n</html>\n"
    )


# 日本語のトップと次の一手クイズに出す案内（模試は日本語だけなので、各言語の組み立て（i18n）の外で
# 書き出し後に差し込む。exam.py は build_pages.py で build_hubs.py・build_puzzles.py の後に動く）
BANNER_PAGES = {"index.html": "exam/", "learn/quiz.html": "../exam/"}
B0, B1 = "<!--exam-banner-->", "<!--/exam-banner-->"


def jst(s: str) -> str:
    t = parse_time(s)
    return f"{t.month}/{t.day}（{'月火水木金土日'[t.weekday()]}）{t.hour}:{t.minute:02d}"


def banner_html(exam: dict, href: str) -> str:
    done = (EXAM_DIR / f"{exam['id']}_results.json").exists()
    at = exam.get("results_at")
    if done:
        when = f"（{jst(at)}〜）" if at else ""
        text = f"結果発表{when}！ {exam['title']}の全国順位と解説"
    else:
        text = f"{exam['title']} 受付 {jst(exam['open'])}〜{jst(exam['close'])}（日本時間）"
        if at:
            text += f"・結果発表 {jst(at)}"
    return (
        f'{B0}<p style="margin:10px auto;max-width:1180px;padding:0 16px"><a href="{href}" '
        'style="display:block;padding:10px 14px;border:2px solid #d99a1e;border-radius:10px;'
        'font-weight:700;text-decoration:none;color:inherit">📝 '
        f'{html.escape(text)} <span style="text-decoration:underline">受験する</span></a></p>{B1}'
    ).replace("受験する", "結果を見る" if done else "受験する")


def put_banner(page: Path, block: str) -> None:
    if not page.exists():
        return
    h = page.read_text(encoding="utf-8")
    if B0 in h:
        h = h[: h.index(B0)] + h[h.index(B1) + len(B1) :]
    i = h.find('<nav class="site"')
    if i >= 0:
        j = h.index("</nav>", i) + len("</nav>")
        h = h[:j] + block + h[j:]
    page.write_text(h, encoding="utf-8")


def cmd_build(_a) -> int:
    all_ = exams()
    if all_:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
    for e in all_:
        (OUT_DIR / f"{e['id']}.html").write_text(
            build_page(e, f"{SITE}exam/{e['id']}.html"), encoding="utf-8"
        )
    if all_:  # 一番新しい回を docs/exam/ の入口にする（告知に貼る URL を回ごとに変えなくてよい）
        (OUT_DIR / "index.html").write_text(build_page(all_[-1], f"{SITE}exam/"), encoding="utf-8")
        for page, href in BANNER_PAGES.items():
            put_banner(ROOT / "docs" / page, banner_html(all_[-1], href))
    print(f"{len(all_)} 回分の模試を {OUT_DIR} に書き出しました")
    return 0


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s)


def score(exam: dict, rows: list[tuple[str, str]]) -> dict:
    """フォームの回答から、この回の受付時間内の答えを1人1回（同じ client の最初の1回）だけ採点する。"""
    opts = {p["id"]: {k: v["points"] for k, v in move_scores(p).items()} for p in exam["puzzles"]}
    t0, t1 = parse_time(exam["open"]), parse_time(exam["close"])
    seen, entries = set(), []
    share: dict[str, dict[str, int]] = {pid: {} for pid in opts}
    answered = dict.fromkeys(opts, 0)
    for stamp, text in rows:
        if not hg.is_exam(text):
            continue
        t = hg.parse_form_time(stamp)
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            continue
        if obj.get("exam") != exam["id"] or t is None or not (t0 <= t <= t1):
            continue
        client = str(obj.get("client", ""))[:20]
        if not client or client in seen:
            continue
        seen.add(client)
        ans = obj.get("answers") if isinstance(obj.get("answers"), dict) else {}
        pts = 0
        for pid, table in opts.items():
            k = ans.get(pid)
            if isinstance(k, str) and k in table:  # 置けない手（書き換えられた答え）は0点で数えない
                pts += table[k]
                share[pid][k] = share[pid].get(k, 0) + 1
                answered[pid] += 1
        entries.append({"client": client, "name": hg.clean_name(obj.get("name")) or "", "points": pts,
                        "grade": grade(pts)})  # fmt: skip
    entries.sort(key=lambda e: -e["points"])
    for i, e in enumerate(entries):  # 同じ点数は同じ順位（1, 2, 2, 4 …）
        e["rank"] = (
            entries[i - 1]["rank"] if i and entries[i - 1]["points"] == e["points"] else i + 1
        )
    mean = round(sum(e["points"] for e in entries) / len(entries), 1) if entries else 0
    grades = {g: sum(e["grade"] == g for e in entries) for _, g in GRADES}
    return {"count": len(entries), "mean": mean, "grades": grades, "ranking": entries,
            "answered": answered, "share": share}  # fmt: skip


def cmd_score(a) -> int:
    exam = load_exam(a.exam)
    if a.csv:
        text = Path(a.csv).read_text(encoding="utf-8-sig")
    else:
        import urllib.request

        url = json.loads(FORM.read_text(encoding="utf-8"))["csv"]
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8-sig")
    res = score(exam, hg.form_rows(text))
    out = EXAM_DIR / f"{exam['id']}_results.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{exam['id']}: {res['count']}人・平均 {res['mean']}点 → {out}")
    return 0


def cmd_count(a) -> int:
    """受付中の途中経過（X の「残り◯日・◯人が受験」用）: 受験した人数だけを出す。答えや点数は出さない。

    フォームの公開表は Claude のクラウドからは開けないので、Actions（exam-count.yml）で動かして要約に出す。"""
    exam = load_exam(a.exam)
    if a.csv:
        text = Path(a.csv).read_text(encoding="utf-8-sig")
    else:
        import urllib.request

        url = json.loads(FORM.read_text(encoding="utf-8"))["csv"]
        with urllib.request.urlopen(url, timeout=60) as r:
            text = r.read().decode("utf-8-sig")
    out = {"exam": exam["id"], "count": score(exam, hg.form_rows(text))["count"],
           "at": datetime.now(UTC).isoformat(timespec="seconds"), "close": exam["close"]}  # fmt: skip
    print(json.dumps(out, ensure_ascii=False))
    if a.result:
        Path(a.result).write_text(json.dumps(out, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("build")
    s = sub.add_parser("score")
    s.add_argument("exam")
    s.add_argument("--csv", help="フォームの回答の表（CSV）。無ければ公開の表を読む")
    c = sub.add_parser("count")
    c.add_argument("exam")
    c.add_argument("--csv", help="フォームの回答の表（CSV）。無ければ公開の表を読む")
    c.add_argument("--result", help="人数を書く JSON")
    a = ap.parse_args()
    return {"build": cmd_build, "score": cmd_score, "count": cmd_count}[a.cmd or "build"](
        a
    )  # 引数なしは build（build_pages.py から）


if __name__ == "__main__":
    raise SystemExit(main())
