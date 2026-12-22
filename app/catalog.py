"""Imported site files and midday photo measurements.

The file the page imports and exports has seven columns and no golden flag:
site, year, lat, lon, ndvi_cv, water_pct, urban_pct.
water_pct and urban_pct are percent, matching the table.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone

from app.paths import GOLDEN_SAVED, MEASUREMENTS
from app.phases import attach_scores, curve_path, mask_image_path, measure_masks, measure_site, spin_flags

MEASURE_KEYS = (
    "phases",
    "blur",
    "blobs",
    "distance",
    "photo_error",
    "image",
    "mask_count",
    "masks",
    "ndvi_spin_up",
    "gcc_spin_up",
)

COLUMNS = ("site", "year", "lat", "lon", "ndvi_cv", "water_pct", "urban_pct")

_lock = threading.Lock()
_photo = {
    "running": False,
    "phase": "idle",
    "message": "",
    "done": 0,
    "total": 0,
    "error": None,
}


def load() -> dict:
    if not GOLDEN_SAVED.exists():
        return {"sites": []}
    return json.loads(GOLDEN_SAVED.read_text())


def sites() -> list[dict]:
    rows = [dict(site) for site in load().get("sites") or []]
    for row in rows:
        row.pop("mask_fraction", None)
    attach_scores(rows)
    return rows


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
        current[site["id"]] = site
    payload = {
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "sites": sorted(current.values(), key=lambda site: (site["site"], site["year"])),
    }
    GOLDEN_SAVED.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_SAVED.write_text(json.dumps(payload, indent=2) + "\n")
    payload["loaded"] = loaded
    return payload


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
            measured.update(spin_flags(site["id"]))
            current.update(measured)
            current.pop("mask_fraction", None)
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
