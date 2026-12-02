"""タイルの色と形（都市の輪郭・城壁・道）が、対戦ページ・クイズ（web/tile_art.js）と解説ページの図（scripts/board_svg.py）でそろっている。"""

import itertools
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import pytest
from board_svg import COL, city_anchor, city_shape, road_line, shield_anchor


def test_tile_colors_match_js():
    js = (ROOT / "web" / "tile_art.js").read_text(encoding="utf-8")
    block = js[js.index("const COL = {") : js.index("};", js.index("const COL = {"))]
    js_col = dict(re.findall(r'(\w+): "([^"]+)"', block))
    for k, v in COL.items():
        assert js_col.get(k) == v, f"{k}: tile_art.js={js_col.get(k)} board_svg.py={v}"


ALL_SIDES = [
    [0], [1], [2], [3], [0, 1], [1, 2], [2, 3], [0, 3], [0, 2], [1, 3],
    [0, 1, 2], [1, 2, 3], [0, 2, 3], [0, 1, 3], [0, 1, 2, 3],
]  # fmt: skip


def _js_geometry():
    node = shutil.which("node")
    if not node:
        pytest.skip("node がない")
    code = (
        "global.self = global;"
        f"require({json.dumps(str(ROOT / 'web' / 'tile_art.js'))});"
        f"const S = {json.dumps(ALL_SIDES)};"
        "console.log(JSON.stringify({"
        " city: [false, true].flatMap(r => S.map(s => { const [p] = TileArt.cityShapes(s, r); return {poly: p, walls: p.walls}; })),"
        " anchor: [false, true].flatMap(r => S.map(s => TileArt.cityAnchor(s, r))),"
        " shield: [false, true].flatMap(r => S.map(s => TileArt.shieldAnchor(s, r))),"
        " road: [[0,2],[1,3],[0,1],[1,2],[2,3],[0,3],[0]].map(s => TileArt.roadLine(s, 1)).concat([TileArt.roadLine([1], 3)]),"
        "}));"
    )
    out = subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _close(a, b):
    assert len(a) == len(b)
    for p, q in zip(a, b):
        assert abs(p[0] - q[0]) < 1e-9 and abs(p[1] - q[1]) < 1e-9, (p, q)


def test_tile_shapes_match_js():
    """都市の輪郭・城壁の線・盾の位置・道の線が、対戦ページ（JS）と解説ページの図（Python）で同じ。"""
    js = _js_geometry()
    cases = [(s, r) for r in (False, True) for s in ALL_SIDES]
    for (s, r), c, a, sh in zip(cases, js["city"], js["anchor"], js["shield"], strict=True):
        poly, walls = city_shape(s, r)
        _close(poly, c["poly"])
        assert len(walls) == len(c["walls"])
        for w, jw in zip(walls, c["walls"]):
            _close(w, jw)
        _close([city_anchor(s, r)], [a])
        _close([shield_anchor(s, r)], [sh])
    road_sides = [[0, 2], [1, 3], [0, 1], [1, 2], [2, 3], [0, 3], [0]]
    py_roads = [road_line(s, 1) for s in road_sides] + [road_line([1], 3)]
    for r, jr in zip(py_roads, js["road"]):
        _close(r, jr)


def test_city_shapes_are_simple():
    """見やすさの決まり: 1つの都市は多角形1つ。隣り合う2辺の都市は、別々の2都市（1辺ずつ）より十分大きい。"""

    def area(poly):
        return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, poly[1:] + poly[:1]))) / 2

    one = area(city_shape([0])[0])
    joined = area(city_shape([0, 1])[0])
    assert joined > 2 * one * 1.3, (joined, one)
    # 城壁はタイルのふち（継ぎ目）を通らない: 両端以外の点はタイルの内側
    for s in ALL_SIDES[:-1]:
        for w in city_shape(s)[1]:
            for x, y in w[1:-1]:
                assert 0 < x < 1 and 0 < y < 1, (s, x, y)


def test_walls_keep_clear_of_roads():
    """城壁が同じタイルの道（通り抜ける道）に触れない＝道と都市の間の草原が切れて見えない（2026-11 利用者の声）。"""
    from carcassonne.tiles import load_tileset

    road_half, wall_half, margin = 0.23 / 2, 0.075 / 2, 0.03
    for t in load_tileset().types:
        for v in t.variants:
            roads = [p for p in v.pieces if p.kind == "R"]
            for c in (p for p in v.pieces if p.kind == "C"):
                walls = city_shape(list(c.sides), bool(roads))[1]
                for r in roads:
                    if len(r.sides) < 2:
                        continue  # 行き止まりの道は都市の門で終わってよい
                    line = road_line(list(r.sides), len(roads))
                    pts = [
                        (a[0] + (b[0] - a[0]) * k / 10, a[1] + (b[1] - a[1]) * k / 10)
                        for a, b in itertools.pairwise(line)
                        for k in range(11)
                    ]
                    gap = min(
                        ((w[0] - q[0]) ** 2 + (w[1] - q[1]) ** 2) ** 0.5
                        for wl in walls
                        for w in wl
                        for q in pts
                    )
                    assert gap > road_half + wall_half + margin, (t, c.sides, r.sides, gap)


