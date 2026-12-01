# carcassonne-research

カルカソンヌ（基本ルール・2人対戦）の強いAIを作るための研究プロジェクト。

## スコープ

- 対象: 基本セット（72枚）・2人対戦のみ。拡張・3人以上は対象外。
- 主目的: 強いAIエージェントの構築と手法比較（MCTS／評価関数付き探索／強化学習）。
- 副次的に、自己対戦ログから戦略の統計分析（先手有利、農民運用など）を行う。

## 方針

- ルールエンジンを最優先で作り、テストで正しさを担保する（AIの強さの前提）。
- すべての対戦は乱数シードで再現可能にし、ログ（JSONL）を保存する。
- 実験は設定ファイルとシード付きで記録し、結果を再現できるようにする。

ロードマップは [docs/ROADMAP.md](docs/ROADMAP.md) を参照。
ゲームの歴史・競技シーン・著名プレイヤーは [docs/BACKGROUND.md](docs/BACKGROUND.md) を参照。

## 初心者向けの公開ページ（docs/）

`docs/` の HTML はそのままブラウザで開け、GitHub Pages で公開することもできる。

| ページ | 内容 | 作り方 |
|---|---|---|
サイトは「講座」「研究」「対戦」の3部（2026-11-24 に整理。古い URL の `docs/rules.html` などは新しい置き場所への転送ページ）。

| ページ | 内容 | 作り方 |
|---|---|---|
| [docs/index.html](docs/index.html) | トップ（3つの部への入口） | `scripts/build_hubs.py` |
| [docs/learn/](docs/learn/index.html) | 講座の目次 | `scripts/build_hubs.py` |
| [docs/learn/rules.html](docs/learn/rules.html) | 1章 ルール入門（図と点数はエンジンで検算） | `scripts/build_rules_page.py` |
| [docs/learn/strategy.html](docs/learn/strategy.html) | 2章 戦略ガイド（考え方、タイルの内訳、穴の埋まりやすさ、序盤〜終盤、失敗例、用語集） | `scripts/build_strategy_page.py` |
| [docs/learn/ai_tips.html](docs/learn/ai_tips.html) | 3章 強いAIの対局から学ぶコツ | `scripts/build_tips_page.py`（集計は `docs/results/`） |
| [docs/learn/quiz.html](docs/learn/quiz.html) | 4章 次の一手クイズ（入門編・実戦編） | `scripts/build_puzzles.py` |
| [docs/research/](docs/research/index.html) | 研究の目次 | `scripts/build_hubs.py` |
| [docs/research/stats.html](docs/research/stats.html) | データで見る | `scripts/build_stats_page.py` |
| [docs/research/games.html](docs/research/games.html) | みんなの対局・研究ノート | `scripts/build_games_page.py` |
| [docs/play.html](docs/play.html) | AIと対戦（AIはブラウザの中で計算。サーバー不要） | `scripts/build_play_page.py` |

ページの置き場所は `scripts/i18n.py` の `LOC` で決める。組み立てスクリプトとテンプレートはページ間のリンクを
`"rules.html"` のような論理名で書き、書き出すときに置き場所からの相対リンクに直る（`i18n.relocate`）。
共通のナビゲーションは `scripts/site_nav.py`。データやテンプレート（`web/*_template.html`）を直したら
`scripts/build_pages.py` で作り直して `docs/` もコミットする（CI が作り直して差分がないか確かめる）。

GitHub Pages で公開するには、リポジトリの Settings → Pages で「Deploy from a branch」、
ブランチ `main`・フォルダ `/docs` を選ぶ。URL は `https://satou-aaaaa.github.io/carcassonne-research/`。

## 現状（2026-10-07）

- ルールエンジン（Python版・Numba高速版、全手で一致を検証）、ベースライン、決定化MCTS、
  自己対戦による評価関数の方策反復まで実装済み。
- 最強設定（線形評価関数＋MCTS 12000回/手＋評価前に10手のロールアウト）は、v6 の200局の検証で
  貪欲法に勝率87%（+27点）、以前の最強（ロールアウト無し）に勝率65%（+9点）。詳細は [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)。
