import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "evaluate_skills", ROOT / "evaluation/evaluate_skills.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_rubric_term_coverage_is_bounded_and_sensitive():
    rubric = "Необходимо проверить тесты совместимости и откат API."
    assert MODULE.rubric_coverage("Нужно проверить тесты совместимости и откат API.", rubric) == 1.0
    score = MODULE.rubric_coverage("API нужно обновить.", rubric)
    assert 0.0 <= score < 1.0


def test_summary_reports_each_domain():
    rows = [
        {"domain": "reasoning", "rubric_term_coverage": 0.5},
        {"domain": "reasoning", "rubric_term_coverage": 1.0},
        {"domain": "tool-use", "rubric_term_coverage": 0.25},
    ]
    report = MODULE.summarize(rows)
    assert report["n"] == 3
    assert report["by_domain"]["reasoning"]["n"] == 2
    assert report["by_domain"]["reasoning"]["mean_rubric_term_coverage"] == 0.75
    assert report["by_domain"]["tool-use"]["mean_rubric_term_coverage"] == 0.25


def test_official_benchmark_is_held_out_and_unique():
    # Active measurement set is v2 (independence-gated).
    rows = MODULE.load_benchmark(ROOT / "evaluation/skills_benchmark_v2.jsonl")
    assert len(rows) >= 20
    assert len({row["id"] for row in rows}) == len(rows)
    assert all(row["split"] == "held_out" for row in rows)
    assert all(str(row["id"]).startswith("SB2-") for row in rows)


def test_historical_v1_benchmark_still_loads_but_is_not_default():
    rows = MODULE.load_benchmark(ROOT / "evaluation/skills_benchmark_v1.jsonl")
    assert len(rows) >= 20
    assert all(row["split"] == "held_out" for row in rows)
    src = (ROOT / "evaluation/evaluate_skills.py").read_text(encoding="utf-8")
    assert 'default="evaluation/skills_benchmark_v2.jsonl"' in src


def test_system_prompt_resolution_uses_same_saved_adapter_prompt(tmp_path):
    from types import SimpleNamespace

    (tmp_path / "system_prompt.txt").write_text("same system prompt", encoding="utf-8")
    args = SimpleNamespace(system=None, adapter=str(tmp_path))
    assert MODULE.resolve_system(args) == "same system prompt"
    args.system = "explicit override"
    assert MODULE.resolve_system(args) == "explicit override"



def test_benchmark_sha256_covers_extra_shard_and_content(tmp_path):
    primary = tmp_path / "benchmark.jsonl"
    extra = tmp_path / "benchmark_extra.jsonl"
    primary.write_text(json.dumps({"id": "a"}) + chr(10), encoding="utf-8")
    first = MODULE.benchmark_sha256(primary)
    extra.write_text(json.dumps({"id": "b"}) + chr(10), encoding="utf-8")
    second = MODULE.benchmark_sha256(primary)
    assert first != second
    extra.write_text(json.dumps({"id": "c"}) + chr(10), encoding="utf-8")
    third = MODULE.benchmark_sha256(primary)
    assert second != third
