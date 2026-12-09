#!/usr/bin/env bash
# 点検用のアプリ（main.swift）を iPhone シミュレーター向けに作る（Xcode の swiftc。プロジェクトのファイルは要らない）。
#   bash scripts/ios_sim/webview_app/build.sh <出力先の .app>
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
APP=${1:?出力先の .app}
rm -rf "$APP" && mkdir -p "$APP"
cp "$HERE/Info.plist" "$APP/Info.plist"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
xcrun --sdk iphonesimulator swiftc -parse-as-library -O \
  -target "$(uname -m)-apple-ios17.0-simulator" -sdk "$SDK" \
  "$HERE/main.swift" -o "$APP/WebViewHost"
codesign --force --sign - "$APP"
