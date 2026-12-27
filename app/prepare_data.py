"""Download the saved showcase data onto DATA_DIR when the folder is empty."""

from __future__ import annotations

import tarfile
import tempfile
import urllib.request
from pathlib import Path

from app.paths import DATA, DATA_ARCHIVE_URL, GOLDEN_SAVED, SHOWCASE


def data_ready() -> bool:
    return GOLDEN_SAVED.exists()


def prepare() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if data_ready() or not DATA_ARCHIVE_URL:
        return
    print(f"Downloading showcase data from {DATA_ARCHIVE_URL}", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "showcase-data.tar.gz"
        urllib.request.urlretrieve(DATA_ARCHIVE_URL, archive)
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(DATA, filter="data")
    nested = DATA / "data"
    if not data_ready() and (nested / "golden" / "saved.json").exists():
        for item in nested.iterdir():
            target = DATA / item.name
            if not target.exists():
                item.rename(target)
    if not data_ready():
        raise SystemExit(f"Showcase data is missing {GOLDEN_SAVED} after download.")
    print(f"Showcase data is ready in {DATA}", flush=True)


def main() -> None:
    prepare()
    if SHOWCASE and not data_ready():
        raise SystemExit(
            f"SHOWCASE is on, but {GOLDEN_SAVED} is missing. "
            "Copy the local data folder onto DATA_DIR, or set DATA_ARCHIVE_URL."
        )


if __name__ == "__main__":
    main()
