import hashlib
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "export_adapter_gguf", ROOT / "scripts/export_adapter_gguf.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_split_gguf_writes_ordered_parts_with_hashes(tmp_path):
    source = tmp_path / "source.gguf"
    payload = bytes(range(37))
    source.write_bytes(payload)

    parts = MODULE.split_gguf(source, tmp_path, "skills", 10)

    assert [part["size"] for part in parts] == [10, 10, 10, 7]
    assert [part["file"] for part in parts] == [
        "skills.part-01-of-04.bin",
        "skills.part-02-of-04.bin",
        "skills.part-03-of-04.bin",
        "skills.part-04-of-04.bin",
    ]
    rebuilt = b"".join((tmp_path / part["file"]).read_bytes() for part in parts)
    assert rebuilt == payload
    assert [part["sha256"] for part in parts] == [
        hashlib.sha256(payload[i:i + 10]).hexdigest()
        for i in range(0, len(payload), 10)
    ]


def test_split_gguf_rejects_nonpositive_chunk_size(tmp_path):
    source = tmp_path / "source.gguf"
    source.write_bytes(b"gguf")
    try:
        MODULE.split_gguf(source, tmp_path, "skills", 0)
    except ValueError as exc:
        assert "positive" in str(exc)
    else:
        raise AssertionError("zero part size must fail")


def _valid_training_report(tmp_path, *, base_model="Qwen/base", revision="abc"):
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    (adapter / "adapter_model.safetensors").write_bytes(b"weights")
    (adapter / "adapter_config.json").write_text("{}", encoding="utf-8")
    files = {
        f"{adapter.name}/adapter_model.safetensors": MODULE.sha256_file(adapter / "adapter_model.safetensors"),
        f"{adapter.name}/adapter_config.json": MODULE.sha256_file(adapter / "adapter_config.json"),
    }
    report = {
        "run_status": "completed",
        "qlora_verified_loaded_in_4bit": True,
        "quantization": {"enabled": True},
        "base_model": base_model,
        "base_model_revision": revision,
        "run_fingerprint": "a" * 64,
        "checksums": {"files": files},
    }
    (adapter / "training_report.json").write_text(__import__("json").dumps(report), encoding="utf-8")
    return adapter


def test_export_requires_completed_matching_qlora_evidence(tmp_path):
    adapter = _valid_training_report(tmp_path)
    report = MODULE.validate_training_evidence(adapter, "Qwen/base", "abc")
    assert report["run_fingerprint"] == "a" * 64


def test_export_rejects_missing_training_report(tmp_path):
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    try:
        MODULE.validate_training_evidence(adapter, "Qwen/base", "abc")
    except ValueError as exc:
        assert "missing training evidence" in str(exc)
    else:
        raise AssertionError("export without training report must fail")


def test_export_rejects_base_revision_mismatch(tmp_path):
    adapter = _valid_training_report(tmp_path)
    try:
        MODULE.validate_training_evidence(adapter, "Qwen/base", "other")
    except ValueError as exc:
        assert "base revision" in str(exc)
    else:
        raise AssertionError("mismatched base revision must fail")


def test_export_rejects_tampered_adapter_artifact(tmp_path):
    adapter = _valid_training_report(tmp_path)
    (adapter / "adapter_model.safetensors").write_bytes(b"tampered")
    try:
        MODULE.validate_training_evidence(adapter, "Qwen/base", "abc")
    except ValueError as exc:
        assert "checksum" in str(exc)
    else:
        raise AssertionError("tampered adapter must fail export")
