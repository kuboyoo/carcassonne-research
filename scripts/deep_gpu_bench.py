"""シャラクソンヌの網（docs/deep/model.onnx）の計算の速さを CPU と GPU で比べる（Kaggle の試運転用）。

    pip install onnxruntime-gpu onnx onnx2torch
    python scripts/deep_gpu_bench.py            # 結果は $RESEARCH_OUT/gpu_bench.json

自己対戦の読み（1手に数百回）はほぼ網の計算なので、局面を何個まとめて送ると1秒に何局面読めるかを測る。
onnxruntime（CPU・CUDA）と、学習に使う PyTorch（onnx2torch で変換、fp32 と fp16）の両方。外のライブラリなので Kaggle / Actions でだけ動かす。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "docs" / "deep" / "model.onnx"
TOKENS = 64  # 中盤の盤のタイル数くらい
BATCHES = (1, 8, 32, 128, 512)


def inputs(n: int, rng):
    import numpy as np

    return {
        "tokens": rng.standard_normal((n, TOKENS, 88)).astype(np.float32),
        "coords": rng.integers(-8, 8, size=(n, TOKENS, 2)).astype(np.int32),
        "n_tokens": np.full((n,), TOKENS, dtype=np.int32),
        "globals": rng.standard_normal((n, 60)).astype(np.float32),
    }


def timeit(fn, seconds: float = 3.0) -> float:
    fn()
    fn()
    k, t0 = 0, time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        fn()
        k += 1
    return (time.perf_counter() - t0) / k


def bench_ort(provider: str, rng) -> dict:
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = os.cpu_count() or 4
    s = ort.InferenceSession(str(MODEL), opts, providers=[provider])
    got = s.get_providers()
    res = {"providers": got}
    for n in BATCHES:
        x = inputs(n, rng)
        dt = timeit(lambda x=x: s.run(None, x))
        res[str(n)] = round(n / dt, 1)
        print(provider, n, res[str(n)], "局面/秒", flush=True)
    return res


def bench_torch(rng) -> dict:
    import onnx
    import torch
    from onnx2torch import convert

    net = convert(onnx.load(str(MODEL))).cuda().eval()
    res = {"gpu": torch.cuda.get_device_name(0)}
    for half in (False, True):
        m = net.half() if half else net
        key = "fp16" if half else "fp32"
        res[key] = {}
        for n in BATCHES:
            x = inputs(n, rng)
            t = [torch.from_numpy(x[k]).cuda() for k in ("tokens", "coords", "n_tokens", "globals")]
            if half:
                t[0], t[3] = t[0].half(), t[3].half()

            def f(t=t, m=m):
                with torch.no_grad():
                    m(*t)
                torch.cuda.synchronize()

            try:
                res[key][str(n)] = round(n / timeit(f), 1)
            except Exception as e:  # noqa: BLE001  fp16 で通らない演算があれば記録して続ける
                res[key][str(n)] = f"error: {type(e).__name__}: {e}"[:300]
            print("torch", key, n, res[key][str(n)], flush=True)
    # 学習1歩（fp32、batch 256）の時間
    net = net.float().train()
    opt = torch.optim.AdamW(net.parameters(), lr=1e-5)
    x = inputs(256, rng)
    t = [torch.from_numpy(x[k]).cuda() for k in ("tokens", "coords", "n_tokens", "globals")]

    def step():
        out = net(*t)
        loss = sum(
            o.float().pow(2).mean() for o in (out if isinstance(out, (list, tuple)) else [out])
        )
        opt.zero_grad()
        loss.backward()
        opt.step()
        torch.cuda.synchronize()

    try:
        res["train_step_b256_sec"] = round(timeit(step), 4)
    except Exception as e:  # noqa: BLE001
        res["train_step_b256_sec"] = f"error: {type(e).__name__}: {e}"[:300]
    return res


def main() -> None:
    import numpy as np

    rng = np.random.default_rng(0)
    out = {"cpu_count": os.cpu_count(), "tokens": TOKENS}
    try:
        import onnxruntime as ort
        import torch  # noqa: F401  CUDA の共有ライブラリを先に読ませる（onnxruntime-gpu が使う）

        if hasattr(ort, "preload_dlls"):
            ort.preload_dlls()
    except Exception as e:  # noqa: BLE001
        out["preload"] = str(e)
    for name, prov in (("ort_cpu", "CPUExecutionProvider"), ("ort_cuda", "CUDAExecutionProvider")):
        try:
            out[name] = bench_ort(prov, rng)
        except Exception as e:  # noqa: BLE001
            out[name] = f"error: {type(e).__name__}: {e}"[:300]
    try:
        out["torch"] = bench_torch(rng)
    except Exception as e:  # noqa: BLE001
        out["torch"] = f"error: {type(e).__name__}: {e}"[:300]
    dest = Path(os.environ.get("RESEARCH_OUT", "out")) / "gpu_bench.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
