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
