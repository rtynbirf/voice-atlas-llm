#!/usr/bin/env python3
"""Merge a PEFT adapter, export GGUF with llama.cpp, quantize and split for SINGULYAR.

This creates local artifacts only. It does not upload release assets or change the
SINGULYAR runtime. The supplied base_url must be independently verified for CORS.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_training_evidence(adapter_dir: Path, base_model: str,
                             base_revision: str | None) -> dict:
    """Refuse to export adapters without a completed, matching CUDA QLoRA run."""
    report_path = adapter_dir / "training_report.json"
    if not report_path.is_file():
        raise ValueError(f"missing training evidence: {report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("run_status") != "completed":
        raise ValueError("training report is not marked completed")
    if report.get("qlora_verified_loaded_in_4bit") is not True:
        raise ValueError("training report does not prove a loaded 4-bit QLoRA model")
    if report.get("quantization", {}).get("enabled") is not True:
        raise ValueError("training report does not declare QLoRA enabled")
    if report.get("base_model") != base_model:
        raise ValueError("training report base model does not match export base model")
    if base_revision and report.get("base_model_revision") != base_revision:
        raise ValueError("training report base revision does not match export revision")
    fingerprint = report.get("run_fingerprint")
    if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(
        ch not in "0123456789abcdef" for ch in fingerprint.lower()
    ):
        raise ValueError("training report has no valid SHA-256 run fingerprint")
    files = report.get("checksums", {}).get("files", {})
    for filename in ("adapter_model.safetensors", "adapter_config.json"):
        artifact = adapter_dir / filename
        if not artifact.is_file():
            raise ValueError(f"missing adapter artifact: {artifact}")
        expected = next((value for key, value in files.items()
                         if key.endswith("/" + filename)), None)
        if not expected or sha256_file(artifact) != expected:
            raise ValueError(f"training report checksum missing or mismatched: {filename}")
    return report


def split_gguf(source: Path, out_dir: Path, prefix: str, part_bytes: int) -> list[dict]:
    if part_bytes <= 0:
        raise ValueError("part_bytes must be positive")
    total = source.stat().st_size
    if total <= 0:
        raise ValueError(f"GGUF is empty: {source}")
    count = math.ceil(total / part_bytes)
    parts = []
    with source.open("rb") as src:
        for index in range(1, count + 1):
            name = f"{prefix}.part-{index:02d}-of-{count:02d}.bin"
            path = out_dir / name
            digest = hashlib.sha256()
            size = 0
            with path.open("wb") as dst:
                while size < part_bytes:
                    chunk = src.read(min(1024 * 1024, part_bytes - size))
                    if not chunk:
                        break
                    dst.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            if size == 0:
                path.unlink(missing_ok=True)
                break
            parts.append({"file": name, "size": size, "sha256": digest.hexdigest()})
    if sum(p["size"] for p in parts) != total or len(parts) != count:
        raise RuntimeError("split verification failed: part sizes do not sum to GGUF size")
    return parts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-model", required=True, help="HF base model ID or local path")
    ap.add_argument("--adapter", required=True, help="trained PEFT adapter directory")
    ap.add_argument("--llama-cpp-dir", required=True, help="llama.cpp checkout")
    ap.add_argument("--quantize-bin", required=True, help="path to compiled llama-quantize")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--base-url", required=True, help="CORS-accessible URL prefix for uploaded part files")
    ap.add_argument("--prefix", default="singulyar-skills-v1-q4_k_m")
    ap.add_argument("--model-label", default="SINGULYAR skills QLoRA v1")
    ap.add_argument("--quantization", default="Q4_K_M")
    ap.add_argument("--part-bytes", type=int, default=81900007)
    ap.add_argument("--n-ctx", type=int, default=2048)
    ap.add_argument("--base-model-revision", default=None)
    ap.add_argument("--dataset-manifest", default="data/skills_v1/dataset_stats.json")
    ap.add_argument("--benchmark", default="evaluation/skills_benchmark_v1.jsonl")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    adapter_dir = Path(args.adapter).resolve()
    out_dir = Path(args.out_dir).resolve()
    llama_dir = Path(args.llama_cpp_dir).resolve()
    converter = llama_dir / "convert_hf_to_gguf.py"
    quantizer = Path(args.quantize_bin).resolve()
    if not adapter_dir.is_dir():
        raise SystemExit(f"adapter directory not found: {adapter_dir}")
    try:
        training_evidence = validate_training_evidence(
            adapter_dir, args.base_model, args.base_model_revision)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"refusing GGUF export without valid QLoRA evidence: {exc}") from exc
    if not converter.is_file():
        raise SystemExit(f"llama.cpp converter not found: {converter}")
    if not quantizer.is_file():
        raise SystemExit(f"llama-quantize binary not found: {quantizer}")
    if not args.base_url.endswith("/"):
        raise SystemExit("--base-url must end with '/'")
    out_dir.mkdir(parents=True, exist_ok=True)

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import PeftModel

    merged_dir = out_dir / "merged-hf"
    merged_dir.mkdir(parents=True, exist_ok=True)
    print(f"[export] load base: {args.base_model}", flush=True)
    load_args = {"torch_dtype": torch.float16, "trust_remote_code": True}
    if args.base_model_revision:
        load_args["revision"] = args.base_model_revision
    base = AutoModelForCausalLM.from_pretrained(args.base_model, **load_args)
    adapter = PeftModel.from_pretrained(base, str(adapter_dir))
    merged = adapter.merge_and_unload()
    merged.save_pretrained(merged_dir, safe_serialization=True)
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, **{
        key: value for key, value in load_args.items() if key != "torch_dtype"
    })
    tokenizer.save_pretrained(merged_dir)
    del merged, adapter, base
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    f16_gguf = out_dir / (args.prefix + ".f16.gguf")
    quant_gguf = out_dir / (args.prefix + "." + args.quantization.lower() + ".gguf")
    f16_gguf.unlink(missing_ok=True)
    quant_gguf.unlink(missing_ok=True)
    subprocess.run(
        [sys.executable, str(converter), str(merged_dir), "--outfile", str(f16_gguf), "--outtype", "f16"],
        check=True,
    )
    subprocess.run(
        [str(quantizer), str(f16_gguf), str(quant_gguf), args.quantization],
        check=True,
    )
    if not quant_gguf.is_file() or quant_gguf.stat().st_size == 0:
        raise RuntimeError("llama.cpp quantizer did not produce a non-empty GGUF")

    parts = split_gguf(quant_gguf, out_dir, args.prefix, args.part_bytes)
    total_sha = sha256_file(quant_gguf)
    dataset_path = root / args.dataset_manifest
    dataset_sha = sha256_file(dataset_path) if dataset_path.is_file() else None
    benchmark_path = root / args.benchmark
    benchmark_files = [benchmark_path, benchmark_path.with_name(
        benchmark_path.stem + "_extra" + benchmark_path.suffix
    )]
    benchmark_digest = hashlib.sha256()
    benchmark_inputs = []
    for item in benchmark_files:
        if item.is_file():
            benchmark_digest.update(item.name.encode("utf-8"))
            benchmark_digest.update(item.read_bytes())
            benchmark_inputs.append(str(item.relative_to(root)))
    benchmark_sha = benchmark_digest.hexdigest() if benchmark_inputs else None
    manifest = {
        "schemaVersion": 1,
        "modelLabel": args.model_label,
        "baseModel": args.base_model,
        "baseModelRevision": args.base_model_revision,
        "adapter": adapter_dir.name,
        "trainingRunFingerprint": training_evidence["run_fingerprint"],
        "trainingReportSha256": sha256_file(adapter_dir / "training_report.json"),
        "quantization": args.quantization,
        "nCtx": args.n_ctx,
        "baseUrl": args.base_url,
        "fileNameTemplate": args.prefix + ".part-{index}-of-{count}.bin",
        "partSizes": [part["size"] for part in parts],
        "partSha256": [part["sha256"] for part in parts],
        "parts": parts,
        "partCount": len(parts),
        "totalBytes": quant_gguf.stat().st_size,
        "totalSha256": total_sha,
        "cacheKey": "singular-llm-" + args.prefix,
        "datasetManifestSha256": dataset_sha,
        "benchmarkFiles": benchmark_inputs,
        "benchmarkSha256": benchmark_sha,
        "note": "Upload each part to baseUrl. Verify browser CORS and runtime load before deployment.",
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "manifest": str(manifest_path),
        "parts": len(parts),
        "total_bytes": manifest["totalBytes"],
        "total_sha256": total_sha,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
