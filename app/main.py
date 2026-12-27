"""Local review site for the PhenoCam camera-year ranking."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.catalog import merge as merge_catalog
from app.catalog import photo_status, sites as catalog_sites, start_photos
from app.golden import YEARS, result_path, start as start_golden, status as golden_status
from app.layers import tiles as layer_tiles
from app.paths import ANNOTATIONS, FLAGS, GOLDEN_SAVED, IMAGES, SHOWCASE, WEIGHTS
from app.phases import curve_path
from app.prepare_data import data_ready
from app.scoring import DEFAULT_WEIGHTS, TAGS

STATIC = Path(__file__).resolve().parent / "static"
IMAGES.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="PhenoCam site ranking")
app.mount("/media", StaticFiles(directory=IMAGES), name="media")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

NO_STORE_PATHS = {"/", "/static/app.js", "/static/style.css"}


@app.middleware("http")
async def no_store_page_assets(request, call_next):
    response = await call_next(request)
    if request.url.path in NO_STORE_PATHS:
        response.headers["Cache-Control"] = "no-store"
    return response


class AnnotationBody(BaseModel):
    tags: list[str] = []
    note: str = ""
    angle: str | None = None
    distance: str | None = None
    clarity: str | None = None
    stability: str | None = None
    canopy: str | None = None
    forest: str | None = None
    mask_quality: str | None = None


class WeightsBody(BaseModel):
    base: int
    traits: dict


class YearsBody(BaseModel):
    years: list[int]


class ImportBody(BaseModel):
    sites: list[dict]


class FlagBody(BaseModel):
    site_id: str
    series: str
    phase: str
    clarity: str
    distance: str


def _read(path: Path) -> dict:
    if not path.exists():
        raise HTTPException(status_code=500, detail=f"Missing {path.name}. Run the import first.")
    return json.loads(path.read_text())


def _read_optional(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _write(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n")


def _require_local() -> None:
    if SHOWCASE:
        raise HTTPException(status_code=403, detail="This showcase site is read-only.")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/favicon.ico")
def favicon() -> FileResponse:
    return FileResponse(STATIC / "favicon.ico")


@app.get("/apple-touch-icon.png")
def apple_touch_icon() -> FileResponse:
    return FileResponse(STATIC / "apple-touch-icon.png")


@app.get("/api/health")
def health() -> dict:
    sites = _saved_sites() if GOLDEN_SAVED.exists() else []
    return {
        "ok": True,
        "showcase": SHOWCASE,
        "data_ready": data_ready(),
        "sites": len(sites),
    }


def _saved_sites() -> list[dict]:
    return catalog_sites()


@app.get("/api/state")
def state() -> dict:
    sites = _saved_sites()
    weights = _read_optional(WEIGHTS)
    return {
        "source": "golden" if sites else "empty",
        "sites": sites,
        "annotations": _read_optional(ANNOTATIONS) or {},
        "weights": weights,
        "defaults": DEFAULT_WEIGHTS,
        "tags": list(TAGS),
        "showcase": SHOWCASE,
    }


@app.get("/api/golden/status")
def golden_state() -> dict:
    return golden_status()


@app.post("/api/golden/run")
def golden_run(body: YearsBody) -> dict:
    _require_local()
    try:
        return start_golden(body.years)
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/golden/results")
def golden_results(year: int) -> dict:
    path = result_path(year)
    if year not in YEARS or not path.exists():
        raise HTTPException(status_code=404, detail="No results for that year yet.")
    return json.loads(path.read_text())


@app.get("/api/golden/layers")
def golden_layers(lat: float, lon: float, year: int) -> dict:
    if SHOWCASE:
        raise HTTPException(
            status_code=503,
            detail="Satellite layers are not drawn on the showcase site. The map still shows the camera locations.",
        )
    try:
        return layer_tiles(lat, lon, year)
    except Exception as error:  # noqa: BLE001 - the toolkit shows this sentence
        raise HTTPException(
            status_code=503,
            detail="Earth Engine is not signed in, so the water, urban, and NDVI layers could not be drawn. "
            "Run earthengine authenticate and set EE_PROJECT in the NOAA .env.",
        ) from error


@app.post("/api/catalog")
def catalog_import(body: ImportBody) -> dict:
    _require_local()
    try:
        return merge_catalog(body.sites)
    except (TypeError, ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/api/catalog/golden")
def catalog_golden(body: ImportBody) -> dict:
    _require_local()
    try:
        return merge_catalog(body.sites, fractions=True)
    except (TypeError, ValueError, KeyError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/api/photos/measure")
def photos_measure() -> dict:
    _require_local()
    try:
        return start_photos()
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/photos/status")
def photos_state() -> dict:
    return photo_status()


@app.get("/api/sites/{site_id}/phenology")
def site_phenology(site_id: str) -> dict:
    site = next((item for item in _saved_sites() if item["id"] == site_id), None)
    if site is None:
        raise HTTPException(status_code=404, detail="Unknown camera-year")
    path = curve_path(site_id)
    curves = json.loads(path.read_text()) if path.exists() else {"gcc": [], "ndvi": []}
    flags = [item for item in _flags() if item.get("site_id") == site_id]
    return {
        "id": site_id,
        "curves": curves,
        "phases": site.get("phases") or [],
        "blur": site.get("blur"),
        "blur_rel": site.get("blur_rel"),
        "blobs": site.get("blobs"),
        "distance": site.get("distance"),
        "mask_count": site.get("mask_count"),
        "masks": site.get("masks") or [],
        "photo_error": site.get("photo_error"),
        "flags": flags,
        "flag_count": len(_flags()),
    }


@app.get("/api/flags")
def list_flags() -> dict:
    flags = _flags()
    return {"flags": flags, "count": len(flags)}


@app.post("/api/flags")
def save_flag(body: FlagBody) -> dict:
    _require_local()
    known = {site["id"] for site in _saved_sites()}
    if body.site_id not in known:
        raise HTTPException(status_code=404, detail="Unknown camera-year")
    if body.series not in {"gcc", "ndvi"} or body.phase not in {"SOS", "MOS", "DOS", "EOS"}:
        raise HTTPException(status_code=400, detail="Unknown series or phase")
    if body.clarity not in {"sharp", "blurry"}:
        raise HTTPException(status_code=400, detail="Clarity must be sharp or blurry")
    if body.distance not in {"too close", "fine", "too far"}:
        raise HTTPException(status_code=400, detail="Distance must be too close, fine, or too far")
    site = next(item for item in _saved_sites() if item["id"] == body.site_id)
    phase = next(
        (item for item in site.get("phases") or [] if item.get("series") == body.series and item.get("phase") == body.phase),
        {},
    )
    record = {
        "site_id": body.site_id,
        "site": site.get("site"),
        "year": site.get("year"),
        "series": body.series,
        "phase": body.phase,
        "clarity": body.clarity,
        "distance": body.distance,
        "blur": phase.get("blur"),
        "blur_rel": phase.get("blur_rel"),
        "blobs": site.get("blobs"),
    }
    flags = [
        item
        for item in _flags()
        if not (item.get("site_id") == body.site_id and item.get("series") == body.series and item.get("phase") == body.phase)
    ]
    flags.append(record)
    _write(FLAGS, {"flags": flags})
    return {"flag": record, "count": len(flags)}


def _flags() -> list[dict]:
    payload = _read_optional(FLAGS) or {}
    return list(payload.get("flags") or [])


@app.post("/api/annotations/{site_id}")
def save_annotation(site_id: str, body: AnnotationBody) -> dict:
    _require_local()
    known = {site["id"] for site in _saved_sites()}
    if site_id not in known:
        raise HTTPException(status_code=404, detail="Unknown camera-year")
    unknown = [tag for tag in body.tags if tag not in TAGS]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown tags: {unknown}")
    review = {
        "angle": _choice(body.angle, {"top to down", "down to top", "side"}, "Angle"),
        "distance": _choice(body.distance, {"farther", "too close"}, "Distance"),
        "clarity": _choice(body.clarity, {"sharp", "blurry"}, "Clarity"),
        "stability": _choice(body.stability, {"fixed", "moved"}, "Camera stability"),
        "canopy": _choice(body.canopy, {"many crowns", "few crowns"}, "Canopy amount"),
        "forest": _choice(body.forest, {"deciduous", "evergreen", "mixed", "shrub", "grass"}, "Forest type"),
        "mask_quality": _choice(body.mask_quality, {"good", "fair", "bad"}, "Mask quality"),
    }
    annotations = _read_optional(ANNOTATIONS) or {}
    previous = annotations.get(site_id) or {}
    annotations[site_id] = {
        "tags": body.tags if body.tags else list(previous.get("tags") or []),
        "note": body.note,
        **review,
    }
    _write(ANNOTATIONS, annotations)
    return annotations[site_id]


def _choice(value: str | None, allowed: set[str], label: str) -> str | None:
    if value is None or value == "":
        return None
    if value not in allowed:
        raise HTTPException(status_code=400, detail=f"{label} must be one of: {', '.join(sorted(allowed))}")
    return value


@app.post("/api/weights")
def save_weights(body: WeightsBody) -> dict:
    _require_local()
    current = _read(WEIGHTS)
    unknown = [key for key in body.traits if key not in current["traits"]]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown traits: {unknown}")
    for key, spec in body.traits.items():
        points = spec.get("max_points")
        if not isinstance(points, (int, float)) or points < 0 or points > 40:
            raise HTTPException(status_code=400, detail=f"Bad weight for {key}")
        current["traits"][key]["max_points"] = points
    _write(WEIGHTS, current)
    return current
