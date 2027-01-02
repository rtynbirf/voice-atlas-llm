#!/usr/bin/env python3
"""Fail-closed lexical leakage audit: train vs held-out benchmark.

Reports max token-coverage of each benchmark item against any single training
example. This is a lower bound on independence — not a semantic proof — but
rejects near-paraphrase contamination that exact-string checks miss.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN_RE = re.compile(r"[a-zа-яё0-9]{3,}", re.IGNORECASE)
STOP = {
    "это", "как", "что", "для", "или", "при", "если", "так", "его", "её", "они", "она", "оно",
    "надо", "нужно", "можно", "нельзя", "должен", "должна", "должны", "the", "and", "for",
    "with", "from", "that", "this", "are", "not", "can", "should", "will", "have", "has",
}


def tokens(text: str) -> set[str]:
    return {t.lower() for t in TOKEN_RE.findall(text) if t.lower() not in STOP}


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_train(seed: Path) -> list[dict]:
    rows = read_jsonl(seed)
    if seed.name == "seed.jsonl":
        for name in (
            "seed_extra.jsonl",
            "seed_extra_a.jsonl",
            "seed_extra_b.jsonl",
            "seed_extra_c.jsonl",
        ):
            extra = seed.with_name(name)
            if extra.exists():
                rows.extend(read_jsonl(extra))
    return rows


def load_bench(path: Path) -> list[dict]:
    rows = read_jsonl(path)
    extra = path.with_name(path.stem + "_extra" + path.suffix)
    if extra.exists():
        rows.extend(read_jsonl(extra))
    return rows


def max_coverage(bench_toks: set[str], train_tok_sets: list[set[str]]) -> float:
    if not bench_toks:
        return 0.0
    best = 0.0
    for tt in train_tok_sets:
        best = max(best, len(bench_toks & tt) / len(bench_toks))
    return best


def audit(train_rows: list[dict], bench_rows: list[dict], threshold: float) -> dict:
    train_sets = [
        tokens(str(r.get("instruction", "")) + " " + str(r.get("output", "")))
        for r in train_rows
    ]
    findings = []
    for row in bench_rows:
        text = str(row.get("prompt", "")) + " " + str(row.get("rubric", ""))
        cov = max_coverage(tokens(text), train_sets)
        findings.append(
            {
                "id": row.get("id"),
                "domain": row.get("domain"),
                "max_token_coverage": round(cov, 4),
                "fails_threshold": cov >= threshold,
            }
        )
    findings.sort(key=lambda x: x["max_token_coverage"], reverse=True)
    failures = [f for f in findings if f["fails_threshold"]]
    return {
        "protocol": "skill-leakage-token-coverage-v1",
        "threshold": threshold,
        "train_n": len(train_rows),
        "benchmark_n": len(bench_rows),
        "failures": failures,
        "max_coverage": findings[0]["max_token_coverage"] if findings else 0.0,
        "findings": findings,
        "status": "FAIL" if failures else "PASS",
        "metric_note": "Lexical coverage vs one train row; not semantic independence.",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--train", default=str(ROOT / "data/skills_v1/seed.jsonl"))
    ap.add_argument(
        "--benchmark",
        default=str(ROOT / "evaluation/skills_benchmark_v2.jsonl"),
        help="Prefer v2 independent benchmark; v1 kept as historical.",
    )
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    report = audit(load_train(Path(args.train)), load_bench(Path(args.benchmark)), args.threshold)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
