# Container (Preview)

The NextGenSandbox image has ngen, the models, t-route, and the Sandbox and
forcing environments already built, so it needs none of the
[build prerequisites](prerequisites.md). It is built by `./bootstrap.sh --all`,
the same build as [Install](install.md), on Ubuntu 24.04. There are two images:

| Image | Built with | For |
| --- | --- | --- |
| `ghcr.io/ajkhattak/nextgen-sandbox` | `./bootstrap.sh --all --skip subset` | runs from geopackages you already have, forcing, calibration |
| `ghcr.io/ajkhattak/nextgen-sandbox:full` | `./bootstrap.sh --all` | the same, and subsetting (`sandbox --subset`), with the R subsetting environment |

!!! note "Preview"
    The images are checked with Docker before they are published, and the
    default image also with Apptainer: a run on 3 MPI processes, and a
    calibration that is stopped and restarted (see
    [MPI and Restart Check](testing.md#mpi-and-restart-check)). These checks run
    on one computer, without Slurm. On HPC, the images have been used with
    Apptainer on one system: a Sandbox Launcher
    campaign (`launcher.container`) calibrated and validated 5 gages with PET,
    CASAM, and t-route, on 1 to 8 MPI tasks, and its calibration scores matched
    the same campaign without the container. Other HPC systems, and subsetting
    with Apptainer, are not checked yet.

## What Is in the Images

- ngen, the models, and t-route, built with GCC and OpenMPI.
- The Sandbox and forcing environments. PyTorch, for LSTM and dHBV, is the
  CPU-only build.
- The repository, in `/opt/sandbox`, with the tutorial in
  `/opt/sandbox/examples/tutorial`.
- In the full image only: the R subsetting environment, with WhiteboxTools.
  In the other, `sandbox --subset` does not work: use
  geopackages you already have (`general.gages.option: gpkg`; see
  [Gage list](configuration.md#gage-list)).
- `linux/amd64` only.

## Get the Images

You need Docker. `docker run` downloads an image the first time; to download
it ahead:

```bash
docker pull ghcr.io/ajkhattak/nextgen-sandbox
docker pull ghcr.io/ajkhattak/nextgen-sandbox:full
```

The download is about 2.5 GB, and 3.4 GB for the full image. Unpacked, they
take about 8 GB and 11 GB of disk.

| Tag | Image |
| --- | --- |
| `latest` (the default), `full` | built from `main`, updated with every change |
| `1.2.3`, `1.2.3-full` | a release; `1.2` and `1.2-full` follow its latest patch |

## Build the Images Yourself

You need Docker and the repository with its submodules
(`git clone --recurse-submodules`). From the repository folder:

```bash
docker build -f docker/Dockerfile -t ghcr.io/ajkhattak/nextgen-sandbox .
```

The full image, with subsetting:

```bash
docker build -f docker/Dockerfile --build-arg SANDBOX_SKIP= \
  -t ghcr.io/ajkhattak/nextgen-sandbox:full .
```

`SANDBOX_SKIP` is what `--skip` leaves out of `./bootstrap.sh --all`:
`subset` by default, nothing when empty.

The build downloads and compiles ngen, the models, and t-route, and installs
the environments, so it takes a while. Giving the images their registry names
makes the commands below use them.

## Run It

The image loads the Sandbox environment for every command. Options given
without a command go to `sandbox`. Two folders are meant for your files:

| Folder | Holds | Mount |
| --- | --- | --- |
| `/work` | your project: configuration, inputs, outputs; the working folder | `-v /path/to/my_project:/work` |
| `/data` | downloaded data, such as `sandbox download all` (`SANDBOX_DATA_DIR`) | `-v /path/to/sandbox_data:/data` |

The [first run](tutorial_offline.md), with its output kept in the current
folder:

```bash
docker run --rm -v "$PWD:/work" ghcr.io/ajkhattak/nextgen-sandbox bash -c \
  "cp -r /opt/sandbox/examples/tutorial/1_offline . &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml"
```

It prints the same scores as in [First Run](tutorial_offline.md), and writes
the run and the plot to `1_offline/output`.

Your own project, with the downloaded data:

```bash
docker run --rm -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  ghcr.io/ajkhattak/nextgen-sandbox --conf --run -i my_project.yaml
```

With the full image, the whole workflow, starting with subsetting. The first
`sandbox --subset` downloads the hydrofabric (2.4 GB) into `/data`, so mount a
folder that keeps it:

```bash
docker run --rm -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  ghcr.io/ajkhattak/nextgen-sandbox:full --subset --forc --conf --run -i my_project.yaml
```

Use paths inside the container in the configuration: relative paths, which
are taken from the configuration file's folder, or paths under `/work` and
`/data`.

Docker does not pass your shell's variables in. Add `-e API_USGS_PAT` when
Sandbox gets streamflow from USGS, so it uses your
[API key](observations.md#api-key), and `-e TMPDIR=/tmp` with
`simulation.outputs.local_routing_output: true`.

For a shell with the environment loaded:

```bash
docker run --rm -it -v "$PWD:/work" ghcr.io/ajkhattak/nextgen-sandbox
```

On Linux, files written to `/work` belong to root, Docker's default user.

## Apptainer (HPC)

HPC systems run containers with Apptainer (or SingularityCE) instead of
Docker. Make an image file once, in a folder with a few GB free:

```bash
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox
```

Apptainer itself needs these programs, which some compute nodes don't have;
ask your HPC administrators if one is missing:

- **To make the image file**: `mksquashfs` (squashfs-tools), and more memory
  than a small job has. A job with 4 GB was not enough: `mksquashfs` ends with
  `signal: killed`. Use a node with more memory.
- **To run it**: `squashfuse` on every node that runs the image, the login
  node included, unless Apptainer is installed with setuid. Without it,
  Apptainer says `squashfuse not found, will not be able to mount SIF`.

The first command on a node takes longer, since Apptainer reads the image file
then: about 40 seconds in our tests, and more when several jobs start at once.
The next ones start in a few seconds. Keep the image file on fast storage.

For subsetting, pull the full image instead
(`docker://ghcr.io/ajkhattak/nextgen-sandbox:full`).

Apptainer runs the image as you, read-only, and mounts your home folder and
the current folder at their own paths (many sites also mount scratch and
project folders; add others with `--bind /path`). So configurations use your
usual paths, and outputs go to your folders:

```bash
apptainer run --cleanenv --env SANDBOX_DATA_DIR=/path/to/sandbox_data \
  nextgen-sandbox.sif --conf --run -i my_project.yaml
```

- `--cleanenv` keeps your shell's settings, such as a loaded Sandbox
  environment or modules, out of the container.
- `SANDBOX_DATA_DIR` is your data folder: the image's `/data` is read-only.
- `apptainer run`, not `apptainer exec`: `run` loads the Sandbox environment
  first, as `docker run` does.

`--cleanenv` also keeps out two variables that some runs need. Pass them in
yourself:

**`TMPDIR`**, for `simulation.outputs.local_routing_output: true`. Without it,
calibration and validation stop with `Local routing output requires a writable
TMPDIR`. Pass the job's temporary folder, and mount it. As a Slurm job on one
node:

```bash
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --ntasks=4
#SBATCH --time=04:00:00

module load apptainer          # the name on your system
export TMPDIR="${TMPDIR:-/tmp}"   # some systems give each job its own folder

apptainer run --cleanenv \
  --env SANDBOX_DATA_DIR=/path/to/sandbox_data \
  --env TMPDIR="$TMPDIR" --bind "$TMPDIR" \
  nextgen-sandbox.sif --conf --run -i my_project.yaml
```

Set `--ntasks` to at least the number of processes in your configuration
(`simulation.partitioning`, times `pool` with PSO).

**`API_USGS_PAT`**, your USGS [API key](observations.md#api-key), when Sandbox
gets streamflow from USGS: calibration without local observation files,
`sandbox download usgs_streamflow`, and `sandbox --subset`. Without it, USGS
allows only a few requests per hour. Before `apptainer run`:

```bash
export APPTAINERENV_API_USGS_PAT="$API_USGS_PAT"
```

Apptainer sets every `APPTAINERENV_NAME` as `NAME` in the container, also with
`--cleanenv` (SingularityCE: `SINGULARITYENV_NAME`). Use this for keys instead of
`--env`, which shows the key to other users of the computer in the process list.
Compute nodes often have no internet access: download the streamflow
beforehand instead (see
[Download Local USGS Streamflow](observations.md#download-local-usgs-streamflow)),
and the run needs no key.

The [first run](tutorial_offline.md), with its output kept in the current
folder:

```bash
apptainer run --cleanenv nextgen-sandbox.sif bash -c \
  "cp -r /opt/sandbox/examples/tutorial/1_offline . &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml"
```

To run Sandbox Launcher campaigns in the image, see
[Run in a Container](launcher.md#run-in-a-container).
