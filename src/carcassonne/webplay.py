"""人間 vs AI の対戦セッション（ブラウザUI用）。

`HumanGame` が `State` を保持し、人間の着手を検証して適用し、続けてAIの手番を進める。
ブラウザへ渡す表示用データ（盤面・ミープル位置・合法手・得点）を `view()` で作る。
終局時に対局記録を JSONL（1局1行）で追記する。集計は scripts/summarize_human.py。

初心者向けの「ヒント」を有効にすると、人間の着手のたびにAIがその局面を解析し、最善手と比べて
何点損したか（AIの見積もり）を返す（`make_coach`）。ヒントありの対局は記録に `coach: true` が付く。

AIは `FastMCTSAgent`。山札の未公開部分は探索の度にシャッフルされるため、AIは山札の順序を
覗かない（公平性）。ミープルの盤上位置は `State` が持たないので、ここで追跡する。
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import asdict
from pathlib import Path

from .state import Move, State
from .tiles import load_tileset

ROOT = Path(__file__).resolve().parents[2]
KIND_JA = {"C": "都市", "R": "道", "F": "草原", "M": "修道院"}
LEVELS = {
    "strong": "最強（MCTS 12000回＋短いロールアウト10手＋評価関数＋自分の次の手まで読む選び直し＋終盤3枚の読み切り）",
    "standard": "標準（MCTS 2000回＋評価関数にNNUE風の補正＋上位5手を自分の次の手まで読む選び直し＋終盤3枚の読み切り）",
    "greedy": "貪欲法（練習用）",
}

# 選び直しの設定（標準。最強は下の STRONG_RESELECT。scripts/build_play_page.py のブラウザ版もこれを使う）
# 相手の返し手のあと自分の次の手まで読む3手版（rr=2）。標準は相手の返し手を1手（rb=1）に絞って速くする
# （R-019、2000回で rr=1 に400局 0.613・+6.6点。docs/EXPERIMENTS.md「選び直しの深さと速さ」）
# 標準は NNUE 風の評価（下の NNUE_STANDARD）の重さの分、選び直しの候補を 6→5 手にして1手の時間をそろえる（R-028）
RESELECT = {"rsel": 0.5, "rk": 5, "rr": 2, "rb": 1}
# 最強は相手の返し手を上位3手まで読み（R-018、docs/EXPERIMENTS.md「選び直しを1段深く」）、
# 先読みの値を 0.8 の重みで混ぜる（R-019、0.5 に400局 0.552・+2.2点）
STRONG_RESELECT = {**RESELECT, "rsel": 0.8, "rk": 6, "rr": 2, "rb": 3}
# 山札の残りがこの枚数以下なら、終局まで読み切った勝率最大の手（GTO）で指す（最強・標準とも。
# docs/EXPERIMENTS.md「終盤の厳密解（GTO）」。ブラウザ版も同じ設定）
ENDGAME = 3


def best_eval_path() -> str:
    best = json.loads((ROOT / "models" / "best.json").read_text(encoding="utf-8"))["best"]
    return str(ROOT / best)


# 「標準」の評価: 最新チャンピオンの線形評価に、NNUE 風の網の補正（`carcassonne.nnue`、網16）を足す（R-027・R-028）。
# 1手の時間の大半は探索のあとの選び直しなので、探索回数は2000回のまま、選び直しの候補を6→5手にして時間をそろえた
# （Python で今の標準の0.96倍）。今の標準に 800局 0.560 [0.525, 0.594]・+3.7点。最強は12000回で差がなかった（R-027、
# 420局 0.479）ので線形のまま。docs/EXPERIMENTS.md「NNUE 風の評価を速くして時間をそろえる（R-028）」
NNUE_STANDARD = ROOT / "models" / "nnue_standard.npy"
STANDARD_SIMS = 2000
CHAMPION_EVAL = ROOT / "models" / "eval_champion.npy"
CHAMPION_INFO = ROOT / "models" / "eval_champion.json"
# 学習ページ（コツ集・クイズ）を作るAI。シャラクソンヌ（docs/PLAY_DEEP.md）を採用したときに置く（R-033）
CONTENT_AI = ROOT / "models" / "content_ai.json"


def champion_eval_path() -> str:
    """いま一番強いAIの評価関数（自己対戦ループの最新チャンピオン）。無ければ best.json のもの。

    対戦ページ・コツ集・クイズは、どれもこの評価関数で作る（チャンピオンが変わったら作り直す）。
    """
    return str(CHAMPION_EVAL) if CHAMPION_EVAL.exists() else best_eval_path()


def champion_info() -> dict:
    """最新チャンピオンの世代名と採用日（{"name", "attempt", "date"}）。"""
    if CHAMPION_INFO.exists():
        return json.loads(CHAMPION_INFO.read_text(encoding="utf-8"))
    return {"name": Path(best_eval_path()).stem, "attempt": None, "date": None}


def content_ai() -> dict:
    """学習ページ（コツ集・クイズ）を作るAI。対戦ページの「最強」と同じAI。

    シャラクソンヌなら models/content_ai.json（{"name", "kind": "deep", "date"}）。無ければ線形評価の
    最新チャンピオン（champion_info() に "kind": "linear" を足したもの）。
    """
    if CONTENT_AI.exists():
        return json.loads(CONTENT_AI.read_text(encoding="utf-8"))
    return {**champion_info(), "kind": "linear"}


def make_agent(level: str):
    """強さ指定からAIを作る。重いimport（numba）は必要になるまで遅らせる。"""
    if level == "greedy":
        from .agents import GreedyAgent

        return GreedyAgent()
    from .fast_mcts import FastMCTSAgent

    sims = {"strong": 12000, "standard": STANDARD_SIMS}[level]
    # 最強は評価前に10手のロールアウトを挟む（docs/EXPERIMENTS.md「探索の構造」。標準は従来どおり）
    depth = 10 if level == "strong" else None
    # 探索の上位6候補を、相手の一番良い返し手まで読んだ評価と半々で選び直す（最強・標準とも。
    # docs/EXPERIMENTS.md「相手の返し手まで読む選び直し」。ブラウザ版も同じ設定）
    rs = STRONG_RESELECT if level == "strong" else RESELECT
    agent = FastMCTSAgent(
        n_sims=sims, rollout_depth=depth, eval_path=champion_eval_path(),
        reselect=rs["rsel"], reselect_k=rs["rk"], reselect_reply=rs["rr"],
        reply_beam=rs.get("rb", 3), reply_beam2=rs.get("rb2", 1), reply_samples=rs.get("rsm", 0),
        endgame=ENDGAME,
    )  # fmt: skip
    if level == "standard":
        agent.eval_w, agent.eval_mode = standard_eval()
        agent.name = agent.name[:-1] + f",nnue={NNUE_STANDARD.name})"
    return agent


def standard_eval():
    """「標準」の評価 (パラメータ, mode): NNUE 風の網に、線形の部分だけ最新チャンピオンの重みを入れたもの。"""
    from .fast_eval import NF, load_eval
    from .nnue import HEAD, MODE

    p, mode = load_eval(str(NNUE_STANDARD))
    assert mode == MODE
    lin, lmode = load_eval(champion_eval_path())
    assert lmode == 1, "チャンピオンは線形の評価関数"
    p = p.copy()
    p[HEAD : HEAD + NF] = lin[:NF]
    return p, mode


def _best_dict(st: State, best) -> dict:
    """解析結果の手を、画面用の dict（マス・向き・断片・断片の種類）にする。"""
    v = st.ts.types[st.current].variants[best.move.variant]
    kind = KIND_JA[v.pieces[best.move.piece].kind] if best.move.piece is not None else None
    return {
        "x": best.move.x,
        "y": best.move.y,
        "v": best.move.variant,
        "piece": best.move.piece,
        "kind": kind,
    }


def make_coach(agent):
    """人間の着手を採点する関数を返す。agent は FastMCTSAgent（puzzles.analyze で根を解析する）。

    戻り値の関数は (着手前の局面, 人間の手, 乱数シード) を受け取り、表示用の dict を返す。
    損失は「AIの最善手の予想最終点差 − 人間の手の予想最終点差」。人間の手が探索でほとんど
    調べられなかった（訪問0）場合は損失を出さず、その旨だけ返す。
    """
    from .puzzles import analyze

    def coach(st: State, move: Move, seed: int) -> dict:
        opts = analyze(agent, st, seed)
        best = opts[0]  # 訪問数最大の手（AIが実際に指す手）
        out = {"best": _best_dict(st, best), "loss": None}
        mine = next((o for o in opts if o.move == move), None)
        if mine is not None:
            out["loss"] = round(max(0.0, best.diff - mine.diff), 1)
        return out

    return coach


def make_advisor(agent):
    """置く前のヒント: (局面, 乱数シード) を受け取り、AIの最善手を画面用の dict で返す関数。"""
    from .puzzles import analyze

    def advise(st: State, seed: int) -> dict:
        return _best_dict(st, analyze(agent, st, seed)[0])

    return advise


def coach_text(c: dict) -> str:
    """ヒントの1行説明。"""
    b = c["best"]
    ai = f"AIなら紫の点線のマスに置き、{b['kind'] + 'にミープル' if b['kind'] else 'ミープルは置かない'}"
    if c["loss"] is None:
        return f"ヒント: AIがほとんど考えなかった手です。{ai}。"
    if c["loss"] < 1:
        return "ヒント: AIの最善手とほぼ同じ、いい手です。"
    return f"ヒント: AIの見積もりでは最善より約{c['loss']:.0f}点の損。{ai}。"


def tile_library() -> list[dict]:
    """ブラウザ描画用のタイル定義（種別ごとの全向き）。"""
    ts = load_tileset()
    return [
        {
            "id": t.id,
            "count": t.count,
            "variants": [
                {"edges": list(v.edges), "pieces": [asdict(p) for p in v.pieces]}
                for v in t.variants
            ],
        }
        for t in ts.types
    ]


class HumanGame:
    def __init__(
        self,
        seed: int,
        human_seat: int,
        level: str,
        agent,
        name: str = "",
        log_path: str | Path | None = None,
        coach=None,
        advisor=None,
    ) -> None:
        self.seed = seed
        self.human_seat = human_seat
        self.level = level
        self.name = name
        self.agent = agent
        self.log_path = Path(log_path) if log_path else ROOT / "runs" / "human" / "games.jsonl"
        self.st = State.new_game(seed)
        self.rng = random.Random(seed * 2 + 1 - human_seat)  # AI用（再現性のため）
        self.meeples: list[dict] = []
        self.events: list[dict] = []
        self.moves: list[list] = []  # [player, x, y, 種別index, 向き, 断片]
        self.last_ai: dict | None = None
        self.coach = coach
        self.last_coach: dict | None = None
        # 初心者モードの採点の記録（終局の振り返り用）: {"ply": その手の手数（1始まり）, "loss", "best"}
        self.reviews: list[dict] = []
        self.saved = False
        self.end_meeples: list[dict] = []  # 終局直前に盤上にいたミープル（終局の得点内訳用）
        self.advisor = advisor  # 置く前のヒント（make_advisor）
        self.hint: dict | None = None
        self.hints = 0  # ヒントを見た回数（記録用）
        self.undos = 0  # 待ったの回数（記録用）
        self._snaps: list[tuple] = []  # 人間の各手の直前の状態（待った用）
        self._mid = 0
        # 投了した席（人だけが投了できる。web/play_local.js の resign と同じ）
        self.resigned: int | None = None
        self._advance_ai()

    @property
    def over(self) -> bool:
        """終局したか（最後まで指したか、投了したか）。"""
        return self.st.over or self.resigned is not None

    def resign(self) -> None:
        """投了: 人の手番で、この対局をAIの勝ちとして終える。ここまでの手は記録に残す。"""
        if self.over:
            raise ValueError("もう終局しています")
        if self.st.player != self.human_seat:
            raise ValueError("あなたの手番ではありません")
        self.resigned = self.human_seat
        self.end_meeples = list(self.meeples)
        self.hint = None
        self.events.append({"player": self.human_seat, "text": "あなた: 投了しました"})
        self._save()

    # ---- 着手 ------------------------------------------------------------

    def human_move(self, x: int, y: int, variant: int, piece: int | None) -> None:
        st = self.st
        if self.over or st.player != self.human_seat:
            raise ValueError("あなたの手番ではありません")
        move = Move(x, y, variant, piece)
        if move not in st.legal_moves():
            raise ValueError("不正な手です")
        self._snaps.append(
            (
                self.st.copy(),
                list(self.meeples),
                list(self.events),
                list(self.moves),
                self.last_ai,
                self.last_coach,
                self._mid,
            )
        )
        self.last_ai = None
        self.last_coach = None
        self.hint = None
        if self.coach is not None:
            self.last_coach = self.coach(st, move, self.seed * 1000 + len(st.history))
        self._play(move)
        if self.last_coach is not None:
            b = self.last_coach["best"]
            self.reviews.append(
                {"ply": len(self.st.history), "loss": self.last_coach["loss"], "best": b}
            )
            self.events.append(
                {
                    "player": self.human_seat,
                    "text": coach_text(self.last_coach),
                    "x": b["x"],
                    "y": b["y"],
                    "loss": self.last_coach["loss"],  # 棋譜の行に悪手・疑問手の印を付ける
                }
            )
        self._advance_ai()

    def undo(self) -> None:
        """待った: 直前の自分の手（とそれに続くAIの手）を取り消し、その手の前に戻す。"""
        if self.over:
            raise ValueError("終局後は戻せません")
        if not self._snaps:
            raise ValueError("戻せる手がありません")
        st, meeples, events, moves, last_ai, last_coach, mid = self._snaps.pop()
        self.st, self.meeples, self.events, self.moves = st, meeples, events, moves
        self.last_ai, self.last_coach, self._mid = last_ai, last_coach, mid
        self.reviews = [r for r in self.reviews if r["ply"] <= len(st.history)]
        self.hint = None
        self.undos += 1
        self.events.append({"player": self.human_seat, "text": "待った: 1手戻しました"})

    def request_hint(self) -> None:
        """置く前のヒント: 今の局面でのAIの最善手を self.hint に入れる。"""
        st = self.st
        if self.over or st.player != self.human_seat:
            raise ValueError("あなたの手番ではありません")
        if self.advisor is None:
            raise ValueError("ヒントは使えません")
        self.hint = self.advisor(st, self.seed * 1000 + 500 + len(st.history))
        self.hints += 1

    def _advance_ai(self) -> None:
        while not self.st.over and self.st.player != self.human_seat:
            move = self.agent.act(self.st, self.rng)
            self._play(move)
            self.last_ai = {"x": move.x, "y": move.y}
        if self.st.over:
            self._save()

    def _play(self, move: Move) -> None:
        st = self.st
        player, tile = st.player, st.current
        before = list(st.scores)
        disc = len(st.discarded)
        st.apply(move)
        self.moves.append([player, move.x, move.y, tile, move.variant, move.piece])
        if move.piece is not None:
            self._mid += 1
            self.meeples.append(
                {"id": self._mid, "x": move.x, "y": move.y, "piece": move.piece, "player": player}
            )
        if st.over:
            self.end_meeples = list(self.meeples)
        # 回収されたミープル（特徴が完成/終局処理された）を除く
        self.meeples = [
            m
            for m in self.meeples
            if st.meeples[st._find(st.tile_nodes[(m["x"], m["y"])][m["piece"]])][m["player"]] > 0
        ]
        gain = st.scores[player] - before[player]
        opp = st.scores[1 - player] - before[1 - player]
        who = "あなた" if player == self.human_seat else "AI"
        v = st.ts.types[tile].variants[move.variant]
        put = (
            f"{KIND_JA[v.pieces[move.piece].kind]}にミープル"
            if move.piece is not None
            else "ミープルなし"
        )
        text = f"{who}: タイルを置き、{put}"
        if gain or opp:
            text += f" ／ 得点 {who}+{gain}" + (f" 相手+{opp}" if opp else "")
        self.events.append({"player": player, "text": text, "x": move.x, "y": move.y})
        # 次の手番の人が引いたタイルが置けず、捨てて引き直した（web/play_local.js の play と同じ）
        if len(st.discarded) > disc and not st.over:
            text = (
                "先引きしたタイルは置ける場所が無いので捨て、引き直しました"
                if st.player == self.human_seat
                else "引いたタイルは置ける場所が無いので捨て、引き直しました"
            )
            self.events.append({"player": st.player, "text": text})

    # ---- 記録 ------------------------------------------------------------

    def _save(self) -> None:
        if self.saved:
            return
        self.saved = True
        s = self.st.scores
        h = self.human_seat
        rec = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "name": self.name,
            "seed": self.seed,
            "human_seat": h,
            "level": self.level,
            "coach": self.coach is not None,
            "hints": self.hints,
            "undos": self.undos,
            "ai": getattr(self.agent, "name", str(self.agent)),
            "scores": list(s),
            "human_score": s[h],
            "ai_score": s[1 - h],
            "diff_human": s[h] - s[1 - h],
            "discarded": len(self.st.discarded),
            "moves": self.moves,
        }
        if self.resigned is not None:
            rec["resigned"] = self.resigned  # 投了した席（得点は投了した時点の点）
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---- 表示用 ----------------------------------------------------------

    def view(self) -> dict:
        st = self.st
        over = self.over
        placements: list[dict] = []
        if not over and st.player == self.human_seat:
            grouped: dict[tuple[int, int, int], list[int]] = {}
            for m in st.legal_moves():
                ps = grouped.setdefault((m.x, m.y, m.variant), [])
                if m.piece is not None:
                    ps.append(m.piece)
            placements = [
                {"x": x, "y": y, "v": v, "pieces": ps} for (x, y, v), ps in grouped.items()
            ]
        return {
            "seed": self.seed,
            "human_seat": self.human_seat,
            "level": self.level,
            "name": self.name,
            "player": st.player,
            "over": over,
            "resigned": self.resigned,
            "scores": list(st.scores),
            "projected": st.projected_scores(),
            "supply": list(st.supply),
            "deck_left": len(st.deck) - st.draw_pos,
            "current": None if over else st.current,
            # 先引き（ハウスルール）: AIの番の間、人が次に引くタイル（web/play_local.js の view と同じ）
            "next": st.deck[st.draw_pos]
            if not over and st.player != self.human_seat and st.draw_pos < len(st.deck)
            else None,
            "remaining": st.remaining_counts(),
            "board": [{"x": x, "y": y, "t": t, "v": v} for (x, y), (t, v) in st.board.items()],
            "meeples": self.meeples,
            "end_meeples": self.end_meeples if over else [],
            "last_ai": self.last_ai,
            "coach": self.coach is not None,
            "last_coach": self.last_coach,
            "review": self.reviews if over and self.coach is not None else None,
            "hint": self.hint,
            "can_undo": bool(self._snaps) and not over,
            "events": self.events[-40:],
            "placements": placements,
            "discarded": len(st.discarded),
        }