- 2026-10-14: 公開論文の手法を再現したAIに勝率82%（+16点、Jappert 2022型）と全勝（Ameneyro 2020型）。
  探索回数・ロールアウト・学習データ量を変えても強さは横ばいで、今の構成は頭打ち（`docs/EXPERIMENTS.md`「「世界最強」を目指した検証」）。
- 2026-11-11: 探索の上位6候補を「相手が次に引くタイルごとの、相手の一番良い返し手」まで読んだ評価と半々で選び直す仕組みを
  「最強」と「標準」に入れた。同じ探索の現チャンピオンに200局で勝率64%（+5.3点、標準では61%・+4.9点）（`docs/EXPERIMENTS.md`「相手の返し手まで読む選び直し」）。

## 環境構築

以下のコマンド例は Windows（`py`・`.venv\Scripts\python`）で書いている。Linux / macOS では
`.venv\Scripts\python` を `.venv/bin/python` に読み替える。

準備は1コマンド（.venv を作って requirements.txt を入れる。何度実行してもよい。Windows は Git Bash で）。

```bash
bash scripts/setup.sh
```

手で行うときは次のとおり。

```bash
# Windows
py -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q
.venv\Scripts\python scripts/run_match.py "fmcts:sims=12000,depth=10,eval=models/eval_v9_block.npy" greedy --seeds 20 --workers 8

# Linux / macOS
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python scripts/run_match.py "fmcts:sims=12000,depth=10,eval=models/eval_v9_block.npy" greedy --seeds 20 --workers 8
```

PRを出す前やマージの前の確認は1コマンドでできる（CI も同じものを実行する）。

```bash
python scripts/check.py --quick   # lint・整形・公開ページ・時間のかかるテスト以外（約20秒）
python scripts/check.py           # 全テスト込み（約2分。CI はこちら）
python scripts/check.py --fix     # ruff の自動修正と整形をかけてから確認
python scripts/build_pages.py     # 公開ページ（docs/）をまとめて作り直す
```

PR の進め方（push 前の確認、ページの作り直し、マージの仕方）は `.claude/skills/steward/SKILL.md` にまとめている。

### 実験スクリプト

```bash
python scripts/first_player.py fmcts:sims=2000 --games 400 --workers 4   # 先手有利の検定
python scripts/eval_rank.py models/eval_v6_lin.npy --positions 40 --rollouts 30   # 評価関数の手の順位付け性能
```

- 対戦ログ（JSONL）は `--log docs/results/<name>.jsonl` でリポジトリに残す（`runs/` はgit管理外の作業用）。
- 探索の既定は従来の固定山札版。`chance=1`（例: `"fmcts:sims=2000,chance=1"`）でタイル引きを確率節点としてモデル化できる
  （同回数では優位を示せていない。`docs/EXPERIMENTS.md`）。
- 自動改善サイクル（`scripts/improve_cycle.py`）の昇格判定はSPRT（逐次確率比検定）。

## 人間と対戦する

