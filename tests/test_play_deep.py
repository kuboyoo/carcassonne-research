"""対戦ページの「シャラクソンヌ」のAI（web/deep/、docs/PLAY_DEEP.md）の検証。

node で tests/play_deep_harness.mjs を実行する。網は使わない（決まった評価を渡す）ので、GPU もブラウザも要らない。
"""

import base64
import gzip
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from carcassonne import Move, State, load_tileset

from .test_joined_fields import POSITIONS, full_deck

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node が必要")
DEEP = ROOT / "docs" / "deep"


def run_js(args: dict):
    r = subprocess.run(
        [NODE, str(ROOT / "tests" / "play_deep_harness.mjs"), json.dumps(args)],
        capture_output=True, text=True, check=True, timeout=300,
    )  # fmt: skip
    return json.loads(r.stdout)


def play_data(lang: str = "") -> dict:
    text = (ROOT / "docs" / lang / "play_data.js").read_text(encoding="utf-8")
    return json.loads(text[text.index("{") : text.rindex("};") + 1])


def test_wasm_positions_match_js_engine():
    """山札と着手列から作り直した WASM の局面は、毎手、JS エンジンと同じタイルを持ち同じ合法手になる。"""
    res = run_js({"cmd": "replay", "seeds": [1, 2, 3]})
    assert res["positions"] > 150
    assert res["mismatches"] == []


@pytest.mark.parametrize("ids, moves, forbidden", POSITIONS)
def test_wasm_agrees_on_fields_joined_around_the_board(ids, moves, forbidden):
    """同じタイルの2つの草原が盤を回り込んで繋がる局面（docs/RULES.md「手番」3）でも、WASM と JS エンジンの合法手は同じ。
    直す前の棋譜にありうる置けない農民の手を含む着手列も、止まらずに再生できる。"""
    ts = load_tileset()
    deck = full_deck(ids)
    st, history = State(deck, ts), []
    for x, y, vi, piece in moves:
        history.append([x, y, st.current, vi, piece])
        st.apply(Move(x, y, vi, piece))
    bad = [[x, y, st.current, vi, piece] for x, y, vi, piece in forbidden]
    res = run_js({"cmd": "joined", "deck": deck, "history": history, "forbidden": bad})
    assert res["same"] and res["after"] == [True] * len(bad)


def test_move_is_legal_and_stops_at_the_limits():
    """1手は合法手で、探索は回数の上限か時間の上限の早いほうで止まる。時間で打ち切った後も続けて使える。"""
    search = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))["search"]
    limits = [[400, 1e9], [100000, 0], [200, 1e9]]
    res = run_js({"cmd": "move", "seed": 5, "plies": 20, "search": search, "limits": limits})
    full, cut, again = res["runs"]
    assert all(r["isLegal"] and r["increasing"] for r in res["runs"])
    assert full["sims"] == 400 == full["visits"] and full["progress"] > 10
    # 時間切れ（上限 0 ミリ秒）でも根の評価だけは済ませて手を返す
    assert cut["evals"] >= 1 and cut["sims"] <= res["legal"]
    assert again["sims"] == 200
    # 根では全合法手（この局面は192手）を一度に評価するが、網へは小さい束に分けて渡す（GPU のメモリを抑える）
    assert res["legal"] > 100 and search["rootExpandAll"]
    assert res["maxRows"] == search["leafBatch"]


