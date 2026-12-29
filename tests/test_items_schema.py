#!/usr/bin/env python3
"""The stac-geoparquet shape of `items.parquet`, as a contract gate.

Four things about the published schema are not matters of taste: a reader
that follows the stac-geoparquet spec cannot use the file without them.

    bbox              a struct of named floats, not a list
    assets            a struct of per-band structs, not a JSON string
    stac_extensions   present, as list<string>
    footer            the `stac-geoparquet` key, carrying the Collection

The first three live in `schema.COLUMNS`, so they can be checked here with
no data and no network. The fourth is a writer step, so what is checked
here is that `build_quarter.py` still has it; that the step *works* is
proved by `gpio check all` and by `reshape_items.py --quarter`'s own
verify, both of which read real bytes.

This gate exists because all four were wrong in the first 36 quarters and
nothing caught it. Each was a silent defect: the file read fine, DuckDB
scanned it, `gpio check all` passed, and only an external validator run
months later said the mirror was not a mirror. A column type that no test
names is a column type that drifts.

Run: python3 tests/test_items_schema.py
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_quarter  # noqa: E402
import reshape_items  # noqa: E402
import schema  # noqa: E402

errors: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        errors.append(message)


types = {name: type_ for name, type_, _ in schema.COLUMNS}
descriptions = {name: desc for name, _, desc in schema.COLUMNS}

# 1. bbox is a struct of the four names the spec fixes, in order.
bbox = types.get("bbox", "")
check(
    bbox.startswith("STRUCT("),
    f"bbox must be a STRUCT, not {bbox!r}. A list bbox is the defect that "
    f"made `bbox.xmin` unreadable and stopped the tile service cold.",
)
check(
    [m.lower() for m in re.findall(r"\b(xmin|ymin|xmax|ymax)\b", bbox)]
    == ["xmin", "ymin", "xmax", "ymax"],
    f"bbox must name xmin, ymin, xmax, ymax in that order: {bbox!r}",
)

# 2. assets is a struct with one child struct per band, each with href.
assets = types.get("assets", "")
check(
    assets.startswith("STRUCT("),
    f"assets must be a STRUCT, not {assets!r}. A JSON string is not "
    f"readable as `assets.B04.href`, which is what a mosaic index needs.",
)
for band in schema.BANDS:
    check(
        f"{band} STRUCT(" in assets,
        f"assets has no struct for band {band}: {assets!r}",
    )
check(
    "href VARCHAR" in assets,
    f"each asset struct must carry href: {assets!r}",
)

# 3. stac_extensions is present, typed, and non-empty.
check(
    types.get("stac_extensions") == "VARCHAR[]",
    f"stac_extensions must be VARCHAR[], not {types.get('stac_extensions')!r}",
)
check(
    bool(schema.STAC_EXTENSIONS),
    "STAC_EXTENSIONS is empty, so the column would carry nothing",
)

# 4. The writer still stamps the footer.
check(
    hasattr(build_quarter, "stamp_collection"),
    "build_quarter has no stamp_collection, so nothing writes the "
    "stac-geoparquet footer key and every new quarter is non-conformant",
)
check(
    build_quarter.STAC_GEOPARQUET_VERSION in ("1.0.0", "1.1.0"),
    f"unknown stac-geoparquet version {build_quarter.STAC_GEOPARQUET_VERSION!r}",
)
source = (ROOT / "tools" / "build_quarter.py").read_text()
check(
    "stamp_collection(tmp, collection" in source,
    "stamp_collection is defined but never called in the write path",
)
# The path it stamps has to be a file that exists. The first version of
# this resolved it under --out, which is the DATA staging tree: the
# catalog and the data are kept apart on purpose, so nothing ever writes
# a collection.json there and every new quarter would have hard-exited on
# stamp_collection's own guard. Grepping for the call does not catch
# that; resolving the default does.
default = build_quarter.collection_path(None)
check(
    default.is_file(),
    f"build_quarter's default collection is {default}, which is not a "
    f"file, so stamp_collection would exit on every new quarter",
)
check(
    build_quarter.collection_path("/tmp/elsewhere.json") == Path("/tmp/elsewhere.json"),
    "--collection does not override the default",
)

# The reshape must verify BEFORE the file is published, not after: a
# check that runs past os.replace cannot stop a bad file going live, and
# the resume guard then skips rebuilding it.
reshape_source = (ROOT / "tools" / "reshape_items.py").read_text()
check(
    "verify=lambda path: verify(con, path, rows)" in reshape_source,
    "reshape_items no longer passes verify into sort_and_check, so it "
    "runs after os.replace and cannot prevent a bad publish",
)
check(
    "verify(tmp)" in source
    and source.index("verify(tmp)") < source.index("os.replace(tmp, final)"),
    "sort_and_check must run the caller's verify on the temp file "
    "before it replaces the published one",
)

# The reshape must refuse a source that is not the quarter asked for.
check(
    hasattr(reshape_items, "check_source"),
    "reshape_items has no check_source, so a transposed --quarter "
    "publishes one quarter's rows under another quarter's path",
)

# verify() must probe every band. Only ever asking about B04 lets a
# wholly NULL struct for B02 pass as verified.
check(
    "for band in schema.BANDS" in reshape_source
    and "assets.{band}.href IS NULL" in reshape_source,
    "reshape verify must build its NULL-href filter over every band, not "
    "name one: a wholly NULL struct for B02 passes a check that only "
    "ever asks about B04",
)

# 5. Every column has an Arrow spelling. table_columns() raises otherwise,
#    which is what keeps the collection's table:columns honest.
try:
    table = schema.table_columns()
    check(
        len(table) == len(schema.COLUMNS),
        f"table:columns has {len(table)} entries for {len(schema.COLUMNS)} columns",
    )
except KeyError as exc:
    errors.append(f"table_columns() rejects the current COLUMNS: {exc}")

# 6. The reshape tool's from_json structure covers exactly ASSET_FIELDS,
#    so a field added to the schema cannot be dropped on the way through.
check(
    set(reshape_items._JSON_TYPES) == set(schema.ASSET_FIELDS),
    f"reshape_items._JSON_TYPES covers "
    f"{sorted(reshape_items._JSON_TYPES)}, but ASSET_FIELDS is "
    f"{sorted(schema.ASSET_FIELDS)}. A field in one and not the other is "
    f"a field the reshape silently nulls.",
)
structure = reshape_items.assets_json_structure()
for band in schema.BANDS:
    check(f'"{band}"' in structure, f"reshape structure omits {band}")
for field in schema.ASSET_FIELDS:
    check(f'"{field}"' in structure, f"reshape structure omits {field}")

# 7. normalize() actually emits the new shapes, on a minimal item.
item = {
    "id": "Sentinel-2_mosaic_2025_Q4_31UFU_0_0",
    "collection": schema.COLLECTION,
    "bbox": [1.0, 2.0, 3.0, 4.0],
    "geometry": {"type": "Polygon", "coordinates": []},
    "stac_extensions": list(schema.STAC_EXTENSIONS),
    "links": [],
    "assets": {
        band: {
            "href": f"https://example.invalid/{band}.tif",
            "type": schema.COG_TYPE,
            "title": band,
            "roles": ["data"],
            "file:size": 1,
            "proj:shape": [2, 2],
            "proj:transform": [1.0] * 9,
        }
        for band in schema.BANDS
    },
    "properties": {
        name: ("x" if type_ == "VARCHAR" else 1)
        for name, type_, _ in schema.DATA_COLUMNS
    },
}
try:
    row = schema.normalize(item)
    check(
        row["bbox"] == {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
        f"normalize() did not build the bbox struct: {row['bbox']!r}",
    )
    check(
        isinstance(row["assets"], dict)
        and set(row["assets"]) == set(schema.BANDS)
        and all(set(a) == set(schema.ASSET_FIELDS) for a in row["assets"].values()),
        "normalize() did not build one fixed-width struct per band",
    )
    check(
        row["stac_extensions"] == list(schema.STAC_EXTENSIONS),
        f"normalize() did not carry stac_extensions: {row.get('stac_extensions')!r}",
    )
except Exception as exc:  # the gate reports, it does not raise
    errors.append(f"normalize() failed on a minimal item: {exc!r}")

# 8. An asset carrying a field the struct has no column for is refused,
#    rather than dropped. This is the only way a future band change gets
#    noticed instead of silently losing data.
try:
    schema._asset_struct({"href": "x", "nosuchfield": 1})
    errors.append("_asset_struct accepted an unknown field instead of refusing it")
except ValueError:
    pass

# 9. The antimeridian case survives the struct, unordered.
west_of_east = schema._bbox_struct([176.89, -72.97, -179.91, -72.01])
check(
    west_of_east["xmin"] > west_of_east["xmax"],
    f"an antimeridian bbox must keep xmin > xmax, not be reordered: {west_of_east!r}",
)
check(
    "antimeridian" in descriptions.get("bbox", "").lower(),
    "the bbox description must still warn that the interval is not ordered",
)

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print(
    f"OK: items.parquet schema carries the stac-geoparquet shape "
    f"({len(schema.COLUMNS)} columns, {len(schema.BANDS)} bands)"
)
