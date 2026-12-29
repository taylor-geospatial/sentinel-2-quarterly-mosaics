# Quarterly cloudless mosaic tiles

This collection describes the four mirrored bands of the Copernicus Sentinel-2 Global Mosaics for 36 quarters, from 2017 Q1 through 2025 Q4.
It contains 1,017,575 mosaic tiles, 4,070,300 Cloud-Optimized GeoTIFFs, and 607.5 TB.
See the [catalog README](../README.md) for provenance, access, licensing, and coverage limits.

## Tile layout

A mosaic tile is 10008 × 10008 pixels at 10 m, about 100 km square, projected in its MGRS cell's UTM zone.
Tiles are stored at the top level of the bucket under `{year}/{Qn}/`.
The `mosaics/` prefix contains only this collection's metadata and per-quarter index files.
Each tile directory contains a single-band COG for B02, B03, B04, and B08, plus the tile's STAC item JSON:

```
2024/Q2/31UFU_0_0/B02.tif
2024/Q2/31UFU_0_0/B03.tif
2024/Q2/31UFU_0_0/B04.tif
2024/Q2/31UFU_0_0/B08.tif
```

The following properties were measured with `gdalinfo` against the published file on 2026-09-28:

| Property | Value |
|---|---|
| Layout | `COG` |
| Size | 10008 × 10008 |
| Pixel size | 10 m |
| Data type | `Int16` |
| NoData | `-32768` |
| Compression | `DEFLATE`, `PREDICTOR=2` |
| Block size | 1024 × 1024 |
| Overviews | 5004, 2502, 1251, 626, 313 |
| CRS | the tile's own UTM zone, e.g. `EPSG:32631` |

The smallest of the five overview levels provides a 313 × 313 whole-tile preview.

## Reflectance values

Pixels are `int16` values scaled by 10000.
Multiply by 0.0001 to obtain surface reflectance.
The GeoTIFF does not record the scale, so a stored value of 1000 corresponds to reflectance of 0.1.

Nodata is `-32768`, and zero is a valid reflectance value.
A `> 0` mask discards valid dark pixels, including water, shadows, and burn scars.

## Bands

| Asset | Band | Common name | Center | Bandwidth |
|---|---|---|---|---|
| `B02` | Band 2 | blue | 0.493 µm | 0.065 µm |
| `B03` | Band 3 | green | 0.560 µm | 0.035 µm |
| `B04` | Band 4 | red | 0.665 µm | 0.031 µm |
| `B08` | Band 8 | NIR | 0.833 µm | 0.115 µm |

Red, green, and blue form a natural-color composite.
Compute NDVI from `B08` and `B04` as `(B08 - B04) / (B08 + B04)`.
The common scale factor cancels in the ratio, so the expression can use either scaled values or raw integers.

### Spectral bandwidths

The center wavelengths follow the upstream CDSE collection, while the bandwidths use ESA mission values.
The following CDSE values were read from `Sentinel-2_mosaic_2026_Q2_60XWF_1_0` on 2026-09-28:

| Band | CDSE publishes | ESA mission value | This catalog |
|---|---|---|---|
| B02 | 0.267 µm | 0.065 µm | 0.065 µm |
| B03 | 0.291 µm | 0.035 µm | 0.035 µm |
| B04 | 0.342 µm | 0.031 µm | 0.031 µm |
| B08 | 0.454 µm | 0.115 µm | 0.115 µm |

Each upstream value is close to 0.54 times its center wavelength, suggesting a generation error.
A red band 0.342 µm wide would span green through near infrared and overlap the other bands in this set.
The catalog uses the ESA mission bandwidths to correct that metadata.
For exact instrument response, use the ESA Sentinel-2 spectral response function tables.

## Omitted assets

The upstream product has seven assets per tile, and this mirror contains four.
It omits the following assets:

- `observations.tif` records the number of valid observations contributing to each composite pixel.
- `userdata.json` contains upstream per-tile metadata.
- `Product` contains the zipped whole-product archive.

The collection's `item_assets` describes only the four mirrored bands.
Observation counts require the original product from CDSE.

## Browse layer

Each quarter has a global browse COG at `quarter=YYYY.Qn/overview.tif`, declared as the `overview` asset on that quarter's partition item.
The collection declares the newest quarter's copy as its own `overview` asset, so a reader that opens only [collection.json](collection.json) finds one global raster.

