"""ミープルを置ける場所の判定（docs/RULES.md「手番」3）を、盤面全体をたどり直すオラクルと比べる。

置いたタイルの2つの草原が盤を回り込んで1つに繋がり、片方の先に農民がいるとき、もう片方にも置けない。
3つのエンジン（state.py・fast.py・carcassonne_engine.js）が同じ答えを出すことを確かめる。
"""

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from carcassonne import Move, State, human_games, load_tileset
from carcassonne.fast import C0, Fast, G, field_touch_free, piece_free
from carcassonne.tiles import CITY, FIELD, ROAD

from .oracle import Oracle

TS = load_tileset()
ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

# 実際の対局（乱択と貪欲を混ぜた手）に出た局面: 山札（引いた順）、着手列 (x, y, 向き, 断片)、直す前は合法手に入っていた置けない手。
# 2番目は、置くタイルにじかに隣り合うミープルが1つも無い例（占有は離れた所から回ってくる）
POSITIONS = [
    (
        ["city_top_road_bend_right", "city_top", "chapel_with_road", "city_bottom_road_shield",
         "city_top_road_bend_right"],
        [(0, 1, 2, 0), (0, -1, 1, 0), (-1, 0, 1, 2), (1, -1, 1, 2)],
        [(1, 0, 1, 2)],
    ),
    (
        ["city_diagonal_top_right", "city_bottom_grass", "chapel_with_road", "three_split_road",
         "full_city_with_shield", "city_left_right", "city_top", "three_split_road", "city_top_straight_road",
         "straight_road", "city_top_straight_road", "city_top_road_bend_left", "city_top_road_bend_right"],
        [(0, 1, 1, None), (0, -1, 1, 0), (1, 0, 3, 2), (-1, 1, 1, 2), (0, -2, 0, None), (1, 1, 1, 1),
         (2, 0, 2, None), (-2, 1, 2, None), (1, -2, 3, 2), (-1, 2, 1, 2), (2, -1, 0, 2), (-2, 2, 0, 1)],
        [(-1, 0, 3, 2)],
    ),
    (
        ["city_top_crossroads", "chapel_with_road", "chapel_with_road", "bent_road", "straight_road",
         "city_bottom_grass", "straight_road", "city_diagonal_top_left_shield_road", "city_narrow_shield",
         "bent_road", "city_top_straight_road", "city_top_crossroads"],
        [(1, 0, 2, 2), (-1, 0, 1, 0), (2, 0, 3, None), (0, -1, 0, None), (-1, 1, 0, None), (-1, 2, 3, None),
         (2, -1, 0, None), (1, 1, 3, 0), (-2, 2, 1, 0), (2, 1, 1, 0), (1, 2, 2, 3)],
        [(2, 2, 0, 5), (2, 2, 1, 5)],
    ),
]  # fmt: skip


def full_deck(ids) -> list[int]:
    """引いた順の種類に、残りのタイルを足した71枚の山札（JavaScript のエンジンは71枚を前提にする）。"""
    deck = [TS.index[i] for i in ids]
    rest = [i for i, t in enumerate(TS.types) for _ in range(t.count)]
    for t in [TS.start, *deck]:
        rest.remove(t)
    return deck + rest


def play(deck, moves):
    """着手列を指した局面を、Python のエンジン・オラクル・Numba のエンジンの3つで返す。"""
    st = State(deck, TS)
    oracle = Oracle(TS)
    oracle.board[(0, 0)] = (TS.start, 0)
    fast = Fast(TS)
    S = fast.new_game(deck)
    for x, y, vi, piece in moves:
        ti, player = st.current, st.player
        st.apply(Move(x, y, vi, piece))
        oracle.place((x, y), ti, vi, player, piece)
        fast.apply(S, x, y, ti, vi, piece)
    return st, oracle, fast, S


def legal(st: State) -> set:
    return {(m.x, m.y, m.variant, m.piece) for m in st.legal_moves()}


def oracle_legal(st: State, oracle: Oracle) -> set:
    """置ける場所はエンジンの列挙、ミープルを置ける断片はオラクル（置いた後の盤をたどり直す）で作った合法手。"""
    moves = set()
    for x, y, vi in st.placements():
        moves.add((x, y, vi, None))
        if st.supply[st.player] > 0:
            moves.update((x, y, vi, pi) for pi in oracle.free_pieces((x, y), st.current, vi))
    return moves


def fast_legal(st: State, fast: Fast, S) -> set:
    """置ける場所は Python の列挙、ミープルを置ける断片は Numba の piece_free で作った合法手。"""
    moves = set()
    for x, y, vi in st.placements():
        moves.add((x, y, vi, None))
        if st.supply[st.player] > 0:
            cell, g = (x + C0) * G + (y + C0), int(fast.T[11][st.current]) + vi
            for pi in range(len(TS.types[st.current].variants[vi].pieces)):
                if piece_free(S, fast.T, fast.P, cell, g, pi):
                    moves.add((x, y, vi, pi))
    return moves


