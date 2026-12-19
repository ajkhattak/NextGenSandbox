# Diagnostics And Common Issues

This page collects common setup and workflow issues without crowding the main
installation guide. Start with:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --check
```

`--check` is read-only. It reports what is configured, what exists on disk, and
which Python/R/build components are available.

## Bootstrap Check Status

- `[SET]` means a path or variable is configured. It does not mean the
  component has been built.
- `[OK]` means the item exists or the import/check succeeded.
- `[WARN]` means the item may be valid for your current stage, but later steps
  may require it.
- `[MISSING]` means the item is not available and should be fixed before using
  the related workflow step.

When output is written directly to an interactive terminal, these status labels
are colored for readability. Redirected output remains plain text. Set
`NO_COLOR=1` to disable terminal colors. The check ends with a deduplicated
`Recommended Next Steps` list based on the issues it detected.

## One-Command Install Stops

`./bootstrap.sh --all` stops in one of two places:

- **Before building**, when a prerequisite check fails. Each failed check is a
  `[PROBLEM]` line, and the list at the end gives a hint for each. Nothing is
  built. Fix them, source `sandbox_activate.sh` again if you changed
  `sandbox_settings.sh`, and run `./bootstrap.sh --all` again.
- **During a build step.** It names the step, shows hints for it, and saves the
  step's output in `$SANDBOX_BUILD_DIR/logs/bootstrap_all_<number>_<step>.log`.
  Fix the cause and run `./bootstrap.sh --all` again: the steps that finished
  are checked and skipped where they are up to date, so it continues with the
  step that failed. The sections below cover the common causes.

If a check reports a problem that you are sure is wrong, build one step at a
time with the [Quick Path](install.md#quick-path) commands, which do not run
these checks.

## Sandbox Environment Is Not Loaded

Symptom from `./bootstrap.sh --check`:

```text
[WARN] The Sandbox environment is not loaded
```

Source the activation script from the repository folder in every new terminal:

```bash
source ./sandbox_activate.sh
```

Do not add the internal `scripts/bootstrap/sandbox_env.sh` file directly to a
shell startup file. Put site settings in `sandbox_settings.sh` and source
`sandbox_activate.sh` instead.

## Switching From An Old sandbox_profile.sh

Earlier versions asked you to copy `configs/sandbox_profile.sh` to
`sandbox_profile.sh` (or another name, such as `sandbox_profile_intel.sh`) and
edit the copy. Those copies still work, but they no longer receive updates.
Current versions use `sandbox_activate.sh`, which is part of the repository,
together with your settings in `sandbox_settings.sh`.

Symptom from `./bootstrap.sh --check`:

```text
[WARN] Loaded an old profile copy: .../sandbox_profile.sh
       ...
       Lines you added or changed (compared with the template from commit 0c4957c).
       Move these into sandbox_settings.sh:
         module load gcc/13.2.0 openmpi/4.1.6
         export SANDBOX_BUILD_DIR="${SANDBOX_BUILD_DIR:-/scratch/me/build}"
