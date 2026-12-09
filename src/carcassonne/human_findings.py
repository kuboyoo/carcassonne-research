"""人との対局（送ってもらった棋譜）から分かったことの集計。「みんなの対局」ページの研究ノートの元。

人の手を1手ずつ最強AIで採点し（対戦ページの「ヒント」と同じ `webplay.make_coach`）、
損した手（悪手）がどんな種類・どの時期に多いかを数える。AIの側は、人が勝った局と、
人の手でAIの見積もりが大きく外れた局面（`human_games.swings`）を数える。

採点は1局で数十秒かかるので、局ごとの結果を docs/results/human_findings_cache.json に覚えておき（1局1行）、
新しく届いた局だけ採点する（採点したAIの名前も残す）。ページの言い切りは `claims` の条件で決め、
局数が少ないうちは「傾向」と言わない（ONE_GAME_NOTE 未満は例として見せるだけ）。
"""

from __future__ import annotations

from collections import Counter

from .human_games import is_resigned, rec_human_won
from .state import Move, State
from .tiles import TileSet, load_tileset

BAD = 3.0  # これ以上損した手を「悪手」と数える（AIの見積もりで、最終得点差の点数）
TREND_GAMES = 10  # この局数に届くまでは「傾向」とは言わない
PHASES = (
    ("early", 0, 24),
    ("middle", 24, 48),
    ("late", 48, 999),
)  # 盤面全体の手数（71手）で3つに分ける
# 人の手とAIの最善手の違い方
CATS = ("no_meeple", "extra_meeple", "other_feature", "placement", "unexplored")
KINDS = ("C", "R", "F", "M")  # 得点源: 都市・道・草原・修道院
DEEP = "deep"  # 対戦ページの強さの名前で、シャラクソンヌ（深層学習のAI）


def phase(ply: int) -> str:
    """ply は0始まりの手数（両者合わせて）。"""
    return next(name for name, lo, hi in PHASES if lo <= ply < hi)


def piece_kind(st: State, move: Move) -> str | None:
    """手で置くミープルの種類（C 都市・R 道・F 草原・M 修道院）。置かないなら None。"""
    if move.piece is None:
        return None
    return st.ts.types[st.current].variants[move.variant].pieces[move.piece].kind


def category(loss: float | None, mine: str | None, best: str | None) -> str:
    """人の手（ミープルの種類 mine）がAIの最善手（best）とどう違ったか。"""
    if loss is None:
        return "unexplored"  # AIがほとんど考えなかった手（探索で一度も選ばれなかった）
    if best is not None and mine is None:
        return "no_meeple"
    if best is None and mine is not None:
        return "extra_meeple"
    if best != mine:
        return "other_feature"
    return "placement"


def analyze_game(rec: dict, coach, ts: TileSet | None = None) -> list[dict]:
    """1局の人の手を全部採点する。coach は `webplay.make_coach` が返す関数。"""
    ts = ts or load_tileset()
    st = State(rec["deck"], ts)
    out = []
    for ply, (x, y, v, p) in enumerate(rec["moves"]):
        m = Move(x, y, v, None if p < 0 else p)
        if st.player == rec["human_seat"]:
            c = coach(st, m, ply)
            b = c["best"]
            best_kind = piece_kind(st, Move(b["x"], b["y"], b["v"], b["piece"]))
            mine = piece_kind(st, m)
            out.append(
                {
                    "ply": ply,
                    "loss": c["loss"],
                    "mine": mine,
                    "best": best_kind,
                    "cat": category(c["loss"], mine, best_kind),
                }
            )
        st.apply(m)
    return out


def score_sources(rec: dict, ts: TileSet | None = None) -> list[dict[str, int]]:
    """1局を並べ直し、席ごとに得点源（C 都市・R 道・F 草原・M 修道院）の点を数える（終局の得点も含む）。"""
    st = State(rec["deck"], ts or load_tileset())
    out: list[dict[str, int]] = [dict.fromkeys(KINDS, 0), dict.fromkeys(KINDS, 0)]
    award = st._award

    def counted(root: int, points: int) -> None:
        m = st.meeples[root]
        top = max(m)
        for p in (0, 1):
            if top > 0 and m[p] == top:
                out[p][st.kind[root]] += points
        award(root, points)

    st._award = counted  # この局面だけ数える（探索はしないので複製は出ない）
    for x, y, v, p in rec["moves"]:
        st.apply(Move(x, y, v, None if p < 0 else p))
    return out


