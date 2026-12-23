# Terrain Rasters

`sandbox terrain` generates terrain rasters from a DEM for the whole area of a
geopackage, such as a hydrologic region or an island, and summarizes them for
each divide in a parquet file. It needs no gage ID and no `divide-attributes`
layer, and it does not change the geopackage.

Most users do not need it: the [NextGenSandbox hydrofabric](https://zenodo.org/records/25265509)
that `sandbox --subset` downloads already has these attributes. It is a one-time
step for preparing another hydrofabric, so its settings are not part of
`sandbox_config.yaml`.

For the basins of individual gages, use `sandbox --subset` instead (see
[Configuration Reference](configuration_reference.md#subsetting)).

## One Geopackage

```bash
sandbox terrain /path/to/hi_ngen.gpkg --dem /path/to/DEM90.tif --output /path/to/hawaii
```

| Argument | Meaning |
|---|---|
| `GPKG` | Geopackage with a `divides` layer and a `flowpaths` or `flowlines` layer. |
| `--dem` | DEM that covers the geopackage, with elevations in meters: a file or VRT, or an `s3://` or `https://` address. Not needed when rasters are reused. |
| `--output` | Folder for the results. |
| `--rasters` | Reuse the rasters in this folder (see [Reuse Rasters](#reuse-rasters)). |
| `--nlcd` | NLCD land cover raster. Also computes the vegetation type, `IVGTYP_nlcd`. |
| `--rebuild` | Generate the rasters again from `--dem`, replacing the whole `dem/<name>/` folder in the output folder. |
| `--aggregate-factor` | Coarsen the DEM by this factor first. Default `1`, the DEM's own resolution. |

The DEM is cropped to the bounding box of the divides plus 2 km. Time and memory
grow with the number of DEM cells in that box, so use a coarser DEM, or
`--aggregate-factor`, for a large region.

## Several Geopackages

List them in a configuration file. Copy `configs/terrain_config.yaml` and edit it:

```yaml
terrain:
  gpkgs: "/path/to/hydrofabric/HUC_VPUID*.gpkg"   # one file, a pattern, or a list
  dem: "/path/to/DEM90.tif"
  output_dir: "/path/to/output"
  combined_parquet: true
```

```bash
sandbox terrain -i terrain_config.yaml
sandbox terrain -i terrain_config.yaml --resume    # skip those already done
sandbox terrain -i terrain_config.yaml --rebuild   # generate all rasters again
```

| Setting | Meaning |
|---|---|
| `gpkgs` | A geopackage, a pattern, or a list of them. Results are named after each file, so the names must differ. |
| `dem` | As `--dem`. |
| `output_dir` | As `--output`, for all geopackages. |
| `rasters` | As `--rasters`. With several geopackages, `*` stands for what `*` matches in `gpkgs`: with the pattern above, `/path/to/dem/VPUID*` is `/path/to/dem/VPUID09` for `HUC_VPUID09.gpkg`. |
| `nlcd` | As `--nlcd`. |
| `aggregate_factor` | As `--aggregate-factor`. |
| `combined_parquet` | `true` also writes the attributes of all geopackages to `combined_divide_attributes.parquet`. Default `false`. |
| `base_gpkg`, `output_gpkg` | Write the attributes to a geopackage (see [Write a Geopackage](#write-a-geopackage)). |

Relative paths are taken from the folder of the configuration file. All
geopackages are checked first, and nothing runs if one has a problem. They then
run one after another; if one fails, the others still run, the failed ones are
listed at the end, and the combined file is not written. `--resume` skips a
geopackage that has a parquet file, whatever settings it was made with, except
that with `nlcd` its vegetation type must come from that file. The combined file
needs the same columns in every geopackage, and divide IDs that are in only one
of them.

## Write a Geopackage

To put the attributes in a hydrofabric geopackage, such as one that covers all
regions, name it and the new file in the configuration file:

```yaml
terrain:
  gpkgs: "/path/to/hydrofabric/HUC_VPUID*.gpkg"
  dem: "/path/to/DEM90.tif"
  nlcd: "/path/to/Annual_NLCD_LndCov_2021_CU_C1V1.tif"
  output_dir: "/path/to/output"
  base_gpkg: "/path/to/conus.gpkg"
  output_gpkg: "/path/to/conus_new_attributes.gpkg"
```

- `output_gpkg` is a copy of `base_gpkg` with the computed attributes replaced in
  its `divide-attributes` layer. Everything else stays the same, and `base_gpkg`
  is not changed.
- `base_gpkg` must have the same divides as the geopackages in `gpkgs`. This is
  checked before anything runs.
- `output_gpkg` must not exist yet, and is written only when all geopackages are
  done.
- Without `nlcd`, `IVGTYP_nlcd` stays as it is in `base_gpkg`.

## Reuse Rasters

When the output folder already has this geopackage's rasters, `sandbox terrain`
reuses them and only computes the divide attributes again, replacing the parquet
file:

```bash
sandbox terrain /path/to/hi_ngen.gpkg --output /path/to/hawaii            # reuse
sandbox terrain /path/to/hi_ngen.gpkg --dem /path/to/DEM90.tif --output /path/to/hawaii --rebuild
```

To reuse rasters that are elsewhere, such as those `sandbox --subset` kept, name
their folder with `--rasters`. It is only read, and only the parquet file is
written to the output folder:

```bash
sandbox terrain /path/to/HUC_VPUID09.gpkg --rasters /path/to/dem/VPUID09 --output /path/to/attributes
```

`rasters.json` records the DEM, `--aggregate-factor`, and geopackage that rasters
were made from. If you give another DEM or factor, or the DEM file has changed,
`sandbox terrain` stops instead of reusing them. If the geopackage has changed, it
says so: GIUH depends on the flowpaths, so use `--rebuild` if those changed.
Rasters without a `rasters.json` are reused with a note.

## Results

```text
<output>/
  <name>_divide_attributes.parquet
  dem/<name>/
    rasters.json                          # what the rasters were made from
    dem.tif, dem_proj.tif, dem_corr.tif   # cropped, projected, depressions breached
    slope.tif, aspect.tif                 # degrees
    sca.tif, twi.tif
    dem_d8.tif, downslope_fp_length.tif, downslope_fp_distance_cat_outlet.tif
    giuh_minute.tif, downslope_giuh_cat_outlet.tif, giuh_*.tif
```

`<name>` is the geopackage's filename without `.gpkg`.

The parquet file has one row per `divide_id`, with `giuh`, `twi`, `width_dist`,
`N_nash_surface`, `K_nash_surface`, `terrain_slope` (degrees), and
`terrain_aspect`. With an NLCD raster it also has `IVGTYP_nlcd`: the two main
vegetation types of the divide and their fractions. If the geopackage has a
`divide-attributes` layer, its other columns are included too.
A divide too small for the DEM gets default values, as in `sandbox --subset`.

To use the parquet file in `sandbox --conf`, set `general.divide_attributes` (see
[Divide attributes from a parquet file](configuration_reference.md#divide-attributes-from-a-parquet-file)).
`--conf` also needs the soil, groundwater, and land cover attributes, which the
file has only if the geopackage had a `divide-attributes` layer.

## Projection

The rasters use an equal-area or conformal projection for the region, chosen
from the location of the divides, so that aspect is close to true north:

| Region | Projection |
|---|---|
| CONUS | EPSG:5070 |
| Alaska | EPSG:3338 |
| Hawaii | ESRI:102007 |
| Puerto Rico and Virgin Islands | EPSG:32161 |