```

Most of an old copy is the template's own logic, which `sandbox_activate.sh`
now provides. Move only the lines you added or changed yourself, typically:

- `module load` (or `module purge`) commands;
- `SANDBOX_BUILD_DIR`, including a default you edited in place, such as
  `${SANDBOX_BUILD_DIR:-/scratch/me/build}`;
- compilers (`CC`, `CXX`, `FC`), `NETCDF_ROOT`, `BOOST_ROOT`, or `PIXI_HOME`.

`./bootstrap.sh --check` lists these lines for you. It compares the loaded copy
with the template version in Git history that it came from. If the copy is
unchanged, the check says there is nothing to move. In a shallow clone, which
has no history, the check cannot compare, so look for the lines above by hand.

To switch, open a new terminal in the repository folder:

```bash
source ./sandbox_profile.sh         # load the old copy
./bootstrap.sh --check              # lists the lines you added or changed
```

Then open a new terminal again and run:

```bash
source ./sandbox_activate.sh        # creates sandbox_settings.sh
```

Paste the listed lines into `sandbox_settings.sh` and source
`sandbox_activate.sh` again. For a second copy such as
`sandbox_profile_intel.sh`, source that copy and run the check in the same way,
put its lines in `sandbox_settings_intel.sh`, and load it with:

```bash
SANDBOX_SETTINGS=sandbox_settings_intel.sh source ./sandbox_activate.sh
```

If a launcher YAML sets `launcher.environment_script` to an old copy, point it
at `sandbox_activate.sh`, or remove the setting so jobs reuse the loaded
environment. Once `./bootstrap.sh --check` reports `Activation script:` without
warnings, delete the old copies.

Installations created by an older release may already contain a line that
sources `scripts/bootstrap/sandbox_env.sh` in `.bashrc`, `.bash_profile`, or
`.zshrc`. Remove that line once `sandbox_activate.sh` is in use; current
versions do not modify shell startup files.

## Wrong Python Environment

Symptom:

```text
ModuleNotFoundError: No module named 'sandbox'
```

or:

```text
/bin/sh: sandbox: command not found
```

Likely cause: the Sandbox Python environment is not active, or `$SANDBOX_ENV/bin`
is not on `PATH`. This can happen during the smoke test because the test script
launches the `sandbox` command internally.

Check:

```bash
which sandbox
python -c "import sandbox; print(sandbox.__file__)"
```

Expected: both should point under `$SANDBOX_ENV` or the Sandbox repository.

Fix:

```bash
source ./sandbox_activate.sh
```

## Missing Subsetting R Packages

Symptom from `./bootstrap.sh --check`:

```text
[MISSING] subset R package 'hfsubsetR'
[MISSING] subset R package 'zonal'
```

The `sandbox --subset` workflow requires the R subsetting packages to already
be installed. It checks dependencies during a run but does not compile/install
missing packages at that time.

Fix:

```bash
./bootstrap.sh --subset
```

On macOS, if conda-based R packages are difficult to resolve, install through
system R or RStudio:

```bash
Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
```

Then rerun:

```bash
./bootstrap.sh --check
```

### RANN compilation fails while installing hfsubsetR

A failure containing `DBL_MAX was not declared` while compiling CRAN `RANN`
prevents the dependent `hydroloom`, `nhdplusTools`, and `hfsubsetR` packages
from installing. Current Sandbox environments install the Conda `r-rann`
binary and avoid that source compilation. Update the repository and rerun:

```bash
./bootstrap.sh --subset
```

An existing subset environment is updated in place when `RANN` is missing; it
does not need to be deleted and rebuilt.

## pixi Could Not Be Installed

Symptoms: `./bootstrap.sh --sandbox` or `--subset` stops with

```text
Sandbox could not install pixi into <build folder>/pixi.
```

When no pixi is found, the build downloads pixi from `github.com` into
`$SANDBOX_BUILD_DIR/pixi` (see [pixi](./install_details.md#pixi)). The messages just
before that line say why it failed:

- `Could not download pixi`: this computer cannot reach `github.com`. Run the
  build on a login node with internet access, or export `HTTPS_PROXY` if your
  site uses a web proxy.
- `does not match its published checksum`: the download was incomplete or
  changed on the way, often by a proxy. Run the build again.
- `cannot install pixi on <system>`: `pixi.lock` does not cover this computer.
  Build with conda: set `SANDBOX_ENV_TOOL=conda` (see
  [Build with conda instead of pixi](./install_details.md#build-with-conda-instead-of-pixi)).

You can also install pixi yourself, without administrator rights, using either
command:

```bash
curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

```bash
wget -qO- https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash
```

NextGenSandbox looks for pixi on `PATH`, then in `$PIXI_BIN_DIR`,
`$PIXI_HOME/bin`, `~/.pixi/bin`, and `$SANDBOX_BUILD_DIR/pixi/bin`. If you
installed it somewhere else, set `PIXI_HOME` to that location in
`sandbox_settings.sh`, source `sandbox_activate.sh`, and rerun
`./bootstrap.sh --check`. It should report `[OK] pixi: ...`.

## pixi Cannot Download Packages

Symptoms: pixi errors that mention a failed connection, a timeout, or a host
such as `conda.anaconda.org`, `pypi.org`, `files.pythonhosted.org`, or
`github.com`.

- Run the build on a node with internet access, usually a login node. Compute
  nodes only run the built environments and need no internet access.
- If your site uses a web proxy, export it before installing and building:

    ```bash
    export HTTPS_PROXY="http://proxy.example.org:3128"
    export HTTP_PROXY="$HTTPS_PROXY"
    ./bootstrap.sh --sandbox
    ```

- If your site inspects HTTPS traffic with its own certificate, ask your system
  administrators how command-line tools should trust it.

Rerunning `./bootstrap.sh --sandbox` after a failure is safe: packages already
downloaded are reused from `$SANDBOX_BUILD_DIR/pixi_cache`.