def versus(games: list[dict], moves: list[list[dict]], level: str = DEEP) -> dict | None:
    """ある強さのAI（既定はシャラクソンヌ）と対戦した局だけの集計: 勝ち・点差・得点源・悪手の時期と種類。"""
    # 得点源・点差は終局まで指した局で比べる（投了の局は途中の点なので入れない）
    pick = [
        (r, ms) for r, ms in zip(games, moves) if r.get("level") == level and not is_resigned(r)
    ]
    if not pick:
        return None
    n = len(pick)
    pts = {k: [0, 0] for k in KINDS}  # 人, AI
    margin = 0
    for r, _ in pick:
        h = r["human_seat"]
        margin += r["scores"][h] - r["scores"][1 - h]
        src = score_sources(r)
        for k in KINDS:
            pts[k][0] += src[h][k]
            pts[k][1] += src[1 - h][k]
    all_moves = [m for _, ms in pick for m in ms]
    bad = [m for m in all_moves if m["loss"] is None or m["loss"] >= BAD]
    cats = Counter(m["cat"] for m in bad)
    rate = {}
    for name, _, _ in PHASES:
        total = sum(phase(m["ply"]) == name for m in all_moves)
        hit = sum(phase(m["ply"]) == name for m in bad)
        rate[name] = round(100 * hit / total) if total else 0
    per = {k: [round(a / n, 1), round(b / n, 1)] for k, (a, b) in pts.items()}
    return {
        "level": level,
        "games": n,
        "human_wins": int(sum(rec_human_won(r) for r, _ in pick)),
        "margin": round(margin / n, 1),  # 人から見た1局の平均の点差
        "points": per,  # 1局あたりの得点源 [人, AI]
        "gap_kind": max(KINDS, key=lambda k: (per[k][1] - per[k][0], -KINDS.index(k))),
        "bad_rate": rate,  # 時期ごとの悪手の割合（%）
        "top_cat": max(CATS, key=lambda c: (cats.get(c, 0), -CATS.index(c))) if bad else None,
        "trend": n >= TREND_GAMES,
    }


CLEAN_MIN = 20  # 損の少ない局と多い局を比べるのは、この局数がたまってから（4分の1ずつで5局以上）
DUBIOUS = 5.0  # 対戦ページの「疑問手」（損5点以上）と同じ区切り
LATE = 48  # 終盤（49手目から、盤面全体の手数で0始まり）


def clean(games: list[dict], moves: list[list[dict]], level: str = DEEP) -> dict | None:
    """ミスの少ない対局の特徴: 人の手の損の合計が少なかった4分の1の局と、多かった4分の1の局を比べる。

    損は最強AIの最善手との差（得点差の見積もり、AIがほとんど考えなかった手は0点とみなす）。
    値は1局あたりの平均で [損の少ない局, 損の多い局] の順。勝率は level の相手の局を、
    損の少ない半分と多い半分に分けて比べる（その相手の局が CLEAN_MIN の半分に満たなければ None）。
    """
    # 1局の損の合計を比べるので、途中で終わった投了の局は入れない
    full = [(r, ms) for r, ms in zip(games, moves) if not is_resigned(r)]
    if len(full) < CLEAN_MIN:
        return None
    rows = []
    for r, ms in full:
        loss = {name: 0.0 for name, _, _ in PHASES}
        nm_late = 0.0
        dubious = late_put = early_farm = 0
        for m in ms:
            x = m["loss"] or 0.0
            loss[phase(m["ply"])] += x
            dubious += x >= DUBIOUS
            if m["ply"] >= LATE:
                late_put += m["mine"] is not None
                if m["cat"] == "no_meeple":
                    nm_late += x
            elif m["ply"] < PHASES[0][2] and m["mine"] == "F":
                early_farm += 1
        rows.append(
            {
                "total": sum(loss.values()),
                **loss,
                "no_meeple_late": nm_late,
                "dubious": dubious,
                "late_put": late_put,
                "early_farm": early_farm,
                "won": rec_human_won(r),
                "level": r.get("level"),
            }
        )
    order = sorted(range(len(rows)), key=lambda i: rows[i]["total"])
    q = len(rows) // 4
    low, high = [rows[i] for i in order[:q]], [rows[i] for i in order[-q:]]

    def pair(key: str) -> list[float]:
        return [round(sum(r[key] for r in g) / len(g), 1) for g in (low, high)]

    vs = sorted((r for r in rows if r["level"] == level), key=lambda r: r["total"])
    h = len(vs) // 2
    win = None
    if len(vs) >= CLEAN_MIN // 2:
        win = [round(100 * sum(r["won"] for r in g) / len(g)) for g in (vs[:h], vs[-h:])]
    return {
        "games": len(rows),
        "quarter": q,
        "loss": pair("total"),
        "phase": {name: pair(name) for name, _, _ in PHASES},
        "no_meeple_late": pair("no_meeple_late"),
        "dubious": pair("dubious"),
        "late_put": pair("late_put"),
        "early_farm": pair("early_farm"),
        "win_vs": {"level": level, "games": len(vs), "pct": win},
    }