公開ページの [AIと対戦](https://satou-aaaaa.github.io/carcassonne-research/play.html) なら、インストールなしでブラウザだけで遊べる。
AI（自己対戦ループの最新チャンピオンの評価関数＋MCTS 12000回＋10手のロールアウト＋相手の返し手まで読む選び直し）を JavaScript に移したもの（`web/carcassonne_engine.js`）が
ブラウザの中で考える。ルールと特徴量は Python 版と毎手一致することを `tests/test_play_js.py` で確かめている（node が必要）。
強さの選択にはもう1つ「シャラクソンヌ」（方策と価値の網と探索。WebGPU の使えるブラウザで動く）がある。仕組みと網の差し替え方は `docs/PLAY_DEEP.md`。
評価関数は `models/eval_champion.npy`（世代名は `models/eval_champion.json`）。自己対戦ループで新しいチャンピオンが採用されると、
`.github/workflows/selfplay.yml` が `scripts/update_champion.py` で差し替えて公開ページを作り直し、PR を作ってすぐマージする（main は PR 必須。`scripts/merge_via_pr.sh`）。
学習ページ（[強いAIに学ぶコツ](https://satou-aaaaa.github.io/carcassonne-research/learn/ai_tips.html)・
[次の一手クイズ](https://satou-aaaaa.github.io/carcassonne-research/learn/quiz.html)）も同じAIで作る。差し替えのたびに
`.github/workflows/ai-content.yml` が `scripts/refresh_ai_content.py` で最新AI同士の対局を取り直し、クイズの答えを確かめ直す
（答えが変わった問題はページから外して Issue 1件で知らせ、無くなれば閉じる。本文の言い切りが新しい集計と合わなければ止まって Issue になる）。
ブラウザ版の対局は記録されない。記録を取る人間評価は、次のローカル版で行う。

ブラウザ上でAIと対戦できる（対局は `runs/human/games.jsonl` に記録される）。手順と評価方法は
[docs/HUMAN_EVAL.md](docs/HUMAN_EVAL.md)。新しい対局の画面で「初心者モード」を選ぶと、自分の手のたびに
AIの評価（最善手より何点損したか）と、AIならどこに置いたかが表示される。

```bash
.venv\Scripts\python scripts/play_human.py
.venv\Scripts\python scripts/summarize_human.py
```

## 自己対戦で強くなり続けるループ

AlphaZero と同じ「自己対戦 → 学習 → 旧版と対戦 → 強ければ採用」を、CPUで回る規模で繰り返す
（`src/carcassonne/selfplay_loop.py`）。1試行は、チャンピオン同士の自己対戦200局（2000回/手・depth=10）、
直近4試行分のデータでの学習（TD(λ) の目標、線形はチャンピオンの重みへ正則化）、候補とチャンピオンの対戦（判定）。
判定は逐次検定（SPRT）: 20局ずつ指し、本当の勝率が0.56以上と言えたら採用、0.50以下と言えたら不採用（誤り1%/10%、最大800局）。
採用したら定点の相手（初めは初代、2026-11-20 から gen1373）とも100局対戦して、本当に伸びたかを記録する。
過去のチャンピオンとの直接対戦では、伸びたのは2026-10-21（gen386）までで、その後は横ばい（docs/EXPERIMENTS.md）。
4コアで1試行あたり約40分。以前の「200局で勝率0.55以上」は、強くなっていない候補も約6%が通り、1日に何十回も試すうちに
偶然の採用が積み重なっていた（2026-11-20、docs/EXPERIMENTS.md）。

作業は数分単位に分かれていて、止まっても次の `run` で続きから再開する。状態・データ・世代ごとの重みは `--root` に置き、
成績表は `--root/progress.md` に書く。

```bash
python scripts/selfplay_loop.py run --root /mnt/project-files/carcassonne-runs/loop --minutes 50
python scripts/selfplay_loop.py status --root /mnt/project-files/carcassonne-runs/loop
```

定期実行は GitHub Actions（`.github/workflows/selfplay.yml`、6時間ごとに約5時間）で回す。計算だけなので Claude を使わない。
状態はブランチ `selfplay-state` の `loop/` に置き、毎回1コミットで上書きする（学習に使わない古いデータは消す）。
新しく採用が出たときだけ Issue が立つ。成績表は `selfplay-state` ブランチの `loop/progress.md`。

## 練習問題「次の一手」

AIの自己対戦から「この局面ならどこに置く？」形式の初心者向け問題を作り、AIの評価と解説つきの
1ファイルのページ `docs/learn/quiz.html` にまとめている（ブラウザで直接開ける）。`"level": "入門"` の問題は先頭に入門編として出る。

```bash
.venv\Scripts\python scripts/make_puzzles.py --seeds 0-23 --workers 4   # 候補局面を runs/puzzles/ に集める
.venv\Scripts\python scripts/build_puzzles.py                            # data/puzzles.json から docs/learn/quiz.html を作る
```

採用する局面と解説は `data/puzzles.json` に手で書く。AIの評価は、根の候補手ごとの平均報酬を予想最終点差に
換算したもの（`src/carcassonne/puzzles.py`）。