def test_page_data_has_the_deep_level():
    """公開ページのデータにシャラクソンヌの強さがあり、網のファイルが model.json のとおり（大きさ・SHA-256）。"""
    meta = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))
    model = DEEP / meta["file"]
    assert (
        model.stat().st_size == meta["bytes"] < 50_000_000
    )  # GitHub の1ファイルの上限（100MB）と読み込みの重さ
    assert hashlib.sha256(model.read_bytes()).hexdigest() == meta["sha256"]
    langs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/play_data.js"))
    for lang, base in (("", "deep/"), *((lg, "../deep/") for lg in langs)):
        lv = play_data(lang)["levels"]["deep"]
        assert lv["label"]
        assert lv["deep"]["base"] == base and lv["deep"]["model"] == meta
        assert lv["deep"]["maxMs"] < 10000 and lv["deep"]["maxSims"] == 3200
        assert not {"sims", "eg"} & lv.keys()  # JS エンジンの探索の設定は持たない
    for name in (
        "deep_worker.js",
        "deep_player.mjs",
        "ccarcassonne.mjs",
        "ccarcassonne_core.mjs",
        "ccarcassonne_core.wasm",
        "research.mjs",
        "icon.png",
        "icon_lite.png",
        "icon_koedo.png",
        "icon_standard.png",
        "icon_greedy.png",
        "icon_human.png",
        "measure.html",
        "measure_worker.js",
    ):
        assert (DEEP / name).read_bytes() == (ROOT / "web" / "deep" / name).read_bytes()
    assert not (
        ROOT / "docs" / "en" / "deep"
    ).exists()  # 英語版は日本語版と同じものを読む（網を2つ置かない）


def test_deep_level_is_left_out_without_the_model(tmp_path, monkeypatch):
    """網（docs/deep/model.json）が無ければ、この強さを選択肢に出さない（ページは作れる）。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_play_page

    monkeypatch.setattr(build_play_page, "DEEP_MODEL", tmp_path / "model.json")
    assert "deep" not in build_play_page.play_data()["levels"]
    assert "strong" in build_play_page.play_data()["levels"]


def test_deep_games_are_accepted_as_records():
    """シャラクソンヌ・シャラクソンヌLite との対局の棋譜（level が "deep"・"lite"）も受け取れる。"""
    from carcassonne.human_games import LEVELS

    assert "deep" in LEVELS and "lite" in LEVELS


def test_page_data_has_the_lite_level():
    """シャラクソンヌLite は「最強」の次の強さで、網は lite.json のとおり。探索は CPU 向け（根の全展開なし・詰め 8）。"""
    meta = json.loads((DEEP / "lite.json").read_text(encoding="utf-8"))
    model = DEEP / meta["file"]
    assert model.stat().st_size == meta["bytes"] < 15_000_000  # スマホの回線で読む大きさ
    assert hashlib.sha256(model.read_bytes()).hexdigest() == meta["sha256"]
    assert meta["search"]["rootExpandAll"] is False and meta["search"]["tokenMultiple"] == 8
    full = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))
    assert meta["observation_fingerprint"] == full["observation_fingerprint"]
    langs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/play_data.js"))
    labels = set()
    for lang in ("", *langs):
        levels = play_data(lang)["levels"]
        assert list(levels)[:3] == ["deep", "lite", "strong"]
        assert levels["deep"]["net"] == "deep" and levels["lite"]["net"] == "lite"
        assert "Lite" in levels["lite"]["label"] and "deep" not in levels["lite"]
        labels.add(levels["lite"]["label"])
        lite = levels["deep"]["deep"]["lite"]
        assert lite["model"] == meta and lite["rereadSims"] == 400 and lite["threads"] == 4
        assert lite["coi"] is True and lite["icon"] != levels["deep"]["deep"]["icon"]
    assert len(labels) == len(langs) + 1  # 言語ごとに訳がある
    # 複数スレッド用の Service Worker はサイトの一番上に1つ（Worker のスクリプトの読み込みも通る場所）
    assert (ROOT / "docs" / "coi_sw.js").read_bytes() == (ROOT / "web" / "coi_sw.js").read_bytes()
    assert not (ROOT / "docs" / "en" / "coi_sw.js").exists()


def test_player_cards_name_the_ai_and_show_icons():
    """プレイヤー欄は「AI（シャラクソンヌ）」のように AI の名前を出し、どの強さにも人にもアイコンを出す（docs/PLAY_DEEP.md「アイコンと名前」）。"""
    d = play_data()["levels"]["deep"]["deep"]
    assert [who for who, _ in d["icons"]] == ["strong", "standard", "greedy", "human"]
    names = {d["icon"], d["lite"]["icon"], *(file for _, file in d["icons"])}
    assert len(names) == 6
    for name in names:
        png = (DEEP / name).read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 20_000  # 小さく出すので軽く
        assert int.from_bytes(png[16:20], "big") == int.from_bytes(png[20:24], "big") == 96
    html = (ROOT / "web" / "play.html").read_text(encoding="utf-8")
    assert '<img id="iconMe" class="plIcon"' in html and '<img id="iconAi" class="plIcon"' in html
    assert "`${NAME_AI}（${aiName(G.level)}）`" in html
    assert (
        'level === "deep" ? "シャラクソンヌ" : level === "lite" ? "シャラクソンヌLite" : level === "strong" ? "小江戸くん" : levelShort(level)'
        in html
    )
    js = (ROOT / "web" / "play_local.js").read_text(encoding="utf-8")
    assert "for (const [who, file] of d.icons) icons[who] = d.base + file;" in js
    # 開いたとき・対局を始めたときに読み込む絵を増やさない（docs/PERF.md の「ファイル数」）: 強さの選択の横は網のAIだけ、隠れた欄の絵は出るまで読み込まない
    assert 'setAiIcon($(sel + "Icon"), lv === "deep" || lv === "lite" ? lv : null)' in html
    assert html.count('loading="lazy"') >= 3


def test_lite_level_is_left_out_without_its_model(tmp_path, monkeypatch):
    """Lite の網（docs/deep/lite.json）が無ければ、「とても強い」を選択肢に出さない（シャラクソンヌは出す）。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_play_page

    monkeypatch.setattr(build_play_page, "DEEP_LITE_MODEL", tmp_path / "lite.json")
    levels = build_play_page.play_data()["levels"]
    assert "lite" not in levels and "lite" not in levels["deep"]["deep"]