@pytest.mark.parametrize("ids, moves, forbidden", POSITIONS)
def test_farmer_cannot_join_an_occupied_field_around_the_board(ids, moves, forbidden):
    st, oracle, fast, S = play(full_deck(ids), moves)
    assert not set(forbidden) & legal(st)
    assert legal(st) == oracle_legal(st, oracle) == fast_legal(st, fast, S)
    for x, y, vi, piece in forbidden:
        assert (x, y, vi, None) in legal(st)  # タイルは置ける。置けないのはその草原の農民だけ
        # 棋譜の再生（apply）は、直す前のページが置かせたこの手を通す（Numba の apply_move は元から検査しない）
        again, _, _, _ = play(full_deck(ids), [*moves, (x, y, vi, piece)])
        assert len(again.history) == len(moves) + 1


def test_apply_still_rejects_a_farmer_next_to_an_occupied_field():
    """棋譜の再生で通すのは、じかに接する草原に誰もいない農民だけ。農民のいる草原にじかに繋がる断片は、再生でも置けない。"""
    ids, moves, forbidden = POSITIONS[0]
    st, _, fast, S = play(full_deck(ids), moves)
    x, y, vi, piece = forbidden[0]
    pieces = TS.types[st.current].variants[vi].pieces
    cell, g = (x + C0) * G + (y + C0), int(fast.T[11][st.current]) + vi
    direct = [
        pi for pi, p in enumerate(pieces) if p.kind == FIELD and not field_touch_free(S, fast.T, fast.P, cell, g, pi)
    ]  # fmt: skip
    assert direct and piece not in direct
    with pytest.raises(ValueError):
        st.apply(Move(x, y, vi, direct[0]))


def test_stored_human_games_still_replay():
    """受け取り済みの人との対局は、直したあとも Python のエンジンと再生ページの両方で最後まで再生できる。
    2026-12-06 より前の対局には、いまは置けない農民の手を含むものがある（data/human_games.jsonl は足すだけで、直さない）。"""
    games = human_games.load(ROOT / "data" / "human_games.jsonl")
    old_rule = 0
    for rec in games:
        st = State(rec["deck"], TS)
        for x, y, v, p in rec["moves"]:
            m = Move(x, y, v, None if p < 0 else p)
            old_rule += m not in st.legal_moves()
            st.apply(m)
        assert st.over and list(st.scores) == rec["scores"]
    assert old_rule >= 1  # 実際に、いまは置けない手を含む対局がある
    if NODE is None:
        return
    for k in range(0, len(games), 20):  # 棋譜は引数で渡すので、長くなりすぎないよう分ける
        part = games[k : k + 20]
        r = subprocess.run(
            [NODE, str(ROOT / "tests" / "play_js_harness.js"),
             json.dumps({"cmd": "replay", "records": part, "ply": 0})],
            capture_output=True, text=True, check=True, timeout=600,
        )  # fmt: skip
        out = json.loads(r.stdout)["out"]
        assert [o.get("error") for o in out] == [None] * len(part)
        assert [o["end"]["scores"] for o in out] == [rec["scores"] for rec in part]


@pytest.mark.parametrize("seed", range(8))
def test_legal_moves_match_oracle_in_random_games(seed):
    rng = random.Random(seed)
    deck = State.new_game(seed).deck
    moves, checked = [], 0
    st, oracle, fast, S = play(deck, moves)
    while not st.over:
        # オラクルは1手ごとに盤面全体をたどるので、局面は一部だけ比べる
        if len(moves) % 4 == seed % 4:
            assert legal(st) == oracle_legal(st, oracle) == fast_legal(st, fast, S), len(moves)
            checked += 1
        # 農民を多めに置く（草原の占有が絡む局面を増やす）
        options = st.legal_moves()
        farmers = [m for m in options if m.piece is not None
                   and TS.types[st.current].variants[m.variant].pieces[m.piece].kind == FIELD]  # fmt: skip
        m = rng.choice(farmers if farmers and rng.random() < 0.3 else options)
        ti, player = st.current, st.player
        st.apply(m)
        oracle.place((m.x, m.y), ti, m.variant, player, m.piece)
        fast.apply(S, m.x, m.y, ti, m.variant, m.piece)
        moves.append(m)
    assert checked >= 15


def test_only_fields_can_be_joined_around_the_board():
    """都市と道では起きない: 同じ種類の断片が2つ以上あるタイルでは、その断片はどれも辺を1つしか持たない
    （2つの地物を繋ぐ断片と、同じ種類の別の断片が、同じタイルに載らない）。fast.py と JavaScript が草原だけを見てよい理由。"""
    for tt in TS.types:
        for v in tt.variants:
            for kind in (CITY, ROAD):
                pieces = [p for p in v.pieces if p.kind == kind]
                assert len(pieces) < 2 or all(len(p.sides) == 1 for p in pieces), (tt.id, kind)


@pytest.mark.skipif(NODE is None, reason="node が必要")
@pytest.mark.parametrize("ids, moves, forbidden", POSITIONS)
def test_js_engine_has_the_same_legal_moves(ids, moves, forbidden):
    deck = full_deck(ids)
    st, history = State(deck, TS), []
    for x, y, vi, piece in moves:
        history.append([x, y, st.current, vi, piece])
        st.apply(Move(x, y, vi, piece))
    r = subprocess.run(
        [NODE, str(ROOT / "tests" / "play_js_harness.js"),
         json.dumps({"cmd": "legal", "deck": deck, "history": history})],
        capture_output=True, text=True, check=True, timeout=120,
    )  # fmt: skip
    js = {(x, y, vi, piece) for x, y, ti, vi, piece in json.loads(r.stdout)}
    assert js == legal(st)
