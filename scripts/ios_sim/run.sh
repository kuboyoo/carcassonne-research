#!/usr/bin/env bash
# iPhone シミュレーターの本物の Safari（WebKit・iOS の作り）で、対戦ページをシャラクソンヌ相手に自動で指し、
# Safari の画面の処理（WebContent）と GPU の処理のメモリを測る（.github/workflows/ios-sim.yml。macOS と Xcode が要る）。
#   bash scripts/ios_sim/run.sh [手数=30] [上限MB=1400] [ブラウザ=safari|edge|chrome|firefox]
# safari は Safari 本体。edge・chrome・firefox は、それらと同じ作り（アプリの中の WKWebView）の点検用アプリ
# （webview_app/）をその名乗り（UA）で動かす。2026-12-08 落ちる動画のブラウザは iPhone の Edge だった
# 2026-12-07 iPhone 16 で思考中に Safari がページを落とした（メモリ超過）。Linux の WebKit では WebGPU もメモリの上限も再現できないため。
# 上限の目安: iOS は1つの処理のメモリが 1.4〜2GB を超えると強制終了する（WebKit bug 256703・three.js forum「Memory limit crash on iOS 26」）。
# シミュレーターは強制終了しないので、測った最大値を上限と比べて落とす。
set -euo pipefail
MOVES=${1:-30}
LIMIT_MB=${2:-1400}
BROWSER=${3:-safari}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${OUT:-$ROOT/ios-sim-out}
mkdir -p "$OUT"
# 点検のページは scripts/build_play_page.py が docs/diag/selftest.html に写したもの（実機でも同じページを開ける）
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
python3 "$ROOT/scripts/ios_sim/server.py" 8000 "$ROOT/docs" > "$OUT/log.txt" 2>&1 &

# いちばん新しい iOS の iPhone 16（無ければ iPhone のどれか）を起こす
UDID=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
d = json.load(sys.stdin)["devices"]
runtimes = sorted((k for k in d if "iOS" in k), key=lambda k: [int(x) for x in k.rsplit("iOS-", 1)[1].split("-")], reverse=True)
for want in ("iPhone 16", "iPhone 17", "iPhone"):
    for k in runtimes:
        for dev in d[k]:
            if dev["name"].startswith(want) and dev["isAvailable"]:
                print(dev["udid"]); print(dev["name"], k, file=sys.stderr); sys.exit()
sys.exit("no iPhone simulator")')
xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b
# 起きた直後は Safari を開けずに時間切れになることがある（2026-12-07 の2回目）。間をおいて3回まで試す
URL="http://127.0.0.1:8000/diag/selftest.html?moves=$MOVES${4:+&$4}"  # 4つ目の引数: 調べるための切り替え（selftest.html の recycle・coach・read）
IOS="Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)"
case "$BROWSER" in
  safari) UA="" ;;
  edge) UA="$IOS Version/18.0 EdgiOS/143.3650.51 Mobile/15E148 Safari/605.1.15" ;;
  chrome) UA="$IOS CriOS/143.0.7499.92 Mobile/15E148 Safari/604.1" ;;
  firefox) UA="$IOS FxiOS/146.0 Mobile/15E148 Safari/605.1.15" ;;
  *) echo "ブラウザは safari・edge・chrome・firefox のどれか"; exit 2 ;;
esac
if [ "$BROWSER" != safari ]; then
  bash "$ROOT/scripts/ios_sim/webview_app/build.sh" "$OUT/WebViewHost.app"
  xcrun simctl install "$UDID" "$OUT/WebViewHost.app"
fi
for i in 1 2 3; do
  if [ "$BROWSER" = safari ]; then
    xcrun simctl openurl "$UDID" "$URL" && break
  else
    xcrun simctl launch "$UDID" io.github.satou-aaaaa.webviewhost -url "$URL" -ua "$UA" && break
  fi
  echo "::warning::シミュレーターで $BROWSER を開けなかった（${i}回目）"
  sleep $((i * 20))
done

# 10秒ごとに Safari の処理のメモリを測る（phys_footprint は iOS が強制終了の判断に使う値。取れなければ RSS）
mem() {
  ps -axo pid=,rss=,command= | grep -E "CoreSimulator.*com\.apple\.WebKit\.(WebContent|GPU)" | grep -v grep | while read -r pid rss cmd; do
    kind=$(echo "$cmd" | grep -oE "WebKit\.(WebContent|GPU)" | head -1)
    fp=$(footprint -p "$pid" 2>/dev/null | grep -m1 -iE "phys_footprint|Footprint:" | grep -oE "[0-9.]+ ?[KMG]B" | head -1 || true)
    echo "$kind pid=$pid rss=$((rss / 1024))MB footprint=${fp:-?}"
  done
}
peak=0
end=$(( $(date +%s) + 60 * 50 ))
while [ "$(date +%s)" -lt "$end" ]; do
  sleep 10
  m=$(mem || true)
  echo "[$(date +%H:%M:%S)] $(echo "$m" | tr '\n' ' ')" | tee -a "$OUT/mem.txt"
  for v in $(echo "$m" | grep WebContent | grep -oE "rss=[0-9]+" | cut -d= -f2) $(echo "$m" | grep WebContent | grep -oE "footprint=[0-9.]+ MB" | grep -oE "[0-9]+" | head -1); do
    [ "$v" -gt "$peak" ] && peak=$v
  done
  grep -q "^LOG done" "$OUT/log.txt" && break
done
xcrun simctl io "$UDID" screenshot "$OUT/last.png" || true
echo "---- ページからの記録"; cat "$OUT/log.txt"
echo "---- $BROWSER の画面の処理のメモリの最大: ${peak}MB（上限 ${LIMIT_MB}MB）"
fail=0
grep -q "^LOG done ok" "$OUT/log.txt" || { echo "::error::最後まで指せなかった（ページからの記録を見る）"; fail=1; }
grep -q "^LOG reloaded" "$OUT/log.txt" && { echo "::error::途中でページが落ちて読み込み直された"; fail=1; }
grep -q "^LOG error" "$OUT/log.txt" && { echo "::error::ページでエラー"; fail=1; }
# 点検用アプリが本当にそのブラウザの名乗りで開いたか（名乗りが違えば、そのブラウザの点検になっていない）
if [ -n "$UA" ]; then
  tok=$(echo "$UA" | grep -oE "(EdgiOS|CriOS|FxiOS)/" | head -1)
  grep -q "^LOG ua .*$tok" "$OUT/log.txt" || { echo "::error::$BROWSER の名乗り（$tok）で開けていない"; fail=1; }
fi
# GitHub の Mac は仮想マシンで GPU が使えず、シミュレーターの Safari に WebGPU が出ない（2026-12-07 確認）。
# そのときは小江戸くんと指し、Safari の WebKit・iOS の作りで対局が最後まで進むことと、メモリだけを確かめる
grep -q "^LOG gpu false" "$OUT/log.txt" && echo "::warning::シミュレーターで WebGPU が使えない（シャラクソンヌは点検できず、小江戸くんで点検）"
[ "$peak" -gt "$LIMIT_MB" ] && { echo "::error::メモリが上限を超えた（${peak}MB > ${LIMIT_MB}MB）。iPhone ではページが落とされる"; fail=1; }
exit $fail