def test_phones_and_tablets_are_told_apart_from_pcs():
    """スマホ・タブレットの見分け（iPadOS は Mac と名乗る）。2026-12-09 から強さの選択には使わない（docs/PLAY_DEEP.md「端末の区分」）が、関数は残す。"""
    cases = {
        "iphone": {"userAgent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Safari/604.1", "platform": "iPhone", "maxTouchPoints": 5},
        "ipad": {"userAgent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15", "platform": "MacIntel", "maxTouchPoints": 5},
        "android": {"userAgent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/131.0 Mobile Safari/537.36", "userAgentData": {"mobile": True}},
        "mac": {"userAgent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15", "platform": "MacIntel", "maxTouchPoints": 0},
        "windows_touch": {"userAgent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36", "platform": "Win32", "maxTouchPoints": 10, "userAgentData": {"mobile": False}},
        "linux": {"userAgent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0 Safari/537.36", "platform": "Linux x86_64"},
    }  # fmt: skip
    code = (
        "const { isMobile } = require(process.argv[1]); const c = JSON.parse(process.argv[2]);"
        "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k, v]) => [k, isMobile(v)]))))"
    )
    r = subprocess.run(
        [NODE, "-e", code, str(ROOT / "docs" / "play_local.js"), json.dumps(cases)],
        capture_output=True, text=True, check=True, cwd=ROOT / "docs",
    )  # fmt: skip
    assert json.loads(r.stdout) == {
        "iphone": True, "ipad": True, "android": True, "mac": False, "windows_touch": False, "linux": False,
    }  # fmt: skip


def test_hints_come_from_a_net_only_when_that_net_is_already_in_use():
    """おすすめの手は、ふだんは小江戸くん（網を読み込まない）。網のAIが出すのは、その強さと対局中か、その網を読み込んだ後だけ（docs/PERF.md・docs/PLAY_DEEP.md）。"""
    idle = {"deep": {"used": False}, "lite": {"used": False}}
    cases = {
        "default": [{}, idle],  # 既定の「やさしい」＋初心者モード: 網を読み込まない
        "vs_deep": [{"net": "deep"}, idle],
        "vs_lite": [{"net": "lite"}, idle],
        "deep_loaded": [{}, {"deep": {"used": True}, "lite": {"used": False}}],  # 「勝率を表示」を押した後
        "lite_loaded": [{}, {"deep": {"used": False}, "lite": {"used": True}}],
        "vs_lite_deep_loaded": [{"net": "lite"}, {"deep": {"used": True}, "lite": {"used": False}}],  # 強いほうが先
        "reread": [{"reread": True}, idle],  # 「深く読む」は Lite だけ
    }  # fmt: skip
    code = (
        "const { analyzeNets } = require(process.argv[1]); const c = JSON.parse(process.argv[2]);"
        "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k, v]) => [k, analyzeNets(...v)]))))"
    )
    r = subprocess.run(
        [NODE, "-e", code, str(ROOT / "web" / "play_local.js"), json.dumps(cases)],
        capture_output=True, text=True, check=True, cwd=ROOT / "web",
    )  # fmt: skip
    assert json.loads(r.stdout) == {
        "default": [], "vs_deep": ["deep"], "vs_lite": ["lite"], "deep_loaded": ["deep"], "lite_loaded": ["lite"],
        "vs_lite_deep_loaded": ["deep", "lite"], "reread": ["lite"],
    }  # fmt: skip
    js = (ROOT / "web" / "play_local.js").read_text(encoding="utf-8")
    # 対局中の強さの網を、採点とヒントの計算に渡す（再生の採点は渡さない ＝ 読み込んだ網だけ）
    assert js.count("net: DATA.levels[this.level].net") == 2
    assert "for (const net of analyzeNets(job, NETS)) {" in js


