"""集計結果と図版から、初心者向けの「強いAIに学ぶコツ」ページ（docs/ai_tips.html）を組み立てる。

例:
    py scripts/build_tips_page.py
入力: runs/habits_summary.json（summarize_habits.py）、runs/habits_examples.json（pick_examples.py）、
      web/ai_tips_template.html。本文の数値はテンプレートの {{key}} を集計値で置き換える。
      runs/ に無ければ、コミット済みの docs/results/ の同名ファイルを使う（再集計せずに文面だけ直せる）。

本文の「〜より多い」「半分以上」などの言い切りは、集計値で確かめてから書き出す（check_claims）。
最新AIで集計し直して傾向が変わったら、ここで止まるので、テンプレートの文を直す。
図の説明文（cap_*）は、選んだ局面の記録から組み立てる（局面が変わっても説明がずれない）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from i18n import EXTRA, T, Translator, to_english_page, to_lang_page, translate, write_pair
from site_nav import NAV_CSS, nav_html, support_html

ROOT = Path(__file__).resolve().parents[1]


def line_chart(strong: dict, greedy: dict, lang: str = "ja") -> str:
    """手持ちミープル数の推移（横軸=残りタイル枚数、左が序盤）。"""
    W, H, L, R, T, B = 640, 320, 48, 16, 16, 62
    xs = sorted((int(k) for k in strong), reverse=True)
    x0, x1 = max(xs), min(xs)

    def px(v):
        return L + (x0 - v) / (x0 - x1) * (W - L - R)

    def py(v):
        return T + (1 - v / 7) * (H - T - B)

    out = [
        f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{_txt(lang)["supply_aria"]}">'
    ]
    for v in range(8):
        y = py(v)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>')
        out.append(f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" class="tick">{v}</text>')
    for v in (70, 60, 50, 40, 30, 20, 10, 2):
        x = px(v)
        out.append(
            f'<text x="{x:.1f}" y="{H - B + 26}" text-anchor="middle" class="tick">{v}</text>'
        )
    out.append(
        f'<text x="{(L + W - R) / 2}" y="{H - 6}" text-anchor="middle" class="axis">{_txt(lang)["supply_axis"]}</text>'
    )
    for data, cls in ((greedy, "s-greedy"), (strong, "s-strong")):
        pts = " ".join(
            f"{px(int(k)):.1f},{py(v):.1f}"
            for k, v in sorted(data.items(), key=lambda kv: -int(kv[0]))
        )
        out.append(f'<polyline points="{pts}" class="{cls}" fill="none"/>')
    # 凡例は右上（線は左下に寄るので重ならない。スマホで文字を大きくしても切れない）
    lx = W - R - 250
    for k, (nm, cls, tcls) in enumerate(
        (
            (_txt(lang)["strong"], "s-strong", "lbl-strong"),
            (_txt(lang)["greedy"], "s-greedy", "lbl-greedy"),
        )
    ):
        y = T + 14 + k * 32
        out.append(f'<line x1="{lx}" x2="{lx + 34}" y1="{y - 6}" y2="{y - 6}" class="{cls}"/>')
        out.append(f'<text x="{lx + 44}" y="{y}" class="lbl {tcls}">{nm}</text>')
    out.append("</svg>")
    return "".join(out)


def bar_pairs(rows, unit, maxv, aria) -> str:
    """rows: [(ラベル, 強いAIの値, 比較値, 比較名, 強いAIの名前)] を横棒の対で描く。

    棒の名前は上の凡例にまとめ、棒の横には数値だけを書く（スマホで文字を大きくしても収まるように）。
    """
    W, rowh, L, R, top = 640, 64, 100, 96, 40
    H = top + rowh * len(rows) + 4
    aname, bname = rows[0][4], rows[0][3]
    out = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="{aria}">']
    for k, (nm, cls) in enumerate(((aname, "b-strong"), (bname, "b-greedy"))):
        x = L + k * (W - L) / 2
        out.append(f'<rect x="{x:.0f}" y="6" width="22" height="22" rx="3" class="{cls}"/>')
        out.append(f'<text x="{x + 30:.0f}" y="24" class="leg">{nm}</text>')
    for i, (label, a, b, *_names) in enumerate(rows):
        y = top + i * rowh
        out.append(
            f'<text x="{L - 12}" y="{y + 30}" text-anchor="end" class="rowlbl">{label}</text>'
        )
        for j, (v, cls) in enumerate(((a, "b-strong"), (b, "b-greedy"))):
            yy = y + j * 26
            w = v / maxv * (W - L - R)
            out.append(f'<rect x="{L}" y="{yy}" width="{w:.1f}" height="22" rx="2" class="{cls}"/>')
            out.append(f'<text x="{L + w + 8:.1f}" y="{yy + 18}" class="val">{v:.1f}{unit}</text>')
    out.append("</svg>")
    return "".join(out)


def farms_in_phase(s: dict, phase: str) -> float:
    """その局面区分で1人1局あたりに置いた農民の数。"""
    ph = s["by_phase"][phase]
    return ph["kind_rate"]["F"] * ph["moves"] / (s["games"] * 2)


PLAYER = ['<span class="red">赤</span>', '<span class="blue">青</span>']
KIND = {"C": "都市", "R": "道", "M": "修道院", "F": "草原"}
PLAYER_EN = ['<span class="red">Red</span>', '<span class="blue">Blue</span>']
KIND_EN = {"C": "city", "R": "road", "M": "monastery", "F": "field"}
# 図の文字（英語ページは en）
TXT = {
    "ja": {
        "supply_aria": "手持ちミープル数の推移",
        "supply_axis": "山札の残り枚数（左が序盤）",
        "strong": "強いAI",
        "greedy": "目先の点だけのAI",
        "winner": "勝った側",
        "loser": "負けた側",
        "pt": "点",
        "turn": "手",
        "winner_aria": "勝った側と負けた側の、得点源ごとの平均点",
        "life_aria": "ミープルが戻るまでの手番数",
        "kinds": {"C": "都市", "R": "道", "M": "修道院", "F": "草原"},
    },
    "en": {
        "supply_aria": "Meeples in hand over the game",
        "supply_axis": "Tiles left in the bag (opening on the left)",
        "strong": "Strong AI",
        "greedy": "Greedy AI",
        "winner": "Winner",
        "loser": "Loser",
        "pt": "",
        "turn": "",
        "winner_aria": "Average points by source for winner and loser",
        "life_aria": "Turns until a meeple returns",
        "kinds": {"C": "City", "R": "Road", "M": "Monastery", "F": "Field"},
    },
}


def txt_for(lang: str) -> dict:
    """図の文字（英語以外のほかの言語）。日本語の TXT を対訳表で訳す。"""
    t = T(lang, "ai_tips_gen")
    out = {k: t(v) for k, v in TXT["ja"].items() if k != "kinds"}
    # 図の見出しなので頭を大文字に（文中の語と同じ訳を使う）
    out["kinds"] = {k: t(v)[:1].upper() + t(v)[1:] for k, v in TXT["ja"]["kinds"].items()}
    return out


def _txt(lang: str) -> dict:
    return TXT.get(lang) or txt_for(lang)


def phase(left: int) -> str:
    return "序盤" if left >= 47 else "中盤" if left >= 24 else "終盤"


def phase_en(left: int) -> str:
    return "opening" if left >= 47 else "middle game" if left >= 24 else "end game"


def captions_en(ex: dict) -> dict:
    """captions の英語版（英語ページ用）。"""
    out = {}
    P, K = PLAYER_EN, KIND_EN

    def head(e):
        return f'<span class="k">From a real game ({phase_en(e["left"])}, {e["left"]} tiles left)</span>'

    def n(k, word):
        return f"{k} {word}" + ("" if k == 1 else "s")

    if "skip" in ex:
        e = ex["skip"]
        out["cap_skip"] = head(e) + (
            f"{P[e['mover']]} placed a tile but kept its {n(e['supply'][0], 'meeple')} in hand. "
            f"The greedy AI would have placed the same tile and put a meeple on the {K[e['greedy_kind']]}. "
            "A meeple on a feature with no clear end won't come back for a while."
        )
    if "farm" in ex:
        e = ex["farm"]
        d, o = e["cities_done"], e["cities_open"]
        city = lambda k, adj: f"{k} {adj} {'city' if k == 1 else 'cities'}"
        more = (
            f" It also touches {city(o, 'unfinished')}, worth 3 more points each if completed."
            if o
            else ""
        )
        out["cap_farm"] = head(e) + (
            f"{P[e['mover']]} placed a meeple in a field (a farmer). This field touches "
            f"{city(d, 'completed')}, so it is already worth {3 * d} points.{more}"
        )
    if "merge" in ex:
        e = ex["merge"]
        me, op = P[e["mover"]], P[1 - e["mover"]]
        m = e["meeples"]
        if m[0] == m[1]:
            tail = (
                f"Red and Blue have {m[0]} meeple{'s' if m[0] != 1 else ''} each, so both score in full "
                f"when it is completed. It stops {op} from keeping the city to themselves."
            )
        else:
            lead = P[0 if m[0] > m[1] else 1]
            tail = (
                f"With {m[0]} red and {m[1]} blue meeples, only {lead}, who has more, "
                "scores when it is completed."
            )
        out["cap_merge"] = head(e) + (
            f"{me} connected its own city to {op}'s, making a city of {e['city_tiles']} tiles. {tail}"
        )
    if "block" in ex:
        e = ex["block"]
        me, op = P[e["mover"]], P[1 - e["mover"]]
        own = " and ".join(K[k] for k in e.get("self_blocked", []))
        cost = (
            f" {me}'s own {own} can no longer be completed either, but stopping the opponent's city "
            "is judged to be worth more."
            if own
            else ""
        )
        out["cap_block"] = head(e) + (
            f"After the tile {me} placed, no remaining tile can fill the square marked ×. "
            f"{op}'s neighbouring city can never be completed.{cost}"
        )
    if "monastery" in ex:
        e = ex["monastery"]
        out["cap_monastery"] = head(e) + (
            f"{P[e['mover']]} filled the last empty square around its own monastery, completing it "
            f"and scoring {e['scored'][0]} points with this move. The meeple comes back and can be used "
            "again next turn."
        )
    return out


# 図版の説明文の型（日本語）。英語以外のほかの言語は、この文を鍵に対訳表 web/i18n/<言語>/ai_tips_gen.json で訳す
CAP = {
    "head": '<span class="k">実戦の例（{phase}・残り{left}枚）</span>',
    "skip": "{me}はタイルを置きましたが、手元に{n}個あるミープルは置きませんでした。"
    "目先の点だけのAIなら同じ置き方で{kind}にミープルを乗せる場面です。"
    "行き先の決まっていない特徴に乗せると、しばらく戻ってきません。",
    "farm_more": "未完成の都市も{o}つ接しているので、完成すればさらに3点ずつ増えます。",
    "farm": "{me}は草原にミープルを置きました（農民）。この草原は完成済みの都市{d}つに"
    "接していて、置いた時点で{pts}点が見込めます。",
    "merge_even": "赤と青のミープルは{n}個ずつなので、完成すればどちらも満点です。{op}に独り占めさせない一手です。",
    "merge_more": "ミープルは赤{r}個・青{b}個なので、完成すれば多い{lead}だけが点をもらいます。",
    "merge": "{me}は自分の都市と{op}の都市をつなぎ、{tiles}タイルの都市にしました。",
    "block_cost": "{me}自身の{own}も完成しなくなりますが、相手の都市を止めるほうが得と判断しています。",
    "block": "{me}が置いたタイルで、×のマスは残りの山札のどのタイルでも埋まらなくなりました。"
    "隣の{op}の都市はもう完成しません。",
    "monastery": "{me}は、自分の修道院の周りの最後の1マスを埋めて完成させ、"
    "この手で{pts}点を取りました。ミープルは手元に戻り、次の手番でまた使えます。",
}


def captions(ex: dict, t=lambda s: s) -> dict:
    """図版の説明文（見出し＋本文）を、pick_examples.py が残した局面の記録から作る。
    t は日本語の文を訳す関数（日本語のページでは何もしない。i18n.T）。"""
    out = {}
    player = [f'<span class="red">{t("赤")}</span>', f'<span class="blue">{t("青")}</span>']

    def kind(k):
        return t(KIND[k])

    def head(e):
        return t(CAP["head"]).format(phase=t(phase(e["left"])), left=e["left"])

    if "skip" in ex:
        e = ex["skip"]
        out["cap_skip"] = head(e) + t(CAP["skip"]).format(
            me=player[e["mover"]], n=e["supply"][0], kind=kind(e["greedy_kind"])
        )
    if "farm" in ex:
        e = ex["farm"]
        d, o = e["cities_done"], e["cities_open"]
        more = t(CAP["farm_more"]).format(o=o) if o else ""
        out["cap_farm"] = (
            head(e) + t(CAP["farm"]).format(me=player[e["mover"]], d=d, pts=3 * d) + more
        )
    if "merge" in ex:
        e = ex["merge"]
        me, op = player[e["mover"]], player[1 - e["mover"]]
        m = e["meeples"]
        if m[0] == m[1]:
            tail = t(CAP["merge_even"]).format(n=m[0], op=op)
        else:
            tail = t(CAP["merge_more"]).format(r=m[0], b=m[1], lead=player[0 if m[0] > m[1] else 1])
        out["cap_merge"] = (
            head(e) + t(CAP["merge"]).format(me=me, op=op, tiles=e["city_tiles"]) + tail
        )
    if "block" in ex:
        e = ex["block"]
        me, op = player[e["mover"]], player[1 - e["mover"]]
        own = t("・").join(kind(k) for k in e.get("self_blocked", []))
        cost = t(CAP["block_cost"]).format(me=me, own=own) if own else ""
        out["cap_block"] = head(e) + t(CAP["block"]).format(me=me, op=op) + cost
    if "monastery" in ex:
        e = ex["monastery"]
        out["cap_monastery"] = head(e) + t(CAP["monastery"]).format(
            me=player[e["mover"]], pts=e["scored"][0]
        )
    return out


def per_turn(s: dict, kind: str) -> float:
    """その種類のミープル1個が、盤上にいる1手番あたりに取る点（1個あたりの点 ÷ 盤上にいた手番）。"""
    life = s["meeple_life"][kind]
    return life["points"] / max(1.0, life["turns"])


def failed_claims(s: dict, g: dict, lead: dict) -> list[str]:
    """テンプレートの言い切りのうち、集計値と合わないもの（無ければ空）。"""
    farm_early = farms_in_phase(s, "序盤")
    claims = [
        (s["skip_meeple_with_supply"] > g["skip_meeple_with_supply"],
         "#keep: 強いAIは置けるのに置かない手が多い"),
        (s["supply_curve"]["48"] > g["supply_curve"]["48"],
         "#keep: 残り48枚で強いAIの手持ちが多い"),
        # 手持ちの数は世代で変わる（ミープル温存の判定を入れた gen1144 以降は多め。gen1198 で 48枚 2.6・24枚 1.0、
        # 2026-11-14）。「1〜2個」「ほぼ使い切る」では止まったので、過去の全世代（48枚 1.4〜2.6、24枚 0.3〜1.3）が入る幅にする。
        # gen1420 で 24枚 1.3 になり「1個前後」（<= 1.3）が止まった（Issue #268、2026-11-22）ので「2個を切る」と言う。
        # シャラクソンヌ（R-034、2026-12-01）は 48枚 3.1 とさらに温存するので「2〜3個」と言う（<= 3.5）
        (1.3 <= s["supply_curve"]["48"] <= 3.5, "#keep, #recap: 序盤の終わりに2〜3個残る"),
        (s["supply_curve"]["24"] < 2.0, "#keep: 中盤以降は強いAIも手持ちが減って2個を切る"),
        (1 - s["road_meeple_new"] >= 0.6, "#road: 道ミープルのほとんどは既存の道に乗せる"),
        (s["meeple_life"]["R"]["turns"] < g["meeple_life"]["R"]["turns"],
         "#road: 道のミープルが早く戻る"),
        # シャラクソンヌは 0.47（線形評価の世代は 0.56〜0.67）なので「半分以上」ではなく「約半分・目先の点だけのAIより多い」
        (0.4 <= s["city_meeple_new"] and s["city_meeple_new"] >= 1.3 * g["city_meeple_new"],
         "#city: 都市ミープルの約半分は新しい都市で、目先の点だけのAIより多い"),
        (farm_early <= 2.2, "#farm: 農民を序盤に置きすぎない"),
        (s["farm_per_player_game"] < g["farm_per_player_game"],
         "#farm: 強いAIの農民は目先の点だけのAIより少ない"),
        # 1個あたりの点は、同じ草原の自分の農民を別々に数えると大きく出る（2026-12-02 まで 10.4点と出ていた）。
        # 入った点を個数で割ると都市とほぼ同じなので、言い切るのは盤上の1手番あたり（全世代で農民が都市より少ない）
        (per_turn(s, "F") < per_turn(s, "C"),
         "#farm: 農民は盤上の1手番あたりでは都市のミープルより稼ぎが少ない"),
        (s["blocks_per_game_player"].get("opp_C", 0)
         > 1.3 * g["blocks_per_game_player"].get("opp_C", 0),
         "#block: 強いAIは相手の都市を止める手をよく指す"),
        # 得点源ごとの差は 48 局だと数点ぶれ、AI が強くなると比重も変わる。順位や割合で言い切ると入れ替わって
        # 止まる（gen576 で草原と道、2026-10-26。gen836 で都市が3位、2026-11-01。gen926 で草原の差が0以下、2026-11-03）。言い切るのは、過去の全世代で
        # 数点以上の余裕がある「勝った側は都市でも多く取る」だけにする（tests/data/habits_history/ の全世代で確かめる）。
        (lead["C"] > 0, "#citywins, #recap: 勝った側は都市でも多く取る"),
        (s["touches_opp"] > g["touches_opp"], "#tiles: 強いAIは相手の特徴によく手を出す"),
    ]  # fmt: skip
    if "last6" in s:  # R-009 で足した集計（それより前の世代の集計には無い）
        last, human = s["last6"], _human()
        claims += [
            (last["place_rate_with_supply"] > 1 - s["skip_meeple_with_supply"],
             "#last: 最後の6手番は、手持ちがあれば置く割合が1局を通したときより高い"),
            (last["final_turn_skip"] < human["final_turn_skip"],
             "#last: 最後の手番で置けるのに置かないのは、強いAIの方が人より少ない"),
            (last["points_per_meeple"] >= 1.0, "#last: 最後の6手番のミープルは1個あたり1点以上"),
        ]  # fmt: skip
    return [msg for ok, msg in claims if not ok]


def _human() -> dict:
    """人の棋譜の集計（scripts/human_weak_spots.py の docs/results/human_weak_spots.json）から、#last で使う値。"""
    h = json.loads(
        (ROOT / "docs" / "results" / "human_weak_spots.json").read_text(encoding="utf-8")
    )
    return {
        "games": h["games"],
        "final_turn_skip": h["final_turn_skip"]["human"]["skipped"]
        / h["final_turn_skip"]["human"]["chances"],
        # 最後の6手番の3点以上の損のうち、手持ち1個のときにミープルを置かずに進めた手の割合
        "last_one_share": h["last6_no_meeple"]["supply"].get("1", 0) / h["last6"]["bad"],
        "last6_share": h["last6"]["loss"] / h["bad_loss"],
        "last_loss": h["last6_no_meeple"]["loss_per_game"],
    }


