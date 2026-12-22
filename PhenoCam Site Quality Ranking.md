# Ranking PhenoCam sites by how much to trust them

An automated pipeline that scores every camera site-year from best to worst, so phenology measured from the ground can be compared fairly with satellite phenology.

Python OpenCV SegFormer / SAM2 PhenoAI NLCD + WorldCover Deciduous broadleaf first

Why site quality matters: a noisy or badly framed camera shifts the green-up curve, and that error looks like a satellite problem.

## How it works

Each site-year is keyed by ROI and year, so deciduous broadleaf sites come first and other vegetation types can be added later.

1. ### Score existing data

   Spatial uniformity, spin-up, mask history and missing images.
2. ### Add computer vision

   Blur, sky and vegetation fractions, and camera movement between images.
3. ### Check the landscape

   Satellite land cover at each site’s latitude and longitude.
4. ### Compare phenology

   Lag and compression flags, with box plots by quality tier.

## Scoring traits

Good traits add points and bad traits subtract them. Every weight lives in one config file, and the final step checks which traits actually separate good sites from bad ones.

| Trait |  | Signal | Tool |
| --- | --- | --- | --- |
| Spatial uniformity | + | NDVI CV under 0.2, water under 10%, urban plus bare under 10% | Existing scores |
| Surrounding cover | + − | High tree cover; penalize grass, shrub or crop mix | NLCD, WorldCover |
| Spin-up | − | gvf_sos equals 1, hard penalty and exclusion | Existing scores |
| Mask changes | − | More than 2 mask versions in a year | Mask history |
| Missing midday photos | − | Rate of missing images | Missing-images CSV |
| Image blur | − | Low median Laplacian variance on 5 to 10 midday frames | OpenCV |
| View angle | − | Sky fraction very high, or almost none with a tiny mask | HSV, CLIP / DINOv2 |
| Distance | − | Very large mask with few canopy blobs | ROI area, blob count |
| Camera stability | − | Shift or rotation between early and late season frames | ORB + RANSAC, ECC |

## Why a site ranks where it does

The planned explorer: pick a site-year, see each trait add or subtract points, and read the evidence behind every step.

Sample data for layout only, not results

(actually no need to pick the sample site from 2019, just use the ones from the notes from anomaly pipeline, phenology db notes.txt)
1. 1 sample-site-A 2019 71
2. 2 sample-site-B 2021 64
3. 3 sample-site-C 2018 57
4. 4 sample-site-D 2020 47
5. 5 sample-site-E 2017 34
6. 6 sample-site-F 2022 19
7. 7 sample-site-G 2019 -6

### sample-site-A 2019, rank 1 of 7

Base score

50 Spatial uniformity

+14 Surrounding cover

+12 Spin-up

0 Mask changes

−2 Missing photos

−1 Blur

−1 View angle

0 Distance

0 Camera stability

−1 Final score

71

Biggest drag: mask changes (−2).

Segmentation: vegetation 78%, sky 14%, ground 8%

**0.6 px** Camera shift, early to late season

**1** Mask versions in the year

**1.2%** Missing midday photos

**212** Median Laplacian variance (blur)

**96%** Tree cover around the site

**88%** ROI uniformity score

## Roadmap

Tick items off as the work happens. Progress saves in this browser.

**0 of 33 done**

### 1. Baseline score from existing data

0 of 5

- [ ] Create one config file for all weights and thresholds
- [ ] Pull in uniformity, spin-up, mask history and missing images per site-year
- [ ] Add detection for mask changes per year
- [ ] Add detection for missing midday photos
- [ ] Build the first-pass ranking for deciduous broadleaf sites

### 2. Pilot test of CV features

0 of 8

- [ ] Pick 5 to 10 sites, mixing good and bad (farmsouth, witnesstree, huyck, snodgrass, hubbardbrook)
- [ ] Download 5 to 10 midday images per site-year
- [ ] Test PhenoAI and check its pretrained labels
- [ ] Compare PhenoAI against one generic segmenter such as SegFormer
- [ ] Compute vegetation, sky and ground percent and canopy blob count
- [ ] Compute blur, brightness and contrast
- [ ] Compute early versus late season camera shift
- [ ] Check whether the metrics separate good from bad sites

### 3. Surrounding land cover

0 of 4

- [ ] Pull WorldCover tree, grass and shrub percent at each site
- [ ] Add NLCD forest classes for US sites
- [ ] Spot-check NLCD against known sites
- [ ] Run the seasonal NDVI check where NLCD looks wrong

### 4. View angle and distance

0 of 4

- [ ] Compute sky fraction and skyline position
- [ ] Hand-label 50 to 100 images by view type
- [ ] Test a classifier on CLIP or DINOv2 embeddings
- [ ] Build a distance proxy from mask area and blob count

### 5. Scoring and validation

0 of 4

- [ ] Set weights for each trait
- [ ] Rank sites first, then run the scoring functions and compare
- [ ] Check score distributions
- [ ] Drop traits that are weak indicators

### 6. Comparison outputs

0 of 3

- [ ] Generate phenology lag and compression flags
- [ ] Draw box plots of PhenoCam versus satellite phenology by quality tier
- [ ] Plot rank against PhenoCam-satellite agreement to show the ranking means something

### 7. Explainable ranking explorer

0 of 5

- [ ] Export per-trait score contributions for every site-year
- [ ] Save a midday image, segmentation overlay and early/late shift pair per site-year
- [ ] Replace the sample data above with real site-years
- [ ] Add weight sliders that re-rank sites live
- [ ] Add a compare-two-sites view

## Open questions

- Which matters more for ranking: view angle or distance?
- How much weight should each trait get, and which traits are weak indicators?
- If NLCD misclassifies a site, does a seasonal NDVI check fix it? NLCD covers the US only.
- Is there a better pretrained view-angle model than a small classifier on CLIP or DINOv2 embeddings?

Research and planning, November 2026. Planned work, not results.