"""次の一手クイズ（data/puzzles.json）の答えを、いまの最新AI（チャンピオン）で確かめ直す。

    py scripts/recheck_puzzles.py            # 全問を解析し直して data/puzzles.json を書き換える
    py scripts/recheck_puzzles.py --only s0t48

各問の局面を、問題を作ったときと同じ深い探索（12000回×5・4決定化・10手のロールアウト）で
最新AIに解析させ、選択肢ごとの「AIの予想点差」を書き直す。
最新AIが選択肢の中で一番よいとした手が、問題の正解（options の先頭）と違う問題は
`disputed` を付けて公開ページから外す（解説が正解の手を前提に書かれているため）。
付けた問題は人が見直し、解説を書き直すか差し替える。

食い違いを出したAIの名前は `disputes` に残す。違う世代のAI 2つ以上（RETIRE_AFTER）で食い違った問題は、
正解と次点の差がAIの世代で入れ替わる程度しかない（教材として答えが定まらない）ので、`retired` を付けて
以後は確かめ直さず、ページにも出さない。s7t11 が世代ごとに外れては戻り、同じ知らせの Issue が
開いては閉じるのを3回くり返した（2026-11-12・15・18）ための仕組み。戻すときは `retired` を消す。

終盤編の問題（"exact": true）は、AIではなく終局までの読み切り（`endgame.solve`）で各選択肢の勝つ確率を
計算し直す。答えはAIの強さに依らないが、ルールやエンジンを変えたときの確かめになる。
`"obj": "diff"` の問題（勝ち負けが動かない局面、R-020）は、勝つ確率の代わりに終局の点差の期待値（`diff`）で比べる。
"""

from __future__ import annotations

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from carcassonne.state import Move, State

SRC = ROOT / "data" / "puzzles.json"
RETIRE_AFTER = 2  # 違う世代のAIでこの回数食い違ったら、答えが定まらない問題として外す


def recheck(p: dict, sims: int = 12000) -> dict:
    from carcassonne.fast_mcts import FastMCTSAgent
    from carcassonne.puzzles import analyze
    from carcassonne.webplay import champion_eval_path

    st = State.new_game(p["seed"])
    for x, y, _ti, vi, piece in p["history"]:
        st.apply(Move(x, y, vi, piece))
    deep = FastMCTSAgent(n_sims=sims * 5, n_det=4, rollout_depth=10, eval_path=champion_eval_path())
    opts = analyze(deep, st, p["seed"] * 1000 + p["turn"] + 500)
    total = sum(o.visits for o in opts)
    by_move = {(o.move.x, o.move.y, o.move.variant, o.move.piece): o for o in opts}
    diffs, visits = [], []
    for o in p["options"]:
        hit = by_move.get(tuple(o["move"]))
        # 一度も探索されなかった手は「最悪の手」とみなす（点差は前の値を残す）
        diffs.append(round(hit.diff, 2) if hit else None)
        visits.append(round(hit.visits / total, 4) if hit else 0.0)
    scored = [(d if d is not None else -1e9, i) for i, d in enumerate(diffs)]
    top = max(scored, key=lambda t: (t[0], -t[1]))[1]  # 同点なら先頭（正解）の選択肢を優先
    m = opts[0].move
    top_move = (m.x, m.y, m.variant, m.piece)
    listed = any(tuple(o["move"]) == top_move for o in p["options"])
    return {
        "id": p["id"],
        "diffs": diffs,
        "visits": visits,
        # AIが一番よく選ぶ手が選択肢の外なら、「AIならどの手？」の答えも成り立たない
        "best_ok": top == 0 and listed,
        "top": top,
        "ai_top_listed": listed,
    }


def recheck_deep(p: dict, sims: int = 12800) -> dict:
    """シャラクソンヌ（docs/PLAY_DEEP.md）で解析し直す。AIの答えは訪問数が最多の手、選択肢ごとに
    根の値（手番側から見た [-1, 1]）を勝つ見込み（0〜1）に直して残す。一度も読まなかった手は None。"""
    from carcassonne.deep_agent import DeepAgent

    st = State.new_game(p["seed"])
    for x, y, _ti, vi, piece in p["history"]:
        st.apply(Move(x, y, vi, piece))
    agent = DeepAgent(sims=sims)
    try:
        opts = agent.analyze(st, p["seed"] * 1000 + p["turn"] + 500)
    finally:
        agent.close()
    total = sum(o.visits for o in opts) or 1
    by_move = {tuple(o.move): o for o in opts}
    wins, visits = [], []
    for o in p["options"]:
        hit = by_move.get(tuple(o["move"]))
        ok = hit is not None and hit.visits > 0
        wins.append(round((hit.q + 1) / 2, 4) if ok else None)
        visits.append(round(hit.visits / total, 4) if ok else 0.0)
    top = max(range(len(visits)), key=lambda i: (visits[i], -i))  # 同じなら先頭（正解）を優先
    listed = bool(opts) and any(tuple(o["move"]) == tuple(opts[0].move) for o in p["options"])
    return {
        "id": p["id"],
        "ai_wins": wins,
        "visits": visits,
        "best_ok": top == 0 and listed,
        "top": top,
        "ai_top_listed": listed,
    }


