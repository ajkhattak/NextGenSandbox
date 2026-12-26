# Install NextGenSandbox

Choose **one** installation route. Both provide Sandbox, ngen, the models,
and t-route. You do not need a project configuration, basin data, or a USGS
API key to complete setup.

| Route | What you install | Choose it when |
| --- | --- | --- |
| [Option 1: Native installation](#option-1-native-installation) | Build the software directly on an HPC system or local computer. | You have the build tools and want to run without a container. |
| [Option 2: Container installation](#option-2-container-installation) (preview) | Use an image with the software already built. | You want to avoid installing compilers and building the models. |

The native and HPC container guides use the same shallow clone, including
the pinned submodule sources with a short Git history. One checkout supports
both routes; do not clone again when switching. Docker-only setup does not
require a checkout.

## Option 1: Native Installation

On HPC, Linux, or macOS, prepare the [native build prerequisites](prerequisites.md).
Then choose **one** guide. All three install the same components.

| Guide | What to expect |
| --- | --- |
| [A. One command](install_native.md) (recommended) | Prepare the checkout and site settings, then run `./bootstrap.sh --all`. |
| [B. Quick Path](install_native.md) | Prepare the same checkout and settings, then run each build step with short explanations. |
| [C. Detailed instructions](install_details.md) | Follow the build step by step with platform-specific explanations. |

## Option 2: Container Installation

Skip the native prerequisites. Both guides use the **`:full`** image,
which includes the subsetting tools needed for the online tutorial.

| Computer | Runtime | Setup guide |
| --- | --- | --- |
| **A. HPC system** | Apptainer or SingularityCE, usually provided by your site | [Container setup on HPC](container_hpc.md) |
| **B. Local Linux workstation or Mac** | Docker Engine or Docker Desktop | [Container setup on a local machine](container_local.md) |

The published images are `linux/amd64` (Intel/AMD x86-64). Apple Silicon needs
Docker's amd64 emulation; see the local guide's limitations before choosing
it. [Container installation](container.md) explains the image choices.

On HPC, `./bootstrap.sh --container` includes the host tools and Sandbox
Launcher. No separate `./bootstrap.sh --sandbox` or native model build is needed.

## After Setup

When your guide says **Setup complete**, go to [First Run (Offline)](tutorial_offline.md).

If setup fails, use the troubleshooting section in that guide or
[Diagnostics](diagnostics.md).
