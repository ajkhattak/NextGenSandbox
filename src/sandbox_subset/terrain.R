#!/usr/bin/env Rscript

# Generate terrain rasters (TWI, GIUH travel time, flowpath length, slope,
# aspect) for the whole area of a geopackage, and summarize them for each divide
# in a parquet file. The geopackage is only read. Run by `sandbox terrain`, which
# checks the arguments; see docs/terrain.md.
#
# With RASTERS, a folder of rasters from an earlier run, only the summary is
# computed, and DEM and AGGREGATE_FACTOR are not used. Otherwise RASTERS is "".
#
# With NLCD, a land cover raster, the vegetation type is computed too. Otherwise
# NLCD is "".
#
# Usage: Rscript terrain.R GPKG DEM RASTERS OUTPUT_DIR AGGREGATE_FACTOR NLCD SANDBOX_DIR

Sys.setenv("AWS_NO_SIGN_REQUEST" = "YES")

TERRAIN_BUFFER_M <- 2000

# Projection for the rasters, in meters, close to true north for the area:
# aspect is measured from the grid's north, which in CONUS Albers is 38 degrees
# off in Hawaii.
terrain_crs <- function(lon, lat) {
  if (lat > 50) {
    "EPSG:3338"      # Alaska Albers
  } else if (lon < -150 && lat < 30) {
    "ESRI:102007"    # Hawaii Albers
  } else if (lon > -70 && lat < 20) {
    "EPSG:32161"     # Puerto Rico and Virgin Islands
  } else {
    "EPSG:5070"      # CONUS Albers
  }
}

# Bounding box of the divides plus a buffer, as a polygon in `crs`. The edges get
# extra points, so that they stay correct when projected to the DEM's CRS.
terrain_area <- function(divides, crs, buffer_m = TERRAIN_BUFFER_M) {
  box <- sf::st_bbox(sf::st_transform(sf::st_geometry(divides), crs))
  box <- box + c(-buffer_m, -buffer_m, buffer_m, buffer_m)
  sf::st_segmentize(sf::st_as_sfc(box), dfMaxLength = 10000)
}

read_terrain_divides <- function(gpkg) {
  layers <- sf::st_layers(gpkg)$name
  if (!"divides" %in% layers) {
    stop(sprintf("%s has no 'divides' layer. Its layers: %s", gpkg, toString(layers)), call. = FALSE)
  }
  if (!any(c("flowlines", "flowpaths") %in% layers)) {
    stop(sprintf("%s has no 'flowpaths' or 'flowlines' layer, which GIUH needs.", gpkg), call. = FALSE)
  }

  divides <- sf::read_sf(gpkg, "divides")
  if (!"divide_id" %in% names(divides) || nrow(divides) == 0) {
    stop(sprintf("The 'divides' layer of %s has no divides with a divide_id.", gpkg), call. = FALSE)
  }
  if (is.na(sf::st_crs(divides))) {
    stop(sprintf("The 'divides' layer of %s has no coordinate reference system.", gpkg), call. = FALSE)
  }
  divides
}

# The geopackage's own divide attributes, or only the divide IDs without them.
source_divide_attributes <- function(gpkg, divide_ids) {
  if (!"divide-attributes" %in% sf::st_layers(gpkg)$name) {
    message("No 'divide-attributes' layer: the parquet file will have the computed attributes only.")
    return(data.frame(divide_id = divide_ids))
  }

  attributes <- as.data.frame(suppressWarnings(
    sf::st_read(gpkg, layer = "divide-attributes", quiet = TRUE)
  ))
  check_same_divides(divide_ids, attributes$divide_id, "divides", "divide-attributes")
  attributes
}

# Rasters that the summary reads. They depend on the DEM and the flowpaths, not on
# the divides. Keep in step with RASTERS in src/sandbox_workflow/terrain.py.
SUMMARIZED_RASTERS <- c("slope.tif", "aspect.tif", "twi.tif", "downslope_fp_length.tif", "giuh_minute.tif")

# Make existing rasters available in dem/ as links. The summary only reads them;
# the rasters it writes, which depend on the divides, are new files in dem/.
link_rasters <- function(rasters, divides, crs) {
  for (name in SUMMARIZED_RASTERS) {
    if (!file.symlink(file.path(rasters, name), file.path("dem", name))) {
      stop(sprintf("Could not link %s", file.path(rasters, name)), call. = FALSE)
    }
  }

  raster <- terra::rast(file.path("dem", "slope.tif"))
  box <- sf::st_bbox(sf::st_transform(sf::st_geometry(divides), terra::crs(raster)))
  extent <- as.vector(terra::ext(raster))
  if (box["xmin"] < extent["xmin"] || box["xmax"] > extent["xmax"] ||
      box["ymin"] < extent["ymin"] || box["ymax"] > extent["ymax"]) {
    stop(sprintf(
      "The rasters in %s do not cover the divides of this geopackage. Use other rasters, or generate them with --dem FILE --rebuild",
      rasters
    ), call. = FALSE)
  }
  if (!terra::same.crs(raster, crs)) {
    message(sprintf(
      "WARNING: these rasters are not in %s, the projection for this area. terrain_aspect is measured from their own grid north.",
      crs
    ))
  }
}

