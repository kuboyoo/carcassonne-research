"""対戦ページの勝率（シャラクソンヌの網の読み）を、人との対局の勝ち負けで較正する（R-042）。

網の勝率は「両者がシャラクソンヌ並みに指す」前提の見込みで、人がシャラクソンヌと指すときの
実際の勝ちの割合とずれる。docs/results/luck_skill_reads.jsonl（scripts/luck_skill.py reads が
1局ずつ足す網の読み）と棋譜の結果を突き合わせて、

  1. 10%ごとの区間で、読みの平均と実際の人の勝ちの割合を並べる（当たり具合の表）
  2. 写し方を比べる: そのまま / 温度（a·logit p + b） / 温度＋局の進み（手数）
     どれも局ごとに1局ずつ抜いて当てはめ、抜いた局で対数損失を測る（同じ局の局面は似ているため）
  3. 差の95%区間は局を選び直すブートストラップ

    python scripts/calibrate_reads.py            # 表を出して docs/results/read_calibration.json を書く
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import luck_skill as ls

from carcassonne import human_games as hg

OUT = ROOT / "docs" / "results" / "read_calibration.json"
EPS = 1e-4
MAX_PLY = 72  # 基本セットの手数（スタートを除く71枚＋捨て札で前後する）
L2 = 1e-3  # 当てはめの重みを少しだけ0に寄せる（局数が少ないため）


def _logit(p: float) -> float:
    p = min(1 - EPS, max(EPS, p))
    return math.log(p / (1 - p))


def _sig(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def load(cache: dict | None = None, games: list[dict] | None = None) -> list[list[dict]]:
    """シャラクソンヌ相手の局ごとに、局面の行 {p: 網の人の勝率, t: 進み 0〜1, y: 人の結果}。"""
    cache = ls.load_cache() if cache is None else cache
    games = ls.load_games() if games is None else games
    out = []
    for g in games:
        if g.get("level") != ls.DEEP:
            continue
        r = cache.get(hg.key(g))
        if r is None or len(r) != len(g["moves"]):
            continue
        h = g["human_seat"]
        s = g["scores"]
        y = 1.0 if s[h] > s[1 - h] else 0.5 if s[h] == s[1 - h] else 0.0
        out.append(
            [
                {"p": x["n"] if h == 0 else 1 - x["n"], "t": min(1.0, k / MAX_PLY), "y": y}
                for k, x in enumerate(r)
            ]
        )
    return out


def feats(row: dict, kind: str) -> list[float]:
    z = _logit(row["p"])
    if kind == "temp":
        return [z, 1.0]
    if kind == "phase":
        t = row["t"]
        return [z, 1.0, z * t, t]
    raise ValueError(kind)


def fit(rows: list[dict], kind: str, iters: int = 30) -> list[float]:
    """重み付きでない交差エントロピーの最小化（ニュートン法、引き分けは y=0.5）。"""
    xs = [feats(r, kind) for r in rows]
    ys = [r["y"] for r in rows]
    d = len(xs[0])
    w = [1.0] + [0.0] * (d - 1)  # 「そのまま」から始める
    for _ in range(iters):
        g = [L2 * (w[i] - (1.0 if i == 0 else 0.0)) for i in range(d)]
        hm = [[L2 if i == j else 0.0 for j in range(d)] for i in range(d)]
        for x, y in zip(xs, ys, strict=True):
            q = _sig(sum(a * b for a, b in zip(w, x, strict=True)))
            for i in range(d):
                g[i] += (q - y) * x[i]
                for j in range(d):
                    hm[i][j] += q * (1 - q) * x[i] * x[j]
        step = _solve(hm, g)
        w = [a - b for a, b in zip(w, step, strict=True)]
        if max(abs(s) for s in step) < 1e-9:
            break
    return w


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[piv] = m[piv], m[c]
        for r in range(n):
            if r != c and m[c][c]:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def predict(row: dict, kind: str, w: list[float] | None) -> float:
    if kind == "raw":
        return min(1 - EPS, max(EPS, row["p"]))
    return min(
        1 - EPS, max(EPS, _sig(sum(a * b for a, b in zip(w, feats(row, kind), strict=True))))
    )


def loss(q: float, y: float) -> float:
    return -(y * math.log(q) + (1 - y) * math.log(1 - q))


def loo(games: list[list[dict]], kind: str) -> list[list[float]]:
    """1局ずつ抜いて残りで当てはめ、抜いた局の各局面の予測を返す。"""
    preds = []
    for i, gm in enumerate(games):
        if kind == "raw":
            preds.append([predict(r, kind, None) for r in gm])
            continue
        train = [r for j, g in enumerate(games) if j != i for r in g]
        w = fit(train, kind)
        preds.append([predict(r, kind, w) for r in gm])
    return preds


def game_losses(games: list[list[dict]], preds: list[list[float]]) -> list[tuple[float, int]]:
    return [
        (sum(loss(q, r["y"]) for q, r in zip(p, g, strict=True)), len(g))
        for g, p in zip(games, preds, strict=True)
    ]


def mean_loss(gl: list[tuple[float, int]]) -> float:
    return sum(s for s, _ in gl) / sum(n for _, n in gl)


def boot_diff(a: list[tuple[float, int]], b: list[tuple[float, int]], n: int = 2000, seed: int = 0):
    """局を選び直して「b − a」の局面あたり対数損失の差の95%区間。"""
    rnd = random.Random(seed)
    k = len(a)
    ds = []
    for _ in range(n):
        idx = [rnd.randrange(k) for _ in range(k)]
        ds.append(mean_loss([b[i] for i in idx]) - mean_loss([a[i] for i in idx]))
    ds.sort()
    return round(ds[int(0.025 * n)], 4), round(ds[int(0.975 * n) - 1], 4)


def table(
    games: list[list[dict]], preds: list[list[float]] | None = None, boot: int = 0, seed: int = 0
) -> list[dict]:
    """10%ごとの区間（区間は網のそのままの読みで切る）で、予測の平均と実際の人の勝ちの割合。

    boot>0 なら、実際の割合の95%区間を局の選び直しで付ける（actual_ci95）。
    """
    bins = [[0, 0.0, 0.0, set()] for _ in range(10)]
    for gi, g in enumerate(games):
        for k, r in enumerate(g):
            b = min(9, int(r["p"] * 10))
            q = r["p"] if preds is None else preds[gi][k]
            bins[b][0] += 1
            bins[b][1] += q
            bins[b][2] += r["y"]
            bins[b][3].add(gi)
    rows = [
        {
            "bin": f"{i * 10}-{i * 10 + 10}",
            "positions": c,
            "games": len(gs),
            "read": round(sp / c, 3),
            "actual": round(sy / c, 3),
        }
        for i, (c, sp, sy, gs) in enumerate(bins)
        if c
    ]
    if boot:
        rnd = random.Random(seed)
        per = [
            [[0, 0.0] for _ in range(10)] for _ in games
        ]  # 局ごと・区間ごとの [局面数, 勝ちの和]
        for gi, g in enumerate(games):
            for r in g:
                b = min(9, int(r["p"] * 10))
                per[gi][b][0] += 1
                per[gi][b][1] += r["y"]
        samples: list[list[float]] = [[] for _ in range(10)]
        for _ in range(boot):
            idx = [rnd.randrange(len(games)) for _ in games]
            for b in range(10):
                c = sum(per[i][b][0] for i in idx)
                if c:
                    samples[b].append(sum(per[i][b][1] for i in idx) / c)
        for row in rows:
            xs = sorted(samples[int(row["bin"].split("-")[0]) // 10])
            row["actual_ci95"] = [
                round(xs[int(0.025 * len(xs))], 3),
                round(xs[int(0.975 * len(xs)) - 1], 3),
            ]
    return rows


def run(games: list[list[dict]], boot: int = 2000) -> dict:
    kinds = ("raw", "temp", "phase")
    preds = {k: loo(games, k) for k in kinds}
    gl = {k: game_losses(games, preds[k]) for k in kinds}
    res = {
        "games": len(games),
        "positions": sum(len(g) for g in games),
        "human_score": sum(g[0]["y"] for g in games),
        "logloss_loo": {k: round(mean_loss(gl[k]), 4) for k in kinds},
        "diff_vs_raw_ci95": {k: boot_diff(gl["raw"], gl[k], boot) for k in kinds if k != "raw"},
        "diff_phase_vs_temp_ci95": boot_diff(gl["temp"], gl["phase"], boot),
        "table_raw": table(games, boot=boot),
        "table_temp_loo": table(games, preds["temp"]),
        "table_phase_loo": table(games, preds["phase"]),
    }
    all_rows = [r for g in games for r in g]
    res["fit_all"] = {k: [round(x, 4) for x in fit(all_rows, k)] for k in ("temp", "phase")}
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--boot", type=int, default=2000)
    args = ap.parse_args()
    res = run(load(), args.boot)
    Path(args.out).write_text(
        json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({k: v for k, v in res.items() if not k.startswith("table")}, ensure_ascii=False)
    )
    for name in ("table_raw", "table_temp_loo", "table_phase_loo"):
        print(name)
        for row in res[name]:
            print(" ", row)


if __name__ == "__main__":
    main()
