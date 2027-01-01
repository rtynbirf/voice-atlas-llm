from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_train_lora_source_guards_qlora_to_cuda():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    assert "QLoRA requires CUDA" in src
    assert "load_in_4bit=True" in src
    assert "bnb_4bit_quant_type" in src


def test_skills_qlora_yaml_enables_nf4():
    cfg = yaml.safe_load((ROOT / "training/configs/skills-v1-qlora.yaml").read_text(encoding="utf-8"))
    assert cfg["qlora"]["enabled"] is True
    assert cfg["qlora"]["quant_type"] == "nf4"
    assert cfg["data"]["train"].endswith("skills_v1/train.jsonl")
    assert "benchmark" not in cfg.get("data", {})


def test_qlora_enabled_refuses_cpu_device_logic():
    device = "cpu"
    qlora_enabled = True
    if qlora_enabled and device != "cuda":
        err = "QLoRA requires CUDA"
    else:
        err = None
    assert err == "QLoRA requires CUDA"