def recheck_exact(p: dict) -> dict:
    """終盤編の問題を読み切り直す（各選択肢の勝つ確率。正解＝先頭の選択肢が最大のままか）。

    "obj": "diff" の問題は、終局の点差の期待値（diffs）で比べる。勝つ確率（wins）はどちらでも書き直す。"""
    import endgame_quiz

    from carcassonne.webplay import make_agent

    fast = make_agent("strong").fast
    S = endgame_quiz.fast_state(fast, p)
    moves = [
        [x, y, p["current"], vi, piece] for x, y, vi, piece in (o["move"] for o in p["options"])
    ]
    wins = [round(endgame_quiz.exact_value(fast, S, m, "win"), 6) for m in moves]
    out = {"id": p["id"], "wins": wins}
    vals = wins
    if p.get("obj") == "diff":
        vals = out["diffs"] = [
            round(endgame_quiz.exact_value(fast, S, m, "diff"), 6) for m in moves
        ]
    top = max(range(len(vals)), key=lambda i: (vals[i], -i))
    out["best_ok"] = top == 0 and all(v < vals[0] for v in vals[1:])
    out["top"] = top
    return out


def reason(r: dict) -> str:
    """正解が成り立たなくなった理由（選択肢の中の点差と、AIが一番よく選ぶ手の両方を見る）。"""
    out = []
    if r["top"] != 0:
        what = "訪問数" if "ai_wins" in r else "点差"
        out.append(f"選択肢{r['top'] + 1}の{what}が最大")
    if not r.get("ai_top_listed", True):
        out.append("一番よく選ぶ手は選択肢の外")
    return "、".join(out)


def mark_disputed(p: dict, ai_name: str, text: str) -> bool:
    """食い違いを記録する。違う世代で RETIRE_AFTER 回目なら外して（retired）True を返す。"""
    seen = p.setdefault("disputes", [])
    if ai_name and ai_name not in seen:
        seen.append(ai_name)
    if len(seen) >= RETIRE_AFTER:
        p.pop("disputed", None)
        p["retired"] = f"{'・'.join(seen)} で答えが入れ替わった（{text}）"
        return True
    p["disputed"] = text
    return False


def apply_results(puzzles: list[dict], results: list[dict], ai: dict) -> list[str]:
    """解析結果を問題に書き込み、正解が変わった問題（人の見直しが要るもの）の id を返す。

    違う世代で何度も食い違った問題は retired を付けて外し、返す一覧には入れない。"""
    res = {r["id"]: r for r in results}
    bad = []
    for p in puzzles:
        r = res.get(p["id"])
        if r is None:
            continue
        if "wins" in r:  # 終盤編（読み切り）
            for o, w in zip(p["options"], r["wins"]):
                o["win"] = w
            for o, d in zip(p["options"], r.get("diffs", [])):
                o["diff"] = d
            p["checked_by"] = {"name": "読み切り", "date": ai.get("date")}
            if r["best_ok"]:
                p.pop("disputed", None)
            else:
                # 読み切りは世代に依らないので、外さず人に見直してもらう
                what = "終局の点差" if "diffs" in r else "勝つ確率"
                p["disputed"] = f"読み切り: 選択肢{r['top'] + 1}の{what}が最大"
                bad.append(p["id"])
            continue
        if "ai_wins" in r:  # シャラクソンヌ（点差ではなく勝つ見込みを出す）
            for o, w, v in zip(p["options"], r["ai_wins"], r["visits"]):
                o["ai_win"] = w
                o["visits"] = v
        else:
            for o, d, v in zip(p["options"], r["diffs"], r["visits"]):
                if d is not None:
                    o["diff"] = d
                o["visits"] = v
        p["checked_by"] = {"name": ai["name"], "date": ai.get("date")}
        if r["best_ok"]:
            p.pop("disputed", None)
        elif not mark_disputed(p, ai["name"], f"{ai['name']}: {reason(r)}"):
            bad.append(p["id"])
    return bad


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--src", default=str(SRC))
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--sims", type=int, default=12000)
    ap.add_argument(
        "--deep",
        action="store_true",
        help="シャラクソンヌで確かめる（--sims は探索の回数、既定 12800）",
    )
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    from carcassonne.webplay import content_ai

    ai = content_ai()
    deep = args.deep or ai.get("kind") == "deep"
    sims = args.sims if args.sims != 12000 or not deep else 12800
    src = Path(args.src)
    puzzles = json.loads(src.read_text(encoding="utf-8"))
    # 外した問題（retired）は確かめ直さない
    todo = [p for p in puzzles if not p.get("retired") and (not args.only or p["id"] in args.only)]
    with Pool(args.workers) as pool:
        fn = recheck_deep if deep else recheck
        results = pool.starmap(fn, [(p, sims) for p in todo if not p.get("exact")])
        results += pool.map(recheck_exact, [p for p in todo if p.get("exact")])
    for r in results:
        if "wins" in r:
            vals = f"点差 {r['diffs']}" if "diffs" in r else f"勝つ確率 {r['wins']}"
            print(f"{r['id']}: {'OK' if r['best_ok'] else 'NG'} {vals}（読み切り）", flush=True)
            continue
        mark = "OK" if r["best_ok"] else f"NG（{reason(r)}）"
        extra = "" if r["ai_top_listed"] else "（AIの一番手は選択肢の外）"
        vals = f"勝つ見込み {r['ai_wins']}" if "ai_wins" in r else f"点差 {r['diffs']}"
        print(f"{r['id']}: {mark} {vals} 訪問 {r['visits']}{extra}", flush=True)
    bad = apply_results(puzzles, results, ai)
    src.write_text(json.dumps(puzzles, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{ai['name']} で {len(results)} 問を確かめた。正解が変わった問題: {bad or 'なし'}")
    gone = [p["id"] for p in puzzles if p.get("retired")]
    if gone:
        print(f"外している問題（世代で答えが入れ替わる）: {gone}")


if __name__ == "__main__":
    main()
