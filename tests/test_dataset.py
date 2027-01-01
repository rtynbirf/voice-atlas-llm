# -*- coding: utf-8 -*-
"""Тесты датасета: сборка, валидация, сплит, формат JSONL."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from data.build_dataset import load_curated, generate_glossary_qa, validate  # noqa: E402


def test_curated_files_exist_and_parse():
    samples = load_curated()
    assert len(samples) >= 120, f"слишком мало кураторских пар: {len(samples)}"


def test_validate_filters_garbage():
    samples = [
        {"instruction": "Нормальный вопрос про голос?", "output": "Нормальный достаточно длинный ответ про тембр.", "meta": {}},
        {"instruction": "ок", "output": "Короткий ответ.", "meta": {}},
        {"instruction": "English only question about voice?", "output": "No cyrillic answer about timbre at all.", "meta": {}},
    ]
    ok, warns = validate(samples)
    assert len(ok) == 1
    assert len(warns) == 2


def test_validate_dedupes_by_instruction():
    samples = [
        {"instruction": "Что такое тембр голоса?", "output": "Окраска и резонансы голосового аппарата человека.", "meta": {}},
        {"instruction": "что такое тембр голоса?", "output": "Повтор вопроса другой раскладкой клавиатуры.", "meta": {}},
    ]
    ok, _ = validate(samples)
    assert len(ok) == 1


def test_build_dataset_end_to_end(tmp_path):
    curated = load_curated()
    auto = generate_glossary_qa()
    ok, _ = validate(curated + auto)
    assert len(ok) >= 150
    assert auto, "глоссарий не распарсился"
    for s in ok:
        assert s["instruction"] and s["output"]
        assert "meta" in s


def test_dataset_files_if_present_are_valid_jsonl():
    ds = ROOT / "data" / "dataset"
    train, val = ds / "train.jsonl", ds / "val.jsonl"
    if not train.exists():
        pytest.skip("датасет ещё не собран")
    seen = set()
    for fp in (train, val):
        with fp.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                assert obj["instruction"] not in seen, "дубликат между train и val"
                seen.add(obj["instruction"])



def test_skill_seed_has_required_provenance_and_groups():
    from data.build_dataset import load_skill_seed, group_key

    rows = load_skill_seed()
    assert len(rows) == 12
    assert len({group_key(row) for row in rows}) == len(rows)
    assert all(row["meta"]["dataset_family"] == "skills_v1" for row in rows)
    assert all(row["meta"]["source"] and row["meta"]["domain"] for row in rows)


def test_skill_groups_do_not_cross_group_split():
    from data.build_dataset import load_skill_seed, split_by_group

    rows = load_skill_seed()
    train, val, _ = split_by_group(rows, 0.34, __import__("random").Random(42))
    train_groups = {row["meta"]["split_group"] for row in train}
    val_groups = {row["meta"]["split_group"] for row in val}
    assert train_groups.isdisjoint(val_groups)
    assert len(train) + len(val) == len(rows)


def test_held_out_skill_benchmark_is_not_in_seed():
    benchmark = ROOT / "evaluation" / "skills_benchmark_v1.jsonl"
    train_prompts = set()
    for row in (ROOT / "data" / "skills_v1" / "seed.jsonl").read_text(
            encoding="utf-8").splitlines():
        if row.strip():
            train_prompts.add(json.loads(row)["instruction"].strip().lower())
    for line in benchmark.read_text(encoding="utf-8").splitlines():
        if line.strip():
            prompt = json.loads(line)["prompt"].strip().lower()
            assert prompt not in train_prompts
