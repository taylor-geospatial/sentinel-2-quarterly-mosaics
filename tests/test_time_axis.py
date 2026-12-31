#!/usr/bin/env python3
"""The mosaics collection's item index, time axis and render presets agree with the partitions.

Three declarations go stale when a quarter lands, and nothing else catches
any of them.

The `items` asset names one partition, the newest, because an asset names one
file. A new quarter leaves it naming the quarter before it, and a reader that
substitutes a `time` value into its href then reads a file the asset's own
`file:size` and `file:checksum` do not describe.

`cube:dimensions.time.values` is how a reader enumerates the other partitions
without listing the bucket. A missing value hides a published quarter. A value
with no partition behind it sends a reader to a 404. The order is load-bearing:
a tile service takes the last value as the step it serves by default.

`renders` is what earns a tile service's preset. A collection with no preset
that matches an item asset serves no tiles at all, so a band named in
`item_assets` and in no render is a band that silently serves nothing.

Run: python3 tests/test_time_axis.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOSAICS = ROOT / "catalog" / "mosaics"
QUARTER_DIR = re.compile(r"^quarter=(\d{4}\.Q[1-4])$")

# Every field the collection asset copies from the partition item's own index
# asset. The two describe one file, so they agree or one of them is wrong.
MIRRORED = ("type", "table:row_count", "file:size", "file:checksum")


def published_quarters() -> list[str]:
    """Every `quarter=YYYY.Qn` directory name, in calendar order.

    The dot in `YYYY.Qn` keeps the values in calendar order as strings.
    """
    found = []
    for path in MOSAICS.iterdir():
        match = QUARTER_DIR.match(path.name) if path.is_dir() else None
        if match:
            found.append(match.group(1))
    return sorted(found)


# The three bands the overview compositor combines, and the renders that must
# use its stretch.
VISIBLE_RENDERS = {"red": "B04", "green": "B03", "blue": "B02"}


def compositor_stretch_max() -> int | None:
    """`STRETCH_MAX` from `tools/overview_gdal.py`, or None when absent.

    The gate reads the compositor rather than a copy of its value, so the two
    cannot drift apart silently.
    """
    source = (ROOT / "tools" / "overview_gdal.py").read_text()
    for line in source.splitlines():
        if line.startswith("STRETCH_MAX"):
            return int(line.split("=")[1].split("#")[0].strip())
    return None


def check_stretch(collection: dict, errors: list[str]) -> None:
    """The visible renders use the stretch the overview was built with.

    `tools/overview_gdal.py` composites B04, B03 and B02 into each quarter's
    `overview.tif`, and a tile service serves that file below the handoff zoom.
    Above the handoff it reads the per-tile band COGs and applies these
    renders. A render that stretches to a different maximum makes the same
    pixels change brightness when a reader crosses the handoff zoom.
    """
    stretch = compositor_stretch_max()
    if stretch is None:
        errors.append(
            "tools/overview_gdal.py: no STRETCH_MAX found, so the gate cannot "
            "check the renders against the overview"
        )
        return
    for name, band in VISIBLE_RENDERS.items():
        render = collection.get("renders", {}).get(name)
        if render is None:
            errors.append(
                f"catalog/mosaics/collection.json: no {name!r} render for the visible band {band}"
            )
            continue
        if render.get("rescale") != [[0, stretch]]:
            errors.append(
                f"catalog/mosaics/collection.json: render {name!r} rescales to "
                f"{render.get('rescale')!r} and tools/overview_gdal.py composites the "
                f"overview with STRETCH_MAX {stretch}. The same pixels would change "
                f"brightness at the handoff zoom."
            )


def check(errors: list[str]) -> None:
    quarters = published_quarters()
    if not quarters:
        errors.append("catalog/mosaics: no quarter= partition directory found")
        return
    newest = quarters[-1]
    collection = json.loads((MOSAICS / "collection.json").read_text())

    asset = collection.get("assets", {}).get("items")
    if asset is None:
        errors.append(
            "catalog/mosaics/collection.json: no `items` asset. The collection needs "
            "one so a reader that reads only this document finds the item index."
        )
    else:
        expected = f"./quarter={newest}/items.parquet"
        if asset.get("href") != expected:
            errors.append(
                f"catalog/mosaics/collection.json: asset items href is "
                f"{asset.get('href')!r}, but {newest} is the newest quarter. Set it to "
                f"{expected!r} and copy that item's index fields."
            )
        item = json.loads(
            (MOSAICS / f"quarter={newest}" / f"{newest}.json").read_text()
        )
        item_asset = item.get("assets", {}).get("data", {})
        for field in MIRRORED:
            if asset.get(field) != item_asset.get(field):
                errors.append(
                    f"catalog/mosaics/collection.json: asset items {field} is "
                    f"{asset.get(field)!r}, and the {newest} item says "
                    f"{item_asset.get(field)!r}. The two describe one file."
                )
        label = newest.replace(".Q", " Q")
        if label not in str(asset.get("title", "")):
            errors.append(
                f"catalog/mosaics/collection.json: asset items title does not name "
                f"{label!r}, the quarter its href points at"
            )

    dimension = collection.get("cube:dimensions", {}).get("time", {})
    values = dimension.get("values")
    if values is None:
        errors.append(
            "catalog/mosaics/collection.json: cube:dimensions.time declares no `values`. "
            "A reader enumerates the partitions by substituting them into the items href."
        )
    else:
        if values != quarters:
            missing = [q for q in quarters if q not in values]
            extra = [v for v in values if v not in quarters]
            detail = []
            if missing:
                detail.append(f"{len(missing)} published quarter(s) absent: {missing}")
            if extra:
                detail.append(f"{len(extra)} value(s) with no partition: {extra}")
            if not detail:
                detail.append("the values are not in calendar order")
            errors.append(
                "catalog/mosaics/collection.json: cube:dimensions.time.values does not "
                "match the partitions on disk. " + "; ".join(detail)
            )
        interval = collection["extent"]["temporal"]["interval"][0]
        if dimension.get("extent") != interval:
            errors.append(
                f"catalog/mosaics/collection.json: cube:dimensions.time.extent is "
                f"{dimension.get('extent')!r} and the collection extent is {interval!r}. "
                "The two describe one span of time."
            )

    check_stretch(collection, errors)

    renders = collection.get("renders", {})
    if not renders:
        errors.append(
            "catalog/mosaics/collection.json: no `renders`. A tile service that matches "
            "no preset to an item asset serves no tiles for it."
        )
    else:
        rendered = {key for r in renders.values() for key in r.get("assets", [])}
        for band in collection.get("item_assets", {}):
            if band not in rendered:
                errors.append(
                    f"catalog/mosaics/collection.json: item_assets declares {band!r} and no "
                    f"render names it, so a tile service builds a record for it that serves nothing"
                )

    if not errors:
        print(
            f"OK: the items asset, the {len(quarters)}-value time axis and "
            f"{len(renders)} render(s) track {newest.replace('.Q', ' Q')}"
        )


if __name__ == "__main__":
    found: list[str] = []
    check(found)
    if found:
        print("\n".join(f"error  {e}" for e in found))
        raise SystemExit(1)
