"""Sample official VIIRS GVF grids and cache one series per camera-year.

The ranking spin-up check needs a daily GVF series. Local NOAA text files cover
many 2023 and 2024 cameras. Missing camera-years are filled from the SNPP
regional 1 km weekly composite, which is published every day. Each value is the
nearest grid cell, stored as the same 0-100 integer the NOAA text files use.
The series date is the composite start date in the file name.
"""

from __future__ import annotations

import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from app.paths import GOLDEN_SAVED, GVF_SERIES, GVF_TMP

AZURE = "https://jpss.blob.core.windows.net/snpp"
START_RE = re.compile(r"_s(\d{8})_e(\d{8})_")
REG_LAT = (-7.5, 90.0)
REG_LON = (-230.0, 30.0)


def series_path(site: str, year: int) -> Path:
    return GVF_SERIES / f"{site}_{year}.txt"


def cached_series(site: str, year: int) -> Path | None:
    path = series_path(site, year)
    return path if path.exists() else None


def in_regional_grid(lat: float, lon: float) -> bool:
    return REG_LAT[0] <= lat <= REG_LAT[1] and REG_LON[0] <= lon <= REG_LON[1]


def fill_ranking_years(years: tuple[int, ...] = (2025,)) -> dict:
    """Download official regional grids and write missing ranking series."""
    sites = _ranking_sites()
    GVF_SERIES.mkdir(parents=True, exist_ok=True)
    GVF_TMP.mkdir(parents=True, exist_ok=True)
    written = 0
    for year in years:
        needed = [site for site in sites if int(site["year"]) == year and cached_series(site["site"], year) is None]
        if not needed:
            continue
        outside = [site["site"] for site in needed if not in_regional_grid(float(site["lat"]), float(site["lon"]))]
        if outside:
            raise RuntimeError("These cameras sit outside the regional GVF grid: " + ", ".join(outside))
        samples = _sample_year(year, needed)
        for site in needed:
            rows = samples.get(site["site"]) or []
            if len(rows) < 10:
                continue
            _write_series(series_path(site["site"], year), rows)
            written += 1
    return {"written": written}


def _ranking_sites() -> list[dict]:
    if not GOLDEN_SAVED.exists():
        return []
    return json.loads(GOLDEN_SAVED.read_text()).get("sites") or []


def _sample_year(year: int, sites: list[dict]) -> dict[str, list[tuple[str, int]]]:
    blobs = _year_blobs(year)
    print(f"{year}: {len(blobs)} regional grids, {len(sites)} cameras", flush=True)
    collected = {site["site"]: {} for site in sites}
    workers = min(4, max(1, len(blobs)))
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_sample_blob, blob, sites): blob for blob in blobs}
        for future in as_completed(futures):
            blob = futures[future]
            start, values = future.result()
            for site, value in values.items():
                if value is not None:
                    collected[site][start] = value
            done += 1
            if done == 1 or done % 20 == 0 or done == len(blobs):
                print(f"{year}: sampled {done}/{len(blobs)} ({blob})", flush=True)
    return {
        site: sorted(days.items())
        for site, days in collected.items()
    }


def _year_blobs(year: int) -> list[str]:
    start = date(year, 1, 1)
    end = date(year + 1, 1, 10)
    found = []
    day = start
    while day <= end:
        prefix = f"GVF_REG/{day:%Y/%m/%d}/"
        for name in _list_blobs(prefix):
            match = START_RE.search(name)
            if match and match.group(1).startswith(str(year)):
                found.append(name)
        day += timedelta(days=1)
    # One file per composite start date.
    unique = {}
    for name in found:
        unique[START_RE.search(name).group(1)] = name
    return [unique[key] for key in sorted(unique)]


def _list_blobs(prefix: str) -> list[str]:
    names = []
    marker = ""
    while True:
        url = f"{AZURE}?restype=container&comp=list&prefix={prefix}&maxresults=100"
        if marker:
            url += f"&marker={marker}"
        with urllib.request.urlopen(url, timeout=60) as response:
            root = ET.fromstring(response.read())
        ns = ""
        if root.tag.startswith("{"):
            ns = root.tag.split("}")[0] + "}"
        for blob in root.findall(f"{ns}Blobs/{ns}Blob"):
            name = blob.findtext(f"{ns}Name")
            if name:
                names.append(name)
        marker = root.findtext(f"{ns}NextMarker") or ""
        if not marker:
            break
    return names


def _sample_blob(blob: str, sites: list[dict]) -> tuple[str, dict[str, int | None]]:
    match = START_RE.search(blob)
    start = match.group(1)
    dest = GVF_TMP / Path(blob).name
    try:
        urllib.request.urlretrieve(f"{AZURE}/{blob}", dest)
        values = _sample_file(dest, sites)
    finally:
        if dest.exists():
            dest.unlink()
    return start, values


def _sample_file(path: Path, sites: list[dict]) -> dict[str, int | None]:
    dataset = Dataset(path)
    try:
        lats = np.array(dataset.variables["latitude"][:])
        lons = np.array(dataset.variables["longitude"][:])
        grid = dataset.variables["gvf_1km"]
        values = {}
        for site in sites:
            lat = float(site["lat"])
            lon = float(site["lon"])
            row = int(np.argmin(np.abs(lats - lat)))
            col = int(np.argmin(np.abs(lons - lon)))
            raw = float(grid[row, col])
            if not np.isfinite(raw) or raw < 0:
                values[site["site"]] = None
            else:
                values[site["site"]] = int(round(raw * 100))
        return values
    finally:
        dataset.close()


def _write_series(path: Path, rows: list[tuple[str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{day},{value}\n" for day, value in rows))


if __name__ == "__main__":
    print(fill_ranking_years())
