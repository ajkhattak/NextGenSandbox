# Terrain Rasters

`sandbox terrain` generates terrain rasters from a DEM for the whole area of a
geopackage, such as a hydrologic region or an island, and summarizes them for
each divide in a parquet file. It needs no gage ID, no configuration file, and
no `divide-attributes` layer, and it does not change the geopackage.

For the basins of individual gages, use `sandbox --subset` instead (see
[Configure Your Project](configuration.md#subsetting)).

## Run It

```bash
sandbox terrain /path/to/hi_ngen.gpkg --dem /path/to/DEM90.tif --output /path/to/hawaii
```

| Argument | Meaning |
|---|---|
| `GPKG` | Geopackage with a `divides` layer and a `flowpaths` or `flowlines` layer. |
| `--dem` | DEM that covers the geopackage, with elevations in meters: a file or VRT, or an `s3://` or `https://` address. |
| `--output` | Folder for the results. |
| `--aggregate-factor` | Coarsen the DEM by this factor first. Default `1`, the DEM's own resolution. |
| `--replace-existing` | Replace this geopackage's earlier results in the output folder, including its whole `dem/<name>/` folder. Without it, `sandbox terrain` stops when they exist. |

The DEM is cropped to the bounding box of the divides plus 2 km. Time and memory
grow with the number of DEM cells in that box, so use a coarser DEM, or
`--aggregate-factor`, for a large region.

## Results

```text
<output>/
  <name>_divide_attributes.parquet
  dem/<name>/
    dem.tif, dem_proj.tif, dem_corr.tif   # cropped, projected, depressions breached
    slope.tif, aspect.tif                 # degrees
    sca.tif, twi.tif
    dem_d8.tif, downslope_fp_length.tif, downslope_fp_distance_cat_outlet.tif
    giuh_minute.tif, downslope_giuh_cat_outlet.tif, giuh_*.tif
```

`<name>` is the geopackage's filename without `.gpkg`.

The parquet file has one row per `divide_id`, with `giuh`, `twi`, `width_dist`,
`N_nash_surface`, `K_nash_surface`, `terrain_slope`, and `terrain_aspect`. If the
geopackage has a `divide-attributes` layer, its other columns are included too.
A divide too small for the DEM gets default values, as in `sandbox --subset`.

!!! note
    `sandbox --conf` does not read the parquet file yet. It still reads the
    `divide-attributes` layer of each gage's geopackage.

## Projection

The rasters use an equal-area or conformal projection for the region, chosen
from the location of the divides, so that aspect is close to true north:

| Region | Projection |
|---|---|
| CONUS | EPSG:5070 |
| Alaska | EPSG:3338 |
| Hawaii | ESRI:102007 |
| Puerto Rico and Virgin Islands | EPSG:32161 |
