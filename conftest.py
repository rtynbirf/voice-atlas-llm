"""Ensure repo root is importable so `training.*` resolves in CI."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
root = str(ROOT)
if root not in sys.path:
    sys.path.insert(0, root)
