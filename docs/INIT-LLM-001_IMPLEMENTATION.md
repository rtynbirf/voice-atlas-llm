# INIT-LLM-001 implementation status

## Evidence-backed progress

| Item | Status | Evidence |
|------|--------|----------|
| Train corpus | 30 examples / 9 domains | `seed.jsonl` + `seed_extra_a/b.jsonl` |
| Held-out benchmark | 24 tasks | `skills_benchmark_v1.jsonl` + `_extra` |
| Validator executed | **PASS** | local + pytest |
| Dataset bridge | **21 train / 9 val** | `build_skills_dataset.py` merges all shards; sha256 of shards |
| CI gate | Added | `.github/workflows/ci.yml` |
| CPU smoke LoRA | **Ran** | `sshleifer/tiny-gpt2`, 1 epoch, adapter saved, `training/logs/skills_v1_smoke_evidence.json` |
| QLoRA on production base | **Not done** | needs GPU + real base (e.g. Qwen) |
| skills_benchmark base vs FT | **Not done** | tiny-gpt2 is not a capability baseline |
| SINGULYAR API | **Not done** | blocked on evaluated weights |

## Smoke training (what it proves)

Command:

```bash
python scripts/validate_skill_corpus.py
python scripts/build_skills_dataset.py
python training/train_lora.py --config training/configs/skills-v1-smoke.yaml
```

Result: pipeline completes on CPU; LoRA adapter written under `models/skills-v1-smoke` (64 trainable params on tiny-gpt2). This is **not** evidence of skill improvement on `skills_benchmark_v1`.

## Next evidence gates

1. QLoRA (or LoRA) on the intended base model with GPU.
2. Score held-out benchmark on base and adapter; publish per-domain table.
3. Only then select artifact for SINGULYAR API.

## Honest progress

Data + validation + CI + **executed smoke training path** advanced. Capability and API integration remain open.