## Lock File Not Up To Date

Symptom from `./bootstrap.sh --sandbox` or `--subset`:

```text
Error:   × lock file not up-to-date with the workspace
```

`pixi.toml` was changed without updating `pixi.lock`, for example by an edit or
a merge that included only one of the two files. The build stops instead of
installing unlocked package versions.

- If you did not mean to change dependencies, restore the committed manifest:

    ```bash
    git checkout -- pixi.toml
    ```

- If you did, update the lock, rebuild, and commit both files:

    ```bash
    pixi lock
    ./bootstrap.sh --sandbox
    git add pixi.toml pixi.lock
    ```

Never edit `pixi.lock` by hand. If it conflicts during a merge, take either
version and run `pixi lock` again.

## Platform Not Supported By pixi.lock

`pixi.lock` covers Linux x86-64 and Apple Silicon Macs running macOS 14 or
later. On another platform (an Intel Mac, Linux on ARM such as AWS Graviton, or
an older macOS), pixi reports that the platform is not supported, or tries to
compile geospatial packages from source and fails while looking for
`gdal-config`.

Build with conda instead:

```bash
SANDBOX_ENV_TOOL=conda ./bootstrap.sh --sandbox
```

To support the platform permanently, add it to `platforms` in `pixi.toml`, run
`pixi lock`, and commit both files.

## A Previous Environment Was Moved Aside

Message from the first pixi build:

```text
Moved the previous environment to: .../venv/sandbox.pre-pixi.<timestamp>
```

