"""大量の速い自己対戦で NNUE 風の評価を学ぶ（BACKLOG R-029、仕組みは `carcassonne.mass_selfplay`）。

work:    1つのジョブ。コアごとのプロセスが「速い自己対戦 → TD(λ) で学ぶ」を --minutes 分くり返し、
         終わったらプロセスの重みを平均して --out に保存する（対局数などは --out の .json）。
average: 各ジョブの重みを平均して、状態フォルダ（mass-state ブランチ）の current.npy を進め、記録を足す。
init:    状態フォルダを作る（最初の重みは「標準」の NNUE 風の網＋最新チャンピオンの線形の重み）。

python scripts/mass_train.py init --root runs/mass
python scripts/mass_train.py work --init runs/mass/current.npy --minutes 5 --out runs/mass/out/j0.npy
python scripts/mass_train.py average --root runs/mass --outs runs/mass/out/*.npy
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]


def _proc(args):
    init, minutes, eps, seed, batch, lr, lam, train_lin, search, topk, mix = args
    from carcassonne.fast import Fast
    from carcassonne.mass_selfplay import Games, Learner, to_rows
    from carcassonne.nnue import with_cache

    fast = Fast()
    g = Games(fast, seed)
    L = Learner(np.load(init), lr=lr, lam=lam, train_lin=train_lin, mix=mix)
    rng = np.random.default_rng(seed)
    t0 = time.time()
    games = pos = 0
    loss = []
    while time.time() - t0 < minutes * 60:
        w = with_cache(L.packed())
        seqs = []
        for _ in range(batch):
            if search:
                n, d = g.play_search(w, -2, topk, eps)
                seqs += to_rows(g.F, g.TK, g.NK, n, d, g.LB, g.MV)
            else:
                n, d = g.play(w, -2, eps)
                seqs += to_rows(g.F, g.TK, g.NK, n, d)
            games += 1
            pos += n
        loss.append(L.train(seqs, rng=rng))
    return L.packed(), games, pos, float(np.mean(loss[-20:])) if loss else float("nan")


def work(a) -> None:
    from carcassonne.mass_selfplay import average

    n = a.workers or mp.cpu_count()
    jobs = [
        (
            a.init,
            a.minutes,
            a.eps,
            a.seed * 1000 + i,
            a.batch,
            a.lr,
            a.lam,
            not a.fixed_lin,
            a.search,
            a.topk,
            a.mix,
        )
        for i in range(n)
    ]
    t0 = time.time()
    with mp.get_context("spawn").Pool(n) as pool:
        res = pool.map(_proc, jobs)
    p = average([r[0] for r in res])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.save(out, p)
    info = {
        "games": sum(r[1] for r in res),
        "positions": sum(r[2] for r in res),
        "loss": float(np.mean([r[3] for r in res])),
        "seconds": round(time.time() - t0),
        "workers": n,
    }
    out.with_suffix(".json").write_text(json.dumps(info), encoding="utf-8")
    print(f"{out}: {info}", flush=True)


def _match_proc(args):
    a_path, b_path, seeds = args
    from carcassonne.fast import Fast
    from carcassonne.fast_eval import load_eval
    from carcassonne.mass_selfplay import Games

    fast = Fast()
    g = Games(fast, seeds[0])
    wa, ma = load_eval(a_path)
    wb, mb = load_eval(b_path)
    res = []
    for sd in seeds:
        deck = Games(fast, sd).deck()
        _, d = g.play(wa, ma, 0.0, wb, mb, deck=deck)  # A が先手
        res.append(d)
        _, d = g.play(wb, mb, 0.0, wa, ma, deck=deck)  # A が後手
        res.append(-d)
    return res


def match(a) -> None:
    """速い対局（探索なし・1手読み）で A と B を、同じ山札で先後を入れ替えて比べる（学びの進み具合の目安）。"""
    n = a.workers or mp.cpu_count()
    seeds = list(range(a.start, a.start + a.decks))
    chunks = [(a.a, a.b, seeds[i::n]) for i in range(n)]
    with mp.get_context("spawn").Pool(n) as pool:
        d = np.array([x for r in pool.map(_match_proc, chunks) for x in r])
    w = (d > 0).sum() + 0.5 * (d == 0).sum()
    p = w / len(d)
    se = np.sqrt(p * (1 - p) / len(d))
    info = {
        "games": len(d),
        "win_rate": round(float(p), 4),
        "ci95": [round(p - 1.96 * se, 4), round(p + 1.96 * se, 4)],
        "diff": round(float(d.mean()), 2),
        "diff_se": round(float(d.std() / np.sqrt(len(d))), 2),
    }
    print(json.dumps(info, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps(info), encoding="utf-8")


def gate(a) -> None:
    """mass-gate.yml の集計: 最強どうしの対戦の記録を A（学んだ重み）の視点でまとめ、root/gate.md に1行足す。
    95%区間の下が0.5を上回れば GITHUB_OUTPUT に pass=true を書き、root/issue.md と root/cand/ に重みを残す。"""
    import os
    import shutil

    from carcassonne.arena import summarize_log

    root = Path(a.root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "issue.md").unlink(missing_ok=True)
    logs = [x for x in a.logs if Path(x).exists()]
    names = set()
    for x in logs:
        for ln in Path(x).read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                names |= {r["p0"], r["p1"]}
    a_name = next((n for n in names if "eval=cand.npy" in n), None)
    st = json.loads(Path(a.state).read_text(encoding="utf-8")) if Path(a.state).exists() else {}
    day = time.strftime("%Y-%m-%d", time.gmtime())
    label = f"{day} 回{st.get('round', '?')}・累計{st.get('games', 0):,}局"
    md = root / "gate.md"
    if not md.exists():
        md.write_text(
            "# 大量の自己対戦で学んだ重み 対 今の最強（R-029、mass-gate.yml）\n\n"
            "A = 最強の探索（12000回・深さ10・選び直し）に学んだ重みを載せたもの、B = 今の最強。新しい山札で先後を入れ替える。\n"
            "候補 = 勝率の95%区間の下が0.5を上回った回（採用の前に新しい山札でもう400局確かめる）。\n\n"
            "| 日 | 学びの回・累計 | 局数 | Aの勝率 [95%区間] | 平均得点差 | 判定 | 実行 |\n|---|---|---:|---|---:|---|---|\n",
            encoding="utf-8",
        )
    passed = False
    if a_name is None:
        row = f"| {day} | {label} | 0 | | | 記録なし | {a.run} |"
    else:
        m = summarize_log(logs, a_name)
        passed = m.ci_low > 0.5 and m.games >= a.min_games
        row = (
            f"| {day} | {label} | {m.games} | {m.win_rate:.3f} [{m.ci_low:.3f}, {m.ci_high:.3f}] |"
            f" {m.mean_diff_a:+.2f}±{m.se_diff:.2f} | {'候補' if passed else '—'} | {a.run} |"
        )
    with md.open("a", encoding="utf-8") as f:
        f.write(row + "\n")
    print(row)
    if passed:
        (root / "cand").mkdir(exist_ok=True)
        dst = root / "cand" / f"{day}.npy"
        shutil.copy(a.cand, dst)
        (root / "issue.md").write_text(
            f"大量の速い自己対戦で学んだ重みを最強の探索に載せると、今の最強に勝ちました（{label}）。\n\n{row}\n\n"
            f"重み: ブランチ mass-gate の `{dst.relative_to(root)}`。毎日判定しているので偶然の通過もありえます。"
            "採用の前に、新しい山札でもう400局確かめ（BACKLOG R-029）、通れば最強（対戦ページの JS も）に入れます。\n",
            encoding="utf-8",
        )
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"pass={'true' if passed else 'false'}\nlabel={label}\n")


def init(a) -> None:
    from carcassonne.fast_eval import load_eval
    from carcassonne.nnue import NF, pack, unpack

    root = Path(a.root)
    root.mkdir(parents=True, exist_ok=True)
    old = root / "state.json"
    if old.exists():
        # 方式を切り替えるときは、前の状態を prev<k>_ として残す
        k = 1
        while (root / f"prev{k}_state.json").exists():
            k += 1
        old.rename(root / f"prev{k}_state.json")
        (root / "current.npy").rename(root / f"prev{k}_current.npy")
    lin_c, mode = load_eval(a.champion)
    assert mode == 1
    _, E, b0, W1, b1, w2, b2 = unpack(np.load(a.net))
    p = pack(lin_c[:NF], E, b0, W1, b1, w2, b2)
    np.save(root / "current.npy", p)
    np.save(root / "start.npy", p)
    st = {"round": 0, "games": 0, "positions": 0, "args": a.args, "history": []}
    write_progress(root, st)
    print(f"{root}: 作りました（網 {a.net}、線形 {a.champion}、work の引数「{a.args}」）")


def args_cmd(a) -> None:
    """状態に記録した work の引数を表示する（ワークフローが読む）。"""
    st = json.loads((Path(a.root) / "state.json").read_text(encoding="utf-8"))
    print(st.get("args", ""))


def write_progress(root: Path, st: dict) -> None:
    (root / "state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
    lines = [
        "# 大量の速い自己対戦（R-029）の記録",
        "",
        f"回 {st['round']}・対局 {st['games']:,} 局・局面 {st['positions']:,}・work の引数「{st.get('args', '')}」",
        "",
        "「速い対局」は探索なし・1手読みで、今の重みが最初の重みに勝つ割合（1000局、学びの進み具合の目安）。",
        "最強の探索に載せたときの強さは mass-gate.yml の判定（gate.md）を見る。",
        "",
        "| 回 | 時刻(UTC) | ジョブ | 対局 | 損失 | 累計 | 速い対局で最初の重みに |",
        "|---:|---|---:|---:|---:|---:|---|",
    ]
    for h in st["history"][-200:]:
        m = h.get("fast_vs_start")
        ms = f"{m['win_rate']:.3f} {m['diff']:+.1f}点" if m else ""
        lines.append(
            f"| {h['round']} | {h['time']} | {h['jobs']} | {h['games']:,} | {h['loss']} | {h['total_games']:,} | {ms} |"
        )
    (root / "progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def extras(a) -> None:
    """手元の PC の結果（`scripts/mass_local.py`、src/<名前>.npy・.json）のうち、今の回か1つ前の回の重みから
    同じ方式で学び、まだ使っていないものを dst にコピーする（このあとの average が平均に混ぜる）。"""
    import shutil

    root = Path(a.root)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    used = st.get("used_extra", [])
    dst = Path(a.dst)
    dst.mkdir(parents=True, exist_ok=True)
    for js in sorted(Path(a.src).glob("*.json")) if Path(a.src).exists() else []:
        info = json.loads(js.read_text(encoding="utf-8"))
        ok = (
            info.get("id") not in used
            and info.get("args", "") == st.get("args", "")
            and st["round"] - 1 <= info.get("base_round", -9) <= st["round"]
            and js.with_suffix(".npy").exists()
        )
        print(
            f"{js.stem}: 回{info.get('base_round')}・{info.get('games', 0):,}局 → {'混ぜる' if ok else '使わない'}"
        )
        if ok:
            shutil.copy(js.with_suffix(".npy"), dst / f"pc_{js.stem}.npy")
            shutil.copy(js, dst / f"pc_{js.stem}.json")
            used.append(info["id"])
    st["used_extra"] = used[-100:]
    (root / "state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")


def note(a) -> None:
    """直前の `match`（--out root/last_match.json）を最後の回の記録に足す。"""
    root = Path(a.root)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    m = root / "last_match.json"
    if st["history"] and m.exists():
        st["history"][-1]["fast_vs_start"] = json.loads(m.read_text(encoding="utf-8"))
        m.unlink()
    write_progress(root, st)


def average_cmd(a) -> None:
    from carcassonne.mass_selfplay import average

    root = Path(a.root)
    outs = [Path(x) for x in a.outs if Path(x).exists() and Path(x).with_suffix(".json").exists()]
    if not outs:
        print("ジョブの結果がありません。何もしません")
        return
    infos = [json.loads(o.with_suffix(".json").read_text(encoding="utf-8")) for o in outs]
    p = average([np.load(o) for o in outs])
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    st["round"] += 1
    g = sum(i["games"] for i in infos)
    st["games"] += g
    st["positions"] += sum(i["positions"] for i in infos)
    st["history"].append(
        {
            "round": st["round"],
            "time": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
            "jobs": len(outs),
            "games": g,
            "loss": round(float(np.mean([i["loss"] for i in infos])), 3),
            "total_games": st["games"],
        }
    )
    np.save(root / "current.npy", p)
    if st["round"] % a.keep_every == 0:
        (root / "snap").mkdir(exist_ok=True)
        np.save(root / "snap" / f"r{st['round']:04d}.npy", p)
    write_progress(root, st)
    print(f"回 {st['round']}: {len(outs)} ジョブ・{g:,} 局（累計 {st['games']:,} 局）")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("work")
    s.add_argument("--init", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--minutes", type=float, default=60)
    s.add_argument("--workers", type=int, default=0)
    s.add_argument(
        "--eps", type=float, default=0.0, help="無作為に指す確率（0.05 は手元の試しで弱くなった）"
    )
    s.add_argument("--batch", type=int, default=32, help="この局数ごとに学ぶ")
    s.add_argument("--lr", type=float, default=1e-4)
    s.add_argument("--lam", type=float, default=0.7)
    s.add_argument("--fixed-lin", action="store_true", help="線形の部分は学ばない")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument(
        "--search",
        action="store_true",
        help="将棋・チェス式（R-030）: 上位の手を相手の返し手まで読んで指し、読みの値と結果を混ぜて学ぶ",
    )
    s.add_argument("--topk", type=int, default=3, help="--search で返し手まで読む上位の手の数")
    s.add_argument("--mix", type=float, default=0.3, help="--search の目標で結果（TD）を混ぜる割合")
    s = sub.add_parser("init")
    s.add_argument("--root", required=True)
    s.add_argument("--net", default=str(ROOT / "models" / "nnue_standard.npy"))
    s.add_argument("--champion", default=str(ROOT / "models" / "eval_champion.npy"))
    s.add_argument(
        "--args", default="", help="work に足す引数（例: --search --batch 8）。状態に記録する"
    )
    s = sub.add_parser("args")
    s.add_argument("--root", required=True)
    s = sub.add_parser("average")
    s.add_argument("--root", required=True)
    s.add_argument("--outs", nargs="+", required=True)
    s.add_argument("--keep-every", type=int, default=10, help="この回ごとに重みを snap/ に残す")
    s = sub.add_parser("match")
    s.add_argument("--a", required=True)
    s.add_argument("--b", required=True)
    s.add_argument("--decks", type=int, default=500)
    s.add_argument("--start", type=int, default=900000)
    s.add_argument("--workers", type=int, default=0)
    s.add_argument("--out", default="")
    s = sub.add_parser("extras")
    s.add_argument("--root", required=True)
    s.add_argument("--src", required=True)
    s.add_argument("--dst", required=True)
    s = sub.add_parser("gate")
    s.add_argument("--logs", nargs="+", required=True)
    s.add_argument("--cand", required=True)
    s.add_argument("--state", required=True)
    s.add_argument("--root", required=True)
    s.add_argument("--run", default="")
    s.add_argument("--min-games", type=int, default=300)
    s = sub.add_parser("note")
    s.add_argument("--root", required=True)
    a = ap.parse_args()
    {
        "work": work,
        "init": init,
        "average": average_cmd,
        "match": match,
        "note": note,
        "gate": gate,
        "args": args_cmd,
        "extras": extras,
    }[a.cmd](a)


if __name__ == "__main__":
    main()
