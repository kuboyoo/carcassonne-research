"""シャラクソンヌの網（docs/deep/model.onnx）を PyTorch で組み直したもの（R-035）。

ONNX の計算グラフ（scripts/deep_graph.py で書き出したもの）を読んで、同じ計算を書いた:
- トークン（88次元）と全体の情報（60次元）をそれぞれ 1/16 して Linear→LayerNorm で 384次元に。全体は列の最後に足す。
- 位置の差（dx, dy を -7〜7 に丸めた 225通り、全体トークンとの間は 226 番目）ごとに、頭（8つ）ごとの足し算のバイアス。
- n_tokens より後ろ（埋め草）は見ない（-30000 を足す）。全体トークンはいつも見る。
- 前置き LayerNorm の Transformer 8層（幅384・頭8・MLP 1536・GELU）、最後に LayerNorm。
- 方策: 各トークン×56通りの logit。価値: 全体トークンから Linear→GELU→Linear の1つの logit（読みでは tanh して -1〜1）。

    from deep_net import load_onnx, export_onnx
    net = load_onnx("docs/deep/model.onnx")
    export_onnx(net, "out/model.onnx")   # 重みは半精度で持つ（元と同じ形）

torch・onnx は外のライブラリなので Actions（research-run.yml）か、学習する PC でだけ動かす。
"""

from __future__ import annotations

import torch
import torch.nn.functional as F
from torch import nn

WIDTH, LAYERS, HEADS, MLP = 384, 8, 8, 1536  # MLP は幅の4倍
TOKEN_DIM, GLOBAL_DIM, ACTIONS = 88, 60, 56
REL_RANGE = 7  # 位置の差は -7〜7 に丸める
REL_N = (2 * REL_RANGE + 1) ** 2  # 225（226番目は全体トークンとの間）


