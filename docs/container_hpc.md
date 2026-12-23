# Container Setup on HPC (Preview)

Use this guide for Apptainer on a Linux x86-64 HPC system. It installs the
prebuilt image, not a native build of ngen or the models. No Docker, compiler,
MPI, NetCDF, or R installation is needed on the host for those models.

## Before You Start

- Use a login node, or an interactive node, with internet access.
- Have Git, Bash, and your site's Apptainer module available. If your site
  provides SingularityCE instead, use `singularity` in place of `apptainer`
  for the module and commands below, and use the SingularityCE download
  block in step 3.
- Allow about 30 GB on project or scratch storage for the image, conversion
  cache, and optional host Python environments. This excludes experiment
  inputs and outputs.
- Making the image file needs more than 4 GB of memory. Use an appropriate
  interactive allocation if your site does not permit this on a login node.
  Ask HPC support which internet-enabled node to use if unsure.

A USGS API key and basin data are **not** needed for setup.

## 1. Get the Repository

In a new terminal, on project or scratch storage:

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
```

The activation creates `sandbox_settings.sh`. A message that the Python
environment has not been built is expected. Stay in this repository folder
for the remaining steps.

## 2. Edit the Settings

In `sandbox_settings.sh`, load the runtime and choose installation storage:

```bash
module purge
module load apptainer     # use your site's module name
export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build"
export SANDBOX_DATA_DIR="$SANDBOX_REPO/data"
```

Do not add the compiler, MPI, or NetCDF module stack used for native model
builds. The image supplies its own libraries. Reload the settings and confirm
that the runtime is available:

```bash
source ./sandbox_activate.sh
apptainer --version
```

Expect an Apptainer version. If the command is missing, check the module name
with your HPC support. If you also maintain a native installation, use
[separate settings](launcher_reference.md#separate-settings-for-the-container)
instead of replacing its compiler settings.

## 3. Obtain the Image

Give your runtime a writable cache outside a small home directory, then pull
the full image. Use **one** of these blocks.

**Apptainer:**

```bash
export APPTAINER_CACHEDIR="$SANDBOX_BUILD_DIR/apptainer/cache"
export APPTAINER_TMPDIR="$SANDBOX_BUILD_DIR/apptainer/tmp"
mkdir -p "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR"
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox:full
IMAGE="$PWD/nextgen-sandbox.sif"
```

**SingularityCE:**

```bash
export SINGULARITY_CACHEDIR="$SANDBOX_BUILD_DIR/singularity/cache"
export SINGULARITY_TMPDIR="$SANDBOX_BUILD_DIR/singularity/tmp"
mkdir -p "$SINGULARITY_CACHEDIR" "$SINGULARITY_TMPDIR"
singularity pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox:full
IMAGE="$PWD/nextgen-sandbox.sif"
```

SingularityCE uses its own [cache and temporary-directory variables](https://docs.sylabs.io/guides/latest/user-guide/build_env.html),
not the `APPTAINER_` variables. Keep these directories private to your user.

This downloads the published software and creates `nextgen-sandbox.sif`; it
does not build the models from source. `:full` includes all components of the
native installation. See [image choices](container.md#choose-an-image) if you
need a smaller image or a specific version.

Keep the image on storage visible from the login and compute nodes. Do not
run `./bootstrap.sh --all`, `--ngen`, `--models`, `--troute`, or `--subset` on
the host for this installation.

## 4. Optional: Install the Host Launcher Environment

**For Sandbox Launcher campaigns**, install the host Python environments:

```bash
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

This installs Python tools for scheduling, input preparation, and status
reporting; the model software still comes from the image. No native compiler
stack is needed. Allow roughly 5 GB for these environments; a slow disk or
network can leave the build at `preparing distributions` for several minutes.

**For commands run only inside the image**, skip this optional step and
continue below. The image already contains Sandbox and Python.

## 5. Verify the Installation

Check the image without preparing any inputs or running a model:

```bash
apptainer run --cleanenv "$IMAGE" sandbox --help
```

Expect the Sandbox command's usage and options, with no error. The first start
on a node can take a minute or more.

Also verify execution **on a compute node**, not just the login node. Enter
an interactive allocation using your site's instructions. In that compute-node
shell, replace the path below with your shared repository location and run:

```bash
cd /path/to/NextGenSandbox
source ./sandbox_activate.sh
IMAGE="$PWD/nextgen-sandbox.sif"
apptainer run --cleanenv "$IMAGE" sandbox --help
```

Use `singularity run` instead of `apptainer run` for SingularityCE. Reloading
the settings loads the runtime module in this shell; setting `IMAGE` again
avoids depending on a variable from the login shell. Expect the same usage
text. No input data, project YAML, or simulation is needed for either check.

If you installed the host environment in step 4, also check:

```bash
sandbox --help
sandbox-launcher --help
```

Expect both commands' usage text. You do not need a project YAML file for
these checks. A host `./bootstrap.sh --check` can report ngen or model builds
as missing: that is expected because this route uses the image instead.

### If a Check Fails

| Message | Next step |
| --- | --- |
| `apptainer: command not found` | Reload the settings and check your site's runtime module. |
| `mksquashfs: executable file not found` while pulling | Ask HPC support for a conversion node with squashfs-tools. |
| `signal: killed` while pulling | Use an allocation with more memory. |
| `squashfuse not found` followed by failure to run | Ask HPC support to check the site's mounting tools or setuid installation. |
| `Operation not permitted` | Ask HPC support to check user-namespace and container permissions; more memory does not fix this. |

The helper programs may be supplied with Apptainer rather than on your shell's
`PATH`. The actual help-command check is what confirms execution works here.

## Setup Complete

You have a verified image file and, if selected, the host launcher tools. In
a new terminal, return to the repository folder and run:

```bash
source ./sandbox_activate.sh
IMAGE="$PWD/nextgen-sandbox.sif"
```

Next, follow [First Run (Offline): Apptainer](tutorial_offline.md#apptainer-on-hpc).
Project configuration, data preparation, and job submission come after setup
in [Run a Project](workflow.md) and [Sandbox Launcher](launcher.md).
