#!/usr/bin/env bash
# CI（GitHub Actions）が作ったコミットを、検査を通してから PR で main に入れる。
#
#   bash scripts/merge_via_pr.sh <ブランチ名の頭> <PRのタイトル> [本文ファイル]
#
# main は Ruleset で「PR 必須」なので、直接 push すると断られる（2026-10-21〜22 の selfplay の失敗、Issue #66）。
# 流れ（鍵 AUTO_PR_TOKEN があるとき。2026-12-03〜）:
#   1. 今の HEAD のコミットを auto/<頭>-<日時> に push する。中身は生成物（AUTO_PATHS）だけに限る。
#   2. その鍵で PR を作る。人の鍵の PR なので、pull_request の検査（CHECK_WORKFLOWS: test.yml・secret-scan.yml）がふつうに動き、
#      main の Ruleset の必須チェックに数えられる。終わるまで待ち、どれかが成功でなければブランチを消して（PR は閉じる）終了コード 1
#      （ci-failure-issue.yml が Issue で知らせる）。
#   3. その鍵で squash マージし、ブランチを消す。GitHub Pages の公開を起こす（要 pages: write）。
#
# 鍵が無いとき（前からの流れ）: コミットに [skip ci] を付けて push し、検査を workflow_dispatch で起こして待ち、通れば
# GITHUB_TOKEN で PR を作ってマージする。GITHUB_TOKEN で作った PR の pull_request の実行は「承認待ち」になり、動かない
# （GitHub Docs「Triggering a workflow」）。すぐマージしてブランチを消すと、承認待ちの実行がジョブ0件の
# failure として残った（2026-10-25〜11-03 に auto/* の test・CodeQL・Secret scan で計45回）ので [skip ci] で作らせない。
# ただし workflow_dispatch の検査は必須チェックに数えられないので、2026-12-02 に必須チェックを足してからはマージできない
# （Issue #362）。その場合は検査を回す前に止めて、鍵の入れ方を出す。
# CodeQL（python・actions を調べる）は、生成物だけのこの変更には調べる対象が無いので必須にしていない（AUTO_PATHS で保証）。
#
# 呼ぶワークフローには actions: write（鍵が無いとき検査を起こす）・contents: write・pull-requests: write・pages: write と、
# ステップの env に AUTO_PR_TOKEN: ${{ secrets.AUTO_PR_TOKEN }} が要る。
set -euo pipefail

prefix=${1:?ブランチ名の頭}
title=${2:?PRのタイトル}
body_file=${3:-}

# 自動で入れてよいのは生成物だけ（重み・公開ページ・クイズ・コツ集の保留メモ・人から受け取った棋譜）
AUTO_PATHS=${AUTO_PATHS:-'^(docs/|models/eval_champion\.(npy|json)$|data/puzzles\.json$|data/tips_blocked\.json$|data/human_games\.jsonl$|data/human_game_names\.json$)'}
CHECK_WORKFLOWS=${CHECK_WORKFLOWS:-"test.yml secret-scan.yml"}
# 検査を待つ上限（秒）。空き待ち（queued）と、動き出してから（in_progress）を分けて数える。
# 前は合わせて40分で、Actions の枠が詰まった夜に検査が44分空きを待ち、通る検査を時間切れにした（2026-11-30 Issue #311）。
# 合わせて80分は、呼ぶジョブのいちばん短い timeout-minutes（human-games の90分）より短くしておく。
CHECK_QUEUE_TIMEOUT=${CHECK_QUEUE_TIMEOUT:-3000} # 空きを待つ上限（全部の検査で合わせて）
CHECK_TIMEOUT=${CHECK_TIMEOUT:-1800}             # 1つの検査が動き出してから終わるまでの上限（test は約10分）
CHECK_POLL=${CHECK_POLL:-20}
# shellcheck source=scripts/gh_retry.sh
source "$(dirname "$0")/gh_retry.sh"

git pull -q --rebase origin main
# 待っているあいだに、同じ中身が先に main へ入っていることがある（selfplay は同時に1本しか回らず、
# 待たされた回は古い main を取り出したまま走る）。rebase で空になったら入れる物は無いので、成功で終える。
# ここで止めないと、差の無い PR を作ろうとして失敗する（Issue #92、2026-10-28）。
if git diff --quiet FETCH_HEAD HEAD; then
  echo "同じ中身がもう main に入っていました。PR は作りません"
  exit 0
fi
other=$(git diff --name-only FETCH_HEAD HEAD | grep -vE "$AUTO_PATHS" || true)
if [ -n "$other" ]; then
  echo "::error title=生成物でないファイルが入っています::自動の PR に入れてよいのは生成物だけです（AUTO_PATHS）: $(echo "$other" | tr '\n' ' ')"
  exit 1
fi

