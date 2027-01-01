import importlib.util

from evaluation.evaluate_skills import benchmark_sha256 as MODULE_HASH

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
        "benchmark_sha256": "b" * 64,
        "decoding": {"do_sample": False, "max_new_tokens": 256},
        "adapter": adapter,
        "aggregate": {"mean_rubric_term_coverage": sum(scores) / len(scores)},
        "results": results,
    }


def test_comparison_computes_aggregate_and_domain_deltas():
    result = MODULE.compare(report(None, [0.2, 0.4]), report("adapter-v1", [0.6, 0.5]))
    assert result["benchmark_sha256"] == "b" * 64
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



def test_benchmark_sha256_covers_extra_shard_and_content(tmp_path):
    primary = tmp_path / "skills_benchmark_v1.jsonl"
    extra = tmp_path / "skills_benchmark_v1_extra.jsonl"
    primary.write_text('{"id":"a"}\\n', encoding="utf-8")
    first = MODULE_HASH(primary)
    extra.write_text('{"id":"b"}\\n', encoding="utf-8")
    second = MODULE_HASH(primary)
    assert first != second
    extra.write_text('{"id":"c"}\\n', encoding="utf-8")
    third = MODULE_HASH(primary)
    assert second != third
