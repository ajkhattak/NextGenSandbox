# Configure a Project

One file, `sandbox_config.yaml`, describes a project: the gages, the models, and
the periods to run. Every `sandbox` command reads it.

This page takes you through the file once, from top to bottom. To look up a
setting, use the [Configuration Reference](configuration_reference.md).

Finish the [installation](install.md) and the [first run](tutorial_offline.md)
before you start.

## 1. Copy the starter file

From the repository folder, with the environment loaded:

```bash
source ./sandbox_activate.sh
cp configs/sandbox_config.yaml configs/my_project.yaml
```

Steps 2 to 8 each edit one block of `configs/my_project.yaml`. Settings that
are not shown can stay as they are. Indent with spaces, not tabs.

## 2. `general`: folders and gages

```yaml
general:
  input_dir: "/path/to/my_project/input"
  output_dir: "/path/to/my_project/output"
  gages:
    option: ids
    ids: ["01308000"]
```

- Set the two folders. Sandbox creates them. On HPC, use project or scratch
  storage.
- List your USGS gage IDs, each in quotes.

To read the IDs from a CSV file, or use geopackages you already have, see
[Gage list](configuration_reference.md#gage-list).

## 3. `subsetting`: hydrofabric

No change needed. Each basin is cut out of the NextGenSandbox hydrofabric, which
is downloaded the first time (2.4 GB).

To use another hydrofabric, see
[Hydrofabric sources](configuration_reference.md#hydrofabric-sources).

## 4. `forcings`: forcing period

```yaml
forcings:
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

Cover every period you set in step 8, from the first `start` to the last end.

To use forcing files you already have, see
[Forcing sources](configuration_reference.md#forcing-sources).

## 5. `observations`: observed data

**One or a few gages, with internet access:** no change needed. Calibration
downloads the streamflow from USGS.

**On HPC, or for many gages:** use files instead, because compute nodes often have
no internet access. You download them later, in
[Prepare streamflow](workflow.md#prepare-streamflow):

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/my_project/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

Leave `<gage_id>` as it is: Sandbox fills it in.

## 6. `calibration`: optimizer and objective

No change needed to try the workflow: it runs 10 iterations of DDS and scores
them with KGE. For a real calibration, use more:

```yaml
calibration:
  optimizer:
    iterations: 400
```

For PSO and other objectives, see
[`calibration`](configuration_reference.md#calibration).

## 7. `formulations`: models

```yaml
formulations:
  pet_cfe:
    models: "PET, CFE, T-ROUTE"
```

To choose other models, run `sandbox --formulations`, or see
[Formulations](formulations.md). The name, here `pet_cfe`, becomes the name of the
results folder. Keep one formulation in the file.

LSTM and dHBV need extra files and are not calibrated. See
[Running LSTM](model_configuration.md#running-lstm) or
[Running dHBV](model_configuration.md#running-dhbv).

## 8. `simulation`: periods and processes

```yaml
simulation:
  tasks: [calibration, validation]
  time:
    calibration:
      start: "2016-10-01 00:00:00"
      spinup: "12 months"
      evaluation: "1 year"
    validations:
      - name: validation
        start: "2018-10-01 00:00:00"
        spinup: "12 months"
        evaluation: "1 year"
  partitioning:
    mode: parallel
    max_nexus_per_proc: 25
    max_procs: 3
```

- Each period starts at `start`, warms up for `spinup`, and is then scored for
  `evaluation`.
- Set `max_procs` to the CPU cores ngen may use.

To run the model once, without calibration, see
[Time periods](configuration_reference.md#time-periods).

## 9. Check the file

```bash
sandbox validate -i configs/my_project.yaml
```

It should say `no problems found`. Otherwise it lists each problem with its line
number. Fix the errors and run it again. Warnings and notes don't stop a run; a
note that `input_dir` does not exist yet is normal.

Next: [Run a Project](workflow.md).