class Block(nn.Module):
    def __init__(self, width: int = WIDTH, heads: int = HEADS) -> None:
        super().__init__()
        self.heads = heads
        self.norm1 = nn.LayerNorm(width)
        self.qkv = nn.Linear(width, 3 * width)
        self.proj = nn.Linear(width, width)
        self.norm2 = nn.LayerNorm(width)
        self.mlp = nn.Sequential(
            nn.Linear(width, 4 * width), nn.GELU(), nn.Linear(4 * width, width)
        )

    def forward(self, h: torch.Tensor, bias: torch.Tensor, fused: bool) -> torch.Tensor:
        n, T, C = h.shape
        qkv = (
            self.qkv(self.norm1(h))
            .view(n, T, 3, self.heads, C // self.heads)
            .permute(2, 0, 3, 1, 4)
        )
        q, k, v = qkv[0], qkv[1], qkv[2]
        if fused:  # 学習用（GPU で速い）。計算は下と同じ
            o = F.scaled_dot_product_attention(q, k, v, attn_mask=bias)
        else:  # ONNX に書き出すとき
            a = (q @ k.transpose(-1, -2)) * (C // self.heads) ** -0.5 + bias
            o = a.softmax(-1) @ v
        h = h + self.proj(o.transpose(1, 2).reshape(n, T, C))
        return h + self.mlp(self.norm2(h))


class SharakuNet(nn.Module):
    """既定は元の網と同じ大きさ（幅384・8層・頭8）。小さな網（蒸留の生徒など）は width・layers を変える。"""

    def __init__(self, width: int = WIDTH, layers: int = LAYERS, heads: int = HEADS) -> None:
        super().__init__()
        self.token_embed = nn.Sequential(nn.Linear(TOKEN_DIM, width), nn.LayerNorm(width))
        self.global_embed = nn.Sequential(nn.Linear(GLOBAL_DIM, width), nn.LayerNorm(width))
        self.relative_bias = nn.Embedding(REL_N + 1, heads)
        self.blocks = nn.ModuleList(Block(width, heads) for _ in range(layers))
        self.norm = nn.LayerNorm(width)
        self.policy_head = nn.Linear(width, ACTIONS)
        self.value_head = nn.Sequential(nn.Linear(width, width), nn.GELU(), nn.Linear(width, 1))
        self.fused = False

    def forward(self, tokens, coords, n_tokens, globals_):
        x = self.token_embed(tokens * 0.0625)
        g = self.global_embed(globals_ * 0.0625)
        h = torch.cat([x, g.unsqueeze(1)], 1)
        T = h.shape[1]
        c = coords.long()
        d = (c.unsqueeze(1) - c.unsqueeze(2)).clamp(-REL_RANGE, REL_RANGE)  # [n,i,j] = c[j]-c[i]
        idx = (d[..., 0] + REL_RANGE) * (2 * REL_RANGE + 1) + d[..., 1] + REL_RANGE
        idx = F.pad(idx, (0, 1, 0, 1), value=REL_N)
        bias = self.relative_bias(idx).permute(0, 3, 1, 2)
        pos = torch.arange(T, device=h.device).unsqueeze(0)
        hidden = (pos >= n_tokens.long().unsqueeze(1)) & (pos != T - 1)
        bias = bias + hidden[:, None, None, :].to(bias.dtype) * -30000.0
        for blk in self.blocks:
            h = blk(h, bias.to(h.dtype), self.fused)
        h = self.norm(h)
        return self.policy_head(h[:, :-1]), self.value_head(h[:, -1]).squeeze(1)


def _onnx_weights(path: str) -> dict[str, torch.Tensor]:
    """ONNX の重みを PyTorch の名前に直す。MatMul の重み（名前なし）はグラフの使われ方から当てる。"""
    import onnx
    from onnx import numpy_helper

    m = onnx.load(path)
    raw = {
        i.name.removesuffix("_fp16"): numpy_helper.to_array(i).astype("float32")
        for i in m.graph.initializer
    }
    out = {
        k.removeprefix("network."): torch.from_numpy(v)
        for k, v in raw.items()
        if k.startswith("network.")
    }
    # MatMul の右側の重み（[in, out]）を、それを使うノードの出力名（/qkv_3/MatMul_output_0 など）から当てる
    for n in m.graph.node:
        if n.op_type != "MatMul" or n.input[1] not in raw or n.input[1].startswith("network."):
            continue
        scope = n.output[0].split("/")
        name = {
            "token_embed": "token_embed.0",
            "policy_head": "policy_head",
        }.get(scope[1])
        if name is None:  # ブロックの中: /qkv_3/..., /proj/..., /mlp/mlp.0_2/...
            part = scope[2] if scope[1] == "mlp" else scope[1]
            base, _, k = part.partition("_")
            name = (
                f"blocks.{int(k or 0)}.{'mlp.' + base.split('.')[1] if scope[1] == 'mlp' else base}"
            )
        out[f"{name}.weight"] = torch.from_numpy(raw[n.input[1]].T.copy())
    return out


def load_onnx(path: str) -> SharakuNet:
    net = SharakuNet()
    missing, unexpected = net.load_state_dict(_onnx_weights(path), strict=False)
    if missing or unexpected:
        raise ValueError(f"重みが合わない: missing={missing} unexpected={unexpected}")
    return net


def export_onnx(net: SharakuNet, path: str, opset: int = 17) -> None:
    """元の model.onnx と同じ入出力で書き出す。大きな重みは半精度で持ち、使う前に Cast で単精度に戻す。"""
    import onnx
    from onnx import helper, numpy_helper

    was_fused, net.fused = net.fused, False
    net = net.float().eval().cpu()
    t = 32
    ex = (
        torch.zeros(1, t, TOKEN_DIM),
        torch.zeros(1, t, 2, dtype=torch.int32),
        torch.tensor([t], dtype=torch.int32),
        torch.zeros(1, GLOBAL_DIM),
    )
    tmp = path + ".fp32"
    torch.onnx.export(
        net, ex, tmp, opset_version=opset, dynamo=False,
        input_names=["tokens", "coords", "n_tokens", "globals"], output_names=["policy", "value"],
        dynamic_axes={"tokens": {0: "n", 1: "t"}, "coords": {0: "n", 1: "t"}, "n_tokens": {0: "n"},
                      "globals": {0: "n"}, "policy": {0: "n", 1: "t"}, "value": {0: "n"}},
    )  # fmt: skip
    net.fused = was_fused
    m = onnx.load(tmp)
    keep, casts = [], []
    for init in m.graph.initializer:
        a = numpy_helper.to_array(init)
        if init.data_type == onnx.TensorProto.FLOAT and a.size > 64:
            keep.append(numpy_helper.from_array(a.astype("float16"), init.name + "_fp16"))
            casts.append(
                helper.make_node(
                    "Cast", [init.name + "_fp16"], [init.name], to=onnx.TensorProto.FLOAT
                )
            )
        else:
            keep.append(init)
    del m.graph.initializer[:]
    m.graph.initializer.extend(keep)
    nodes = casts + list(m.graph.node)
    del m.graph.node[:]
    m.graph.node.extend(nodes)
    onnx.checker.check_model(m)
    onnx.save(m, path)
    import os

    os.remove(tmp)
