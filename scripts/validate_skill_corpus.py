#!/usr/bin/env python3
"""Fail-closed validator for the universal skill corpus and held-out benchmark."""
import argparse, json, re, sys
from pathlib import Path

REQUIRED_META = {"domain", "skill", "source", "split_group"}
ROOT = Path(__file__).resolve().parents[1]


def read_jsonl(path: Path):
    rows=[]
    if not path.exists():
        return rows
    for n,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
        if not line.strip(): continue
        try: rows.append((f"{path.name}:{n}",json.loads(line)))
        except json.JSONDecodeError as e: raise ValueError(f"{path}:{n}: invalid JSON: {e}")
    return rows


def load_train(train_path: Path):
    rows = read_jsonl(train_path)
    if train_path.name == "seed.jsonl":
        for name in ("seed_extra.jsonl", "seed_extra_a.jsonl", "seed_extra_b.jsonl", "seed_extra_c.jsonl"):
            extra = train_path.with_name(name)
            if extra.exists():
                rows = rows + read_jsonl(extra)
    return rows


def validate(train_path, benchmark_path):
    errors=[]
    train=load_train(Path(train_path))
    bpath=Path(benchmark_path)
    bench=read_jsonl(bpath)
    bextra=bpath.with_name(bpath.stem + "_extra.jsonl")
    if bextra.exists():
        bench = bench + read_jsonl(bextra)
    seen=set()
    for n,row in train:
        for key in ("instruction","output","meta"):
            if key not in row: errors.append(f"train:{n}: missing {key}")
        if not isinstance(row.get("instruction"),str) or len(row["instruction"].strip())<12: errors.append(f"train:{n}: instruction too short")
        if not isinstance(row.get("output"),str) or len(row["output"].strip())<25: errors.append(f"train:{n}: output too short")
        meta=row.get("meta",{})
        if not isinstance(meta,dict):
            errors.append(f"train:{n}: meta must be object"); continue
        for key in REQUIRED_META:
            if key not in meta: errors.append(f"train:{n}: missing meta.{key}")
        norm=re.sub(r"\s+"," ",row.get("instruction","").strip().lower())
        if norm in seen: errors.append(f"train:{n}: duplicate instruction")
        seen.add(norm)
        if str(meta.get("source","")).startswith(("web:","book:","repo:")) and not meta.get("license"):
            errors.append(f"train:{n}: external source lacks license")
    ids=set(); prompts=set()
    for n,row in bench:
        if row.get("split")!="held_out": errors.append(f"benchmark:{n}: split must be held_out")
        if not row.get("id") or row["id"] in ids: errors.append(f"benchmark:{n}: missing/duplicate id")
        ids.add(row.get("id"))
        prompt=row.get("prompt","")
        norm=re.sub(r"\s+"," ",prompt.strip().lower())
        if not prompt or norm in prompts: errors.append(f"benchmark:{n}: empty/duplicate prompt")
        prompts.add(norm)
        if not row.get("rubric"): errors.append(f"benchmark:{n}: missing rubric")
        if norm in seen: errors.append(f"benchmark:{n}: exact train/benchmark leakage")
        prompt_terms = {token for token in re.findall(r"[a-zа-яё0-9]+", norm) if len(token) > 2}
        for train_n, train_row in train:
            train_norm = re.sub(r"\\s+", " ", train_row.get("instruction", "").strip().lower())
            train_terms = {token for token in re.findall(r"[a-zа-яё0-9]+", train_norm) if len(token) > 2}
            shared = prompt_terms & train_terms
            union = prompt_terms | train_terms
            similarity = len(shared) / len(union) if union else 0.0
            if len(shared) >= 3 and similarity >= 0.25:
                errors.append(
                    f"benchmark:{n}: high lexical overlap with train:{train_n} "
                    f"(jaccard={similarity:.3f}; shared={sorted(shared)})"
                )
    if errors:
        print("\n".join(errors),file=sys.stderr); return 1
    domains=sorted({r.get("meta",{}).get("domain","unk") for _,r in train})
    print(json.dumps({
        "train_examples": len(train),
        "benchmark_examples": len(bench),
        "domains": domains,
        "status": "PASS",
    }, ensure_ascii=False, indent=2))
    return 0


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--train", default=str(ROOT/"data/skills_v1/seed.jsonl"))
    ap.add_argument("--benchmark", default=str(ROOT/"evaluation/skills_benchmark_v2.jsonl"))
    args=ap.parse_args()
    sys.exit(validate(args.train, args.benchmark))


if __name__=="__main__":
    main()