def test_the_page_routes_each_level_to_its_net_and_never_swaps_silently():
    """強さ「最強」は WebGPU の網だけ、「とても強い」は Lite の網だけで指す。おすすめの手は出したAIを書く（deep・lite・js）。"""
    js = (ROOT / "web" / "play_local.js").read_text(encoding="utf-8")
    assert 'const net = job.kind === "move" && DATA.levels[job.level].net;' in js
    assert "if (net) return deepCompute(net, job)" in js
    assert "return byAi(await deepCompute(net, job), net);" in js
    assert 'deep: { plan: ["gpu", "gpu"]' in js and 'lite: { plan: ["lite", "lite1"]' in js
    # 動かせなくなったら、黙らずに棋譜の欄に1行出して1つ下のAIに替える: シャラクソンヌ → Lite → 小江戸くん（2026-12-09 satou。
    # docs/PLAY_DEEP.md「メモリ」・「動かせないとき・落ちたとき」）
    assert (
        'if (level === "deep" && DATA.levels.lite && (await deepSupport()).lite) return { level: "lite", text: DEEP_FALLBACK_LITE };'
        in js
    )
    assert "this.events.push({ player: 1 - this.human_seat, text: fb.text });" in js
    # 落ちた端末の印は網ごと。ほかのタブで計算中なら落ちたとみなさない（BroadcastChannel で聞く）
    assert "deepBlock[net] = deepBlocked(net, alive);" in js
    assert (
        'if (job.reread) throw new Error("reread needs Lite");' in js
    )  # 「深く読む」を小江戸くんで代えない
    worker = (ROOT / "web" / "deep" / "deep_worker.js").read_text(encoding="utf-8")
    assert (
        'executionProviders: [mode === "lite" ? "wasm" : { name: "webgpu", ...(lib.ep || {}) }]'
        in worker
    )
    assert "if (nThreads === 1) URL.revokeObjectURL(blob);" in worker  # 複数スレッドでは URL を残す
    assert "rereadSims: CONFIG.rereadSims || 0" in worker


def test_read_maps_aux_outputs_to_the_board():
    """局面の読み（AIの読み）: 網の補助の出力（地物の帰属・最終得点）を、盤のタイルの断片と先手・後手の向きへ正しく移す。

    網の代わりの評価は、トークン k の欄 j で類 (k + j) % 4 が最大の帰属と、[自分 10, 相手 3] の得点を返す。
    タイルのトークンは frontier の後に置いた順に並び、欄は WASM の slot − 1（辺4→半辺8→修道院1）。"""
    res = run_js({"cmd": "read", "seed": 5, "plies": [0, 7, 8, 30], "aux": True})
    for x in res["reads"]:
        r, me = x["r"], x["player"]
        assert r["player"] == me
        assert len(r["owner"]) == len(x["board"]) > 0
        for (ox, oy, opi, probs), (bx, by, bpi, tok, _, _), slot in zip(
            r["owner"], x["board"], x["slots"]
        ):
            assert (ox, oy, opi) == (bx, by, bpi) and 1 <= slot <= 13
            assert abs(sum(probs) - 1) < 1e-5
            cls = (tok + slot - 1) % 4  # 0 誰もいない / 1 自分 / 2 相手 / 3 両方
            seat_cls = cls if cls in (0, 3) or me == 0 else 3 - cls  # 先手・後手の向きへ
            assert max(range(4), key=lambda i: probs[i]) == seat_cls
        assert r["score"] == ([10, 3] if me == 0 else [3, 10])
        assert r["diff"] == (7 if me == 0 else -7)
        assert (r["win"] > 0.5) == (me == 0)  # 手番の勝ちの見込み（value > 0）を先手の勝率へ


