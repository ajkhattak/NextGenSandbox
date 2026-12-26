######################### INSTALL REQUIRED PACKAGES ############################
# STEP #1: The packages need to run Hydrofabric tools for subsetting basins.
#
# Modes:
#   --install  Install missing dependencies, then load/check them.
#   --check    Only load/check dependencies. Do not install anything.
#
# Default is --install to preserve direct use from RStudio and bootstrap.
################################################################################
args <- commandArgs(trailingOnly = TRUE)
mode <- Sys.getenv("SANDBOX_R_DEPS_MODE", unset = "install")

if ("--check" %in% args) {
  mode <- "check"
} else if ("--install" %in% args) {
  mode <- "install"
}

if (!mode %in% c("install", "check")) {
  stop("Invalid dependency mode: ", mode, ". Use --install or --check.")
}

os_type <- Sys.info()[["sysname"]]

# How to install missing subset dependencies on this platform. macOS uses the
# system R; ./bootstrap.sh --subset builds a managed R environment on Linux.
install_hint <- if (os_type == "Darwin") {
  paste0(
    "Install subset dependencies into your system R before running sandbox --subset:\n",
    "  Rscript \"$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R\" --install\n",
    "or, in RStudio, open src/sandbox_subset/install_load_libs.R and click Source."
  )
} else {
  paste0(
    "Install subset dependencies before running sandbox --subset:\n",
    "  ./bootstrap.sh --subset\n",
    "or run/source src/sandbox_subset/install_load_libs.R --install in your R environment."
  )
}

message("Checking R package dependencies for NextGenSandbox subset workflow...")
message("Dependency mode: ", mode)
message("R version: ", R.version.string)
message("Platform: ", os_type)

#custom_lib <- .libPaths()[1]

#dir.create(custom_lib, recursive = TRUE, showWarnings = FALSE)
#.libPaths(custom_lib)

options(repos = c(CRAN = "https://cloud.r-project.org"))

# R stops a download after 60 seconds by default, too short for zonal and
# WhiteboxTools (about 25 MB each) on a slow connection. A longer limit set with
# R_DEFAULT_INTERNET_TIMEOUT is kept.
options(timeout = max(600, getOption("timeout")))

build_jobs <- suppressWarnings(as.integer(
  Sys.getenv("SANDBOX_BUILD_JOBS", unset = "2")
))
if (is.na(build_jobs) || build_jobs < 1) {
  stop("SANDBOX_BUILD_JOBS must be a positive integer.")
}

if (Sys.info()['sysname'] == "Windows") {
  options(download.file.method = "curl", download.file.extra="-k -L")
}

cran_packages <- c(
  "whitebox", "Metrics", "dplyr", "glue", "magrittr", "raster",
  "jsonlite", "ggplot2", "pbapply", "yaml",
  "dataRetrieval", "exactextractr", "sf", "terra", "santoku", "arrow"
)

# GitHub packages are pinned to tested commits. Each commit was the tip of the
# repository's default branch when it was pinned; update it deliberately.
github_packages <- c(
  "owp-spatial/hfsubsetR" = "f319173af2c6bb55f913e353a1c7c3fc408fd0ad",
  "mikejohnson51/zonal"   = "8d932f3d419489f90e7ab6c6afa085791324dc46"
)

installed_remote_sha <- function(pkg) {
  sha <- tryCatch(
    utils::packageDescription(pkg)$RemoteSha,
    error = function(e) NULL,
    warning = function(w) NULL
  )
  if (is.null(sha) || is.na(sha) || !nzchar(sha)) NA_character_ else sha
}

install_pinned_github <- function(repo, ref) {
  remotes::install_github(
    repo,
    ref = ref,
    upgrade = "never",
    dependencies = c("Depends", "Imports", "LinkingTo"),
    build_vignettes = FALSE,
    Ncpus = build_jobs
  )
}

installed <- rownames(installed.packages())
missing_cran <- cran_packages[!cran_packages %in% installed]

install_r_package <- function(pkg) {
  if (pkg == "santoku") {
    message("Installing R package from R-universe: ", pkg)
    install.packages(
      pkg,
      repos = c(
        "https://hughjonesd.r-universe.dev",
        "https://cloud.r-project.org"
      ),
      dependencies = TRUE
    )
  } else {
    message("Installing CRAN package: ", pkg)
    install.packages(pkg, dependencies = TRUE)
  }
}

package_source_label <- function(pkg) {
  if (pkg == "santoku") {
    return("R-universe/installed")
  }

  "CRAN/installed"
}

