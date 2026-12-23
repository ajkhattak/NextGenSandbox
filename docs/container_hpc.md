# Container Setup on HPC (Preview)

Use this guide for Apptainer on a Linux x86-64 HPC system. It installs the
prebuilt image, not a native build of ngen or the models. No Docker, compiler,
MPI, NetCDF, or R installation is needed on the host for those models.

## Before You Start

- Use a login node, or an interactive node, with internet access.
- Have Git, Bash, and your site's Apptainer module available. If your site
  provides SingularityCE instead, use `singularity` in place of `apptainer`
  in the commands below.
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

Give Apptainer a writable cache outside a small home directory, then pull
the full image:

```bash
export APPTAINER_CACHEDIR="$SANDBOX_BUILD_DIR/apptainer/cache"
export APPTAINER_TMPDIR="$SANDBOX_BUILD_DIR/apptainer/tmp"
mkdir -p "$APPTAINER_CACHEDIR" "$APPTAINER_TMPDIR"
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox:full
IMAGE="$PWD/nextgen-sandbox.sif"
```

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
on a node can take a minute or more. Repeat this help command inside an
allocation on a compute node before relying on the image there.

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
