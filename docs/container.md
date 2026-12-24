# Container Installation (Preview)

This is [Option 2 of Install](install.md#option-2-container-installation).
The image contains ngen, the models, t-route, and their environments already
built. You do not install compilers, MPI, NetCDF, Boost, or R for the models
on the host.

Choose the setup for your computer. Both guides end with a software check,
without a project configuration, model-data download, or simulation:

| Computer | Runtime | Follow from step 1 |
| --- | --- | --- |
| **A. HPC system** | Apptainer (or SingularityCE), provided by your site | [Container setup on HPC](container_hpc.md) |
| **B. Local Linux workstation or Mac** | Docker Engine or Docker Desktop | [Container setup on a local machine](container_local.md) |

!!! note "Preview"
    Published images are checked before publication. Apptainer has also been
    used on one HPC system so far; other sites may need their administrators
    to enable the runtime. The images are `linux/amd64` only. Apple Silicon
    requires emulation, which is not part of the native Linux image checks.

## Choose an Image

The setup guides use **`:full`**, which includes the same software components
as a complete native installation, including the R subsetting environment.
The smaller default image is optional if you do not need those R tools.

| Image | Included software | Approximate size |
| --- | --- | --- |
| `ghcr.io/ajkhattak/nextgen-sandbox:full` (recommended) | Sandbox, forcing tools, ngen, models, t-route, and R subsetting tools | 3.4 GB download; 11 GB unpacked |
| `ghcr.io/ajkhattak/nextgen-sandbox:latest` | The same, without the R subsetting environment | 2.5 GB download; 8 GB unpacked |

Pulling an image downloads the prebuilt software. With Apptainer, the pull
also packages it into a `.sif` file; it does not compile the models. You do
**not** need Docker on HPC to pull the image with Apptainer.

## Choose a Version

| Tag | Image |
| --- | --- |
| `latest`, `full` | The latest successful published build from `main`; these tags can change. |
| `1.2.3`, `1.2.3-full` | A release, when that version has been published. |
| `sha-<commit>`, `sha-<commit>-full` | One published commit of `main`, with the full 40-character commit ID. |

Not every commit has an image: documentation-only changes, older commits,
and unpublished branches may not have a SHA tag. For a launcher installation,
use an image compatible with the host checkout. Do not replace an image file
while a campaign is using it.

## Optional: Build an Image Yourself

Skip this section when using a published image. Building a custom image needs
Docker and is an advanced alternative to pulling one, not a step in normal
HPC setup. On a computer with Docker and Git:

```bash
git clone --depth 10 --recurse-submodules --shallow-submodules \
  https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
docker build --platform linux/amd64 -f docker/Dockerfile --build-arg SANDBOX_SKIP= \
  --label org.opencontainers.image.revision="$(git rev-parse HEAD)" \
  -t nextgen-sandbox:full .
docker run --rm --platform linux/amd64 nextgen-sandbox:full sandbox --help
```

If you already have the checkout, start with `docker build`; do not clone
again. Omit `--build-arg SANDBOX_SKIP=` to leave out the R subsetting tools.
The build downloads dependencies and compiles the models, so it takes longer
and needs more disk space than pulling an image.

## After Setup

Finish the [HPC](container_hpc.md) or [local](container_local.md) setup guide
first. Then continue to [First Run (Offline)](tutorial_offline.md). How to
mount a project, pass environment variables, and run experiments is covered
in [Run Your Project with a Container](workflow.md#option-2-run-your-project-with-a-container), after setup.