def test_read_without_aux_outputs():
    """補助の出力が無い網（今の model.onnx）でも、勝率だけは読める。"""
    res = run_js({"cmd": "read", "seed": 5, "plies": [3], "aux": False})
    r = res["reads"][0]["r"]
    assert r["owner"] is None and r["score"] is None and r["diff"] is None
    assert 0 < r["win"] < 1


def test_read_after_averages_over_the_next_tile():
    """手の良し悪しの印に使う「手の直後の勝率」（read の after）: 次に引くタイルの種類ごとに網を1回ずつ通して平均し、
    向きは先手の勝率。終局した局面は最終得点の勝敗。after を頼まない read には付かない。"""
    res = run_js({"cmd": "after", "seed": 5, "plies": [1, 2, 20]})
    for c in res["cases"]:
        r = c["r"]
        assert not c["plainHasAfter"]
        if c["over"]:
            a, b = c["scores"]
            assert (
                r["over"]
                and r["after"] == (1 if a > b else 0 if a < b else 0.5)
                and c["calls"] == 0
            )
            continue
        # 価値が一定の網: 次の手番（引いた人）から見た勝率が同じなので、平均も同じ（先手の向きへ直した値）
        assert abs(r["after"] - r["win"]) < 1e-6
        assert (r["after"] > 0.5) == (c["next"] == 0)
        # 今の局面の読み 2回（after あり・なし）+ 次に引きうる種類の数（基本セットは24種類まで）
        assert 3 <= c["calls"] <= 2 + 24


def test_analyze_has_the_js_engine_form():
    """おすすめの手（ヒント・採点）用の analyze は、JS エンジンの analyze と同じ形で、先頭は同じ探索の move の手。"""
    search = json.loads((DEEP / "model.json").read_text(encoding="utf-8"))["search"]
    res = run_js({"cmd": "analyze", "seed": 5, "plies": 12, "sims": 300, "search": search})
    assert res["keys"] == res["jsKeys"] == ["cell", "diff", "g", "piece", "visits"]
    assert res["allLegal"] and res["sorted"] and res["finite"] and res["sameAsMove"]
    assert res["n"] > 1 and res["visits"] >= 300 - 1


def test_page_data_has_the_analyze_budget():
    """おすすめの手の探索の上限（回数・時間）が公開ページのデータにある。"""
    lv = play_data()["levels"]["deep"]["deep"]
    assert lv["analyzeSims"] == 3200 and 0 < lv["analyzeMs"] <= lv["maxMs"]


def test_analyze_solves_the_last_three_tiles():
    """山札の残りが3枚以下なら、おすすめの手は読み切りの最善手で、人の手と2手だけを勝つ確率つきで返す（docs/PLAY_DEEP.md）。"""
    res = run_js({"cmd": "solve", "seeds": [5, 6, 7], "left": [0, 1, 2, 3]})
    assert len(res["cases"]) >= 6 and {c["left"] for c in res["cases"]} >= {1, 2, 3}
    for c in res["cases"]:
        assert c["exact"] and not c["offExact"] and c["legalBest"]
        assert c["bestWin"] == c["maxWin"]
        assert c["hintN"] == 1 and c["n"] in (1, 2)  # 人の手が最善手そのものなら1手だけ
        assert c["mineWin"] == c["minWin"] and (c["n"] == 2 or c["minWin"] == c["maxWin"])
        assert c["diff"] == [50 * w for w in [c["bestWin"], c["mineWin"]][: c["n"]]]
        assert c["keys"] == ["cell", "diff", "exact", "g", "piece", "visits", "win"]
        # 時間切れなら読み切りの手を返さず、探索で出す（人の手だけ時間切れでも、物差しを混ぜない）
        assert not c["timedOut"]["best"]["exact"] and c["timedOut"]["best"]["finite"]
        assert c["timedOut"]["mine"]["finite"] and c["timedOut"]["mine"]["exact"] == (
            not c["twoSolves"]
        )
    assert any(c["twoSolves"] for c in res["cases"])