def summary_failed_claims(summ: dict) -> list[str]:
    """habits_summary.json の形（habits_strong・habits_greedy）の集計で、合わない言い切り。"""
    s, g = summ["habits_strong"], summ["habits_greedy"]
    lead = {k: s["winner_points_by_kind"][k] - s["loser_points_by_kind"][k] for k in "CRMF"}
    return failed_claims(s, g, lead)


def check_claims(s: dict, g: dict, lead: dict) -> None:
    """テンプレートの言い切りが集計値と合っているか確かめる。合わなければ止める。"""
    bad = failed_claims(s, g, lead)
    if bad:
        raise SystemExit(
            "集計値が本文の言い切りと合いません。web/ai_tips_template.html の文を直してください:\n  "
            + "\n  ".join(bad)
        )


def drop_missing_figures(tpl: str, ex: dict) -> str:
    """実戦の例が見つからなかった図版（{{svg_X}}）を、図ごとページから外す。

    pick_examples.py は AI が変わると条件に合う局面を見つけられないことがある
    （2026-11-24 gen1518 で「あえて置かない」が無く、未定義キー svg_skip で AI content が落ちた）。
    例が無いだけでページ全体を止めず、その図だけ省く。
    """

    def sub(m: re.Match) -> str:
        key = m.group(1)
        return m.group(0) if key in ex else ""

    return re.sub(
        r"\n[ \t]*<figure>\s*<div class=\"board\">\{\{svg_(\w+)\}\}</div>.*?</figure>",
        sub,
        tpl,
        flags=re.DOTALL,
    )


