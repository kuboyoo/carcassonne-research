"""カルカソンヌ模試（R-043）の選択肢を、AIの評価で「はっきり順番がつく」ように選び直す。

    py scripts/exam_options.py --src cands.jsonl --out exam_cands.json [--only s278t4 ...]

make_puzzles.py の候補は「最善手＋AIがよく検討した手」なので、正解以外がほぼ同じ評価で並びやすい。
模試は順番で採点する（1番10点・2番5点・3番2点・4番0点、scripts/exam.py）ので、局面を深い探索
（make_puzzles.py と同じ 12000回×5・4決定化）で解析し直し、最善手から予想点差が GAP 点以上ずつ
下がる手を順に選ぶ（同じ段の中では訪問の多い＝AIがよく検討した手）。最善手と次の手の差は FIRST 点以上。
"""

from __future__ import annotations

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from carcassonne.fast_mcts import FastMCTSAgent
from carcassonne.puzzles import analyze, move_facts
from carcassonne.state import Move, State
from carcassonne.webplay import champion_eval_path

GAP = 1.5  # 選択肢どうしの予想点差の差の下限
FIRST = 2.5  # 正解と2番目の差の下限
MIN_SHARE = 0.005  # これより訪問の少ない手は評価がぶれるので使わない


def tiered(opts, k: int = 4):
    total = sum(o.visits for o in opts)
    good = [o for o in opts if o.visits >= MIN_SHARE * total]
    best = max(good, key=lambda o: o.visits)
    if any(o.diff > best.diff for o in good if o.visits >= 0.05 * total):
        return []  # よく検討した手の中に最善手より評価の高い手がある（答えが定まらない）
    chosen = [best]
    rest = sorted((o for o in good if o is not best), key=lambda o: -o.diff)
    while len(chosen) < k:
        need = FIRST if len(chosen) == 1 else GAP
        tier = [o for o in rest if chosen[-1].diff - o.diff >= need]
        if not tier:
            break
        top = tier[0].diff  # 同じ段（top から GAP 未満）の中で一番よく検討された手
        pick = max((o for o in tier if top - o.diff < GAP), key=lambda o: o.visits)
        chosen.append(pick)
    return chosen


def run(p: dict, sims: int) -> dict | None:
    agent = FastMCTSAgent(
        n_sims=sims * 5, n_det=4, rollout_depth=10, eval_path=champion_eval_path()
    )
    st = State.new_game(p["seed"])
    for x, y, _ti, vi, piece in p["history"]:
        st.apply(Move(x, y, vi, piece))
    opts = analyze(agent, st, p["seed"] * 1000 + p["turn"] + 700)
    chosen = tiered(opts)
    total = sum(o.visits for o in opts)
    print(p["id"], [round(o.diff, 1) for o in chosen], flush=True)
    if len(chosen) < 3:
        return None
    q = {k: v for k, v in p.items() if k != "options"}
    q["options"] = [
        {"move": list(o.move), "visits": round(o.visits / total, 4), "diff": round(o.diff, 2),
         "facts": move_facts(st, o.move)}
        for o in chosen
    ]  # fmt: skip
    return q


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--sims", type=int, default=12000)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    cands = []
    for f in a.src:
        text = Path(f).read_text(encoding="utf-8")
        cands += (
            json.loads(text)
            if f.endswith(".json")
            else [json.loads(x) for x in text.splitlines() if x]
        )
    cands = [p for p in cands if not a.only or p["id"] in a.only]
    with Pool(a.workers) as pool:
        out = [q for q in pool.starmap(run, [(p, a.sims) for p in cands]) if q]
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} / {len(cands)} 局面で3つ以上の段の選択肢が取れた → {a.out}")


if __name__ == "__main__":
    main()
