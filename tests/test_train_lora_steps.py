import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

"""Regression tests for configured trainer batching and gradient accumulation."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from training.accumulation import accumulation_plan, accumulation_window_size

@pytest.mark.parametrize(
    ("examples", "batch_size", "grad_accum", "expected"),
    [(24, 1, 8, (24, 3)), (24, 2, 8, (12, 2)), (25, 2, 8, (13, 2)),
     (0, 4, 8, (0, 0)), (7, 4, 2, (2, 1))],
)
def test_accumulation_plan(examples, batch_size, grad_accum, expected):
    assert accumulation_plan(examples, batch_size, grad_accum) == expected

@pytest.mark.parametrize(
    ("index", "total", "grad_accum", "expected"),
    [(0, 10, 4, 4), (3, 10, 4, 4), (4, 10, 4, 4),
     (8, 10, 4, 2), (9, 10, 4, 2), (0, 3, 8, 3)],
)
def test_accumulation_window_size(index, total, grad_accum, expected):
    assert accumulation_window_size(index, total, grad_accum) == expected

def test_accumulation_window_rejects_out_of_range_index():
    with pytest.raises(IndexError):
        accumulation_window_size(3, 3, 2)

def test_accumulation_plan_rejects_invalid_parameters():
    with pytest.raises(ValueError):
        accumulation_plan(10, 0, 2)
    with pytest.raises(ValueError):
        accumulation_plan(10, 2, 0)
