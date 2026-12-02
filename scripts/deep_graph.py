"""R-035 の下調べ: docs/deep/model.onnx の計算グラフを読める文字に書き出す（PyTorch で同じ網を組み直すため）。

pip install onnx
python scripts/deep_graph.py > out/graph.txt
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    import onnx
    from onnx import numpy_helper

    m = onnx.load(str(ROOT / "docs/deep/model.onnx"))
    print("== initializers")
    for i in m.graph.initializer:
        a = numpy_helper.to_array(i)
        extra = f" = {a.tolist()}" if a.size <= 8 else ""
        print(f"{i.name} {list(a.shape)} {a.dtype}{extra}")
    print("== nodes")
    for n in m.graph.node:
        attrs = []
        for a in n.attribute:
            v = onnx.helper.get_attribute_value(a)
            if isinstance(v, onnx.TensorProto):
                arr = numpy_helper.to_array(v)
                v = arr.tolist() if arr.size <= 8 else f"tensor{list(arr.shape)}"
            elif isinstance(v, bytes):
                v = v.decode(errors="replace")
            attrs.append(f"{a.name}={v}")
        print(f"{n.op_type} {list(n.input)} -> {list(n.output)} {' '.join(attrs)}")


if __name__ == "__main__":
    main()
