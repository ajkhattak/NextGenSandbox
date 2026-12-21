# Container (Preview)

The NextGenSandbox image has ngen, the models, t-route, and the Sandbox and
forcing environments already built, so it needs none of the
[build prerequisites](prerequisites.md). It is built by `./bootstrap.sh --all`,
the same build as [Install](install.md), on Ubuntu 24.04. There are two images:

| Image | Built with | For |
| --- | --- | --- |
| `nextgen-sandbox` | `./bootstrap.sh --all --skip subset` | runs from geopackages you already have, forcing, calibration |
| `nextgen-sandbox:full` | `./bootstrap.sh --all` | the same, and subsetting (`sandbox --subset`), with the R subsetting environment |

!!! note "Not published yet"
    The images are not on a registry yet: build them yourself as below. Ready-made
    images, Apptainer on HPC systems, and running Sandbox Launcher jobs in the
    container come later.

## What Is in the Images

- ngen, the models, and t-route, built with GCC and OpenMPI.
- The Sandbox and forcing environments. PyTorch, for LSTM and dHBV, is the
  CPU-only build.
- The repository, in `/opt/sandbox`, with the tutorial in
  `/opt/sandbox/examples/tutorial`.
- In `nextgen-sandbox:full` only: the R subsetting environment, with
  WhiteboxTools. In `nextgen-sandbox`, `sandbox --subset` does not work: use
  geopackages you already have (`general.gages.option: gpkg`; see
  [Gage list](configuration.md#gage-list)).
- `linux/amd64` only.

## Build the Image

You need Docker and the repository with its submodules
(`git clone --recurse-submodules`). From the repository folder:

```bash
docker build -f docker/Dockerfile -t nextgen-sandbox .
```

The full image, with subsetting:

```bash
docker build -f docker/Dockerfile --build-arg SANDBOX_SKIP= -t nextgen-sandbox:full .
```

`SANDBOX_SKIP` is what `--skip` leaves out of `./bootstrap.sh --all`:
`subset` by default, nothing when empty.

The build downloads and compiles ngen, the models, and t-route, and installs
the environments, so it takes a while. The `nextgen-sandbox` image takes about
8 GB of disk, and the full image about 11 GB.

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
docker run --rm -v "$PWD:/work" nextgen-sandbox bash -c \
  "cp -r /opt/sandbox/examples/tutorial/1_offline . &&
   sandbox --conf --run -i 1_offline/sandbox_config.yaml &&
   python /opt/sandbox/examples/tutorial/plot_hydrograph.py 1_offline/sandbox_config.yaml"
```

It prints the same scores as in [First Run](tutorial_offline.md), and writes
the run and the plot to `1_offline/output`.

Your own project, with the downloaded data:

```bash
docker run --rm -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  nextgen-sandbox --conf --run -i my_project.yaml
```

With the full image, the whole workflow, starting with subsetting. The first
`sandbox --subset` downloads the hydrofabric (2.4 GB) into `/data`, so mount a
folder that keeps it:

```bash
docker run --rm -v /path/to/my_project:/work -v /path/to/sandbox_data:/data \
  nextgen-sandbox:full --subset --forc --conf --run -i my_project.yaml
```

Use paths inside the container in the configuration: relative paths, which
are taken from the configuration file's folder, or paths under `/work` and
`/data`.

For a shell with the environment loaded:

```bash
docker run --rm -it -v "$PWD:/work" nextgen-sandbox
```

On Linux, files written to `/work` belong to root, Docker's default user.
