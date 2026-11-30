"""手元の PC の記録の置き方（scripts/az_local.py）。"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_push_keeps_recent_rounds(tmp_path, monkeypatch):
    """毎回上書きすると学習役が取りに来る前の回が消えるので、直近 KEEP 回ぶんを残す（2026-11-30）。"""
    spec = importlib.util.spec_from_file_location("az_local", ROOT / "scripts" / "az_local.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    subprocess.run(["git", "-C", str(work), "remote", "add", "origin", str(origin)], check=True)
    monkeypatch.setattr(m, "ROOT", work)
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.com")
    t = [0]

    def fake_strftime(fmt, _=None):
        t[0] += 1
        return f"2026113000{t[0]:04d}"

    monkeypatch.setattr(m.time, "strftime", fake_strftime)
    for i in range(6):
        npz = tmp_path / f"r{i}.npz"
        npz.write_bytes(bytes([i]) * 10)
        m.push_result("pc1", npz, {"gen": 1, "id": str(i)})
    names = subprocess.run(
        ["git", "-C", str(origin), "ls-tree", "--name-only", "az-extra-pc1:extra"],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert len(names) == 2 * m.KEEP
    assert names[-1] == "pc1-2026113000" + f"{6:04d}" + ".npz"
