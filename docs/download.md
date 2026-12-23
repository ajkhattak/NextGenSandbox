# Download Data

The full workflow reads three large datasets that are not part of the
repository. Download them once; every project on this installation reuses
them.

## Before You Start

Finish the [first run](tutorial_offline.md). With a native installation, or
an HPC installation with the host Python environment, load the environment
and see what is already downloaded:

```bash
source ./sandbox_activate.sh
sandbox download --list
```

With an image-only installation, do not source a host environment. Use
[Container Downloads](#container-downloads) below instead.

## Download Everything

```bash
sandbox download all
```

### Container Downloads

Use the image you obtained during setup, with a persistent, writable cache.
No project configuration is needed for these shared datasets.

**Apptainer**, from the repository folder:

```bash
source ./sandbox_activate.sh
mkdir -p "$SANDBOX_DATA_DIR"
apptainer run --cleanenv \
  --env SANDBOX_DATA_DIR="$SANDBOX_DATA_DIR" --bind "$SANDBOX_DATA_DIR" \
  "$PWD/nextgen-sandbox.sif" sandbox download all
```

**Docker**, from a folder where you want to keep the shared datasets:

```bash
mkdir -p sandbox_data
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full sandbox download all
```

Replace `download all` with `download --list` to inspect the cache, or with
`download hydrofabric` to get just that dataset. Keep using this same host
cache folder in later [container runs](workflow.md#run-in-a-container).

On an HPC system, run it on a login node: compute nodes usually have no
internet access. Each download needs free space for itself and, for the
hydrofabric, its unpacked copy at the same time (about 8.2 GB); set
`SANDBOX_DATA_DIR` in `sandbox_settings.sh` to project or scratch storage first
if your home folder is small.

## What You Should See

The hydrofabric takes most of the time: about 5 to 30 minutes, depending on
your connection, with progress every 10%. The command ends with what is
downloaded and the next step:

```text
Data folder: /path/to/NextGenSandbox/data   ($SANDBOX_DATA_DIR)
  hydrofabric  2.4 GB download, 5.8 GB on disk    downloaded
  dhbv         165 MB download                    downloaded
  lstm         37 MB download                     downloaded

Next: the full workflow, online; see docs/tutorial_online.md
```

Running it again downloads nothing that is already there.

## What Each Dataset Is

| Name | What it is | Download | On disk | Needed by |
|---|---|---|---|---|
| `hydrofabric` | The NextGenSandbox CONUS hydrofabric: Lynker Spatial's hydrofabric v2.2 with the model attributes Sandbox needs ([Zenodo](https://zenodo.org/records/25265509)) | 2.4 GB | 5.8 GB | `sandbox --subset`, to cut each gage's basin out of it |
| `dhbv` | The dHBV 2.1 trained model from MHPI, and the attributes of every hydrofabric v2.2 divide that dHBV reads | 165 MB | 165 MB | formulations with dHBV |
| `lstm` | The attributes of every hydrofabric v2.2 divide that the LSTM reads ([Zenodo](https://zenodo.org/records/25313803)) | 37 MB | 37 MB | formulations with LSTM |

They go to `$SANDBOX_DATA_DIR`, which is the `data` folder of the repository
unless `sandbox_settings.sh` sets another: `hydrofabric/`, `dhbv2/`, and
`lstm/`. To download one alone, name it, for example
`sandbox download hydrofabric`.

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

## Download the Hydrofabric Yourself

To download the hydrofabric without Sandbox, for example with a site download
tool, use either command:

```bash
curl -L -o conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

```bash
wget -O conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip "https://zenodo.org/records/25265509/files/conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip?download=1"
```

Then unzip it into `$SANDBOX_DATA_DIR/hydrofabric`, where Sandbox looks for it:

```bash
unzip -j conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg -d "$SANDBOX_DATA_DIR/hydrofabric"
```

Or unzip it anywhere else and set `subsetting.hydrofabric.gpkg_path` to the
file (see [Hydrofabric sources](configuration_reference.md#hydrofabric-sources)).

## If It Fails

- **`Cannot reach ...`**: the computer has no internet access, or a proxy
  blocks the site. On HPC, run the command on a login node.
- **Not enough free space**: the command stops before downloading and says how
  much it needs. Free space, or set `SANDBOX_DATA_DIR` to a larger folder and
  source `sandbox_activate.sh` again.
- **An interrupted download**: run the command again. A partial download is
  never mistaken for a complete one; see
  [The Hydrofabric Download Fails](diagnostics.md#the-hydrofabric-download-fails).

## Next: Full Workflow (Online)

Continue to [Full Workflow (Online)](tutorial_online.md): the same basin as the
first run, with every input prepared from these datasets and online sources,
and a calibration.
