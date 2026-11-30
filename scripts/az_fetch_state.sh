#!/usr/bin/env bash
# az.yml: 系統の状態（ブランチ $1 の az/）を作業フォルダに取る。
# まだ無い系統（az-state-<名前>）は、main（az-state）の今の網から分かれる（Adam の状態も引き継ぎ、
# リプレイバッファの前の回の番号だけは消す）。どちらも無ければ最初の網を作る。
set -euo pipefail
state="$1"
if git fetch -q --depth 1 origin "$state" 2>/dev/null; then
  git archive FETCH_HEAD az | tar x
elif [ "$state" != "az-state" ] && git fetch -q --depth 1 origin az-state 2>/dev/null; then
  git archive FETCH_HEAD az | tar x
  python3 - <<'PY'
import json
from pathlib import Path

p = Path("az/state.json")
st = json.loads(p.read_text(encoding="utf-8"))
st.pop("last_run", None)
st["forked_from_gen"] = st["gen"]
p.write_text(json.dumps(st, indent=1), encoding="utf-8")
PY
  echo "main の世代 $(python3 -c "import json;print(json.load(open('az/state.json'))['gen'])") から分かれます"
else
  python scripts/az_train.py init --root az
fi
