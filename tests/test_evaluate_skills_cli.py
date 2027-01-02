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


def test_evaluator_uses_training_prompt_format():
    """A/B inference must use the exact prompt builder used by SFT training."""
    import importlib.util
    import inspect

    path = ROOT / "evaluation/evaluate_skills.py"
    spec = importlib.util.spec_from_file_location("evaluate_skills_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    source = inspect.getsource(module.generate)
    assert "prompt = build_prompt(system, row[\"prompt\"])" in source
    assert "apply_chat_template" not in source
