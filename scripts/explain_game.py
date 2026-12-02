"""1局を一手ずつ解説するための「事実の表」を作る（解説動画・解説メモ用）。

棋譜（対戦ページの形 v:1）と、`scripts/deep_annotate.py` が書いたシャラクソンヌの調べ（JSONL）から、
各手について次を1行の JSON にまとめる:
  - 実際の手: タイル・置いた場所・つないだ／閉じた地物（都市・道・草原・修道院）・ミープルを置いた地物・入った点
  - AIの第1候補（実際の手と違うとき）: 同じ形の説明と、点差に直した評価の差
  - 勝率: 手の前（根の値）と、手のあと（次の手番の根の値）、悪手・疑問手（対戦ページと同じ 15%・8%）
  - 得点・終局時の見込み点・手元のミープル
解説の文は人（や AI）がこの表を見て書く。数字はここから引用し、手で計算しない。

    python scripts/explain_game.py 棋譜.json --annot 調べ.jsonl --out 事実.jsonl [--md 事実.md]
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from carcassonne.state import AROUND, DIRS, Move, State
from carcassonne.tiles import CITY, FIELD, MONASTERY, ROAD

PLAY_URL = "https://satou-aaaaa.github.io/carcassonne-research/play.html"
KIND = {CITY: "都市", ROAD: "道", FIELD: "草原", MONASTERY: "修道院"}
SIDE = ("上", "右", "下", "左")
# 対戦ページの悪手・疑問手（勝率の下がり幅、docs/play.html の JUDGES）
JUDGES = ((0.15, "悪手"), (0.08, "疑問手"))
TILE_JA = {
    "bent_road": "曲がった道",
    "chapel": "修道院",
    "chapel_with_road": "道つき修道院",
    "city_bottom_grass": "3辺都市",
    "city_bottom_grass_shield": "3辺都市（盾）",
    "city_bottom_road": "3辺都市＋道",
    "city_bottom_road_shield": "3辺都市＋道（盾）",
    "city_diagonal_top_left_road": "斜め都市＋曲がった道",
    "city_diagonal_top_left_shield_road": "斜め都市＋曲がった道（盾）",
    "city_diagonal_top_right": "斜め都市",
    "city_diagonal_top_right_shield": "斜め都市（盾）",
    "city_left_right": "向かい合う2つの都市の端",
    "city_narrow": "細い都市（通り抜け）",
    "city_narrow_shield": "細い都市（通り抜け・盾）",
    "city_top": "都市の端（1辺）",
    "city_top_crossroads": "都市の端＋三叉路",
    "city_top_right": "隣り合う2つの都市の端",
    "city_top_road_bend_left": "都市の端＋左へ曲がる道",
    "city_top_road_bend_right": "都市の端＋右へ曲がる道",
    "city_top_straight_road": "都市の端＋まっすぐな道",
    "crossroads": "十字路",
    "full_city_with_shield": "4辺都市（盾）",
    "straight_road": "まっすぐな道",
    "three_split_road": "三叉路",
}


def who(p: int, human: int) -> str:
    return "あなた" if p == human else "AI"


def rec_link(rec: dict, ply: int) -> str:
    raw = json.dumps(rec, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    b = base64.b64encode(raw).decode().replace("+", "-").replace("/", "_").rstrip("=")
    return f"{PLAY_URL}#rec={b}&ply={ply}"


def feature(st: State, root: int) -> dict:
    """根 root の地物の今の様子。"""
    k = st.kind[root]
    d: dict = {"kind": KIND[k], "meeples": list(st.meeples[root])}
    if k in (CITY, ROAD):
        d["tiles"] = len(st.tiles[root])
        d["open"] = st.open_ends[root]
        if k == CITY:
            d["shields"] = st.pennants[root]
    elif k == FIELD:
        cities = {st._find(c) for c in st.field_cities[root]}
        d["cities"] = len(cities)
        d["done_cities"] = sum(1 for c in cities if st.open_ends[c] == 0)
    return d


def _neighbor_roots(st: State, pos, v, pi: int) -> set[int]:
    """pos に v の向きで置いたとき、断片 pi がつながる既存の地物の根（置く前の盤で）。"""
    p = v.pieces[pi]
    out: set[int] = set()
    if p.kind in (CITY, ROAD):
        for s in p.sides:
            dx, dy = DIRS[s]
            npos = (pos[0] + dx, pos[1] + dy)
            nb = st.board.get(npos)
            if nb is None:
                continue
            nv = st.ts.types[nb[0]].variants[nb[1]]
            out.add(st._find(st.tile_nodes[npos][nv.side_piece[(s + 2) % 4]]))
    elif p.kind == FIELD:
        for hh in p.halves:
            s, h = divmod(hh, 2)
            dx, dy = DIRS[s]
            npos = (pos[0] + dx, pos[1] + dy)
            nb = st.board.get(npos)
            if nb is None:
                continue
            nv = st.ts.types[nb[0]].variants[nb[1]]
            fp = nv.half_piece[((s + 2) % 4) * 2 + (1 - h)]
            if fp is not None:
                out.add(st._find(st.tile_nodes[npos][fp]))
    return out


def piece_sides(p) -> str:
    """断片がタイルのどちら側か（都市・道は接する辺、草原は接する半辺の辺）。"""
    if p.kind in (CITY, ROAD):
        return "・".join(SIDE[x] for x in p.sides)
    if p.kind == FIELD:
        return "・".join(dict.fromkeys(SIDE[h // 2] for h in p.halves))
    return "中央"


def describe(st: State, move: Move, human: int) -> dict:
    """st（手番側が move を指す前の局面）で move を指したら何が起きるか。st は変えない。"""
    me = st.player
    ti = st.current
    v = st.ts.types[ti].variants[move.variant]
    pos = (move.x, move.y)
    joined = []
    for pi, p in enumerate(v.pieces):
        if p.kind == MONASTERY:
            continue
        roots = _neighbor_roots(st, pos, v, pi)
        olds = [feature(st, r) for r in roots]
        if any(sum(o["meeples"]) for o in olds) or (p.kind != FIELD and olds):
            joined.append({"piece": pi, "kind": KIND[p.kind], "before": olds})
    c = st.copy()
    c.history.append((move.x, move.y, ti, move.variant, move.piece))
    c._put_tile(pos, ti, move.variant)
    meeple = None
    if move.piece is not None:
        root = c._find(c.tile_nodes[pos][move.piece])
        c.meeples[root][me] += 1
        c.supply[me] -= 1
        meeple = feature(c, root)
    pieces = []
    for pi, p in enumerate(v.pieces):
        r = c._find(c.tile_nodes[pos][pi])
        f = feature(c, r)
        f["sides"] = [SIDE[s] for s in p.sides] if p.kind in (CITY, ROAD) else []
        pieces.append(f)
    closed = []
    for pi, p in enumerate(v.pieces):
        if p.kind in (CITY, ROAD):
            r = c._find(c.tile_nodes[pos][pi])
            if c.open_ends[r] == 0 and all(x.get("root") != r for x in closed):
                f = feature(c, r)
                n = f["tiles"]
                f["points"] = 2 * (n + f.get("shields", 0)) if p.kind == CITY else n
                f["root"] = r
                closed.append(f)
    monas = []
    for dx, dy in ((0, 0), *AROUND):
        mpos = (pos[0] + dx, pos[1] + dy)
        node = c.monasteries.get(mpos)
        if node is None:
            continue
        r = c._find(node)
        around = sum(1 for ex, ey in AROUND if (mpos[0] + ex, mpos[1] + ey) in c.board)
        monas.append({"at": list(mpos), "meeples": list(c.meeples[r]), "around": around})
    before = list(st.scores)
    c._score_after_placement(pos, v)
    for f in closed:
        f.pop("root", None)
        m = f["meeples"]
        top = max(m)
        f["to"] = [who(p, human) for p in (0, 1) if top and m[p] == top]
    return {
        "who": who(me, human),
        "tile": TILE_JA.get(st.ts.types[ti].id, st.ts.types[ti].id),
        "at": [move.x, move.y],
        "edges": "".join(v.edges),
        "meeple": None
        if move.piece is None
        else {
            **meeple,
            "on": KIND[v.pieces[move.piece].kind],
            "side": piece_sides(v.pieces[move.piece]),
        },
        "joined": joined,
        "closed": closed,
        "monasteries": monas,
        "pieces": pieces,
        "gain": [c.scores[0] - before[0], c.scores[1] - before[1]],
    }


def judge(drop: float | None) -> str | None:
    if drop is None:
        return None
    return next((name for lim, name in JUDGES if drop >= lim), None)


def build(rec: dict, annot: list[dict]) -> list[dict]:
    human = rec.get("human_seat", 0)
    st = State(list(rec["deck"]))
    by_ply = {a["ply"]: a for a in annot}
    rows = []
    for k, (x, y, v, p) in enumerate(rec["moves"], 1):
        mv = Move(x, y, v, None if p < 0 else p)
        a = by_ply.get(k, {})
        me = st.player
        row: dict = {"ply": k, "player": me, "who": who(me, human), "link": rec_link(rec, k - 1)}
        row["move"] = describe(st, mv, human)
        top = a.get("top") or []
        if top:
            best = top[0]["move"]
            if best != [x, y, v, p if p >= 0 else None] and best != [x, y, v, p]:
                bm = Move(best[0], best[1], best[2], best[3] if best[3] is not None else None)
                row["ai_best"] = describe(st, bm, human)
                # 回転や断片の番号が違うだけで盤の上では同じ結果の手（例: 対称なタイル）は「同じ手」とみなす
                same = {k: val for k, val in row["ai_best"].items() if k != "edges"}
                row["same_as_played"] = same == {
                    k: val for k, val in row["move"].items() if k != "edges"
                }
            row["top"] = top
        for key in ("rank", "n_options", "loss", "win0", "net0", "after0"):
            if key in a:
                row[key] = a[key]
        # 勝率の下がり幅（手番側から見て）。対戦ページと同じく網の「手の前」と「手のあと（次のタイルで平均）」を比べ、
        # 無ければ探索の根の値で代わりにする
        b0 = a.get("net0", a.get("win0"))
        n0 = a.get("after0")
        if n0 is None:
            nxt = by_ply.get(k + 1, {})
            n0 = nxt.get("win0")
        if b0 is not None and n0 is not None:
            drop = (b0 - n0) if me == 0 else (n0 - b0)
            row["drop"] = round(drop, 4)
            row["judge"] = judge(drop)
        st.apply(mv)
        row["scores"] = list(st.scores)
        row["projected"] = list(st.projected_scores())
        row["supply"] = list(st.supply)
        row["left"] = len(st.deck) - st.draw_pos
        rows.append(row)
    return rows


def to_md(rows: list[dict]) -> str:
    out = [
        "| 手 | 誰 | タイル | 場所 | ミープル | 点 | 勝率(先手) | 下がり | 判定 | 順位 | 損 |",
        "|" + "---|" * 11,
    ]
    for r in rows:
        m = r["move"]
        mp = "-" if m["meeple"] is None else m["meeple"]["on"]
        win = "" if r.get("win0") is None else f"{r['win0'] * 100:.0f}%"
        drop = "" if r.get("drop") is None else f"{r['drop'] * 100:+.0f}"
        out.append(
            f"| {r['ply']} | {r['who']} | {m['tile']} | {tuple(m['at'])} | {mp} | {m['gain']} | {win} | {drop} | "
            f"{r.get('judge') or ''} | {r.get('rank', '')} | {r.get('loss', '')} |"
        )
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("record")
    ap.add_argument(
        "--annot",
        nargs="*",
        default=[],
        help="deep_annotate.py・deep_reads.py の JSONL（無ければ盤の事実だけ）",
    )
    ap.add_argument("--out", required=True)
    ap.add_argument("--md")
    args = ap.parse_args()
    rec = json.loads(Path(args.record).read_text(encoding="utf-8"))
    merged: dict[int, dict] = {}
    for path in args.annot:  # 同じ手の行は1つにまとめる
        for s in Path(path).read_text(encoding="utf-8").splitlines():
            if s.strip():
                r = json.loads(s)
                merged.setdefault(r["ply"], {}).update(r)
    annot = [merged[k] for k in sorted(merged)]
    rows = build(rec, annot)
    Path(args.out).write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    if args.md:
        Path(args.md).write_text(to_md(rows), encoding="utf-8")


if __name__ == "__main__":
    main()
