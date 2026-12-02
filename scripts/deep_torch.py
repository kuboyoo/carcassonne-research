"""R-035 の下調べ: PyTorch で組み直した網（scripts/deep_net.py）が元の model.onnx と同じ答えを出すか、
学べるか、書き出した ONNX が元と同じに動くかを確かめる。外のライブラリなので Actions でだけ動かす。

    pip install torch onnx onnxruntime
    node scripts/deep_probe.mjs '{"out":"out/probe.json"}'
    python scripts/deep_torch.py out/probe.json --export out/model_rt.onnx
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def inputs(p, torch, batch=1):
    t = p["t"]
    return (
        torch.tensor(p["tokens"], dtype=torch.float32).view(1, t, 88).repeat(batch, 1, 1),
        torch.tensor(p["coords"], dtype=torch.int32).view(1, t, 2).repeat(batch, 1, 1),
        torch.tensor([p["nTokens"]] * batch, dtype=torch.int32),
        torch.tensor(p["globals"], dtype=torch.float32).view(1, 60).repeat(batch, 1),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("probe")
    ap.add_argument("--export")
    args = ap.parse_args()
    import numpy as np
    import torch
    from deep_net import export_onnx, load_onnx

    net = load_onnx(str(ROOT / "docs/deep/model.onnx")).eval()
    print("params", sum(p.numel() for p in net.parameters()))
    probe = json.loads(Path(args.probe).read_text(encoding="utf-8"))
    worst_p = worst_v = worst_lp = 0.0
    for p in probe["positions"]:
        with torch.no_grad():
            pol, val = net(*inputs(p, torch))
        ref = torch.tensor(p["policy"]).view_as(pol)
        worst_p = max(worst_p, float((pol - ref).abs().max()))
        worst_v = max(worst_v, float((val.flatten() - torch.tensor(p["value"])).abs().max()))
        ids = torch.tensor(p["legalIds"])  # 合法手だけの確率で比べる（読みで使うのはここだけ）
        lp, lr = pol.flatten()[ids].log_softmax(0), ref.flatten()[ids].log_softmax(0)
        worst_lp = max(worst_lp, float((lp.exp() - lr.exp()).abs().max()))
    print(
        f"max |torch - ort|: policy logit {worst_p:.2e} legal prob {worst_lp:.2e} value {worst_v:.2e}"
    )
    net.fused = True
    with torch.no_grad():
        a = net(*inputs(probe["positions"][3], torch))
    net.fused = False
    with torch.no_grad():
        b = net(*inputs(probe["positions"][3], torch))
    print(f"fused attention diff {float((a[0] - b[0]).abs().max()):.2e}")
    # 学べるか（逆伝播と1歩の時間、CPU）
    p, B = probe["positions"][0], 32
    x = inputs(p, torch, B)
    opt = torch.optim.AdamW(net.parameters(), lr=1e-6)
    net.train()
    net.fused = True
    for k in range(3):
        t0 = time.time()
        pol, val = net(*x)
        loss = pol.pow(2).mean() + val.pow(2).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        print(
            f"step {k}: batch {B} x {p['t']} tokens {time.time() - t0:.2f}s loss {float(loss):.3f}"
        )
    if args.export:
        import onnxruntime as ort

        net = load_onnx(str(ROOT / "docs/deep/model.onnx"))
        export_onnx(net, args.export)
        print(
            "exported",
            args.export,
            Path(args.export).stat().st_size,
            "bytes (元",
            (ROOT / "docs/deep/model.onnx").stat().st_size,
            ")",
        )
        sess = ort.InferenceSession(args.export, providers=["CPUExecutionProvider"])
        worst_p = worst_v = 0.0
        for p in probe["positions"]:
            feed = {
                k: v.numpy()
                for k, v in zip(
                    ["tokens", "coords", "n_tokens", "globals"], inputs(p, torch), strict=True
                )
            }
            pol, val = sess.run(["policy", "value"], feed)
            worst_p = max(worst_p, float(np.abs(pol.ravel() - np.array(p["policy"])).max()))
            worst_v = max(worst_v, float(np.abs(val.ravel() - np.array(p["value"])).max()))
        print(f"exported onnx vs original: policy {worst_p:.2e} value {worst_v:.2e}")


if __name__ == "__main__":
    main()
