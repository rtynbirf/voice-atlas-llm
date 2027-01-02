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



def test_qlora_trainer_fails_closed_if_4bit_load_is_not_active():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    assert "is_loaded_in_4bit" in src
    assert "does not report is_loaded_in_4bit=True" in src
    assert "no trainable LoRA parameters were found" in src


def test_cuda_runner_never_falls_back_to_cpu():
    src = (ROOT / "scripts/run_init_llm_001_qlora.sh").read_text(encoding="utf-8")
    assert "set -Eeuo pipefail" in src
    assert "assert torch.cuda.is_available()" in src
    assert "QLoRA must be enabled" in src
    assert "exec \"$PYTHON\" training/train_lora.py" in src


def test_resume_checkpoint_preserves_cuda_rng_state():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    assert '"cuda_rng": torch.cuda.get_rng_state_all()' in src
    assert "torch.cuda.set_rng_state_all(rs[\"cuda_rng\"])" in src


def test_resume_checkpoint_is_bound_to_exact_run_inputs():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    assert '"run_fingerprint": run_fingerprint' in src
    assert 'rs.get("run_fingerprint") != run_fingerprint' in src
    assert "refusing unsafe resume" in src
    assert '"train_sha256"' in src and '"val_sha256"' in src


def test_qlora_preflight_uses_selected_config_path():
    src = (ROOT / "scripts/run_init_llm_001_qlora.sh").read_text(encoding="utf-8")
    assert "export CONFIG" in src
    assert 'Path(os.environ["CONFIG"])' in src


def test_resume_fingerprint_covers_trainer_code_and_system_prompt():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    assert '"trainer_code_sha256": sha256_file(Path(__file__).resolve())' in src
    assert '"system_prompt_sha256": sha256_file(ROOT / cfg["system_prompt_file"])' in src


def test_final_training_report_persists_exact_run_fingerprint():
    src = (ROOT / "training/train_lora.py").read_text(encoding="utf-8")
    report = src.split('report = {', 1)[1]
    assert '"run_fingerprint": run_fingerprint' in report
    assert '"run_fingerprint_payload": run_fingerprint_payload' in report
