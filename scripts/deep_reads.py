"""1局の各手の「手の前」と「手のあと」の勝率を、対戦ページの「読み」と同じやり方でシャラクソンヌの網から出す。

対戦ページの悪手・疑問手（勝率が15%・8%以上下がった手）と同じ数字にするため、探索はせず網を1回通す:
  net0   = 手の前（手番側がタイルを引いた局面）の先手の勝率
  after0 = 手の直後の先手の勝率（次に引くタイルの全種類で、山札の残り枚数で平均。引きの運を混ぜない）
`scripts/explain_game.py --annot` に deep_annotate.py の出力と一緒に渡す。網は onnxruntime-node なので Actions で動かす:
    npm i --no-save --ignore-scripts onnxruntime-node@1.22.0 && \\
    python scripts/deep_reads.py 棋譜.json --out $RESEARCH_OUT/reads.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from carcassonne.deep_agent import DeepAgent
from carcassonne.state import Move, State


def reads(rec: dict, agent: DeepAgent):
    st = State(list(rec["deck"]))
    for k, (x, y, v, p) in enumerate(rec["moves"], 1):
        before = agent.read(st)["now"]
        st.apply(Move(x, y, v, None if p < 0 else p))
        after = agent.read(st)["after"]
        yield {"ply": k, "net0": before, "after0": after}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("record")
    ap.add_argument("--out", required=True)
    ap.add_argument("--fake", action="store_true", help="網の代わりに一様な方策・価値0（テスト用）")
    args = ap.parse_args()
    rec = json.loads(Path(args.record).read_text(encoding="utf-8"))
    agent = DeepAgent(fake=args.fake or None)
    try:
        with Path(args.out).open("w", encoding="utf-8") as f:
            for row in reads(rec, agent):
                f.write(json.dumps(row) + "\n")
                f.flush()
                print(row, flush=True)
    finally:
        agent.close()


if __name__ == "__main__":
    main()
