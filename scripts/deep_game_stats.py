"""データページ（docs/stats.html）用: シャラクソンヌ同士の自己対戦（scripts/deep_selfplay.mjs）の記録を、
collect_game_stats.py と同じ形（1手ごとの得点の見込み・得点の内訳つき）に並べ直す。

    python scripts/deep_game_stats.py runs/r035-sp-*/sp*.jsonl --out runs/stats_deep/selfplay.jsonl

自己対戦は学習用なので、最初の12手は訪問数に比例してばらつかせ、根には Dirichlet ノイズを入れている
（AlphaZero と同じ）。1局ごとに山札が違うので「山札の運」（同じ山札を2回）は測れない。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from collect_game_stats import record_game

from carcassonne.state import Move, State


def convert(g: dict) -> dict:
    st = State(g["deck"])
    it = iter(g["moves"])

    def choose(s: State) -> Move:
        x, y, ti, vi, piece = next(it)
        if s.current != ti:
            raise ValueError(f"seed {g['seed']}: タイルが記録と合わない")
        return Move(x, y, vi, piece)

    rec = record_game(st, choose)
    if rec["scores"] != g["scores"]:
        raise ValueError(f"seed {g['seed']}: 得点が記録と合わない {rec['scores']} != {g['scores']}")
    return {
        "seed": g["seed"],
        "play": 0,
        "komi": 0,
        "tiles": len(g["deck"]),
        "model": g.get("model"),
        **rec,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    seen, n = set(), 0
    with out.open("w", encoding="utf-8") as f:
        for path in args.inputs:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                g = json.loads(line)
                if g["seed"] in seen:  # 同じ山札を2回指していたら1つだけ
                    continue
                seen.add(g["seed"])
                f.write(json.dumps(convert(g), separators=(",", ":")) + "\n")
                n += 1
    print(f"{n} games -> {out}")


if __name__ == "__main__":
    main()
