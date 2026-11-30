"""手元の PC でも AlphaZero 型の自己対戦（R-032、az.yml）に加わる。

satou「PC つけっぱにしているので、使ってもらっても大丈夫」（2026-11-30）。Actions の実行場所（self-hosted runner）には
しない（公開リポジトリでは、他人の PR のコードが PC で動く恐れがあるため）。

くり返し:
  1. ブランチ az-state から今の網（az/current.npy）と世代を取る
  2. `az_train.py selfplay` を --minutes 分回す（PC の全コア − --spare。10分ごとに最新の網を読み直す）
  3. 記録をブランチ az-extra-<名前> に1コミットで置く（直近4回ぶんのファイルを残す。force push、履歴は増やさない）
az.yml の学習役が、まだ使っていない記録を学びに混ぜる（`az_train.py extras`）。

  python scripts/az_local.py --name pc1            # 止めるまで続ける（Ctrl+C）
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str, input: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=True, capture_output=True, input=input
    ).stdout


def fetch_state(tmp: Path) -> dict:
    git("fetch", "-q", "origin", "+refs/heads/az-state:refs/remotes/origin/az-state")
    st = json.loads(git("show", "origin/az-state:az/state.json"))
    (tmp / "current.npy").write_bytes(git("show", "origin/az-state:az/current.npy"))
    return st


KEEP = 4  # ブランチに残す回数（学習役が取りに来るのが遅れても、前の回の記録を上書きで失わない）


def push_result(name: str, npz: Path, info: dict) -> None:
    """extra/<name>-<時刻>.npz と .json を、直近 KEEP 回ぶん残したコミットにして az-extra-<name> に force push する。

    1つのファイルを毎回上書きすると、学習役（az.yml）が取りに来る前に次の回を置いたとき前の回が使われずに消える。
    学習役は id で使ったものを覚えているので、同じ記録を二度使うことはない。作業ツリーは触らない。
    """
    stem = f"{name}-{time.strftime('%Y%m%d%H%M%S', time.gmtime())}"
    keep: dict[str, list[str]] = {}
    ref = f"refs/remotes/origin/az-extra-{name}"
    # ブランチがあるかは ls-remote で確かめる（通信の失敗を「まだない」と取り違えて前の回を消さない。
    # 失敗したら例外のまま上に返し、この回は5分後にやり直す）
    if git("ls-remote", "--heads", "origin", f"az-extra-{name}").strip():
        git("fetch", "-q", "origin", f"+refs/heads/az-extra-{name}:{ref}")
        for ln in git("ls-tree", f"{ref}:extra").decode().splitlines():
            meta, fname = ln.split("\t", 1)
            old = fname.rsplit(".", 1)[0]
            if old == name or old.startswith(f"{name}-"):  # 前の版の名前（<name>.npz）も残す
                keep.setdefault(old, []).append(f"{meta}\t{fname}")
    rows = [r for old in sorted(keep)[-(KEEP - 1) :] for r in keep[old]]
    b1 = git("hash-object", "-w", str(npz)).decode().strip()
    b2 = git("hash-object", "-w", "--stdin", input=json.dumps(info).encode()).decode().strip()
    rows += [f"100644 blob {b1}\t{stem}.npz", f"100644 blob {b2}\t{stem}.json"]
    inner = git("mktree", input=("\n".join(rows) + "\n").encode())
    tree = (
        git("mktree", input=f"040000 tree {inner.decode().strip()}\textra\n".encode())
        .decode()
        .strip()
    )
    commit = (
        git("commit-tree", tree, "-m", f"手元の自己対戦 {name} 世代{info['gen']}").decode().strip()
    )
    for i in range(4):
        try:
            git("push", "-q", "-f", "origin", f"{commit}:refs/heads/az-extra-{name}")
            return
        except subprocess.CalledProcessError:
            time.sleep(10 * 2**i)
    raise RuntimeError("push に失敗しました")


def main_cfg() -> dict:
    """自己対戦の設定は Actions（az.yml の main 系統）と同じにする（scripts/az_lines.json）。"""
    lines = json.loads((ROOT / "scripts" / "az_lines.json").read_text(encoding="utf-8"))
    return lines["main"].get("cfg", {})


def one_round(a, workers: int) -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        st = fetch_state(tmp)
        print(
            f"世代 {st['gen']} の網から {workers} コアで {a.minutes} 分自己対戦します", flush=True
        )
        out = tmp / "out.npz"
        refresh = (
            f'git -C "{ROOT}" fetch -q origin +refs/heads/az-state:refs/remotes/origin/az-state && '
            f'git -C "{ROOT}" show origin/az-state:az/current.npy > "{tmp / "next.npy"}" && '
            f"\"{sys.executable}\" -c \"import os;os.replace(r'{tmp / 'next.npy'}', r'{tmp / 'current.npy'}')\""
        )
        subprocess.run(
            [
                sys.executable, str(ROOT / "scripts" / "az_train.py"), "selfplay",
                "--net", str(tmp / "current.npy"), "--minutes", str(a.minutes),
                "--workers", str(workers), "--seed", str(int(time.time()) % 1000000),
                "--out", str(out), "--refresh-cmd", refresh,
                "--cfg", json.dumps(main_cfg()),
            ],
            check=True,
        )  # fmt: skip
        info = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        info.update(
            gen=st["gen"],
            id=uuid.uuid4().hex,
            time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        for i in range(5):  # 通信の失敗で、指し終えた回の記録を捨てない
            try:
                push_result(a.name, out, info)
                break
            except (subprocess.CalledProcessError, RuntimeError):
                if i == 4:
                    raise
                time.sleep(30 * 2**i)
        print(f"置きました: az-extra-{a.name}（{info['games']:,} 局）", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--name", required=True, help="この PC の名前（英数字と -）")
    ap.add_argument("--minutes", type=float, default=50)
    ap.add_argument("--spare", type=int, default=1, help="使わずに残すコアの数")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    workers = max(1, (os.cpu_count() or 2) - a.spare)
    n = 0
    while True:
        try:
            one_round(a, workers)
        except (subprocess.CalledProcessError, OSError, RuntimeError, ValueError) as e:
            if a.once:
                raise
            print(f"失敗したので5分後にやり直します: {e}", flush=True)
            time.sleep(300)
        if a.once:
            break
        n += 1
        if n % 10 == 0:
            subprocess.run(["git", "-C", str(ROOT), "gc", "-q", "--prune=now"], check=False)


if __name__ == "__main__":
    main()
