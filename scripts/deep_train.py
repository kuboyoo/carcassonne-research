"""R-035: シャラクソンヌ同士の自己対戦（deep_selfplay.mjs → deep_dataset.mjs）から網を学び直す。

AlphaZero / KataGo と同じ目標:
- 方策: 根の訪問数の割合（合法手だけ）との交差エントロピー。
- 価値: 終局の勝ち負け（手番側から 1 / 0 / -1）と tanh(価値 logit) の二乗誤差。
元の網（docs/deep/model.onnx）から小さな学習率で続きを学ぶ。

    python scripts/deep_train.py --data ds1 ds2 --out out/train --minutes 600
    # 途中で止まっても、同じ --out でもう一度動かせば続きから（out/train/ckpt.pt）
    # 終わると out/train/model.onnx（元と同じ入出力・半精度の重み）と out/train/summary.json

GPU（CUDA）があれば使う（PC の GTX 1070・Kaggle の T4）。T4 など半精度が速い GPU では自動で混合精度。
Kaggle は1回12時間までなので --minutes で区切り、残りは次の回に続きから。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


class Dataset:
    """deep_dataset.mjs が書いた配列（複数のフォルダをまとめて読む）。"""

    def __init__(self, dirs: list[str]) -> None:
        self.parts = []
        for d in dirs:
            d = Path(d)
            idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
            t = np.array(idx["t"], dtype=np.int64)
            toff = np.concatenate([[0], np.cumsum(t)])
            self.parts.append({
                "t": t, "toff": toff, "g": np.array(idx.get("g", np.zeros(len(t))), dtype=np.int64),
                "tokens": np.memmap(d / "tokens.f16", np.float16, "r"),
                "coords": np.memmap(d / "coords.i16", np.int16, "r"),
                "ntok": np.fromfile(d / "ntok.i32", np.int32),
                "glob": np.fromfile(d / "glob.f16", np.float16).reshape(-1, 60),
                "legal": np.fromfile(d / "legal.i32", np.int32),
                "loff": np.fromfile(d / "loff.i32", np.int32),
                "pi": np.fromfile(d / "pi.f32", np.float32),
                "z": np.fromfile(d / "z.f32", np.float32),
            })  # fmt: skip
        self.index = np.array(
            [(k, i) for k, p in enumerate(self.parts) for i in range(len(p["t"]))], dtype=np.int64
        )
        self.t = np.array([self.parts[k]["t"][i] for k, i in self.index], dtype=np.int64)
        self.game = np.array(
            [k * 10**7 + self.parts[k]["g"][i] for k, i in self.index], dtype=np.int64
        )

    def __len__(self) -> int:
        return len(self.index)

    def batch(self, rows: np.ndarray, torch, device):
        T = int(self.t[rows].max())
        n = len(rows)
        tokens = np.zeros((n, T, 88), np.float32)
        coords = np.zeros((n, T, 2), np.int32)
        ntok = np.zeros(n, np.int32)
        glob = np.zeros((n, 60), np.float32)
        z = np.zeros(n, np.float32)
        b_idx, flat, target = [], [], []
        for r, row in enumerate(rows):
            k, i = self.index[row]
            p = self.parts[k]
            t, o = int(p["t"][i]), int(p["toff"][i])
            tokens[r, :t] = p["tokens"][o * 88 : (o + t) * 88].reshape(t, 88)
            coords[r, :t] = p["coords"][o * 2 : (o + t) * 2].reshape(t, 2)
            ntok[r], glob[r], z[r] = p["ntok"][i], p["glob"][i], p["z"][i]
            a, b = p["loff"][i], p["loff"][i + 1]
            ids = p["legal"][
                a:b
            ]  # t*56 の平らな番号。T に広げても同じ番号のまま（行 = 番号 // 56）
            b_idx.append(np.full(b - a, r))
            flat.append(ids)
            target.append(p["pi"][a:b])
        t_ = lambda x, dt=None: torch.from_numpy(x).to(device, dt)
        return (
            (t_(tokens), t_(coords), t_(ntok), t_(glob)),
            t_(z),
            t_(np.concatenate(b_idx)).long(),
            t_(np.concatenate(flat)).long(),
            t_(np.concatenate(target)),
        )


def _legal_logp(pol, b_idx, flat, n, torch, device):
    """局面ごとの log-softmax（合法手だけで）。合法手を1列に並べた形で返す。"""
    logits = pol.float().flatten(1)[b_idx, flat]
    mx = torch.full((n,), -1e9, device=device).scatter_reduce(0, b_idx, logits, "amax")
    e = (logits - mx[b_idx]).exp()
    lse = mx + torch.zeros(n, device=device).index_add(0, b_idx, e).log()
    return logits - lse[b_idx]


def losses(net, ds, rows, torch, device, amp, teacher=None):
    """方策の交差エントロピー・価値の二乗誤差・目標のエントロピー・元の網からのずれ（方策の KL・価値の二乗差）。

    teacher（学ぶ前の網、固定）を渡すと、元の網から離れすぎないための項も返す
    （微調整で使う参照モデルへの KL の罰と同じ考え。teacher が無ければ 0）。"""
    x, z, b_idx, flat, target = ds.batch(rows, torch, device)
    with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
        pol, val = net(*x)
    n = len(rows)
    logp = _legal_logp(pol, b_idx, flat, n, torch, device)
    p_loss = -(torch.zeros(n, device=device).index_add(0, b_idx, target * logp)).mean()
    # 目標そのもののエントロピー（ここまでは下がりえない）を引いて見やすく
    ent = -(
        torch.zeros(n, device=device).index_add(0, b_idx, target * target.clamp_min(1e-12).log())
    ).mean()
    v_loss = (val.float().tanh() - z).pow(2).mean()
    kl_a = v_a = torch.zeros((), device=device)
    if teacher is not None:
        with torch.no_grad(), torch.autocast(device.type, dtype=torch.float16, enabled=amp):
            tpol, tval = teacher(*x)
        with torch.no_grad():
            tlogp = _legal_logp(tpol, b_idx, flat, n, torch, device)
        kl_a = (
            torch.zeros(n, device=device).index_add(0, b_idx, tlogp.exp() * (tlogp - logp)).mean()
        )
        v_a = (val.float().tanh() - tval.float().tanh()).pow(2).mean()
    return p_loss, v_loss, ent, kl_a, v_a


def batches(ds: Dataset, rows: np.ndarray, size: int, rng: np.random.Generator) -> list[np.ndarray]:
    """トークン数の近い局面をまとめて埋め草を減らす（並べ替えは大きなかたまりの中だけ）。"""
    rows = rng.permutation(rows)
    out = []
    chunk = size * 64
    for s in range(0, len(rows), chunk):
        c = rows[s : s + chunk]
        c = c[np.argsort(ds.t[c], kind="stable")]
        out += [c[j : j + size] for j in range(0, len(c), size)]
    order = rng.permutation(len(out))
    return [out[i] for i in order]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", nargs="+", required=True)
    ap.add_argument("--init", default=str(ROOT / "docs/deep/model.onnx"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--wd", type=float, default=1e-4)
    ap.add_argument("--value-weight", type=float, default=1.0)
    # 元の網から離れすぎないように（R-035 の2回目は価値が悪くなって負けた）。0 なら使わない
    ap.add_argument("--anchor", type=float, default=0.0, help="元の網の方策との KL の重み")
    ap.add_argument("--value-anchor", type=float, default=0.0, help="元の網の価値との二乗差の重み")
    ap.add_argument("--val-frac", type=float, default=0.05)
    ap.add_argument("--minutes", type=float, default=660)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    import torch
    from deep_net import export_onnx, load_onnx

    t_start = time.time()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    amp = (
        device.type == "cuda" and torch.cuda.get_device_capability()[0] >= 7
    )  # 1070 は半精度が遅い
    torch.set_num_threads(max(1, torch.get_num_threads()))
    ds = Dataset(args.data)
    # 検証用は対局ごとに分ける（同じ対局の局面が両方に入らないように）
    games = np.unique(ds.game)
    val_games = np.random.default_rng(12345).permutation(games)[
        : max(1, int(len(games) * args.val_frac))
    ]
    is_val = np.isin(ds.game, val_games)
    train_rows, val_rows = np.flatnonzero(~is_val), np.flatnonzero(is_val)
    n_val = len(val_rows)
    steps_per_epoch = (len(train_rows) + args.batch - 1) // args.batch
    total = int(steps_per_epoch * args.epochs)
    if args.max_steps:
        total = min(total, args.max_steps)
    print(f"device {device} amp {amp} positions {len(ds)} (val {n_val}) steps {total}", flush=True)

    net = load_onnx(args.init).to(device)
    net.fused = True
    teacher = None
    if args.anchor or args.value_anchor:
        teacher = load_onnx(args.init).to(device).eval()
        teacher.fused = True
        for q in teacher.parameters():
            q.requires_grad_(False)
    opt = torch.optim.AdamW(net.parameters(), lr=args.lr, weight_decay=args.wd)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / 200) * max(0.05, 1 - s / max(1, total))
    )
    scaler = torch.amp.GradScaler(enabled=amp)
    step, history = 0, []
    ck = out / "ckpt.pt"
    if ck.exists():  # 続きから
        state = torch.load(ck, map_location=device, weights_only=False)
        net.load_state_dict(state["net"])
        opt.load_state_dict(state["opt"])
        sched.load_state_dict(state["sched"])
        scaler.load_state_dict(state["scaler"])
        step, history = state["step"], state["history"]
        print(f"resume from step {step}", flush=True)

    def evaluate() -> dict:
        net.eval()
        tot = np.zeros(5)
        with torch.no_grad():
            for b in batches(ds, val_rows, args.batch, np.random.default_rng(0)):
                r = losses(net, ds, b, torch, device, amp, teacher)
                tot += np.array([float(t) for t in r]) * len(b)
        net.train()
        p, v, e, ka, va = tot / len(val_rows)
        out = {
            "step": step,
            "policy_ce": round(p, 4),
            "policy_kl": round(p - e, 4),
            "value_mse": round(v, 4),
        }
        if teacher is not None:
            out |= {"anchor_kl": round(ka, 4), "anchor_value": round(va, 4)}
        return out

    if not history:
        history.append(evaluate())
        print("val", history[-1], flush=True)

    def save() -> None:
        tmp = out / "ckpt.tmp"
        torch.save({"net": net.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "scaler": scaler.state_dict(), "step": step, "history": history}, tmp)  # fmt: skip
        tmp.replace(ck)

    epoch = step // steps_per_epoch
    stopped = False
    while step < total and not stopped:
        rng = np.random.default_rng(args.seed * 1000 + epoch)
        order = batches(ds, train_rows, args.batch, rng)
        for b in order[step - epoch * steps_per_epoch :]:
            p, v, _, ka, va = losses(net, ds, b, torch, device, amp, teacher)
            loss = p + args.value_weight * v + args.anchor * ka + args.value_anchor * va
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            step += 1
            if step % 50 == 0:
                print(f"step {step}/{total} policy {float(p):.3f} value {float(v):.3f} "
                      f"{(time.time() - t_start) / 60:.1f}min", flush=True)  # fmt: skip
            if step % 1000 == 0 or step == total:
                history.append(evaluate())
                print("val", history[-1], flush=True)
                save()
            if step >= total:
                break
            if (time.time() - t_start) / 60 > args.minutes:
                print("time limit: saved, run again with the same --out to continue", flush=True)
                save()
                stopped = True
                break
        epoch += 1
    if step >= total:
        if history[-1]["step"] != step:
            history.append(evaluate())
        save()
        net.fused = False
        export_onnx(net, str(out / "model.onnx"))
        print("exported", out / "model.onnx", flush=True)
    (out / "summary.json").write_text(
        json.dumps({"done": step >= total, "step": step, "total": total, "positions": len(ds), "history": history,
                    "args": vars(args), "device": str(device)}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )  # fmt: skip


if __name__ == "__main__":
    main()
