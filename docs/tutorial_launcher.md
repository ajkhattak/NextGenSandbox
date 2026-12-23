# Launcher Example (5 Gages)

Run a small Sandbox Launcher campaign from start to finish: read five gages
from a CSV file, prepare their basins, forcing, and streamflow, then calibrate
and validate CFE for all of them. You can run it with the models built on your
computer, or in the [container image](container.md); the inputs are the same.

Everything is in `examples/tutorial/3_launcher/`:

| File | What it is |
|---|---|
| `gages.csv` | the five gages; the `STAID` column has their IDs |
| `launcher_config.yaml` | the campaign, run with the models built on this computer |
| `launcher_config_container.yaml` | the same campaign, run in the container image |

| Gage | Name | Area (km²) |
|---|---|---|
| 02082950 | Little Fishing Creek near White Oak, NC | 458 |
| 08023080 | Bayou Grand Cane near Stanley, LA | 188 |
| 08050840 | Range Creek near Collinsville, TX | 76 |
| 08070500 | Caney Creek near Splendora, TX | 272 |
| 08166200 | Guadalupe River at Kerrville, TX | 1,321 |

Each run is scored on one full water year (October to September), after three
months of spinup, which are not scored. Validation uses a different year:

| Run | Spinup | Scored |
|---|---|---|
| Calibration | July to September 2015 | October 2015 to September 2016 (water year 2016) |
| Validation | July to September 2016 | October 2016 to September 2017 (water year 2017) |

Five DDS iterations only show that a campaign works; a real calibration needs
hundreds.

## Before You Start

- Finish the [full workflow](tutorial_online.md) for one gage, or at least
  [download the hydrofabric](download.md) (`sandbox download hydrofabric`).
