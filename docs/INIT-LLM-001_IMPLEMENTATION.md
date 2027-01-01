# INIT-LLM-001 implementation status

## Implemented in this PR

| Component | State | Evidence |
|---|---|---|
| Multi-domain seed corpus | Present | 36 authored examples across 9 domains and multiple JSONL shards |
| Held-out benchmark | Present, independence qualified | 28 tasks; content-hashed; exact and lexical near-duplicate gates; semantic equivalence still requires review |
| Corpus validator | Implemented | `scripts/validate_skill_corpus.py`; checks schema, duplicate prompts, source-license metadata, exact leakage and high lexical overlap |
| Dataset builder | Implemented | `scripts/build_skills_dataset.py`; writes train/val JSONL and SHA-256 manifest |
| Split isolation | Implemented | Every `split_group` remains in one partition; manifest records empty overlap |
| True QLoRA path | Implemented, not run | `training/train_lora.py` supports CUDA 4-bit NF4 + double quantization via bitsandbytes/PEFT; CPU smoke remains ordinary LoRA |
| Base-vs-adapter comparator | Implemented | `evaluation/compare_skill_reports.py`; rejects mismatched base revision, system prompt, decoding, benchmark IDs, benchmark content hash or domain labels |
| Independent model evaluator | Implemented | `evaluation/evaluate_skills.py`; RAG-free, includes all benchmark shards and emits per-domain/per-item results and a SHA-256 of all benchmark shards |
| GGUF export bridge | Implemented, not run | `scripts/export_adapter_gguf.py` merges PEFT, calls llama.cpp converter/quantizer, splits GGUF and writes sizes/SHA-256 manifest |
| CI coverage | Dedicated validation active; general CI disabled | `.github/workflows/init-llm-validation.yml` runs corpus, split-builder and regression gates; `.github/workflows/ci.yml` remains `disabled_manually` |

## Reproduction commands

```bash
python scripts/validate_skill_corpus.py
python scripts/build_skills_dataset.py --seed 42
pytest tests/test_validate_skill_corpus.py tests/test_skills_eval.py tests/test_skills_qlora_config.py tests/test_export_adapter_gguf.py tests/test_compare_skill_reports.py tests/test_dataset.py -v

# Baseline (no adapter)
python evaluation/evaluate_skills.py \
  --base Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --revision 7ae557604adf67be50417f59c2c2f167def9a775 \
  --out evaluation/skills_base_report.json

# Fine-tune (CUDA + bitsandbytes required)
python training/train_lora.py --config training/configs/skills-v1-qlora.yaml

# Fine-tuned evaluation; same base and benchmark as baseline
python evaluation/evaluate_skills.py \
  --base Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --revision 7ae557604adf67be50417f59c2c2f167def9a775 \
  --adapter models/skills-qwen2.5-0.5b-v1 \
  --out evaluation/skills_finetuned_report.json

# Strict A/B comparison (fails closed if the experimental conditions differ)
python evaluation/compare_skill_reports.py \
  --base-report evaluation/skills_base_report.json \
  --tuned-report evaluation/skills_finetuned_report.json \
  --out evaluation/skills_ab_comparison.json

# Export only after reviewing the held-out comparison; requires llama.cpp
python scripts/export_adapter_gguf.py \
  --base-model Qwen/Qwen2.5-0.5B-Instruct --base-model-revision 7ae557604adf67be50417f59c2c2f167def9a775 \
  --base-model-revision 7ae557604adf67be50417f59c2c2f167def9a775 \
  --adapter models/skills-qwen2.5-0.5b-v1 \
  --llama-cpp-dir /path/to/llama.cpp \
  --quantize-bin /path/to/llama-quantize \
  --out-dir dist/singulyar-skills-v1 \
  --base-url https://[verified-cors-host]/[release-path]/
```

The export command creates local GGUF parts and `manifest.json`; it does not upload release assets. The `base-url` must be checked from a real browser origin for CORS before SINGULYAR is switched to the new model.

## Updated corpus and benchmark independence audit

The current PR #37 snapshot contains **36 seed examples across 19 split groups** and **28 held-out benchmark tasks** (including the extra benchmark shard). A cross-corpus lexical Jaccard review found one additional near-duplicate that the earlier four-item review had missed: SB1-007 repeated the training task about distinguishing RAG from fine-tuning. SB1-007 has now been replaced with an ablation-design task. The validator now rejects train/benchmark prompt pairs with at least three shared tokens and Jaccard similarity >= 0.25. This is a lexical near-duplicate gate, not a semantic-equivalence detector; human review remains necessary.

The checked-in tiny-gpt2 smoke evidence is historical: it records a 30-example corpus snapshot (24 train / 6 validation) and a 12-item benchmark subset. It does **not** attest to the current 36-example / 28-task snapshot. The tiny-gpt2 Base-vs-adapter report has zero coverage on both sides and is pipeline evidence only, not a capability result.

## Metric interpretation

The evaluator reports lexical rubric-term coverage. It is deterministic and inspectable, but it is **not** a semantic quality score or human judgement. Review saved generations and per-domain breakdowns. Baseline and adapter runs must use the same base-model revision, benchmark IDs, system prompt and decoding parameters.

## Historical smoke evidence and current snapshot

The checked-in tiny-gpt2 smoke evidence records a historical 30-example corpus snapshot (24 train / 6 validation) and a 12-item benchmark subset. A separate older log records 21/9 under a previous row-level split. Neither artifact proves training on the current 36-example corpus or evaluation on all 28 current held-out tasks. The current group-safe builder must be run again, and its generated manifest and data hashes must be attached to any new training report. The tiny-gpt2 Base-vs-adapter artifact has zero lexical coverage on both sides; it is pipeline-only evidence, not a capability result.

## Not yet demonstrated

- The new multi-domain 4-bit QLoRA run and PEFT→GGUF export have not been executed; no new adapter weights are claimed. They require a CUDA runner with bitsandbytes and a llama.cpp toolchain.
- Base-vs-adapter benchmark reports have not been produced.
- SINGULYAR runtime loading of new weights has not been performed. Separate SINGULYAR PR #303 only prepares the existing browser-local wllama adapter to accept a versioned manifest with part integrity checks.
- No green workflow run on the latest PR head has been observed. GitHub reports the repository's `CI` workflow as `disabled_manually`; the code is present but its tests have not executed.

The repository already contains earlier voice-domain LoRA/QLoRA work. That is distinct from this new multi-domain INIT-LLM-001 run and does not establish that the new skill corpus improved the model.
