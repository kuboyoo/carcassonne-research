# BGA の対局を AI で振り返る拡張（試作・未公開）

Board Game Arena の **終わった対局のリプレイのページ（/gamereview）だけ** に「AIで振り返る」ボタンを足す Chrome 拡張です。
押すとその対局の記録を BGA から1回だけ読み、名前を消して、カルカソンヌ入門の対戦ページ（振り返り）を新しいタブで開きます。

- 対局中のページでは動きません（`manifest.json` の `matches` が `/gamereview` だけ）。対戦ページ側も、終局まで指した対局（71枚）しか開きません。
- 記録を読むのはボタンを押したときだけ。BGA のログイン情報・要求の印は BGA の外へ送りません。名前も渡しません。
- 公開（Chrome ウェブストア）は BGA の許可の返事を待ってから（docs/BGA_IMPORT.md）。

## 試し方

1. `chrome://extensions` を開き、右上の「デベロッパー モード」を入れる
2. 「パッケージ化されていない拡張機能を読み込む」でこのフォルダ（`extension/bga`）を選ぶ
3. BGA で終わったカルカソンヌの対局のリプレイを開き、右下のボタンを押す

`bga_import.js` は `web/bga_import.js` の写し（tests/test_bga_import.py が同じか確かめる）。
