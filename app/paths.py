"""Repo paths used by the import, the feature pass, and the website."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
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
NOAA_ROOT = ROOT.parent / "NOAA-Phenology-Validation"

NOTES_DIR = (
    ROOT.parent
    / "NOAA-Phenology-Validation"
    / "anomaly_pipeline"
    / "output"
    / "_combined"
    / "phenocam_image_all"
)
NOTES = NOTES_DIR / "notes.txt"
IMAGE_SOURCE = NOTES_DIR / "DB"
