# INIT-LLM-001 implementation status

## Evidence-backed progress

| Item | Status | Evidence |
|------|--------|----------|
| Train corpus `data/skills_v1/seed.jsonl` | Expanded | 30 examples, 9 domains |
| Held-out benchmark | Expanded | 24 tasks, `split=held_out` |
| Validator `scripts/validate_skill_corpus.py` | **Executed** | `status: PASS` locally + pytest |
| Dataset bridge | Added | `scripts/build_skills_dataset.py` → train/val + sha256 |
| CI gate | Added | `.github/workflows/ci.yml` skill corpus step |
| Unit tests | Added | `tests/test_validate_skill_corpus.py` (2 passed) |
| Smoke train config | Added | `training/configs/skills-v1-smoke.yaml` (wiring only) |
| QLoRA run / new weights | **Not done** | No GPU in this environment |
| Base vs fine-tuned benchmark | **Not done** | Requires trained adapters |
| SINGULYAR API integration | **Not done** | Blocked on evaluated weights |

## What this is not

- Not a claim that the base model gained skills.
- Not a completed QLoRA training run.
- Not an API deployment.

## Next evidence gates (in order)

1. Run `training/train_lora.py` with `skills-v1-smoke.yaml` on a machine with the stack installed (CPU smoke) or a real QLoRA config on GPU.
2. Save adapters + data hash from `data/skills_v1/dataset_stats.json`.
3. Score `evaluation/skills_benchmark_v1.jsonl` on base and adapter; publish a comparison table.
4. Only then wire the winning artifact into SINGULYAR API.

## Honest progress estimate

Preparatory data/validation/CI path advanced; training→weights→benchmark→API chain still open. Overall project remains a **minority fraction** of full INIT-LLM-001 until weights and held-out gains exist.
