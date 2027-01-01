import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_evaluate_skills_requires_revision_flag():
    """A/B comparability is fail-closed without an immutable base revision."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "evaluation/evaluate_skills.py"),
         "--base", "sshleifer/tiny-gpt2",
         "--out", "/tmp/should-not-exist-skills-report.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    err = (proc.stderr or "") + (proc.stdout or "")
    assert "revision" in err.lower()
