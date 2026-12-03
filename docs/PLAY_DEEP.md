# 対戦ページのAI「シャラクソンヌ」（深層学習版）

対戦ページ（`docs/play.html`）の強さの選択に足した、もう1つの相手。方策と価値を出す網（Transformer）と PUCT の探索で指す
AlphaZero 型のAIで、別リポジトリ（dlcarcassonne・ccarcassonne）で学習したもの。ほかの強さ（最強・標準・やさしい）は今までどおり
`web/carcassonne_engine.js` が計算し、この相手の手と、おすすめの手（ヒント・初心者モードの採点・再生の採点。どの強さと対戦していても）を
ここに書く仕組みで計算する。おすすめの手は `deep_player.mjs` の `analyze`（AIの手と同じ探索で、回数 `DEEP["analyzeSims"]`・時間
`DEEP["analyzeMs"]` の早いほうで打ち切り、根の手ごとの Q を JS エンジンと同じ式 30·atanh(Q) で点差に直す）。WebGPU が無い端末や
計算に失敗したときは、今までどおり JS エンジンの最強設定で出す。どちらのAIが出したかは、盤の「おすすめ」「ヒント」の札の下（「シャラクソンヌ」か「小江戸くん」＝JS エンジンの「強い」）と説明文の最後に出す（2026-12、X で「おすすめが悪手では」と聞かれたとき画面から分からなかったため）。

## 動かし方（利用者から見て）

- 強さの一番上の「最強: シャラクソンヌ」を選ぶと（R-033 で線形評価の「強い」に210局 0.938・+19.4点。既定の選択は初めての人向けの「やさしい」のまま）、初回だけ網（約29MB）と計算用のライブラリ（転送は約6MB）を読み込む。読み込みの進み具合は
  盤の上の案内に出る。2回目からはブラウザのキャッシュから読む。
- WebGPU が使えるブラウザが要る。使えない端末では選択肢を選べないようにし、理由を選択肢に書く。
- 1手は「3200回の探索」か「9秒」の早いほうで打ち切る（10秒以内に指す）。速い GPU ほど多く読める。

## 仕組み

| 役割 | 置き場所 | 中身 |
|---|---|---|
| 局面・観測・探索・網の出力の後処理 | `web/deep/ccarcassonne_core.mjs`・`.wasm`、`ccarcassonne.mjs`、`research.mjs` | ccarcassonne（C++）を WebAssembly にしたもの（持ち込み。下の「持ち込んだもの」） |
| 1手の進め方 | `web/deep/deep_player.mjs` | 山札と着手列から局面を作り、「葉を集める → 網で評価 → 木へ戻す」を回数か時間の上限まで繰り返して、訪問数が最大の手を返す |
| 網の読み込みと計算 | `web/deep/deep_worker.js` | Web Worker。ONNX Runtime Web（WebGPU）で網を動かす。画面は止まらない |
| 網 | `docs/deep/model.onnx`・`model.json` | 重み（fp16 で保存、計算は fp32）と、名前・SHA-256・探索の設定 |
| ページとの橋渡し | `web/play_local.js`（「シャラクソンヌ」の節） | 強さがシャラクソンヌのときだけ Worker を作り、AIの手の計算を頼む |

- `web/deep/` は `scripts/build_play_page.py` が `docs/deep/` へ写す（日本語版と英語版で共用。英語版は `../deep/` を読む）。
  網だけは大きいので `docs/deep/` に1つだけ置く（`web/` に元を置かない）。`docs/deep/model.json` が無ければ、
  この強さを選択肢に出さない。
- 局面の受け渡しは、ほかの強さと同じ「山札と着手列」。Worker の中で JS エンジンと WASM の両方を同じ手順で進め、
  手の表し方（マス・向き・ミープルの位置）は `research.mjs` が変換する。変換の表は読み込み時に `play_data.js` と突き合わせ、
  合わなければ止まる。
- 網へは一度に8局面（探索の葉の束と同じ数）までを渡す。根では全合法手（多いと200手以上）を一度に評価するが、そのまま渡すと
  GPU のバッファの上限を超えて止まり、束の形の種類が増えるほど GPU のメモリも増え続けた（1局で 3GB 超。分けると約 0.3GB）。
- 計算に失敗したら（読み込めない・GPU のエラーなど）、Worker を作り直して同じ手をもう一度だけ計算する。それでもだめなら
  エラーを出す（自分の手は残っているので、ページを開き直すと続きから指せる）。
- 探索の設定は `model.json` の `search`（学習側のベンチマークと同じ値）をそのまま使う。回数と時間の上限は
  `scripts/build_play_page.py` の `DEEP`。読み切りは使わない。
- ONNX Runtime Web は版を固定して CDN（jsDelivr）から読み、SHA-256 が `DEEP["ort"]` の値と同じときだけ動かす。
  自分のサイトに置きたいときは、同じ2つのファイルを `docs/deep/` などに置いて `DEEP["ort"]["base"]` を変える。
- 棋譜（研究用に送ってもらう形）の `level` は `"deep"`、`ai` は網の名前（`model.json` の `name`）。

