"""NDVI and GCC phenology photos, blur, and a distance estimate.

Dates come from the same CCRmax phases as the NOAA pipeline. Photos are RGB
midday JPEGs. Distance is an estimate from the ROI mask, not a measured range.
"""

from __future__ import annotations

import json
import shutil
import sys
import urllib.error
from datetime import date, timedelta
from pathlib import Path

import cv2
import numpy as np

from app.paths import IMAGES, NOAA_ROOT

PHASES = ("SOS", "MOS", "DOS", "EOS")
SERIES = (("gcc", "gcc_90"), ("ndvi", "ndvi_90"))
CURVES = IMAGES / "curves"
MASKS = IMAGES / "masks"
LOCAL_ROOTS = (
    NOAA_ROOT / "anomaly_pipeline",
    NOAA_ROOT / "anomaly_pipeline" / "output" / "_combined" / "phenocam_image_all",
    NOAA_ROOT / "anomaly_pipeline" / "output" / "_combined" / "phenocam_image_outlier",
    NOAA_ROOT / "anomaly_pipeline" / "output" / "_combined" / "phenocam_image_good",
)


def _noaa():
    root = str(NOAA_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from shared.PhenoloDates import compute_phases
    from shared.phenocam_api import (
        _download_jpeg,
        _guessed_noon_urls,
        _neighbor_dates,
        browse_rgb_urls,
        fetch_csv_text,
        fetch_roi_mask,
        load_timeseries,
        ndvi_3day_url,
        roi_mask_list,
    )

    return {
        "compute_phases": compute_phases,
        "download": _download_jpeg,
        "guessed": _guessed_noon_urls,
        "neighbors": _neighbor_dates,
        "browse": browse_rgb_urls,
        "csv": fetch_csv_text,
        "fetch_mask": fetch_roi_mask,
        "load": load_timeseries,
        "series_url": ndvi_3day_url,
        "mask_list": roi_mask_list,
    }


def roi_parts(roi_name: str) -> tuple[str, str, str]:
    parts = roi_name.rsplit("_", 2)
    if len(parts) == 3 and parts[1].isalpha() and parts[2].isdigit():
        return parts[0], parts[1], parts[2]
    raise ValueError(f"Cannot read the camera, vegetation, and ROI number from {roi_name}.")


def curve_path(site_id: str) -> Path:
    return CURVES / f"{_safe(site_id)}.json"


def spin_flags(site_id: str) -> dict:
    """NDVI and GCC spin-up from the saved camera curves. SOS on day 1 is spin-up."""
    blank = {"ndvi_spin_up": None, "gcc_spin_up": None}
    path = curve_path(site_id)
    if not path.exists():
        return blank
    curves = json.loads(path.read_text())
    return {
        "ndvi_spin_up": _spin_from_points(curves.get("ndvi") or []),
        "gcc_spin_up": _spin_from_points(curves.get("gcc") or []),
    }


def _spin_from_points(points: list[dict]) -> bool | None:
    if len(points) < 10:
        return None
    phases = _noaa()["compute_phases"](
        np.array([point["doy"] for point in points], dtype=float),
        np.array([point["value"] for point in points], dtype=float),
    )
    sos = phases.get("SOS") if isinstance(phases, dict) else None
    if sos is None or not np.isfinite(sos):
        return False
    return float(sos) == 1.0


def measure_site(site: dict, note) -> dict:
    """Fetch the year's curves, the eight phase photos, blur, and the mask estimate."""
    mods = _noaa()
    camera, veg, roi_id = roi_parts(site["site"])
    year = int(site["year"])
    text = mods["csv"](mods["series_url"](camera, veg, roi_id))
    frame = mods["load"](_text_source(text))
    year_df = frame.loc[frame["year"] == year]
    if year_df.empty:
        raise ValueError(f"No NDVI or GCC series for {site['site']} in {year}.")

    curves = {
        "gcc": _points(year_df, "gcc_90"),
        "ndvi": _points(year_df, "ndvi_90"),
    }
    CURVES.mkdir(parents=True, exist_ok=True)
    curve_path(site["id"]).write_text(json.dumps(curves) + "\n")

    folder = IMAGES / "imported" / _safe(site["id"])
    folder.mkdir(parents=True, exist_ok=True)
    phases = []
    for series, column in SERIES:
        try:
            computed = mods["compute_phases"](year_df["doy"].to_numpy(), year_df[column].to_numpy())
        except Exception as error:  # noqa: BLE001 - one series must not stop the other
            for phase in PHASES:
                phases.append(_missing(series, phase, f"Phase dates failed: {error}"))
            continue
        for phase in PHASES:
            note(f"{site['site']} {year}: {series} {phase}.")
            phases.append(_phase_photo(mods, site, camera, year, series, phase, computed.get(phase), folder))

    masks = measure_masks(site, note)
    blurs = [item["blur"] for item in phases if item.get("blur") is not None]
    flags = spin_flags(site["id"])
    return {
        "phases": phases,
        "blur": round(float(np.median(blurs)), 1) if blurs else None,
        "mask_fraction": masks.get("mask_fraction"),
        "blobs": masks.get("blobs"),
        "distance": masks.get("distance"),
        "mask_count": masks.get("mask_count"),
        "masks": masks.get("masks") or [],
        "ndvi_spin_up": flags["ndvi_spin_up"],
        "gcc_spin_up": flags["gcc_spin_up"],
        "photo_error": None if blurs else "No phase photo could be measured.",
        "image": next((item["image"] for item in phases if item.get("image")), None),
    }


def measure_masks(site: dict, note=None) -> dict:
    """Download every ROI mask that overlaps the site year. Does not fetch photos."""
    blank = {
        "mask_fraction": None,
        "blobs": None,
        "distance": "not measured",
        "mask_count": None,
        "masks": [],
    }
    try:
        camera, _, _ = roi_parts(site["site"])
        year = int(site["year"])
        versions = _noaa()["mask_list"](camera, site["site"])
    except Exception:
        return blank
    overlapping = _masks_for_year(versions, year)
    saved = []
    mods = _noaa()
    for version in overlapping:
        if note:
            note(f"{site['site']} {year}: mask {version['maskfile']}.")
        saved.append(_save_mask(mods, camera, version))
    distance = _distance_from_file(camera, _mask_for_year(overlapping, year))
    return {
        "mask_fraction": distance.get("mask_fraction"),
        "blobs": distance.get("blobs"),
        "distance": distance.get("distance"),
        "mask_count": len(overlapping),
        "masks": saved,
    }


def attach_scores(rows: list[dict]) -> None:
    """Blur is compared within a phase. Higher rank_score is a better site."""
    buckets: dict[tuple[str, str], list[float]] = {}
    for site in rows:
        for item in site.get("phases") or []:
            if item.get("blur") is None:
                continue
            buckets.setdefault((item["series"], item["phase"]), []).append(float(item["blur"]))
    medians = {key: float(np.median(values)) for key, values in buckets.items() if values}

    for site in rows:
        relatives = []
        for item in site.get("phases") or []:
            median = medians.get((item.get("series"), item.get("phase")))
            if item.get("blur") is None or not median:
                item["blur_rel"] = None
                continue
            item["blur_rel"] = round(float(item["blur"]) / median, 3)
            relatives.append(item["blur_rel"])
        site["blur_rel"] = round(float(np.median(relatives)), 3) if relatives else None
        site["rank_score"] = _rank_score(site)


def _rank_score(site: dict) -> float:
    cv = float(site.get("cv_ndvi") or 0)
    water = float(site.get("water_pct") or 0)
    urban = float(site.get("urban_pct") or 0)
    score = -(cv / 0.2) - (water / 0.1) - (urban / 0.1)
    if site.get("blur_rel") is not None:
        score += float(site["blur_rel"])
    if site.get("distance") == "too close":
        score -= 1
    elif site.get("distance") == "too far":
        score -= 0.25
    return round(score, 3)


def _phase_photo(mods, site, camera, year, series, phase, doy, folder: Path) -> dict:
    iso = _doy_date(year, doy)
    row = {
        "series": series,
        "phase": phase,
        "doy": None if doy is None or not np.isfinite(doy) else round(float(doy), 1),
        "date": iso,
        "image": None,
        "blur": None,
        "error": None,
    }
    if iso is None:
        row["error"] = "No phase date."
        return row
    filename = f"{series}_{phase}_{iso}.jpg"
    dest = folder / filename
    try:
        if not dest.exists():
            local = _local_photo(camera, year, filename)
            if local is not None:
                shutil.copyfile(local, dest)
            else:
                data = _download_near(mods, camera, iso)
                dest.write_bytes(data)
        image = cv2.imread(str(dest), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("The photo could not be read.")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        row["blur"] = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)
        row["image"] = f"imported/{_safe(site['id'])}/{filename}"
    except Exception as error:  # noqa: BLE001 - one missing photo must not stop the site
        row["error"] = str(error)
    return row


def _download_near(mods, camera: str, iso: str) -> bytes:
    days = [iso, *mods["neighbors"](iso, 2)]
    urls = []
    seen = set()
    for day in days:
        for url in [*mods["browse"](camera, day), *mods["guessed"](camera, day)]:
            if url not in seen:
                seen.add(url)
                urls.append(url)
    for url in urls:
        try:
            data = mods["download"](url, 60)
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError, TimeoutError, OSError):
            continue
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        if float(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).mean()) < 35:
            continue
        return data
    raise ValueError(f"No RGB midday photo within 2 days of {iso}.")


