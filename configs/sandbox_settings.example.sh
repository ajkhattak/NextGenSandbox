# NextGenSandbox settings for this computer.
#
# To change a setting, uncomment its line and edit it, then run
#   source ./sandbox_activate.sh
#
# Laptop or workstation: you usually don't need to change anything.
# HPC: set the items under "HPC: set these" below. Everything after that is
# optional; leave it commented out unless you need it.

# =============================================================================
# HPC: set these
# =============================================================================

# --- Modules -----------------------------------------------------------------
# Load a compiler, MPI, CMake, and NetCDF built with the same compiler family.
# GCC with a GCC-built OpenMPI is the recommended starting point.
#
# module --force purge
# module load gcc/<version>
# module load openmpi/<version-built-with-gcc>
# module load sqlite/3.35.5
# module load udunits/2.2.28
# module load cmake/3.20.0
# module load netcdf-fortran/<version-built-with-gcc>
#
# To run only in the container (docs/container_hpc.md), load
# Apptainer and none of the modules above, which can conflict with it:
#
# module --force purge
# module load apptainer
#
# Then run ./bootstrap.sh --container once and source sandbox_activate.sh
# again. It supplies container helpers, cache paths, and a private Python
# environment for the launcher. No native model build is needed.
# export SANDBOX_CONTAINER_IMAGE=/path/to/nextgen-sandbox.sif  # optional

# --- Boost -------------------------------------------------------------------
# ngen needs Boost 1.86 or newer. Load a Boost module above, or point
# BOOST_ROOT to a Boost directory that contains its headers, such as a module's
# installation directory (no need to load that module):
# export BOOST_ROOT="/path/to/Boost/<version>"
# Or download Boost once, outside this file, in the directory where it should
# be kept, then set BOOST_ROOT to the extracted folder:
#   BOOST_VERSION=1.88.0  # Example; choose the version you need.
#   wget -O "boost_${BOOST_VERSION//./_}.tar.gz" "https://archives.boost.io/release/$BOOST_VERSION/source/boost_${BOOST_VERSION//./_}.tar.gz"
#   tar -xzf "boost_${BOOST_VERSION//./_}.tar.gz"

# --- Build directory ---------------------------------------------------------
# Compiled software and environments go here; the default is
# $SANDBOX_REPO/build. Use one folder per compiler stack, on project or scratch
# storage rather than a small home directory.
#
# export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/gcc"

# --- Data directory ----------------------------------------------------------
# Downloaded data, such as the hydrofabric that sandbox --subset fetches, goes
# here; the default is $SANDBOX_REPO/data. Set it if the repository is not on
# project or scratch storage.
#
# export SANDBOX_DATA_DIR="/scratch/$USER/sandbox_data"

# =============================================================================
# Optional
# =============================================================================

# --- NetCDF ------------------------------------------------------------------
# Found automatically from nf-config once the NetCDF module is loaded. Set
# NETCDF_ROOT only if ./bootstrap.sh --check reports "NETCDF_ROOT is not set":
# export NETCDF_ROOT="/path/to/netcdf-fortran"

# --- Build parallelism -------------------------------------------------------
# Compiler processes run at once while building (default 2). Raise it only when
# the build node has enough memory for more.
# export SANDBOX_BUILD_JOBS=2

# --- USGS Water Data API -----------------------------------------------------
# Streamflow downloads and calibration without local observations use the USGS
# Water Data API, which limits requests per hour. A free key from
# https://api.waterdata.usgs.gov/signup/ raises the limit to 1,000 per hour.
# This file is ignored by Git; keep the key out of shared scripts.
# export API_USGS_PAT="your-key"

# --- Environment build tool: pixi or conda -----------------------------------
# ./bootstrap.sh builds the Python and R environments with pixi (locked
# versions from pixi.lock). If it finds no pixi, it installs one into
# $SANDBOX_BUILD_DIR/pixi. To build with your own conda instead, load conda
# (for example: module load conda/<version>) and set:
# export SANDBOX_ENV_TOOL=conda
#
# To use a pixi you installed yourself outside ~/.pixi, set its location:
# export PIXI_HOME="/path/to/pixi"

# --- Compilers ---------------------------------------------------------------
# By default sandbox_activate.sh uses the MPI wrappers on PATH (mpicc, mpicxx,
# mpifort). Set these only to use other compilers; values set here are kept.
#
# export CC="/path/to/compiler"
# export CXX="/path/to/compiler"
# export FC="/path/to/compiler"
# export F90="$FC"
# export F77="$FC"

# --- Several setups side by side --------------------------------------------
# To keep several setups side by side (compiler stacks, clusters, build types),
# copy this file to sandbox_settings_<name>.sh, give each its own
# SANDBOX_BUILD_DIR, and select one with:
#   export SANDBOX_SETTINGS=sandbox_settings_<name>.sh
#   source ./sandbox_activate.sh
#
# For example, an Intel build alongside GCC in sandbox_settings_intel.sh, with
# Intel-built MPI, NetCDF, and supporting libraries:
#
#   module load intel/<version>
#   module load openmpi/<version-built-with-intel>
#   export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/intel"
