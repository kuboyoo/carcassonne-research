"""Kaggle Notebooks（GPU T4×2）の中で動く実行役。scripts/kaggle_job.py が __JOB__ を埋めて push する。

GitHub の公開リポジトリを取ってきて、頼まれたコマンドを $RESEARCH_OUT=/kaggle/working/out に書く形で動かす。
/kaggle/working に残したもの（out/・log.txt・status.txt）が Kaggle の出力になり、
GitHub Actions（.github/workflows/kaggle.yml）がそれを取り出してブランチ research-results に置く。
コマンドが失敗してもこのスクリプトは止まらず、終了コードを status.txt に書く（取り出しを確実にするため）。
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

JOB = json.loads(r"""__JOB__""")
REPO = "https://github.com/satou-aaaaa/carcassonne-research.git"
NODE = "v20.18.1"
WORK = Path("/kaggle/working")
OUT = WORK / "out"
SRC = Path("/kaggle/tmp/repo") if Path("/kaggle/tmp").exists() else Path("/tmp/repo")


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(WORK / "log.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(
    cmd: str, env: dict | None = None, timeout: float | None = None, cwd: Path | None = None
) -> int:
    log(f"$ {cmd}")
    with open(WORK / "log.txt", "a", encoding="utf-8") as f:
        try:
            p = subprocess.run(
                ["bash", "-c", cmd],
                check=False,
                cwd=cwd,
                env=env,
                timeout=timeout,
                stdout=f,
                stderr=subprocess.STDOUT,
            )
            return p.returncode
        except subprocess.TimeoutExpired:
            log(f"時間切れ（{timeout:.0f} 秒）で止めた")
            return 124


def ensure_node(env: dict) -> None:
    if shutil.which("node", path=env["PATH"]):
        run("node --version", env)
        return
    d = Path("/tmp/node")
    run(
        f"mkdir -p {d} && curl -fsSL https://nodejs.org/dist/{NODE}/node-{NODE}-linux-x64.tar.xz"
        f" | tar -xJ -C {d} --strip-components=1",
        env,
    )
    env["PATH"] = f"{d}/bin:" + env["PATH"]
    run("node --version", env)


def main() -> None:
    start = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    log(f"job: {json.dumps(JOB, ensure_ascii=False)}")
    env = dict(os.environ)
    run(
        "nvidia-smi --query-gpu=name,memory.total --format=csv; nproc; free -g | head -2; df -h /kaggle/working | tail -1",
        env,
    )
    code = run(f"git clone --depth 1 --branch {JOB['ref']} {REPO} {SRC}", env)
    if code == 0:
        run("git log -1 --format='commit: %H %s'", env, cwd=SRC)
        ensure_node(env)
        env["RESEARCH_OUT"] = str(OUT)
        env["PYTHONPATH"] = str(SRC / "src")
        env["KAGGLE_RUN"] = "1"
        budget = max(60.0, JOB["minutes"] * 60 - (time.time() - start))
        code = run(JOB["command"], env, timeout=budget, cwd=SRC)
    (WORK / "status.txt").write_text(
        f"exit_code: {code}\nwhere: kaggle {JOB.get('accelerator', '')}\nref: {JOB['ref']}\n"
        f"minutes_used: {(time.time() - start) / 60:.1f}\ncommand: {JOB['command']}\n",
        encoding="utf-8",
    )
    log(f"終わり exit_code={code}")
    shutil.rmtree(SRC, ignore_errors=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