def _inside(poly, x, y):
    hit = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def test_shield_clear_of_meeple():
    """盾はミープルと重ならない角寄りの位置で、都市の外（草原・城壁・タイルのふち）にはみ出さない
    （2026-12 satou「ミープルが乗ると盾が付いているか分からない」）。全タイル・全向きで確かめる。"""
    from board_svg import SHIELD_R

    from carcassonne.tiles import load_tileset

    r = SHIELD_R  # tile_art.js の盾の大きさ（S*SHIELD_R）
    for t in load_tileset().types:
        for v in t.variants:
            wr = any(p.kind == "R" for p in v.pieces)
            for c in (p for p in v.pieces if p.kind == "C" and p.pennant):
                sides = list(c.sides)
                poly, walls = city_shape(sides, wr)
                ax, ay = shield_anchor(sides, wr)
                mx, my = city_anchor(sides, wr)
                box = [(ax + dx * r, ay + dy * r) for dx in (-1, 0, 1) for dy in (-1.1, 0, 1.35)]
                for x, y in box:
                    assert 0.02 < x < 0.98 and 0.02 < y < 0.98, (t.id, sides, x, y)
                    assert _inside(poly, x, y), (t.id, sides, x, y)
                    near = (
                        min(((w[0] - x) ** 2 + (w[1] - y) ** 2) ** 0.5 for wl in walls for w in wl)
                        if walls
                        else 1
                    )
                    assert near > 0.075 / 2, (t.id, sides, x, y, near)
                # ミープル（一辺の約0.27）と盾の中心が十分離れている
                assert ((ax - mx) ** 2 + (ay - my) ** 2) ** 0.5 > 0.23, (t.id, sides)
                # ミープルも都市の中で、城壁から離れている
                assert _inside(poly, mx, my)
                if walls:
                    assert (
                        min(
                            ((w[0] - mx) ** 2 + (w[1] - my) ** 2) ** 0.5 for wl in walls for w in wl
                        )
                        > 0.12
                    )


def test_meeple_svg_matches_js():
    """ミープルの立体の絵（厚み・光・白い縁）が、対戦ページ・クイズ（tile_art.js）と解説の図（board_svg.py）で同じ。"""
    from board_svg import meeple_svg

    node = shutil.which("node")
    if not node:
        pytest.skip("node がない")
    cases = [
        [12.5, 30.25, 17.28, "#d64541", False, 3],
        [100, 7, 13, "#2f6fd6", True, 11],
        [0.4, 99.9, 43.2, "#ef6a62", False, "a"],
        [64, 64, 100, "#6c9bf0", True, 0],
        [5, 5, 12, "#888", False, 2],
    ]
    code = (
        "global.self = global;"
        f"require({json.dumps(str(ROOT / 'web' / 'tile_art.js'))});"
        f"const C = {json.dumps(cases)};"
        "console.log(JSON.stringify(C.map(c => TileArt.meepleSvg(...c))));"
    )
    js = json.loads(
        subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout
    )
    for c, want in zip(cases, js):
        x, y, size, col, lying, uid = c
        assert meeple_svg(x, y, size, col, lying, uid) == want, c


def test_meeple_constants_match_js():
    from board_svg import MEEPLE, MEEPLE_D

    js = (ROOT / "web" / "tile_art.js").read_text(encoding="utf-8")
    assert f'const MEEPLE_D = "{MEEPLE_D}"' in js
    assert f"layers: {MEEPLE['layers']}," in js
    from board_svg import SHIELD_R

    assert f"const SHIELD_R = {SHIELD_R:g};".replace("0.", ".") in js
    for pose in ("stand", "lie"):
        line = next(ln for ln in js.splitlines() if ln.strip().startswith(f"{pose}: {{"))
        for key in ("m", "depth", "shadow", "light"):
            want = "[" + ", ".join(f"{v:g}".replace("0.", ".") for v in MEEPLE[pose][key]) + "]"
            assert f"{key}: {want}" in line, (pose, key, want, line)