def test_analyze_reads_the_top_moves_again_only_when_asked():
    """「深く読む」: 山札の残りが4〜6枚で rereadSims があるとき、頼まれなければ late の印だけ、頼まれたら上位3手（と人の手）を読み直して並べ直す。"""
    # 価値が一定（手番側から 0.9）の網: 探索の値は手番側に悪く（葉は相手の番が多い）、読み直した値はそれより良い（葉は自分の番が多い）
    res = run_js({"cmd": "reread", "seeds": [5, 6, 7], "left": [3, 4, 5, 6, 7], "value": 0.9})
    assert {c["left"] for c in res["cases"]} == {3, 4, 5, 6, 7}
    for c in res["cases"]:
        assert (
            c["offPlain"] and c["shallowSame"]
        )  # rereadSims が無い網（シャラクソンヌ）は今までどおり
        if c["left"] in (3, 7):  # 範囲の外は探索のまま、印も付けない
            assert c["same"] and not c["moreEvals"] and not c["shallowLate"] and not c["onMarked"]
            continue
        assert c["shallowLate"] and c["onMarked"]
        assert c["moreEvals"] and c["evenMore"]
        assert c["progress"] > 3 and c["progressGrows"] and c["progressEnds"]
        assert c["sameTop"] and c["sameRest"] and c["topSorted"]
        assert min(c["topDiffs"]) > max(c["restDiffs"])  # 読み直した手だけ値が上がる
        # 人の手は読み直して4番目に置く（おすすめは探索の上位3手の中から選ぶ）
        assert (
            c["mineFourth"]
            and c["mineDiff"] > max(c["restDiffs"])
            and c["mineTop"]
            and c["mineRest"]
        )
        assert c["coldFourth"]  # 浅い探索で訪れなかった人の手も読み直して4番目に
    assert any(c["hasCold"] for c in res["cases"])


# 山札の残り3枚の局面（ccarcassonne の tests/data/early_endgame.cpn）の Game.snapshot() を gzip して base64 にしたもの
EARLY_ENDGAME = (
    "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"
)


def test_solve_counts_every_order_of_the_tiles_left_unplaced():
    """残りのタイルが全部置けなくて終局する枝は、残った枚数の並べ方の数だけ数える（ccarcassonne ef878e5）。
    1通りと数えていた版は、この局面で勝つ確率 1/3 の手を選んでいた。正しくは勝つ確率 1/2・期待得点差 -1/2 の手。"""
    snapshot = base64.b64encode(gzip.decompress(base64.b64decode(EARLY_ENDGAME))).decode()
    solved = run_js({"cmd": "solveSnapshot", "snapshot": snapshot})["solved"]
    assert (solved["winProb"], solved["expectedScoreDiff"]) == (0.5, -0.5)
    assert solved["bestMove"] == 2187296  # ccarcassonne の pack_move(0, 5, 2, 0)


def test_page_data_has_the_solve_budget():
    """おすすめの手の読み切りの上限（1回1秒）が公開ページのデータにある。"""
    assert play_data()["levels"]["deep"]["deep"]["solveMs"] == 1000


def test_the_page_passes_the_played_move_to_the_worker_and_reads_the_model_by_its_hash():
    """採点では人の手を Worker に渡す（渡さないと読み切りの損が出ない）。網の URL は中身ごとに変わる（差し替えたあと、ブラウザに残った前の網を読まない）。"""
    assert "played: job.played || null" in (ROOT / "web" / "play_local.js").read_text(
        encoding="utf-8"
    )
    assert "${model.file}?v=${model.sha256.slice(0, 16)}" in (
        ROOT / "web" / "deep" / "deep_worker.js"
    ).read_text(encoding="utf-8")
