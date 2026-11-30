"""AlphaZero 型の自己対戦学習（BACKLOG R-032、仕組みは `carcassonne.az`）。

init:      状態フォルダを作る（最初の網は「標準」の NNUE を幅を広げて写したもの）
selfplay:  1つのジョブ。コアごとのプロセスが --minutes 分自己対戦し、記録を --out（npz）に書く。
           --refresh-cmd を渡すと、10分ごとにそれを実行して網を読み直す（学習役が進めた最新の網を使う）
train:     記録（npz、いくつでも）を再生して方策と価値を学び、状態フォルダの current.npy を進める
match:     AZ の探索どうし（または AZ と今の「最強」）を同じ山札で先後を入れ替えて対戦させる

python scripts/az_train.py init --root runs/az
python scripts/az_train.py selfplay --net runs/az/current.npy --minutes 5 --out runs/az/out/g0.npz
python scripts/az_train.py train --root runs/az --games runs/az/out/*.npz
"""

from __future__ import annotations

import argparse
import calendar
import json
import multiprocessing as mp
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

# 自己対戦の設定（KataGo の playout cap randomization: 4手に1手は本読み、ほかは軽い読み）
SP = dict(sims_full=160, sims_fast=32, p_full=0.25, temp_moves=8, cpuct=1.5, scale=20.0, fpu=0.1,  # noqa: C408
          noise_eps=0.25, noise_alpha=0.3)  # fmt: skip


def _sp_proc(args):
    net, minutes, seed, cfg = args
    from carcassonne.az import SelfPlay, upgrade
    from carcassonne.fast import Fast

    sp = SelfPlay(Fast(), seed, **cfg)
    p = upgrade(np.load(net))
    mt = os.path.getmtime(net)
    t0 = time.time()
    games = []
    while time.time() - t0 < minutes * 60:
        try:
            m = os.path.getmtime(net)
            if m != mt:
                p, mt = upgrade(np.load(net)), m
        except (OSError, ValueError):
            pass
        games.append(sp.play(p))
    return games


def selfplay(a) -> None:
    from carcassonne.az import save_games

    n = a.workers or mp.cpu_count()
    cfg = dict(SP)
    if a.cfg:
        cfg.update(json.loads(a.cfg))
    net = Path(a.net)
    jobs = [(str(net), a.minutes, a.seed * 1000 + i, cfg) for i in range(n)]
    t0 = time.time()
    with mp.get_context("spawn").Pool(n) as pool:
        res = pool.map_async(_sp_proc, jobs)
        while not res.ready():
            res.wait(600)
            if a.refresh_cmd and not res.ready():
                # 学習役が進めた最新の網に入れ替える（書き終えてから名前を変えるので、読みかけにならない）
                subprocess.run(a.refresh_cmd, shell=True, check=False)
        games = [g for r in res.get() for g in r]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"games": len(games), "seconds": round(time.time() - t0), "workers": n, "cfg": cfg}
    save_games(out, games, meta)
    out.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    print(f"{out}: {meta['games']} 局 {meta['seconds']} 秒 {n} プロセス", flush=True)