A browse COG is a natural-color render of that quarter, not reflectance data.
Use the band COGs for measurement and the browse COG for display.

The following properties were measured with `gdalinfo` against `quarter=2025.Q4/overview.tif` on 2026-12-17:

| Property | Value |
|---|---|
| Layout | `COG` |
| Size | 131072 × 113920 |
| Pixel size | 305.748 m |
| Data type | `Byte`, three bands, red, green, blue |
| Compression | `YCbCr JPEG`, quality 85 |
| Block size | 256 × 256 |
| Tiling scheme | `GoogleMapsCompatible`, zoom level 9 |
| Overviews | 9 levels, 65536 × 56960 down to 256 × 223 |
| Mask | `PER_DATASET`, with its own overviews |
| CRS | `EPSG:3857` |

The internal blocks align to the Web Mercator tile grid.
A tile server reads one block per requested tile, from zoom 0 through zoom 9.
The mask is 0 where the quarter has no valid observation.
A reader that ignores the mask shows those pixels black.

The stretch maps 0 to 2500 reflectance units onto 0 to 255 with an exponent of 0.55.
The stretch is fixed, and it is identical in all 36 quarters.
A transition between quarters then shows a change in the scene alone.

## Item index

On 2026-11-04 the collection had 36 partitions, one per quarter from 2017 Q1 through 2025 Q4, with 1,017,575 item-index rows in total.

Each quarter's GeoParquet is stored at `quarter=YYYY.Qn/items.parquet` and sorted by `_tile`, `datetime`, then `_subtile`.
The `_subtile` field orders mosaic tiles sharing an MGRS cell, since `datetime` is constant within a quarter.
The column definitions appear under `table:columns` in [collection.json](collection.json) and are generated from `tools/schema.py` in the source repository.
The writer uses the same definitions when casting columns.

Each file is [stac-geoparquet](https://stac-geoparquet.org/).
Every row is one SpatioTemporal Asset Catalog (STAC) Item.
`bbox` is a struct of `xmin`, `ymin`, `xmax` and `ymax`.
`assets` is a struct with one entry per band.
The file's own footer holds this Collection under the `stac-geoparquet` key.
A reader that has the file therefore also has the Collection.
Read a band with `assets.B04.href`, and a bound with `bbox.xmin`.
The four `{band}_href` columns remain as a shorthand for opening one band.
Files published before 2026-12-29 used a four-item list for `bbox` and a JSON string for `assets`.
A query written against those two types needs the forms in the preceding lines instead.

The per-quarter transfer manifests use `manifest/manifest_{year}_{Qn}.parquet`.
The [agent guide](AGENTS.md) provides queries tested against those files.

## Coverage by quarter

All 36 quarters are complete according to `_status/{year}/{Qn}/complete.json` markers read on 2026-09-28.
Counts range from 25,172 tiles (2017 Q3) to 30,668 (2019 Q1), reflecting expansion of the mosaic footprint.

The collection excludes 2026.
`2026/Q2/` completed on 2026-09-28 at 14:44 UTC, after the collection was written.
Its completion marker and manifest record 115,572 objects across 28,893 tiles, totaling 17.25 TB.
The files are readable, but the catalog still needs metadata describing their different block size.

The 2026 Q2 file `2026/Q2/31UFU_0_0/B04.tif` uses 256 × 256 internal blocks, compared with 1024 × 1024 for 2017–2025.
Its COG layout, DEFLATE compression and predictor, dimensions, type, nodata value, and overview levels are unchanged.
Windowed reads request more, smaller byte ranges for the same pixels.

`2026/Q1/` held 799 objects without a completion marker or manifest when inspected.
Do not use that unfinished transfer as data.

The additional `manifest_2026_Q2.parquet` brings the documented manifest glob count to 37 files.
Filter on `year <= 2025` to select the 36 quarters described by this collection.

## License

These bands mirror the Copernicus Sentinel-2 Global Mosaics under the [Legal Notice on the Use of Copernicus Sentinel Data and Service Information](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice).
They contain modified Copernicus Sentinel data.
Attribute the underlying imagery as "Copernicus Sentinel data 2017–2025".
Taylor Geospatial Engine's mirroring adds no restrictions.
