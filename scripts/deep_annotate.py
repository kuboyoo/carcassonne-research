"""1局の棋譜を、シャラクソンヌ（docs/PLAY_DEEP.md）で1手ずつ深く調べる（解説動画・名局の解説メモ用）。

各手の直前の局面を対戦ページと同じ探索（既定 3200回）で調べ、次を1行の JSON にして書く:
  ply（1始まり）・手番・タイル・実際の手・先手の勝率（根の値）・候補手の上位（訪問数・Q・点差に直した値）・
  実際の手の順位と「最善より何点の損か」・その手で入った点と得点の推移。

棋譜は対戦ページの形（v:1、data/showcase/*.json や再生リンク #rec=… の中身）。
網は onnxruntime-node（外から持ち込むライブラリ）なので Actions（research-run.yml）で動かす:
    npm i --no-save --ignore-scripts onnxruntime-node@1.22.0 && \\
    python scripts/deep_annotate.py data/showcase/seed9.json --out $RESEARCH_OUT/seed9.jsonl
テストは CARCASSONNE_DEEP_FAKE=1（一様な方策・価値0）で動く。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from carcassonne.deep_agent import DeepAgent
from carcassonne.state import Move, State

SCALE = 30.0  # Q → 点差（対戦ページの analyze と同じ 30·atanh(Q)）
TOP = 6


def to_points(q: float) -> float:
    q = max(-0.999, min(0.999, q))
    return SCALE * math.atanh(q)


def annotate(rec: dict, agent: DeepAgent, sims: int, top: int = TOP):
    st = State(list(rec["deck"]))
    for k, (x, y, v, p) in enumerate(rec["moves"], 1):
        played = Move(x, y, v, None if p < 0 else p)
        me = st.player
        t0 = time.time()
        res = agent.ask(st, seed=1000 + k, sims=sims)
        opts = [
            {"move": o["move"], "visits": int(o["visits"]), "q": float(o["q"])}
            for o in res["options"]
        ]
        for o in opts:
            o["pts"] = round(to_points(o["q"]), 1)
        key = [played.x, played.y, played.variant, played.piece]
        rank = next((i + 1 for i, o in enumerate(opts) if o["move"] == key), None)
        value = res.get("value")
        best = opts[0] if opts else None
        mine = opts[rank - 1] if rank else None
        before = list(st.scores)
        tile = st.ts.types[st.current].id
        st.apply(played)
        yield {
            "ply": k,
            "player": me,
            "tile": tile,
            "move": key,
            "value": value,  # 手番側から見た [-1, 1]
            "win0": None
            if value is None
            else round((1 + value) / 2 if me == 0 else (1 - value) / 2, 4),
            "rank": rank,
            "n_options": len(opts),
            "loss": round(max(0.0, best["pts"] - mine["pts"]), 1) if best and mine else None,
            "top": opts[:top],
            "sims": res.get("sims"),
            "scored": [st.scores[0] - before[0], st.scores[1] - before[1]],
            "scores": list(st.scores),
            "projected": list(st.projected_scores()),
            "sec": round(time.time() - t0, 1),
        }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("record", help="棋譜の JSON ファイル（対戦ページの形 v:1）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sims", type=int, default=3200)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--fake", action="store_true", help="網の代わりに一様な方策・価値0（テスト用）")
    args = ap.parse_args()
    rec = json.loads(Path(args.record).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    agent = DeepAgent(sims=args.sims, threads=args.threads, fake=args.fake or None)
    try:
        with out.open("w", encoding="utf-8") as f:
            for row in annotate(rec, agent, args.sims):
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                print(
                    f"{row['ply']}/{len(rec['moves'])} win0={row['win0']} rank={row['rank']} "
                    f"loss={row['loss']} {row['sec']}s",
                    flush=True,
                )
    finally:
        agent.close()


if __name__ == "__main__":
    main()
