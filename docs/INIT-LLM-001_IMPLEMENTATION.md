# INIT-LLM-001 implementation status

## Implemented in this PR

| Component | State | Evidence |
|---|---|---|
| Multi-domain seed corpus | Present | 36 authored examples across 9 domains and four JSONL shards |
| Independent benchmark | Present | 28 historical v1 tasks (quarantined); 32 candidate v2 tasks (blind adjudication pending) |
| Corpus validator | Implemented | `scripts/validate_skill_corpus.py`; checks schema, duplicate prompts, source-license metadata, exact leakage and high lexical overlap |
| Dataset builder | Implemented | `scripts/build_skills_dataset.py`; writes train/val JSONL and SHA-256 manifest |
| Split isolation | Implemented | Every `split_group` remains in one partition; manifest records empty overlap |
| True QLoRA path | Implemented, not run | `training/train_lora.py` supports CUDA 4-bit NF4 + double quantization via bitsandbytes/PEFT; CPU smoke remains ordinary LoRA |
| Base-vs-adapter comparator | Implemented | `evaluation/compare_skill_reports.py`; rejects mismatched base revision, system prompt, decoding, benchmark IDs, content hash or domain labels |
| Independent model evaluator | Implemented | `evaluation/evaluate_skills.py`; RAG-free, includes all benchmark shards and emits per-domain/per-item results |
| GGUF export bridge | Implemented, not run | `scripts/export_adapter_gguf.py` merges PEFT, calls llama.cpp converter/quantizer, splits GGUF and writes sizes/SHA-256 manifest |
| CI coverage | Dedicated gate enabled; general CI disabled | `.github/workflows/init-llm-001.yml` is the active INIT-LLM-001 gate. Repository-wide `.github/workflows/ci.yml` is `disabled_manually`; do not treat it as executed evidence. |

## Reproduction commands

```bash
python scripts/validate_skill_corpus.py
python scripts/build_skills_dataset.py --seed 42
pytest tests/test_validate_skill_corpus.py tests/test_skills_eval.py tests/test_skills_qlora_config.py tests/test_export_adapter_gguf.py tests/test_compare_skill_reports.py -v

# Baseline (no adapter)
python evaluation/evaluate_skills.py \
  --base Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 \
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

## Metric interpretation

The evaluator reports lexical rubric-term coverage. It is deterministic and inspectable, but it is **not** a semantic quality score or human judgement. Review saved generations and per-domain breakdowns. Baseline and adapter runs must use the same base-model revision, benchmark IDs, system prompt and decoding parameters.

## Existing smoke evidence and split change

The repository contains a recorded CPU smoke run using `sshleifer/tiny-gpt2` (64 trainable parameters), 21 train / 9 validation examples, final validation loss 10.8249 and 2.8 seconds. This proves only that the old smoke path executed. It used the previous row-level split; the current builder keeps `split_group` intact and deterministically produces a 29/7 partition. Re-run the smoke after regenerating the split before treating that old log as evidence for the current dataset.

## Benchmark independence v2

The v1 benchmark files are preserved unchanged as historical artifacts and are not accepted as confirmatory evidence. The default validator and evaluator now use `skills_benchmark_v2.jsonl` plus its extra shard. V2 contains 28 tasks. All 28 prompts were rewritten after pairwise review against all 36 training instructions. The lexical gate rejects exact matches and prompt/train instruction pairs with at least three shared tokens and Jaccard >= 0.25; the current v2 set has zero candidates above that threshold.

The provenance record deliberately limits the claim: editorial review plus lexical screening does not prove semantic independence. A separate blind adjudication and response-level leakage review remain necessary before capability claims. Evaluation reports include SHA-256 over both benchmark shards; Base/Adapter comparison rejects different benchmark contents.

## Not yet demonstrated

- The new multi-domain 4-bit QLoRA run and PEFT→GGUF export have not been executed; no new adapter weights are claimed. They require a CUDA runner with bitsandbytes and a llama.cpp toolchain.
- Base-vs-adapter benchmark reports have not been produced.
- SINGULYAR runtime loading of new weights has not been performed. Separate SINGULYAR PR #303 only prepares the existing browser-local wllama adapter to accept a versioned manifest with part integrity checks.
- The repository-wide `CI` workflow is reported `disabled_manually`. The dedicated `INIT-LLM-001` workflow is separate and runs the task-specific gates; check its result against the exact PR head SHA before claiming the current head is green.

The repository already contains earlier voice-domain LoRA/QLoRA work. That is distinct from this new multi-domain INIT-LLM-001 run and does not establish that the new skill corpus improved the model.
