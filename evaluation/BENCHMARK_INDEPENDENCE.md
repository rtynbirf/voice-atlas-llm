# Benchmark independence (INIT-LLM-001)

## Historical v1
`evaluation/skills_benchmark_v1.jsonl` (+ `_extra`) is **frozen historical**.
Lexical audit against the training shards shows multiple items with
max token-coverage ≥ 0.25 vs a single train example (e.g. arithmetic twin of
a seed problem, near-paraphrases of RAG/fine-tune and capability-claim prompts).

**Do not use v1 as sole evidence of capability gain.**

## Active v2
`evaluation/skills_benchmark_v2.jsonl` is the independence-oriented held-out set.
Gate: `scripts/audit_skill_leakage.py --benchmark evaluation/skills_benchmark_v2.jsonl --threshold 0.25`.

The metric is lexical coverage, not semantic uniqueness. Passing the gate is
necessary but not sufficient for claiming new skills after fine-tuning.
