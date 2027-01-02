#!/usr/bin/env python3
"""Convert skills_v1 seed corpus into LoRA train/val JSONL (instruction-tuning shape).

Does NOT run training. Writes data/skills_v1/train.jsonl and val.jsonl with a
hash manifest for reproducibility. Val is a group-safe holdout from the seed itself; split_group values never cross partitions. the separate evaluation/skills_benchmark_v2.jsonl (+ _extra shard) is a candidate
held-out benchmark; it is audited separately and must not be mixed into training.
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
        for name in ("seed_extra.jsonl", "seed_extra_a.jsonl", "seed_extra_b.jsonl", "seed_extra_c.jsonl"):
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

    # Keep every split_group wholly in one partition. A large authored shard may
    # exceed the validation target; it stays in train rather than leaking related
    # examples across train/validation. The candidate v2 held-out benchmark is separate.
    by_group: dict[str, list[dict]] = defaultdict(list)
    for index, row in enumerate(rows):
        group = str(row.get("meta", {}).get("split_group") or f"ungrouped-{index}")
        by_group[group].append(row)

    rng = random.Random(args.seed)
    groups = list(by_group.items())
    rng.shuffle(groups)
    target_val = max(1, int(round(len(rows) * args.val_frac)))
    train, val = [], []
    val_groups = []
    for group, items in groups:
        if len(val) + len(items) <= target_val and len(val_groups) < len(groups) - 1:
            val.extend(items)
            val_groups.append(group)
        else:
            train.extend(items)
    if not val:
        raise SystemExit("group-safe split produced empty validation set; adjust --val-frac or split_group metadata")
    train_group_ids = {str(r.get("meta", {}).get("split_group") or "") for r in train}
    val_group_ids = {str(r.get("meta", {}).get("split_group") or "") for r in val}
    if train_group_ids & val_group_ids:
        raise SystemExit(f"split_group leakage: {sorted(train_group_ids & val_group_ids)}")

    def write(path: Path, data: list[dict]) -> None:
        path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False) for x in data) + ("\n" if data else ""),
            encoding="utf-8",
        )

    write(out_dir / "train.jsonl", train)
    write(out_dir / "val.jsonl", val)

    shard_paths = [src]
    if src.name == "seed.jsonl":
        for name in ("seed_extra.jsonl", "seed_extra_a.jsonl", "seed_extra_b.jsonl", "seed_extra_c.jsonl"):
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
        "domains": sorted({str(r.get("meta", {}).get("domain", "unk")) for r in rows}),
        "train_split_groups": sorted(train_group_ids),
        "val_split_groups": sorted(val_group_ids),
        "split_group_overlap": sorted(train_group_ids & val_group_ids),
        "note": "Candidate held-out benchmark is evaluation/skills_benchmark_v2.jsonl plus its _extra shard; semantic independence remains subject to review.",
    }
    (out_dir / "dataset_stats.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