# コツ集を作ったAIの仕組みの説明（habits_summary.json の ai.kind。R-033 からシャラクソンヌ）
AI_METHOD = {
    "linear": {
        "ja": "学習した評価関数＋モンテカルロ木探索12000回＋10手の先読み＋自分の次の手まで読む選び直し",
        "en": "a learned evaluation function + 12,000 Monte Carlo tree search simulations + 10-move lookahead "
        "+ a final check of the top candidates that reads the opponent's best reply and its own next move, "
        "averaged over the tiles that could be drawn",
    },
    "deep": {
        "ja": "kuboyoo さんが作った深層学習のAI。方策と価値を出す Transformer の網＋探索の AlphaZero 型。"
        "ここでは学び直し用の自己対戦の記録を使っています（1手 800回か160回の探索、最初の12手は少しばらつかせる）",
        "en": "a deep-learning AI made by kuboyoo: a Transformer network that outputs a policy and a value "
        "+ search, AlphaZero style. The records here come from its self-play games for retraining "
        "(800 or 160 search simulations per move, with some variety in the first 12 moves)",
    },
}


def ai_name(ai: dict, lang: str, t=None) -> str:
    """コツ集に書くAIの名前（シャラクソンヌなら「シャラクソンヌ（網の名前）」）。t はほかの言語の訳（i18n.T）。"""
    if t is not None:
        name = ai.get("name") or t("最強設定のAI")
        return f"{t('シャラクソンヌ')} {name}" if ai.get("kind") == "deep" else name
    name = ai.get("name") or ("最強設定のAI" if lang == "ja" else "the strongest AI setting")
    if ai.get("kind") == "deep":
        return f"{'シャラクソンヌ' if lang == 'ja' else 'Sharakussonne'} {name}"
    return name


