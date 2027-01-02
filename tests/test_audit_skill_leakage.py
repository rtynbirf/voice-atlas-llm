import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_v2_benchmark_passes_leakage_threshold():
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/audit_skill_leakage.py"),
            "--benchmark",
            str(ROOT / "evaluation/skills_benchmark_v2.jsonl"),
            "--threshold",
            "0.25",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(proc.stdout)
    assert report["status"] == "PASS"
    assert report["benchmark_n"] >= 20
    assert report["max_coverage"] < 0.25


def test_v1_benchmark_is_flagged_as_historical_contamination():
    """v1 retained for history; must not pass the independence gate."""
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/audit_skill_leakage.py"),
            "--benchmark",
            str(ROOT / "evaluation/skills_benchmark_v1.jsonl"),
            "--threshold",
            "0.25",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    report = json.loads(proc.stdout)
    assert report["status"] == "FAIL"
    assert len(report["failures"]) >= 1
