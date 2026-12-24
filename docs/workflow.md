# Run a NextGenSandbox Project

This page runs the project you set up in
[Configure Your Project](configuration.md): the commands in order, for a set
of gages. What each setting means is on that page; this page links to it
instead of repeating it.

## Before Starting

If you just checked `configs/my_project.yaml` in [Configure Your Project](configuration.md),
keep that terminal open and go to [Step 2: Prepare the Inputs](#step-2-prepare-the-inputs).

Finish [installation](install.md) and [Configure Your Project](configuration.md)
first. With a **container installation**, use the commands under
[Run in a Container](#run-in-a-container), rather than checking for host model
builds. With a **native installation**, load the Sandbox environment (with the
settings file used for this installation, if not the default):

```bash
source ./sandbox_activate.sh
```

Confirm that the installation is ready:

```bash
./bootstrap.sh --check
```

The `sandbox` command, ngen executable, required model libraries, t-route, and
the resource preparation environments should be available before continuing.
For the starter project, run `cd ../my_project` from the repository folder,
then go to [Step 1](#step-1-check-the-configuration).

## Run in a Container

The installation guides only set up the software. This section explains the
project mounts and environment variables needed to use it. For a campaign,
use [Sandbox Launcher](launcher.md) with `sandbox-launcher --container`.

For a single project, use the full image for `--subset`. Choose the method
that matches your installation.

### Apptainer

For Apptainer or SingularityCE, start in the repository folder on the host.
Put `--container` after `sandbox` for every step. The YAML file is the same
as for a native run.

```bash
source ./sandbox_activate.sh
cd ../my_project
sandbox --container validate -i configs/my_project.yaml
```

Without the flag, `sandbox` requests a native run. The shortcut mounts the
current folder, the configuration's folder and `SANDBOX_DATA_DIR` at their host paths.
For other folders your site does not mount, set `APPTAINER_BINDPATH`
(or `SINGULARITY_BINDPATH` for SingularityCE) to the extra paths separated
by commas.

After preparing the inputs in [Step 2](#step-2-prepare-the-inputs), you can
submit a Slurm script like this from `my_project/` instead of running
interactively. Replace the activation path with your own.

```bash
#!/bin/bash
#SBATCH --nodes=1
#SBATCH --ntasks=4
#SBATCH --time=04:00:00

set -e
source /path/to/NextGenSandbox/sandbox_activate.sh
export TMPDIR="${TMPDIR:-/tmp}"
sandbox --container --conf --run -i configs/my_project.yaml
```

Set the account, partition, memory, and time as your site requires.
`--ntasks` must cover the model's partitions, times the PSO pool for a
calibration. This example uses one node; it does not submit a campaign.

### Docker

If you closed the Docker shell, reopen it from the host folder containing
`my_project/` and `sandbox_data/`. Set your [USGS key](tutorial_online.md#docker-on-a-local-machine)
in that terminal if you need it. Don't copy the starter files again.

```bash
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD/my_project:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

The project is `/work`, the data cache is `/data`, and outputs belong to your
user. Configuration paths must be relative to the YAML file, or use those
container paths, rather than unmounted host paths. Run other Python tools,
such as plotting scripts, inside the same image as well.

### Environment Variables

The HPC shortcut forwards these variables when set. For Docker, pass them
explicitly:

| Variable | Needed for | `sandbox --container` | Docker |
| --- | --- | --- | --- |
| `API_USGS_PAT` | USGS requests; see [API key](observations.md#api-key). | Export the key on the host. | Add `-e API_USGS_PAT`. |
| `TMPDIR` | `simulation.outputs.local_routing_output: true` | Use an absolute path to a writable job-local folder. | Add `-e TMPDIR=/tmp`. |

Do not put the literal API key in command arguments or Slurm scripts. Download local
observations before submission if compute nodes have no internet access.

## Workflow Overview

Every command reads the same configuration, `configs/my_project.yaml` here.
Step 2 prepares each gage's inputs once; skip the parts your configuration
already points to. Generating the model files and running them are separate,
so you can inspect the files before a run.

| Step | Command | When to run it |
|---|---|---|
| 1. Check the configuration | `sandbox validate` | Always. |
| 2. Prepare the hydrofabric | `sandbox --subset` | Unless the configuration lists geopackages you already have. |
| 2. Prepare forcing | `sandbox --forc` | Unless the configuration points to forcing you already have, with `rechunk: false`. |
| 2. Prepare streamflow | `sandbox download usgs_streamflow` | When `observations.streamflow` is set: calibration without internet access, or more than a few gages. |
| 3. Generate model files | `sandbox --conf` | Always. |
| 4. Inspect the run | `sandbox --dryrun` | Recommended before a real run. |
| 5. Run | `sandbox --run` | Always. |

## Step 1: Check the Configuration

Use the command below for native or Docker runs. For Apptainer or
SingularityCE, use the [host command above](#apptainer).

```bash
sandbox validate -i configs/my_project.yaml
```

Fix any errors it lists; see [Check Your Configuration](configuration.md#check-your-configuration).

## Step 2: Prepare the Inputs

Run these steps where you have internet access and permission to download data.
Use the same project folder and command style for Steps 2 through 5:

| Installation | Where to run | Command |
| --- | --- | --- |
| Native | In `my_project/` | Use the commands as shown. |
| Apptainer or SingularityCE | On the host in `my_project/` | Add `--container` after `sandbox`, e.g. `sandbox --container --subset -i configs/my_project.yaml`. |
| Docker | Inside the container in `/work` | Use the commands as shown. |

For multiple gages, see
[Parallel Hydrofabric or Forcing Preparation](#parallel-hydrofabric-or-forcing-preparation).

### Prepare the hydrofabric

```bash
sandbox --subset -i configs/my_project.yaml
```

It cuts each gage's basin out of the NextGenSandbox hydrofabric that
[Download Data](download.md) put in `$SANDBOX_DATA_DIR/hydrofabric` (or
downloads it there the first time), and writes one `gage_<gage_id>.gpkg` per
gage under `input_dir` (see [directory_layout.md](directory_layout.md)). It
ends with:

```text
NextGenSandbox subset step completed successfully.
```

Optionally, check each basin against the drainage area USGS reports; see
[Check Subset Basins](basin_area_check.md). To subset from another
hydrofabric, or to use geopackages you already have, see
[`subsetting`](configuration_reference.md#subsetting).

### Prepare forcing

```bash
sandbox --forc -i configs/my_project.yaml
```

It downloads AORC forcing for the forcing period, averages it over each
divide, and writes one NetCDF file per gage under `input_dir`. A long period
takes a while; Sandbox prints a line as it starts each gage. It ends with:

```text
NextGenSandbox forcing step completed successfully.
```

To use forcing you already have, see [`forcings`](configuration_reference.md#forcings).

### Prepare streamflow

Run this when your configuration sets `observations.streamflow` (see
[Choose how to get observed streamflow](configuration.md#3-choose-how-to-get-observed-streamflow)).
Otherwise calibration downloads each gage's streamflow itself, and you can skip
it.

For more than a few gages, set your USGS API key first; see
[API key](observations.md#api-key). Then download the streamflow your
configuration needs:

```bash
sandbox download usgs_streamflow -i configs/my_project.yaml
```

It takes the gages, the simulation periods (spinup included), and the folder
of `observations.streamflow.path` from the configuration, shows them, and asks
before it downloads. `--jobs 3` downloads three gages at a time, the most USGS's
request limits allow.

For the starter project, continue to [Step 3](#step-3-generate-model-configuration)
after the download. To download a different period or use another folder,
you can instead run this optional script with native Sandbox or inside a
container shell. Run it from the project folder after subsetting:

```bash
python "$SANDBOX_DIR/utils/python/download_usgs_streamflow.py" \
  --gpkg-pattern "input/*/hydrofabric/*.gpkg" \
  --start "2016-10-01 00:00:00" \
  --end "2020-09-30 23:00:00" \
  --output-dir observations/streamflow
```

Instead of `--gpkg-pattern`, list the IDs with `--gages 01308000 01491000`,
or read them from the same CSV file as `general.gages.file` with
`--gages-file gages.csv --id-column gage_id`.

Both write one `gage_<gage_id>_hourly_streamflow.csv` per gage, and a coverage
report, `hourly_streamflow_qc.csv`, that marks gages with too many missing
hours. If USGS stops the download at its request limit, rerun the same
command with `--skip-existing` to download only the gages still missing. See
[Download Local USGS Streamflow](observations.md#download-local-usgs-streamflow)
for the other options.

## Step 3: Generate Model Configuration

```bash
sandbox --conf -i configs/my_project.yaml
```

Expected result:

```text
NextGenSandbox configuration step completed successfully.
```

Generated files are written under each selected gage's output directory and
grouped by task. Calibration uses `configs/calibration`, restart uses
`configs/restart`, and control uses `configs/control`. Each named validation
uses `configs/validation` when only one validation is configured. Multiple
validations use `configs/validation/<validation_name>`. Neither layout
overwrites calibration configuration.

For calibration, the ngen-cal configuration is
`configs/calibration/ngen-cal_calib_config.yaml`; for a validation,
`ngen-cal_valid_config.yaml` in its folder. Every generated configuration set
also includes `configuration_manifest.yml`. It records the task type,
simulation window, formulation, hydrofabric, and forcing file used during
generation.

These files are generated from your configuration for inspection and
reproducibility; change your configuration, not them. Inspect them before
execution, especially after changing a model basefile, model instance,
objective function, or simulation period.

Configuration generation does not remove existing directories by default.
Files generated at the same deterministic paths may be updated, while existing
run outputs and ngen-cal worker directories are preserved. To first remove the
active task's generated configuration directory, run:

```bash
sandbox --conf --replace-existing -i configs/my_project.yaml
```

## Step 4: Inspect the Run Command

Dry run initializes the run context and prints the ngen or ngen-cal command
without executing it:

```bash
sandbox --dryrun -i configs/my_project.yaml
```

`--dryrun` is a standalone mode. Do not combine it with `--run`, `--conf`,
`--subset`, or `--forc`.

Use the output to verify:

- selected gage and geopackage
- forcing path
- generated realization
- partition file and process count
- ngen or ngen-cal executable
- working and output directories

Before printing or executing the command, Sandbox compares the current project
settings with the configuration manifest. If the task, time window,
formulation, hydrofabric, or forcing file changed after `sandbox --conf`, it
stops and asks for configuration regeneration. For NetCDF forcing, Sandbox
also reads the file's actual time coordinate and stops when it does not cover
the requested simulation window.

## Step 5: Run the Simulation

```bash
sandbox --run -i configs/my_project.yaml
```

Expected result:

```text
NextGenSandbox run step completed successfully.
```

For calibration and validation tasks, `run_index.yml` maps the configured
period names to their timestamped ngen-cal worker directories. Optional
`simulation_metadata.yml` records the gage, formulation, task, input path,
output path, and source configuration files.

For the starter project with gage `01308000` and `simulation.label: pet_cfe`,
look for `output/pet_cfe/01308000_pet_cfe/run_index.yml`. Check that both
calibration and validation completed. Docker users can now type `exit`;
the results stay under `my_project/output/` on the host.

Validation uses the latest completed calibration or restart recorded in
`run_index.yml`. When no run index exists, Sandbox accepts a calibration state
only if exactly one state file and matching `best_params.txt` pair is present;
it stops on ambiguous directories rather than selecting an arbitrary state.

To start a fresh run while preserving every generated profile under `configs/`,
use:

```bash
sandbox --run --replace-existing -i configs/my_project.yaml
```

This removes prior run outputs, ngen-cal worker directories, parameter-state
files, and run indexes for each selected gage. Because `validation` and
`restart` depend on existing calibration state, run replacement is not allowed
for those task types.

When a completely fresh gage output directory is needed, regenerate
configuration with:

```bash
sandbox --conf --reset-output -i configs/my_project.yaml
```

`--reset-output` deletes the complete gage-specific output directory before
recreating it. It never deletes the project-level `general.output_dir`, and it
can only be used with `--conf`. It is not allowed for `validation` or `restart`,
which require existing calibration state.

See [directory_layout.md](./directory_layout.md) for the generated directory
structure and [calibration.md](./calibration.md) for calibration output
retention.

## Run One Gage

Use `--gage` to run one member of the configured project gage set without
editing the YAML file:

```bash
sandbox --conf --gage 01308000 -i configs/my_project.yaml
sandbox --run  --gage 01308000 -i configs/my_project.yaml
```

This is useful for diagnosing one failed gage before rerunning a larger
experiment. The supplied ID must belong to `general.gages`.

## Parallel Hydrofabric or Forcing Preparation

Subsetting and forcing preparation run one independent serial command per
gage. Add `--jobs N` to run N gages at a time:

```bash
sandbox --forc -i configs/my_project.yaml --jobs 4
sandbox --subset -i configs/my_project.yaml --jobs 4
```

`--jobs` runs one step at a time, `--subset` or `--forc`, for every gage the
step selects from the project gage set. It cannot be combined with `--gage`.

Both steps need internet access: forcing preparation always downloads data,
and subsetting does when `subsetting.hydrofabric.compute_divide_attributes` is
`true`. On an HPC system, compute nodes usually have no internet access, so
run these steps on an interactive or login node, not in an `sbatch` job.
Sandbox checks that the data sources can be reached before the step starts,
and stops with one message if they cannot (see
[diagnostics.md](./diagnostics.md#this-computer-cannot-reach-the-data)). In an
interactive Slurm allocation, `--jobs` must not exceed `SLURM_CPUS_PER_TASK`
unless `--allow-oversubscribe` is given:

```bash
salloc --cpus-per-task=4 --time=02:00:00     # add --account and --partition if your site requires them
sandbox --forc -i configs/my_project.yaml --jobs "$SLURM_CPUS_PER_TASK"
```

`--jobs` may be lower than the available CPUs to reduce memory, filesystem
I/O, or remote-data pressure. When more gages are selected than concurrent
jobs, the remaining gages wait and run in later batches.

Each gage writes its own log under `logs/<step>_<time>/` in the current folder
(choose another folder with `--log-dir`), along with these summary files:

- `selected_gages.txt`
- `success_gages.txt`
- `failed_gages.txt`

Successful subset and forcing results are also recorded in
`<general.input_dir>/sandbox_status.json`. Resume an interrupted run with the
same command plus `--resume`:

```bash
sandbox --forc -i configs/my_project.yaml --jobs 4 --resume
```

Resume skips only gages recorded as successful for the selected step. Failed,
pending, and previously unrecorded gages run again. Running without `--resume`
processes every selected gage and refreshes its status. Do not use `--resume`
after changing the subset or forcing settings; run without it to rebuild the
selected resources.

## When a Step Fails

For a native installation, run the read-only installation check first:

```bash
./bootstrap.sh --check
```

For a container, first repeat its setup guide's help-command check on the
same node, and retain the image version and the run's error output.

Then see [diagnostics.md](./diagnostics.md) for environment, subsetting,
forcing, model-build, dry-run, and tutorial issues. Failed subsetting work
also records a gage-specific error file under the configured resource root.

## Next: Scale with Sandbox Launcher

Once a project runs, Sandbox Launcher runs many gages and formulations from
one configuration, locally or as Slurm jobs, resumes long calibrations, and
can calibrate each gage on selected years, such as high-runoff and low-runoff
years. Its configuration is this one plus a `launcher` block; see
[Formulations and Launcher Configuration](configuration_reference.md#formulations-and-launcher-configuration).

Continue to the [Sandbox Launcher guide](launcher.md).
