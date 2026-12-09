"""人とAIの対局を「引きの運」と「手の良し悪し」に分ける（R-038）。

シャラクソンヌの網の勝率（対戦ページの「読み」と同じ、scripts/deep_reads.py）を1手ずつ並べると、
先手の勝率の動きは次の2つの和にちょうど分かれる（バックギャモンの運の分析と同じ考え方）:
  手の良し悪し: after0(k) - net0(k)      … k 手目を指した側の判断で動いた分
  引きの運:     net0(k+1) - after0(k)    … 次のタイルを引いて動いた分（山札の残りで平均した値との差）
終局の after0 は勝ち1・負け0・引き分け0.5 なので、各局の和は「最初の見込み → 結果」に一致する。

    # 1. 読み（網、onnxruntime-node が要る。キャッシュ済みの局は飛ばす。--shard i/n で分けて並べられる）
    python scripts/luck_skill.py reads --shard 0/4
    # 2. 集計（網は使わない）
    python scripts/luck_skill.py report
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from carcassonne import human_games as hg

GAMES = ROOT / "data" / "human_games.jsonl"
CACHE = ROOT / "docs" / "results" / "luck_skill_reads.jsonl"
OUT = ROOT / "docs" / "results" / "luck_skill.json"
CHECK = (
    ROOT / "docs" / "results" / "ai_slips_check.jsonl"
)  # AIの疑問手を深い探索で確かめた結果（verify）
COACH = (
    ROOT / "docs" / "results" / "human_findings_cache.json"
)  # 人の手の採点（最強AIの最善手との損）
DEEP = "deep"
CHECK_SIMS = 12800  # 対戦ページ（1手3200回）の4倍
SIMPLE_LEVELS = {"greedy", "random"}  # 練習用の弱いAIは集計から外す
DOUBT = 8  # 対戦ページの「疑問手」と同じ、勝率が8%以上動いた手
TURN_WINDOW = 6  # 疑問手のあと、何手ぶんのタイルの引きで取り返したかを見るか


def load_games(path: Path = GAMES) -> list[dict]:
    """終局まで指した局（勝ち負けを終局の点差で分けるので、投了の局は入れない）。"""
    games = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [g for g in games if g.get("resigned") is None]


def load_cache(path: Path = CACHE) -> dict[str, list[dict]]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            row = json.loads(line)
            out[row["gid"]] = row["reads"]
    return out


def cmd_reads(args) -> None:
    from deep_reads import reads

    from carcassonne.deep_agent import DeepAgent

    i, n = (int(x) for x in args.shard.split("/"))
    done = load_cache()
    games = [g for j, g in enumerate(load_games()) if j % n == i and hg.key(g) not in done]
    out = Path(args.out) if args.out else CACHE
    agent = DeepAgent(fake=args.fake or None)
    try:
        for g in games:
            rows = [{"n": round(r["net0"], 4), "a": round(r["after0"], 4)} for r in reads(g, agent)]
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"gid": hg.key(g), "reads": rows}, separators=(",", ":")) + "\n")
            print(hg.key(g), len(rows), flush=True)
    finally:
        agent.close()


def load_check(path: Path = CHECK) -> dict[tuple[str, int], dict]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            row = json.loads(line)
            out[(row["gid"], row["ply"])] = row
    return out


def ai_slip_plies(rec: dict, reads: list[dict]) -> list[int]:
    """AIの手のうち、網の読みで人の勝率が8%以上上がった手（1始まりの手数）。"""
    h = rec["human_seat"]
    sign = 1 if h == 0 else -1
    return [
        k + 1 for k, r in enumerate(reads) if k % 2 != h and sign * (r["a"] - r["n"]) * 100 >= DOUBT
    ]


def cmd_verify(args) -> None:
    """AIの疑問手の局面を、対戦ページより深い探索（既定 1手12800回）で読み直す（網が要る）。"""
    from deep_annotate import to_points

    from carcassonne.deep_agent import DeepAgent
    from carcassonne.state import Move, State

    i, n = (int(x) for x in args.shard.split("/"))
    cache, done = load_cache(), load_check()
    todo = []
    for g in load_games():
        r = cache.get(hg.key(g))
        if g.get("level") != DEEP or r is None or len(r) != len(g["moves"]):
            continue
        todo += [(g, p) for p in ai_slip_plies(g, r) if (hg.key(g), p) not in done]
    todo = todo[i::n]
    out = Path(args.out) if args.out else CHECK
    agent = DeepAgent(fake=args.fake or None)
    try:
        for g, ply in todo:
            st = State(list(g["deck"]))
            for x, y, v, p in g["moves"][: ply - 1]:
                st.apply(Move(x, y, v, None if p < 0 else p))
            x, y, v, p = g["moves"][ply - 1]
            played = [x, y, v, None if p < 0 else p]
            res = agent.ask(st, seed=ply, sims=args.sims)
            opts = sorted(res["options"], key=lambda o: -o["visits"])
            total = sum(o["visits"] for o in opts) or 1
            mine = next((o for o in opts if list(o["move"]) == played), None)
            best = opts[0]
            row = {
                "gid": hg.key(g),
                "ply": ply,
                "sims": args.sims,
                "same": mine is best,
                "share": round(mine["visits"] / total, 3) if mine else 0.0,
                # 最善の候補より何点損か（Q を対戦ページと同じ 30·atanh で点差に直す。訪問の少ない手は荒い）
                "loss": round(to_points(best["q"]) - to_points(mine["q"]), 1) if mine else None,
            }
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, separators=(",", ":")) + "\n")
            print(row, flush=True)
    finally:
        agent.close()


def split(rec: dict, reads: list[dict]) -> dict:
    """1局を人から見た「運」「人の手」「AIの手」に分ける（勝率の%ポイント）。"""
    h = rec["human_seat"]
    sign = 1 if h == 0 else -1  # 先手の勝率 → 人の勝率
    luck = human = ai = 0.0
    doubt = turned = 0  # 人の疑問手の数と、そのうち次の6手のタイルの引きで取り返した数
    big_ai: list[dict] = []
    big_luck: list[dict] = []
    for k, r in enumerate(reads):
        mover = k % 2  # 2人対戦で交互（盤に置けないタイルは捨てて引き直すので手番はずれない）
        d = sign * (r["a"] - r["n"]) * 100
        if mover == h:
            human += d
            if d <= -DOUBT:
                doubt += 1
                back = sum(
                    sign * (reads[j + 1]["n"] - reads[j]["a"]) * 100
                    for j in range(k, min(k + TURN_WINDOW, len(reads) - 1))
                )
                turned += back >= -d
        else:
            ai += d
            if d >= DOUBT:  # AIの手で人の勝率が8%以上上がった＝対戦ページの「疑問手」相当
                big_ai.append({"ply": k + 1, "pp": round(d, 1)})
        if k + 1 < len(reads):
            dl = sign * (reads[k + 1]["n"] - r["a"]) * 100
            luck += dl
            if abs(dl) >= 15:
                big_luck.append({"ply": k + 2, "pp": round(dl, 1)})
    s = rec["scores"]
    start = sign * (reads[0]["n"] - 0.5) * 100 + 50
    return {
        "gid": hg.key(
            rec
        ),  # 棋譜の見出し（hg.key）。名前を key にすると秘密の検査（gitleaks）が鍵と見誤る
        "ai": rec.get("ai"),
        "level": rec.get("level"),
        "human_seat": h,
        "margin": s[h] - s[1 - h],
        "start": round(start, 1),
        "luck": round(luck, 1),
        "human_moves": round(human, 1),
        "ai_moves": round(ai, 1),
        # 両者の手の差（網は手番側をやや高く見るので、手ごとの値は両者とも少し下がる。差を取れば打ち消し合う）
        "skill": round(human + ai, 1),
        "doubt": doubt,
        "turned": turned,
        "ai_big": big_ai,
        "luck_big": big_luck,
        "peak_ai": round(max(100 - (sign * (r["a"] - 0.5) * 100 + 50) for r in reads), 1),
    }


def phase(ply: int) -> str:
    """72枚のうち何手目か（序盤1〜24・中盤25〜48・終盤49〜）。"""
    return "early" if ply <= 24 else ("mid" if ply <= 48 else "late")


def tags(d: dict, me: int) -> list[str]:
    """explain_game.describe の結果から、手の種類の札（me は指した側の席）。"""
    out = []
    for j in d["joined"]:
        owners = {p for f in j["before"] for p in (0, 1) if f["meeples"][p]}
        if owners == {0, 1}:
            out.append(
                "合流:" + j["kind"]
            )  # 自分と相手のミープルがいる地物をつないだ（分け合い・乗っ取り）
    for c in d["closed"]:
        if not c["to"]:
            continue
        mine = d["who"] in c["to"]
        out.append(("完成:" if mine else "相手の完成:") + c["kind"])
    if d["meeple"] is None:
        out.append("見送り")
    else:
        out.append("置く:" + d["meeple"]["on"])
    return out


def swings(rec: dict, reads: list[dict], ai_th: float = 8, human_th: float = 8) -> list[dict]:
    """人が勝った局で勝率が大きく動いた手（AIの手で人が上がった・人の手で人が上がった）と、その手の札。"""
    from explain_game import describe

    from carcassonne.state import Move, State

    h = rec["human_seat"]
    sign = 1 if h == 0 else -1
    st = State(list(rec["deck"]))
    out = []
    for k, (x, y, v, p) in enumerate(rec["moves"]):
        r = reads[k]
        d = sign * (r["a"] - r["n"]) * 100
        mover = st.player
        mv = Move(x, y, v, None if p < 0 else p)
        th = human_th if mover == h else ai_th
        if d >= th:
            desc = describe(st, mv, h)
            out.append(
                {
                    "ply": k + 1,
                    "who": "human" if mover == h else "ai",
                    "pp": round(d, 1),
                    "phase": phase(k + 1),
                    "tags": tags(desc, mover),
                }
            )
        st.apply(mv)
    return out


def kind(row: dict) -> str:
    """人が勝った局の決め手。引きの運と両者の手の差のうち、人の勝率を多く押し上げた方。"""
    return "luck" if row["luck"] > row["skill"] else "skill"


def _mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 1) if xs else 0.0


def _pct(rows: list[dict]) -> int | None:
    n = sum(r["doubt"] for r in rows)
    return round(100 * sum(r["turned"] for r in rows) / n) if n else None


def summarize(rows: list[dict]) -> dict:
    out = {}
    for name, sel in (
        ("deep", lambda r: r["level"] == "deep"),
        ("strong_standard", lambda r: r["level"] in ("strong", "standard")),
    ):
        grp = [r for r in rows if sel(r)]
        wins = [r for r in grp if r["margin"] > 0]
        draws = [r for r in grp if r["margin"] == 0]
        good = wins + draws  # 人が負けなかった局
        losses = [r for r in grp if r["margin"] < 0]
        out[name] = {
            "games": len(grp),
            "human_wins": len(wins),
            "draws": sum(1 for r in grp if r["margin"] == 0),
            "win": {
                k: _mean([r[k] for r in good]) for k in ("luck", "skill", "human_moves", "ai_moves")
            },
            "loss": {
                k: _mean([r[k] for r in losses])
                for k in ("luck", "skill", "human_moves", "ai_moves")
            },
            "win_kinds": {k: sum(1 for r in good if kind(r) == k) for k in ("luck", "skill")},
            "win_after_ai_80": sum(1 for r in good if r["peak_ai"] >= 80),
            # 人の疑問手が、その後のタイルの引きで取り返された割合（%、勝ち・引き分けの局と負けの局）
            "turned_win": _pct(good),
            "turned_loss": _pct(losses),
        }
    return out


def patterns(rows: list[dict]) -> dict:
    """人が勝った・引き分けた局の大きな動きを、誰の手か・時期・札で数える。"""
    from collections import Counter

    out = {}
    for name, sel in (("deep", {"deep"}), ("strong_standard", {"strong", "standard"})):
        sw = [s for r in rows if r["level"] in sel and "swings" in r for s in r["swings"]]
        out[name] = {
            who: {
                "count": sum(1 for s in sw if s["who"] == who),
                "phase": dict(Counter(s["phase"] for s in sw if s["who"] == who)),
                "tags": dict(
                    Counter(t for s in sw if s["who"] == who for t in s["tags"]).most_common()
                ),
            }
            for who in ("ai", "human")
        }
    return out


def load_coach(path: Path = COACH) -> dict[str, float]:
    """棋譜ごとの人の手の損の合計（点、human_findings の採点。採点前の局は入らない）。"""
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            k, v = json.loads(line)
            out[k] = round(sum(m["loss"] or 0.0 for m in v["moves"]), 1)
    return out


def slips(rows: list[dict], check: dict, n_ai: int, hide: set[str] = frozenset()) -> dict:
    """AIの疑問手（網の読みで人の勝率が8%以上上がったAIの手）を数え、深い探索での確かめを添える。"""
    from collections import Counter

    sl = [s for r in rows if r["level"] == DEEP for s in r.get("ai_slips", [])]
    checked = [s for s in sl if "check" in s]
    return {
        "ai_moves": n_ai,
        "count": len(sl),
        "games": len({s["no"] for s in sl}),
        "phase": dict(Counter(s["phase"] for s in sl)),
        "first_ply": min((s["ply"] for s in sl), default=None),
        "tags": dict(Counter(t for s in sl for t in s["tags"]).most_common()),
        # その局の結果（人から見て）: 勝ち・引き分け・負け
        "result": dict(
            Counter(
                "win" if s["margin"] > 0 else "draw" if s["margin"] == 0 else "loss" for s in sl
            )
        ),
        "checked": len(checked),
        "check_sims": max((s["check"]["sims"] for s in checked), default=None),
        # 深い探索でも同じ手を選んだ数と、別の手を選んだときの損（点）
        "check_same": sum(1 for s in checked if s["check"]["same"]),
        "check_loss": sorted(
            s["check"]["loss"] for s in checked if not s["check"]["same"] and s["check"]["loss"]
        ),
        "no_meeple": sum(1 for s in sl if "見送り" in s["tags"]),
        "farm": sum(1 for s in sl if any(t.endswith("草原") for t in s["tags"])),
        # 研究ノートに出す例（勝率の動きの大きい順、ハンドルネームのある局は出さない）
        # 深い探索でも損だった手を先に（次に勝率の動きの大きい順）
        "list": [
            s
            for s in sorted(
                sl, key=lambda s: (-((s.get("check") or {}).get("loss") or 0), -s["pp"])
            )
            if s["gid"] not in hide
        ][:6],
    }


def clean_losses(rows: list[dict]) -> dict | None:
    """AIが勝った局を、人の手の損（採点）の少ない半分と多い半分に分け、人が勝った局と比べる。

    値は [損の少ない負け, 損の多い負け, 人の勝ち・引き分け] の順の1局の平均。
    決め手は人が負けた分のうち、引きの運と両者の手の差のどちらが大きかったか。
    """
    grp = [r for r in rows if r["level"] == DEEP and r.get("coach_loss") is not None]
    losses = sorted((r for r in grp if r["margin"] < 0), key=lambda r: r["coach_loss"])
    good = [r for r in grp if r["margin"] >= 0]
    if len(losses) < 6 or not good:
        return None
    h = len(losses) // 2
    low, high = losses[:h], losses[-h:]
    sets = (low, high, good)

    def trio(key: str) -> list[float]:
        return [_mean([r[key] for r in g]) for g in sets]

    def lost_by_luck(g: list[dict]) -> int:
        return sum(1 for r in g if r["luck"] < r["skill"])

    return {
        "losses": len(losses),
        "half": h,
        "wins": len(good),
        "coach_loss": trio("coach_loss"),
        "margin": trio("margin"),
        "luck": trio("luck"),
        "human_moves": trio("human_moves"),
        "ai_moves": trio("ai_moves"),
        "start": trio("start"),
        "close": [sum(1 for r in g if r["margin"] >= -10) for g in (low, high)],
        "by_luck": [lost_by_luck(low), lost_by_luck(high)],
        # 損の少ない負けのうち、人の勝ちの局の損の中央値より損が少なかった局
        "below_win_median": sum(
            1
            for r in low
            if r["coach_loss"] <= sorted(x["coach_loss"] for x in good)[len(good) // 2]
        ),
    }


def cmd_report(args) -> None:
    cache = load_cache()
    coach = load_coach()
    check = load_check()
    rows = []
    n_ai = 0
    for no, g in enumerate(load_games(), 1):
        if g.get("level") in SIMPLE_LEVELS:
            continue
        r = cache.get(hg.key(g))
        if r is None or len(r) != len(g["moves"]):
            continue
        row = split(g, r)
        row["no"] = no  # 対戦ページの再生リンク（play.html#replay=no）の番号、1始まり
        row["coach_loss"] = coach.get(hg.key(g))
        if row["margin"] >= 0:
            row["swings"] = swings(g, r)
        if row["level"] == DEEP:
            n_ai += sum(1 for k in range(len(r)) if k % 2 != g["human_seat"])
            row["ai_slips"] = []
            for s in swings(g, r, human_th=float("inf")):
                s.update(no=no, gid=row["gid"], margin=row["margin"])
                c = check.get((row["gid"], s["ply"]))
                if c:
                    s["check"] = {k: c[k] for k in ("sims", "same", "share", "loss")}
                row["ai_slips"].append(s)
        rows.append(row)
    summary = summarize(rows)
    hide = set(hg.load_names(GAMES)["names"])
    summary["deep"]["slips"] = slips(rows, check, n_ai, hide)
    summary["deep"]["clean_losses"] = clean_losses(rows)
    res = {"summary": summary, "patterns": patterns(rows), "games": rows}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res["summary"], ensure_ascii=False, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("reads")
    a.add_argument("--shard", default="0/1")
    a.add_argument("--out")
    a.add_argument("--fake", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--shard", default="0/1")
    v.add_argument("--out")
    v.add_argument("--sims", type=int, default=CHECK_SIMS)
    v.add_argument("--fake", action="store_true")
    sub.add_parser("report")
    args = ap.parse_args()
    {"reads": cmd_reads, "verify": cmd_verify, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    main()
