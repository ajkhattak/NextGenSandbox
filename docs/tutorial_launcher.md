# Launcher Example (5 Gages)

A small campaign to learn [Sandbox Launcher](launcher.md) with: it calibrates and
validates CFE for five gages. The files are in `examples/tutorial/3_launcher/`:

| File | What it is |
|---|---|
| `gages.csv` | the five gages |
| `launcher_config.yaml` | the launcher file |

## Run It

1. [Download the hydrofabric](download.md), if you have not:
   `sandbox download hydrofabric`.
2. Set your free USGS [API key](observations.md#api-key). Without one, USGS may
   stop the streamflow download.
3. If your site needs a Slurm account or partition, remove the `#` before
   `account` and `partition` in `launcher_config.yaml`, and set them.
4. For a container, use `sandbox --container` and `sandbox-launcher --container`
   instead of `sandbox` and `sandbox-launcher`. No YAML changes are needed.
5. Follow the steps in [Sandbox Launcher](launcher.md), with:

    ```bash
    CONFIG=examples/tutorial/3_launcher/launcher_config.yaml
    ```

It is finished when all five gages show `COMPLETED`, and `DONE` under
`Validation`. If a gage fails, see [When Work Stops](launcher.md#when-work-stops).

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
examples/tutorial/3_launcher/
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

Git ignores `input/`, `observations/`, and `output/`; delete them to start
again.

## Use It for Your Gages

Copy the folder, put your gages in `gages.csv`, and change the periods, the
formulation, and `calibration.optimizer.iterations`. If your ID column has
another name, set `general.gages.file.column`.
