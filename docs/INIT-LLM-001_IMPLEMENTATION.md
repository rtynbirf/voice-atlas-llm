# INIT-LLM-001 implementation status

## Implemented in this PR

| Component | State | Evidence |
|---|---|---|
| Multi-domain seed corpus | Present | 30 authored examples across 9 domains and multiple JSONL shards |
| Independent benchmark | Present | 24 held-out tasks across the main and extra benchmark shards |
| Corpus validator | Implemented | `scripts/validate_skill_corpus.py`; checks schema, duplicate prompts, source-license metadata and exact prompt leakage |
| Dataset builder | Implemented | `scripts/build_skills_dataset.py`; writes train/val JSONL and SHA-256 manifest |
| Split isolation | Implemented | Builder keeps each `split_group` entirely in one partition and records overlap (must be empty) |
| True QLoRA path | Implemented, not run | `training/train_lora.py` now supports CUDA 4-bit NF4 + double quantization via bitsandbytes/PEFT; the dedicated config enables it; CPU smoke remains ordinary LoRA |
| Independent model evaluator | Implemented | `evaluation/evaluate_skills.py`; evaluates base or PEFT adapter without RAG, includes all benchmark shards, emits per-domain and per-item results |
| Evaluator tests | Added | `tests/test_skills_eval.py`; lexical metric and per-domain aggregation |
| CI coverage | Updated | `.github/workflows/ci.yml` runs corpus and evaluator tests |

## Reproduction commands

```bash
python scripts/validate_skill_corpus.py
python scripts/build_skills_dataset.py --seed 42
pytest tests/test_validate_skill_corpus.py tests/test_skills_eval.py -v

# Baseline (no adapter)
python evaluation/evaluate_skills.py \
  --base models/_base/Qwen2.5-0.5B-Instruct \
  --out evaluation/skills_base_report.json

# Fine-tuned adapter, after training
python training/train_lora.py --config training/configs/skills-v1-qlora.yaml
python evaluation/evaluate_skills.py \
  --base models/_base/Qwen2.5-0.5B-Instruct \
  --adapter models/skills-qwen2.5-0.5b-v1 \
  --out evaluation/skills_finetuned_report.json
```

## Benchmark independence review

A manual cross-corpus review identified four prompts that too closely mirrored training examples (arithmetic totals, benchmark freezing, correlation/causation, and license checks). Those four held-out prompts were replaced with distinct transfer tasks (Bayesian base rates, seed variance, Simpson's paradox, and structured missingness). This reduces obvious task-level overlap but does not prove semantic independence. The validator still checks exact normalized prompt equality only; semantic independence remains a reviewed risk, not an automated guarantee. Benchmark changes require a fresh frozen benchmark hash before any baseline/adapter comparison.

## Metric interpretation

The evaluator reports lexical rubric-term coverage. It is a transparent, deterministic proxy and **not** a semantic quality score or human judgement. Review the saved generations and per-domain breakdown; do not claim a capability gain from this metric alone. Baseline and adapter runs must use the same base-model revision, benchmark IDs, system prompt and decoding parameters.

## Existing smoke evidence and split change

The repository contains a recorded CPU smoke run using `sshleifer/tiny-gpt2` (64 trainable parameters), 21 train / 9 validation examples, final validation loss 10.8249 and 2.8 seconds. This proves only that the old smoke path executed. It used the previous row-level split; the current builder now keeps `split_group` intact and produces a new 24/6 partition. Re-run the smoke after regenerating the split before treating that log as evidence for the current dataset.

## Not yet demonstrated

- The new multi-domain 4-bit QLoRA run has not been executed; no new adapter weights are claimed. It requires a CUDA runner with bitsandbytes installed.
- Base-vs-adapter benchmark reports have not been produced.
- SINGULYAR API integration has not been implemented or deployed.
- A green workflow run on the latest PR head has not yet been observed. CI configuration exists, but configuration is not execution evidence.

The existing repository contains earlier voice-domain LoRA/QLoRA work. That is distinct from this new multi-domain INIT-LLM-001 run and does not establish that the new skill corpus improved the model.
