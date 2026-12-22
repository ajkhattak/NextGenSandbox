# Install and Verify NextGenSandbox

This guide explains how to install NextGenSandbox and verify that its core
workflow runs on a new machine.

- Use [Install With One Command](#install-with-one-command) to check the
  build prerequisites and build everything with `./bootstrap.sh --all`.
- Use the [Quick Path](#quick-path) to run the same steps one at a time.
- [Use the container](#use-the-container) (preview) to skip the build: ngen,
  the models, and t-route come already built, for Docker or Apptainer.
- See [Install in Detail](install_details.md) for platform-specific guidance:
  site settings and HPC toolchains, pixi and conda, the subsetting
  dependencies, and the builds.
- See [diagnostics.md](./diagnostics.md) when a check or build step fails.

After installation, the next step is
[a first run, offline](tutorial_offline.md): a one-year run of a small basin
with data that ships in the repository. New to NextGen? Read
[NextGen in 5 Minutes](nextgen_primer.md) first.

## Before You Begin

You need Linux, an HPC system, or macOS, with:

- Git, Bash, and `curl` or `wget`
- internet access while installing
- the compilers and libraries that ngen and the models are built with, such
  as MPI, NetCDF, and Boost (see [Build Prerequisites](prerequisites.md))

You don't need Python or conda: [pixi](https://pixi.sh) installs the locked
environments without administrator rights.

Your site settings, such as HPC modules, compilers, and the build folder, go in
`sandbox_settings.sh`. Running `source ./sandbox_activate.sh` creates it the
first time. A local installation can keep the defaults; on HPC, see
[Install in Detail: Step 2](install_details.md#step-2-review-your-site-settings).


## Install With One Command

`./bootstrap.sh --all` builds everything in order, the same steps as the
[Quick Path](#quick-path): the Python environments, the subsetting
environment, ngen, the models, and t-route. Run these commands from Bash or
zsh:

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
```

The first `source` creates `sandbox_settings.sh`. On a laptop or workstation,
its defaults are usually enough. On HPC, set the items in its "HPC: set these"
section first (see [Quick Path step 1](#1-clone-and-load-the-environment-profile)),
then source `sandbox_activate.sh` again. Then build:

```bash
./bootstrap.sh --all
source ./sandbox_activate.sh
```

The last `source` loads the new environment in your terminal; source
`sandbox_activate.sh` in each new terminal too. When `--all` finishes, it
prints your next steps; the first is
[a first run, offline](tutorial_offline.md).

Before it builds anything, `--all` checks what the build needs and lists every
problem it finds, each with a hint:

- that `sandbox_activate.sh` is loaded, the build and data folders can be
  written, and the submodules are downloaded;
- pixi (or conda), and internet access to github.com, conda.anaconda.org, and
  pypi.org;
- the MPI compiler wrappers, and the C, C++17, and Fortran compilers, by
  building a small test program with each;
- CMake 3.17 or newer, and the libraries ngen needs (MPI, Boost 1.86 or newer,
  SQLite3, UDUNITS2, and NetCDF), looked for the way ngen's build looks for
  them;
- NetCDF-Fortran, and that the Fortran compiler can use its `netcdf` module;
- on macOS, Homebrew's `gcc` and `netcdf-fortran`, which t-route is built with,
  and R with the subsetting packages.

If any check fails, nothing is built: fix the problems and run
`./bootstrap.sh --all` again. The [Build Prerequisites](prerequisites.md) page
lists what to install or load.

If a build step fails, `--all` stops there and shows hints for that step. Each
step's output is also saved in `$SANDBOX_BUILD_DIR/logs/`. After the fix, run
`./bootstrap.sh --all` again: the steps that finished are checked and skipped
where they are up to date, so the build continues with the step that failed.
To rerun only that step, use its option from the [Quick Path](#quick-path),
such as `./bootstrap.sh --ngen`.

To leave a step out, add `--skip` with its name: `sandbox`, `subset`, `ngen`,
`models`, or `troute`. For example, if you will not subset basins from the
hydrofabric yourself:

```bash
./bootstrap.sh --all --skip subset
```

Repeat `--skip`, or list several steps with commas (`--skip subset,troute`).
The checks for a skipped step are left out too: on macOS, R for `subset` and
Homebrew for `troute`. `--skip sandbox` uses the Python environments you
built before. When `--all` finishes, it names the skipped steps and the
command that builds them later, such as `./bootstrap.sh --subset`.

On HPC, building ngen and the models takes a while and runs two compiler
processes at a time (`SANDBOX_BUILD_JOBS`). If your login nodes limit long or
memory-heavy jobs, run `--all` in an interactive job on a node with internet
access. A compiler "terminated by kill signal" ran out of memory; see
[diagnostics.md](diagnostics.md#compiler-terminated-by-a-kill-signal).

## Use the Container

The [container image](container.md) (preview) has everything
`./bootstrap.sh --all` builds, so it needs no compilers, MPI, NetCDF, or
Boost. Build on your own computer instead if you want to change ngen, a model,
or t-route. The images are for Linux on x86-64 (`linux/amd64`).

| You want to | You need | Follow |
| --- | --- | --- |
| Run `sandbox` on a workstation | Docker | [Run It](container.md#run-it) |
| Run `sandbox` on HPC | Apptainer | [Apptainer](container.md#apptainer-hpc) |
| Run Sandbox Launcher campaigns | Apptainer, and the Sandbox environment (below) | [Run in a Container](launcher.md#run-in-a-container) |

Sandbox Launcher itself runs outside the container, so it needs the repository
and its Python environment, but not ngen, the models, or t-route:

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

On HPC, first set the build and data folders in `sandbox_settings.sh`, and load
the Apptainer module there. It is the only module you need: leave out the
compiler, MPI, and NetCDF modules, which can conflict with it.

Subsetting (`sandbox --subset`) needs the full image,
`ghcr.io/ajkhattak/nextgen-sandbox:full`.

## Quick Path

These are the steps that `./bootstrap.sh --all` runs, one at a time, so you can
check each result. Run these commands from Bash or zsh. HPC users should first
identify a matched compiler, MPI, NetCDF, and CMake module stack for their
site.

### 1. Clone and load the environment profile

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
```

Load the environment profile:

```bash
source ./sandbox_activate.sh
```

The first `source` creates `sandbox_settings.sh` in the repository folder. Its
defaults are suitable for a local installation. On HPC systems, open
`sandbox_settings.sh` and set the items in its "HPC: set these" section:

- uncomment and adjust the module commands;
- load a Boost module, or set `BOOST_ROOT` (ngen needs Boost 1.86 or newer);
- set `SANDBOX_BUILD_DIR` and `SANDBOX_DATA_DIR` to project or scratch storage.

Everything in its "Optional" section can stay commented out.

Then source `sandbox_activate.sh` again. See
[Install in Detail: Step 2](install_details.md#step-2-review-your-site-settings) for details.

Inspect the initial configuration:

```bash
./bootstrap.sh --check
```

`sandbox_activate.sh` must be sourced in each new terminal. At this stage, configured
paths should be reported. Warnings about environments, ngen, models, or t-route
are expected because they have not been built yet.

### 2. Build and activate the Python environment

Build the environments and load them. If pixi is not installed, the build
first installs it into `$SANDBOX_BUILD_DIR/pixi`; see
[Install in Detail: pixi](install_details.md#pixi).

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

These builds need the [build prerequisites](prerequisites.md), such as MPI,
NetCDF, and Boost, installed or loaded as modules. Keep the Sandbox environment
loaded. It uses the compilers set in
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
submodules. Its **Build Status** section should report ngen, the models, and
t-route as up to date.

Running a build again only rebuilds what changed. See
[Rebuilding](install_details.md#rebuilding).

The t-route source is pinned as `extern/t-route`. The build compiles directly
in that directory and installs into `$SANDBOX_ENV`, including local source
edits. It does not pull, switch branches, or create a copy under `$NGEN_DIR`.

### 5. Check the installation

```bash
./bootstrap.sh --check
```

Its **Build Status** section should report ngen, the models, and t-route as up
to date, and its **Recommended Next Steps** should say `No action required.`
If it lists a problem, follow its recommendation or see
[diagnostics.md](./diagnostics.md).

## Next: First Run (Offline)

Continue to [First Run (Offline)](tutorial_offline.md). It runs a small basin
for one year with data that ships in the repository, with no downloads, and
shows you the outputs. It takes under a minute and proves the installation
works.

If installation failed, use [diagnostics.md](./diagnostics.md). Contributors
can find the optional repository test suites in [testing.md](./testing.md).
