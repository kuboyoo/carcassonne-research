"""手元の PC でも大量の自己対戦の学習（R-029、mass-train.yml）に加わる。

satou「PC つけっぱにしているので、使ってもらっても大丈夫」（2026-11-30）。GitHub Actions の無料枠は同時20ジョブまでなので、
PC のコアを足して数を増やす。Actions の実行場所（self-hosted runner）にはしない（公開リポジトリでは、他人の PR のコードが
PC で動く恐れがあるため。GitHub の公式の注意: https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/about-self-hosted-runners#self-hosted-runner-security ）。

くり返し:
  1. ブランチ mass-state から今の重み（mass/current.npy）と回の番号・work の引数を取る
  2. `mass_train.py work` を --minutes 分回す（PC の全コア − --spare）
  3. 結果をブランチ mass-extra-<名前> に1コミットで置く（force push、履歴は増やさない）
mass-train.yml の merge ジョブが、同じ回か1つ前の回の重みから学んだ結果だけを平均に混ぜる（`mass_train.py extras`）。

  python scripts/mass_local.py --name pc1            # 止めるまで続ける（Ctrl+C）
  python scripts/mass_local.py --name pc1 --once     # 1回だけ
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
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
    git("fetch", "-q", "origin", "+refs/heads/mass-state:refs/remotes/origin/mass-state")
    st = json.loads(git("show", "origin/mass-state:mass/state.json"))
    (tmp / "current.npy").write_bytes(git("show", "origin/mass-state:mass/current.npy"))
    return st


def push_result(name: str, npy: Path, info: dict) -> None:
    """extra/<name>.npy と .json だけのコミットを作り、mass-extra-<name> に force push する（作業ツリーは触らない）。"""
    b1 = git("hash-object", "-w", str(npy)).decode().strip()
    js = json.dumps(info).encode()
    b2 = git("hash-object", "-w", "--stdin", input=js).decode().strip()
    inner = git(
        "mktree", input=f"100644 blob {b1}\t{name}.npy\n100644 blob {b2}\t{name}.json\n".encode()
    )
    tree = (
        git("mktree", input=f"040000 tree {inner.decode().strip()}\textra\n".encode())
        .decode()
        .strip()
    )
    commit = (
        git("commit-tree", tree, "-m", f"手元の学習の結果 {name} 回{info['base_round']}")
        .decode()
        .strip()
    )
    for i in range(4):
        try:
            git("push", "-q", "-f", "origin", f"{commit}:refs/heads/mass-extra-{name}")
            return
        except subprocess.CalledProcessError:
            time.sleep(10 * 2**i)
    raise RuntimeError("push に失敗しました")


def one_round(a, workers: int) -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        st = fetch_state(tmp)
        r = st["round"]
        extra = shlex.split(st.get("args", ""))
        print(
            f"回 {r} の重みから {workers} コアで {a.minutes} 分学びます（引数 {extra}）", flush=True
        )
        out = tmp / "out.npy"
        subprocess.run(
            [
                sys.executable, str(ROOT / "scripts" / "mass_train.py"), "work",
                "--init", str(tmp / "current.npy"), "--minutes", str(a.minutes),
                "--workers", str(workers), "--seed", str(int(time.time()) % 1000000),
                "--out", str(out), *extra,
            ],
            check=True,
        )  # fmt: skip
        info = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        info.update(
            base_round=r,
            args=st.get("args", ""),
            id=uuid.uuid4().hex,
            time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        push_result(a.name, out, info)
        print(f"置きました: mass-extra-{a.name}（{info['games']:,} 局）", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--name", required=True, help="この PC の名前（英数字と -）")
    ap.add_argument(
        "--minutes", type=float, default=50, help="1回の学ぶ分数（Actions の1回は約70分）"
    )
    ap.add_argument("--spare", type=int, default=1, help="使わずに残すコアの数")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    workers = max(1, (os.cpu_count() or 2) - a.spare)
    n = 0
    while True:
        try:
            one_round(a, workers)
        except (subprocess.CalledProcessError, OSError, RuntimeError, ValueError) as e:
            # 通信の失敗などで止まらない（2026-11-30: 取得1回・push 4回の失敗で終了していた）。少し待って次の回へ
            if a.once:
                raise
            print(f"失敗したので5分後にやり直します: {e}", flush=True)
            time.sleep(300)
        if a.once:
            break
        n += 1
        if n % 10 == 0:
            # 結果のたびに .git に1〜2MB の使わないオブジェクトが残るので片付ける（E: の空きが少ない）
            subprocess.run(["git", "-C", str(ROOT), "gc", "-q", "--prune=now"], check=False)


if __name__ == "__main__":
    main()
