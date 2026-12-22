"""Imported site files, the spin-up check, and midday photo measurements.

The file the page imports and exports has seven columns and no golden flag:
site, year, lat, lon, ndvi_cv, water_pct, urban_pct.
water_pct and urban_pct are percent, matching the table.
"""

from __future__ import annotations

import csv
import json
import sys
import threading
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from app.gvf import cached_series
from app.paths import GOLDEN_SAVED, MEASUREMENTS, NOAA_ROOT
from app.phases import attach_scores, curve_path, mask_image_path, measure_masks, measure_site

MEASURE_KEYS = (
    "phases",
    "blur",
    "mask_fraction",
    "blobs",
    "distance",
    "photo_error",
    "image",
    "mask_count",
    "masks",
)

COLUMNS = ("site", "year", "lat", "lon", "ndvi_cv", "water_pct", "urban_pct")
SCORE_FILES = (
    NOAA_ROOT / "anomaly_pipeline" / "output" / "Satellite_GVF_timeseries_2023" / "scores.csv",
    NOAA_ROOT / "anomaly_pipeline" / "output" / "Satellite_GVF_timeseries_2024" / "scores.csv",
)
GVF_ROOT = NOAA_ROOT / "plotting_pipeline" / "input"

_lock = threading.Lock()
_photo = {
    "running": False,
    "phase": "idle",
    "message": "",
    "done": 0,
    "total": 0,
    "error": None,
}
_spin_cache: dict | None = None


def load() -> dict:
    if not GOLDEN_SAVED.exists():
        return {"sites": []}
    return json.loads(GOLDEN_SAVED.read_text())


def sites() -> list[dict]:
    rows = []
    index = spin_index()
    for site in load().get("sites") or []:
        rows.append(_with_spin(site, index))
    attach_scores(rows)
    return rows


def spin_index() -> dict[tuple[str, int], bool]:
    """True when that camera-year has GVF SOS on day 1."""
    global _spin_cache
    if _spin_cache is not None:
        return _spin_cache
    found: dict[tuple[str, int], bool] = {}
    for path in SCORE_FILES:
        if not path.exists():
            continue
        with path.open(newline="") as handle:
            for row in csv.DictReader(handle):
                roi = (row.get("roi") or "").strip()
                if not roi:
                    continue
                try:
                    year = int(float(row.get("year") or ""))
                    sos = float(row["gvf_sos"]) if row.get("gvf_sos") not in (None, "") else None
                except (TypeError, ValueError):
                    continue
                if year == 2025:
                    continue
                found[(roi, year)] = sos == 1.0
    _fill_spin_from_gvf(found)
    _fill_spin_from_cache(found)
    _spin_cache = found
    return found


def _fill_spin_from_gvf(found: dict[tuple[str, int], bool]) -> None:
    """Score camera-years that have a GVF series but no anomaly-score row."""
    if not GVF_ROOT.exists():
        return
    compute_phases = _compute_phases()
    for path in GVF_ROOT.rglob("*GVF*timeseries*.txt"):
        site = path.name.split(".ops_")[0]
        year = _gvf_year(path)
        if not site or year is None or year == 2025 or (site, year) in found:
            continue
        flag = _spin_from_series(path, year, compute_phases)
        if flag is None:
            continue
        found[(site, year)] = flag


def _fill_spin_from_cache(found: dict[tuple[str, int], bool]) -> None:
    """Use a sampled official GVF series when the camera-year is still open."""
    compute_phases = _compute_phases()
    for site in load().get("sites") or []:
        name = site.get("site") or site.get("name")
        year = int(site["year"])
        if not name:
            continue
        if year != 2025 and (name, year) in found:
            continue
        path = cached_series(name, year)
        if path is None:
            continue
        flag = _spin_from_series(path, year, compute_phases)
        if flag is None:
            continue
        found[(name, year)] = flag


def _gvf_year(path) -> int | None:
    for token in (path.parent.name, path.name):
        for year in (2023, 2024, 2025):
            if str(year) in token:
                return year
    return None


