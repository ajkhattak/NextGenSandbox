# Container (Preview)

The NextGenSandbox image has ngen, the models, t-route, and the Sandbox and
forcing environments already built, so it needs none of the
[build prerequisites](prerequisites.md). It is built by `./bootstrap.sh --all`,
the same build as [Install](install.md), on Ubuntu 24.04.

- On a workstation, use Docker: [Run It](#run-it).
- On HPC, follow the [HPC Checklist](#hpc-checklist), from an empty account to a
  running campaign.

There are two images:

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

## Choose an Image

Every image is published under several tags. Use the image of the version of
the repository you work with:

| Tag | Image | Use it |
| --- | --- | --- |
| `latest` (the default), `full` | the newest from `main`; replaced with every change | to try NextGenSandbox, with an up-to-date `main` |
| `1.2.3`, `1.2.3-full` | a release; `1.2` and `1.2-full` follow its latest patch | with that release |
| `sha-<commit>`, `sha-<commit>-full` | the build of one commit of `main` (the full, 40-character commit); never replaced | for results you may need to reproduce |

For example, `ghcr.io/ajkhattak/nextgen-sandbox:sha-<commit>-full`. Commits that
change only the documentation or tests have no image, and neither do those from
before these tags were added.

With Docker, `docker run` downloads an image the first time. To download it
ahead:

```bash
docker pull ghcr.io/ajkhattak/nextgen-sandbox
```

The download is about 2.5 GB, and 3.4 GB for the full image. Unpacked, they
take about 8 GB and 11 GB of disk.

### Reproduce an Earlier Campaign

Each time a campaign starts in a container, Sandbox Launcher adds a line to
`<output_dir>/launcher/<campaign_name>_container_image.jsonl`: the image, its
commit (`image_commit`), version, and build time, the ID of the image file
(`image_file_id`), and the launcher's own commit (`launcher_commit`). To run it
again later, check out `launcher_commit`, and use the image
`sha-<image_commit>`.

It warns when a campaign continues with an image of another commit. While a
campaign runs, don't replace its image file: jobs that start later would use the
new one, and the record would not show it.

For an image you run without the launcher, see its commit with:

```bash
apptainer inspect --labels nextgen-sandbox.sif | grep revision
```

## Build the Images Yourself

You need Docker and the repository with its submodules
(`git clone --recurse-submodules`). From the repository folder:

```bash
docker build -f docker/Dockerfile \
  --label org.opencontainers.image.revision="$(git rev-parse HEAD)" \
  -t ghcr.io/ajkhattak/nextgen-sandbox .
```

The full image, with subsetting:

```bash
docker build -f docker/Dockerfile --build-arg SANDBOX_SKIP= \
  --label org.opencontainers.image.revision="$(git rev-parse HEAD)" \
  -t ghcr.io/ajkhattak/nextgen-sandbox:full .
```

`SANDBOX_SKIP` is what `--skip` leaves out of `./bootstrap.sh --all`:
`subset` by default, nothing when empty. The label records the commit you
build, as in the published images.

The build downloads and compiles ngen, the models, and t-route, and installs
the environments, so it takes a while. Giving the images their registry names
makes the commands below use them.

## Run It

The image loads the Sandbox environment for every command. Options given
without a command go to `sandbox`. Which folders and variables it sees is in
[Folders and Variables](#folders-and-variables).

These commands run the image as you, not as root, so the files it writes belong
to you. On Linux, keep `--user` and `-e HOME=/tmp`: without them, the outputs
belong to root. Docker Desktop on macOS doesn't need them, but they do no harm.

The [first run](tutorial_offline.md), with its output kept in the current
folder:

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" ghcr.io/ajkhattak/nextgen-sandbox bash -c \
  "cp -r /opt/sandbox/examples/tutorial/1_offline . &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml"
```

It prints the same scores as in [First Run](tutorial_offline.md), and writes
the run and the plot to `1_offline/output`.

Your own project, with the downloaded data. Make both folders first; Docker
creates a missing one as root, and you could not write to it:

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  ghcr.io/ajkhattak/nextgen-sandbox --conf --run -i my_project.yaml
```

With the full image, the whole workflow, starting with subsetting. The first
`sandbox --subset` downloads the hydrofabric (2.4 GB) into `/data`, so mount a
folder that keeps it:

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  ghcr.io/ajkhattak/nextgen-sandbox:full --subset --forc --conf --run -i my_project.yaml
```

For a shell with the environment loaded:

```bash
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/work" ghcr.io/ajkhattak/nextgen-sandbox
```

## Folders and Variables

A container sees only the folders mounted into it. Give paths as the container
sees them; relative paths in a configuration are taken from its own folder.

| | Docker | Apptainer | Sandbox Launcher (`launcher.container`) |
| --- | --- | --- | --- |
| Paths in your configuration | under `/work` and `/data` | your usual paths | your usual paths |
| Mounted by default | nothing | your home folder and the current folder; at many sites also scratch and project | the campaign's folders, [below](#what-sandbox-launcher-mounts) |
| Mount another folder | `-v /path:/path` | `--bind /path` | `launcher.container.bind` |
| Downloaded data | `-v /path/to/sandbox_data:/data` | `--env SANDBOX_DATA_DIR=/path/to/sandbox_data` | `SANDBOX_DATA_DIR` in `sandbox_settings.sh` |

Your shell's variables don't reach the container: Docker never passes them, and
with Apptainer `--cleanenv` keeps them out, so that a loaded Sandbox environment
or modules can't interfere. Two are needed by some runs:

| Variable | Needed for | Docker | Apptainer | Sandbox Launcher |
| --- | --- | --- | --- | --- |
| `API_USGS_PAT`, your USGS [API key](observations.md#api-key) | streamflow from USGS: calibration without local observation files, `sandbox download usgs_streamflow`, `sandbox --subset` | `-e API_USGS_PAT` | `export APPTAINERENV_API_USGS_PAT="$API_USGS_PAT"` before the command | passed when it is set, for example in `sandbox_settings.sh` |
| `TMPDIR`, a folder for temporary files | `simulation.outputs.local_routing_output: true` | `-e TMPDIR=/tmp` | `--env TMPDIR="$TMPDIR" --bind "$TMPDIR"` | the job's, passed and mounted |

- Without the API key, USGS allows only a few requests per hour. Don't use
  `--env` for it, or `slurm.environment` in a campaign: other users of the
  computer could see it in the process list, and it would be in the job script.
  Apptainer sets every `APPTAINERENV_NAME` as `NAME` in the container
  (SingularityCE: `SINGULARITYENV_NAME`).
- Compute nodes often have no internet access. Download the streamflow
  beforehand instead (see
  [Download Local USGS Streamflow](observations.md#download-local-usgs-streamflow)),
  and the run needs no key.
- Without `TMPDIR`, such a calibration or validation stops with `Local routing
  output requires a writable TMPDIR`.

### What Sandbox Launcher Mounts

These folders are mounted at their own paths, so a campaign's configuration
works unchanged with and without the container:

- the campaign's output folder, its input folder, and the launcher YAML's
  folder;
- `SANDBOX_DATA_DIR`, which the launcher creates if it does not exist yet;
- the folders of the files the configuration names, such as your forcing,
  observation, and geopackage folders, wherever they are;
- the folder of `initialization.best_path` in your PSO settings, when given as
  a full path.

List a folder under `launcher.container.bind` only if the runs read something
else from it: a model `basefile` or `calib_params_file` given by its full path,
or the folder that files lead to when they are symbolic links.

The values in `slurm.environment` are passed in too.

## HPC Checklist

From an empty account to a running Sandbox Launcher campaign, all in the
container: the five gages of the [launcher tutorial](tutorial_launcher.md). You
need Git, and Apptainer or SingularityCE. Use one terminal, on a login node,
or on an interactive node where a step says so.

**1. Get the repository**, on scratch or project storage, not in a small home
folder. The environment, data, and outputs go below it:

```bash
git clone --recurse-submodules https://github.com/ajkhattak/NextGenSandbox.git
cd NextGenSandbox
source ./sandbox_activate.sh
```

This creates `sandbox_settings.sh`, and reports that the environment is not
built yet.

**2. Load only the Apptainer module.** Edit `sandbox_settings.sh`, which your
terminal and every job read:

```bash
module purge
module load apptainer          # the name on your system
export SANDBOX_DATA_DIR="$SANDBOX_REPO/data"   # downloaded data
export API_USGS_PAT="..."      # your USGS API key; the file stays out of Git
```

Leave out the compiler, MPI, and NetCDF modules that ngen is built with: the
image has its own, and on some systems they conflict with Apptainer.

**3. Build the launcher's environment.** Sandbox Launcher runs outside the
container. This needs internet access, but no compilers:

```bash
source ./sandbox_activate.sh
./bootstrap.sh --sandbox
source ./sandbox_activate.sh
```

**4. Give Apptainer a writable cache with room.** Its default is your home
folder, and the image needs several times its size while it is made:

```bash
export APPTAINER_CACHEDIR="$PWD/build/apptainer"
export APPTAINER_TMPDIR="$PWD/build/apptainer"
mkdir -p "$APPTAINER_CACHEDIR" "$SANDBOX_DATA_DIR"
```

**5. Make the image file**, once, on a node with internet access and more than
4 GB of memory. The full image also does the subsetting:

```bash
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox:full
```

**6. Prepare the inputs**, with internet access. Subset the basins in the image,
then download the forcing and streamflow with the environment from step 3:

```bash
export APPTAINERENV_API_USGS_PAT="$API_USGS_PAT"
apptainer run --cleanenv --env SANDBOX_DATA_DIR="$SANDBOX_DATA_DIR" --bind "$SANDBOX_DATA_DIR" \
  nextgen-sandbox.sif --subset -i examples/tutorial/3_launcher/launcher_config_container.yaml --jobs 5
```

```bash
sandbox --forc -i examples/tutorial/3_launcher/launcher_config_container.yaml --jobs 5
```

```bash
sandbox download usgs_streamflow -i examples/tutorial/3_launcher/launcher_config_container.yaml --jobs 3
```

**7. Check the campaign.** If your site requires an account or partition, first
set `launcher.slurm.account` and `partition` in the file. The check starts the
image, and changes nothing:

```bash
sandbox-launcher check --config examples/tutorial/3_launcher/launcher_config_container.yaml
```

It should show the image's commit, and end with `Launcher configuration and
required resources look valid.`

**8. Submit it**, from a login node:

```bash
sandbox-launcher submit --config examples/tutorial/3_launcher/launcher_config_container.yaml
```

**9. Follow it** until all five gages say `COMPLETED`, with `DONE` under
`Validation`:

```bash
sandbox-launcher status --detailed --config examples/tutorial/3_launcher/launcher_config_container.yaml
```

In a new terminal, run `source ./sandbox_activate.sh` first. If a step fails,
see [If It Fails](tutorial_launcher.md#if-it-fails). For your own gages,
continue with [Use It for Your Gages](tutorial_launcher.md#use-it-for-your-gages).

## Apptainer (HPC)

HPC systems run containers with Apptainer (or SingularityCE) instead of
Docker. For a campaign, follow the [HPC Checklist](#hpc-checklist); this section
has the details, and runs without the launcher. Make an image file once, in a
folder with a few GB free:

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

Apptainer runs the image as you, read-only, so outputs belong to you:

```bash
apptainer run --cleanenv --env SANDBOX_DATA_DIR=/path/to/sandbox_data \
  nextgen-sandbox.sif --conf --run -i my_project.yaml
```

Use `apptainer run`, not `apptainer exec`: `run` loads the Sandbox environment
first, as `docker run` does. Which folders and variables the run sees is in
[Folders and Variables](#folders-and-variables). `SANDBOX_DATA_DIR` is needed
because the image's own `/data` is read-only.

As a Slurm job on one node, with the job's temporary folder:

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