def _local_photo(camera: str, year: int, filename: str) -> Path | None:
    direct = NOAA_ROOT / "anomaly_pipeline" / camera / str(year) / filename
    if direct.exists():
        return direct
    for root in LOCAL_ROOTS[1:]:
        if not root.exists():
            continue
        matches = list(root.glob(f"**/{filename}"))
        if matches:
            return matches[0]
    return None


def _save_mask(mods, camera: str, version: dict) -> dict:
    maskfile = version["maskfile"]
    path = MASKS / camera / maskfile
    image = None
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            mods["fetch_mask"](camera, maskfile, path)
        preview = _mask_preview(path)
        if preview is not None:
            image = f"masks/{camera}/{preview.name}"
    except Exception:
        image = None
    return {
        "file": maskfile,
        "start": version["start"],
        "end": version["end"],
        "image": image,
    }


def _mask_preview(path: Path) -> Path | None:
    preview = path.with_suffix(".png")
    if preview.exists() and path.exists() and preview.stat().st_mtime >= path.stat().st_mtime:
        return preview
    mask = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return None
    preview.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(preview), mask):
        return None
    return preview


def _distance_from_file(camera: str, version: dict | None) -> dict:
    blank = {"mask_fraction": None, "blobs": None, "distance": "not measured"}
    if version is None:
        return blank
    path = MASKS / camera / version["maskfile"]
    mask = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if mask is None:
        return blank
    inside = mask == 0
    fraction = float(inside.mean())
    blobs = int(cv2.connectedComponents(inside.astype(np.uint8))[0] - 1)
    if fraction >= 0.40 and blobs <= 4:
        label = "too close"
    elif fraction <= 0.08:
        label = "too far"
    else:
        label = "fine"
    return {"mask_fraction": round(fraction, 3), "blobs": blobs, "distance": label}


