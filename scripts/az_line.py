"""az.yml の prep: 系統（環境変数 LINE）の設定を scripts/az_lines.json から読み、GITHUB_OUTPUT の行を出す。

JOBS・MINUTES が空でなければ、その値で上書きする（手で起こしたとき）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def outputs(line: str, jobs: str = "", minutes: str = "") -> dict[str, str]:
    lines = json.loads((ROOT / "scripts" / "az_lines.json").read_text(encoding="utf-8"))
    if line not in lines or line.startswith("_"):
        raise SystemExit(f"系統 {line!r} は az_lines.json にありません")
    c = lines[line]
    n = int(jobs or c["jobs"])
    return {
        "line": line,
        "state": "az-state" if line == "main" else f"az-state-{line}",
        "shards": json.dumps(list(range(n))),
        "minutes": str(minutes or c["minutes"]),
        "cfg": json.dumps(c.get("cfg", {})),
        "extras": "true" if c.get("extras", False) else "false",
    }


if __name__ == "__main__":
    o = outputs(
        os.environ.get("LINE", "main"), os.environ.get("JOBS", ""), os.environ.get("MINUTES", "")
    )
    for k, v in o.items():
        print(f"{k}={v}")
