"""Python からシャラクソンヌを使う仕組み（src/carcassonne/deep_agent.py・scripts/deep_server.mjs）。

網は使わず fake（一様な方策・価値0）で動かすので、onnxruntime-node は要らない。
"""

import random
import shutil

import pytest

from carcassonne.deep_agent import DeepAgent
from carcassonne.state import State

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node が必要")


def test_moves_are_legal_in_python_state():
    """Python の局面（山札と着手列）から作った局面で、返る手が毎手 Python の合法手で、候補は合法手の中。"""
    agent = DeepAgent(sims=16, fake=True)
    try:
        for seed in (3, 8):
            st = State.new_game(seed)
            rng = random.Random(seed)
            plies = 0
            while not st.over:
                legal = set(st.legal_moves())
                res = agent.ask(st, seed=plies, sims=16)
                assert tuple(res["move"]) in {tuple(m) for m in legal}
                for o in res["options"]:
                    assert tuple(o["move"]) in {tuple(m) for m in legal}
                # 途中から乱択で進めて、捨て札や終盤の局面も通す
                mv = agent.act(st, rng) if plies % 3 == 0 else rng.choice(st.legal_moves())
                st.apply(mv)
                plies += 1
            assert plies > 60
    finally:
        agent.close()