def _masks_for_year(versions: list[dict], year: int) -> list[dict]:
    return [
        item
        for item in versions
        if item["start"] <= f"{year}-12-31" and item["end"] >= f"{year}-01-01"
    ]


def _mask_for_year(versions: list[dict], year: int) -> dict | None:
    mid = f"{year}-07-01"
    covering = [item for item in versions if item["start"] <= mid <= item["end"]]
    if covering:
        return covering[-1]
    overlapping = _masks_for_year(versions, year)
    return overlapping[-1] if overlapping else None


def mask_image_path(image: str) -> Path:
    return IMAGES / image


def _points(frame, column: str) -> list[dict]:
    rows = []
    for record in frame.itertuples():
        value = getattr(record, column)
        if value is None or not np.isfinite(value):
            continue
        stamp = record.date
        rows.append({
            "doy": int(record.doy),
            "date": stamp.date().isoformat() if hasattr(stamp, "date") else str(stamp)[:10],
            "value": round(float(value), 4),
        })
    return rows


def _doy_date(year: int, doy) -> str | None:
    try:
        number = int(round(float(doy)))
    except (TypeError, ValueError):
        return None
    if number < 1 or number > 366:
        return None
    return (date(year, 1, 1) + timedelta(days=number - 1)).isoformat()


def _missing(series: str, phase: str, error: str) -> dict:
    return {
        "series": series,
        "phase": phase,
        "doy": None,
        "date": None,
        "image": None,
        "blur": None,
        "error": error,
    }


def _text_source(text: str):
    import io

    return io.StringIO(text)


def _safe(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in value)
