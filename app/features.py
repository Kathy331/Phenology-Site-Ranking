"""Measure blur, sky fraction, mask closeness, and mask changes on the seed images.

Severities are stored as 0 to 1 so a slider can turn them into points without
running OpenCV again. Laplacian variance stays in the raw field for the detail page.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import cv2
import numpy as np

from app.paths import FEATURES, IMAGES, SEED

PHASE_ORDER = ("SOS", "MOS", "DOS", "EOS")
SERIES_ORDER = ("gcc", "ndvi", "gvf")
SKY_PREFERENCE = (
    "gcc_MOS",
    "gcc_DOS",
    "ndvi_MOS",
    "ndvi_DOS",
    "gcc_SOS",
    "gcc_EOS",
    "ndvi_SOS",
    "ndvi_EOS",
)
DATE_LINE = re.compile(
    r"^(roi_mask_\S+\.png)\s+\S+\s+(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2}|still active)"
)


def compute_all(seed: dict, image_root: Path) -> dict:
    sites = {}
    blur_values = []
    sky_values = []
    pending = []
    for site in seed["sites"]:
        folder = image_root / site["image_dir"]
        measured = measure_site(folder, int(site["year"]))
        pending.append((site["id"], measured))
        if measured["blur_raw"] is not None:
            blur_values.append(measured["blur_raw"])
        if measured["looking_up_raw"] is not None:
            sky_values.append(measured["looking_up_raw"])
    blur_median = float(np.median(blur_values)) if blur_values else 0.0
    sky_median = float(np.median(sky_values)) if sky_values else 0.0
    for site_id, measured in pending:
        measured["blur_severity"] = round(_below_median(measured["blur_raw"], blur_median), 3)
        measured["blur_reference"] = round(blur_median, 1)
        measured["looking_up_severity"] = round(_above_median(measured["looking_up_raw"], sky_median), 3)
        measured["looking_up_reference"] = round(sky_median, 3)
        sites[site_id] = measured
    return {
        "blur_median": round(blur_median, 1),
        "sky_median": round(sky_median, 3),
        "sites": sites,
    }


def measure_site(folder: Path, year: int) -> dict:
    photos = _phase_photos(folder)
    blur_values = []
    for photo in photos:
        gray = cv2.imread(str(folder / photo), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        blur_values.append(float(cv2.Laplacian(gray, cv2.CV_64F).var()))
    blur_raw = float(np.median(blur_values)) if blur_values else None

    sky_file = _sky_frame(photos)
    sky_raw = None
    if sky_file:
        image = cv2.imread(str(folder / sky_file))
        if image is not None:
            sky_raw = sky_fraction(image)
    masks = measure_masks(folder, year)
    primary = _primary_mask(masks)
    if primary is None:
        too_close_severity = 0.0
        too_close_raw = None
    else:
        too_close_severity = primary["closeness"]
        too_close_raw = {
            "roi": primary["roi"],
            "file": primary["file"],
            "mask_area": primary["mask_area"],
            "blob_count": primary["blob_count"],
        }
    changed = any(mask["versions_in_year"] > 1 for mask in masks) or _file_says_changed(folder)
    return {
        "photos": photos,
        "sky_file": sky_file,
        "masks": masks,
        "phase_text": _phase_text_name(folder),
        "lag_plot": "lag_direction.png" if (folder / "lag_direction.png").exists() else None,
        "blur_raw": None if blur_raw is None else round(blur_raw, 1),
        "blur_severity": 0.0,
        "looking_up_raw": None if sky_raw is None else round(sky_raw, 3),
        "looking_up_severity": 0.0,
        "too_close_raw": too_close_raw,
        "too_close_severity": round(too_close_severity, 3),
        "mask_changed_raw": int(max((mask["versions_in_year"] for mask in masks), default=0)),
        "mask_changed_severity": 1.0 if changed else 0.0,
    }


def _below_median(value: float | None, median: float) -> float:
    """1 when the value is far below the seed median, 0 at or above it."""
    if value is None or median <= 0:
        return 0.0
    return float(np.clip((median - value) / median, 0, 1))


def _above_median(value: float | None, median: float) -> float:
    """1 when the top of the frame is much skyier than the seed median."""
    if value is None or median >= 1:
        return 0.0
    return float(np.clip((value - median) / (1 - median), 0, 1))


def sky_fraction(image: np.ndarray) -> float:
    """Share of the top third that looks like sky: blue, or bright and unsaturated."""
    height = image.shape[0]
    top = image[: max(height // 3, 1)]
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    hue, sat, val = cv2.split(hsv)
    blue = (hue >= 90) & (hue <= 130) & (sat >= 40) & (val >= 80)
    bright = (sat <= 40) & (val >= 200)
    sky = blue | bright
    return float(sky.mean())


def measure_masks(folder: Path, year: int) -> list[dict]:
    files = [
        path.name
        for path in sorted(folder.glob("roi_mask_*.png"))
        if not path.name.endswith("_preview.png")
    ]
    ranges = _mask_ranges(folder)
    grouped: dict[str, list[dict]] = {}
    for name in files:
        roi = _roi_from_filename(name)
        start, end = ranges.get(name, (None, None))
        grouped.setdefault(roi, []).append({"file": name, "start": start, "end": end})

    measured = []
    for roi, versions in grouped.items():
        in_year = []
        for version in versions:
            days = _overlap_days(version["start"], version["end"], year)
            version["days"] = days
            if version["start"] is None or days > 0:
                in_year.append(version)
        if not in_year:
            in_year = versions
        chosen = max(in_year, key=lambda version: (version["days"], version["file"]))
        area, blobs = _mask_stats(folder / chosen["file"])
        closeness = _closeness(area, blobs)
        preview = chosen["file"].replace(".png", "_preview.png")
        measured.append(
            {
                "roi": roi,
                "file": chosen["file"],
                "preview": preview if (folder / preview).exists() else None,
                "mask_area": None if area is None else round(area, 3),
                "blob_count": blobs,
                "closeness": round(closeness, 3),
                "versions_in_year": len(in_year) if any(v["start"] for v in versions) else (len(versions) if _versioned(versions) else 1),
                "files": [version["file"] for version in versions],
            }
        )
    return measured


def _closeness(area: float | None, blobs: int | None) -> float:
    """Large mask and few canopy blobs. A wide forest of many crowns stays low."""
    if area is None or blobs is None:
        return 0.0
    few = float(np.clip((4 - blobs) / 4, 0, 1))
    return float(np.clip(area, 0, 1) * few)


def _mask_stats(path: Path) -> tuple[float | None, int | None]:
    mask = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if mask is None or mask.size == 0:
        return None, None
    binary = (mask > 127).astype(np.uint8)
    area = float(binary.mean())
    count, _labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    min_pixels = max(50, int(0.001 * binary.size))
    blobs = 0
    for label in range(1, count):
        if stats[label, cv2.CC_STAT_AREA] >= min_pixels:
            blobs += 1
    return area, blobs


def _mask_ranges(folder: Path) -> dict[str, tuple[date, date]]:
    path = folder / "roi_masks.txt"
    ranges = {}
    if not path.exists():
        return ranges
    for line in path.read_text().splitlines():
        match = DATE_LINE.match(line.strip())
        if not match:
            continue
        start = date.fromisoformat(match.group(2))
        end_token = match.group(3)
        end = date(9999, 12, 31) if end_token == "still active" else date.fromisoformat(end_token)
        ranges[match.group(1)] = (start, end)
    return ranges


def _overlap_days(start: date | None, end: date | None, year: int) -> int:
    if start is None or end is None:
        return 0
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    first = max(start, year_start)
    last = min(end, year_end)
    if last < first:
        return 0
    return (last - first).days + 1


def _file_says_changed(folder: Path) -> bool:
    path = folder / "roi_masks.txt"
    if not path.exists():
        return False
    return "mask changed" in path.read_text().lower()


def _versioned(versions: list[dict]) -> bool:
    return len(versions) > 1 and any(re.search(r"_\d\d\.png$", version["file"]) for version in versions)


def _roi_from_filename(name: str) -> str:
    stem = name.removeprefix("roi_mask_").removesuffix(".png")
    return re.sub(r"_\d\d$", "", stem)


def _primary_mask(masks: list[dict]) -> dict | None:
    if not masks:
        return None
    return max(masks, key=lambda mask: (mask["closeness"], mask["mask_area"] or 0))


def _phase_photos(folder: Path) -> list[str]:
    photos = []
    for path in folder.iterdir():
        if path.suffix.lower() not in {".jpg", ".jpeg"}:
            continue
        photos.append(path.name)

    def sort_key(name: str) -> tuple:
        match = re.match(r"(gcc|ndvi|gvf)_(SOS|MOS|DOS|EOS)_(\d{4}-\d{2}-\d{2})", name)
        if not match:
            return (9, 9, name)
        series, phase, day = match.groups()
        return (SERIES_ORDER.index(series), PHASE_ORDER.index(phase), day)

    return sorted(photos, key=sort_key)


def _sky_frame(photos: list[str]) -> str | None:
    for prefix in SKY_PREFERENCE:
        for name in photos:
            if name.startswith(prefix):
                return name
    return photos[0] if photos else None


def _phase_text_name(folder: Path) -> str | None:
    for name in ("outlier_phases.txt", "not_outlier.txt"):
        if (folder / name).exists():
            return name
    return None


def main() -> None:
    if not SEED.exists():
        raise SystemExit("data/seed.json is missing. Run python -m app.import_seed first.")
    seed = json.loads(SEED.read_text())
    payload = compute_all(seed, IMAGES)
    FEATURES.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"Wrote features for {len(payload['sites'])} camera-years. Blur median {payload['blur_median']}")
    for site_id, measured in payload["sites"].items():
        close = measured["too_close_raw"] or {}
        print(
            f"  {site_id:28} blur {str(measured['blur_raw']):>8}  "
            f"sky {measured['looking_up_raw']}  "
            f"area {close.get('mask_area')} blobs {close.get('blob_count')}  "
            f"changed {measured['mask_changed_severity']}"
        )


if __name__ == "__main__":
    main()
