#!/usr/bin/env python3
"""Convert skills_v1 seed corpus into LoRA train/val JSONL (instruction-tuning shape).

Does NOT run training. Writes data/skills_v1/train.jsonl and val.jsonl with a
hash manifest for reproducibility. Val is a small stratified holdout from the
seed itself; the separate evaluation/skills_benchmark_v1.jsonl remains the
official capability benchmark and must not be mixed into training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def load_skill_rows(src: Path) -> list[dict]:
    rows = read_jsonl(src)
    if src.name == "seed.jsonl":
        for name in ("seed_extra.jsonl", "seed_extra_a.jsonl", "seed_extra_b.jsonl"):
            extra = src.with_name(name)
            if extra.exists():
                rows = rows + read_jsonl(extra)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--val-frac", type=float, default=0.2)
    ap.add_argument("--in", dest="inp", default="data/skills_v1/seed.jsonl")
    ap.add_argument("--out-dir", default="data/skills_v1")
    args = ap.parse_args()

    src = ROOT / args.inp
    out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = load_skill_rows(src)
    if not rows:
        raise SystemExit(f"empty corpus: {src}")

    by_domain: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_domain[str(r.get("meta", {}).get("domain", "unk"))].append(r)

    rng = random.Random(args.seed)
    train, val = [], []
    for domain, items in sorted(by_domain.items()):
        items = list(items)
        rng.shuffle(items)
        n_val = max(1, int(round(len(items) * args.val_frac))) if len(items) > 1 else 0
        val.extend(items[:n_val])
        train.extend(items[n_val:])

    def write(path: Path, data: list[dict]) -> None:
        path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in data) + ("\n" if data else ""),
            encoding="utf-8",
        )

    write(out_dir / "train.jsonl", train)
    write(out_dir / "val.jsonl", val)

    shard_paths = [src]
    if src.name == "seed.jsonl":
        for name in ("seed_extra.jsonl", "seed_extra_a.jsonl", "seed_extra_b.jsonl"):
            extra = src.with_name(name)
            if extra.exists():
                shard_paths.append(extra)
    raw = b"".join(p.read_bytes() for p in shard_paths)
    manifest = {
        "source": str(src.relative_to(ROOT)),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "shards": [str(p.relative_to(ROOT)) for p in shard_paths],
        "seed": args.seed,
        "val_frac": args.val_frac,
        "train_examples": len(train),
        "val_examples": len(val),
        "domains": sorted(by_domain),
        "note": "Official capability benchmark remains evaluation/skills_benchmark_v1.jsonl (held-out).",
    }
    (out_dir / "dataset_stats.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
