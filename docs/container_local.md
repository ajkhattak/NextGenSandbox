# Container Setup on a Local Machine (Preview)

Use Docker on a Linux workstation or Mac. This route uses prebuilt software;
you do not install the native model prerequisites or run `./bootstrap.sh`.
For an HPC system, use [Apptainer setup](container_hpc.md) instead.

## Before You Start

- Have internet access for Docker and the image download.
- Allow at least 15 GB of free disk for the full image, plus Docker's own
  storage. Experiment inputs and outputs will need additional space later.
- The image is `linux/amd64`. Intel/AMD x86-64 Linux and Intel Macs use that
  architecture. Apple Silicon Macs need amd64 emulation in Docker Desktop;
  it can be slower and is not covered by the Linux image tests. The
  [native route](install_native.md) is an alternative on Apple Silicon.

You do not need Git, a local Python installation, a project configuration,
or a USGS API key to complete this setup.

## 1. Install and Start Docker

- **Linux:** follow [Docker Engine installation](https://docs.docker.com/engine/install/)
  for your distribution, then its
  [post-installation steps](https://docs.docker.com/engine/install/linux-postinstall/)
  to start the service and configure access. Use an administrator-approved
  setup; Docker daemon access is privileged.
- **macOS:** install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/)
  for your Mac, launch the application, and wait for its engine to start.

In a terminal, verify the client can reach the engine:

```bash
docker version
docker run --rm hello-world
```

`docker version` should show both **Client** and **Server** information. The
second command should print `Hello from Docker!`. If it cannot connect to the
daemon, start Docker; on Linux, resolve permission errors using the Docker
installation guide before continuing. Do not work around them by changing
permissions on the Docker socket.

## 2. Obtain the Image

The full image includes all software components of the native installation:

```bash
docker pull --platform linux/amd64 ghcr.io/ajkhattak/nextgen-sandbox:full
```

The download is approximately 3.4 GB and the unpacked image approximately
11 GB. This downloads software, not basin or forcing data. You do not need
to clone the repository or build the image yourself.

See [image choices and versions](container.md#choose-an-image) if you need a
smaller image or a particular version.

## 3. Verify the Installation

Run a help command, without mounting a project or starting a simulation:

```bash
docker run --rm --platform linux/amd64 \
  ghcr.io/ajkhattak/nextgen-sandbox:full sandbox --help
```

Expect the Sandbox command's usage and options, with no error. For a shell
with the image's environment loaded:

```bash
docker run --rm -it --platform linux/amd64 \
  ghcr.io/ajkhattak/nextgen-sandbox:full
```

Type `exit` to leave the shell. Nothing needs to be installed inside it.

## Setup Complete

Docker can start the NextGenSandbox image. Keep Docker running when you use
Sandbox; no host `source ./sandbox_activate.sh` is needed for this route.

Next, follow [First Run (Offline): Docker](tutorial_offline.md#docker-on-a-local-machine).
That page creates the first example's files. Project mounts, environment
variables, and experiments are explained later in
[Run Your Project with Docker](workflow.md#docker-on-a-local-machine).
