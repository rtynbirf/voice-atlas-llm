# Benchmark independence (INIT-LLM-001)

## Historical v1
`skills_benchmark_v1.jsonl` and its extra shard are preserved unchanged as historical artifacts. The v1 audit identified conceptually overlapping tasks. Do not use v1 as confirmatory evidence of capability gain.

## Candidate v2
`skills_benchmark_v2.jsonl` plus `skills_benchmark_v2_extra.jsonl` contains 32 held-out tasks. Thirteen tasks identified by the earlier conceptual crosswalk were rewritten. Pairwise lexical screening against all 36 training instructions currently returns zero pairs with at least three shared tokens and Jaccard similarity >= 0.25. The exact-HEAD CI leakage audit compares prompt+rubric against combined train instruction+output: 32/32 tasks, zero threshold failures at 0.25, maximum token coverage 0.1875; report stored in `evaluation/reports/benchmark_v2_lexical_leakage_40f95df.json`.

The active validator enforces exact-match and high lexical-overlap checks. Evaluation reports include a SHA-256 over both benchmark shards; Base/Adapter comparison rejects a mismatch.

**Evidence boundary:** lexical screening and editorial review do not prove semantic independence. V2 remains a candidate benchmark pending blind adjudication and response-level leakage review. No capability-gain claim is authorized by the validator passing alone.
