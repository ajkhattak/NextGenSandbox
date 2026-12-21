# Full Workflow (Online)

Run the whole Sandbox workflow for the basin of the [first run](tutorial_offline.md):
prepare every input yourself, calibrate CFE, and run two trained models, LSTM
and dHBV. It checks every step a project of your own uses, for one gage and a
short calibration.

The basin and period are the first run's: gage 01308000, Champlin Creek on Long
Island, New York, scored on January to September 2017. This time nothing
ships with the repository:

- `sandbox --subset` cuts the basin out of the CONUS hydrofabric;
- `sandbox --forc` downloads its hourly AORC forcing from AWS;
- calibration downloads the gage's streamflow from USGS.

## Before You Start

Finish the [first run](tutorial_offline.md) and [download the data](download.md),
then load the environment in this terminal and check that the data is there:

```bash
source ./sandbox_activate.sh
sandbox download --list
```

All three datasets should say `downloaded`. Run the commands on this page from
the repository folder, on a computer with internet access (on HPC, a login
node, or a compute node that can reach AWS and USGS).

## Run It

CFE, calibrated:

```bash
sandbox --subset -i examples/tutorial/2_online/sandbox_config.yaml
sandbox --forc   -i examples/tutorial/2_online/sandbox_config.yaml
sandbox --conf   -i examples/tutorial/2_online/sandbox_config.yaml
sandbox --run    -i examples/tutorial/2_online/sandbox_config.yaml
```

LSTM and dHBV, on the inputs that the commands above prepared:

```bash
sandbox --conf --run -i examples/tutorial/2_online/sandbox_config_lstm.yaml
sandbox --conf --run -i examples/tutorial/2_online/sandbox_config_dhbv.yaml
```

Then plot all three against the observations:

```bash
python examples/tutorial/plot_hydrograph.py \
    examples/tutorial/2_online/sandbox_config.yaml \
    examples/tutorial/2_online/sandbox_config_lstm.yaml \
    examples/tutorial/2_online/sandbox_config_dhbv.yaml
```

Each configuration runs one formulation, so there are three. Their `general`
and `forcings` sections are the same: they share the basin and forcing in
`examples/tutorial/2_online/input/`. To run many gages and formulations from
one file, use [Sandbox Launcher](launcher.md).

## What You Should See

| Step | Time | What it does |
|---|---|---|
| `--subset` | minutes | writes `input/01308000/data/gage_01308000.gpkg` |
| `--forc` | minutes, depending on the connection | downloads 2016 and 2017 for the three divides, and writes the forcing in `input/01308000/forcing/` |
| `--conf --run` (CFE) | about 20 seconds | downloads the streamflow, then runs ngen three times: once with the starting parameters, then 2 calibration iterations |
| LSTM, dHBV | 10 to 20 seconds each | one run each |

The plot script prints a score for each run, and saves a plot of the three
against the observations.

### Check Your Installation

Compare the scores your runs printed with these:

| Run | KGE | NSE |
|---|---|---|
| CFE calibrated (best of 2 iterations) | −0.26 | −2.94 |
| LSTM | −5.69 | −90.89 |
| dHBV | −1.32 | −9.08 |

Scores close to these mean subsetting, forcing, calibration, LSTM,
and dHBV all work on your installation. They can differ slightly, because the
forcing and streamflow are downloaded fresh and USGS revises recent records.
A score far from the table, or a missing run, points to the step to check; see
[If It Fails](#if-it-fails).

The scores are not a judgment of the models: two calibration iterations and a
single basin are only a check. dHBV needs a year of forcing before it returns
any flow, so its configuration starts in January 2016 with a 12-month spinup;
all three are scored on January to September 2017.

## What the Run Made

```text
examples/tutorial/2_online/
├── sandbox_config.yaml, sandbox_config_lstm.yaml, sandbox_config_dhbv.yaml
├── input/01308000/                 shared by the three
│   ├── data/gage_01308000.gpkg     the subset basin
│   └── forcing/2016_to_2018/       the forcing, raw and corrected
└── output/
    ├── pet_cfe/01308000/
    │   ├── configs/calibration/    ngen-cal_calib_config.yaml and the model files
    │   ├── <time>_worker/          the calibration's working folder
    │   │   ├── objective_log.txt   the objective of each iteration (lower is better)
    │   │   ├── best_params.txt     the best iteration and its parameters
    │   │   ├── metrics.parquet     KGE, NSE, and other scores of each iteration
    │   │   ├── output_best/        the best run's nexus and t-route output
    │   │   └── output_sim_obs/     simulated and observed streamflow, side by side
    │   ├── run_index.yml           what ran, when, and where its outputs are
    │   └── hydrograph_01308000.png the plot
    ├── lstm/01308000/              a control run, as in the first run
    └── dhbv/01308000/
```

[Calibration](calibration.md) explains the worker folder and its files, and
[Directory Layout](directory_layout.md) every folder a run can make. Git
ignores `input/` and `output/`; delete them to start again.

## Try a Change

- Set `calibration.optimizer.iterations` to `20` in `sandbox_config.yaml`, and
  run `sandbox --conf` and `sandbox --run` again (subsetting and forcing are
  done). It takes a few minutes; see how `objective_log.txt` changes.
- Change `calibration.objective.function` to `nse`; see
  [Observations and Objectives](observations.md).

## If It Fails

- **`--subset` starts a 2.4 GB download**: the hydrofabric is not
  downloaded yet. Let it finish, or stop it and run
  [Download Data](download.md) first.
- **`--forc` cannot reach AWS, or calibration cannot reach USGS**: the
  computer has no internet access, or a proxy blocks it. See
  [Diagnostics](diagnostics.md).
- **LSTM or dHBV fails at `--run`**: see
  [Running LSTM](model_configuration.md#running-lstm) and
  [Running dHBV](model_configuration.md#running-dhbv).

## Next: Configure Your Project

Continue to [Configure Your Project](configuration.md) to write the
configuration for your own basins. These three configurations are complete
examples to start from: copy one, and change the gages, the period, and the
formulation.