## AIの読み（勝率・予測点差・地物の帰属）

盤の右上の「読み」ボタン（シャラクソンヌを動かせる端末だけに出る。押すと網を読み込む）で、今の盤面についての網の予測を出す。
プレイヤーが「AIは今の局面をどう見ているか」を自分の見立てと比べるための表示で、強さの選択とは関係なく使える（相手が「やさしい」でも、再生中でもよい）。

- 出すもの: 人から見た勝率（網の value）、予測点差（囲碁の目数差にあたる）と最終得点の予測、手数ごとの推移のグラフ（再生中は全手を順に読み、押すとその手へ）、
  盤の色分け（都市・道・草原・修道院の点を最後に誰が取りそうか。囲碁の地にあたる。人・AIの色、両方なら黄、誰も取らない見込みなら塗らない。
  特徴の断片ごとの予測を平均し、いちばん見込みの高い取り手の色で、自信が高いほど濃く塗る）。
- 見せ方（2026-12、lichess・chess.com の評価バーと評価グラフ、囲碁の KaTrain の「何点損したか」の点にならう）:
  盤の上の勝率のバー（左が人・右がAI）、勝率の推移のグラフ（50%の点線、「▲人有利 ▼AI有利」、押すとその手へ／その手を盤で示す）、
  人の手の良し悪しの印（グラフの点・棋譜の行・バーの横）。印は勝率の下がり幅で決める: 15%以上で「悪手」（赤）、8%以上で「疑問手」（橙）。
- 手の良し悪しの比べ方: 手の前の勝率（人の番の局面の読み）と、手の直後の勝率を比べる。手の直後の勝率は `read` に `after: true` を
  渡したときの `after`（`readAfter`）で、次に引くタイルの全種類について網を1回ずつ通し、山札の残り枚数で平均した先手の勝率
  （チャンス節点の期待値）。相手が次に引いたタイルの運を混ぜないため。`play_local.js` は人が指した直後の局面にだけ頼む（1手で網を最大25回）。
  対局中は AI の返し手まで済んだ局面が届くので、`DEEP_READ.now` が人の直前の手の前後の局面も読む。
- 計算: `deep_player.mjs` の `read`（探索なしで網を1回通す）。Worker への頼み方は手と同じで `kind: "read"`。結果は対局ごと・着手列ごとに
  `play_local.js` が覚える（`DEEP_READ`）。ローカルサーバー版（`scripts/play_human.py`）には無い。
- 網の出力: `policy`・`value` のほかに、補助のヘッドを書き出した網なら `owner`（[n,t,13,4] の logit。観測と同じトークン順で、13 は
  辺4→半辺8→修道院1、4 は 誰もいない／自分／相手／両方。ccarcassonne の docs/OBSERVATION.md「補助の教師」）と `score`（[n,2] の最終得点の
  予測。自分・相手。[n] なら自分から見た点差）を読む。無ければ勝率だけを出す（2026-12 時点の e9-h384-060000 は value だけ）。
  タイルのトークンは frontier の後に置いた順に並び、こちらの断片 → slot は `cc.slotOfPiece`、欄は slot − 1。
  `tests/test_play_deep.py` の `test_read_maps_aux_outputs_to_the_board` が、この対応と先手・後手への向きの直しを確かめる。

## 網を差し替える

dlcarcassonne で書き出して `docs/deep/` に置き、ページを作り直す。

```bash
# dlcarcassonne の側
python scripts/export_web.py --checkpoint <重み.pt> --name <名前> --out-dir <このリポジトリ>/docs/deep
# このリポジトリ
python scripts/build_pages.py
```

`model.onnx` は約29MB（GitHub の1ファイル 100MB の上限の内。差し替えるたびに履歴が同じだけ増える）。

## ライセンス

`web/deep/` と `docs/deep/` の中身（網の重み `model.onnx`・`model.json`、ccarcassonne の WebAssembly 版、`deep_player.mjs`・
`deep_worker.js`）は GNU General Public License v3.0 で公開する（全文は `web/deep/LICENSE`）。著作権者は dlcarcassonne・
ccarcassonne の作者（kuboyoo）。このディレクトリの外（サイト本体）には及ばない。

## 持ち込んだもの

- `web/deep/ccarcassonne_core.mjs`・`ccarcassonne_core.wasm`・`ccarcassonne.mjs`・`research.mjs`: ccarcassonne の
  `build/wasm/`（コミット 69e1ae7）の写し。直すときは ccarcassonne の側で直して写し直す（ここで手を入れない）。
- ONNX Runtime Web 1.31.1（MIT License、Microsoft）: リポジトリには入れず、CDN から読む。

## 確かめ方

- `tests/test_play_deep.py`（node）: 乱択の対局で WASM と JS エンジンの合法手が毎手一致すること、決まった評価（一様な方策）で
  1手が合法手になり回数・時間の上限で止まること、`docs/deep/` の中身（`model.json` の SHA-256 と大きさ）。
- 網つきの確認（CI では動かさない。GPU とブラウザが要る）は dlcarcassonne の `docs/DESIGN.md` §11 に手順と実測値がある。
