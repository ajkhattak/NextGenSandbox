# Container (Preview)

The NextGenSandbox image has ngen, the models, t-route, and the Sandbox and
forcing environments already built, so it needs none of the
[build prerequisites](prerequisites.md). It is built by `./bootstrap.sh --all
--skip subset`, the same build as [Install](install.md), on Ubuntu 24.04.

!!! note "Not published yet"
    The image is not on a registry yet: build it yourself as below. Ready-made
    images, Apptainer on HPC systems, and running Sandbox Launcher jobs in the
    container come later.

## What Is in the Image

- ngen, the models, and t-route, built with GCC and OpenMPI.
- The Sandbox and forcing environments. PyTorch, for LSTM and dHBV, is the
  CPU-only build.
- The repository, in `/opt/sandbox`, with the tutorial in
  `/opt/sandbox/examples/tutorial`.
- No R subsetting environment: `sandbox --subset` does not work in this image.
  Use geopackages you already have (`general.gages.option: gpkg`; see
  [Gage list](configuration.md#gage-list)), or subset with a source install.
- `linux/amd64` only.

## Build the Image

You need Docker and the repository with its submodules
(`git clone --recurse-submodules`). From the repository folder:

```bash
docker build -f docker/Dockerfile -t nextgen-sandbox .
```

The build downloads and compiles ngen, the models, and t-route, and installs
the environments, so it takes a while. The finished image takes about 8 GB of
disk.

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

Use paths inside the container in the configuration: relative paths, which
are taken from the configuration file's folder, or paths under `/work` and
`/data`.

For a shell with the environment loaded:

```bash
docker run --rm -it -v "$PWD:/work" nextgen-sandbox
```

On Linux, files written to `/work` belong to root, Docker's default user.
