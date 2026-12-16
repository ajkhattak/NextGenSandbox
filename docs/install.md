# Install and Verify NextGenSandbox

This guide explains how to install NextGenSandbox and verify that its core
workflow runs on a new machine.

- Use the [Quick Path](#quick-path) for the shortest first-time setup.
- Use the [Detailed Installation](#detailed-installation) sections for
  platform-specific guidance and expected results.
- See [diagnostics.md](./diagnostics.md) when a check or build step fails.

After installation, the next step is to understand and customize the project
configuration.

## Before You Begin

You need Linux, an HPC system, or macOS, with:

- Git, Bash, and `curl` or `wget`
- internet access while installing
- C, C++, and Fortran compilers, CMake, MPI, and NetCDF (on HPC, loaded as
  modules)

You don't need Python or conda: [pixi](https://pixi.sh) installs the locked
environments without administrator rights.

Your site settings, such as HPC modules, compilers, and the build folder, go in
`sandbox_settings.sh`. Running `source ./sandbox_activate.sh` creates it the
first time. A local installation can keep the defaults; on HPC, see
[Step 2](#step-2-review-your-site-settings).

## Quick Path

Run these commands from Bash or zsh. HPC users should first identify a matched
compiler, MPI, NetCDF, and CMake module stack for their site.

### 1. Clone, install pixi, and load the environment profile

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
```

Install pixi once per machine, if you don't have it yet. It is recommended
because it builds faster, with tested package versions. Use either command;
neither needs administrator rights:

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

```bash
wget -qO- https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

This installs pixi in `~/.pixi`. On HPC systems with a small home quota,
install it on project or scratch storage instead by adding `PIXI_HOME`, for
example:

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_HOME=/scratch/$USER/pixi PIXI_NO_PATH_UPDATE=1 bash
```

See [Install pixi](#install-pixi) for details.

Then load the environment profile:

```bash
source ./sandbox_activate.sh
```

The first `source` creates `sandbox_settings.sh` in the repository folder. Its
defaults are suitable for a local installation. On HPC systems, open
`sandbox_settings.sh` and:

- uncomment and adjust the module commands;
- set `SANDBOX_BUILD_DIR` to project or scratch storage;
- if you installed pixi outside `~/.pixi`, set `PIXI_HOME` to that location.

Then source `sandbox_activate.sh` again. See
[Step 2](#step-2-review-your-site-settings) for details.

Inspect the initial configuration:

```bash
./bootstrap.sh --check
```

`sandbox_activate.sh` must be sourced in each new terminal. At this stage, configured
paths should be reported. Warnings about environments, ngen, models, or t-route
are expected because they have not been built yet.

### 2. Build and activate the Python environment

Build the environments and load them:

```bash
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

On Linux, `sandbox_activate.sh` prepends `$SANDBOX_ENV/lib` to the current shell's
runtime and link-library paths and preloads its compatible C++ runtime. This
lets both Sandbox and direct `mpirun` commands use the required Python and C++
libraries while retaining the MPI, NetCDF, and compiler paths supplied by the
loaded modules. No shell-startup-file changes are required.

Sourcing `sandbox_activate.sh` again activates the environment created by the build.
The shell prompt should indicate the Sandbox environment is active, and
`which sandbox` should point inside `$SANDBOX_ENV`. When the environment is not
active, `./bootstrap.sh --check` also reports the appropriate activation
command.

### 3. Install subsetting dependencies

On Linux or an HPC system, run:

```bash
./bootstrap.sh --subset
```

On macOS with a system R installation:

```bash
Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
```

### 4. Build ngen, models, and t-route

Keep the Sandbox environment loaded. It uses the compilers set in
`sandbox_settings.sh`, if any, and otherwise selects the available MPI compiler
wrappers. When
`nf-config` is available, it also derives `NETCDF_ROOT`. Run:

```bash
./bootstrap.sh --check
```

The check reports the compilers behind the MPI wrappers and warns if an
existing ngen build was configured with a different compiler family.

```bash
./bootstrap.sh --ngen --models --troute
./bootstrap.sh --check
```

The final check should find the `ngen` executable, the Sandbox and forcing
Python environments, key Python imports, required R packages, and initialized
submodules.

The t-route source is pinned as `extern/t-route`. The build compiles directly
in that directory and installs into `$SANDBOX_ENV`, including local source
edits. It does not pull, switch branches, or create a copy under `$NGEN_DIR`.

### 5. Run the smoke test

Download the NextGenSandbox CONUS hydrofabric (a 2.3 GB zip file) from
[Zenodo](https://zenodo.org/records/25265509), using either command:

```bash
curl -L -o conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

```bash
wget -O conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

Then unzip it, which gives `conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg` (5.8 GB). Unzipping needs about 8 GB
of free space; you can delete the zip file afterwards:

```bash
unzip conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip
```

It is the Lynker Spatial hydrofabric v2.2 with the model attributes Sandbox
needs already added, so subsetting does not compute them. The smoke test uses
this file; for your own projects you can also subset from Lynker Spatial's
hydrofabric (see [Prepare the hydrofabric](./workflow.md#prepare-the-hydrofabric)).

Then run:

```bash
python test/sandbox_test.py --all --gpkg <path/to>/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg
```

Expected final message:

```text
SUCCESS: NextGenSandbox smoke test completed. Installation and the core workflow are ready.
```

## Detailed Installation

### Step 1: Clone the repository

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
```

All remaining commands in this guide should be run from the repository root
unless stated otherwise.

### Step 2: Review your site settings

Load the Sandbox environment:

```bash
source ./sandbox_activate.sh
```

The first time, this creates `sandbox_settings.sh` in the repository folder
from `configs/sandbox_settings.example.sh`, with every setting commented out.
Edit `sandbox_settings.sh`, never `sandbox_activate.sh`: the activation script is part of
the repository and is replaced by updates, while your settings file is ignored
by Git and never changed. It loads your settings first, so the rest of
the setup sees your modules and compilers.

Local users can keep the defaults. HPC users should edit `sandbox_settings.sh`
to:

- load a consistent compiler, MPI, NetCDF, and CMake module stack (a conda
  module is needed only when building with conda instead of pixi);
- set compiler-specific build storage through `SANDBOX_BUILD_DIR`, on a
  project or scratch filesystem with enough quota rather than a small home
  directory;
- set `SANDBOX_BUILD_JOBS` to the desired build parallelism, normally `2`;
- set `PIXI_HOME` if pixi is installed outside `~/.pixi`;
- set `NETCDF_ROOT` or other site-specific library paths when they cannot be
  detected.

#### Choose one HPC toolchain

GCC with a matching OpenMPI installation is the recommended production setup
because it is widely available across HPC systems. A typical
`sandbox_settings.sh` contains:

```bash
module load gcc/<version>
module load openmpi/<version-built-with-gcc>
module load netcdf-fortran/<version-built-with-gcc>
export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/gcc"
```

You can keep several setups side by side, for example one per compiler stack,
per cluster when one clone is shared across machines, or per build type. Name
each settings file `sandbox_settings_<name>.sh` in the repository folder, give
each its own `SANDBOX_BUILD_DIR`, and select one when sourcing
`sandbox_activate.sh`:

```bash
SANDBOX_SETTINGS=sandbox_settings_<name>.sh source ./sandbox_activate.sh
```

For example, an Intel build should use a separate settings file and build
directory. Copy `configs/sandbox_settings.example.sh` to
`sandbox_settings_intel.sh` in the repository folder, and set:

```bash
module load intel/<version>
module load openmpi/<version-built-with-intel>
module load netcdf-fortran/<version-built-with-intel>
export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/intel"
```

Select it with:

```bash
SANDBOX_SETTINGS=sandbox_settings_intel.sh source ./sandbox_activate.sh
```

`SANDBOX_SETTINGS` stays set in that shell, and Sandbox Launcher jobs inherit
it. To return to the default settings in the same shell, run
`unset SANDBOX_SETTINGS` before sourcing `sandbox_activate.sh` again. Git ignores every
`sandbox_settings*.sh` file in the repository folder.

With either setup, let `sandbox_activate.sh` select `mpicc`, `mpicxx`, and
`mpifort`. Do not set `FC=gfortran` in an otherwise Intel-based settings file;
that creates a mixed compiler build and loads both GNU and Intel Fortran
runtimes. Compilers you do set in the settings file are kept.

The ngen build requires Boost 1.86 or newer. Set `BOOST_ROOT` in `sandbox_settings.sh`
to an existing Boost directory that contains its headers. This can be a Boost
module's installation directory without loading that module, or a downloaded
and extracted Boost source directory. For example:

```bash
export BOOST_ROOT="/path/to/Boost/1.88.0"
```

Using the header directory directly does not require switching the GCC, MPI,
or NetCDF modules to the compiler used to package that Boost installation.
Keep downloads out of the settings file so build jobs use the same location.

Downloading USGS streamflow, or calibrating without local observation files,
uses the USGS Water Data API, which needs a personal API key for anything beyond
a quick test. Each user registers their own free key at
<https://api.waterdata.usgs.gov/signup/> and adds it to `sandbox_settings.sh`:

```bash
export API_USGS_PAT="your-key"
```

Do not share a key or put it in a file that is committed; `sandbox_settings.sh`
is ignored by Git. See
[USGS Water Data API](./observations.md#usgs-water-data-api) for the request
limits.

After editing the settings, source `sandbox_activate.sh` again and run the initial check:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

`--check` is read-only: it does not install packages or create directories. It
reports the current installation state, so missing components are normal until
their corresponding build step has run. Follow the recommendations printed at
the end of the check.

`sandbox_activate.sh` must be sourced once in each new terminal. It does not edit
`.bashrc`, `.bash_profile`, or `.zshrc`. Its summary shows which settings file
it loaded. Each time it is sourced, it:

- finds the repository folder, in Bash or zsh;
- loads `sandbox_settings.sh`, or the file named by `SANDBOX_SETTINGS`;
- sets the Sandbox build, data, environment, and ngen paths;
- selects the loaded MPI compiler wrappers, unless the settings file sets
  compilers;
- sets `NETCDF_ROOT` from `nf-config` when it is available;
- activates the Sandbox Python environment (pixi, Conda, or a Python virtual
  environment).

Before `./bootstrap.sh --sandbox` has run, it reports that the Python
environment does not exist; that is expected until Step 3.

**Upgrading from an earlier version.** Earlier versions asked you to copy
`configs/sandbox_profile.sh` to `sandbox_profile.sh` and edit the copy. That
copy keeps working after `git pull`, but it no longer receives updates, and
`./bootstrap.sh --check` warns about it. With the old copy loaded, the check
also lists the lines you added or changed in it (module loads,
`SANDBOX_BUILD_DIR`, compilers, and similar settings), or says the copy is
unchanged. To switch, run `source ./sandbox_activate.sh` in a new terminal (it
creates `sandbox_settings.sh`), paste only those listed lines into
`sandbox_settings.sh`, and delete the old copy. See
[Switching From An Old sandbox_profile.sh](./diagnostics.md#switching-from-an-old-sandbox_profilesh).

### Step 3: Build the Python environments

#### Install pixi

pixi installs the Python and R environments exactly as recorded in
`pixi.lock`. It brings its own Python, so the system needs neither Python nor
conda. Install it once per machine with either command:

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

```bash
wget -qO- https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

Notes:

- **No administrator rights.** The installer writes one program,
  `~/.pixi/bin/pixi`.
- **Shell startup files stay unchanged.** Without `PIXI_NO_PATH_UPDATE=1`, the
  installer adds `~/.pixi/bin` to `PATH` in `~/.bashrc` or `~/.zshrc`.
  NextGenSandbox does not need that: the build finds pixi in `~/.pixi/bin`, and
  sourcing `sandbox_activate.sh` adds it to `PATH` for that shell.
- **Installing outside your home directory.** On HPC systems with a small home
  quota, choose another location with `PIXI_HOME`:

    ```bash
    curl -fsSL https://pixi.sh/install.sh | PIXI_HOME=/project/$USER/pixi PIXI_NO_PATH_UPDATE=1 bash
    ```

    Then set the same location in `sandbox_settings.sh` and source
    `sandbox_activate.sh` again:

    ```bash
    export PIXI_HOME="/project/$USER/pixi"
    ```

- **Network access.** The installer downloads pixi from `pixi.sh` and
  `github.com`. Building the environments downloads packages from
  `conda.anaconda.org`, `pypi.org`, `files.pythonhosted.org`, and `github.com`.
  Run the build on a login node with internet access. If your site uses a web
  proxy, export `HTTPS_PROXY` (and `HTTP_PROXY`) before installing and
  building. Compute nodes do not need pixi or internet access.
- **Supported platforms.** `pixi.lock` covers Linux x86-64 and Apple Silicon
  Macs running macOS 14 or later. On other platforms, build with conda
  instead, as described below.

Confirm the installation:

```bash
~/.pixi/bin/pixi --version     # or $PIXI_HOME/bin/pixi --version
```

`./bootstrap.sh --check` also reports where it found pixi.

#### Build the environments

```bash
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

This creates:

- the Sandbox Python environment at `$SANDBOX_ENV`
- the forcing Python environment at `$FORCING_ENV`
- the `sandbox` command in `$SANDBOX_ENV/bin`

pixi installs each environment exactly as recorded in `pixi.lock`, under
`$SANDBOX_BUILD_DIR/pixi_envs`, and links it to `$SANDBOX_ENV` or
`$FORCING_ENV`. Package caches go to `$SANDBOX_BUILD_DIR/pixi_cache`, so HPC
home-directory quotas are not used. An environment already present at either
path is moved aside, not deleted. The build prints its new name; delete it once
the new environment works.

The first command creates the environments. Sourcing `sandbox_activate.sh` again
activates the Sandbox environment; conda is not needed.

**Upgrading an existing installation.** The first pixi build replaces the
previous environments, so packages built into them must be rebuilt. After
`./bootstrap.sh --sandbox` and `source ./sandbox_activate.sh`, run:

```bash
./bootstrap.sh --ngen --models --troute
```

Then delete the moved-aside environments (`$SANDBOX_BUILD_DIR/venv/*.pre-pixi.*`)
once the smoke test passes.

#### Build with conda instead of pixi

Sandbox builds its environments with one of two tools:

| Tool | Package versions | Choose it when |
|---|---|---|
| pixi (default) | exactly as recorded in `pixi.lock` | you want the tested, reproducible environments |
| conda or mamba | solved when you build, from `scripts/bootstrap/conda/` | pixi is not available, your platform is not covered by `pixi.lock`, or you want to build your own environments, for example with newer versions |

`./bootstrap.sh` uses pixi when it finds it, and conda otherwise. To choose
explicitly, set `SANDBOX_ENV_TOOL` to `pixi` or `conda`, for example in
`sandbox_settings.sh`:

```bash
export SANDBOX_ENV_TOOL=conda
```

The conda build uses `conda` from `PATH` (or `CONDA_EXE`), and `mamba` when it
is installed. It does not need a separate system Python: conda installs
Python 3.11 into each environment. If conda comes from an environment module,
load the module in `sandbox_settings.sh`. When `$SANDBOX_ENV` or `$FORCING_ENV`
links to a pixi environment, the conda build replaces the link with a conda
environment; the pixi environment stays in `$SANDBOX_BUILD_DIR/pixi_envs`.

conda environments are not locked, and the project's tests run against
`pixi.lock`, so package versions can differ between installations. What the
conda build installs:

- Sandbox environment: Python and a few compiled packages from
  `venv_sandbox.yaml`, then the Sandbox package with the versions allowed by
  `pyproject.toml`, so new releases are picked up.
- Forcing environment: the exact versions in `requirements_forcing.txt`. Edit
  that file to use other versions.
- Subsetting environment (Linux): the exact versions in the explicit conda
  lock file `venv_subset.linux-64.lock`, so every Linux installation gets the
  same R packages, with or without pixi. On a platform without a lock file,
  such as Linux on ARM, conda solves the environment from `venv_subset.yaml`
  once and writes a lock file for that platform next to it.

Earlier versions could also build with Python's `venv` and pip. That build was
removed; use pixi or conda. `./bootstrap.sh --check` reports an environment
built that way. Rebuild it with `./bootstrap.sh --sandbox`, which moves the old
environment aside.

Verify the active command:

```bash
which sandbox
```

Expected: the reported path is inside `$SANDBOX_ENV`.

### Step 4: Install hydrofabric subsetting dependencies

This step installs the R packages and WhiteboxTools binary used by
`sandbox --subset`. These dependencies let NextGenSandbox extract
gage-specific geopackages from a larger hydrofabric.

This installation step only prepares the subsetting dependencies. It does not
subset hydrofabric resources for a project.

#### Linux and HPC systems

Run:

```bash
./bootstrap.sh --subset
```

With pixi, this installs the locked `subset` environment from `pixi.lock`,
links it to `$SANDBOX_BUILD_DIR/rvenv/venv_subset`, and then installs the
remaining R pieces into it: `whitebox` from CRAN (`cloud.r-project.org`), the
pinned `hfsubsetR` and `zonal` packages from `github.com`, and the
WhiteboxTools program from `whiteboxgeo.com`. If that last step fails, fix the
network issue and rerun `./bootstrap.sh --subset`; the locked environment is
reused.

Without pixi, or with `SANDBOX_ENV_TOOL=conda`, the build uses conda. If conda is provided through an
environment module, load that module in `sandbox_settings.sh` first. Its
environment and package caches are created under `$SANDBOX_BUILD_DIR/rvenv`.
If that build reports `~/.conda/pkgs`, `Disk quota exceeded`, or
package-extraction errors, see the
[subset build diagnostics](./diagnostics.md#subset-build-cannot-find-conda-or-hits-home-quota).

#### macOS

`./bootstrap.sh --subset` is not supported on macOS; it stops and prints these
steps. On macOS, subsetting uses your own R installation.

1. **Install R**, if it is not already installed. Use either option:

    ```bash
    brew install --cask r-app
    ```

    or download the installer from <https://cran.r-project.org/bin/macosx/>.

    Both install CRAN's official R, which downloads ready-made (binary) packages
    such as `sf`, `terra`, and `arrow`, so nothing needs to be compiled. Avoid
    the Homebrew formula `brew install r`: it compiles every package from
    source, which needs GDAL, PROJ, compilers, and a long build.

2. **Install the subsetting packages**, from either Terminal or RStudio.

    Terminal:

    ```bash
    source ./sandbox_activate.sh
    Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
    ```

    RStudio: RStudio uses the R from step 1; it does not include R itself.
    Open `src/sandbox_subset/install_load_libs.R` and click **Source**, or run this in the
    Console with the full path to your clone:

    ```r
    source("~/path/to/NextGenSandbox/src/sandbox_subset/install_load_libs.R")
    ```

    Use the full path: RStudio opened from the Dock or Finder does not see
    variables set by `sandbox_activate.sh`, such as `SANDBOX_DIR`.

    The first run downloads the R packages, their dependencies, and the
    WhiteboxTools program, so it can take several minutes.

3. **Confirm** that the packages are found:

    ```bash
    ./bootstrap.sh --check
    ```

`sandbox --subset` runs the `Rscript` on your `PATH`, and `./bootstrap.sh
--check` reports which one it checked. If you have more than one R installed
(for example, CRAN's R and Homebrew's formula), make sure RStudio and that
`Rscript` are the same R; packages installed in one are not visible to the
other.

If a package fails with a compiler error, install the Xcode Command Line Tools
(`xcode-select --install`) and repeat step 2.

During a later `sandbox --subset` run, NextGenSandbox checks that the required R
packages are available. It does not install or compile missing packages while
processing gages.

#### Verify the subset environment

```bash
./bootstrap.sh --check
```

Expected:

- Linux/HPC: the managed subset `Rscript` and required R packages are found.
- macOS: the required packages are found in the system R installation.

The required package check includes `sf`, `terra`, `hfsubsetR`, and `zonal`.

### Step 5: Build ngen, models, and t-route

Confirm that the Sandbox Python environment is active, then build all three
components in their required order:

```bash
./bootstrap.sh --ngen --models --troute
```

The components may also be built separately:

```bash
./bootstrap.sh --ngen
./bootstrap.sh --models
./bootstrap.sh --troute
```

To share an updated t-route revision, commit and push the change in
`extern/t-route`, then commit the updated submodule pointer in NextGenSandbox.
Local edits can be tested with `./bootstrap.sh --troute` before committing.
Build artifacts and Linux compiler compatibility patches are created directly
in the submodule. Rebuild t-route when switching compiler setups (settings files), and do not
run two t-route builds simultaneously from the same checkout.

Set a distinct `SANDBOX_BUILD_DIR` in each settings file, such as `build/gcc` or
`build/intel`, so compiled libraries from different toolchains never mix. Do
not reuse an existing build directory after changing the compiler or MPI
implementation.

#### Pinned source versions

Every model build uses fixed source commits, so two installations of the same
NextGenSandbox commit compile the same model code. No model build follows a
moving branch.

| Component | Where the pin is recorded |
|---|---|
| ngen and the ngen-provided models (Noah-OWP-Modular, CFE, PET, SoilFreezeThaw, SoilMoistureProfiles) | `*_COMMIT` variables in `scripts/bootstrap/build_models.sh` |
| CASAM (LGAR-C), Snow17, SAC-SMA | `*_REPOSITORY` and `*_COMMIT` variables in `scripts/bootstrap/build_models.sh` |
| t-route, ngen-cal, LSTM, dHBV2, forcing tools | Git submodule commits under `extern/` |
| hfsubsetR, zonal (R subsetting) | `github_packages` in `src/sandbox_subset/install_load_libs.R` |
| Python and R environments | `pixi.lock`, generated from `pixi.toml` |

`./bootstrap.sh --models` refuses to move a model checkout that has
uncommitted changes to tracked files. Commit or save those changes first.

To update a component, change its commit, rebuild it, and rerun the smoke
test before committing the new pin. The formulation configuration check in
GitHub Actions reads model parameter tables at the Noah-OWP-Modular and CASAM
commits pinned there, so a new pin is picked up automatically. To change a Python or R dependency, edit
`pixi.toml`, run `pixi lock`, rebuild with `./bootstrap.sh --sandbox` (or
`--subset`), and commit both files. The build stops if `pixi.toml` changed
without a matching `pixi.lock`.

### Step 6: Run the final installation check

```bash
./bootstrap.sh --check
```

Confirm that the check finds:

- Sandbox and forcing Python environments
- the `sandbox` command
- the `ngen` executable
- key Python package imports, including t-route
- required R packages
- initialized git submodules

If a required item is missing, follow the recommendation printed by the check
or see [diagnostics.md](./diagnostics.md).

### Step 7: Run the workflow smoke test

The smoke test verifies more than package installation. It exercises
hydrofabric subsetting, forcing preparation, configuration generation, and a
short ngen simulation.

Download the NextGenSandbox CONUS hydrofabric (a 2.3 GB zip file) from
[Zenodo](https://zenodo.org/records/25265509), using either command:

```bash
curl -L -o conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

```bash
wget -O conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

Then unzip it, which gives `conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg` (5.8 GB). Unzipping needs about 8 GB
of free space; you can delete the zip file afterwards:

```bash
unzip conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip
```

It is the Lynker Spatial hydrofabric v2.2 with the model attributes Sandbox
needs already added, so subsetting does not compute them. The smoke test uses
this file; for your own projects you can also subset from Lynker Spatial's
hydrofabric (see [Prepare the hydrofabric](./workflow.md#prepare-the-hydrofabric)).

Then run the test from the active Sandbox environment:

```bash
python test/sandbox_test.py --all --gpkg <path/to>/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg
```

Expected final message:

```text
SUCCESS: NextGenSandbox smoke test completed. Installation and the core workflow are ready.
```

The installation is ready when both the final `--check` and smoke test pass.

## Next: Configure a Project

Continue to [configuration.md](./configuration.md) to understand the project
paths, resources, models, time periods, outputs, and calibration settings before
running a custom project.

If installation failed, use [diagnostics.md](./diagnostics.md). Contributors
can find the optional repository test suites in [testing.md](./testing.md).
