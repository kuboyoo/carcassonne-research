# シャラクソンヌを自己対戦で学び直す（R-035）

AlphaZero / KataGo と同じ流れで、今の網（`docs/deep/model.onnx`）から続きを学ぶ。

1. **自己対戦**（`scripts/deep_selfplay.mjs`）: 1手ごとに 25% の確率で 800回、ほかは 160回だけ読む（playout cap randomization）。
   根に Dirichlet ノイズ、最初の12手は訪問数に比例して選ぶ。800回読んだ手だけ学習の目標にする。
2. **学習用の配列**（`scripts/deep_dataset.mjs`）: 局面を網の入力に符号化し、盤の対称（8通り）を乱数で選ぶ。
3. **学習**（`scripts/deep_train.py`）: 方策は訪問数の割合との交差エントロピー、価値は終局の勝ち負け（1/0/-1）と tanh(価値) の二乗誤差。
   網は `scripts/deep_net.py`（model.onnx の計算グラフを読んで PyTorch で書き直したもの。元と出力が 1e-5 以内で一致）。
4. **採用判定**（`scripts/deep_match.mjs` の `opponentModel`）: 同じ探索数で元の網と対戦し、勝ち越したときだけ差し替える。

## どこで動かすか

- **GitHub Actions**（`research-run.yml`）: CPU でも数千局ぶんなら数時間で学べる。外のライブラリ（torch・onnxruntime）はここで入れる。
  対戦を何台にも分けるときは `shards=15` のように1回で起こす（同時12台まで、番号は `${RESEARCH_OUT##*-}`）。
- **PC（GTX 1070）**: 夜だけ。作業フォルダは G: に置く（C: は空きがない）。
  ```
  cd /d G:\carcassonne-research
  py -m pip install torch --index-url https://download.pytorch.org/whl/cu121
  py -m pip install onnx numpy
  py scripts\deep_train.py --data G:\deep\ds --out G:\deep\train --minutes 480
  ```
  途中で止めても、同じ `--out` でもう一度動かせば `ckpt.pt` から続きを学ぶ。
- **Kaggle（T4×2・1回12時間まで）**: `--minutes 660` で区切り、`ckpt.pt` を次の回の入力にする。T4 は自動で混合精度（半精度）になる。
