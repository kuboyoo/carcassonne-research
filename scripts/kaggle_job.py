"""Kaggle Notebooks の GPU でコマンドを動かす（.github/workflows/kaggle.yml から呼ぶ）。

    python scripts/kaggle_job.py build --command "..." --minutes 240 --ref main --dir build/kaggle
    kaggle kernels push -p build/kaggle          # 実行が始まる（KAGGLE_API_TOKEN が要る）
    python scripts/kaggle_job.py wait --minutes 300

中身は kaggle/runner.py（Kaggle の中で公開リポジトリを取ってきてコマンドを動かす）。
ノートは非公開・インターネットあり・GPU T4×2。Kaggle の枠は週約30時間・1回12時間まで。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER = "satouaaaaa"
SLUG = "carc-runner"
KERNEL = f"{USER}/{SLUG}"
MAX_MINUTES = 330  # Actions の1ジョブ（6時間）の中で取り出しまで終えるため


def build(command: str, minutes: int, ref: str, out_dir: Path, accelerator: str) -> None:
    if not 1 <= minutes <= MAX_MINUTES:
        raise SystemExit(f"minutes は 1〜{MAX_MINUTES}")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", ref):
        raise SystemExit(f"ref の形がおかしい: {ref}")
    job = {"command": command, "minutes": minutes, "ref": ref, "accelerator": accelerator}
    src = (ROOT / "kaggle" / "runner.py").read_text(encoding="utf-8")
    body = json.dumps(job, ensure_ascii=False)
    if '"""' in body:
        raise SystemExit('command に """ は使えない')
    out_dir.mkdir(parents=True, exist_ok=True)
    slot = 'r"""__JOB__"""'
    if src.count(slot) != 1:
        raise SystemExit("kaggle/runner.py に頼みごとの埋め場所が1つだけ無い")
    (out_dir / "runner.py").write_text(src.replace(slot, f'r"""{body}"""'), encoding="utf-8")
    meta = {
        "id": KERNEL,
        "title": SLUG,
        "code_file": "runner.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": bool(accelerator),
        "enable_internet": True,
        # GPU T4×2 は enable_gpu だけで選ぶ。machine_shape / --accelerator で T4 を名指しすると
        # 何時間も Queued のまま始まらない（2026-12-01 k002 で3時間、AutoTuneNet #60 も同じ）。T4 以外を頼むときだけ書く。
        "machine_shape": "" if accelerator == "NvidiaTeslaT4" else accelerator,
        "dataset_sources": [],
        "competition_sources": [],
        "kernel_sources": [],
        "model_sources": [],
    }
    (out_dir / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"built {out_dir} ({accelerator or 'CPU'}, {minutes} 分, ref {ref})")


def parse_status(text: str) -> str:
    """kaggle kernels status の出力を running / complete / failed / unknown にまとめる。"""
    t = text.lower()
    for word, state in (
        ("cancel", "failed"),
        ("error", "failed"),
        ("complete", "complete"),
        ("running", "running"),
        ("queued", "running"),
        ("new_script", "running"),
    ):
        if word in t:
            return state
    return "unknown"


def wait(minutes: int, every: int = 60) -> None:
    deadline = time.time() + minutes * 60
    unknown = 0
    while True:
        p = subprocess.run(
            ["kaggle", "kernels", "status", KERNEL], capture_output=True, text=True, check=False
        )
        text = (p.stdout + p.stderr).strip()
        state = parse_status(text)
        print(f"[{time.strftime('%H:%M:%S')}] {state}: {text}", flush=True)
        if state == "complete":
            return
        if state == "failed":
            raise SystemExit(1)
        unknown = unknown + 1 if state == "unknown" else 0
        if unknown >= 10:
            raise SystemExit("状態が10回続けて読めない")
        if time.time() > deadline:
            raise SystemExit(
                "待ち時間切れ（Kaggle ではまだ動いているかもしれない。harvest で取り出せる）"
            )
        time.sleep(every)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--command", required=True)
    b.add_argument("--minutes", type=int, default=240)
    b.add_argument("--ref", default="main")
    b.add_argument("--dir", default="build/kaggle")
    b.add_argument("--accelerator", default="NvidiaTeslaT4", help="空なら CPU だけ")
    w = sub.add_parser("wait")
    w.add_argument("--minutes", type=int, default=MAX_MINUTES + 15)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.command, a.minutes, a.ref, ROOT / a.dir, a.accelerator)
    else:
        wait(a.minutes)


if __name__ == "__main__":
    sys.exit(main())
