import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_validate_skill_corpus_passes_on_seed():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/validate_skill_corpus.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    payload = json.loads(proc.stdout)
    assert payload["status"] == "PASS"
    assert payload["train_examples"] == 36
    assert payload["benchmark_examples"] == 32
    assert len(payload["domains"]) >= 9


def test_build_skills_dataset_writes_split_and_hash():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/build_skills_dataset.py"), "--seed", "42"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    stats = json.loads((ROOT / "data/skills_v1/dataset_stats.json").read_text(encoding="utf-8"))
    assert stats["train_examples"] + stats["val_examples"] >= 36
    assert stats["train_examples"] > 0 and stats["val_examples"] > 0
    assert stats["split_group_overlap"] == []
    assert len(stats["source_sha256"]) == 64
    assert any("seed_extra_c.jsonl" in str(s) for s in stats.get("shards", []))
    assert (ROOT / "data/skills_v1/train.jsonl").exists()



def test_validator_rejects_high_lexical_train_benchmark_overlap(tmp_path):
    train = tmp_path / "train.jsonl"
    benchmark = tmp_path / "benchmark.jsonl"
    train.write_text(json.dumps({
        "instruction": "Describe the difference between RAG and fine-tuning.",
        "output": "RAG retrieves external context while fine-tuning changes model parameters.",
        "meta": {"domain": "machine-learning", "skill": "comparison", "source": "synthetic", "split_group": "ml-1"}
    }) + chr(10), encoding="utf-8")
    benchmark.write_text(json.dumps({
        "id": "B-1", "domain": "machine-learning",
        "prompt": "Explain the difference between RAG and fine-tuning.",
        "rubric": "Compare the approaches.", "split": "held_out"
    }) + chr(10), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/validate_skill_corpus.py"),
         "--train", str(train), "--benchmark", str(benchmark)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert proc.returncode == 1
    assert "high lexical overlap" in proc.stderr
