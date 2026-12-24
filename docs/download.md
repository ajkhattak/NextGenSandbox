# Download Data

After your [first offline run](tutorial_offline.md), download the three
datasets needed for the [online tutorial](tutorial_online.md): the CONUS
hydrofabric, dHBV model and attributes, and LSTM attributes. Download them
once and reuse them across projects. You don't need a project configuration
or a USGS API key for this step.

Choose **one** option that matches your [installation method](install.md).

| Download method | Choose it if you completed |
| --- | --- |
| [Option 1: Download Data with Native Sandbox](#option-1-download-data-with-native-sandbox) | Native Installation on an HPC system or local computer. |
| [Option 2: Download Data with a Container](#option-2-download-data-with-a-container) | Container Installation (preview) with Apptainer, SingularityCE, or Docker. |

## Before You Start

- **Internet:** On HPC, use a node where your site allows large downloads
  and you can reach Zenodo and AWS. Some compute nodes have no internet access.
- **Storage:** The downloads total about **2.6 GB**. Allow at least **8.2 GB
  of free space** while Sandbox unpacks the hydrofabric. The three datasets
  occupy about **6 GB** afterward.
- **Location:** For native and HPC container runs, Sandbox uses the repository's
  `data/` folder unless you set `SANDBOX_DATA_DIR` in `sandbox_settings.sh`.
  If needed, set it to a writable project folder **before** running the
  commands below. For Docker, the instructions create a `sandbox_data/`
  folder on your computer.

## Option 1: Download Data with Native Sandbox

Follow these instructions if you completed [Native Installation](install.md#option-1-native-installation).
From the `NextGenSandbox` repository folder, run:

```bash
source ./sandbox_activate.sh
sandbox download all
```

Skip Option 2 and go to [What You Should See](#what-you-should-see).

## Option 2: Download Data with a Container

Follow these instructions if you completed [Container Installation](install.md#option-2-container-installation).
Use the **full** image for the online tutorial. Choose the method that matches
your system:

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

From the `NextGenSandbox` repository folder, run these commands in your
host terminal. The `--container` flag selects the installed runtime and
makes your data folder available inside the image.

```bash
source ./sandbox_activate.sh
sandbox --container download all
```

Skip Docker and go to [What You Should See](#what-you-should-see).

### Docker on a Local Machine

Keep Docker running. Open a terminal in the folder that contains
`1_offline/` from your first run, **not inside** `1_offline/`. Run:

```bash
mkdir -p sandbox_data
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full sandbox download all
```

Docker shows `/data` inside the container. The files stay in `sandbox_data/`
next to `1_offline/` on your computer. Start the online tutorial from this
same parent folder so Docker can find them again.

## What You Should See

The hydrofabric takes the longest. Sandbox reports progress every 10%.
When the command finishes, check that **all three rows say `downloaded`**.
The data folder shown depends on your installation:

```text
Data folder: /path/to/NextGenSandbox/data   ($SANDBOX_DATA_DIR)
  hydrofabric  2.4 GB download, 5.8 GB on disk    downloaded
  dhbv         165 MB download                    downloaded
  lstm         39 MB download                     downloaded

Next: the full workflow, online; see docs/tutorial_online.md
```

If all three are downloaded, continue to **[Full Workflow (Online)](tutorial_online.md#before-you-start)**.
The next step is to set your USGS API key and prepare the inputs for the
same basin you ran offline.

If a dataset is missing or only partly downloaded, repeat the command for
your method. Sandbox skips files it already has. To check the folder and
status without downloading anything, replace `download all` with
`download --list` in that same command.

## What Each Dataset Is

| Name | What it is | Download | On disk | Needed by |
|---|---|---|---|---|
| `hydrofabric` | The NextGenSandbox CONUS hydrofabric: Lynker Spatial's hydrofabric v2.2 with the model attributes Sandbox needs ([Zenodo](https://zenodo.org/records/25584824)) | 2.4 GB | 5.8 GB | `sandbox --subset`, to cut each gage's basin out of it |
| `dhbv` | The dHBV 2.1 trained model from MHPI, and the attributes of every hydrofabric v2.2 divide that dHBV reads | 165 MB | 165 MB | formulations with dHBV |
| `lstm` | The attributes of every hydrofabric v2.2 divide that the LSTM reads ([Zenodo](https://zenodo.org/records/25584824)) | 39 MB | 39 MB | formulations with LSTM |

The data folder contains `hydrofabric/`, `dhbv2/`, and `lstm/`. For your own
project, you can replace `download all` in your chosen command with
`download hydrofabric`, `download dhbv`, or `download lstm`.

You do not need every dataset for every project. A project with its own
geopackages (`general.gages.gpkg.dir`), or its own hydrofabric file
(`subsetting.hydrofabric.gpkg_path`), does not use the NextGenSandbox
hydrofabric; a project without LSTM or dHBV does not use their files. Steps
that need a dataset also download it themselves the first time, so skipping
this page only moves the wait to that step, which on HPC may run where there
is no internet.

Not downloaded here: each gage's forcing and streamflow. They depend on the
gage and period, so `sandbox --forc` downloads the forcing (AORC, from AWS)
and calibration downloads the streamflow (USGS), for each project. To download
a project's streamflow ahead of time, use
`sandbox download usgs_streamflow -i <config>`; see
[Prepare streamflow](workflow.md#prepare-streamflow).

## Optional: Download the Hydrofabric Manually

Skip this section if Sandbox already downloaded the hydrofabric. If your
site requires a separate download tool, run **one** of these commands:

```bash
curl -L -o conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip "https://zenodo.org/records/25584824/files/conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip?download=1"
```

```bash
wget -O conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip "https://zenodo.org/records/25584824/files/conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip?download=1"
```

For native or HPC container users, first make sure you have sourced
`sandbox_activate.sh`. For Docker, run `export SANDBOX_DATA_DIR="$PWD/sandbox_data"`
in the host folder containing `sandbox_data/`. Then unpack the file:

```bash
mkdir -p "$SANDBOX_DATA_DIR/hydrofabric"
unzip -j conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg -d "$SANDBOX_DATA_DIR/hydrofabric"
```

Repeat your method's `download all` command to get the remaining datasets.

Or unzip it anywhere else and set `subsetting.hydrofabric.gpkg_path` to the
file (see [Hydrofabric sources](configuration_reference.md#hydrofabric-sources)).

## If It Fails

- **`Cannot reach ...`**: check your internet connection or proxy. On HPC,
  use a node where your site permits downloads.
- **Not enough free space**: the command stops before downloading and says how
  much it needs. For native or HPC runs, set `SANDBOX_DATA_DIR` in
  `sandbox_settings.sh` to a larger folder and source `sandbox_activate.sh`
  again. For Docker, free space on the disk containing `sandbox_data/`.
- **An interrupted download**: run the command again. A partial download is
  never mistaken for a complete one; see
  [The Hydrofabric Download Fails](diagnostics.md#the-hydrofabric-download-fails).

## Next: Full Workflow (Online)

Continue to [Full Workflow (Online)](tutorial_online.md): the same basin as the
first run, with every input prepared from these datasets and online sources,
and a calibration.
