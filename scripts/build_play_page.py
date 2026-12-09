"""ブラウザだけでAIと対戦できる公開ページ（docs/play.html）を作る。

    py scripts/build_play_page.py

AIは Python 版（src/carcassonne/fast*.py）を JavaScript に移したもの（web/carcassonne_engine.js）で、
ブラウザの中で計算する（サーバー不要）。画面はローカル対戦用の web/play.html を共用し、
サーバーへの問い合わせの代わりに web/play_local.js がブラウザ内で対局を進める。

書き出すもの:
- docs/play.html            web/play.html にブラウザ内対局用のスクリプトを差し込んだもの
- docs/play_data.js         タイル定義・エンジン用テーブル・評価関数の重み
- docs/carcassonne_engine.js, docs/play_features.js, docs/play_local.js, docs/play_worker.js, docs/tile_art.js
                            web/ からの複写
- docs/en/ に同じものの英語版（画面の文は web/i18n/en/play.json・play_local.json で訳す）
- docs/deep/                「シャラクソンヌ」のAI（web/deep/ からの複写。日本語版と英語版で共用。docs/PLAY_DEEP.md）。
                            網（docs/deep/model.onnx・model.json）は別リポジトリで書き出して docs/deep/ に直接置く

評価関数は EVAL（自己対戦ループの最新チャンピオンの複写）を使う。models/best.json は追わない
（JavaScript 版は線形の評価関数と、「標準」の NNUE 風の補正 models/nnue_standard.npy だけを扱う。補正の線形の部分も
最新チャンピオンの重みを使う＝webplay.standard_eval）。新しいチャンピオンが採用されると、
.github/workflows/selfplay.yml が EVAL と CHAMPION を差し替えてこのスクリプトで作り直し、main に入れる。
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from i18n import EXTRA, Translator, lang_link, ldir, leftover, translate, write_pair
from i18n import T as lang_t
from site_nav import FEEDBACK_INFO, feedback_post, feedback_url

from carcassonne.fast import build_tables
from carcassonne.fast_eval import NF, load_eval
from carcassonne.tiles import load_tileset
from carcassonne.webplay import (
    ENDGAME,
    RESELECT,
    STANDARD_SIMS,
    STRONG_RESELECT,
    standard_eval,
    tile_library,
)

DOCS = ROOT / "docs"
WEB = ROOT / "web"
EVAL = "models/eval_champion.npy"  # 自己対戦ループの最新チャンピオン（selfplay-state の loop/models/ から複写）
CHAMPION = "models/eval_champion.json"  # その世代名・採用日（画面の表示用）
FORM = "data/human_games_form.json"  # 棋譜を送る Google フォーム（空なら送るボタンを出さない）
COPIES = [
    "carcassonne_engine.js",
    "play_features.js",
    "play_local.js",
    "bga_import.js",
    "play_worker.js",
    "tile_art.js",
]
TABLE_NAMES = [
    "edge", "npc", "pkind", "psides", "phalves", "ppen", "padj", "cadj",
    "sidepc", "halfpc", "mpiece", "vbase", "nvar",
]  # fmt: skip
# 「シャラクソンヌ」（docs/PLAY_DEEP.md）。網（DEEP_MODEL）があるときだけ強さの選択肢に足す
DEEP_MODEL = DOCS / "deep" / "model.json"
DEEP = {
    "maxSims": 3200,  # 1手の探索の回数の上限（学習側のベンチマークと同じ）
    "maxMs": 9000,  # 1手の時間の上限（ミリ秒）。回数か時間の早いほうで打ち切り、10秒以内に指す
    # おすすめの手（ヒント・初心者モードの採点・再生の採点）の探索。AIの手と同じ回数で、時間は短め
    # （初心者モードではAIの返し手より先に計算するので、相手もシャラクソンヌなら待ち時間が足し算になる）
    "analyzeSims": 3200,
    "analyzeMs": 5000,
    # おすすめの手は、山札の残りが3枚以下なら探索の前に読み切る。その1回の上限（ミリ秒）
    "solveMs": 1000,
    # アイコン（docs/deep/。docs/PLAY_DEEP.md「アイコンと名前」）: シャラクソンヌと、ほかの強さ・人（icons は [強さの名前か "human", ファイル名] の並び。web/icon_src/ の SVG から描いた絵）
    "icon": "icon.png",
    "icons": [
        ["strong", "icon_koedo.png"],
        ["standard", "icon_standard.png"],
        ["greedy", "icon_greedy.png"],
        ["human", "icon_human.png"],
    ],
    # ONNX Runtime Web（WebGPU 版と WASM 版を兼ねる）。版を固定して CDN から読み、SHA-256 が合うときだけ動かす
    "ort": {
        "base": "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/",
        "js": "ort.webgpu.bundle.min.mjs",
        "jsSha256": "c90275ffcd0e74e8929f527840ce9339399bfd45f11a74887e4b81a893907b70",
        "wasm": "ort-wasm-simd-threaded.asyncify.wasm",
        "wasmSha256": "ca319e9539cd0f1e291cf56074760121eaf39650f5dbf84b6e52c07f4b2944ec",
        # WebGPU の実行の設定（deep_worker.js）。作業用バッファを計算ごとに返し、対局中にメモリが増え続けないように
        # （2026-12-07 iPhone 16 で思考中に Safari が落ちた。docs/PLAY_DEEP.md「メモリ」）
        "ep": {"storageBufferCacheMode": "lazyRelease"},
    },
}
# 「シャラクソンヌLite」（強さ「とても強い」。どの端末でも動く軽量版。docs/PLAY_DEEP.md「シャラクソンヌLite」）。
# 網（DEEP_LITE_MODEL）があるときだけ入れる。ここに無い設定（回数と時間の上限など）は DEEP と同じ
DEEP_LITE_MODEL = DOCS / "deep" / "lite.json"
DEEP_LITE = {
    # 「深く読む」: 山札の残りが4〜6枚のおすすめの手で、探索の上位3手を読み直すときの、次に引く種類ごとの探索の回数
    "rereadSims": 400,
    "threads": 4,  # WASM のスレッドの数の上限（ページが隔離されているときだけ使える）
    # True なら、Lite が主役の端末で Service Worker（web/coi_sw.js → docs/coi_sw.js）を入れて複数スレッドを使えるようにする（初回に1度読み直す）。
    # False なら入れない（いつも1スレッド）
    "coi": True,
    "icon": "icon_lite.png",
    # AIの手をこの回数考えたら、手の空いたときに Worker を捨てて作り直す（0 なら作り直さない）。予備のスイッチ:
    # 実機でまたメモリが増え続けるとわかったら 1 にして公開し直す（作り直しは Chromium で1手あたりほぼ0秒）。
    # 2026-12-09 の iPhone シミュレーターのメモリの増加（6.6GB）は、素の WASM の作りに替えただけで止まった（30手で最大 287〜400MB）
    "recycle": 0,
    # Lite は WASM（CPU）だけなので、WebGPU 用の作り（JSEP・asyncify。wasm 28.7MB）ではなく素の WASM の作り（14.8MB）を読む。
    # 2026-12-09 iPhone シミュレーターで、asyncify の作りの Lite と30手指すと画面の処理のメモリが 6.6GB まで増えた（#425 の ios-sim）
    "ort": {
        "base": DEEP["ort"]["base"],
        "js": "ort.wasm.bundle.min.mjs",
        "jsSha256": "51bd7168175767324ab0acfcfc4ca94a096a3826e3ebac9ccc4f195eb865f8dd",
        "wasm": "ort-wasm-simd-threaded.wasm",
        "wasmSha256": "4b884c203b0fa48d057be3332c65513ff85aa3c5bddd6946acc0fab7ecda001d",
    },
}
DEEP_LITE_LABEL = {
    "ja": "とても強い: シャラクソンヌLite（シャラクソンヌの軽量版。WebGPU 不要、1手10秒以内）",
    "en": "Very strong: Sharakussonne Lite (lighter version of Sharakussonne; no WebGPU needed, under 10 s per move)",
}
DEEP_LABEL = {
    "ja": "最強: シャラクソンヌ（深層強化学習AI。WebGPU が必要、1手10秒以内）",
    "en": "Strongest: Sharakussonne (deep reinforcement learning AI; needs WebGPU, under 10 s per move)",
}
# 強さ（ブラウザ版）。sims・depth・選び直しは Python 版の webplay.make_agent と同じ
LEVELS = {
    "strong": {
        "label": "強い（自己対戦で学んだ線形評価のAI。1手数秒）",
        "sims": 12000,
        "depth": 10,
        **STRONG_RESELECT,  # 自分の次の手まで読む選び直し（webplay.make_agent と同じ）
        "eg": ENDGAME,  # 終盤は読み切った勝率最大の手（webplay.make_agent と同じ）
        # ブラウザだけ: 読み切りは長いと数十秒かかる局面があるので時間の上限（ミリ秒）を置く。読み切れなければ
        # 探索の手か、そこまでに確かめた良い手で指す（測定は docs/EXPERIMENTS.md「対戦ページの思考時間」）
        "egMs": 3000,
    },
    "standard": {
        "label": "標準（NNUE 風の評価つきの軽い探索。1手1秒ほど）",
        "sims": STANDARD_SIMS,
        "nn": True,  # NNUE 風の評価（data.eval.nn、webplay.standard_eval と同じ値）
        "depth": 0,
        **RESELECT,
        "eg": ENDGAME,
        "egMs": 1000,  # 標準は速く指すので読み切りも短く
    },
    "greedy": {"label": "やさしい（目先の点だけを見る練習相手）"},
}
STRONG_LABEL = "強い（自己対戦で学んだ線形評価のAI {name}{adopted}。1手数秒）"
LABELS_EN = {
    "strong": "Strong (self-play AI with a linear evaluation {name}{adopted}; a few seconds per move)",
    "standard": "Standard (lighter search with an NNUE-style evaluation; about 1 s per move)",
    "greedy": "Easy (practice opponent that only looks at immediate points)",
}
INJECT = """<style>.server-only { display: none !important; } .local-only { display: block !important; }</style>
<script src="play_data.js"></script>
<script src="carcassonne_engine.js"></script>
<script src="play_local.js"></script>
"""


def play_data(lang: str = "ja") -> dict:
    ts = load_tileset()
    T = build_tables(ts)
    w, mode = load_eval(str(ROOT / EVAL))
    if mode != 1 or len(w) != NF:
        raise SystemExit(f"{EVAL} は線形の評価関数ではありません（JavaScript 版は線形のみ対応）")
    info = json.loads((ROOT / CHAMPION).read_text(encoding="utf-8"))
    levels = json.loads(json.dumps(LEVELS))
    adopted = f"、{info['date']} 採用" if info.get("date") else ""
    levels["strong"]["label"] = STRONG_LABEL.format(name=info["name"], adopted=adopted)
    if lang == "en":
        adopted = f", adopted {info['date']}" if info.get("date") else ""
        for k, v in LABELS_EN.items():
            levels[k]["label"] = v.format(name=info["name"], adopted=adopted)
    elif lang != "ja":  # ほかの言語: 日本語の文を対訳表 web/i18n/<言語>/play_gen.json で
        t = lang_t(lang, "play_gen")
        adopted = t("、{date} 採用").format(date=info["date"]) if info.get("date") else ""
        levels["strong"]["label"] = t(STRONG_LABEL).format(name=info["name"], adopted=adopted)
        for k in ("standard", "greedy"):
            levels[k]["label"] = t(LEVELS[k]["label"])
    if DEEP_MODEL.exists():
        model = json.loads(DEEP_MODEL.read_text(encoding="utf-8"))
        # 一番強いので選択肢の先頭に置く（R-033: 線形評価の「強い」に 210局 0.938）。既定の選択は「やさしい」のまま
        # net: この強さを計算する網（web/play_local.js の NETS）。設定は deep に、Lite の分は deep.lite にまとめて持つ
        deep = {
            "label": DEEP_LABEL.get(lang) or lang_t(lang, "play_gen")(DEEP_LABEL["ja"]),
            "net": "deep",
            # base: ページから見た docs/deep/ の場所（ほかの言語の版も日本語版と同じものを読む）
            "deep": {**DEEP, "base": "deep/" if lang == "ja" else "../deep/", "model": model},
        }
        nets = {"deep": deep}
        if DEEP_LITE_MODEL.exists():
            lite = json.loads(DEEP_LITE_MODEL.read_text(encoding="utf-8"))
            deep["deep"]["lite"] = {**DEEP_LITE, "model": lite}
            label = DEEP_LITE_LABEL.get(lang) or lang_t(lang, "play_gen")(DEEP_LITE_LABEL["ja"])
            nets["lite"] = {"label": label, "net": "lite"}
        levels = {**nets, **levels}
    tables = {name: arr.reshape(-1).tolist() for name, arr in zip(TABLE_NAMES, T)}
    return {
        "tables": {
            **tables,
            "P": int(T[2].shape[1]),
            "start": ts.start,
            "counts": [t.count for t in ts.types],
        },
        "tiles": tile_library(),
        "eval": {
            "path": EVAL,
            "champion": info,
            "w": [round(float(x), 12) for x in w],
            "nn": nn_data(),
        },
        "levels": levels,
        "form": form_info(),
        # ご意見・不具合の共通フォーム（ゲーム名は入れておき、付属情報の欄はページが入れる）
        "feedback": {"url": feedback_url(), "info": FEEDBACK_INFO},
    }


def nn_data() -> dict:
    """「標準」の NNUE 風の評価（webplay.standard_eval）をブラウザ用に。線形の部分は eval.w（同じチャンピオン）を使う。

    埋め込みは 1/QSCALE 刻みの int8 に丸めてあるので（scripts/nnue.py finalize）、使う行の番号と int8 の base64 で配る。
    """
    from carcassonne.nnue import unpack

    sys.path.insert(0, str(ROOT / "scripts"))
    from nnue import QSCALE

    p, _ = standard_eval()
    _, E, b0, W1, b1, w2, b2 = unpack(p)
    rows = np.where(np.abs(E).max(1) > 0)[0]
    q = np.round(E[rows] * QSCALE)
    if not np.allclose(q / QSCALE, E[rows], atol=1e-12) or np.abs(q).max() > 127:
        raise SystemExit(
            "models/nnue_standard.npy は scripts/nnue.py finalize で丸めたものにしてください"
        )
    r = lambda a: [round(float(x), 12) for x in np.ravel(a)]
    return {
        "H": int(E.shape[1]), "H2": int(W1.shape[1]), "nt": int(E.shape[0]), "scale": QSCALE,
        "rows": rows.tolist(), "e8": base64.b64encode(q.astype(np.int8).tobytes()).decode(),
        "b0": r(b0), "W1": r(W1), "b1": r(b1), "w2": r(w2), "b2": float(b2),
    }  # fmt: skip


def form_info() -> dict | None:
    """棋譜を送る Google フォーム {"url", "entry"}。設定が空なら None（ボタンを出さない）。"""
    f = json.loads((ROOT / FORM).read_text(encoding="utf-8"))
    url, entry = f.get("form", ""), f.get("entry", "")
    if not (url and entry):
        return None
    if not (url.startswith("https://docs.google.com/forms/") and url.endswith("/viewform")):
        raise SystemExit(
            f"{FORM} の form は https://docs.google.com/forms/…/viewform の形にしてください"
        )
    if not entry.startswith("entry.") or not entry[6:].isdigit():
        raise SystemExit(f"{FORM} の entry は entry.数字 の形にしてください")
    return {"url": url, "entry": entry}


def write_scripts(out: Path, lang: str) -> None:
    out.mkdir(exist_ok=True)
    data = json.dumps(play_data(lang), ensure_ascii=False, separators=(",", ":"))
    (out / "play_data.js").write_text(
        "// scripts/build_play_page.py が生成（手で直さない）\n"
        f"var PLAY_DATA = {data};\n"
        'if (typeof module !== "undefined" && module.exports) module.exports = PLAY_DATA;\n',
        encoding="utf-8",
    )
    for name in COPIES:
        js = (WEB / name).read_text(encoding="utf-8")
        if lang != "ja":
            if name == "play_local.js":
                if lang == "en":
                    js = translate(js, "play_local", "js")
                else:
                    tr = Translator(lang, "play_local")
                    js = tr.page(js, "js")
                    tr.finish()
            elif leftover(js, "js"):
                raise SystemExit(
                    f"web/{name} に日本語の文があります（英語版の対訳表を用意してください）"
                )
        (out / name).write_text(js, encoding="utf-8")


def page(lang: str) -> str:
    html = (WEB / "play.html").read_text(encoding="utf-8")
    marker = "<script>\n"
    if html.count(marker) != 1:
        raise SystemExit("web/play.html の本体スクリプトの位置が分かりません")
    html = html.replace(marker, INJECT + marker)
    html = html.replace(
        "<title>カルカソンヌ 人間 vs AI</title>", "<title>AIと対戦 | カルカソンヌ入門</title>"
    )
    # 画面上部のページ一覧の最後に、もう一方の言語へのリンク
    nav_end = "</a></nav>AIはこのブラウザの中で考えます。"
    if html.count(nav_end) != 1:
        raise SystemExit("web/play.html のページ一覧の位置が分かりません")
    html = html.replace(nav_end, "</a>__LANG__</nav>AIはこのブラウザの中で考えます。")
    if lang == "en":
        html = html.replace('<html lang="ja">', '<html lang="en">', 1)
        html = translate(html, "play")
    elif lang != "ja":
        html = html.replace('<html lang="ja">', f'<html lang="{lang}">', 1)
        tr = Translator(lang, "play")
        html = tr.page(html)
        tr.finish()
    html = html.replace("__LANG__", lang_link("play.html", lang, "lang"))
    html = versioned(html, DOCS / ldir(lang))
    # 不具合のお知らせ（web/play.html の bugReport）の送り先と、このページの版（ページと読み込むスクリプトの中身のハッシュ。
    # スクリプトは ?v= に中身のハッシュが入っているので、ページのハッシュだけで全部の版が決まる）
    marker = "/*BUG_FORM*/null"
    if html.count(marker) != 1:
        raise SystemExit("web/play.html の不具合のお知らせ（bugReport）の位置が分かりません")
    build = hashlib.sha256(html.encode()).hexdigest()[:8]
    return html.replace(marker, json.dumps(feedback_post(build), separators=(",", ":")))


def versioned(html: str, out: Path) -> str:
    """同じ置き場所のスクリプトに中身のハッシュ（?v=）を付ける。ページだけ新しく、ブラウザに残った古い
    tile_art.js などで描かれるのを防ぐ（2026-12 紋章の位置を変えても再生で古い絵が出た件）。"""

    def tag(m: re.Match) -> str:
        f = out / m.group(1)
        if not f.exists():
            raise SystemExit(f"{f} がありません（write_scripts の後に page を作る）")
        h = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
        return f'<script src="{m.group(1)}?v={h}"></script>'

    return re.sub(r'<script src="([\w.-]+\.js)"></script>', tag, html)


def write_diag() -> None:
    """動作点検のページ（scripts/ios_sim/selftest.html）を docs/diag/ へ写す。iPhone シミュレーターの点検（ios-sim.yml）と、
    実機で開いて1手の時間・落ちたかを見るのに使う（2026-12-07 iPhone 16 で思考中に落ちた件）。"""
    (DOCS / "diag").mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "scripts" / "ios_sim" / "selftest.html", DOCS / "diag" / "selftest.html")


def write_deep() -> None:
    """web/deep/（シャラクソンヌのスクリプト・WASM・アイコン・計測ページ）を docs/deep/ へ写す。網は docs/deep/ に置いたまま。"""
    (DOCS / "deep").mkdir(exist_ok=True)
    for src in sorted((WEB / "deep").iterdir()):
        shutil.copyfile(src, DOCS / "deep" / src.name)


def build() -> None:
    write_deep()
    # ページを隔離する Service Worker はサイトの一番上に1つ（どの言語のページも、ここを登録する）
    shutil.copyfile(WEB / "coi_sw.js", DOCS / "coi_sw.js")
    write_diag()
    write_scripts(DOCS, "ja")
    for lang in ("en", *EXTRA):
        write_scripts(DOCS / ldir(lang), lang)
    write_pair("play.html", page("ja"), page("en"), {lg: page(lg) for lg in EXTRA})
    print("wrote docs/play.html, docs/en/play.html and their scripts")


if __name__ == "__main__":
    build()