run_terrain <- function(gpkg, dem, existing_rasters, output_dir, aggregate_factor, nlcd) {
  name <- tools::file_path_sans_ext(basename(gpkg))
  rasters <- file.path(output_dir, "dem", name)
  parquet <- file.path(output_dir, paste0(name, "_divide_attributes.parquet"))
  work_dir <- file.path(output_dir, paste0(".", name, "_terrain_work"))
  reuse <- nzchar(existing_rasters)

  divides <- read_terrain_divides(gpkg)
  attributes <- source_divide_attributes(gpkg, divides$divide_id)
  check_same_divides(divides$divide_id, attributes$divide_id, "divides", "the attributes")

  center <- sf::st_bbox(sf::st_transform(sf::st_as_sfc(sf::st_bbox(divides)), 4326))
  crs <- terrain_crs(mean(center[c("xmin", "xmax")]), mean(center[c("ymin", "ymax")]))

  # Work in a separate folder, so that results only appear when complete. A
  # folder left by a failed run is started again.
  unlink(work_dir, recursive = TRUE)
  dir.create(file.path(work_dir, "dem"), recursive = TRUE)
  setwd(work_dir)
  whitebox::wbt_wd(getwd())

  if (reuse) {
    cat(sprintf("%d divides; reusing the rasters in %s\n", nrow(divides), existing_rasters))
    link_rasters(existing_rasters, divides, crs)
  } else {
    cat(sprintf("%d divides; generating rasters in %s\n", nrow(divides), crs))
    GetDEM(
      gpkg,
      dem,
      aggregate_factor = aggregate_factor,
      area = terrain_area(divides, crs),
      crs = crs
    )
  }
  # The models read the vegetation types and their fractions, not only the main type.
  vegetation <- list(enabled = nzchar(nlcd), nlcd_path = nlcd, method = "fraction")
  if (!vegetation$enabled && "IVGTYP_nlcd" %in% names(attributes)) {
    message("NOTE: IVGTYP_nlcd is copied from the geopackage. To compute it, give the NLCD raster.")
  }
  computed <- ComputeDivideAttributes(gpkg, vegetation)

  # The metadata tells `sandbox terrain` which NLCD file the vegetation is from.
  attributes <- arrow::arrow_table(join_divide_attributes(attributes, computed))
  attributes$metadata$sandbox_nlcd <- nlcd
  arrow::write_parquet(attributes, "attributes.parquet")

  setwd(output_dir)
  moved <- TRUE
  if (!reuse) {
    unlink(rasters, recursive = TRUE)
    dir.create(dirname(rasters), recursive = TRUE, showWarnings = FALSE)
    moved <- file.rename(file.path(work_dir, "dem"), rasters)
  }
  moved <- moved && file.rename(file.path(work_dir, "attributes.parquet"), parquet)
  if (!moved) {
    stop(sprintf("Could not move the results from %s to %s", work_dir, output_dir), call. = FALSE)
  }
  unlink(work_dir, recursive = TRUE)

  cat(sprintf(
    "\nRasters          : %s\nDivide attributes: %s\n",
    if (reuse) paste(existing_rasters, "(reused)") else rasters, parquet
  ))
}

main <- function(args) {
  if (length(args) != 7) {
    stop("Usage: Rscript terrain.R GPKG DEM RASTERS OUTPUT_DIR AGGREGATE_FACTOR NLCD SANDBOX_DIR")
  }
  subset_dir <- file.path(args[7], "src/sandbox_subset")

  # Only check and load the R packages; `install_load_libs.R --install` installs them.
  Sys.setenv(SANDBOX_R_DEPS_MODE = "check")
  suppressMessages(source(file.path(subset_dir, "install_load_libs.R")))
  source(file.path(subset_dir, "custom_functions.R"))

  run_terrain(args[1], args[2], args[3], args[4], as.integer(args[5]), args[6])
}

if (sys.nframe() == 0) {
  tryCatch(main(commandArgs(trailingOnly = TRUE)), error = function(e) {
    message("ERROR: ", conditionMessage(e))
    quit(status = 1, save = "no")
  })
}
