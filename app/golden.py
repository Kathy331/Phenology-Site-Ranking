"""Re-run the NOAA uniformity screens for one year and mark golden sites.

The NOAA checkout is imported, not modified. Thresholds are the loose Full_loose
cutoffs (NDVI CV < 0.2, water < 10%, non-vegetated < 10%), not the stricter
defaults in uniformity_pipeline/config.py.
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from app.paths import GOLDEN_DIR, GOLDEN_SAVED, NOAA_ROOT

YEARS = (2023, 2024, 2025)
CV_MAX = 0.2
WATER_MAX = 0.1
NONVEG_MAX = 0.1

EXAMPLE = {
    "label": "Finished 2023/2024 loose run",
    "evaluated": 1281,
    "passed": 320,
    "golden_site_years": 46,
    "shared_places": 12,
    "distinct_sites": 40,
}

_lock = threading.Lock()
_thread: threading.Thread | None = None
_status = {
    "running": False,
    "year": None,
    "phase": "idle",
    "message": "",
    "done": 0,
    "total": 0,
    "error": None,
    "years": [],
    "cached": [],
    "pending": [],
}
_mods = None


def result_path(year: int):
    return GOLDEN_DIR / f"{year}.json"


def status() -> dict:
    with _lock:
        payload = dict(_status)
    payload["available"] = [year for year in YEARS if result_path(year).exists()]
    payload["saved_year"] = _saved_year()
    payload["example"] = EXAMPLE
    payload["thresholds"] = {
        "cv_max": CV_MAX,
        "water_max": WATER_MAX,
        "nonveg_max": NONVEG_MAX,
    }
    return payload


def start(years: list[int]) -> dict:
    global _thread
    chosen: list[int] = []
    for year in years:
        year = int(year)
        if year not in YEARS:
            raise ValueError("Years must be 2023, 2024, or 2025.")
        if year not in chosen:
            chosen.append(year)
    if not chosen:
        raise ValueError("Choose at least one year.")
    cached = [year for year in chosen if result_path(year).exists()]
    missing = [year for year in chosen if year not in cached]
    with _lock:
        if _status["running"]:
            raise RuntimeError("A year run is already going.")
        if not missing:
            _status.update(
                running=False,
                year=chosen[-1],
                years=chosen,
                cached=cached,
                pending=[],
                phase="done",
                message=f"Loaded {', '.join(str(year) for year in cached)} from the saved file.",
                done=0,
                total=0,
                error=None,
            )
        else:
            _status.update(
                running=True,
                year=missing[0],
                years=chosen,
                cached=cached,
                pending=missing,
                phase="list",
                message=f"{missing[0]}: listing PhenoCam cameras with NDVI for this year.",
                done=0,
                total=0,
                error=None,
            )
    if not missing:
        return status()
    _thread = threading.Thread(target=_run_years, args=(missing, chosen), name="golden-years", daemon=True)
    _thread.start()
    return status()


def _run_years(years: list[int], shown: list[int]) -> None:
    try:
        for year in years:
            _run(year)
        _set(
            running=False,
            phase="done",
            year=shown[-1],
            years=list(shown),
            pending=[],
            message=f"Finished {', '.join(str(year) for year in shown)}.",
            error=None,
        )
    except Exception:
        _set(running=False)


def save(year: int) -> dict:
    path = result_path(year)
    if not path.exists():
        raise FileNotFoundError(path)
    data = json.loads(path.read_text())
    golden = [site for site in data.get("sites", []) if site.get("golden")]
    payload = {
        "year": year,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "thresholds": data.get("thresholds"),
        "counts": {"golden": len(golden)},
        "sites": golden,
    }
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    GOLDEN_SAVED.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def _saved_year():
    if not GOLDEN_SAVED.exists():
        return None
    try:
        return json.loads(GOLDEN_SAVED.read_text()).get("year")
    except (OSError, json.JSONDecodeError):
        return None


def _set(**kwargs) -> None:
    with _lock:
        _status.update(kwargs)


def _num(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _modules():
    global _mods
    if _mods is not None:
        return _mods
    if not NOAA_ROOT.is_dir():
        raise RuntimeError(f"NOAA checkout not found at {NOAA_ROOT}.")
    try:
        from dotenv import load_dotenv
    except ImportError as error:
        raise RuntimeError(
            "python-dotenv is not installed. Install the ranking requirements in the virtualenv."
        ) from error
    load_dotenv(NOAA_ROOT / ".env")
    os.environ["CV_MAX"] = str(CV_MAX)
    os.environ["WATER_MAX"] = str(WATER_MAX)
    os.environ["NONVEG_MAX"] = str(NONVEG_MAX)
    root = str(NOAA_ROOT)
    pipe = str(NOAA_ROOT / "uniformity_pipeline")
    if root not in sys.path:
        sys.path.insert(0, root)
    if pipe not in sys.path:
        sys.path.insert(0, pipe)
    try:
        import ee
        import config
        import gee_uniformity as gee
        import make_site_map
        import step1_spatial_uniformity as step1
        from shared.DynamicTimeWrap import _jsonable, site_agreement_score
        from shared.PhenoloDates import compute_phases
        from shared.phenocam_api import fetch_ndvi_3day_for_roi, list_rois, load_timeseries
    except ImportError as error:
        raise RuntimeError(
            f"A required package is missing ({error}). Install the ranking requirements in the virtualenv."
        ) from error
    _mods = {
        "ee": ee,
        "config": config,
        "gee": gee,
        "map": make_site_map,
        "step1": step1,
        "jsonable": _jsonable,
        "score": site_agreement_score,
        "phases": compute_phases,
        "fetch": fetch_ndvi_3day_for_roi,
        "list_rois": list_rois,
        "load_timeseries": load_timeseries,
    }
    return _mods


def _init_ee(mods) -> None:
    config = mods["config"]
    if not config.EE_PROJECT:
        raise RuntimeError(
            "Earth Engine is not signed in. Run earthengine authenticate, and set EE_PROJECT in the NOAA .env."
        )
    try:
        mods["ee"].Initialize(project=config.EE_PROJECT)
    except Exception as error:
        raise RuntimeError(
            "Earth Engine is not signed in. Run earthengine authenticate, and set EE_PROJECT in the NOAA .env."
        ) from error
    mods["gee"]._initialized = True


def _load_roi(mods, roi):
    try:
        frame = mods["load_timeseries"](mods["fetch"](roi))
        years = {int(value) for value in frame["year"].dropna().unique()}
        return frame, years, None
    except Exception as error:  # noqa: BLE001 - one camera must not stop the year
        return None, set(), str(error)


def _score_roi(mods, roi, frame, year):
    scores = mods["jsonable"](mods["score"](frame, year))
    year_df = frame.loc[frame["year"] == year]
    phases = mods["phases"](year_df["doy"].values, year_df["ndvi_90"].values)
    mos = _num(phases.get("MOS")) if isinstance(phases, dict) else None
    dos = _num(phases.get("DOS")) if isinstance(phases, dict) else None
    return scores, mos, dos


def _blank(roi, year, status_text):
    return {
        "id": f"{roi['roi_name']}-{year}",
        "name": roi["roi_name"],
        "site": roi["roi_name"],
        "year": year,
        "lat": _num(roi.get("lat")),
        "lon": _num(roi.get("lon")),
        "usa": False,
        "cv_ndvi": None,
        "water_pct": None,
        "bare_pct": None,
        "urban_pct": None,
        "nonveg_pct": None,
        "divergence": None,
        "phenophase_gap_days": None,
        "dtw_per_step": None,
        "spatial_passed": False,
        "passed": False,
        "golden": False,
        "isolated": False,
        "same_place": False,
        "status": status_text,
    }


def _from_spatial(roi, year, scores, spatial):
    row = _blank(roi, year, spatial.get("status") or "ok")
    row["cv_ndvi"] = spatial.get("cv_ndvi")
    row["water_pct"] = spatial.get("water_pct")
    row["bare_pct"] = spatial.get("bare_pct")
    row["urban_pct"] = spatial.get("urban_pct")
    row["nonveg_pct"] = spatial.get("nonveg_pct")
    row["divergence"] = scores.get("divergence_score")
    row["phenophase_gap_days"] = scores.get("phenophase_gap_days")
    row["dtw_per_step"] = scores.get("dtw_per_step")
    row["spatial_passed"] = bool(spatial.get("passed"))
    row["passed"] = bool(row["spatial_passed"] and row["divergence"] is not None)
    return row


def mark_golden(sites: list[dict], close_km: float, in_usa) -> list[dict]:
    """USA sites that passed both screens and have no other passer within close_km."""
    for site in sites:
        lat, lon = site.get("lat"), site.get("lon")
        site["usa"] = bool(lat is not None and lon is not None and in_usa(lat, lon))
        site["isolated"] = False
        site["golden"] = False
        site["same_place"] = False

    keys = [
        (round(site["lat"], 4), round(site["lon"], 4))
        for site in sites
        if site.get("lat") is not None and site.get("lon") is not None
    ]
    counts = Counter(keys)
    for site in sites:
        if site.get("lat") is None or site.get("lon") is None:
            continue
        site["same_place"] = counts[(round(site["lat"], 4), round(site["lon"], 4))] > 1

    passed = [site for site in sites if site.get("passed")]
    for site in passed:
        if site.get("lat") is None or site.get("lon") is None:
            continue
        here = (site["lat"], site["lon"])
        neighbor = False
        for other in passed:
            if other is site or other.get("lat") is None or other.get("lon") is None:
                continue
            if _haversine_km(here, (other["lat"], other["lon"])) < close_km:
                neighbor = True
                break
        site["isolated"] = not neighbor
        site["golden"] = bool(site["usa"] and site["isolated"])
    return sites


def _haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    radius_km = 6371.0
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * radius_km * math.asin(math.sqrt(min(1.0, value)))


def _run(year: int) -> None:
    try:
        mods = _modules()
        list_message = f"{year}: listing PhenoCam cameras with NDVI for this year."
        _set(phase="list", message=list_message, done=0, total=0)
        rois = [roi for roi in mods["list_rois"]() if roi.get("ir_flag")]
        total = len(rois)
        _set(total=total, done=0, message=list_message)
        keepers = []
        failed = 0
        done = 0
        with ThreadPoolExecutor(max_workers=20) as executor:
            futures = {executor.submit(_load_roi, mods, roi): roi for roi in rois}
            for future in as_completed(futures):
                done += 1
                frame, years, error = future.result()
                if error or frame is None:
                    failed += 1
                elif year in years:
                    keepers.append((futures[future], frame))
                if done % 5 == 0 or done == total:
                    _set(done=done, total=total, message=list_message)

        score_message = f"{year}: scoring NDVI against GCC. This is the agreement check."
        _set(phase="score", message=score_message, done=0, total=len(keepers))
        scored = []
        for index, (roi, frame) in enumerate(keepers, start=1):
            try:
                scores, mos, dos = _score_roi(mods, roi, frame, year)
            except Exception as error:  # noqa: BLE001
                scored.append({"roi": roi, "error": _blank(roi, year, f"score_error: {error}")})
            else:
                scored.append({"roi": roi, "scores": scores, "mos": mos, "dos": dos})
            if index % 10 == 0 or index == len(keepers):
                _set(done=index, total=len(keepers), message=score_message)

        spatial_message = f"{year}: checking the summer satellite box: NDVI CV, water, and non-vegetated cover."
        _set(phase="spatial", message=spatial_message, done=0, total=len(scored))
        step1 = mods["step1"]
        sites = []
        pending = []
        for item in scored:
            roi = item["roi"]
            if "error" in item:
                sites.append(item["error"])
                continue
            scores = item["scores"]
            lat, lon = _num(roi.get("lat")), _num(roi.get("lon"))
            if lat is None or lon is None:
                row = _blank(roi, year, "missing_latlon")
                row["divergence"] = scores.get("divergence_score")
                sites.append(row)
                continue
            pending.append(
                (
                    roi,
                    scores,
                    {
                        "name": roi["roi_name"],
                        "lat": lat,
                        "lon": lon,
                        "year": year,
                        "mos": item["mos"],
                        "dos": item["dos"],
                    },
                )
            )

        spatial_total = len(scored)
        finished = len(sites)
        _set(done=finished, total=spatial_total, message=spatial_message)
        if pending:
            _init_ee(mods)
        with ThreadPoolExecutor(max_workers=mods["config"].STEP1_WORKERS) as executor:
            futures = {
                executor.submit(step1.evaluate_site, entry): (roi, scores)
                for roi, scores, entry in pending
            }
            for future in as_completed(futures):
                roi, scores = futures[future]
                try:
                    spatial = future.result()
                except Exception as error:  # noqa: BLE001
                    row = _blank(roi, year, f"spatial_error: {error}")
                    row["divergence"] = scores.get("divergence_score")
                    sites.append(row)
                else:
                    sites.append(_from_spatial(roi, year, scores, spatial))
                finished += 1
                if finished % 5 == 0 or finished == spatial_total:
                    _set(done=finished, total=spatial_total, message=spatial_message)

        mark_message = f"{year}: marking golden sites: in the USA, and no other passing site within 4 km."
        _set(phase="golden", message=mark_message, done=0, total=len(sites))
        mark_golden(sites, mods["map"].CLOSE_KM, mods["map"]._is_in_usa)
        sites.sort(key=lambda site: (site.get("divergence") is None, site.get("divergence") or 0, site["name"]))
        passed = [site for site in sites if site["passed"]]
        golden = [site for site in sites if site["golden"]]
        payload = {
            "year": year,
            "thresholds": {
                "cv_max": CV_MAX,
                "water_max": WATER_MAX,
                "nonveg_max": NONVEG_MAX,
                "close_km": mods["map"].CLOSE_KM,
            },
            "example": EXAMPLE,
            "counts": {
                "ir_cameras": total,
                "failed_downloads": failed,
                "with_year": len(keepers),
                "both_passed": len(passed),
                "golden": len(golden),
            },
            "sites": sites,
        }
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        result_path(year).write_text(json.dumps(payload, indent=2) + "\n")
        _set(
            phase="next",
            message=f"{year} finished. {len(passed)} passed both screens. {len(golden)} are golden.",
            done=len(sites),
            total=len(sites),
            error=None,
        )
    except Exception as error:  # noqa: BLE001 - the panel has to show the failure
        _set(running=False, phase="error", message=str(error), error=str(error))
        raise
