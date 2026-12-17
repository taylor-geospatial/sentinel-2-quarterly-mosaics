#!/usr/bin/env python3
"""The mosaics collection's `overview` asset tracks the newest quarter.

A collection-level asset names one file, and this collection has one overview
COG per quarter. The collection declares the newest one, so a client that reads
only the collection document finds a current global raster. Nothing enforces
that by itself, so a new quarter would leave the collection pointing at the
quarter before it. This gate fails when that happens.

It also checks that the collection copy and the partition item agree on the
file, because two declarations of one file that disagree are worse than one.

Run: python3 tests/test_collection_overview.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOSAICS = ROOT / "catalog" / "mosaics"
QUARTER_DIR = re.compile(r"^quarter=\d{4}\.Q[1-4]$")

# Every field the collection asset copies from the partition item asset. The
# title and the description name the quarter, so they are checked separately.
MIRRORED = ("type", "roles", "proj:code", "file:size", "file:checksum")

# A collection asset carries no item properties, so rashid's PTL-VIZ-008 asks
# an overview asset for its own time. These come from the item's properties.
DATED = ("start_datetime", "end_datetime")


def newest_quarter(errors: list[str]) -> str | None:
    """The greatest `quarter=YYYY.Qn` directory name, read from disk.

    The dot in `YYYY.Qn` keeps the values in calendar order as strings, so the
    greatest name is the newest quarter.
    """
    quarters = sorted(
        path.name.removeprefix("quarter=")
        for path in MOSAICS.iterdir()
        if path.is_dir() and QUARTER_DIR.match(path.name)
    )
    if not quarters:
        errors.append("catalog/mosaics: no quarter= partition directory found")
        return None
    return quarters[-1]


def check_overview(errors: list[str]) -> None:
    quarter = newest_quarter(errors)
    if quarter is None:
        return

    collection = json.loads((MOSAICS / "collection.json").read_text())
    asset = collection.get("assets", {}).get("overview")
    if asset is None:
        errors.append(
            "catalog/mosaics/collection.json: no `overview` asset. The collection "
            "needs one so a client that reads only this document finds a global raster."
        )
        return

    expected_href = f"./quarter={quarter}/overview.tif"
    if asset.get("href") != expected_href:
        errors.append(
            f"catalog/mosaics/collection.json: asset overview href is "
            f"{asset.get('href')!r}, but {quarter} is the newest quarter. "
            f"Set it to {expected_href!r} and copy that item's overview fields."
        )

    item = json.loads((MOSAICS / f"quarter={quarter}" / f"{quarter}.json").read_text())
    item_asset = item.get("assets", {}).get("overview")
    if item_asset is None:
        errors.append(
            f"catalog/mosaics/quarter={quarter}: the item has no overview asset"
        )
        return

    for field in MIRRORED:
        if asset.get(field) != item_asset.get(field):
            errors.append(
                f"catalog/mosaics/collection.json: asset overview {field} is "
                f"{asset.get(field)!r}, and the {quarter} item says "
                f"{item_asset.get(field)!r}. The two describe one file."
            )

    properties = item.get("properties", {})
    for field in DATED:
        if asset.get(field) != properties.get(field):
            errors.append(
                f"catalog/mosaics/collection.json: asset overview {field} is "
                f"{asset.get(field)!r}, and the {quarter} item properties say "
                f"{properties.get(field)!r}. Copy the item's compositing window."
            )

    label = quarter.replace(".Q", " Q")
    for field in ("title", "description"):
        if label not in str(asset.get(field, "")):
            errors.append(
                f"catalog/mosaics/collection.json: asset overview {field} does not "
                f"name {label!r}, the quarter its href points at"
            )

    if not errors:
        print(f"OK: the collection overview asset tracks {label}")


if __name__ == "__main__":
    found: list[str] = []
    check_overview(found)
    if found:
        print("\n".join(f"error  {e}" for e in found))
        raise SystemExit(1)
