import importlib.util

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "compare_skill_reports", ROOT / "evaluation/compare_skill_reports.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def report(adapter, scores):
    results = [
        {"id": "r1", "domain": "reasoning", "rubric_term_coverage": scores[0]},
        {"id": "s1", "domain": "software-engineering", "rubric_term_coverage": scores[1]},
    ]
    return {
        "protocol": "skills-benchmark-v1-rag-free-greedy",
        "base_model": "Qwen/Qwen2.5-0.5B-Instruct",
        "base_revision": "rev-a",
        "system_prompt_sha256": "a" * 64,
        "benchmark_ids": ["r1", "s1"],
        "benchmark_total_ids": 2,
        "evaluation_complete": True,
        "benchmark_sha256": "b" * 64,
        "decoding": {"do_sample": False, "max_new_tokens": 256},
        "adapter": adapter,
        "aggregate": {"mean_rubric_term_coverage": sum(scores) / len(scores)},
        "results": results,
    }


def test_comparison_computes_aggregate_and_domain_deltas():
    result = MODULE.compare(report(None, [0.2, 0.4]), report("adapter-v1", [0.6, 0.5]))
    assert round(result["delta"], 6) == 0.25
    assert round(result["per_domain"]["reasoning"]["delta"], 6) == 0.4
    assert round(result["per_domain"]["software-engineering"]["delta"], 6) == 0.1


def test_comparison_rejects_mismatched_base_revision():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["base_revision"] = "rev-b"
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "base_revision" in str(exc)
    else:
        raise AssertionError("different base revisions must not be compared")


def test_comparison_rejects_missing_or_extra_benchmark_ids():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["benchmark_ids"] = ["r1"]
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "benchmark_ids" in str(exc)
    else:
        raise AssertionError("different benchmark IDs must not be compared")



def test_comparison_rejects_same_ids_with_different_benchmark_content():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["benchmark_sha256"] = "c" * 64
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "benchmark_sha256" in str(exc)
    else:
        raise AssertionError("different benchmark content must not be compared")

def test_comparison_rejects_partial_evaluation_even_when_conditions_match():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    base["evaluation_complete"] = False
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "incomplete" in str(exc)
    else:
        raise AssertionError("partial benchmark evaluation must not be accepted")


def test_comparison_rejects_report_with_missing_benchmark_rows():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["benchmark_total_ids"] = 3
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "full benchmark" in str(exc)
    else:
        raise AssertionError("missing benchmark rows must not be accepted")



def test_compare_rejects_duplicate_ids_disguised_as_full_coverage():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    base["benchmark_ids"] = ["r1", "r1"]
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "uniquely cover" in str(exc)
    else:
        raise AssertionError("duplicate IDs must not count as complete coverage")


def test_compare_rejects_aggregate_inconsistent_with_item_scores():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["aggregate"]["mean_rubric_term_coverage"] = 0.99
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "aggregate does not match" in str(exc)
    else:
        raise AssertionError("tampered aggregate must not be accepted")


def test_compare_rejects_duplicate_per_item_results():
    base = report(None, [0.2, 0.4])
    tuned = report("adapter-v1", [0.6, 0.5])
    tuned["results"][1]["id"] = tuned["results"][0]["id"]
    try:
        MODULE.compare(base, tuned)
    except ValueError as exc:
        assert "duplicate or missing" in str(exc)
    else:
        raise AssertionError("duplicate result IDs must not be accepted")

