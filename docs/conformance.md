# Portolan conformance

CI checks this catalog with [rashid](https://github.com/portolan-sdi/rashid).
Run the same check locally with:

```bash
python3 tests/test_conformance.py
```

The check fails on any error-severity finding whose rule is absent from `ACCEPTED` in `tests/test_conformance.py`.
Each accepted rule requires a row below explaining where it occurs, why it is accepted, and which issue tracks its removal.

## Validator versions

The conformance check requires rashid `>=0.4.0,<0.5.0`.
It reads `rashid --version` and fails if the version is outside that range or the tool is absent.
For a missing installation, it prints the install command.

Rashid 0.4.0 is the first release that bundles the Portolan v0.3.0 profile, which this catalog now declares
(PORTO-CORE-006) in `catalog.json`, both collections, and all 36 `mosaics` partition items. A rashid below
the floor cannot check the catalog against the version it claims to follow. v0.3.0 is also the version this
catalog targets for its raster-specific rules: the collection overview COG (`PORTO-FMT-067`-`072`), nodata on
imagery bands (`PORTO-FMT-073`), and the absolute `partition:glob` and single-file asset rules
(`PORTO-FMT-064`, `PORTO-FMT-065`).
The development dependencies and CI use the same version range.

The upper bound prevents an unreviewed 0.5 rule set from changing validation behavior.
Read the new rules and update both bounds when moving past 0.4.

## Accepted deviations

`ACCEPTED` in `tests/test_conformance.py` remains empty, and the conformance gate carries no
validator workarounds.

One deviation stands outside that gate, and this section records it because the gate cannot.

### The `items` asset claims a role its file does not satisfy (`PTL-DAT-016`)

`mosaics/collection.json` registers `assets.items` with the role `collection-mirror`, and that
role is wrong by a strict reading of `PORTO-FMT-042`.

`PORTO-FMT-042` is a MUST. An item mirror "MUST exactly reproduce the collection's items at
publication time: one row per item". This collection's items are the 36 quarter documents, with
ids `2017.Q1` through `2025.Q4`. The registered file holds 29,738 rows whose ids name mosaic
tiles, such as `Sentinel-2_mosaic_2025_Q4_31UFU_0_0`. The two sets of ids share no member. A
full `rashid check catalog/` over the published bytes reports `PTL-DAT-016` twice, at error
severity.

No other shape avoids it:

- A merged root file fails the same check. It holds 1,017,575 rows against 36 items.
- Dropping the role does not help. `is_mirror_asset` matches the basename `items.parquet` as
  well as the role.
- A glob href reaches no bytes at all. Measured on 2026-12-31: a `collection-mirror` asset with
  the href `./quarter=*/items.parquet`, a `file:size` of 9999999 and a bogus checksum reports
  zero errors, because the reader finds no file and every byte check returns early.

The role earns its place because a tile service resolves a collection's item table by it. With
the role, the `cube:dimensions` time axis and the published 36 partitions, the service builds one
mosaic per quarter and serves 10 m pixels. Without it the service finds no item table, falls back
to the collection's `overview.tif`, and serves a blurred global raster at zoom 9.

A conformant root mirror makes that worse rather than better. Its 36 rows carry `overview.tif`
as their only raster asset, so a service that reads it builds a mosaic of 36 overviews. The
catalog would pass the check and serve blur.

The gate does not see this. `tests/test_conformance.py` runs `rashid check --no-data`, and the
Portolan registry's own validator runs `--no-data` as well. In a checkout without the bytes,
rashid's reader returns no locator for a data asset and reports nothing, not even a note that it
skipped the check. Run `rashid check catalog/` against the published catalog to see the two
findings.

Tracking: the spec gap is filed against `portolan-sdi/portolan-spec`. Remove this section when a
partitioned item mirror has a ratified role and `rashid` implements it.

## Coverage derivatives

`tiles.parquet` and `footprints.pmtiles` were rebuilt with 2017 Q1–Q4 added and measured on 2026-11-04.
The table contains 1,017,575 rows across 36 quarters, from 2017 Q1 through 2025 Q4, and 34,916 mosaic tiles.
The PMTiles build reported the same footprint count.
The collection records the measured row count, extent, sizes, and checksums.

The thumbnail renders this table in Web Mercator using the default style's quarter-count fill colors, opacity, and background.
It shows tile presence rather than valid-pixel fraction.
Reproduce it with the pipeline environment in `tools/rails/environment.yml`:

```bash
mkdir -p .cache/coverage
curl --fail --location --retry 3 \
  https://data.source.coop/tge-labs/sentinel-2-quarterly-cloudless-mosaics/coverage/tiles.parquet \
  --output .cache/coverage/tiles.parquet
python3 tools/make_coverage_thumbnail.py --source .cache/coverage/tiles.parquet
```

The generator prints the source SHA-256, row and tile counts, quarters, and thumbnail size and SHA-256.
The source used for this thumbnail has SHA-256 `e413f9c88c6fe8b940fbd207494d1d12d37d0af5b9ceb74275477d7eb10bb38a`.
Refresh the collection metadata and thumbnail together after rebuilding coverage.
The thumbnail's bytes are now published (confirmed by a 2026-11-20 HEAD request against the live object); `file:size` 6478 and `file:checksum`
`1220dee6b5c0df4de105347e1340d1ebf31a1922a32efffd7708e479291a234d6e11` were added to `coverage/collection.json` accordingly, computed from the
tracked `catalog/coverage/thumbnail.webp`, which is byte-identical to the published object.
The data asset hashes describe files already in the public bucket.

### The `mosaics` partition glob needs `storage:schemes` to be listable

`mosaics/collection.json`'s `partition:glob` is `s3://tge-labs/...`, and Source Cooperative's
data proxy is not Amazon S3: without a `storage:schemes` entry, rashid 0.4.0's data pass tries to
resolve `tge-labs` as an AWS bucket, fails to find a region, and silently skips every per-partition
check (`PTL-DAT-000`, "listing the glob failed: no S3 region found for tge-labs"). A clean
`--no-data` run, or a `--data` run that never reports `PTL-DAT-006`/`PTL-DAT-007`/etc., proves
nothing about the 36 partition files in that state.

`storage:schemes` now declares `type: custom-s3`, `platform: https://data.source.coop`, and
`bucket: tge-labs` (PORTO-FMT-066; the STAC Storage Extension v2.0.0 schema pins `aws-s3`'s
`platform` to an `*.amazonaws.com` template, so `type: aws-s3` with this platform fails
validation outright — `custom-s3` is the only type that fits a non-AWS S3-compatible endpoint).
With it, `rashid check catalog/` (no `--no-data`) anonymously lists the bucket, actually expands
the glob against the listing, and reports real per-partition findings: `PTL-DAT-006` (info; 4 of 4
sampled partition files have fewer row groups than the footer check wants). That finding is
non-blocking and describes the published files' actual row-group layout. Rewriting them is data
work, not something a metadata edit attempts.

`PTL-DAT-007` is an error, not a warning, and an earlier revision of this file said otherwise.
It does not report against this catalog, because the reshaped Parquet files carry a `bbox`
covering. Do not read the earlier sentence as a general statement that both findings are
non-blocking.

Falsified before trusting it: pointing `partition:glob` at a pattern that cannot match
(`quarter=*/no-such-file-*.parquet`) still lists the 148 objects under the prefix and reports
`PTL-DAT-000`, "the glob matches none of the 148 object(s) listed under it" — proof the listing is
real, not a vacuous pass. Reverted after confirming.

`coverage/collection.json` has no `partition:glob` (`tiles.parquet` is a single collection-level
asset, not a partitioned table), so it needs no `storage:schemes` entry.

### Data links in metadata checkouts

Data files remain outside Git.
`CI_LIGHT=1` exempts data asset hrefs and a `rel:pmtiles` link when a visual asset declares the same href and both use `application/vnd.pmtiles`.
The href must end in `.pmtiles`.
Undeclared PMTiles links and missing structural links, styles, or thumbnails still fail.
`tests/test_link_contract.py` checks these boundaries, including a structural link disguised with a data suffix.

Without `CI_LIGHT`, both the PMTiles link and its asset must exist locally.
These CI checks validate catalog structure rather than remote availability.
They change neither Portolan rules nor the validator allow-list.

<!--
When accepting a deviation, add a row and a section explaining it, using this format:

| Rule | Where | Why accepted | Tracking |
|---|---|---|---|
| PTL-VIZ-001 | all thumbnails | WebP is not yet permitted; the size saving is 4x | portolan-spec#121 |

Add the same rule ID to ACCEPTED in tests/test_conformance.py.
Both changes are required.
-->
