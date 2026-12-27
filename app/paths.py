"""Repo paths used by the import, the feature pass, and the website."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else default


DATA = _path("DATA_DIR", ROOT / "data")
IMAGES = DATA / "images"
SEED = DATA / "seed.json"
FEATURES = DATA / "features.json"
WEIGHTS = DATA / "weights.json"
ANNOTATIONS = DATA / "annotations.json"
FLAGS = DATA / "photo_flags.json"
GOLDEN_DIR = DATA / "golden"
GOLDEN_SAVED = GOLDEN_DIR / "saved.json"
MEASUREMENTS = GOLDEN_DIR / "measurements.json"
GVF_DIR = DATA / "gvf"
GVF_SERIES = GVF_DIR / "series"
GVF_TMP = GVF_DIR / "tmp"
NOAA_ROOT = _path("NOAA_ROOT", ROOT.parent / "NOAA-Phenology-Validation")
SHOWCASE = _flag("SHOWCASE")
DATA_ARCHIVE_URL = os.environ.get("DATA_ARCHIVE_URL", "").strip()

NOTES_DIR = (
    NOAA_ROOT
    / "anomaly_pipeline"
    / "output"
    / "_combined"
    / "phenocam_image_all"
)
NOTES = NOTES_DIR / "notes.txt"
IMAGE_SOURCE = NOTES_DIR / "DB"