def summarize(
    games: list[dict],
    moves: list[list[dict]],
    swings: list[dict],
    numbers: list[int] | None = None,
) -> dict:
    """games と、局ごとの採点（同じ並び）から、ページに出す集計を作る。

    numbers は各局の番号（1始まり。採点済みの局だけを渡すとき用）。省くと 1, 2, 3, …。
    swings（`human_games.swings`）の game は全局の中の位置（0始まり）。
    """
    n_games = len(games)
    numbers = numbers or list(range(1, n_games + 1))
    all_moves = [dict(m, game=gi) for gi, ms in enumerate(moves) for m in ms]
    scored = [m for m in all_moves if m["loss"] is not None]
    bad = [m for m in all_moves if m["loss"] is None or m["loss"] >= BAD]
    wins = sum(rec_human_won(r) for r in games)
    by_cat = Counter(m["cat"] for m in bad)
    by_phase = Counter(phase(m["ply"]) for m in bad)
    moves_by_phase = Counter(phase(m["ply"]) for m in all_moves)

    def per_game(x: float) -> float | None:
        return round(x / n_games, 1) if n_games else None

    worst = sorted(
        (m for m in scored if m["loss"] >= BAD), key=lambda m: (-m["loss"], m["game"], m["ply"])
    )[:5]
    return {
        "games": n_games,
        "human_moves": len(all_moves),
        "human_wins": int(wins),
        "mean_loss": round(sum(m["loss"] for m in scored) / len(scored), 1) if scored else None,
        # 損の合計を「悪手の分」と「小さな損（悪手未満）の積み重ね」に分ける（1局あたり）
        "loss_bad_per_game": per_game(sum(m["loss"] for m in scored if m["loss"] >= BAD)),
        "loss_small_per_game": per_game(sum(m["loss"] for m in scored if m["loss"] < BAD)),
        "bad_moves": len(bad),
        "bad_per_game": round(len(bad) / n_games, 1) if n_games else None,
        "by_cat": {c: by_cat.get(c, 0) for c in CATS},
        "by_phase": {
            name: {"bad": by_phase.get(name, 0), "moves": moves_by_phase.get(name, 0)}
            for name, _, _ in PHASES
        },
        "worst": [
            {
                "game": numbers[m["game"]],
                "ply": m["ply"] + 1,
                "loss": m["loss"],
                "cat": m["cat"],
                "mine": m["mine"],
                "best": m["best"],
            }
            for m in worst
        ],
        "ai_misreads": [
            {"game": s["game"] + 1, "ply": s["ply"], "drop": s["drop"]}
            for s in swings
            if s["drop"] >= BAD
        ][:3],
        "trend": n_games >= TREND_GAMES,
        "deep": versus(games, moves),  # シャラクソンヌと対戦した局だけ
        "clean": clean(games, moves),  # ミスの少ない対局の特徴（損の少ない局と多い局の比較）
    }


def top_cat(s: dict) -> str | None:
    """悪手の種類で一番多いもの（同数なら CATS の順で先のもの）。悪手がなければ None。"""
    if not s["bad_moves"]:
        return None
    return max(CATS, key=lambda c: (s["by_cat"][c], -CATS.index(c)))


