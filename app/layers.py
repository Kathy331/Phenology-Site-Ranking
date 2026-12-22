"""Map tiles for one camera: water, urban, and summer NDVI.

Divergence is not a map. It is one number for the camera-year, explained in the page.
Tiles need Earth Engine. The water and urban maps are ESA WorldCover, a 2020–2021
classification, not a photo from the chosen year.
"""

from __future__ import annotations

from datetime import date, timedelta

_cache: dict[tuple, dict] = {}


def tiles(lat: float, lon: float, year: int) -> dict:
    key = (round(lat, 3), round(lon, 3), int(year))
    if key in _cache:
        return _cache[key]
    from app.golden import _init_ee, _modules

    mods = _modules()
    _init_ee(mods)
    ee = mods["ee"]
    point = ee.Geometry.Point([lon, lat])
    summer = date(year, 1, 1) + timedelta(days=(196 if lat >= 0 else 15) - 1)
    start = (summer - timedelta(days=30)).isoformat()
    end = (summer + timedelta(days=31)).isoformat()
    worldcover = ee.ImageCollection("ESA/WorldCover/v200").first().select("Map")
    water = worldcover.eq(80).selfMask().visualize(palette=["1f5fa8"])
    urban = worldcover.eq(50).selfMask().visualize(palette=["b4701c"])
    ndvi = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(point)
        .filterDate(start, end)
        .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 5))
        .median()
        .normalizedDifference(["B8", "B4"])
        .visualize(min=0, max=0.8, palette=["f7f4ee", "8fbf7a", "2f7a3f"])
    )
    payload = {
        "water": _url(water),
        "urban": _url(urban),
        "ndvi": _url(ndvi),
        "summer_window": [start, end],
    }
    _cache[key] = payload
    return payload


def _url(image) -> str:
    info = image.getMapId()
    fetcher = info.get("tile_fetcher")
    if fetcher is not None:
        return fetcher.url_format
    return info["tile_url"]