if (mode == "install") {
  for (pkg in cran_packages) {
    if (!pkg %in% installed) {
      install_r_package(pkg)
    } else {
      message("Found ", package_source_label(pkg), " package: ", pkg)
    }
  }

  installed <- rownames(installed.packages())
  missing_cran <- cran_packages[!cran_packages %in% installed]
  if (length(missing_cran) > 0) {
    stop(
      "Failed to install required R package(s): ",
      paste(missing_cran, collapse = ", "),
      "\nInstall these packages in your R environment before running sandbox --subset."
    )
  }
} else {
  for (pkg in cran_packages) {
    if (pkg %in% installed) {
      message("Found ", package_source_label(pkg), " package: ", pkg)
    }
  }

  if (length(missing_cran) > 0) {
    stop(
      "Missing required R package(s): ",
      paste(missing_cran, collapse = ", "),
      "\n",
      install_hint
    )
  }
}

# The subset step reads gage metadata from the USGS Water Data API (the legacy
# NWIS WaterServices are decommissioned on February 22, 2027). That needs a dataRetrieval
# release with read_waterdata_monitoring_location(). Read the NAMESPACE file
# instead of loading the package, so an upgrade in this session is detected.
dataretrieval_has_waterdata_api <- function() {
  namespace_file <- system.file("NAMESPACE", package = "dataRetrieval")
  nzchar(namespace_file) &&
    any(grepl("read_waterdata_monitoring_location", readLines(namespace_file), fixed = TRUE))
}

if ("dataRetrieval" %in% rownames(installed.packages()) && !dataretrieval_has_waterdata_api()) {
  old_version <- as.character(utils::packageVersion("dataRetrieval"))
  if (mode == "install") {
    message(
      "Updating CRAN package dataRetrieval ", old_version,
      ": it lacks the USGS Water Data API functions"
    )
    install.packages("dataRetrieval", dependencies = TRUE)
    if (!dataretrieval_has_waterdata_api()) {
      stop(
        "dataRetrieval is still missing read_waterdata_monitoring_location() after the update.\n",
        "Update it in your R environment: install.packages(\"dataRetrieval\")"
      )
    }
  } else {
    stop(
      "dataRetrieval ", old_version, " is too old: it lacks ",
      "read_waterdata_monitoring_location(), which the subset step needs for the ",
      "USGS Water Data API.\n",
      install_hint
    )
  }
}

installed <- rownames(installed.packages())

if (mode == "install") {
  if (!requireNamespace("remotes", quietly = TRUE)) {
    message("Installing CRAN package: remotes")
    install.packages("remotes")
  } else {
    message("Found CRAN package: remotes")
  }
} else {
  if (!requireNamespace("remotes", quietly = TRUE)) {
    stop(
      "Missing required CRAN package: remotes\n",
      install_hint
    )
  } else {
    message("Found CRAN package: remotes")
  }
}

for (repo in names(github_packages)) {
  pkg <- basename(repo)
  ref <- github_packages[[repo]]
  if (requireNamespace(pkg, quietly = TRUE)) {
    installed_sha <- installed_remote_sha(pkg)
    if (!is.na(installed_sha) && installed_sha != ref) {
      if (mode == "install") {
        message(
          "Reinstalling GitHub package ", repo, " at pinned commit ", ref,
          " (installed: ", installed_sha, ")"
        )
        install_pinned_github(repo, ref)
      } else {
        warning(
          "GitHub package ", pkg, " is installed at ", installed_sha,
          " but NextGenSandbox pins ", ref, ".\n", install_hint,
          call. = FALSE
        )
      }
    }
  }

  if (!requireNamespace(pkg, quietly = TRUE)) {
    if (mode == "install") {
      message("Installing GitHub package: ", repo, " at pinned commit ", ref)
      install_pinned_github(repo, ref)
    } else {
      stop(
        "Missing required GitHub package: ",
        pkg,
        " (",
        repo,
        ")\n",
        install_hint
      )
    }
  } else {
    message("Found GitHub package: ", pkg)
  }
}

missing_github <- vapply(
  basename(names(github_packages)),
  function(pkg) !requireNamespace(pkg, quietly = TRUE),
  logical(1)
)

if (any(missing_github)) {
  stop(
    "Missing required GitHub package(s): ",
    paste(names(missing_github)[missing_github], collapse = ", "),
    "\n",
    if (mode == "install") {
      paste0(
        "If a download failed above, run the same command again. R stops a download after ",
        getOption("timeout"), " seconds;\non a slow connection, allow more time first: ",
        "export R_DEFAULT_INTERNET_TIMEOUT=1800\n"
      )
    },
    install_hint
  )
}

prepare_whitebox <- function(exe_path) {
  whitebox_data_dir <- file.path(whitebox::wbt_data_dir(), "WBT")
  dir.create(whitebox_data_dir, recursive = TRUE, showWarnings = FALSE)

  Sys.setenv(
    WHITEBOX_EXE = exe_path,
    R_WHITEBOX_EXE_PATH = exe_path
  )

  initialized <- whitebox::wbt_init(exe_path = exe_path)
  if (!isTRUE(initialized) || !whitebox::check_whitebox_binary()) {
    stop("WhiteboxTools executable could not be initialized: ", exe_path)
  }
}

