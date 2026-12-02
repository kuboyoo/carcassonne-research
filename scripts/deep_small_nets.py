"""R-035 の下調べ: 小さな網（蒸留の生徒の候補）を乱数の重みで ONNX に書き出す。速さを比べるためだけのもの。

python scripts/deep_small_nets.py --out out/nets   # net-256x4.onnx など
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

SIZES = [(384, 4), (256, 6), (256, 4), (192, 4), (128, 4)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    import torch
    from deep_net import SharakuNet, export_onnx

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(0)
    for w, n in SIZES:
        net = SharakuNet(width=w, layers=n)
        path = out / f"net-{w}x{n}.onnx"
        export_onnx(net, str(path))
        print(
            path.name,
            sum(p.numel() for p in net.parameters()),
            "params",
            path.stat().st_size,
            "bytes",
        )


if __name__ == "__main__":
    main()
