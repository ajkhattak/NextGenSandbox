# Sandbox Launcher

Sandbox Launcher runs one configuration for many gages: on your computer, or as
Slurm jobs on an HPC system. It continues calibrations that stopped, and shows
the progress of every gage.

The steps are the same with your own build of the models and with the container.

## Before You Start

Install one of these:

| To run the models | Follow |
| --- | --- |
| built on this computer | [Install](install.md) |
| in the container | [Container on HPC](container_hpc.md) |

If this is your first campaign, run the [five-gage example](tutorial_launcher.md)
with the steps below.

In every new terminal, go to the repository folder and load the environment:

```bash
source ./sandbox_activate.sh
```

## 1. Write the launcher file

**For the example**, the file is ready:

```bash
CONFIG=examples/tutorial/3_launcher/launcher_config.yaml
```

**For your own campaign**, copy the sample:

```bash
CONFIG=my_campaign.yaml
cp configs/launcher/launcher_config.yaml "$CONFIG"
```

It is a normal [Sandbox configuration](configuration.md) with two additions.
Each formulation says which gages it runs, and a `launcher` block says how to run
the campaign:

```yaml
formulations:
  pet_cfe:
    models: "PET, CFE, T-ROUTE"
    selection: all

launcher:
  campaign_name: my_campaign

  slurm:
    account: my_account     # if your site needs them
    partition: my_partition
    max_active_jobs: 10
    calibration:
      time: "12:00:00"
      memory: "8G"
    validation:
      time: "12:00:00"
      memory: "8G"
```

**Native or container?** Use the same file. The commands below show native
execution. For a container, add `--container` after the command name every
time, including input preparation and status checks:

| Step | Native | Container on HPC |
| --- | --- | --- |
| Check | `sandbox-launcher check --config "$CONFIG"` | `sandbox-launcher --container check --config "$CONFIG"` |
| Submit | `sandbox-launcher submit --config "$CONFIG"` | `sandbox-launcher --container submit --config "$CONFIG"` |
| Monitor | `sandbox-launcher status --config "$CONFIG"` | `sandbox-launcher --container status --config "$CONFIG"` |

Every setting is in the [Launcher Reference](launcher_reference.md).

## 2. Prepare the inputs

Use a computer with internet access: on HPC, a login node or an interactive node.
`--jobs` is the number of gages to work on at a time.

For the container, use the full image and replace `sandbox` with
`sandbox --container` in all three commands below.

Subset the basins:

```bash
sandbox --subset -i "$CONFIG" --jobs 4
```

Download the forcing:

```bash
sandbox --forc -i "$CONFIG" --jobs 4
```

Download the streamflow, and answer `y` when it asks:

```bash
sandbox download usgs_streamflow -i "$CONFIG" --jobs 3
```

If a step fails for some gages, run it again: `--subset` and `--forc` with
`--resume`, the streamflow with `--skip-existing`.

## 3. Check it

```bash
sandbox-launcher check --config "$CONFIG"
```

This changes nothing. It lists the gages and their input files, and should end
with `Launcher configuration and required resources look valid.`

## 4. Start it

On HPC, from a login node:

```bash
sandbox-launcher submit --config "$CONFIG"
```

On a workstation, in the terminal:

```bash
sandbox-launcher run --backend local --config "$CONFIG"
```

With `submit`, a small Slurm job, the coordinator, starts one job per gage and
continues until all are done. You can log out.

## 5. Follow it

```bash
sandbox-launcher status --detailed --config "$CONFIG"
```

It shows one line per gage; `--summary` shows only the totals. The campaign is
finished when all gages are `COMPLETED`.

Results are in `<output_dir>/<formulation>/<gage_id>/`, and the job logs in
`<output_dir>/logs/`.

## When Work Stops

`status --detailed` shows which gages stopped. Read the job's `.err` file in
`<output_dir>/logs/`, then find the status here:

| Status shows | What happened | What the launcher does | What to do |
| --- | --- | --- | --- |
| `TIMEOUT` | The worker reached its walltime. | Submits it again; the calibration continues from its checkpoint. Timeouts do not count toward `max_failed_attempts`. | Nothing. If it times out again without finishing more iterations, increase `slurm.calibration.time` (or `slurm.validation.time`) and [submit again](#run-it-again). |
| `FAILED`, after a node failure | Slurm lost the node (`NODE_FAIL` or `BOOT_FAIL`). | Submits it again and counts one failed attempt. | Nothing, unless the retry limit is reached (below). |
| `FAILED`, other | The model or workflow stopped with an error. | Submits it again and counts one failed attempt. | Read the worker's `.err` log and fix the cause before the retry limit is reached. |
| `OUT_OF_MEMORY` | The worker needed more memory than it requested. | Submits it again with the same memory and counts one failed attempt. | Increase `slurm.calibration.memory` or `mem_per_cpu` (or the validation ones) and [submit again](#run-it-again). |
| `BLOCKED` | Its checkpoint or a progress file is unusable or missing, or validation was requested before calibration finished. | Skips it and runs the rest; never restarts it from iteration 0. Rebuilds an unreadable `best_params.txt` by itself when it can. | Unless status says the file will be rebuilt: restore the file, or deliberately restart it from iteration 0 by moving its worker directory aside (see [Blocked Experiments](launcher_reference.md#blocked-experiments)). |
| Coordinator heartbeat `BLOCKED`, "Automatic retry limits reached" | An experiment failed `max_failed_attempts` times since its last successful job. | Stops submitting that experiment; the coordinator ends when nothing else is left. | Fix the cause from its logs, then `sandbox-launcher submit --reset`. |
| `Coordinator status: MISSING while campaign work remains` | The coordinator ended: it was cancelled, failed, or stopped as `BLOCKED`. | Nothing; no new workers are submitted. | Check its log, `<output_dir>/logs/<campaign>_launcher_<job_id>.out`, the `.err` file next to it, and its state file, `<output_dir>/launcher/<campaign>_coordinator_state.yaml`, then `sandbox-launcher submit`. |

### Run It Again

Use the same command as before. Finished gages are left alone, and calibrations
continue where they stopped:

```bash
sandbox-launcher submit --config "$CONFIG"
```

- **After changing the memory or time**, first cancel the coordinator, whose job
  ID `status` shows: `scancel <job_id>`. A running coordinator keeps its old
  settings.
- **When the retry limit was reached**, add `--reset`. It only clears the failure
  counts; no results are deleted.

### Stop a Campaign

Cancel the coordinator first, then the other jobs. Otherwise it starts new ones.
