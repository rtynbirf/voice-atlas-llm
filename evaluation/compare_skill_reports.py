#!/usr/bin/env python3
"""Compare base and fine-tuned skill benchmark reports under identical conditions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    required = ("protocol", "base_model", "base_revision", "system_prompt_sha256",
                "benchmark_ids", "benchmark_total_ids", "evaluation_complete", "benchmark_sha256", "decoding", "aggregate", "results")
    missing = [key for key in required if key not in report]
    if missing:
        raise ValueError(f"{path}: missing report fields: {missing}")
    return report


def compare(base: dict, tuned: dict) -> dict:
    for label, report in (("base", base), ("fine-tuned", tuned)):
        if report["evaluation_complete"] is not True:
            raise ValueError(f"{label} report is incomplete; full benchmark evaluation is required")
        ids = report["benchmark_ids"]
        if len(ids) != report["benchmark_total_ids"] or len(set(ids)) != len(ids):
            raise ValueError(f"{label} report benchmark_ids do not uniquely cover the full benchmark")
        if not isinstance(report["results"], list) or len(report["results"]) != report["benchmark_total_ids"]:
            raise ValueError(f"{label} report results do not cover the full benchmark")
        result_ids = [row.get("id") for row in report["results"]]
        if len(set(result_ids)) != len(result_ids) or set(result_ids) != set(ids):
            raise ValueError(f"{label} report has duplicate or missing per-item result IDs")
        scores = [float(row["rubric_term_coverage"]) for row in report["results"]]
        if any(not 0.0 <= score <= 1.0 for score in scores):
            raise ValueError(f"{label} report contains out-of-range rubric coverage")
        recomputed = sum(scores) / len(scores)
        recorded = float(report["aggregate"]["mean_rubric_term_coverage"])
        if abs(recomputed - recorded) > 1e-9:
            raise ValueError(f"{label} report aggregate does not match per-item results")
    for key in ("protocol", "base_model", "base_revision", "system_prompt_sha256",
                "benchmark_ids", "benchmark_total_ids", "evaluation_complete", "benchmark_sha256", "decoding"):
        if base[key] != tuned[key]:
            raise ValueError(f"reports are not comparable: {key} differs")
    if base.get("adapter") not in (None, ""):
        raise ValueError("first report must be the base-model baseline (adapter is empty)")
    if not tuned.get("adapter"):
        raise ValueError("second report must identify the fine-tuned adapter")

    base_rows = {row["id"]: row for row in base["results"]}
    tuned_rows = {row["id"]: row for row in tuned["results"]}
    expected = set(base["benchmark_ids"])
    if set(base_rows) != expected or set(tuned_rows) != expected:
        raise ValueError("per-item results do not exactly match the frozen benchmark IDs")
    if any(base_rows[item]["domain"] != tuned_rows[item]["domain"] for item in expected):
        raise ValueError("per-item domain labels differ between reports")

    domains = sorted({row["domain"] for row in base["results"]})
    per_domain = {}
    for domain in domains:
        b = [row["rubric_term_coverage"] for row in base["results"] if row["domain"] == domain]
        t = [row["rubric_term_coverage"] for row in tuned["results"] if row["domain"] == domain]
        if len(b) != len(t):
            raise ValueError(f"domain item count differs: {domain}")
        bm, tm = sum(b) / len(b), sum(t) / len(t)
        per_domain[domain] = {
            "n": len(b),
            "base": bm,
            "fine_tuned": tm,
            "delta": tm - bm,
        }

    bmean = base["aggregate"]["mean_rubric_term_coverage"]
    tmean = tuned["aggregate"]["mean_rubric_term_coverage"]
    return {
        "protocol": base["protocol"],
        "base_model": base["base_model"],
        "base_revision": base["base_revision"],
        "benchmark_ids": base["benchmark_ids"],
        "benchmark_total_ids": base["benchmark_total_ids"],
        "evaluation_complete": True,
        "benchmark_sha256": base["benchmark_sha256"],
        "system_prompt_sha256": base["system_prompt_sha256"],
        "decoding": base["decoding"],
        "metric_note": "Delta is lexical rubric-term coverage only; not a semantic or human quality judgement.",
        "base": bmean,
        "fine_tuned": tmean,
        "delta": tmean - bmean,
        "per_domain": per_domain,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-report", required=True)
    ap.add_argument("--tuned-report", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    result = compare(load(Path(args.base_report)), load(Path(args.tuned_report)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"base": result["base"], "fine_tuned": result["fine_tuned"],
                      "delta": result["delta"], "per_domain": result["per_domain"]},
                     ensure_ascii=False, indent=2))
    print(f"[compare] report={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
