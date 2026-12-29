#!/usr/bin/env python3
"""Rewrite an already-published `items.parquet` in the conformant schema.

Why this exists
---------------
The first 36 quarters were written before `tools/schema.py` carried the
types stac-geoparquet requires. They are valid GeoParquet and valid
Parquet, and every value in them is right, but four things about their
*shape* are wrong, and a reader that follows the spec cannot use them:

    bbox              List(Float64)  ->  struct of named floats
    assets            Utf8 (JSON)    ->  struct of per-band structs
    stac_extensions   absent         ->  list<string>
    footer            no key         ->  the `stac-geoparquet` key

Every one of those is a type or a header, not a value, so nothing has to
be recomputed and the source mosaics never have to be read again. The old
file already carries what the new shape needs: `assets` as a JSON string,
`bbox` as a four-item list, and the constant extension list is the
collection's.

So this reads one published partition, casts it into the current
`schema.COLUMNS`, and writes it back through exactly the machinery
`build_quarter.py` uses -- the same sort key, row-group size, codec,
footer stamp and `gpio check all` gate. Once every quarter has been
through it, this tool has no remaining use and should be deleted rather
than kept as a permanent second writer.

Run (the source may be a URL or a local path):

    python3 tools/reshape_items.py --quarter 2025.Q4 \
        --source https://data.source.coop/tge-labs/sentinel-2-quarterly-cloudless-mosaics/mosaics/quarter=2025.Q4/items.parquet \
        --out /path/to/staging

`--out` is the *data* staging tree that `tools/upload_data.py` reads, not
`catalog/`: a parquet file is gitignored and is not part of the publish
tree. The file lands at `{out}/mosaics/quarter=YYYY.Qn/items.parquet`.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_quarter
import schema

# The DuckDB type string `from_json` needs to turn one asset object into
# the struct `schema._ASSET` declares. Generated from ASSET_FIELDS so it
# cannot drift from the column contract.
_JSON_TYPES = {
    "href": '"VARCHAR"',
    "type": '"VARCHAR"',
    "title": '"VARCHAR"',
    "roles": '["VARCHAR"]',
    "file:size": '"BIGINT"',
    "proj:shape": '["BIGINT"]',
    "proj:transform": '["DOUBLE"]',
}


def assets_json_structure() -> str:
    """The `from_json` structure for the whole four-band assets object."""
    one = "{" + ",".join(f'"{f}":{_JSON_TYPES[f]}' for f in schema.ASSET_FIELDS) + "}"
    return "{" + ",".join(f'"{band}":{one}' for band in schema.BANDS) + "}"


def select_list(source_columns: set[str]) -> str:
    """One SELECT item per column in `schema.COLUMNS`, in its order.

    Three columns are derived from the old shape; `geometry` is passed
    through as-is; everything else must already be in the source, and a
    column that is not is an error rather than a NULL, because a silently
    null column is a mirror that lies about what it carries.
    """
    structure = assets_json_structure()
    derived = {
        "bbox": (
            "{'xmin': bbox[1], 'ymin': bbox[2], "
            "'xmax': bbox[3], 'ymax': bbox[4]} AS bbox"
        ),
        "assets": f"from_json(assets::JSON, '{structure}') AS assets",
        "stac_extensions": (
            "["
            + ", ".join(f"'{uri}'" for uri in schema.STAC_EXTENSIONS)
            + "]::VARCHAR[] AS stac_extensions"
        ),
    }
    items, missing = [], []
    for name, _type, _desc in schema.COLUMNS:
        if name in derived:
            # bbox and assets are read from the old columns of the same
            # name; stac_extensions is a constant and needs no source.
            if name != "stac_extensions" and name not in source_columns:
                missing.append(name)
            items.append(derived[name])
            continue
        if name not in source_columns:
            missing.append(name)
            continue
        items.append(f'"{name}"')
    if missing:
        sys.exit(
            f"the source is missing {', '.join(missing)}, so it is not a "
            f"mirror this tool can reshape. Check --source points at a "
            f"published items.parquet and not at a staged or partial file."
        )
    return ",\n           ".join(items)


def stage(con, source: str, staged: Path) -> int:
    """Source partition -> a staged parquet in the current schema."""
    cols = {
        r[0]
        for r in con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{source}')"
        ).fetchall()
    }
    staged.unlink(missing_ok=True)
    con.execute(f"""
        COPY (
          SELECT {select_list(cols)}
          FROM read_parquet('{source}')
        ) TO '{staged}' (FORMAT parquet)
    """)
    return con.execute(f"SELECT count(*) FROM read_parquet('{staged}')").fetchone()[0]


def verify(con, final: Path, expected_rows: int) -> None:
    """Prove the new file carries the shape, not just that it was written.

    A reshape that quietly dropped the structs would still produce a
    readable GeoParquet, so the gate is that the two struct fields can be
    reached by name and that no row was lost.
    """
    rows, bad_bbox, bad_href = con.execute(f"""
        SELECT count(*),
               count(*) FILTER (WHERE bbox.xmin IS NULL),
               count(*) FILTER (WHERE assets.B04.href IS NULL)
        FROM read_parquet('{final}')
    """).fetchone()
    problems = []
    if rows != expected_rows:
        problems.append(f"{expected_rows:,} rows in, {rows:,} rows out")
    if bad_bbox:
        problems.append(f"{bad_bbox:,} row(s) with no bbox.xmin")
    if bad_href:
        problems.append(f"{bad_href:,} row(s) with no assets.B04.href")
    keys = {
        r[0]
        for r in con.execute(
            f"SELECT key FROM parquet_kv_metadata('{final}')"
        ).fetchall()
    }
    keys = {k.decode() if isinstance(k, bytes) else k for k in keys}
    if "stac-geoparquet" not in keys:
        problems.append(f"no stac-geoparquet footer key (found {sorted(keys)})")
    if problems:
        sys.exit(f"{final}: reshape did not hold: {'; '.join(problems)}")
    build_quarter.say(
        f"{final.parent.name}: verified {rows:,} row(s), bbox and assets "
        f"reachable as structs, footer key present"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quarter", required=True, help="YYYY.Qn, e.g. 2025.Q4")
    ap.add_argument("--source", required=True, help="the published items.parquet")
    ap.add_argument("--out", required=True, help="the data staging tree")
    ap.add_argument(
        "--collection",
        default=None,
        help="collection.json for the footer (default: catalog/mosaics/collection.json)",
    )
    ap.add_argument("--memory", default=build_quarter.DEFAULT_MEMORY)
    ap.add_argument("--force", action="store_true", help="rewrite an existing output")
    a = ap.parse_args(argv)

    import duckdb

    part = f"quarter={a.quarter}"
    final = Path(a.out) / schema.COLLECTION / part / "items.parquet"
    if final.is_file() and not a.force:
        build_quarter.say(f"{part}: {final} exists, nothing to do")
        return 0
    final.parent.mkdir(parents=True, exist_ok=True)
    collection = (
        Path(a.collection)
        if a.collection
        else Path(__file__).resolve().parent.parent
        / "catalog"
        / schema.COLLECTION
        / "collection.json"
    )

    staged = final.parent / ".staged.parquet"
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;")
    con.execute("INSTALL httpfs; LOAD httpfs;")
    con.execute("SET TimeZone='UTC';")
    con.execute(f"SET memory_limit='{a.memory}';")
    try:
        t0 = time.monotonic()
        rows = stage(con, a.source, staged)
        build_quarter.say(
            f"{part}: staged {rows:,} row(s) in the current schema, "
            f"{time.monotonic() - t0:,.1f}s"
        )
        build_quarter.sort_and_check(con, staged, final, a.memory, collection)
        verify(con, final, rows)
        build_quarter.summarise(con, final)
    finally:
        staged.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
