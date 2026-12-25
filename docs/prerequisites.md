# Build Prerequisites

These prerequisites are for [native installation](install_native.md) only.
For a container, skip this page and follow [container setup](container.md).

Use a machine or HPC node with internet access where you can build software.
Have Git, Bash, `curl` or `wget`, `tar`, `gzip`, and either `sha256sum` or
`shasum` available. Sandbox supplies Python; you don't need a system Python.

| Platform | Python environments | R for hydrofabric subsetting |
| --- | --- | --- |
| Linux x86-64 | Sandbox uses pixi and installs it if needed. | Sandbox installs R and its packages. |
| Other Linux architectures | Provide conda before building. | Sandbox installs R and its packages. |
| Apple Silicon with macOS 14 or later | Sandbox uses pixi and installs it if needed. | Provide system R and install the subsetting packages. |
| Other Macs | Provide conda before building. | Provide system R and install the subsetting packages. |

If you [choose conda instead of pixi](install_details.md#build-with-conda-instead-of-pixi),
provide conda yourself on any platform. On macOS, follow the [Mac steps](#macos)
below before running `./bootstrap.sh --all`.

The native build also compiles ngen, the models, and t-route from source.
Install the following tools and libraries, or load them as modules on HPC:

| Component | Version | Needed by |
| --- | --- | --- |
| C and C++ compilers | C++17 support, such as GCC or Apple Clang | ngen (C++17) |
| Fortran compiler | gfortran, or Intel Fortran | models, t-route |
| MPI, with `mpicc`, `mpicxx`, and `mpifort` | OpenMPI recommended | ngen, models, t-route |
| CMake | 3.17 or newer | ngen, models |
| NetCDF C and Fortran, with `nf-config` | 4.7.4 or newer | ngen, models, t-route |
| Boost headers | 1.86 or newer | ngen |
| UDUNITS2 | 2.0 or newer | ngen |
| SQLite3 | any recent | ngen |

Install the development packages, with headers, not only the runtime
libraries.

## Prepare Your Platform

- **HPC systems.** Load them as modules in `sandbox_settings.sh` (see
  [Install in Detail: Step 2](install_details.md#step-2-review-your-site-settings)).
  `utils/setup_hpc.sh` shows an example module set.
- **Linux.** Use your distribution's packages. `utils/setup_ec2.sh` lists the
  packages for dnf-based systems such as Amazon Linux, and can build NetCDF,
  NetCDF-Fortran, and UDUNITS2 from source where the distribution has none.
- **macOS.** Use Homebrew: the macOS build of the models expects Homebrew's
  `gcc` and `netcdf-fortran`.
- **Boost.** Distribution packages are often older than 1.86. ngen uses only
  Boost's headers, so an unpacked Boost release is enough: set `BOOST_ROOT` to
  it in `sandbox_settings.sh`, whose comments show where to get it.

### HPC

Ask your site for a matched compiler, MPI, and NetCDF-Fortran module stack,
plus CMake, UDUNITS2, SQLite3, and Boost headers. Module names and versions
are site-specific; do not copy another cluster's names unchanged. Record
the module loads in `sandbox_settings.sh` after cloning, as explained in
[site settings](install_details.md#step-2-review-your-site-settings).

### Ubuntu or Debian

With administrator rights, install the native development packages:

```bash
sudo apt-get update
sudo apt-get install -y build-essential gfortran cmake git curl bzip2 \
  openmpi-bin libopenmpi-dev libnetcdf-dev libnetcdff-dev \
  libudunits2-dev libsqlite3-dev libexpat1-dev
```

Also provide Boost 1.86 or newer. For example, download its headers into a
folder you can keep, without changing compiler versions:

```bash
mkdir -p "$HOME/opt"
curl -fL https://archives.boost.io/release/1.88.0/source/boost_1_88_0.tar.bz2 \
  -o "$HOME/opt/boost_1_88_0.tar.bz2"
tar -xjf "$HOME/opt/boost_1_88_0.tar.bz2" -C "$HOME/opt"
```

After cloning Sandbox, set `export BOOST_ROOT="$HOME/opt/boost_1_88_0"` in
`sandbox_settings.sh`. If your distribution already provides suitable Boost
headers, use those instead. Without administrator rights, ask for the
development packages or use the [container route](container.md).

### macOS

Install Apple's Command Line Tools and [Homebrew](https://brew.sh/) if they
are not present. The tools installer opens a dialog; finish it before the
Homebrew command:

```bash
xcode-select --install
brew install cmake open-mpi gcc netcdf netcdf-fortran udunits sqlite boost
brew install --cask r-app
```

If the Command Line Tools or R are already installed, do not reinstall them.
The native build needs Boost 1.86 or newer. Use CRAN's R (`r-app`), not the
Homebrew `r` formula, to use ready-made R packages. After cloning and
activating Sandbox, follow [R package installation](install_details.md#macos)
from the repository folder. The one-command build checks those packages
before starting. No simulation data is needed.

## Check Them

`./bootstrap.sh --all` checks all of them before it builds anything. It builds
a small test program with each compiler, checks that the Fortran compiler can
use NetCDF-Fortran's `netcdf` module, and looks for MPI, Boost, SQLite3,
UDUNITS2, and NetCDF the way ngen's build looks for them. It lists each problem
with a hint, and builds nothing until all are fixed (see
[Install With One Command](install_native.md#install-with-one-command)).

`./bootstrap.sh --check` reports the MPI compiler wrappers, the compilers they
use, and NetCDF (`nf-config` and `NETCDF_ROOT`). When you build one step at a
time, CMake, Boost, UDUNITS2, and SQLite3 are checked when
`./bootstrap.sh --ngen` configures ngen; a missing or too old one stops the
build with its name.
