"""カルカソンヌ模試（R-043）: 問題の局面で置けるすべての手を、AIで評価する（自由に置いて答える形式のため）。

    py scripts/exam_eval.py --src cands.json --out evals.json [--only s278t4 ...] [--sims 3000]

置けるマス・向きごとに、根をその置き方だけに絞った探索（4決定化・10手のロールアウト、make_puzzles.py の
深い探索と同じ形）を回し、ミープルの置き方ごとの予想点差（最終的な点差、手番の側から）を出す。
根を絞るので、どの置き方にも同じだけ探索が入る（ふつうの探索では悪い手はほとんど読まれず値がぶれる）。
出力は局面ごとに {"id", "moves": [{"move": [x, y, 向き, 断片|null], "diff", "visits", "facts"}]}（diff の高い順）。
"""

from __future__ import annotations

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from carcassonne.fast import C0, G
from carcassonne.fast_mcts import FastMCTSAgent
from carcassonne.puzzles import analyze, move_facts
from carcassonne.state import Move, State
from carcassonne.webplay import champion_eval_path


def evaluate(p: dict, sims: int) -> dict:
    agent = FastMCTSAgent(n_sims=sims, n_det=4, rollout_depth=10, eval_path=champion_eval_path())
    st = State.new_game(p["seed"])
    for x, y, _ti, vi, piece in p["history"]:
        st.apply(Move(x, y, vi, piece))
    base = int(agent.fast.T[11][st.current])
    places = sorted({(m.x, m.y, m.variant) for m in st.legal_moves()})
    legal = {tuple(m) for m in st.legal_moves()}
    moves = []
    for x, y, v in places:
        code = ((x + C0) * G + (y + C0)) * 256 + base + v
        agent.root_allow = lambda S, c=code: np.array([c], np.int64)
        for o in analyze(agent, st, p["seed"] * 1000 + p["turn"] + 900):
            if tuple(o.move) in legal and o.move[:3] == (x, y, v):
                moves.append({"move": list(o.move), "diff": round(o.diff, 2), "visits": o.visits,
                              "facts": move_facts(st, o.move)})  # fmt: skip
    moves.sort(key=lambda m: -m["diff"])
    print(
        p["id"], len(places), "置き方", len(moves), "手", [m["diff"] for m in moves[:4]], flush=True
    )
    return {"id": p["id"], "moves": moves}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--sims", type=int, default=3000)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--shard", default="", help="i/n なら i 番目（0始まり）の1/nだけ")
    a = ap.parse_args()
    cands = json.loads(Path(a.src).read_text(encoding="utf-8"))
    cands = [p for p in cands if not a.only or p["id"] in a.only]
    if a.shard:
        i, n = map(int, a.shard.split("/"))
        cands = cands[i::n]
    with Pool(a.workers) as pool:
        out = pool.starmap(evaluate, [(p, a.sims) for p in cands])
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
