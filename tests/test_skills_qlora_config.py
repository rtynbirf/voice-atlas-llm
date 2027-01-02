from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_skills_training_config_enables_real_qlora():
    cfg = yaml.safe_load(
        (ROOT / "training/configs/skills-v1-qlora.yaml").read_text(encoding="utf-8")
    )
    assert cfg["qlora"]["enabled"] is True
    assert cfg["qlora"]["quant_type"] == "nf4"
    assert cfg["qlora"]["double_quant"] is True
    assert cfg["base_model"] == "Qwen/Qwen2.5-0.5B-Instruct"
    assert cfg["base_model_revision"] == "7ae557604adf67be50417f59c2c2f167def9a775"
    assert cfg["data"]["train"] == "data/skills_v1/train.jsonl"
    assert cfg["data"]["val"] == "data/skills_v1/val.jsonl"


def test_cpu_smoke_config_does_not_require_qlora():
    cfg = yaml.safe_load(
        (ROOT / "training/configs/skills-v1-smoke.yaml").read_text(encoding="utf-8")
    )
    assert not cfg.get("qlora", {}).get("enabled", False)