- Set your free USGS [API key](observations.md#api-key). Without one, USGS may
  stop the streamflow download at its request limit.
- On HPC, if your site requires an account or partition, set
  `launcher.slurm.account` and `partition` in the launcher file.

Run the commands on this page from the repository folder, with the environment
loaded:

```bash
source ./sandbox_activate.sh
```

## Prepare the Inputs

These steps need internet access: on HPC, use a login node, or an interactive
node that can reach the internet. Do them once; both campaigns use the results.
`--jobs N` works on N gages at a time.

**1. Subset the basins** from the hydrofabric, all five at once:

```bash
sandbox --subset -i examples/tutorial/3_launcher/launcher_config.yaml --jobs 5
```

**2. Download the forcing**, July 2015 to September 2017:

```bash
sandbox --forc -i examples/tutorial/3_launcher/launcher_config.yaml --jobs 5
```

Use a smaller number if the computer has fewer CPUs or little memory; in an
interactive Slurm job, `--jobs` cannot be more than its `--cpus-per-task`. Each
gage's log is in `logs/`. If a gage fails, run the same command with
`--resume` to run only the unfinished ones; see
[Parallel Preparation](workflow.md#parallel-hydrofabric-or-forcing-preparation).

**3. Download the streamflow.** There are two ways.

*For this campaign*, take everything from the configuration: the gages in
`gages.csv`, the time from the start of calibration (spinup included) to the
end of validation, and the folder in `observations.streamflow.path`:

```bash
sandbox download usgs_streamflow -i examples/tutorial/3_launcher/launcher_config.yaml --jobs 3
```

It shows the gages, start and end times, and output folder, and asks before it
downloads. Check them, then answer `y`. USGS limits requests, so `--jobs` goes
up to 3 here.

*For a longer record*, or another folder, for example to use the files in
other projects too, give the times and the folder yourself:

```bash
python utils/python/download_usgs_streamflow.py \
  --gages-file examples/tutorial/3_launcher/gages.csv --id-column STAID \
  --start "2015-07-01 00:00:00" --end "2017-09-30 23:00:00" \
  --output-dir examples/tutorial/3_launcher/observations/streamflow --workers 3
```

These values are the campaign's own; change `--start` and `--end` for a longer
record. It must cover the simulation periods, and
`observations.streamflow.path` must point to the folder.

Streamflow is downloaded beforehand because compute nodes often have no
internet access. If USGS stops the download at its request limit, run the same
command again with `--skip-existing`. `hourly_streamflow_qc.csv`, in the same folder, marks
gages with too many missing hours.

If this computer has no R subsetting environment, for example because you use
the container only, run step 1 in the full image; see
[Apptainer](container.md#apptainer-hpc).

## Run the Campaign

Choose one, or run both and compare them: they write to different folders.

### With the Models on This Computer

This needs a complete installation (`./bootstrap.sh --all`). Check the
campaign first; this changes nothing:

```bash
sandbox-launcher check --config examples/tutorial/3_launcher/launcher_config.yaml
```

It should list the five gages with their hydrofabric and forcing files, and
end with `Launcher configuration and required resources look valid.`

On HPC, submit it from a login node:

```bash
sandbox-launcher submit --config examples/tutorial/3_launcher/launcher_config.yaml
```

On a workstation without Slurm, run it in the terminal, two gages at a time:

```bash
sandbox-launcher run --backend local --config examples/tutorial/3_launcher/launcher_config.yaml
```

### In the Container

This needs only the Sandbox environment (`./bootstrap.sh --sandbox`) and
Apptainer, on Linux; [Apptainer](container.md#apptainer-hpc) lists what it
needs on the compute nodes. On HPC, load only the Apptainer module in
`sandbox_settings.sh`, not the compiler, MPI, and NetCDF modules; if you also
run the campaign above, see
[Separate Settings for the Container](launcher.md#separate-settings-for-the-container).
Make the image file once, in the repository folder:

```bash
apptainer pull nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox
```

If you keep it somewhere else, change `launcher.container.image` in
`launcher_config_container.yaml`. Then check the campaign:

```bash
sandbox-launcher check --config examples/tutorial/3_launcher/launcher_config_container.yaml
```

`Container` should show the image file, and `Container tool` should say
`apptainer`. Submit it, or use `run --backend local` as above:

```bash
sandbox-launcher submit --config examples/tutorial/3_launcher/launcher_config_container.yaml
```

See [Run in a Container](launcher.md#run-in-a-container) for how it works.

## Follow It

```bash
sandbox-launcher status --detailed --config examples/tutorial/3_launcher/launcher_config.yaml
```

With `submit`, a small coordinator job starts one calibration job per gage,
then a validation job when each calibration finishes. `status` should show a
`Coordinator heartbeat` within a minute or two of the coordinator starting.
The campaign is done when all five gages say `COMPLETED`, with `DONE` under
`Validation`. For the container campaign, use its configuration file instead.

## What the Campaign Made

```text
examples/tutorial/3_launcher/
├── input/<gage_id>/                 the basins and forcing
├── observations/streamflow/         the streamflow, one CSV per gage
└── output/
    ├── host/                        launcher_config.yaml
    │   ├── launcher/, logs/         the Slurm script, the coordinator's state, job logs
    │   └── pet_cfe/<gage_id>/
    │       ├── <time>_worker/       one folder for calibration, one for validation
    │       │   ├── metrics.parquet  KGE, NSE, and other scores
    │       │   └── output_sim_obs/  simulated and observed streamflow, side by side
    │       └── run_index.yml        which folder is which
    └── container/                   launcher_config_container.yaml, laid out the same
```

Git ignores `input/`, `observations/`, and `output/`; delete them to start
again.

If you ran both campaigns, compare the objective values that `status` shows
for each gage. They should be close. Small differences are normal: the image
and your computer build the models with different compilers and libraries.

## If It Fails

- **`general.input_dir does not exist`, or a `MISSING` forcing or
  hydrofabric**: an input step has not finished for that gage. Run it again.
- **`Coordinator status: MISSING`, or a gage is `FAILED`**: read the job's
  `.out` and `.err` files in `output/host/logs/` (or `output/container/logs/`).
  See [the launcher guide](launcher.md) for each state.
- **`apptainer or singularity` not found**: load its module in
  `sandbox_settings.sh`, which every job reads. If it conflicts with other
  modules there, load only Apptainer.

## Use It for Your Gages

Copy the folder, put your gages in `gages.csv`, and change the periods, the
formulations, and `calibration.optimizer.iterations`. If your ID column has
another name, set `general.gages.file.column`. The
[Sandbox Launcher guide](launcher.md) explains every launcher setting.
