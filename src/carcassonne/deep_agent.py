"""シャラクソンヌ（深層学習のAI、docs/PLAY_DEEP.md）を Python から使う。

局面と探索は ccarcassonne の WASM、網は onnxruntime-node。どちらも node で動くので、
`scripts/deep_server.mjs` を子プロセスとして起動し、1行の JSON でやり取りする。
onnxruntime-node は外から持ち込むライブラリなので、Actions でだけ入れる
（`npm i --no-save --ignore-scripts onnxruntime-node@1.22.0`）。テストでは fake=True か環境変数 CARCASSONNE_DEEP_FAKE=1（一様な方策・価値0）で動かす。
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .state import Move, State

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "scripts" / "deep_server.mjs"
MODEL_JSON = ROOT / "docs" / "deep" / "model.json"
SIMS = 3200  # 対戦ページと同じ探索の回数（scripts/build_play_page.py の DEEP）


def model_info() -> dict:
    """網の名前など（docs/deep/model.json）。"""
    return json.loads(MODEL_JSON.read_text(encoding="utf-8"))


@dataclass
class DeepOption:
    move: Move
    visits: int
    q: float  # 手番側から見た根の手の値（[-1, 1]）


class DeepAgent:
    """シャラクソンヌで指す。act(state, rng) は他のエージェントと同じ形。"""

    def __init__(
        self, sims: int = SIMS, max_ms: int = 0, fake: bool | None = None, threads: int = 1
    ) -> None:
        if fake is None:  # テストで子プロセス（record_habits.py など）にも fake を渡すため
            fake = os.environ.get("CARCASSONNE_DEEP_FAKE") == "1"
        node = shutil.which("node")
        if node is None:
            raise RuntimeError("node が必要")
        self.sims, self.max_ms = sims, max_ms
        arg = json.dumps({"fake": fake, "threads": threads})
        self.proc = subprocess.Popen(
            [node, str(SERVER), arg],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=ROOT,
        )
        hello = self._read()
        if not hello.get("ready"):
            raise RuntimeError(f"deep_server が起動しない: {hello}")
        self.name = hello["model"]

    def _read(self) -> dict:
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"deep_server が終了した（{self.proc.poll()}）")
        return json.loads(line)

    def ask(self, state: State, seed: int = 0, sims: int | None = None) -> dict:
        """state（手番側が指す局面）を探索した結果（move・sims・value・options）。"""
        req = {
            "deck": list(state.deck),
            "history": [list(h) for h in state.history],
            "maxSims": sims or self.sims,
            "maxMs": self.max_ms,
            "seed": seed,
        }
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        res = self._read()
        if "error" in res:
            raise RuntimeError(res["error"])
        return res

    def read(self, state: State) -> dict:
        """探索なしで網だけの勝率（対戦ページの「読み」と同じ）。どちらも先手の勝率 [0, 1]:
        now は state の局面（手番側がタイルを引いた後）、after は最後の手の直後（次に引くタイルの全種類で平均）。"""
        req = {"op": "read", "deck": list(state.deck), "history": [list(h) for h in state.history]}
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        res = self._read()
        if "error" in res:
            raise RuntimeError(res["error"])
        return res

    def act(self, state: State, rng=None) -> Move:
        seed = rng.randrange(1 << 30) if rng is not None else 0
        x, y, v, piece = self.ask(state, seed)["move"]
        return Move(x, y, v, piece)

    def analyze(self, state: State, seed: int = 0, sims: int | None = None) -> list[DeepOption]:
        """候補手を訪問数の多い順に返す（合法手が1つなら空）。"""
        res = self.ask(state, seed, sims)
        return [
            DeepOption(Move(*o["move"]), int(o["visits"]), float(o["q"])) for o in res["options"]
        ]

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.stdin.close()  # type: ignore[union-attr]
            self.proc.wait(timeout=30)

    def __del__(self) -> None:
        with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
            self.close()
