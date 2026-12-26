# Container Setup on HPC (Preview)

Use this guide for Apptainer or SingularityCE on a Linux x86-64 HPC system.
You'll install the host tools and pull the prebuilt image. Skip the native build.

## Before You Start

- Use an internet-connected node where your site permits software setup
  and your container runtime works. Use an interactive compute node if
  the login node cannot run the same modules.
- Have Git, Bash, and your site's Apptainer module available. If your site
  provides SingularityCE instead, use `singularity` in place of `apptainer`
  for the module and commands below.
- For the automatic pixi download, the host needs `curl` or `wget`, `tar`,
  `gzip`, and either `sha256sum` or `shasum`. You don't need to install
  pixi, Python, or conda yourself.
- Allow about 30 GB on project or scratch storage for the image, conversion
  cache, and lightweight host launcher. This excludes experiment
  inputs and outputs.
- Making the image file needs more than 4 GB of memory. Use an appropriate
  interactive allocation if your site does not permit this on a login node.
  Ask HPC support which internet-enabled node to use if unsure.

## 1. Get the Repository

Use a writable folder on project or scratch storage shared by the login
and compute nodes. If you already have a checkout, open its top-level
folder in a new terminal and skip to [Step 2](#2-edit-the-settings).
Otherwise, run:

```bash
git clone --depth 10 --recurse-submodules --shallow-submodules \
  https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
```

The first activation creates `sandbox_settings.sh`. A message that the
environment has not been built is expected. You only need the container
installation below. Run all remaining setup commands from the repository
folder, the one containing `bootstrap.sh`.

## 2. Edit the Settings

**Container only:** edit `sandbox_settings.sh`. If it doesn't exist yet,
run `source ./sandbox_activate.sh` to create it.

**Already using a native build:** leave `sandbox_settings.sh` unchanged.
Create a separate file once with
`cp -i configs/sandbox_settings.example.sh sandbox_settings_container.sh`.
Edit this copy instead. In this terminal and each new container session,
including on compute nodes, run `export SANDBOX_SETTINGS=sandbox_settings_container.sh`
**before** sourcing `sandbox_activate.sh`.

In the settings file you chose, load the runtime and set your storage paths.
If sharing a checkout, use your native build and data paths in place of
the examples below:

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

Expect the runtime version. If the command is missing, check the module name
with your HPC support.

Prepare the host's container tools once, then reload the environment:

```bash
./bootstrap.sh --container
source ./sandbox_activate.sh
```

This installs the image utilities, prepares cache and temporary folders,
and sets up Sandbox Launcher to communicate with Slurm on the host. You
don't need `./bootstrap.sh --sandbox`.

## 3. Obtain the Image

From the repository folder, pull the full image. If you changed nodes or
opened a new terminal, reload your settings with `source ./sandbox_activate.sh`
first so the image utilities are on your path.

```bash
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox:full
```

For SingularityCE, use `singularity pull` instead. No extra flags or cache
variables are needed; activation handles the appropriate runtime settings.
Explicit cache locations already set by your site are preserved.

Keep `nextgen-sandbox.sif` in the repository on shared storage so both login
and compute nodes can read it. See [image choices](container.md#choose-an-image)
for other versions.

## 4. Verify the Installation

Put `--container` immediately after either command, even if this is your only
installation. Without the flag, both commands require a native installation.

```bash
sandbox --container --help
sandbox-launcher --container --help
```

Expect both commands' usage and options, with no error. The first start
on a node can take a minute or more. The shortcut uses Apptainer if available,
otherwise SingularityCE. It looks for `nextgen-sandbox.sif` in the repository.
For a different location, set `SANDBOX_CONTAINER_IMAGE` to the full path of the
SIF file in `sandbox_settings.sh` using `export`.

**Already checked on a compute node?** Go to [Setup Complete](#setup-complete).
Otherwise, repeat the check in an interactive compute-node allocation.
Replace the example path with your shared repository location. If you created
a separate settings file in Step 2, run
`export SANDBOX_SETTINGS=sandbox_settings_container.sh` before activation.

```bash
cd /path/to/NextGenSandbox
source ./sandbox_activate.sh
sandbox --container --help
sandbox-launcher --container --help
```

Expect the same usage text.

A host `./bootstrap.sh --check` can report ngen or model builds
as missing: that is expected because this route uses the image instead.

### If a Check Fails

| Message | Next step |
| --- | --- |
| `not loaded in this shell`, `not fully loaded in this shell` | Run `source ./sandbox_activate.sh` in this shell. If the message returns, load your site's runtime module in `sandbox_settings.sh`. |
| `apptainer: command not found` | Reload the settings and check your site's runtime module. |
| `mksquashfs` or `unsquashfs` not found | Run `./bootstrap.sh --container`, then source `sandbox_activate.sh` again in this shell. |
| `signal: killed` while pulling | Use an allocation with more memory. |
| `squashfuse not found` or `Converting SIF file to temporary sandbox` | Reload `sandbox_activate.sh`; rerun `./bootstrap.sh --container` if needed. If mounting still fails, ask HPC support about FUSE or setuid support. |
| `Operation not permitted` | Ask HPC support to check user-namespace and container permissions; more memory does not fix this. |

The helper programs may be supplied with Apptainer rather than on your shell's
`PATH`. The actual help-command check is what confirms execution works here.
An optional `gocryptfs not found` notice does not prevent running this
unencrypted image. Network interruptions during a pull are separate from
missing tools; setup cannot guarantee connectivity to the image registry.

## Setup Complete

Stay on the host and continue to [First Run (Offline): HPC container](tutorial_offline.md#apptainer-or-singularityce-on-hpc).
