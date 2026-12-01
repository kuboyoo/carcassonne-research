import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import kaggle_job


def test_build_embeds_job_and_metadata(tmp_path):
    kaggle_job.build('echo "hi" > $RESEARCH_OUT/a.txt', 30, "main", tmp_path, "NvidiaTeslaT4")
    src = (tmp_path / "runner.py").read_text(encoding="utf-8")
    assert 'r"""__JOB__"""' not in src
    compile(src, "runner.py", "exec")
    body = src.split('JOB = json.loads(r"""', 1)[1].split('""")', 1)[0]
    assert json.loads(body) == {
        "command": 'echo "hi" > $RESEARCH_OUT/a.txt',
        "minutes": 30,
        "ref": "main",
        "accelerator": "NvidiaTeslaT4",
    }
    meta = json.loads((tmp_path / "kernel-metadata.json").read_text())
    assert meta["id"] == "satouaaaaa/carc-runner"
    assert meta["is_private"] is True  # 非公開のまま（規約・GPL のため）
    assert meta["enable_internet"] is True
    assert meta["enable_gpu"] is True
    assert meta["machine_shape"] == ""  # T4 を名指しすると Queued のまま始まらない


def test_cpu_only_turns_gpu_off(tmp_path):
    kaggle_job.build("true", 10, "main", tmp_path, "")
    assert json.loads((tmp_path / "kernel-metadata.json").read_text())["enable_gpu"] is False


@pytest.mark.parametrize(
    ("minutes", "ref"), [(0, "main"), (331, "main"), (10, "main; rm -rf /"), (10, "a b")]
)
def test_build_rejects_bad_inputs(tmp_path, minutes, ref):
    with pytest.raises(SystemExit):
        kaggle_job.build("true", minutes, ref, tmp_path, "NvidiaTeslaT4")


@pytest.mark.parametrize(
    ("text", "state"),
    [
        ('satouaaaaa/carc-runner has status "KernelWorkerStatus.RUNNING"', "running"),
        ('satouaaaaa/carc-runner has status "queued"', "running"),
        ('satouaaaaa/carc-runner has status "KernelWorkerStatus.COMPLETE"', "complete"),
        ('satouaaaaa/carc-runner has status "KernelWorkerStatus.ERROR"', "failed"),
        ('has status "CANCEL_ACKNOWLEDGED"', "failed"),
        ("503 Service Unavailable", "unknown"),
    ],
)
def test_parse_status(text, state):
    assert kaggle_job.parse_status(text) == state


def test_workflow_pins_cli_and_fails_on_push_error():
    """kaggle の CLI は版を固定して起動を確かめ、push が全部失敗したら止まる（2026-12-01 six が無くて静かに通った）。"""
    wf = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "kaggle.yml").read_text(
        encoding="utf-8"
    )
    assert '"kaggle==' in wf
    assert "kaggle --version" in wf
    assert 'push に3回失敗した"; exit 1' in wf


def test_workflow_does_not_name_the_accelerator_on_push():
    """push で --accelerator を付けると GPU の一括実行が始まらない（2026-12-01 k002 が3時間 Queued）。"""
    wf = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "kaggle.yml").read_text(
        encoding="utf-8"
    )
    push_lines = [line for line in wf.splitlines() if "kaggle kernels push" in line]
    assert push_lines
    assert all("--accelerator" not in line for line in push_lines)
