#!/usr/bin/env bash
# Fail-closed entrypoint for the real INIT-LLM-001 CUDA QLoRA run.
# This script never falls back to CPU or to ordinary LoRA.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python}"
CONFIG="${CONFIG:-training/configs/skills-v1-qlora.yaml}"
export CONFIG

echo "[init-llm-001] validate source corpus and candidate benchmark"
"$PYTHON" scripts/validate_skill_corpus.py
"$PYTHON" scripts/build_skills_dataset.py
"$PYTHON" - <<'PY'
import json
from pathlib import Path
p = Path("data/skills_v1/dataset_stats.json")
m = json.loads(p.read_text(encoding="utf-8"))
assert m["train_examples"] > 0 and m["val_examples"] > 0, m
assert not m["split_group_overlap"], m
assert len(m["shards"]) == 4, m
print("[dataset] " + json.dumps({
    "train": m["train_examples"],
    "validation": m["val_examples"],
    "domains": m["domains"],
    "split_group_overlap": m["split_group_overlap"],
    "source_sha256": m["source_sha256"],
}, ensure_ascii=False))
PY

echo "[init-llm-001] fail-closed CUDA / QLoRA preflight"
"$PYTHON" - <<'PY'
import importlib.metadata as md
import os
import torch
import yaml
from pathlib import Path

cfg_path = Path(os.environ["CONFIG"])
if not cfg_path.is_file():
    raise SystemExit(f"training config not found: {cfg_path}")
cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
assert cfg.get("qlora", {}).get("enabled") is True, "QLoRA must be enabled"
assert cfg.get("qlora", {}).get("quant_type") == "nf4", "NF4 required"
assert torch.cuda.is_available(), "CUDA unavailable: refusing CPU fallback"
assert md.version("bitsandbytes"), "bitsandbytes is not installed"
assert md.version("peft"), "PEFT is not installed"
assert md.version("transformers"), "Transformers is not installed"
device = torch.cuda.get_device_properties(torch.cuda.current_device())
print(f"[cuda] {device.name}; VRAM={device.total_memory / 1024**3:.2f} GiB")
print(f"[stack] torch={torch.__version__}; transformers={md.version('transformers')}; peft={md.version('peft')}; bitsandbytes={md.version('bitsandbytes')}")
PY

echo "[init-llm-001] starting QLoRA NF4 trainer"
exec "$PYTHON" training/train_lora.py --config "$CONFIG" "$@"