def top_phase(s: dict) -> str | None:
    """悪手が出やすい時期（その時期の人の手のうち悪手の割合が一番高いもの）。"""
    rows = [(k, v["bad"] / v["moves"]) for k, v in s["by_phase"].items() if v["moves"]]
    if not s["bad_moves"] or not rows:
        return None
    return max(rows, key=lambda kv: kv[1])[0]


# X（小江戸カルカソンヌ部）向けの下書き。集計がたまるたびに human-games.yml が Issue で届ける（投稿は人がする）
CAT_JA = {
    "no_meeple": "ミープルを置かなかった（AIは置く）",
    "extra_meeple": "ミープルを置いた（AIは温存）",
    "other_feature": "ミープルの置き先の種類が違う",
    "placement": "タイルの置き場所・向きが違う",
    "unexplored": "AIがほとんど考えなかった手",
}
PHASE_JA = {"early": "序盤", "middle": "中盤", "late": "終盤"}
KIND_JA = {"C": "都市", "R": "道", "F": "草原", "M": "修道院"}
SITE = "https://satou-aaaaa.github.io/carcassonne-research/"
STEP = 10  # この局数ごとに下書きを届ける


def x_weight(text: str) -> int:
    """X の文字数の数え方（URL は23、CJK などは2、ほかは1。上限280）。"""
    import re

    w = 0
    for tok in re.split(r"(https?://\S+)", text):
        if tok.startswith("http"):
            w += 23
        else:
            w += sum(1 if ord(c) < 0x1100 else 2 for c in tok)
    return w


def milestone(n_games: int) -> int:
    """下書きを届ける区切り（10局・20局…）。まだ届かなければ0。"""
    return n_games // STEP * STEP


def x_posts(s: dict) -> list[str]:
    """集計から X の投稿文の下書きを作る（研究ノートの更新と、次の一手クイズ）。"""
    n = s["games"]
    lead = (
        "失点の多くは小さな損の積み重ねでした。"
        if (s["loss_small_per_game"] or 0) > (s["loss_bad_per_game"] or 0)
        else "失点の多くは少数の大きな悪手からでした。"
    )

    def note(extra: str) -> str:
        return (
            f"【研究ノート更新：届いた対局{n}局】\n"
            f"人の手を最強AIで採点。1局の悪手は平均{s['bad_per_game']}手、"
            f"多いのは「{CAT_JA[top_cat(s)]}」、出やすいのは{PHASE_JA[top_phase(s)]}。{extra}\n"
            "棋譜を送ってくださった皆さん、ありがとうございます！\n"
            f"{SITE}research/games.html#findings\n#カルカソンヌ"
        )

    posts = [note(lead) if x_weight(note(lead)) <= 280 else note("")]
    if s["worst"]:
        w = s["worst"][0]
        mine = KIND_JA[w["mine"]] + "にミープル" if w["mine"] else "ミープルなし"
        best = KIND_JA[w["best"]] + "にミープル" if w["best"] else "ミープルは置かずに温存"
        posts.append(
            "【この1手、どうする？】\n"
            f"届いた対局から、いちばん損が大きかった場面です（{w['ply']}手目）。\n"
            f"答え: 人は「{mine}」、最強AIなら「{best}」。差は約{w['loss']:.0f}点という見積もりでした。\n"
            f"盤面を再生👇\n{SITE}play.html#replay={w['game']}&ply={w['ply'] - 1}\n#カルカソンヌ"
        )
    return posts


def x_issue_body(s: dict) -> str:
    """Issue の本文（下書きと画像の案）。"""
    parts = [
        (
            f"届いた対局が {s['games']} 局になったので、X（小江戸カルカソンヌ部）向けの投稿文の下書きを作りました。"
            "投稿は人がしてください（このワークフローは投稿しません）。数字は docs/human_findings.json から作っています。"
        ),
        "",
    ]
    for i, p in enumerate(x_posts(s), 1):
        parts += [f"### 下書き {i}（{x_weight(p)}/280）", "", "```", p, "```", ""]
    parts += [
        "画像の案:",
        f"- 下書き1: みんなの対局ページの研究ノート欄（{SITE}research/games.html#findings）のスクリーンショット",
        "- 下書き2: リンク先の盤面（引いたタイルが見える状態）のスクリーンショット。答えは画像に入れない",
        "",
        "投稿したら、この Issue を閉じてください。",
    ]
    return "\n".join(parts) + "\n"