def _spin_from_series(path, year: int, compute_phases) -> bool | None:
    frame = pd.read_csv(path, header=None, names=["date", "gvf"], dtype={"date": str})
    frame["date"] = pd.to_datetime(frame["date"], format="%Y%m%d", errors="coerce")
    frame["gvf"] = pd.to_numeric(frame["gvf"], errors="coerce")
    frame = frame.dropna(subset=["date", "gvf"])
    year_gvf = frame.loc[frame["date"].dt.year == year]
    if len(year_gvf) < 10:
        return None
    phases = compute_phases(year_gvf["date"].dt.day_of_year.to_numpy(), year_gvf["gvf"].to_numpy())
    sos = phases.get("SOS") if isinstance(phases, dict) else None
    if sos is None or (isinstance(sos, float) and np.isnan(sos)):
        return False
    return float(sos) == 1.0


def _compute_phases():
    root = str(NOAA_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from shared.PhenoloDates import compute_phases

    return compute_phases


def normalize(raw: dict, *, fractions: bool = False) -> dict:
    """Turn one imported row into the stored site. CSV water and urban arrive as percent."""
    site = str(raw.get("site") or raw.get("name") or "").strip()
    if not site:
        raise ValueError("A row is missing the site name.")
    year = int(float(raw["year"]))
    lat = float(raw["lat"])
    lon = float(raw.get("lon", raw.get("long")))
    cv = float(raw.get("ndvi_cv", raw.get("cv_ndvi")))
    water = float(raw.get("water_pct"))
    urban = float(raw.get("urban_pct"))
    if not fractions:
        water /= 100.0
        urban /= 100.0
    return {
        "id": f"{site}-{year}",
        "name": site,
        "site": site,
        "year": year,
        "lat": lat,
        "lon": lon,
        "cv_ndvi": cv,
        "water_pct": water,
        "urban_pct": urban,
        "divergence": raw.get("divergence"),
    }


def merge(incoming: list[dict], *, fractions: bool = False, replace: bool = False) -> dict:
    """Add rows to the saved list. The same site and year replaces the older row."""
    current = {} if replace else {site["id"]: site for site in load().get("sites") or []}
    previous_rows = {site["id"]: site for site in load().get("sites") or []}
    index = spin_index()
    saved = measurement_index()
    loaded = 0
    for raw in incoming:
        site = normalize(raw, fractions=fractions)
        previous = previous_rows.get(site["id"], {})
        for key, value in previous.items():
            if key not in site or site[key] is None:
                site[key] = value
        if _restore_measurement(site, saved.get(site["id"])):
            loaded += 1
        current[site["id"]] = _with_spin(site, index)
    payload = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "sites": sorted(current.values(), key=lambda site: (site["site"], site["year"])),
    }
    GOLDEN_SAVED.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_SAVED.write_text(json.dumps(payload, indent=2) + "\n")
    payload["loaded"] = loaded
    return payload


def _with_spin(site: dict, index: dict) -> dict:
    key = (site.get("site") or site.get("name"), int(site["year"]))
    if key not in index:
        site["spin_up"] = None
    else:
        site["spin_up"] = bool(index[key])
    return site


def photo_status() -> dict:
    with _lock:
        return dict(_photo)


def start_photos() -> dict:
    rows = sites()
    if not rows:
        raise ValueError("Import a site file before measuring photos.")
    with _lock:
        if _photo["running"]:
            raise RuntimeError("Photo measurement is already running.")
        _photo.update(running=True, phase="photos", message="Measuring midday photos.", done=0, total=len(rows), error=None)
    threading.Thread(target=_measure_all, args=(rows,), daemon=True).start()
    return photo_status()


