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
    rows = MODULE.load_benchmark(ROOT / "evaluation/skills_benchmark_v1.jsonl")
    assert len(rows) >= 24
    assert len({row["id"] for row in rows}) == len(rows)
    assert all(row["split"] == "held_out" for row in rows)
