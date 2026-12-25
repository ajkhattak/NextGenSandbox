# Native Installation

This route builds NextGenSandbox on Linux, an HPC system, or macOS, without
Docker or Apptainer. It installs the Sandbox and forcing Python environments,
the subsetting dependencies, ngen, the models, and t-route.

Choose **one** presentation after preparing the prerequisites and checkout:

- [Install with one command](#install-with-one-command), recommended.
- [Quick Path](#quick-path), the same build one step at a time.
- [Detailed instructions](install_details.md), the same installation with more
  explanation. That guide includes the checkout and site-settings steps below;
  do not clone twice if you already completed them.

## Before You Begin

- Prepare the [build prerequisites for your platform](prerequisites.md):
  download tools, compilers, MPI, CMake, NetCDF, Boost, UDUNITS2, and SQLite3.
  On macOS, install system R as well.
- Use project or scratch storage on HPC, rather than a small home directory.
  If login nodes restrict compilation, use an interactive node with internet
  access and enough memory for the build.
- You do not need to install Python separately. On Linux x86-64 and Apple
  Silicon with macOS 14 or later, Sandbox installs pixi and its locked
  environments. On other platforms, you must provide
  [conda](install_details.md#build-with-conda-instead-of-pixi) before building.

`./bootstrap.sh --all` builds Sandbox and the models; it does **not** install
system compilers or libraries for you.

## Prepare the Checkout

In Bash or zsh, start in the writable folder where you want the repository.
If you already have a checkout, open it in a new terminal and run only
`source ./sandbox_activate.sh`. Don't clone again.

```bash
git clone --depth 10 --recurse-submodules --shallow-submodules \
  https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
```

The first activation creates `sandbox_settings.sh`. The message that the
environment has not been built is expected. All remaining commands run from
this repository folder.

Open `sandbox_settings.sh`, not `sandbox_activate.sh`:

- **HPC:** load a matched compiler/MPI/NetCDF module stack and CMake, set
  `BOOST_ROOT` if needed, and choose `SANDBOX_BUILD_DIR` on project or scratch
  storage.
- **Local Linux or macOS:** keep the defaults if the prerequisites are already
  installed; set `BOOST_ROOT` if Boost is outside the normal search path.

Then reload the settings:

```bash
source ./sandbox_activate.sh
```

See [site settings in detail](install_details.md#step-2-review-your-site-settings)
if you are unsure which modules or paths to use. A USGS API key is not a setup
prerequisite.

## Install With One Command

First complete [Before You Begin](#before-you-begin) and
[Prepare the Checkout](#prepare-the-checkout) above.

On **macOS**, install the [subsetting packages](install_details.md#macos)
in your system R if you haven't already. Return here after that step;
`--all` checks those packages before building.

Build, activate, and check the installation:

```bash
./bootstrap.sh --all
source ./sandbox_activate.sh
./bootstrap.sh --check
```

The build checks its prerequisites first and stops with a hint if something
is missing. If a build fails, fix the reported problem and run `--all` again;
completed components are reused when up to date. Logs are in
`$SANDBOX_BUILD_DIR/logs/`.

The first install of the Python environments is a large download and can take
several minutes. Lines such as this one, every 30 seconds, show that it is
still working:

```text
Still installing sandbox: 2 min 10 s, 640 MB added to the package cache
```

Continue to [Verify the Installation](#verify-the-installation). For skipped
components and other build options, see
[one-command build options](install_details.md#one-command-build-options).

## Quick Path

Use this **instead of** `--all`, after preparing the same prerequisites and
[checkout](#prepare-the-checkout) above.

### 1. Build and Activate the Python Environments

```bash
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

This installs the Sandbox and forcing environments. `command -v sandbox`
should now point inside `$SANDBOX_ENV`.

### 2. Install the Subsetting Dependencies

**Linux and HPC:**

```bash
./bootstrap.sh --subset
```

**macOS:** with [system R](prerequisites.md#macos) installed, run this
from the repository folder if you haven't already installed the packages:

```bash
Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install
```

This installs software dependencies only; it does not prepare basin data.

### 3. Build ngen, the Models, and t-route

Keep the Sandbox environment and your chosen compiler modules loaded:

```bash
./bootstrap.sh --ngen --models --troute
```

These components build in the required order. If a step fails, see
[Diagnostics](diagnostics.md) before rerunning it.

### 4. Check the Installation

```bash
./bootstrap.sh --check
```

Continue with the completion criteria below. The
[detailed guide](install_details.md) explains each step and rebuilding.

## Verify the Installation

Both routes finish with `./bootstrap.sh --check`. It should find:

- the Sandbox and forcing environments, and the `sandbox` command;
- the subsetting dependencies, including R packages;
- ngen, the model libraries, and t-route;
- initialized submodules and up-to-date components under **Build Status**.

**Recommended Next Steps** should say `No action required.` If a component is
missing or out of date, follow the check's recommendation or
[Diagnostics](diagnostics.md). You do not need a project configuration or
input datasets for this check.

## Setup Complete

In each new terminal, return to the repository folder and run
`source ./sandbox_activate.sh` before using Sandbox.

Next, follow [First Run with Native Sandbox](tutorial_offline.md#option-1-first-run-with-native-sandbox).
That is a separate, small simulation using the bundled inputs, not another
installation step.
