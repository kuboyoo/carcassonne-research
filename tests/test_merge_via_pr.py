"""scripts/merge_via_pr.sh を、にせものの gh で試しに動かして確かめる（GitHub には何もしない）。

本物の CI で初めて動いて落ちる、をなくすためのもの。流れ（検査を起こす→待つ→PR→マージ）と、
失敗したときに main へ入れないこと・一時的な失敗（504）でやり直すことを見る。
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "merge_via_pr.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None, reason="bash と git が要る"
)


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def setup(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    git(tmp_path, "clone", "-q", str(origin), str(seed))
    git(seed, "config", "user.name", "t")
    git(seed, "config", "user.email", "t@example.com")
    (seed / "docs").mkdir()
    (seed / "docs/champion.txt").write_text("gen622\n")
    git(seed, "add", ".")
    git(seed, "commit", "-q", "-m", "gen622")
    git(seed, "push", "-q", "origin", "HEAD:main")
    # CI の作業場所：この時点の main を取り出す（待たされた selfplay の回と同じ）
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "pull.rebase", "true")
    return origin, seed, work


FAKE_GH = r"""#!/usr/bin/env bash
# にせものの gh。呼ばれた引数を GH_LOG に書き、FAKE_* の設定どおりに答える
echo "gh $*" >> "$GH_LOG"
echo "${GH_TOKEN:-} $1 $2" >> "$GH_LOG.token"
once() {  # FAKE_FAIL_ONCE に書いたコマンドは、1回目だけ 504 で失敗する
  local key=$1 mark="$GH_LOG.$1"
  if [[ " ${FAKE_FAIL_ONCE:-} " == *" $key "* ]] && [ ! -e "$mark" ]; then
    touch "$mark"; echo "HTTP 504: 504 Gateway Timeout (https://api.github.com/graphql)" >&2; exit 1
  fi
}
case "$1 $2" in
  "workflow run") once dispatch; echo "https://github.com/o/r/actions/runs/$((RANDOM + 100))" ;;
  "run view")  # FAKE_STATES に書いた順に答え（例 "queued queued in_progress"）、使い切ったら completed
    n=$(cat "$GH_LOG.view" 2>/dev/null || echo 0); echo $((n + 1)) > "$GH_LOG.view"
    read -r -a states <<<"${FAKE_STATES:-}"
    if [ "$n" -lt "${#states[@]}" ]; then echo "${states[$n]}  $(git rev-parse HEAD)"
    else echo "completed ${FAKE_CONCLUSION:-success} $(git rev-parse HEAD)"; fi ;;
  "run list") echo 4242 ;;  # pull_request で起きた実行
  "pr list") [ -e "$GH_LOG.pr" ] && echo "https://github.com/o/r/pull/1"; true ;;
  "pr create") touch "$GH_LOG.pr"; once pr_create; echo "https://github.com/o/r/pull/1" ;;
  "pr merge") once pr_merge; true ;;
  "pr view") echo MERGED ;;
  "api -X") echo queued ;;
  "api repos/o/r/rules/branches/main") [ -n "${FAKE_RULESET:-}" ] && echo 7; true ;;
  "api repos/o/r/rulesets/7") echo "${FAKE_RULESET:-always}" ;;
  *) echo "知らない gh の呼び方: $*" >&2; exit 2 ;;
