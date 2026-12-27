# Phenology site ranking

A local website that finds golden PhenoCam sites for a chosen year and ranks that saved list. Nothing here trains a vision model.

## Run the website

From the `Code` folder, first time:

```bash
cd "Phenology-Site-Ranking"
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.import_seed
python -m app.features
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000.

After that, when the virtualenv and the seed data already exist:

```bash
cd "Phenology-Site-Ranking"
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Stop the server with Ctrl+C.

`import_seed` reads `notes.txt` from the sibling `NOAA-Phenology-Validation` checkout and copies those camera-year folders into `data/images/` (gitignored). Run it again only when the notes or the photos change. Re-running it keeps notes you have already saved. After a new import, run `python -m app.features` again before starting the site.

## Golden sites

The Golden tab finds the cameras. A camera is a PhenoCam region of interest, not a random sample. The run keeps every infrared camera whose NDVI series includes the chosen year, then measures NDVI CV, water, and urban at that camera’s latitude and longitude.

Pick one or more of 2023, 2024, and 2025 and run. The run calls PhenoCam, then Earth Engine, and can take a long time. The page stays open and names the check that is running. A year that has already finished is saved in `data/golden/2023.json`, `data/golden/2024.json`, or `data/golden/2025.json`. The next Run reads that file. Delete the file to run that year again. `data/golden/saved.json` is the shorter list Ranking uses.

Earth Engine has to be signed in before a run can finish the satellite screen:

```bash
earthengine authenticate
```

`EE_PROJECT` must be set in `NOAA-Phenology-Validation/.env`. The cutoffs are NDVI CV < 0.2, water < 10%, and non-vegetated (urban + bare) < 10%. A golden site also passed the NDVI-versus-GCC check, is in the USA, and has no other passing site within 4 km.

A run can cover 2023, 2024, and 2025 together. Download this list writes a CSV with `site, year, lat, lon, ndvi_cv, water_pct, urban_pct`. Water and urban are percent. There is no golden column. Ranking imports one or more of those files. If that site and year already have photo measurements in `data/golden/measurements.json`, the import loads those saved results.

After Measure photos, Ranking checks NDVI spin-up and GCC spin-up from the saved camera curves. A curve is spin-up when its start of season is the first day in that year's series. Import and page load do not run that check. Measure photos downloads one midday frame per imported camera and records Laplacian blur and the sky fraction of the top third.

Click a camera on the Golden map to open the layer toolkit. Hover a layer for the explanation. Water and urban are ESA WorldCover. NDVI CV draws summer Sentinel-2 greenness. Divergence is the NDVI-versus-GCC number, not a map color.

## Showcase site

The `showcase` branch is the public read-only copy. It serves the saved golden years, ranking, photos, and curves. Run, import, Measure photos, and review edits stay on the local site.

The photos and JSON live in `data/`, which git does not store. Pack that folder once:

```bash
sh scripts/pack_showcase_data.sh
```

That writes `showcase-data.tar.gz` (about 500 MB). The public archive is:

https://github.com/Kathy331/Phenology-Site-Ranking/releases/download/showcase-data/showcase-data.tar.gz

The Docker build downloads that archive into `/data`. The free Render plan can then serve the saved photos and ranking without a paid disk.

Local check of the same read-only site:

```bash
SHOWCASE=1 python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Docker, with the local `data/` folder mounted:

```bash
docker compose up --build
```

`render.yaml` is set up for a free Render web service on the `showcase` branch. The free plan sleeps after 15 minutes without visitors, then takes about a minute to wake. It has 512 MB of RAM and no persistent disk, which is enough for this read-only showcase because the photos are stored in the image.

## Photo score

`import_seed` and `features` still measure blur, sky fraction, mask area, and mask changes on the notes cameras. Ranking does not use that score. It uses the imported site file, ordered by NDVI CV.
