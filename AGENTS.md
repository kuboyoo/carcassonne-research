# AGENTS.md

<!-- AI エージェント共通の指示（Claude・Codex・Gemini・Copilot などが読む）。CLAUDE.md はこれを取り込むだけ。 -->

カルカソンヌ（基本セット・2人対戦）の強いAIを作る研究リポジトリ。背景とロードマップは README.md と docs/ROADMAP.md。

## 準備（最初に一度）

```bash
bash scripts/setup.sh   # .venv を作り requirements.txt を入れる（Python の版は .python-version）。何度実行してもよい（Windows は Git Bash で）
```

以後のコマンドは .venv の Python で動かす。Claude Code のクラウドセッションでは `.claude/settings.json` のフックが自動で実行し、.venv を PATH の先頭に置く。

## push する前の確認

```bash
python scripts/check.py --quick   # ruff・整形・公開ページ・slow 以外のテスト
```

このリポジトリだけの PR の決まり（確認コマンド・公開ページの作り直し）は `.claude/skills/steward/SKILL.md`（共通の手順より優先）。

## 公開

- GitHub Pages は `main` の `/docs` を公開する。`docs/` の HTML はすべて `scripts/build_pages.py` で作り直す（手で直さない）。
- サイトは「講座」`docs/learn/`・「研究」`docs/research/`・「対戦」`docs/play.html` の3部。置き場所は `scripts/i18n.py` の `LOC`、リンクは論理名（`rules.html`）で書けば置き場所に合わせて直る。古いURLは転送ページ（`scripts/build_redirects.py`）。新しいページは `LOC`・`site_nav.GROUPS` に足す。
- 英語版は `docs/en/`（同じファイル名）。日本語の文を変えたら、対訳表 `web/i18n/en/<ページ>.json`（クイズの問題は `data/puzzles.json` の `"en"`）も直す。訳し漏れ・古い訳があると `build_pages.py` が止まる（`py scripts/i18n.py todo <名前> <ファイル>` でひな形が出る）。
- ほかの言語（39言語: 欧州の主な言語・世界大会の上位国の言語・話す人の多い言語。一覧は `scripts/i18n.py` の `EXTRA`・`LANG_INFO`）は `docs/<言語>/`。右から左に書く言語（`RTL`: ar・fa・ur）は `<html dir="rtl">` になるので、新しい CSS は `margin-inline-start` など左右によらない書き方にし、盤（canvas）は `dir="ltr"` のままにする。対訳表 `web/i18n/<言語>/<名前>.json` は英語の対訳表と同じ日本語の鍵＋組み立てスクリプトが作る文 `web/i18n/gen/<名前>.json`（数は `{0}`）、クイズの問題は `web/i18n/<言語>/puzzles.json`。英語の対訳表を変えたら、全言語の訳も同じ PR で直す（`py scripts/i18n.py missing <言語>` で足りない項目、`py scripts/i18n.py check <言語>` で点検。用語は `web/i18n/<言語>/GLOSSARY.md` の公式訳）。言語はブラウザの設定で自動で選び、🌐 の言語メニューで選んだ言語を覚える（`scripts/i18n.py`）。
- SNS にリンクを貼ったときのカード（og:・twitter:）は `scripts/i18n.py` の social_head が全ページに入れる（`i18n.write_pair` の add_head）。画像 `docs/og-card.png`・`docs/en/og-card.png` は `node scripts/make_og_card.mjs` で作り直す。
- 対戦ページの「Xでシェア」は、結果（7種）×AIの強さ（4種）ごとに別の画像のカードが出るページ `docs/share/` を貼る（X のカードは静的なので組ごとに用意）。組と文言は `web/share_cards.json`、画像は `node scripts/make_share_cards.mjs`、ページは `scripts/build_share_pages.py`。強さを足したら3つとも直す。
- ページを変えたら毎回、スマホ幅とPC幅で UI を点検して直す（`node scripts/ui_check.mjs --shots ui-shots`、手順は `.claude/skills/ui-check/SKILL.md`）。CI の test.yml `ui` ジョブも同じ点検をする。
- 対戦ページ・コツ集・クイズのAIは、いつも最新チャンピオン（`models/eval_champion.npy`）。チャンピオンが変わると `selfplay.yml` と `ai-content.yml` が自動で作り直す。AIの成績や判断例を本文に手で書かない（集計値から組み立て、`build_tips_page.py` の check_claims で確かめる）。

## 研究の進め方

- 研究の「次にやること」は `docs/BACKLOG.md`。毎日の研究の回（shared-workflows の `routines/research-loop.md`）がここから1件ずつ進める。
- 人に頼まれた研究も、始める前に一覧へ項目を足し（または「作業中」にし）、終わったら「済み」と結果を書く。結果は効かなかったものも `docs/EXPERIMENTS.md` に残す。
- 重い対局・学習は `research-run.yml`（Actions、結果はブランチ `research-results`）で回す。何台も並べるときは別々に何回も起こさず、1回の起動で `shards`（同時12台まで。番号はコマンドの中で `${RESEARCH_OUT##*-}`）を使う。枠を使い切るとサイト公開や CI が止まる。 PR の CI・サイト公開が3分待つと研究の計算は枠を譲って止まる（status.txt に `yielded:`、残りは起こし直す）。長いコマンドは1局ごとに `$RESEARCH_YIELD_FILE` を見て、あれば結果を書いて終わる。

## 共通のきまり

- PR の作り方・マージの仕方は satou-aaaaa/shared-workflows の `routines/pr.md`、全体のきまりは `routines/common.md` に従う。
- CI の部品（CI失敗Issue・ブランチ片付け）は shared-workflows の共通部品を呼ぶ。
  リポジトリ側の .github/workflows には呼び出しと設定値だけを書く。
- Claude 以外の AI・人が作業するときは、shared-workflows の `routines/tool-map.md`（道具の置き換え）と `routines/without-claude.md` を読む。
