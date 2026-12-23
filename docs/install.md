# Install NextGenSandbox

Choose **one** installation route. Both provide Sandbox, ngen, the models,
and t-route. You do not need a project configuration, basin data, or a USGS
API key to complete setup.

| Route | What you install | Choose it when |
| --- | --- | --- |
| [Option 1: Native installation](#option-1-native-installation) | Build the software directly on an HPC system or local computer, without Docker or Apptainer. | You want a native installation or need to change model source code. |
| [Option 2: Container installation](#option-2-container-installation) (preview) | Use an image with the software already built. | You want to avoid installing compilers and building the models. |

The native and HPC container guides use the same shallow clone, including
the pinned submodule sources with a short Git history. One checkout supports
both routes; do not clone again when switching. Docker-only setup does not
require a checkout.

New to NextGen? [NextGen in 5 Minutes](nextgen_primer.md) introduces the terms
used in these guides.

## Option 1: Native Installation

Use Linux, an HPC system, or macOS. First prepare the
[native build prerequisites](prerequisites.md), then choose **one** of these
presentations. They install the same components; only the level of explanation
differs. You do not need to follow all three.

| Presentation | Follow |
| --- | --- |
| **A. One command (recommended)** | [Native setup, then Install With One Command](install_native.md): prepare your site settings, then run `./bootstrap.sh --all`. |
| **B. Quick Path** | [Native setup, then Quick Path](install_native.md): run each build step yourself, with short explanations. |
| **C. Detailed instructions** | [Native installation in detail](install_details.md): the same steps, with platform-specific settings and explanations. |

All three finish with the same [installation check](install_native.md#verify-the-installation).
Native prerequisites do **not** apply to the container route below.

## Option 2: Container Installation

The image supplies ngen, the models, t-route, and their libraries. You do not
install a compiler, MPI, NetCDF, Boost, or R on the host for the models.
Follow the setup for your computer, starting at step 1:

| Computer | Runtime | Setup guide |
| --- | --- | --- |
| **A. HPC system** | Apptainer, usually provided by your site | [Container setup on HPC](container_hpc.md) |
| **B. Local Linux workstation or Mac** | Docker Engine or Docker Desktop | [Container setup on a local machine](container_local.md) |

The published images are `linux/amd64` (Intel/AMD x86-64). Apple Silicon needs
Docker's amd64 emulation; see the local guide's limitations before choosing
it. [Container installation](container.md) explains the image choices.

The HPC guide prepares the container host tools with `./bootstrap.sh --container`.
The separate `./bootstrap.sh --sandbox` step is needed only if you want to
use Sandbox Launcher on the host. Neither step builds ngen or the models.

## After Setup

Stop installing when your chosen guide says **Setup complete**. Continue to
[First Run (Offline)](tutorial_offline.md), using its native, Apptainer, or
Docker instructions. Project configuration, model-data downloads, and running
experiments are covered after setup, not required to finish it.

If setup fails, use the troubleshooting section in that guide or
[Diagnostics](diagnostics.md).