def _load(name: str) -> dict:
    for d in (ROOT / "runs", ROOT / "docs" / "results"):
        if (d / name).exists():
            return json.loads((d / name).read_text(encoding="utf-8"))
    raise SystemExit(f"{name} が runs/ にも docs/results/ にもありません")


def main() -> None:
    summ = _load("habits_summary.json")
    ex = _load("habits_examples.json")
    s, g = summ["habits_strong"], summ["habits_greedy"]
    kinds = [("C", "都市"), ("R", "道"), ("M", "修道院"), ("F", "草原")]

    def charts(lang: str) -> dict:
        tx = _txt(lang)
        return {
            "chart_supply": line_chart(s["supply_curve"], g["supply_curve"], lang),
            "chart_winner": bar_pairs(
                [
                    (
                        tx["kinds"][k],
                        s["winner_points_by_kind"][k],
                        s["loser_points_by_kind"][k],
                        tx["loser"],
                        tx["winner"],
                    )
                    for k, _ in kinds
                ],
                tx["pt"],
                50,
                tx["winner_aria"],
            ),
            "chart_life": bar_pairs(
                [
                    (
                        tx["kinds"][k],
                        s["meeple_life"][k]["turns"],
                        g["meeple_life"][k]["turns"],
                        tx["greedy"],
                        tx["strong"],
                    )
                    for k, _ in kinds
                ],
                tx["turn"],
                32,
                tx["life_aria"],
            ),
        }

    pct = lambda v: f"{v * 100:.0f}"
    lead = {k: s["winner_points_by_kind"][k] - s["loser_points_by_kind"][k] for k, _ in kinds}
    check_claims(s, g, lead)
    human = _human()
    ai = summ.get("ai") or {}
    blk_s = s["blocks_per_game_player"].get("opp_C", 0)
    blk_g = g["blocks_per_game_player"].get("opp_C", 0)
    nums = {
        "games_strong": s["games"],
        "games_greedy": g["games"],
        "avg_score_strong": f"{s['avg_score']:.0f}",
        "avg_score_greedy": f"{g['avg_score']:.0f}",
        "same_as_greedy": pct(s["same_as_greedy"]),
        "differ_from_greedy": pct(1 - s["same_as_greedy"]),
        "skip_strong": pct(s["skip_meeple_with_supply"]),
        "skip_greedy": pct(g["skip_meeple_with_supply"]),
        "supply48_strong": f"{s['supply_curve']['48']:.1f}",
        "supply48_greedy": f"{g['supply_curve']['48']:.1f}",
        "road_life_strong": f"{s['meeple_life']['R']['turns']:.1f}",
        "road_life_greedy": f"{g['meeple_life']['R']['turns']:.1f}",
        "road_join": pct(1 - s["road_meeple_new"]),
        "road_share_strong": pct(s["meeple_kind_share"]["R"]),
        "road_share_greedy": pct(g["meeple_kind_share"]["R"]),
        "city_new_strong": pct(s["city_meeple_new"]),
        "city_new_greedy": pct(g["city_meeple_new"]),
        "city_share_strong": pct(s["meeple_kind_share"]["C"]),
        "city_share_greedy": pct(g["meeple_kind_share"]["C"]),
        "farm_points": f"{s['meeple_life']['F']['points']:.1f}",
        "city_meeple_points": f"{s['meeple_life']['C']['points']:.1f}",
        "farm_per_turn": f"{per_turn(s, 'F'):.2f}",
        "city_per_turn": f"{per_turn(s, 'C'):.2f}",
        "farm_turns": f"{s['meeple_life']['F']['turns']:.0f}",
        "farm_zero": pct(s["meeple_life"]["F"]["zero_points"]),
        "farm_per_player": f"{s['farm_per_player_game']:.1f}",
        "farm_per_player_greedy": f"{g['farm_per_player_game']:.1f}",
        "farm_early_strong": f"{farms_in_phase(s, '序盤'):.1f}",
        "farm_total": f"{s['points_by_source']['F_end']:.0f}",
        "farm_share": pct(s["points_by_source"]["F_end"] / s["avg_score"]),
        "mon_points": f"{s['meeple_life']['M']['points']:.1f}",
        "mon_stuck": pct(s["meeple_life"]["M"]["stuck_to_end"]),
        "touch_opp_strong": pct(s["touches_opp"]),
        "touch_opp_greedy": pct(g["touches_opp"]),
        "block_strong": f"{s['blocks_per_game_player'].get('opp_C', 0):.2f}",
        "block_greedy": f"{g['blocks_per_game_player'].get('opp_C', 0):.2f}",
        "block_count_strong": round(blk_s * s["games"] * 2),
        "block_ratio": f"{blk_s / blk_g:.1f}" if blk_g else "何",
        "block_every": f"{1 / blk_s:.0f}" if blk_s else "—",
        "supply24_strong": f"{s['supply_curve']['24']:.1f}",
        "ai_name": ai_name(ai, "ja"),
        "ai_when": f"、{ai['date']} 採用" if ai.get("date") else "",
        "ai_method": AI_METHOD[ai.get("kind", "linear")]["ja"],
        "road_new": pct(s["road_meeple_new"]),
        "shared_share": pct(s["shared_points_share"]),
        "lead_C": f"{lead['C']:.0f}",
        "lead_R": f"{lead['R']:.0f}",
        "lead_M": f"{lead['M']:.0f}",
        "lead_F": f"{lead['F']:.0f}",
        **{f"lead_{k}_signed": f"{v:+.0f}".replace("-", "−") for k, v in lead.items()},
        "farm_mid_strong": f"{farms_in_phase(s, '中盤'):.1f}",
        "farm_late_strong": f"{farms_in_phase(s, '終盤'):.1f}",
        "city_points": f"{s['points_by_source']['C_done'] + s['points_by_source']['C_end']:.0f}",
        "place_all": pct(1 - s["skip_meeple_with_supply"]),
        "last6_games": s["last6"]["games"],
        "last6_place": pct(s["last6"]["place_rate_with_supply"]),
        "last6_per_player": f"{s['last6']['meeples_per_player']:.1f}",
        "last6_points": f"{s['last6']['points_per_meeple']:.1f}",
        "skip_last_strong": pct(s["last6"]["final_turn_skip"]),
        "skip_last_human": pct(human["final_turn_skip"]),
        "human_games": human["games"],
        "human_last6_share": pct(human["last6_share"]),
        "human_last_loss": f"{human['last_loss']:.1f}",
        "human_last_one_share": pct(human["last_one_share"]),
    }
    for k, v in ex.items():
        nums[f"svg_{k}"] = v["svg"]
    nums["site_nav_css"] = NAV_CSS
    nums_en = {
        **nums,
        **captions_en(ex),
        **charts("en"),
        "site_nav": "__NAV__",
        "block_ratio": f"{blk_s / blk_g:.1f}" if blk_g else "many",
        "ai_name": ai_name(ai, "en"),
        "ai_when": f", adopted {ai['date']}" if ai.get("date") else "",
        "ai_method": AI_METHOD[ai.get("kind", "linear")]["en"],
        "site_support": support_html("en"),
    }
    nums.update(captions(ex))
    nums.update(charts("ja"))
    nums["site_nav"] = nav_html("ai_tips.html")
    nums["site_support"] = support_html()
    tpl = drop_missing_figures(
        (ROOT / "web" / "ai_tips_template.html").read_text(encoding="utf-8"), ex
    )

    def fill(text: str, values: dict) -> str:
        def sub(m):
            key = m.group(1)
            if key not in values:
                raise SystemExit(f"テンプレートの未定義キー: {key}")
            return str(values[key])

        return re.sub(r"\{\{(\w+)\}\}", sub, text)

    html = fill(tpl, nums)
    # 英語: テンプレートの文を対訳表で訳してから、英語の数値・説明文を入れる
    tpl_en = translate(tpl.replace('<html lang="ja">', '<html lang="en">', 1), "ai_tips")
    nav = nav_html("ai_tips.html", "en")
    html_en = to_english_page(fill(tpl_en, nums_en).replace("__NAV__", nav), "ai_tips.html", "none")
    # ほかの言語: 英語と同じくテンプレートを訳し、日本語の値のうち文のものを対訳表（ai_tips_gen）で訳して入れる
    others = {}
    for lg in EXTRA:
        t = T(lg, "ai_tips_gen")
        tr = Translator(lg, "ai_tips")
        tpl_l = tr.page(tpl.replace('<html lang="ja">', f'<html lang="{lg}">', 1))
        tr.finish()
        nums_l = {
            **nums,
            **captions(ex, t),
            **charts(lg),
            "site_nav": "__NAV__",
            "block_ratio": f"{blk_s / blk_g:.1f}" if blk_g else t("何"),
            "ai_name": ai_name(ai, lg, t),
            "ai_when": t("、{date} 採用").format(date=ai["date"]) if ai.get("date") else "",
            "ai_method": t(AI_METHOD[ai.get("kind", "linear")]["ja"]),
            "site_support": support_html(lg),
        }
        page_l = fill(tpl_l, nums_l).replace("__NAV__", nav_html("ai_tips.html", lg))
        others[lg] = to_lang_page(page_l, "ai_tips.html", "none", lg)
        t.finish()
    write_pair("ai_tips.html", html, html_en, others)
    print(f"docs/ai_tips.html と docs/en/ai_tips.html を書き出しました（{len(html) // 1024} KB）")


if __name__ == "__main__":
    main()