# AUTO_PR_TOKEN（このリポジトリだけの細かい権限の鍵。Contents・Pull requests を読み書き）があれば、PR をその鍵で作る。
# 人の鍵で作った PR では pull_request の検査がふつうに動き、必須チェックに数えられる（GITHUB_TOKEN の PR だと承認待ちになり、
# 代わりに回す workflow_dispatch の検査は必須チェックに数えられない。GitHub Docs「Triggering a workflow」
# 「Troubleshooting required status checks」）。2026-12-03 satou 案「自動PR用の鍵を作る」（Issue #362）。
use_token=""
[ -n "${AUTO_PR_TOKEN:-}" ] && use_token=1
# PR を作る・マージする gh。鍵があればその鍵で（無ければ GITHUB_TOKEN）
prgh() {
  if [ -n "$use_token" ]; then GH_TOKEN="$AUTO_PR_TOKEN" "$@"; else "$@"; fi
}

if [ -z "$use_token" ]; then
  # main の Ruleset に必須チェックがあり、この鍵（GITHUB_TOKEN）が例外（bypass）に入っていなければ、マージは必ず断られる。
  # 下で回す workflow_dispatch の検査は、必須チェックに数えられない（GitHub Docs「Troubleshooting required status checks」:
  # workflow_dispatch で起きた実行の検査は "do not satisfy a required status check in a branch ruleset"）。
  # 2026-12-02 必須チェックを足したあと、Human games が検査を全部通したのに "base branch policy prohibits the merge" で
  # 3回落ちた（Issue #362）。検査を回す前に見て、何をすれば直るかを出して止める。読めなければ（権限など）先へ進む。
  for rid in $(ghr gh api "repos/${GITHUB_REPOSITORY}/rules/branches/main" \
    --jq '[.[] | select(.type == "required_status_checks") | .ruleset_id] | unique | .[]' 2>/dev/null || true); do
    can=$(ghr gh api "repos/${GITHUB_REPOSITORY}/rulesets/${rid}" --jq .current_user_can_bypass 2>/dev/null || true)
    if [ "$can" = never ]; then
      echo "::error title=自動の PR は必須チェックでマージできません::main の Ruleset（id ${rid}）に必須チェックがあり、GITHUB_TOKEN の PR では検査が数えられません。リポジトリの Secret AUTO_PR_TOKEN（このリポジトリだけ・Contents と Pull requests を読み書きできる細かい権限の鍵）を入れ、呼ぶステップの env に渡してください（Issue #362）"
      exit 1
    fi
  done
  # PR の pull_request で承認待ちの実行を作らせない（検査は下で workflow_dispatch で回す）
  git commit -q --amend -m "$(git log -1 --format=%B)" -m "[skip ci] 検査は scripts/merge_via_pr.sh が workflow_dispatch で回す"
fi
branch="auto/${prefix}-$(date -u +%Y%m%d-%H%M%S)"
git push -q origin "HEAD:refs/heads/${branch}"
sha=$(git rev-parse HEAD)
cleanup() { git push -q origin --delete "$branch" || true; }

if [ -z "$body_file" ]; then
  body_file=$(mktemp)
  echo "CI が自動で作った変更です（${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${GITHUB_RUN_ID:-}）。" > "$body_file"
fi

# PR を作る。作る要求が一時的な失敗で返っても作れていることがあるので、やり直す前にそのブランチの PR を探す
create_pr() {
  local i errf
  url=""
  python3 "$(dirname "$0")/cap_body.py" "$body_file"  # 本文の上限（65536 文字）に収める（#110）
  errf=$(mktemp)
  for ((i = 1; i <= GH_RETRY_TRIES; i++)); do
    url=$(prgh gh pr list --head "$branch" --state open --json url --jq '.[0].url // empty' 2>/dev/null || true)
    [ -n "$url" ] && break
    if url=$(prgh gh pr create --base main --head "$branch" --title "$title" --body-file "$body_file" 2>"$errf"); then break; fi
    url=""
    cat "$errf" >&2
    gh_transient "$(cat "$errf")" || break
    sleep "$GH_RETRY_WAIT"
  done
  rm -f "$errf"
  if [ -z "$url" ]; then
    echo "::error title=PRを作れませんでした::上の gh のメッセージを見る。よくある原因は、鍵 AUTO_PR_TOKEN に Pull requests: Read and write が無い・期限切れ、または Settings → Actions → General の「Allow GitHub Actions to create and approve pull requests」が切れている"
    cleanup
    exit 1
  fi
  echo "PR: $url"
}

# 検査を起こす。gh は起こした実行の URL を出す。出なければ一覧から探す
dispatch() {
  local wf=$1 out id="" i=0
  out=$(ghr gh workflow run "$wf" --ref "$branch" 2>&1) || { echo "$out" >&2; return 1; }
  id=$(grep -oE '/actions/runs/[0-9]+' <<<"$out" | head -n1 | grep -oE '[0-9]+$' || true)
  while [ -z "$id" ] && [ "$i" -lt 15 ]; do
    i=$((i + 1))
    sleep "$CHECK_POLL"
    id=$(ghr gh run list --workflow "$wf" --branch "$branch" --event workflow_dispatch --limit 1 \
      --json databaseId --jq '.[0].databaseId // empty' || true)
  done
  [ -n "$id" ] || { echo "$wf の実行が見つかりません" >&2; return 1; }
  echo "$id"
}

