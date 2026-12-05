# NextGenSandbox site settings.
#
# sandbox_activate.sh copies this file to sandbox_settings.sh in the repository
# folder the first time it runs, then loads it every time it is sourced. Edit
# sandbox_settings.sh, not this example. It is yours: git ignores it, and
# repository updates never change it.
#
# Everything here is optional. On a laptop or workstation where compilers, MPI,
# NetCDF, and CMake are already on PATH (for example, from Homebrew), leave it
# all commented out. On HPC systems, load your modules here.
#
# SANDBOX_REPO (the repository folder) is already set when this file runs.

# --- Modules (HPC) -----------------------------------------------------------
# GCC with a GCC-built OpenMPI is the recommended HPC starting point. Load
# NetCDF and other compiled libraries built with the same compiler family.
#
# module --force purge
# module load gcc/<version>
# module load openmpi/<version-built-with-gcc>
# module load sqlite/3.35.5
# module load udunits/2.2.28
# module load cmake/3.20.0
# module load netcdf-fortran/<version-built-with-gcc>
# module load conda/2026.03   # only when building with conda instead of pixi

# --- Build directory ---------------------------------------------------------
# Keep every compiler-dependent build in its own directory. The default is
# $SANDBOX_REPO/build. Use project or scratch storage on HPC systems.
#
# export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/gcc"
# export SANDBOX_BUILD_JOBS=2

# --- Compilers ---------------------------------------------------------------
# By default sandbox_activate.sh uses the MPI wrappers on PATH (mpicc, mpicxx,
# mpifort).
# Values set here are kept instead.
#
# export CC="/path/to/compiler"
# export CXX="/path/to/compiler"
# export FC="/path/to/compiler"
# export F90="$FC"
# export F77="$FC"

# --- Libraries ---------------------------------------------------------------
# NETCDF_ROOT defaults to `nf-config --prefix` when nf-config is on PATH.
# export NETCDF_ROOT="$(nf-config --prefix)"
#
# Boost headers for ngen (version 1.86 or newer). Loading a Boost module is
# unnecessary when BOOST_ROOT points to an existing Boost directory.
# export BOOST_ROOT="/path/to/boost"
# A module installation directory can also be used without loading its module:
# export BOOST_ROOT="/path/to/Boost/<version>"
# Or download Boost once, outside this file, in the directory where it should
# be kept, then set BOOST_ROOT above:
#   BOOST_VERSION=1.88.0  # Example; choose the version you need.
#   wget -O "boost_${BOOST_VERSION//./_}.tar.gz" "https://archives.boost.io/release/$BOOST_VERSION/source/boost_${BOOST_VERSION//./_}.tar.gz"
#   tar -xzf "boost_${BOOST_VERSION//./_}.tar.gz"

# --- Environment build tool: pixi or conda ------------------------------------
# ./bootstrap.sh builds the Python and R environments with pixi when it finds
# it (locked versions from pixi.lock), otherwise with your own conda. Choose
# explicitly with auto (the default), pixi, or conda:
# export SANDBOX_ENV_TOOL=conda
#
# Needed only if pixi was installed outside ~/.pixi. Use the same location
# given to the pixi installer.
# export PIXI_HOME="/path/to/pixi"

# --- USGS Water Data API --------------------------------------------------------
# Streamflow downloads and calibration without local observations use the USGS
# Water Data API, which limits requests per hour. A free key from
# https://api.waterdata.usgs.gov/signup/ raises the limit to 1,000 per hour.
# This file is ignored by Git; keep the key out of shared scripts.
# export API_USGS_PAT="your-key"

# --- Other setups (optional) -------------------------------------------------
# To keep several setups side by side (compiler stacks, clusters, build types),
# copy this file to sandbox_settings_<name>.sh, give each its own
# SANDBOX_BUILD_DIR, and select one with:
#   SANDBOX_SETTINGS=sandbox_settings_<name>.sh source ./sandbox_activate.sh
#
# For example, an Intel build alongside GCC in sandbox_settings_intel.sh, with
# Intel-built MPI, NetCDF, and supporting libraries:
#
#   module load intel/<version>
#   module load openmpi/<version-built-with-intel>
#   export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/intel"