This is expected when upgrading from a conda- or venv-based installation. The
old environment is kept in case you need it. Packages built into it are not
carried over, so rebuild them in the new environment:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --ngen --models --troute
```

Once the [first run](tutorial_offline.md) works, delete the old copies:

```bash
rm -rf "$SANDBOX_BUILD_DIR"/venv/*.pre-pixi.* "$SANDBOX_BUILD_DIR"/rvenv/*.pre-pixi.*
```

## Subset R Packages Fail After The Environment Installs

If `./bootstrap.sh --subset` installs the locked environment but then reports
that its remaining R packages could not be installed, the R step could not
reach one of its download sites: `cloud.r-project.org` (whitebox), `github.com`
(hfsubsetR, zonal), or `whiteboxgeo.com` (WhiteboxTools). Fix the network issue,
then rerun `./bootstrap.sh --subset`. The locked environment is reused, and only
the missing R packages are installed.

## pixi Disk Usage

pixi keeps a shared package cache in `$SANDBOX_BUILD_DIR/pixi_cache` and the
environments in `$SANDBOX_BUILD_DIR/pixi_envs`. The Sandbox environment alone is
about 6 GB, mostly PyTorch for the LSTM and dHBV2 models. Keep
`SANDBOX_BUILD_DIR` on project or scratch storage on HPC systems. To reclaim
space from old downloads, source `sandbox_activate.sh` (which points pixi at that cache)
and run:

```bash
source ./sandbox_activate.sh
pixi clean cache
```

Do not delete `pixi_envs` while jobs are running: the environment paths point
into it.

## Subset Build Cannot Find Conda Or Hits Home Quota

This section applies only when building with conda.

Symptoms from `./bootstrap.sh --subset`:

```text
./scripts/bootstrap/build_venv_subset.sh: line 9: conda: command not found
```

or:

```text
Disk quota exceeded
~/.conda/pkgs
*.conda extraction failed
```

On many HPC systems, conda is only available after loading a module. Load the
site's conda module in the same shell before running the subset build:

```bash
module load conda
./bootstrap.sh --subset
```

The subset build is intended to keep conda environments and package caches under
`$SANDBOX_BUILD_DIR/rvenv`, for example:

```text
$SANDBOX_BUILD_DIR/rvenv/conda_envs
$SANDBOX_BUILD_DIR/rvenv/conda_pkgs
```

If mamba still reports paths under `~/.conda/pkgs`, the user's home conda cache
may contain partial downloads from an earlier failed install or may be over
quota. Clean the home conda cache, or set `SANDBOX_BUILD_DIR` to a project or
scratch filesystem with enough space, then rerun:

```bash
./bootstrap.sh --subset
```

## ngen Or Model Build Missing

Symptoms:

```text
[WARN] ngen executable not found
[MISSING] nwm_routing import (t-route)
```

Fix after activating the Sandbox environment:

```bash
./bootstrap.sh --ngen --models --troute
./bootstrap.sh --check
```

If only one component is missing, run the matching flag, such as
`./bootstrap.sh --troute`.

## Linux C++ Runtime Or Compiler Mismatch

Symptoms while linking or starting ngen may include:

```text
version `GLIBCXX_3.4.30' not found
version `CXXABI_1.3.15' not found
```

This means compiled Conda libraries require a newer C++ runtime than the one
selected from the HPC compiler modules. Current conda-forge Python and NumPy
builds cannot be solved against the older GCC 11 runtime. On Linux,
`sandbox_activate.sh` prepends `$SANDBOX_ENV/lib` to `LD_LIBRARY_PATH` and
`LIBRARY_PATH`, and prepends the Sandbox `libstdc++.so.6` and `libexpat.so.1`,
when the environment has them, to `LD_PRELOAD`.
This lets direct ngen and `mpirun` commands find the Sandbox Python and C++
libraries while retaining the compiler, MPI, NetCDF, and UDUNITS paths
supplied by the loaded modules.

Confirm the runtime and other shared dependencies with:

```bash
./bootstrap.sh --check
```

If a failed environment build used the short-lived GCC 11-pinned environment
definition, update the repository, remove the incomplete environment, and
rebuild it:

```bash
sandbox_env_path="$SANDBOX_ENV"
conda deactivate
conda env remove -p "$sandbox_env_path"
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
./bootstrap.sh --check
```

Do not override `PATH`, `LD_LIBRARY_PATH`, or `LD_PRELOAD` in a shell startup
file. Source `sandbox_activate.sh` instead, so these settings apply only to the
current Sandbox shell and launcher jobs that source the same script.

### Testing ngen directly on Slurm

Sandbox gives spawned ngen processes a scoped C++ runtime and expat library
(see [Python Model Fails With `undefined symbol`](#python-model-fails-with-undefined-symbol)).
It also launches an
MPI-enabled ngen through `mpirun` inside a Slurm allocation, including basins
that use only one process. This avoids OpenMPI treating the process as a direct
`srun` launch when the site OpenMPI module lacks Slurm PMI support.

A manual ngen command bypasses the Sandbox process setup. After sourcing the
installation's profile, run it through `mpirun`:

```bash
source ./sandbox_activate.sh
mpirun -np 1 "$NGEN_DIR/cmake_build/ngen" <ngen-arguments>
```

For a one-off test in a shell that has not sourced `sandbox_activate.sh`, use:

```bash
preload=""
for lib in libstdc++.so.6 libexpat.so.1; do
  if [ -f "$SANDBOX_ENV/lib/$lib" ]; then preload="${preload:+$preload:}$SANDBOX_ENV/lib/$lib"; fi
done
env \
  LD_LIBRARY_PATH="$SANDBOX_ENV/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  LD_PRELOAD="$preload${LD_PRELOAD:+:$LD_PRELOAD}" \
  mpirun -np 1 "$NGEN_DIR/cmake_build/ngen" <ngen-arguments>
```

If a partition file is part of the generated Sandbox command, include it as
the final ngen argument. Do not launch an MPI-enabled ngen executable directly
from an interactive Slurm allocation.

## Python Model Fails With `undefined symbol`

When ngen starts a Python model, such as LSTM or dHBV, it may stop with an
`undefined symbol` error from a Python library, for example:

```text
ImportError: .../lib/python3.11/lib-dynload/pyexpat.cpython-311-x86_64-linux-gnu.so: undefined symbol: XML_SetAllocTrackerActivationThreshold
```

ngen starts Python inside its own process, where a shared library is loaded
only once. A Python module then gets the copy that was loaded first, which may
be older than the one it was built for. There are two causes.

### A library from the HPC modules

ngen's own libraries can load an older copy first: UDUNITS, from the HPC
modules, loads the site's expat, while the Sandbox Python needs a newer one.
`sandbox --run` and `sandbox_activate.sh` therefore preload the Sandbox
environment's `libstdc++.so.6` and `libexpat.so.1`, which keep every older
interface, so ngen's libraries and Python both use them. Check that they are
preloaded in your shell:

```bash
echo "$LD_PRELOAD" | tr ':' '\n'
```

For an ngen command you run yourself in a shell without them, preload them as
in [Testing ngen directly on Slurm](#testing-ngen-directly-on-slurm). If the
error names another library, add that library from `$SANDBOX_ENV/lib` to
`LD_PRELOAD` the same way, and report it at
<https://github.com/ajkhattak/NextGenSandbox/issues>.

### Two Sandbox environments in one shell

ngen can also load Python from one Sandbox environment and shared libraries
from another. This happens when one shell has sourced `sandbox_activate.sh`
from two checkouts, or from two settings files with different build folders.
Check for another `.../venv/sandbox/lib` in the library paths:

```bash
echo "$LD_PRELOAD" | tr ':' '\n'
echo "$LD_LIBRARY_PATH" | tr ':' '\n'
```

`sandbox` stops before it starts when it finds one. Source
`sandbox_activate.sh` again in the checkout you are using: it removes every
other Sandbox environment from `PATH`, `LD_LIBRARY_PATH`, `LIBRARY_PATH`, and
`LD_PRELOAD` and puts its own first. Opening a new terminal also works. A shell
startup file that sources another checkout's `sandbox_activate.sh`, or sets
these variables, brings the other environment back in every new terminal.

## MPI Compiler Variables Are Not Set

`./bootstrap.sh --check` reports the C, C++, and Fortran compilers used behind
the loaded MPI wrappers. Before building ngen and its models, select those
wrappers explicitly:

```bash
export CC="$(command -v mpicc)"
export CXX="$(command -v mpicxx)"
export FC="$(command -v mpifort)"
export F90="$FC"
./bootstrap.sh --check
```

For routine HPC builds, prefer GCC with an OpenMPI and NetCDF stack built using
the same GCC version. Keep optional Intel builds in a separate
`SANDBOX_BUILD_DIR`. Do not set `FC=gfortran` while `CC` and `CXX` use
Intel-backed MPI wrappers; that mixes compiler runtimes within one build.

If the check says the existing ngen CMake compilers use a different compiler
family, rebuild the compiled components with
`./bootstrap.sh --ngen --models --troute --clean`. Preserve any `LIBRARY_PATH`
set by the loaded compiler and NetCDF modules because t-route uses it while
linking native extensions. Do not replace it with `LD_LIBRARY_PATH`.

### Intel compilers with OpenMPI

Older t-route setup files assume that any Intel compiler is paired with Intel
MPI and try to link `libmpifort`. OpenMPI does not provide that Intel MPI
library. NextGenSandbox detects an Intel Fortran compiler behind an OpenMPI
wrapper and adjusts the t-route wheel build to use OpenMPI's `libmpi` plus the
Intel compiler runtime libraries. This is a temporary compatibility adjustment
that can be removed after t-route detects the MPI implementation upstream.

If the t-route wheel still fails, retain the first linker error printed above
`Failed building wheel for troute.network`; the final `CalledProcessError` only
reports that the link command failed. Confirm the active wrappers with:

```bash
mpicc --showme:command
mpifort --showme:command
mpifort --showme:link
```

All three commands must describe the compiler and OpenMPI installation loaded
by the active Sandbox profile.

### Compiler terminated by a kill signal

A compiler process terminated by `kill signal` commonly indicates that the
build exceeded available memory. `sandbox_activate.sh` defaults to two concurrent CMake
build processes. Reduce it to one on a memory-constrained node:

```bash
export SANDBOX_BUILD_JOBS=1
./bootstrap.sh --ngen --models
```

Increase `SANDBOX_BUILD_JOBS` only when the build node has enough memory. This
setting controls ngen and model compilation; the t-route build remains serial.

## Git Submodules Not Initialized

Symptom:

```text
[MISSING] Not initialized: ... extern/<name>
```

Fix:

```bash
git submodule update --init --recursive
```

Then rerun the relevant build step and `./bootstrap.sh --check`.

## Subsetting Failed For A Gage

Failed subsetting work is written to:

```text
<input_dir>/failed_gages/<gage_id>/subsetting_error.txt
```

Common causes:

- the gage ID is not valid or not present in the selected hydrofabric
- `subsetting.hydrofabric.gpkg_path` points to the wrong hydrofabric version
- DEM-derived attributes were requested but the DEM path is invalid
- R subsetting packages are missing

If `subsetting.hydrofabric.compute_divide_attributes: FALSE`, the workflow
should only subset geopackages and should not create DEM output.

If a large local-hydrofabric batch pauses during gage metadata lookup, set the
common domain explicitly under `general`, for example:

```yaml
general:
  domain: conus
  gages:
    option: ids
    ids: ["01308000", "03366500"]
```

Without this field, Sandbox queries USGS metadata to infer the domain for each
gage. Use separate batches when gages span multiple domains.

## The Hydrofabric Download Fails

Without `subsetting.hydrofabric.gpkg_path`, the first `sandbox --subset`
downloads the NextGenSandbox hydrofabric (2.4 GB) into
`$SANDBOX_DATA_DIR/hydrofabric` and unpacks it (5.8 GB). The message says what
went wrong:

- `Not enough free space in <folder>`: the download and the unpacked file need
  about 8.2 GB together. Set `SANDBOX_DATA_DIR` in `sandbox_settings.sh` to a
  folder with more space, such as project or scratch storage on HPC, then
  source `sandbox_activate.sh` again.
- `does not match its checksum`: the download was incomplete or changed on the
  way, often by a proxy. Run the command again; nothing partial is kept.
- `Could not download the hydrofabric`: this computer cannot reach
  `zenodo.org`. Download it on a computer or login node that can, with
  `sandbox download hydrofabric`, then run `--subset` where you need it.
- `subsetting.hydrofabric.gpkg_path does not exist`: the configured file is
  missing. Correct the path, or remove `gpkg_path` to use the NextGenSandbox
  hydrofabric.

To download it yourself instead, see
[Prepare the hydrofabric](./workflow.md#prepare-the-hydrofabric).

## This Computer Cannot Reach The Data

Before `sandbox --subset` or `sandbox --forc` starts, Sandbox checks that the
data sources the step needs can be reached, and stops with a message such as:

```text
ERROR: sandbox --forc downloads data, but this computer cannot reach:
  - AORC forcing data (s3://noaa-nws-aorc-v1-1-1km): https://noaa-nws-aorc-v1-1-1km.s3.amazonaws.com/ ([Errno 111] Connection refused)
```

The sources checked are:

| Step | Source | When |
|---|---|---|
| `--forc` | AORC forcing data (`aorc_source` in `configs/basefiles/config_aorc.yaml`) | unless `forcings.forcing_dir` points to existing NetCDF files |
| `--subset` | NextGenSandbox hydrofabric on Zenodo | `subsetting.hydrofabric.gpkg_path` is not set and the hydrofabric is not yet in `$SANDBOX_DATA_DIR/hydrofabric` |
| `--subset` | `lynker-spatial` bucket (DEM, TWI, model attributes) | `subsetting.hydrofabric.compute_divide_attributes: true` |
| `--subset` | USGS Water Data API (each gage's domain) | `general.domain` is not set |
| `--subset` | `subsetting.hydrofabric.gpkg_path` or `subsetting.dem.input_file` | when either is an `s3://` or `https://` location |

HPC compute nodes usually have no internet access. Run these steps on an
interactive or login node, not in an `sbatch` job. Any HTTP answer counts as
reachable, and proxy settings in `HTTPS_PROXY` are used. If the computer
reaches the data in a way the check does not use, skip it with
`SANDBOX_SKIP_NETWORK_CHECK=1`. Setting `general.domain` removes the USGS
lookup.

## Forcing Download Or Network Failure

Symptoms:

```text
Forcing generation failed before post-processing.
```

or missing NetCDF forcing files after `sandbox --forc`.

Common causes:

- remote forcing data service is unavailable
- network access is blocked on the login/compute node
- requested time period is outside available forcing data
- forcing output directory does not match `general.resource_layout`

Check the per-step terminal output and verify the expected forcing directory
from [directory_layout.md](./directory_layout.md).

## Smoke Test Expectations

Run the smoke test from the active Sandbox environment:

```bash
python test/sandbox_test.py --all
```

Expected final message:

```text
SUCCESS: NextGenSandbox smoke test completed. Installation and the core workflow are ready.
```

It uses the NextGenSandbox hydrofabric, downloading it the first time (see
[The Hydrofabric Download Fails](#the-hydrofabric-download-fails)); add
`--gpkg <path/to/file.gpkg>` to test with another file. If the test fails, run
the individual steps to isolate the problem:

```bash
python test/sandbox_test.py --subset
python test/sandbox_test.py --forc
python test/sandbox_test.py --conf
python test/sandbox_test.py --run
```

## Dry Run

After `sandbox --conf` has generated run files, use dry-run mode to validate
the execution setup without launching ngen or ngen-cal:

```bash
sandbox --dryrun -i configs/my_sandbox_config.yaml
```

`--dryrun` is standalone. Do not combine it with `--run`.
