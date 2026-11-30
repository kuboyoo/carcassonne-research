"""手元の PC の記録の置き方（scripts/az_local.py）。"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_push_keeps_recent_rounds(tmp_path, monkeypatch):
    """毎回上書きすると学習役が取りに来る前の回が消えるので、まだ使っていない回を直近 KEEP 回ぶん残す（2026-11-30・12-01）。"""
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
    for i in range(m.KEEP + 2):
        npz = tmp_path / f"r{i}.npz"
        npz.write_bytes(bytes([i]) * 10)
        m.push_result("pc1", [(npz, {"gen": 1, "id": str(i)})])
    names = subprocess.run(
        ["git", "-C", str(origin), "ls-tree", "--name-only", "az-extra-pc1:extra"],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert len(names) == 2 * m.KEEP
    assert names[-1] == "pc1-2026113000" + f"{m.KEEP + 2:04d}" + ".npz"
    # 大きな記録を分けた回（-p0, -p1）は1回として数え、まとめて残す・まとめて消す
    for i in range(m.KEEP):
        parts = []
        for j in range(2):
            f = tmp_path / f"s{i}{j}.npz"
            f.write_bytes(bytes([i, j]) * 10)
            parts.append((f, {"gen": 1, "id": f"{i}{j}"}))
        m.push_result("pc1", parts)
    names = subprocess.run(
        ["git", "-C", str(origin), "ls-tree", "--name-only", "az-extra-pc1:extra"],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert len(names) == 4 * m.KEEP
    assert all("-p" in n for n in names)
    assert m._round_of("pc1-20261130000007-p1") == "pc1-20261130000007"
    assert m._round_of("pc1-20261130000007") == "pc1-20261130000007"
    # 学習役が使い終えた回（az-state の used にある id）は消し、まだ使っていない回は残す
    monkeypatch.setattr(
        m, "_used_ids", lambda: {f"{i}{j}" for i in range(m.KEEP - 1) for j in range(2)}
    )
    f = tmp_path / "last.npz"
    f.write_bytes(b"z" * 10)
    m.push_result("pc1", [(f, {"gen": 1, "id": "last"})])
    names = subprocess.run(
        ["git", "-C", str(origin), "ls-tree", "--name-only", "az-extra-pc1:extra"],
        check=True, capture_output=True, text=True,
    ).stdout.split()  # fmt: skip
    assert len(names) == 4 + 2  # まだ使っていない最後の分けた回（2部品）と、今回
