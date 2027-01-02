#!/usr/bin/env python3
"""Deterministic, RAG-free evaluation on the frozen INIT-LLM-001 benchmark.

The primary automatic score is lexical rubric-term coverage, not a semantic
quality judgement. Always inspect per-item generations; compare base and adapter
with identical benchmark, decoding parameters and model revision.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN_RE = re.compile(r"[a-zа-яё0-9][a-zа-яё0-9_-]*", re.IGNORECASE)
STOP = {
    "это", "как", "что", "для", "или", "при", "если", "так", "его", "её", "необходимо", "нужно",
    "они", "она", "оно", "надо", "можно", "нельзя", "должен",
    "должна", "должны", "the", "and", "for", "with", "from", "that",
    "this", "are", "not", "can", "should",
}


def terms(text: str) -> set[str]:
    return {t.lower() for t in TOKEN_RE.findall(text) if len(t) > 2 and t.lower() not in STOP}


def rubric_coverage(prediction: str, rubric: str) -> float:
    """Fraction of distinct non-stopword rubric terms present in the answer."""
    expected = terms(rubric)
    if not expected:
        return 0.0
    actual = terms(prediction)
    return len(expected & actual) / len(expected)


def summarize(rows: list[dict]) -> dict:
    by_domain: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        by_domain[row["domain"]].append(float(row["rubric_term_coverage"]))
    return {
        "n": len(rows),
        "mean_rubric_term_coverage": (
            sum(r["rubric_term_coverage"] for r in rows) / len(rows) if rows else 0.0
        ),
        "by_domain": {
            domain: {
                "n": len(scores),
                "mean_rubric_term_coverage": sum(scores) / len(scores),
            }
            for domain, scores in sorted(by_domain.items())
        },
    }


def benchmark_protocol(path: Path) -> str:
    """Give each frozen benchmark version a distinct report protocol identifier."""
    return f"{path.stem}-rag-free-greedy"


def benchmark_sha256(path: Path) -> str:
    """Hash benchmark primary file and its optional _extra shard, including names."""
    digest = hashlib.sha256()
    paths = [path]
    extra = path.with_name(path.stem + "_extra" + path.suffix)
    if extra.exists():
        paths.append(extra)
    for item in paths:
        digest.update(item.name.encode('utf-8'))
        digest.update(b'\\0')
        digest.update(item.read_bytes())
        digest.update(b'\\0')
    return digest.hexdigest()

def benchmark_sha256(path: Path) -> str:
    """Hash primary and optional extra benchmark shards with unambiguous boundaries."""
    digest = hashlib.sha256()
    for candidate in (path, path.with_name(path.stem + "_extra" + path.suffix)):
        if candidate.exists():
            name = candidate.name.encode("utf-8")
            payload = candidate.read_bytes()
            digest.update(len(name).to_bytes(4, "big"))
            digest.update(name)
            digest.update(len(payload).to_bytes(8, "big"))
            digest.update(payload)
    return digest.hexdigest()


def load_benchmark(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    extra = path.with_name(path.stem + "_extra" + path.suffix)
    if extra.exists():
        rows.extend(json.loads(line) for line in extra.read_text(encoding="utf-8").splitlines() if line.strip())
    if not rows:
        raise ValueError(f"empty benchmark: {path}")
    ids = set()
    for row in rows:
        if row.get("split") != "held_out" or not row.get("id") or not row.get("prompt") or not row.get("rubric"):
            raise ValueError(f"invalid benchmark row: {row!r}")
        if row["id"] in ids:
            raise ValueError(f"duplicate benchmark id: {row['id']}")
        ids.add(row["id"])
    return rows


def resolve_system(args) -> str:
    if args.system is not None:
        return args.system
    if args.adapter:
        saved_system = Path(args.adapter) / "system_prompt.txt"
        if saved_system.exists():
            return saved_system.read_text(encoding="utf-8")
    default_system = ROOT / "data/curated/system_prompt.txt"
    if default_system.exists():
        return default_system.read_text(encoding="utf-8")
    return "Отвечай точно, отделяй факты от предположений и явно обозначай неопределённость."


def generate(args, rows: list[dict], system: str) -> list[dict]:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import PeftModel

    tokenizer = AutoTokenizer.from_pretrained(
        args.base, trust_remote_code=True, revision=args.revision
    )
    model = AutoModelForCausalLM.from_pretrained(
        args.base, torch_dtype=torch.float32, trust_remote_code=True,
        revision=args.revision
    )
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    model.eval()
    results = []
    for index, row in enumerate(rows, 1):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": row["prompt"]},
        ]
        if getattr(tokenizer, "chat_template", None):
            prompt = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        else:
            prompt = system + "\n\n" + row["prompt"] + "\nОтвет:"
        inputs = tokenizer(prompt, return_tensors="pt").to(device)
        with torch.no_grad():
            output = model.generate(
                **inputs,
                max_new_tokens=args.max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
            )
        prediction = tokenizer.decode(
            output[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True
        ).strip()
        results.append({
            "id": row["id"],
            "domain": row["domain"],
            "prompt": row["prompt"],
            "rubric": row["rubric"],
            "prediction": prediction,
            "rubric_term_coverage": rubric_coverage(prediction, row["rubric"]),
        })
        print(f"[{index}/{len(rows)}] {row['id']} coverage={results[-1]['rubric_term_coverage']:.3f}", flush=True)
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True, help="exact base model ID or local path")
    ap.add_argument("--adapter", default=None, help="PEFT adapter path; omit for base baseline")
    ap.add_argument("--revision", required=True, help="immutable base-model revision (required for A/B comparability)")
    ap.add_argument("--benchmark", default="evaluation/skills_benchmark_v2.jsonl")
    ap.add_argument("--system", default=None)
    ap.add_argument("--max-new-tokens", type=int, default=256)
    ap.add_argument("--max-samples", type=int, default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rows = load_benchmark(ROOT / args.benchmark)
    if args.max_samples is not None:
        rows = rows[: args.max_samples]
    system = resolve_system(args)
    started = time.time()
    results = generate(args, rows, system)
    report = {
        "protocol": benchmark_protocol(Path(args.benchmark)),
        "base_model": args.base,
        "base_revision": args.revision,
        "system_prompt_sha256": hashlib.sha256(system.encode("utf-8")).hexdigest(),
        "adapter": args.adapter,
        "benchmark": args.benchmark,
        "benchmark_ids": [r["id"] for r in rows],
        "benchmark_sha256": benchmark_sha256(ROOT / args.benchmark),
        "benchmark_sha256": benchmark_sha256(ROOT / args.benchmark),
        "decoding": {"do_sample": False, "max_new_tokens": args.max_new_tokens},
        "metric_note": "Lexical rubric-term coverage is a proxy, not a semantic or human quality score.",
        "aggregate": summarize(results),
        "elapsed_sec": round(time.time() - started, 2),
        "results": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["aggregate"], ensure_ascii=False, indent=2))
    print(f"[eval] report={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