# WhiteboxTools install (still sets env dynamically)
if (os_type == "Linux") {
  sandbox_build_dir <- Sys.getenv("SANDBOX_BUILD_DIR")

  # Ensure it exists
  if (sandbox_build_dir == "" || is.na(sandbox_build_dir)) {
   stop("SANDBOX_BUILD_DIR environment variable is not set. Please export SANDBOX_BUILD_DIR before running this script.")
 }

 wbt_expected <- file.path(
   sandbox_build_dir,
   "rvenv/venv_subset/lib/R/library/WBT/whitebox_tools"
   )

  if (file.exists(wbt_expected)) {

    prepare_whitebox(wbt_expected)
    message("Using existing WhiteboxTools: ", wbt_expected)
  } else {

    if (mode == "check") {
      stop(
        "WhiteboxTools executable not found: ",
        wbt_expected,
        "\n",
        install_hint
      )
    }

    message("WhiteboxTools not found. Installing...")

    custom_lib <- file.path(
      sandbox_build_dir,
      "rvenv/venv_subset/lib/R/library"
    )

    whitebox::install_whitebox(pkg_dir = custom_lib, force = TRUE)

    if (file.exists(wbt_expected)) {
     prepare_whitebox(wbt_expected)
     message("WhiteboxTools installed at: ", wbt_expected)
    } else {
     stop("WhiteboxTools installation failed!")
   }

 }
} else if (os_type == "Darwin") {
   if (!whitebox::check_whitebox_binary()) {
    if (mode == "check") {
      stop(
        "WhiteboxTools executable not found for the whitebox R package.\n",
        install_hint
      )
    }
    whitebox::install_whitebox()
    }
  }

#if (!whitebox::check_whitebox_binary()) {
#  whitebox::install_whitebox(pkg_dir = custom_lib, force = TRUE)
#  wbt_path <- list.files(custom_lib, pattern = "whitebox_tools$", recursive = TRUE, full.names = TRUE)
#  if (length(wbt_path) > 0) {
#    Sys.setenv(WHITEBOX_EXE = wbt_path[1])
#    whitebox::wbt_init(exe_path = Sys.getenv("WHITEBOX_EXE"))
#    message("WhiteboxTools executable set to: ", Sys.getenv("WHITEBOX_EXE"))
#  } else {
#    warning("Could not locate WhiteboxTools binary after install!")
#  }
#}


suppressPackageStartupMessages({
  library(zonal)
  library(whitebox)
  library(sf)
  library(terra)
  library(exactextractr)
  library(dplyr)
  library(magrittr)
  library(glue)
  library(raster)
  library(jsonlite)
  library(ggplot2)
  library(Metrics)
  library(pbapply)
  library(parallel)
  library(yaml)
  library(dataRetrieval)
})

message("R package dependency check complete.")

###########
# if(!requireNamespace("remotes", quietly=TRUE))
#   install.packages("remotes")
# 
# if(!requireNamespace("hfsubsetR", quietly=TRUE))
#   remotes::install_github("owp-spatial/hfsubsetR", ref = "f319173af2c6bb55f913e353a1c7c3fc408fd0ad")
# 
# if(!requireNamespace("zonal", quietly=TRUE))
#   remotes::install_github("mikejohnson51/zonal", ref = "8d932f3d419489f90e7ab6c6afa085791324dc46")
# 
# if(!requireNamespace("whitebox", quietly=TRUE)) {
#   install.packages("whitebox")
#   whitebox::install_whitebox()
# }
# 
# if(!requireNamespace("Metrics", quietly=TRUE))
#   install.packages("Metrics")
# 
# if(!requireNamespace("dplyr", quietly=TRUE))
#    install.packages("dplyr")
# 
# 
# if(!requireNamespace("glue", quietly=TRUE)) {
#   install.packages("glue")
# }
#   
# 
# if(!requireNamespace("raster", quietly=TRUE))
#    install.packages("raster")
# 
# if(!requireNamespace("jsonlite", quietly=TRUE))
#    install.packages("jsonlite")
# 
# if(!requireNamespace("ggplot2", quietly=TRUE))
#    install.packages("ggplot2")
# 
# if(!requireNamespace("pbapply", quietly=TRUE))
#    install.packages("pbapply")
# 
# if(!requireNamespace("yaml", quietly=TRUE))
#    install.packages("yaml")
# 
# if(!requireNamespace("dataRetrieval", quietly=TRUE)) 
#    install.packages("dataRetrieval")
# 
# if(!requireNamespace("exactextractr", quietly=TRUE)) 
#   install.packages("exactextractr")
# 
# library(zonal)
# library(whitebox)
# library(sf)
# library(terra)
# library(exactextractr)
# library(dplyr)
# suppressPackageStartupMessages(library(glue))
# library(raster)
# suppressPackageStartupMessages(library(raster))
# library(jsonlite)
# library(ggplot2)
# library(Metrics)
# library(pbapply)
# library(parallel)
# library(yaml)
# library(dataRetrieval)
