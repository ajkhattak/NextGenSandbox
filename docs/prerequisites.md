# Build Prerequisites

`./bootstrap.sh` builds ngen, the models, and t-route from source, against the
compilers and libraries below. Install them yourself, or on HPC load them as
modules, before building ngen
([Step 5](install.md#step-5-build-ngen-models-and-t-route) of the
installation). The Python and R environments need none of them: pixi installs
those.

| Component | Version | Needed by |
| --- | --- | --- |
| C and C++ compilers | GCC 11 or newer, or Apple Clang | ngen (C++20) |
| Fortran compiler | gfortran, or Intel Fortran | models, t-route |
| MPI, with `mpicc`, `mpicxx`, and `mpifort` | OpenMPI recommended | ngen, models, t-route |
| CMake | 3.17 or newer | ngen, models |
| NetCDF C and Fortran, with `nf-config` | 4.7.4 or newer | ngen, models, t-route |
| Boost headers | 1.86 or newer | ngen |
| UDUNITS2 | 2.0 or newer | ngen |
| SQLite3 | any recent | ngen |

Install the development packages, with headers, not only the runtime
libraries.

## Where They Come From

- **HPC systems.** Load them as modules in `sandbox_settings.sh` (see
  [Step 2](install.md#step-2-review-your-site-settings)).
  `utils/setup_hpc.sh` shows an example module set.
- **Linux.** Use your distribution's packages. `utils/setup_ec2.sh` lists the
  packages for dnf-based systems such as Amazon Linux, and can build NetCDF,
  NetCDF-Fortran, and UDUNITS2 from source where the distribution has none.
- **macOS.** Use Homebrew: the macOS build of the models expects Homebrew's
  `gcc` and `netcdf-fortran`.
- **Boost.** Distribution packages are often older than 1.86. ngen uses only
  Boost's headers, so an unpacked Boost release is enough: set `BOOST_ROOT` to
  it in `sandbox_settings.sh`, whose comments show where to get it.

## Check Them

`./bootstrap.sh --check` reports the MPI compiler wrappers, the compilers they
use, and NetCDF (`nf-config` and `NETCDF_ROOT`). CMake, Boost, UDUNITS2, and
SQLite3 are checked when `./bootstrap.sh --ngen` configures ngen; a missing or
too old one stops the build with its name.