esac
"""


def run(work, tmp_path, **fake):
    fake_dir = tmp_path / "bin"
    fake_dir.mkdir(exist_ok=True)
    gh = fake_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    env = dict(
        os.environ,
        PATH=f"{fake_dir}{os.pathsep}{os.environ['PATH']}",
        GH_LOG=str(tmp_path / "gh.log"),
        GITHUB_REPOSITORY="o/r",
        GH_RETRY_WAIT="0",
        CHECK_POLL="0",
        **fake,
    )
    return subprocess.run(
        ["bash", str(SCRIPT), "champion", "t"],
        check=False,
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
    )


def calls(tmp_path):
    return (tmp_path / "gh.log").read_text().splitlines()


def new_change(tmp_path, path="docs/champion.txt"):
    origin, _seed, work = setup(tmp_path)
    (work / path).parent.mkdir(parents=True, exist_ok=True)
    (work / path).write_text("gen640\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "gen640")
    return origin, work


def test_same_change_already_in_main_is_success(tmp_path):
    origin, seed, work = setup(tmp_path)
    # 先の回が同じチャンピオンを main に入れた
    (seed / "docs/champion.txt").write_text("gen633\n")
    git(seed, "commit", "-q", "-am", "gen633 (先の回)")
    git(seed, "push", "-q", "origin", "HEAD:main")
    # 待たされた回も、古い main の上で同じ差し替えをする
    (work / "docs/champion.txt").write_text("gen633\n")
    git(work, "commit", "-q", "-am", "gen633 (待たされた回)")

    r = run(work, tmp_path)

    assert r.returncode == 0, r.stdout + r.stderr
    assert "もう main に入っていました" in r.stdout
    assert not (tmp_path / "gh.log").exists(), "差が無いのに PR を作ろうとした"
    assert git(origin, "for-each-ref", "refs/heads/auto/") == "", "差が無いのにブランチを残した"


def test_checks_run_before_the_pr_and_then_it_merges(tmp_path):
    """GITHUB_TOKEN の PR では pull_request の実行が承認待ちになり、すぐマージするとジョブ0件の failure が残った
    （2026-10-25〜11-03、auto/* で45回）。[skip ci] でそれを作らせず、検査は workflow_dispatch で回してから入れる。"""
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path)

    assert r.returncode == 0, r.stdout + r.stderr
    log = calls(tmp_path)
    order = [c.split()[1] + " " + c.split()[2] for c in log]
    assert order.index("workflow run") < order.index("pr create") < order.index("pr merge")
    assert any(c.startswith("gh workflow run test.yml --ref auto/champion-") for c in log)
    assert any(c.startswith("gh workflow run secret-scan.yml --ref auto/champion-") for c in log)
    pushed = git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/auto/").split()
    assert len(pushed) == 1
    assert "[skip ci]" in git(origin, "log", "-1", "--format=%B", pushed[0])


def test_failed_check_keeps_it_out_of_main(tmp_path):
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_CONCLUSION="failure")

    assert r.returncode == 1
    assert "検査が通らなかった" in r.stdout
    assert not any(c.startswith("gh pr create") for c in calls(tmp_path))
    assert git(origin, "for-each-ref", "refs/heads/auto/") == "", "通らなかったブランチを残した"


def test_only_generated_files_go_in(tmp_path):
    """自動の PR は生成物だけ（CodeQL を回さないのは、調べる対象のコードが入らないから）。"""
    _origin, work = new_change(tmp_path, path="src/carcassonne/x.py")

    r = run(work, tmp_path)

    assert r.returncode == 1
    assert "生成物でないファイル" in r.stdout
    assert not (tmp_path / "gh.log").exists()


def test_transient_504_is_retried_without_a_second_pr(tmp_path):
    """GitHub の API の 504（2026-11-03）で落とさない。作る要求は、やり直す前に既にできていないか探す。"""
    _origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_FAIL_ONCE="dispatch pr_create pr_merge")

    assert r.returncode == 0, r.stdout + r.stderr
    log = calls(tmp_path)
    assert sum(c.startswith("gh pr create") for c in log) == 1, "PR を2回作ろうとした"
    assert "マージしました" in r.stdout


def test_waiting_for_a_runner_does_not_count_as_running(tmp_path):
    """Actions の枠が詰まった夜、検査が44分空きを待ち、通る検査を「時間切れ」にした（2026-11-30 Issue #311）。
    空き待ちの時間は、動き出してからの上限（CHECK_TIMEOUT）に数えない。"""
    _origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_STATES="queued queued queued", CHECK_TIMEOUT="0")

    assert r.returncode == 0, r.stdout + r.stderr
    assert "マージしました" in r.stdout


def test_too_long_a_wait_for_a_runner_still_stops(tmp_path):
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_STATES="queued " * 50, CHECK_QUEUE_TIMEOUT="0")

    assert r.returncode == 1
    assert "空き待ちで時間切れ" in r.stdout
    assert not any(c.startswith("gh pr create") for c in calls(tmp_path))
    assert git(origin, "for-each-ref", "refs/heads/auto/") == "", "通らなかったブランチを残した"


def test_a_check_running_too_long_stops(tmp_path):
    _origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_STATES="in_progress " * 50, CHECK_TIMEOUT="0")

    assert r.returncode == 1
    assert "(時間切れ)" in r.stdout
    assert not any(c.startswith("gh pr create") for c in calls(tmp_path))


def test_stops_early_when_required_checks_cannot_be_met(tmp_path):
    """main の Ruleset に必須チェックがあり GitHub Actions が例外に無いと、workflow_dispatch の検査は数えられず
    マージが必ず断られる（2026-12-02 Issue #362。検査を全部通してから "base branch policy prohibits the merge"）。
    検査を回す前に止め、直し方を出す。"""
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_RULESET="never")

    assert r.returncode == 1
    assert "AUTO_PR_TOKEN" in r.stdout
    assert not any("workflow run" in c for c in calls(tmp_path)), (
        "止まるのが分かっているのに検査を起こした"
    )
    assert git(origin, "for-each-ref", "refs/heads/auto/") == "", "ブランチを残した"


def test_goes_on_when_actions_can_bypass_required_checks(tmp_path):
    _origin, work = new_change(tmp_path)

    r = run(work, tmp_path, FAKE_RULESET="pull_requests_only")

    assert r.returncode == 0, r.stdout + r.stderr
    assert any("pr merge" in c for c in calls(tmp_path))


def test_with_token_the_pr_checks_count_as_required_checks(tmp_path):
    """鍵 AUTO_PR_TOKEN があれば、その鍵で PR を作り、pull_request の検査を待ってからマージする。
    workflow_dispatch の検査は必須チェックに数えられないため（2026-12-03 Issue #362、satou 案「自動PR用の鍵を作る」）。"""
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path, AUTO_PR_TOKEN="tok", FAKE_RULESET="never")

    assert r.returncode == 0, r.stdout + r.stderr
    log = calls(tmp_path)
    order = [c.split()[1] + " " + c.split()[2] for c in log]
    assert "workflow run" not in order, "鍵があるのに workflow_dispatch で検査を起こした"
    assert order.index("pr create") < order.index("run list") < order.index("pr merge")
    pushed = git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/auto/").split()
    assert len(pushed) == 1
    assert "[skip ci]" not in git(origin, "log", "-1", "--format=%B", pushed[0]), (
        "[skip ci] だと PR の検査が動かない"
    )
    tokens = (tmp_path / "gh.log.token").read_text().splitlines()
    assert "tok pr create" in tokens and "tok pr merge" in tokens, "PR を鍵で作り・マージしていない"


def test_with_token_a_failed_check_keeps_it_out_of_main(tmp_path):
    origin, work = new_change(tmp_path)

    r = run(work, tmp_path, AUTO_PR_TOKEN="tok", FAKE_CONCLUSION="failure")

    assert r.returncode == 1
    assert "検査が通らなかった" in r.stdout
    assert not any(c.startswith("gh pr merge") for c in calls(tmp_path))
    assert git(origin, "for-each-ref", "refs/heads/auto/") == "", "通らなかったブランチを残した"