def init(a) -> None:
    from carcassonne.az import init_from_nnue

    root = Path(a.root)
    root.mkdir(parents=True, exist_ok=True)
    p = init_from_nnue(np.load(ROOT / a.net), H=a.H, H2=a.H2, HP=a.HP)
    np.save(root / "current.npy", p)
    np.save(root / "start.npy", p)
    st = {"gen": 0, "games": 0, "positions": 0, "history": [], "used": []}
    (root / "state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
    print(f"{root}: 最初の網（H={a.H}, H2={a.H2}, HP={a.HP}）")


_FILE: dict = {}  # このプロセスで最後に展開した記録（同じファイルの続きの塊を、展開し直さずに再生する）


def _open(path) -> dict:
    """記録 npz を展開して返す。直前と同じファイルなら使い回す（1ファイル約2万局。50局の塊ごとに全体を展開し直すと、
    展開が再生の数倍かかり学習役が5分の1の速さになっていた。2026-12-01）。"""
    key = str(path)
    if _FILE.get("key") != key:
        _FILE.clear()
        _FILE["d"] = dict(np.load(path))
        _FILE["key"] = key
    return _FILE["d"]


def _load_chunk(args):
    path, games, sample, seed = args
    from carcassonne.az import MAXP, Batch, load_positions
    from carcassonne.fast import Fast

    fast = Fast()
    d = _open(path)
    foff, poff = d["foff"], d["poff"]
    npos = sum(int(foff[g + 1] - foff[g]) for g in games)
    nrow = sum(int(poff[foff[g + 1]] - poff[foff[g]]) for g in games) + npos * MAXP
    b = Batch(npos + 1, nrow + 1)
    used = load_positions(fast, d, b, games=games, rng=np.random.default_rng(seed), sample=sample)
    # 使った分だけにして返す（プロセス間で受け渡す量を減らす）
    for k in ("VF", "VT", "VN", "Z"):
        setattr(b, k, getattr(b, k)[: b.n])
    for k in ("F", "TK", "NK", "TV", "TM", "PI"):
        setattr(b, k, getattr(b, k)[: b.r])
    return b, used


def _merge(bs):
    from carcassonne.az import Batch

    n = sum(b.n for b in bs)
    r = sum(b.r for b in bs)
    out = Batch(n, r)
    for b in bs:
        for k in ("VF", "VT", "VN", "Z"):
            getattr(out, k)[out.n : out.n + b.n] = getattr(b, k)[: b.n]
        for k in ("F", "TK", "NK", "TV", "TM", "PI"):
            getattr(out, k)[out.r : out.r + b.r] = getattr(b, k)[: b.r]
        out.gstart += [g + out.r for g in b.gstart]
        out.gpos += [g + out.n for g in b.gpos]
        out.n += b.n
        out.r += b.r
    return out


def _tw(i, W, shm_p, shm_g, plen, jobs, block, seed, conn):
    """学習の手伝い（1プロセス）: 自分の分の記録を再生して持ち、言われた数の局面の勾配を共有メモリに書く。"""
    from multiprocessing import shared_memory

    from carcassonne.az import Learner, views

    sp = shared_memory.SharedMemory(name=shm_p)
    sg = shared_memory.SharedMemory(name=shm_g)
    flat = np.ndarray((plen,), np.float64, buffer=sp.buf)
    gv = views(np.ndarray((W, plen), np.float64, buffer=sg.buf)[i])
    L = Learner(flat.copy())
    L.d = views(flat)  # 重みは親が共有メモリの上で直す
    rng = np.random.default_rng(seed)
    it = iter(jobs)
    B, perm, ptr = None, None, 0
    games = 0

    def next_block():
        nonlocal games
        pend, n = [], 0
        for job in it:
            b, used = _load_chunk(job)
            games += used
            pend.append(b)
            n += b.n
            if n >= block:
                break
        return _merge(pend) if pend and n > 0 else None

    try:
        while True:
            msg = conn.recv()
            if msg[0] == "stop":
                break
            k = msg[1]
            if B is None or ptr >= B.n:
                B = next_block()
                if B is None:
                    conn.send(("done", games))
                    continue
                perm, ptr = rng.permutation(B.n), 0
            pos = perm[ptr : ptr + k]
            ptr += len(pos)
            lv, lp, g, touched, lw = L.losses(B, pos)
            for key, v in g.items():
                if key == "E":  # 大きな埋め込みは、この歩で使った行だけ書く（親も使った行だけ読む）
                    gv[key][touched] = v[touched]
                else:
                    gv[key][...] = v
            conn.send(("ok", len(pos), lv, lp, lw, touched, games))
    finally:
        del flat, gv
        sp.close()
        sg.close()


def _worker_jobs(jobs, W, rng):
    """塊を手伝い W 人に分ける。各人はファイルを1つずつ順に（中の塊は無作為の順に）読む。展開を使い回すため。
    手伝いごとにファイルの順をずらし、同じ1歩に違うファイル（違う自己対戦のジョブ）の局面が混ざるようにする。"""
    files = sorted({j[0] for j in jobs})
    rank = dict(zip(files, rng.permutation(len(files)).tolist(), strict=True))
    nf = max(1, len(files))
    out = []
    for i in range(W):
        mine = jobs[i::W]  # jobs はすでに無作為の順
        off = i * nf // W
        out.append(sorted(mine, key=lambda j, off=off: (rank[j[0]] - off) % nf))
    return out


def _recv(conn, proc):
    """手伝いの返事を待つ。手伝いが落ちていたら待ち続けずに止める。"""
    while not conn.poll(5):
        if not proc.is_alive():
            raise RuntimeError(f"学習の手伝いが止まりました（終了コード {proc.exitcode}）")
    return conn.recv()


def train(a) -> None:
    """記録を再生して学ぶ。W 個のプロセスがそれぞれ自分の分の記録を再生し、同じ1歩の勾配を分けて計算する
    （データ並列の同期 SGD。1歩の大きさ --bs は1プロセスのときと同じ。KataGo・Lc0 も複数の計算機で同じことをする）。"""
    from multiprocessing import shared_memory

    from carcassonne.az import HEAD, Learner, views

    root = Path(a.root)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    L = Learner(np.load(root / "current.npy"), lr=a.lr)
    opt = root / "adam.npz"
    if opt.exists() and L.load_opt(opt):
        print(f"Adam の状態を引き継ぎます（{L.step} 歩目から）", flush=True)
    rng = np.random.default_rng(a.seed)
    files = [f for f in a.games if Path(f).exists()]
    if not files:
        # 記録が1つも無いときは世代を進めない（2026-11-30 取り消した回が0局で世代を進めた）
        raise SystemExit("学ぶ記録がありません")
    total = sum(len(np.load(f)["full_t"]) for f in files)
    sample = a.sample
    if sample <= 0:
        # 自動: 前の世代の速さ（局面/秒）から、時間内に学べる局面の数を見積もり、すべての局から少しずつ学ぶ
        last = st["history"][-1] if st.get("history") else {}
        rate = last.get("positions", 0) / max(1, last.get("seconds", 0)) or 2000.0
        budget = rate * (a.max_minutes or 60) * 60 * 0.9
        sample = float(min(1.0, max(0.05, budget / max(1, total))))
        print(
            f"記録した局面 {total:,}、学べる見込み {budget:,.0f} → 1局の {sample:.0%} を使います",
            flush=True,
        )
    jobs = []
    for f in files:
        n = len(np.load(f)["z"])
        idx = list(range(n))
        for i in range(0, n, a.chunk):
            jobs.append((f, idx[i : i + a.chunk], sample, int(rng.integers(1 << 31))))
    rng.shuffle(jobs)
    t0 = time.time()
    W = max(1, a.workers or mp.cpu_count())
    work = _worker_jobs(jobs, W, rng)
    flat0 = L.packed()
    plen = len(flat0)
    sp = shared_memory.SharedMemory(create=True, size=flat0.nbytes)
    sg = shared_memory.SharedMemory(create=True, size=flat0.nbytes * W)
    flat = np.ndarray((plen,), np.float64, buffer=sp.buf)
    flat[:] = flat0
    m1, m2, step = L.m1, L.m2, L.step
    L.d = views(flat)
    L.m1, L.m2, L.step = m1, m2, step
    grads = np.ndarray((W, plen), np.float64, buffer=sg.buf)
    grads[:, :HEAD] = flat0[:HEAD]  # 各行の先頭に網の大きさを書いておく（views が読む）
    gsum = flat0.copy()
    gs = views(gsum)
    gvs = [views(grads[i]) for i in range(W)]
    # 手伝いの行列計算は1スレッドずつにする（各プロセスが全コアのスレッドを立てると取り合って3倍遅くなった）
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(v, "1")
    ctx = mp.get_context("spawn")
    procs, conns = [], []
    for i in range(W):
        pc, cc = ctx.Pipe()
        pr = ctx.Process(
            target=_tw,
            args=(i, W, sp.name, sg.name, plen, work[i], max(1, a.block // W),
                  int(rng.integers(1 << 31)), cc),
        )  # fmt: skip
        pr.start()
        procs.append(pr)
        conns.append(pc)
    per = max(1, a.bs // W)
    active = list(range(W))
    games_w = [0] * W
    npos = 0
    LV, LP, LW = [], [], []
    last_print = t0
    try:
        while active:
            for i in active:
                conns[i].send(("step", per))
            got = []
            for i in list(active):
                r = _recv(conns[i], procs[i])
                if r[0] == "done":
                    games_w[i] = r[1]
                    active.remove(i)
                else:
                    got.append((i, *r[1:]))
            if not got:
                break
            n = sum(x[1] for x in got)
            touched = np.unique(np.concatenate([x[5] for x in got]))
            for key, v in gs.items():
                if key == "E":
                    v[touched] = 0.0
                else:
                    v[...] = 0.0
            for i, k, lv, lp, lw, tch, gm in got:
                w = k / n
                for key, v in gs.items():
                    if key == "E":
                        v[tch] += gvs[i][key][tch] * w
                    else:
                        v += gvs[i][key] * w
                games_w[i] = gm
                LV.append(lv)
                LP.append(lp)
                LW.append(lw)
            L._adam(gs, touched)
            npos += n
            now = time.time()
            if now - last_print > 60:
                last_print = now
                k = 200
                print(
                    f"  {sum(games_w)} 局 {npos} 局面 点差 {np.mean(LV[-k:]):.1f} 勝敗 {np.mean(LW[-k:]):.3f} "
                    f"方策 {np.mean(LP[-k:]):.3f} {now - t0:.0f}秒",
                    flush=True,
                )
            if a.max_minutes and now - t0 > a.max_minutes * 60:
                break
    finally:
        for c in conns:
            try:
                c.send(("stop",))
            except (BrokenPipeError, OSError):
                pass
        for pr in procs:
            pr.join(timeout=30)
            if pr.is_alive():
                pr.terminate()
        packed = flat.copy()
        L.d = views(packed)
        del flat, grads, gvs
        for sm in (sp, sg):  # 落ちたときも共有メモリを残さない
            sm.close()
            sm.unlink()
    ngames = sum(games_w)
    np.save(root / "current.npy", L.packed())
    L.save_opt(opt)
    st["gen"] += 1
    st["games"] += ngames
    st["positions"] += npos
    row = {
        "gen": st["gen"],
        "time": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
        "games": ngames,
        "positions": npos,
        "value_mse": round(float(np.mean(LV)), 1) if LV else None,
        "policy_kl": round(float(np.mean(LP)), 4) if LP else None,
        "win_ce": round(float(np.mean(LW)), 4) if LW else None,
        "pa": round(float(L.d["pa"][0]), 4),
        "total_games": st["games"],
        "seconds": round(time.time() - t0),
    }
    st["history"].append(row)
    if a.run_id:
        st["last_run"] = a.run_id  # 次の学習は、この回の記録も混ぜて学ぶ（リプレイバッファ）
    snap = root / "snap"
    snap.mkdir(exist_ok=True)
    if st["gen"] % a.keep_every == 0:
        np.save(snap / f"gen{st['gen']:04d}.npy", L.packed())
    (root / "state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
    write_progress(root, st)
    print(json.dumps(row, ensure_ascii=False))


def write_progress(root: Path, st: dict) -> None:
    lines = [
        "# AlphaZero 型の自己対戦（R-032）の記録",
        "",
        f"世代 {st['gen']}・累計 {st['games']:,} 局・{st['positions']:,} 局面（本読みの手のみ）",
        "",
        "価値 = 終局の点差の二乗誤差（点²）、勝敗 = 勝ち負けの交差エントロピー（世代4から。0.69 が当てずっぽう）、方策 = 探索の訪問分布との KL（0に近いほど、網だけで探索と同じ手を選べる）。",
        "強さは az-gate.yml の判定（ブランチ az-gate の gate.md）を見る。",
        "",
        *[
            f"手元の PC {pc} の最新の記録: {t}（3時間より古ければ PC の push が止まっている）"
            for pc, t in sorted(st.get("extras_latest", {}).items())
        ],
        "",
        "| 世代 | 時刻(UTC) | 対局 | 局面 | 価値 | 勝敗 | 方策 | pa | 累計 |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for h in st["history"][-200:]:
        lines.append(
            f"| {h['gen']} | {h['time']} | {h['games']:,} | {h['positions']:,} | {h['value_mse']} | "
            f"{h.get('win_ce', '')} | {h['policy_kl']} | {h['pa']} | {h['total_games']:,} |"
        )
    (root / "progress.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def extras(a) -> None:
    """手元の PC の記録（--src の <名前>.npz と .json）のうち、まだ使っていない新しいものを --dst に写す。"""
    import shutil

    root = Path(a.root)
    st = json.loads((root / "state.json").read_text(encoding="utf-8"))
    used = set(st.get("used", []))
    dst = Path(a.dst)
    dst.mkdir(parents=True, exist_ok=True)
    src = Path(a.src)
    latest = st.setdefault("extras_latest", {})
    for js in sorted(src.glob("*.json")) if src.exists() else []:
        info = json.loads(js.read_text(encoding="utf-8"))
        pc = js.stem.split("-", 1)[0]
        if info.get("time", "") > latest.get(pc, ""):
            latest[pc] = info["time"]
        npz = js.with_suffix(".npz")
        # 2世代より古い網で指した記録は使わない（今の網から離れすぎる）
        if info.get("id") in used or not npz.exists() or info.get("gen", -99) < st["gen"] - 2:
            continue
        shutil.copy(npz, dst / f"pc_{js.stem}.npz")
        used.add(info["id"])
        print(f"手元の記録を使います: {js.stem}（{info.get('games')} 局、世代 {info.get('gen')}）")
    # PC の記録が届かなくなったら気づけるように（2026-12-01 1ファイル100MB超えで push が失敗し続けた）
    now = time.time()
    for pc, t in latest.items():
        age = (now - calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ"))) / 3600
        if age > 3:
            print(f"::warning::手元の PC {pc} の記録が {age:.1f} 時間届いていません（最新 {t}）")
    st["used"] = sorted(used)[-200:]
    (root / "state.json").write_text(json.dumps(st, indent=1), encoding="utf-8")


def gate(a) -> None:
    """az-gate.yml の集計: A（AlphaZero 型）対 B（今の最強）の記録をまとめ、root/gate.md に1行足す。"""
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
    a_name = next((n for n in names if n.startswith("az:")), None)
    st = json.loads(Path(a.state).read_text(encoding="utf-8")) if Path(a.state).exists() else {}
    day = time.strftime("%Y-%m-%d", time.gmtime())
    label = f"{day} 世代{st.get('gen', '?')}・累計{st.get('games', 0):,}局"
    md = root / "gate.md"
    if not md.exists():
        md.write_text(
            "# AlphaZero 型 対 今の最強（R-032、az-gate.yml）\n\n"
            "A = AlphaZero 型（方策＋価値の網で PUCT 探索）、B = 今の最強（対戦ページの「最強」）。新しい山札で先後を入れ替える。\n"
            "候補 = 勝率の95%区間の下が0.5を上回った回（採用の前に新しい山札でもう400局確かめる）。\n\n"
            "| 日 | 世代・累計 | A | 局数 | Aの勝率 [95%区間] | 平均得点差 | 判定 | 実行 |\n|---|---|---|---:|---|---:|---|---|\n",
            encoding="utf-8",
        )
    passed = False
    if a_name is None:
        row = f"| {day} | {label} | | 0 | | | 記録なし | {a.run} |"
    else:
        m = summarize_log(logs, a_name)
        passed = m.ci_low > 0.5 and m.games >= a.min_games
        row = (
            f"| {day} | {label} | {a_name.split(',eval=')[0]} | {m.games} | {m.win_rate:.3f} [{m.ci_low:.3f}, {m.ci_high:.3f}] |"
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
            f"AlphaZero 型の網が今の最強に勝ちました（{label}）。\n\n{row}\n\n"
            f"網: ブランチ az-gate の `{dst.relative_to(root)}`。採用の前に新しい山札でもう400局確かめ（BACKLOG R-032）、"
            "通れば最強（対戦ページも）に入れます。\n",
            encoding="utf-8",
        )
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"pass={'true' if passed else 'false'}\nlabel={label}\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("--root", required=True)
    p.add_argument("--net", default="models/nnue_standard.npy")
    p.add_argument("--H", type=int, default=64)
    p.add_argument("--H2", type=int, default=32)
    p.add_argument("--HP", type=int, default=32)
    p = sub.add_parser("selfplay")
    p.add_argument("--net", required=True)
    p.add_argument("--minutes", type=float, default=50)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", required=True)
    p.add_argument(
        "--cfg", default="", help='自己対戦の設定の上書き（JSON、例 {"sims_full": 400}）'
    )
    p.add_argument(
        "--refresh-cmd", default="", help="10分ごとに実行して --net を最新にするコマンド"
    )
    p = sub.add_parser("train")
    p.add_argument("--root", required=True)
    p.add_argument("--games", nargs="*", default=[])
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--bs", type=int, default=256, help="1歩の局面の数")
    p.add_argument("--epochs", type=int, default=1)
    p.add_argument("--chunk", type=int, default=50, help="作り直しの1単位の局数")
    p.add_argument("--block", type=int, default=20000, help="まとめて学ぶ局面の数")
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--keep-every", type=int, default=6)
    p.add_argument("--max-minutes", type=float, default=0)
    p.add_argument(
        "--sample",
        type=float,
        default=1.0,
        help="1局の記録した局面のうち学びに使う割合（無作為に選ぶ）。0 なら前の世代の速さから"
        "時間内に学びきれる割合を自動で決める",
    )
    p.add_argument(
        "--run-id", default="", help="この回の Actions の実行番号（次の回が記録を取りに来る）"
    )
    p = sub.add_parser("extras")
    p.add_argument("--root", required=True)
    p.add_argument("--src", required=True)
    p.add_argument("--dst", required=True)
    p = sub.add_parser("gate")
    p.add_argument("--logs", nargs="*", default=[])
    p.add_argument("--cand", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--run", default="")
    p.add_argument("--min-games", type=int, default=300)
    a = ap.parse_args()
    {"init": init, "selfplay": selfplay, "train": train, "extras": extras, "gate": gate}[a.cmd](a)


if __name__ == "__main__":
    main()
