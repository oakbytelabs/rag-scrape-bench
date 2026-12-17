"""Paths and YAML config loaders."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from src.models import Pricing, Target

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


def data_dir() -> Path:
    """Resolved on every call so tests / CI can override via RSB_DATA_DIR."""
    return Path(os.environ.get("RSB_DATA_DIR") or ROOT / "data")


def raw_runs_path() -> Path:
    return data_dir() / "raw_runs.jsonl"


def benchmarks_json_path() -> Path:
    return data_dir() / "benchmarks.json"


def hf_export_dir() -> Path:
    return data_dir() / "hf_export"


def load_targets(path: Path | None = None) -> list[Target]:
    raw = yaml.safe_load((path or CONFIG_DIR / "targets.yaml").read_text(encoding="utf-8"))
    return [Target(**t) for t in raw["targets"]]


def load_pricing(path: Path | None = None) -> Pricing:
    raw = yaml.safe_load((path or CONFIG_DIR / "pricing.yaml").read_text(encoding="utf-8"))
    return Pricing(**raw)
