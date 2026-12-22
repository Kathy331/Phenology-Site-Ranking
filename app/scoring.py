"""Turn precomputed severities and saved tags into a score and per-trait points.

Lag and compression stay out of this formula. They are shown on the detail page.
"""

from __future__ import annotations

MEASURED = ("blur", "looking_up", "too_close", "mask_changed")
TAGS = (
    "blur",
    "too_close",
    "looking_up",
    "mixed_evergreen",
    "non_tree_in_mask",
    "bad_mask",
    "mask_changed",
    "smoke",
    "top_down",
    "unsure",
    "exclude",
)
UNSCORED_TAGS = ("unsure", "exclude")

DEFAULT_WEIGHTS = {
    "base": 50,
    "traits": {
        "blur": {"label": "Blur (measured)", "max_points": 4, "kind": "penalty", "group": "measured"},
        "looking_up": {"label": "Looking up (measured)", "max_points": 4, "kind": "penalty", "group": "measured"},
        "too_close": {"label": "Too close (measured)", "max_points": 4, "kind": "penalty", "group": "measured"},
        "mask_changed": {"label": "Mask changed (measured)", "max_points": 4, "kind": "penalty", "group": "measured"},
        "tag_blur": {"label": "Blur (from notes)", "max_points": 12, "kind": "penalty", "group": "tag"},
        "tag_too_close": {"label": "Too close (from notes)", "max_points": 12, "kind": "penalty", "group": "tag"},
        "tag_looking_up": {"label": "Looking up (from notes)", "max_points": 12, "kind": "penalty", "group": "tag"},
        "tag_mixed_evergreen": {"label": "Mixed evergreen", "max_points": 14, "kind": "penalty", "group": "tag"},
        "tag_non_tree_in_mask": {"label": "Non-tree in mask", "max_points": 10, "kind": "penalty", "group": "tag"},
        "tag_bad_mask": {"label": "Bad mask", "max_points": 12, "kind": "penalty", "group": "tag"},
        "tag_mask_changed": {"label": "Mask changed (from notes)", "max_points": 10, "kind": "penalty", "group": "tag"},
        "tag_smoke": {"label": "Smoke", "max_points": 8, "kind": "penalty", "group": "tag"},
        "tag_top_down": {"label": "Top down", "max_points": 8, "kind": "bonus", "group": "tag"},
        "tag_unsure": {"label": "Unsure", "max_points": 0, "kind": "flag", "group": "tag"},
        "tag_exclude": {"label": "Exclude", "max_points": 0, "kind": "flag", "group": "tag"},
    },
}


def score_site(features: dict, tags: list[str], weights: dict) -> dict:
    """Return the total and every trait's point contribution."""
    traits = weights["traits"]
    parts = []
    total = float(weights["base"])

    for key in MEASURED:
        spec = traits[key]
        severity = float(features.get(f"{key}_severity") or 0)
        points = -float(spec["max_points"]) * severity
        parts.append(
            {
                "key": key,
                "label": spec["label"],
                "raw": features.get(f"{key}_raw"),
                "severity": round(severity, 3),
                "points": round(points, 2),
            }
        )
        total += points

    tag_set = set(tags)
    for tag in TAGS:
        spec = traits[f"tag_{tag}"]
        on = tag in tag_set
        if tag in UNSCORED_TAGS or not on:
            points = 0.0
        elif spec["kind"] == "bonus":
            points = float(spec["max_points"])
        else:
            points = -float(spec["max_points"])
        parts.append(
            {
                "key": f"tag_{tag}",
                "label": spec["label"],
                "raw": "yes" if on else "no",
                "severity": 1.0 if on else 0.0,
                "points": round(points, 2),
            }
        )
        total += points

    movers = sorted(parts, key=lambda part: abs(part["points"]), reverse=True)
    movers = [part for part in movers if part["points"] != 0][:2]
    return {
        "total": round(total, 2),
        "parts": parts,
        "movers": movers,
        "excluded": "exclude" in tag_set,
        "unsure": "unsure" in tag_set,
    }


def rank_sites(sites: list[dict], features: dict, annotations: dict, weights: dict) -> dict:
    """Score every site. Excluded sites are listed apart from the rank order."""
    ranked = []
    excluded = []
    for site in sites:
        ann = annotations.get(site["id"], {"tags": site.get("tags", []), "note": site.get("note_text", "")})
        result = score_site(features.get(site["id"], {}), ann.get("tags", []), weights)
        row = {**site, **result, "tags": ann.get("tags", []), "note": ann.get("note", "")}
        if result["excluded"]:
            excluded.append(row)
        else:
            ranked.append(row)
    ranked.sort(key=lambda row: (-row["total"], row["site"], row["year"]))
    for index, row in enumerate(ranked, start=1):
        row["rank"] = index
    excluded.sort(key=lambda row: (row["site"], row["year"]))
    return {"ranked": ranked, "excluded": excluded, "calibration": calibration(ranked)}


def calibration(ranked: list[dict]) -> dict:
    """How many notes-file outliers sit in the bottom half of the current order."""
    n = len(ranked)
    if n == 0:
        return {"outliers": 0, "bottom_half_outliers": 0, "ranked": 0}
    cutoff = n // 2
    bottom = ranked[cutoff:]
    outliers = [row for row in ranked if row.get("bucket") == "outlier"]
    bottom_outliers = [row for row in bottom if row.get("bucket") == "outlier"]
    return {
        "outliers": len(outliers),
        "bottom_half_outliers": len(bottom_outliers),
        "ranked": n,
        "bottom_half": len(bottom),
    }
