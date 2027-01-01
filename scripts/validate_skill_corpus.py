#!/usr/bin/env python3
"""Fail-closed validator for the universal skill corpus and held-out benchmark."""
import argparse, json, re, sys
from pathlib import Path

REQUIRED_META = {"domain", "skill", "source", "split_group"}

def read_jsonl(path):
    rows=[]
    for n,line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(),1):
        if not line.strip(): continue
        try: rows.append((n,json.loads(line)))
        except json.JSONDecodeError as e: raise ValueError(f"{path}:{n}: invalid JSON: {e}")
    return rows

def validate(train_path, benchmark_path):
    errors=[]
    train=read_jsonl(train_path); bench=read_jsonl(benchmark_path)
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
    if errors:
        print("\n".join(errors),file=sys.stderr); return 1
    domains=sorted({r.get("meta",{}).get("domain","unknown") for _,r in train})
    print(json.dumps({"train_examples":len(train),"benchmark_examples":len(bench),"domains":domains,"status":"PASS"},ensure_ascii=False,indent=2))
    return 0

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--train",default="data/skills_v1/seed.jsonl")
    p.add_argument("--benchmark",default="evaluation/skills_benchmark_v1.jsonl")
    a=p.parse_args()
    raise SystemExit(validate(a.train,a.benchmark))
