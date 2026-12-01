# 対戦ページのAI「シャラクソンヌ」（深層学習版）

対戦ページ（`docs/play.html`）の強さの選択に足した、もう1つの相手。方策と価値を出す網（Transformer）と PUCT の探索で指す
AlphaZero 型のAIで、別リポジトリ（dlcarcassonne・ccarcassonne）で学習したもの。ほかの強さ（最強・標準・やさしい）と
コーチの採点・ヒントは今までどおり `web/carcassonne_engine.js` が計算し、この相手の手だけをここに書く仕組みで計算する。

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
