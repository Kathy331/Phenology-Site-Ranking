"""Parse notes.txt into seed records and copy those camera-year folders.

The notes file is written by hand, so names are resolved through an alias table
checked against the image folders. A block that does not match a folder stops
the import and names the block.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

from app.paths import ANNOTATIONS, IMAGE_SOURCE, IMAGES, NOTES, SEED, WEIGHTS
from app.scoring import DEFAULT_WEIGHTS, TAGS

# Notes name -> (folder name, year override or None).
# Year None keeps the year written in the block.
ALIASES = {
    "blue": ("BLUE", None),
    "bart": ("BART", 2023),
    "blan": ("BLAN", 2023),
    "harv": ("HARV", 2023),
    "harvard": ("harvardfarmsouth", 2024),
    "ttforest": ("tfforest", 2023),
    "willowcreek": ("willowcreek", None),
}

# witnesstree is one notes block covering both years.
SPLIT_YEARS = {"witnesstree": (2023, 2024)}

FIELD_KEYS = ("lag flag", "mask", "description", "lat", "long", "area similarity")
HEADER_NOT_OUTLIER = re.compile(r"^([A-Za-z0-9]+):?\s+(20\d\d)\b\s*(.*)$")
HEADER_OUTLIER = re.compile(r"^-+\s*([A-Za-z0-9]+)\s*:?\s*(.*)$")
YEAR_IN_PARENS = re.compile(r"\b(20\d\d)\b")
LAG_COUNT = re.compile(r"^(-?\d+|none)\b", re.I)


def parse_notes(text: str) -> list[dict]:
    not_out, outliers, _overall = _split_sections(text)
    records = [_parse_not_outlier(block) for block in _blocks(not_out, outlier=False)]
    records += [_parse_outlier(block) for block in _blocks(outliers, outlier=True)]
    expanded = []
    for record in records:
        years = SPLIT_YEARS.get(record["notes_name"].lower())
        if years and record["bucket"] == "outlier":
            for year in years:
                copy = dict(record)
                copy["year"] = year
                copy["lag_flag"] = _lag_for_year(record, year)
                expanded.append(copy)
        else:
            expanded.append(record)
    return expanded


def resolve(records: list[dict], image_source: Path) -> list[dict]:
    resolved = []
    for record in records:
        folder, year_override = ALIASES.get(record["notes_name"].lower(), (record["notes_name"], None))
        year = year_override or record["year"]
        if year is None:
            year = _only_year(image_source / record["bucket"] / folder, record["notes_name"])
        source = image_source / record["bucket"] / folder / str(year)
        if not source.is_dir():
            raise SystemExit(
                f"No image folder for {record['notes_name']} -> {record['bucket']}/{folder}/{year}"
            )
        record = dict(record)
        record["site"] = folder
        record["year"] = int(year)
        record["id"] = f"{folder}-{year}"
        record["source_dir"] = str(source)
        record["image_dir"] = f"{record['bucket']}/{folder}/{year}"
        resolved.append(record)
    return resolved


def _only_year(folder: Path, notes_name: str) -> int:
    """Use the year when the notes omit it and that camera has one folder."""
    years = []
    if folder.is_dir():
        years = sorted(path.name for path in folder.iterdir() if path.is_dir() and path.name.isdigit())
    if len(years) != 1:
        raise SystemExit(f"No year for {notes_name} ({folder})")
    return int(years[0])


def copy_images(records: list[dict], dest_root: Path) -> None:
    dest_root.mkdir(parents=True, exist_ok=True)
    for record in records:
        dest = dest_root / record["image_dir"]
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(record["source_dir"], dest)


def write_seed(records: list[dict], notes_path: Path, dest: Path) -> None:
    payload = {
        "source": str(notes_path),
        "sites": [_public_record(record) for record in records],
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, indent=2) + "\n")


def write_annotations(records: list[dict], dest: Path) -> None:
    existing = {}
    if dest.exists():
        existing = json.loads(dest.read_text())
    for record in records:
        existing.setdefault(
            record["id"],
            {"tags": record["tags"], "note": record["note_text"]},
        )
    dest.write_text(json.dumps(existing, indent=2) + "\n")


def write_default_weights(dest: Path) -> None:
    if dest.exists():
        return
    dest.write_text(json.dumps(DEFAULT_WEIGHTS, indent=2) + "\n")


def _public_record(record: dict) -> dict:
    keep = (
        "id",
        "site",
        "year",
        "lat",
        "lon",
        "bucket",
        "lag_flag",
        "area_similarity",
        "mask_note",
        "description",
        "note_text",
        "exclude",
        "tags",
        "image_dir",
        "notes_name",
    )
    return {key: record[key] for key in keep}


def _split_sections(text: str) -> tuple[str, str, str]:
    lower = text.lower()
    not_at = lower.find("not outliers")
    out_at = lower.find("outliers (lag only)")
    overall_at = lower.find("overall:")
    if not_at < 0 or out_at < 0:
        raise SystemExit("notes.txt is missing the Not outliers or outliers section")
    not_body = text[not_at:out_at]
    out_body = text[out_at: overall_at if overall_at > 0 else len(text)]
    overall = text[overall_at:] if overall_at > 0 else ""
    return not_body, out_body, overall


def _blocks(section: str, outlier: bool) -> list[str]:
    lines = section.splitlines()
    blocks = []
    current: list[str] = []
    for line in lines:
        is_header = bool(HEADER_OUTLIER.match(line) if outlier else HEADER_NOT_OUTLIER.match(line))
        if is_header and current:
            blocks.append("\n".join(current))
            current = [line]
        elif is_header:
            current = [line]
        elif current:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def _parse_not_outlier(block: str) -> dict:
    first, *rest = block.splitlines()
    match = HEADER_NOT_OUTLIER.match(first.strip())
    if not match:
        raise SystemExit(f"Could not read a not-outlier block:\n{block}")
    name, year, remainder = match.group(1), int(match.group(2)), match.group(3).strip()
    fields = _fields(rest)
    note = remainder or fields.get("description", "")
    text = _note_text(note, fields)
    return _record(
        notes_name=name,
        year=year,
        bucket="not_outlier",
        fields=fields,
        mask_note=note,
        description=note,
        note_text=text,
        raw=block.strip(),
    )


def _parse_outlier(block: str) -> dict:
    first, *rest = block.splitlines()
    match = HEADER_OUTLIER.match(first.strip())
    if not match:
        raise SystemExit(f"Could not read an outlier block:\n{block}")
    name, trailer = match.group(1), match.group(2)
    fields = _fields(rest)
    year = _year_from_fields(fields)
    if "get rid" in first.lower() or "get rid" in block.lower():
        fields["exclude_marker"] = "yes"
    text = _note_text("", fields)
    if trailer.strip():
        text = (trailer.strip() + "\n" + text).strip()
    return _record(
        notes_name=name,
        year=year,
        bucket="outlier",
        fields=fields,
        mask_note=fields.get("mask", ""),
        description=fields.get("description", ""),
        note_text=text or block.strip(),
        raw=block.strip(),
    )


def _record(notes_name, year, bucket, fields, mask_note, description, note_text, raw) -> dict:
    lat = _float_or_none(fields.get("lat"))
    lon = _float_or_none(fields.get("long"))
    tags = _tags(raw)
    return {
        "notes_name": notes_name,
        "year": year,
        "lat": lat,
        "lon": lon,
        "bucket": bucket,
        "lag_flag": _lag_count(fields.get("lag flag")),
        "area_similarity": fields.get("area similarity", ""),
        "mask_note": mask_note.strip(),
        "description": description.strip(),
        "note_text": note_text.strip(),
        "exclude": "exclude" in tags,
        "tags": tags,
    }


def _fields(lines: list[str]) -> dict:
    fields: dict[str, str] = {}
    current = None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        key = _field_key(stripped)
        if key:
            current = key
            fields[key] = stripped.split(":", 1)[1].strip()
        elif current:
            fields[current] = (fields[current] + " " + stripped).strip()
    return fields


def _field_key(stripped: str) -> str | None:
    lower = stripped.lower()
    for key in FIELD_KEYS:
        if lower.startswith(key + ":"):
            return key
    return None


def _year_from_fields(fields: dict) -> int | None:
    for key in ("lag flag", "description", "mask"):
        match = YEAR_IN_PARENS.search(fields.get(key, ""))
        if match:
            return int(match.group(1))
    return None


def _lag_count(value: str | None) -> int | None:
    if not value:
        return None
    match = LAG_COUNT.match(value.strip())
    if not match:
        return None
    token = match.group(1).lower()
    return 0 if token == "none" else int(token)


def _lag_for_year(record: dict, year: int) -> int | None:
    """witnesstree's note says 2 flags in each of 2023 and 2024."""
    text = record.get("note_text", "")
    match = re.search(rf"(\d+)\s+in\s+{year}", text)
    if match:
        return int(match.group(1))
    return record.get("lag_flag")