def _measure_all(rows: list[dict]) -> None:
    try:
        stored = {site["id"]: site for site in load().get("sites") or []}
        total = len(rows)
        for index, site in enumerate(rows, start=1):
            _photo_set(done=index - 1, total=total, message=f"Measuring {site['site']} {site['year']}.")
            saved = measurement_index().get(site["id"])
            current = stored.get(site["id"], site)
            working = dict(current)
            if saved:
                for key in MEASURE_KEYS:
                    if key in saved:
                        working[key] = saved.get(key)
            if _measurement_ready(working):
                measured = {key: working.get(key) for key in MEASURE_KEYS}
                _photo_set(message=f"Loaded {site['site']} {site['year']} from the saved file.")
            elif _photos_ready(working):
                try:
                    measured = {key: working.get(key) for key in MEASURE_KEYS}
                    measured.update(measure_masks(working, lambda message: _photo_set(message=message)))
                except Exception as error:  # noqa: BLE001 - one camera must not stop the rest
                    measured = {key: working.get(key) for key in MEASURE_KEYS}
                    measured["photo_error"] = working.get("photo_error") or str(error)
            else:
                try:
                    measured = measure_site(site, lambda message: _photo_set(message=message))
                except Exception as error:  # noqa: BLE001 - one camera must not stop the rest
                    measured = {"photo_error": str(error)}
            current.update(measured)
            if current.get("phases") or current.get("masks") is not None:
                _store_measurement(current)
            stored[site["id"]] = current
            _write_sites(list(stored.values()))
            _photo_set(done=index, total=total)
        _photo_set(running=False, phase="done", message=f"Measured {total} site-years.", error=None)
    except Exception as error:  # noqa: BLE001
        _photo_set(running=False, phase="error", message=str(error), error=str(error))


def _write_sites(rows: list[dict]) -> None:
    payload = load()
    payload["sites"] = rows
    payload["saved_at"] = datetime.now(timezone.utc).isoformat()
    GOLDEN_SAVED.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_SAVED.write_text(json.dumps(payload, indent=2) + "\n")


def measurement_index() -> dict:
    """Saved photo measurements, keyed by site-year. Backfilled from the current list."""
    payload = {"sites": {}}
    if MEASUREMENTS.exists():
        payload = json.loads(MEASUREMENTS.read_text())
    sites = payload.setdefault("sites", {})
    changed = False
    for site in load().get("sites") or []:
        if site.get("phases") and site["id"] not in sites:
            sites[site["id"]] = {key: site.get(key) for key in MEASURE_KEYS}
            changed = True
    if changed or not MEASUREMENTS.exists():
        MEASUREMENTS.parent.mkdir(parents=True, exist_ok=True)
        MEASUREMENTS.write_text(json.dumps(payload, indent=2) + "\n")
    return sites


def _store_measurement(site: dict) -> None:
    payload = {"sites": measurement_index()}
    payload["sites"][site["id"]] = {key: site.get(key) for key in MEASURE_KEYS}
    MEASUREMENTS.write_text(json.dumps(payload, indent=2) + "\n")


def _restore_measurement(site: dict, saved: dict | None) -> bool:
    if not saved:
        return False
    restored = False
    for key in MEASURE_KEYS:
        if key in saved:
            site[key] = saved.get(key)
            restored = True
    return restored and _photos_ready(saved)


def _measurement_ready(saved: dict | None) -> bool:
    return _photos_ready(saved) and _masks_ready(saved)


def _photos_ready(saved: dict | None) -> bool:
    if not saved or not saved.get("phases"):
        return False
    if not curve_path_exists(saved):
        return False
    return any(item.get("image") for item in saved["phases"])


def _masks_ready(saved: dict | None) -> bool:
    if not saved or saved.get("mask_count") is None:
        return False
    masks = saved.get("masks")
    if not isinstance(masks, list) or saved.get("mask_count") != len(masks):
        return False
    for item in masks:
        image = item.get("image")
        if not image or not mask_image_path(image).exists():
            return False
    return True


def curve_path_exists(saved: dict) -> bool:
    site_id = None
    for item in saved.get("phases") or []:
        image = item.get("image") or ""
        if image.startswith("imported/"):
            site_id = image.split("/")[1]
            break
    if not site_id:
        return False
    return curve_path(site_id).exists()


def _photo_set(**kwargs) -> None:
    with _lock:
        _photo.update(kwargs)
