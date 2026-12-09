---
name: steward
description: このリポジトリでPRを作る・直す・CIを通す・マージするときの手順。push前の確認、公開ページの作り直し、マージの仕方を決めている。
---

# PR の手順（carcassonne-research）

共通の手順（PR の書き方・CI・コンフリクト・マージ）は satou-aaaaa/shared-workflows の `routines/pr.md`。ここにはこのリポジトリだけの決まりを書く（食い違ったらこちらが優先）。

## push する前
1. `python scripts/check.py --quick` を実行する（ruff・整形・公開ページ・slow 以外のテスト、約20秒）。
   - lint や整形で落ちたら `python scripts/check.py --fix --quick` で直してから見直す。
   - エンジン（`src/carcassonne/fast*.py`, `state.py`, `mcts.py`）を触ったときは `--quick` を付けずに全テストを回す。
2. `data/`、`web/*_template.html`、`scripts/build_*.py`、`scripts/site_nav.py`、`scripts/board_svg.py` を
   変えたら `python scripts/build_pages.py` で `docs/` を作り直し、同じコミットに入れる。
   `docs/` の HTML は手で直さない（トップ・講座と研究の目次も `scripts/build_hubs.py` が作る）。
3. 公開ページ（docs/）やその元を変えたら、`.claude/skills/ui-check/SKILL.md` の手順でスマホ幅・PC幅の
   UI 点検をする（`node scripts/ui_check.mjs --shots ui-shots` と、スクリーンショットの目視）。
4. 本文に数値を書くページ（`docs/learn/rules.html` など）は、組み立てスクリプトがエンジンで検算する。
   検算で止まったら、数値か局面を直す。検算を外さない。

## CI
- `.github/workflows/test.yml` が `python scripts/check.py`（全テスト込み、約2分）と、UI 点検（`ui` ジョブ、`node scripts/ui_check.mjs`）を実行する。
- 対戦ページに関わるファイルを変えた PR は `perf` ジョブが元の main と重さを比べ、重くなっていたら止める（必須の `ui` が結果を見る。`docs/PERF.md`）。手元では `node scripts/perf_bench.mjs --base origin/main --head WORK --check`。意図して重くするときだけ、理由を docs/PERF.md に書いて `perf-ok` ラベル。
- 落ちたら、ローカルで同じ `scripts/check.py` を再現してから直す。`slow` マークのテストを
  CI で飛ばしたり、テストを無効にしたりしない。

## 自動の PR（auto/*）
- selfplay・AI content が作る PR は `scripts/merge_via_pr.sh` が作る。GITHUB_TOKEN の PR では pull_request の実行が承認待ちになるので、
  コミットに CI を飛ばす印を付けて承認待ちを作らせず、test・Secret scan を workflow_dispatch で回して、通ったときだけマージする。
  入れてよいのは生成物だけ（`AUTO_PATHS`）。
- 人が書くコミットの題・本文には、CI を飛ばす印（`[skip ci]` など）を書かない。書くとその push・PR の CI が全部動かなくなる。
- CI から gh を呼ぶときは `source scripts/gh_retry.sh` して `ghr gh ...`（5xx をやり直す）。Issue を作るのは `gh_issue_create_once`。
- selfplay・AI content に gh を呼ぶ手順を足したら、`tests/test_workflow_rehearsal.py` の REHEARSED に足し、にせものの gh（本物の上限・1回目は 504）で通しで動かす。本番でしか動かない手順は、ここで動かさないと数時間後に初めて落ちる（#92・#110・#118）。ワークフローは CI の actionlint も見る。
- コツ集の言い切りが新しい集計と合わないと `data/tips_blocked.json` と Issue ができる。直し方は Issue に書いてある。
- AI が変わると、集計や実戦の例（`pick_examples.py`）が見つからない・形が変わることがある。生成物の組み立ては、欠けたときにも作れるように書き（例が無い図は省く `drop_missing_figures`）、欠けた場合のテストを足す（`tests/test_ai_content.py` の test_tips_page_builds_when_an_example_is_missing）。今のデータでしか試さないと、チャンピオンが変わった本番で初めて落ちる（#282）。

## マージ
- 共通の手順（`routines/pr.md`）どおり、CI が緑で未解決のレビューが無ければ squash マージしてよい（satou さん 2026-10-10 にマージを任されている）。
- PR を出したら squash の auto-merge を予約する（`routines/pr.md`「GitHub の auto-merge を予約する」。`gh api -X PUT repos/satou-aaaaa/carcassonne-research/pulls/<番号>/ccr/auto_merge -f merge_method=squash`）。
  main の Ruleset の必須チェックは test・data・actionlint・ui・scan / scan（CodeQL は自動の PR で回らないので入れない）。チェックの名前を変えたら Ruleset も直す（直さないと永久に待つ）。
  自動の PR（auto/*）は Secret `AUTO_PR_TOKEN`（このリポジトリだけ・Contents と Pull requests を読み書きする細かい権限の鍵、satou さんが作る）で作ってマージする。人の鍵の PR なので pull_request の検査が必須チェックに数えられる（GITHUB_TOKEN の PR の workflow_dispatch の検査は数えられない。GitHub Docs「Troubleshooting required status checks」）。鍵が無い・期限切れだと `merge_via_pr.sh` が検査の前に止まる・PR を作れないで知らせる（2026-12-02 Issue #362）。

## X で告知（画面の大きめの変更）
- 対戦ページなど画面の大きめの変更（操作の流れ・見た目が目に見えて変わる・新しい機能）をマージしたら、その日のうちに X（小江戸カルカソンヌ部 @coedocarcasson）の告知の下書きを作り、satou さんにカードで「18〜19時に投稿してよいか」を聞く（2026-12-03 satou さんの依頼）。文言の直し・小さな不具合直し・研究だけの変更は告知しない。
- 同じ日に複数あれば1本の箇条書きにまとめる（リプライに分けない）。下書きと画像は `/mnt/project-files/x-posts/<日付>/`、口調・280字の数え方は前回の下書きに合わせる。画像は変わった画面のスクショ（`docs/` をローカルで開いて撮る）。
- 投稿は satou さんの OK のあとだけ（自動投稿しない）。

## 公開
- GitHub Pages は `main` の `/docs` を公開する設定（Settings → Pages）。マージすれば反映される。