def _note_text(lead: str, fields: dict) -> str:
    parts = []
    if lead:
        parts.append(lead)
    for key in ("mask", "description", "lag flag", "area similarity"):
        value = fields.get(key, "").strip()
        if value:
            parts.append(f"{key}: {value}")
    return "\n".join(parts)


def _float_or_none(value: str | None):
    if not value:
        return None
    match = re.search(r"-?\d+\.\d+|-?\d+", value)
    return float(match.group(0)) if match else None


def _tags(text: str) -> list[str]:
    t = text.lower()
    tags = []

    def add(tag: str) -> None:
        if tag not in tags:
            tags.append(tag)

    if "blur" in t:
        add("blur")
    if any(
        phrase in t
        for phrase in (
            "too close",
            "close up",
            "close-up",
            "2 trees",
            "2-3 trees",
            "2 leaf",
            "1 or 2 trees",
            "one tree",
            "one db",
            "only on one",
            "1 tree",
        )
    ):
        add("too_close")
    if any(phrase in t for phrase in ("looks up", "looking at the sky", "down angle")):
        add("looking_up")
    if "evergreen" in t or "eg tree" in t:
        add("mixed_evergreen")
    if any(phrase in t for phrase in ("not tree", "non-tree", "non tree")):
        add("non_tree_in_mask")
    if any(phrase in t for phrase in ("bad mask", "really bad", "sunlight", "looking at the branch", "can still be bad")):
        add("bad_mask")
    if any(phrase in t for phrase in ("mask changed", "changed three times", "has no mask", "no mask from")):
        add("mask_changed")
    if "smoke" in t or "smoky" in t:
        add("smoke")
    if "not sure" in t:
        add("unsure")
    if "get rid" in t:
        add("exclude")
    if "top down" in t or "top-down" in t:
        add("top_down")
    unknown = [tag for tag in tags if tag not in TAGS]
    if unknown:
        raise SystemExit(f"Unknown tags {unknown}")
    return tags


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the notes.txt seed set")
    parser.add_argument("--notes", type=Path, default=NOTES)
    parser.add_argument("--images", type=Path, default=IMAGE_SOURCE)
    args = parser.parse_args()
    if not args.notes.is_file():
        raise SystemExit(f"notes file not found: {args.notes}")
    records = resolve(parse_notes(args.notes.read_text()), args.images)
    copy_images(records, IMAGES)
    write_seed(records, args.notes, SEED)
    write_annotations(records, ANNOTATIONS)
    write_default_weights(WEIGHTS)
    print(f"Imported {len(records)} camera-years into {SEED}")
    for record in records:
        flags = ", ".join(record["tags"]) or "—"
        print(f"  {record['id']:28} {record['bucket']:12} {flags}")


if __name__ == "__main__":
    main()