# PR を作ったときに pull_request で起きた検査の実行を探す（起きるまで少しかかる）
find_pr_run() {
  local wf=$1 id="" i=0
  while :; do
    id=$(ghr gh run list --workflow "$wf" --commit "$sha" --event pull_request --limit 1 \
      --json databaseId --jq '.[0].databaseId // empty' || true)
    [ -n "$id" ] && break
    i=$((i + 1))
    [ "$i" -lt 30 ] || { echo "$wf の pull_request の実行が見つかりません" >&2; return 1; }
    sleep "$CHECK_POLL"
  done
  echo "$id"
}

declare -A runs=()
if [ -n "$use_token" ]; then
  create_pr
  how="PR の pull_request で実行"
  for wf in $CHECK_WORKFLOWS; do
    if ! runs[$wf]=$(find_pr_run "$wf"); then
      echo "::error title=検査が起きませんでした::$wf（鍵 AUTO_PR_TOKEN で作った PR なのに pull_request の実行が無い。ワークフローに pull_request が要る）"
      cleanup
      exit 1
    fi
    echo "検査 $wf: ${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${runs[$wf]}"
  done
else
  how="workflow_dispatch で実行"
  for wf in $CHECK_WORKFLOWS; do
    if ! runs[$wf]=$(dispatch "$wf"); then
      echo "::error title=検査を起こせませんでした::$wf（ワークフローに workflow_dispatch と、呼ぶ側に actions: write が要る）"
      cleanup
      exit 1
    fi
    echo "検査 $wf: ${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${runs[$wf]}"
  done
fi

queue_deadline=$(($(date +%s) + CHECK_QUEUE_TIMEOUT))
failed=""
for wf in $CHECK_WORKFLOWS; do
  id=${runs[$wf]}
  run_deadline=""
  while :; do
    state=$(ghr gh run view "$id" --json status,conclusion,headSha --jq '"\(.status) \(.conclusion) \(.headSha)"' || echo "unknown")
    read -r status conclusion head <<<"$state"
    if [ "$status" = completed ]; then
      if [ "$conclusion" != success ]; then failed="$failed $wf($conclusion)"; fi
      if [ "$head" != "$sha" ]; then failed="$failed $wf(別のコミット $head)"; fi
      break
    fi
    now=$(date +%s)
    if [ "$status" = in_progress ]; then
      [ -n "$run_deadline" ] || run_deadline=$((now + CHECK_TIMEOUT))
      if [ "$now" -ge "$run_deadline" ]; then
        failed="$failed $wf(時間切れ)"
        break
      fi
    elif [ "$now" -ge "$queue_deadline" ]; then
      failed="$failed $wf(空き待ちで時間切れ)"
      break
    fi
    sleep "$CHECK_POLL"
  done
done
if [ -n "$failed" ]; then
  # ブランチを消すと、作った PR は閉じる（記録として残る）
  echo "::error title=検査が通らなかったので main に入れません::${failed# }（実行の URL は上に出しています。ブランチは消します）"
  cleanup
  exit 1
fi
echo "検査はすべて成功しました: $CHECK_WORKFLOWS"

if [ -z "$use_token" ]; then
  { echo; echo "検査（${how}し、すべて成功）:"; for wf in $CHECK_WORKFLOWS; do echo "- $wf: ${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-}/actions/runs/${runs[$wf]}"; done; } >> "$body_file"
  create_pr
fi

merged() { [ "$(prgh ghr gh pr view "$url" --json state --jq .state || true)" = MERGED ]; }
for i in 1 2 3; do
  # 一時的な失敗で返っても、マージは済んでいることがある
  if prgh ghr gh pr merge "$url" --squash --delete-branch --body "CI が自動で作り、検査（$CHECK_WORKFLOWS、${how}）を通した変更です。" || merged; then
    echo "マージしました: $url"
    # 公開を起こせなければ、ページが古いままなのでジョブを失敗にして知らせる
    for j in 1 2 3; do
      ghr gh api -X POST "repos/${GITHUB_REPOSITORY}/pages/builds" --jq .status && exit 0
      sleep 10
    done
    echo "::error title=公開（GitHub Pages）を起こせませんでした::マージは済み（$url）。Actions の pages build を手で回すか、次に main へ入る変更で公開されます"
    exit 1
  fi
  sleep 10
done
echo "::error title=PRをマージできませんでした::$url（必須チェックが揃っていない・鍵 AUTO_PR_TOKEN の権限や期限を見る）"
exit 1
