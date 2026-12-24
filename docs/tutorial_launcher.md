# Launcher Example (5 Gages)

Use this ready-made campaign to try [Sandbox Launcher](launcher.md) without
editing your single-project file. It calibrates and validates CFE for five
gages. The example includes `gages.csv` and `launcher_config.yaml`.

## Before You Start

Use the hydrofabric from [Download Data](download.md) and set your
[USGS key](observations.md#api-key) for the streamflow download. Choose
one route. In this example, `CONFIG` points to the supplied file, **not**
the two-gage campaign in `my_project/`.

## Option 1: Native Sandbox

From the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd examples/tutorial/3_launcher
CONFIG=launcher_config.yaml
```

Skip Option 2 and go to [Run It](#run-it).

## Option 2: Container

### Apptainer or SingularityCE on HPC

On the host, start in the `NextGenSandbox` repository folder:

```bash
source ./sandbox_activate.sh
cd examples/tutorial/3_launcher
CONFIG=launcher_config.yaml
```

Use the **HPC container** commands in the launcher guide. Skip Docker
and go to [Run It](#run-it).

### Docker on a Local Machine

On the host, start in the folder containing `sandbox_data/`.
[Set your USGS key](tutorial_online.md#docker-on-a-local-machine) in this
terminal, then open the full image:

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

Inside Docker, copy the example on the first visit and enter it:

```bash
if [ ! -d 3_launcher ]; then
  cp -r /opt/sandbox/examples/tutorial/3_launcher .
fi
cd 3_launcher
CONFIG=launcher_config.yaml
```

Stay inside Docker. Use the **Native or Docker** commands and run locally.
Your example stays in `3_launcher/` next to `sandbox_data/` on the host.

## Run It

- **Slurm:** in `launcher_config.yaml`, uncomment and set `account` and
  `partition` if your site requires them. Review the resource limits.
- **Local:** use `--backend local` for the preview and run. The file also
  contains Slurm settings; you can omit the entire `launcher.slurm` block
  on a local-only machine. Two workers can each use up to four processes.
  Reduce `launcher.local.max_workers` and `simulation.partitioning.max_procs`
  if needed.

Go directly to [Step 2: Prepare the Inputs](launcher.md#step-2-prepare-the-inputs)
and follow Steps 2 to 5 with the `CONFIG` you set above. Expect **five**
gages, not two. The campaign is finished when all five show `COMPLETED`
and `DONE` under Validation. If a gage fails, see [When Work Stops](launcher.md#when-work-stops).

## What It Runs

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

## What It Made

```text
3_launcher/
├── input/<gage_id>/                 the basins and forcing
├── observations/streamflow/         the streamflow, one CSV per gage
└── output/
    ├── launcher/, logs/             the Slurm script, the coordinator's state, job logs
    └── pet_cfe/<gage_id>/
        ├── <time>_worker/           one folder for calibration, one for validation
        │   ├── metrics.parquet      KGE, NSE, and other scores
        │   └── output_sim_obs/      simulated and observed streamflow, side by side
        └── run_index.yml            which folder is which
```

To keep these results while trying a different campaign, use a new output
folder. Only Slurm runs create scheduler logs and coordinator files.

## Use It for Your Gages

Copy the folder, put your gages in `gages.csv`, and change the periods, the
formulation, and `calibration.optimizer.iterations`. If your ID column has
another name, set `general.gages.file.column`.
