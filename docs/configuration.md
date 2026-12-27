# Configure Your Project

Create a project folder and edit just **`configs/my_project.yaml`**.
The starter defines a short CFE calibration and a validation that tests
the calibrated parameters on a later period.

You don't need to download or prepare any data now. In **Run Your Project**,
you'll check the configuration, download any missing inputs and run the model.

## Before You Start

- Choose **any writable location** for your project. In the commands below,
  change `PROJECT_DIR="$HOME/my_project"` to your preferred full path.
  On HPC, choose project or scratch storage visible from the compute nodes.
  The guides call this folder `my_project/` wherever you put it.
- If you already have `configs/my_project.yaml` in your project folder,
  skip the copy commands and go to [Edit Your Project](#edit-your-project).
- Start with **one USGS gage** in the contiguous United States (CONUS) with
  hourly streamflow available for the years you want to study. You can keep
  the tutorial gage, `01308000`, to try the new validation step first.

**Coming from the online tutorial?** In the same native or HPC container
terminal, run `cd "$SANDBOX_DIR"` to return from `2_online/` to your
repository. With Docker, type `exit` if you're still inside the container.

| Installation | Start here |
| --- | --- |
| Option 1: Native | [HPC or local computer](#option-1-configure-with-native-sandbox) |
| Option 2: Container | [HPC: Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) or [Local: Docker](#docker-on-a-local-machine) |

## Option 1: Configure with Native Sandbox

From the `NextGenSandbox` repository folder, copy the starter and its editor schema:

```bash
source ./sandbox_activate.sh
PROJECT_DIR="$HOME/my_project"
mkdir -p "$PROJECT_DIR/configs"
cp -i configs/sandbox_config.yaml "$PROJECT_DIR/configs/my_project.yaml"
cp -i configs/sandbox_config.schema.json "$PROJECT_DIR/configs/"
cd "$PROJECT_DIR"
```

Stay in `my_project/`. Skip Option 2 and go to [Edit Your Project](#edit-your-project).

## Option 2: Configure with a Container

### Apptainer or SingularityCE on HPC

Return to the `NextGenSandbox` repository folder **on the host** and run:

```bash
source ./sandbox_activate.sh
PROJECT_DIR="$HOME/my_project"
mkdir -p "$PROJECT_DIR/configs"
cp -i configs/sandbox_config.yaml "$PROJECT_DIR/configs/my_project.yaml"
cp -i configs/sandbox_config.schema.json "$PROJECT_DIR/configs/"
cd "$PROJECT_DIR"
```

Stay in `my_project/` on the host. Skip Docker and go to
[Edit Your Project](#edit-your-project).

### Docker on a Local Machine

With Docker running, use a terminal **on the host**. This command copies
the starter and schema from the installed image, then closes the container.

```bash
PROJECT_DIR="$HOME/my_project"
mkdir -p "$PROJECT_DIR/configs"
docker run --rm --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PROJECT_DIR:/work" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash -c \
  'cp -n /opt/sandbox/configs/sandbox_config.yaml /work/configs/my_project.yaml &&
   cp -n /opt/sandbox/configs/sandbox_config.schema.json /work/configs/'
cd "$PROJECT_DIR"
```

## Edit Your Project

Open **`configs/my_project.yaml`** in your project folder with a text editor.
Leave **`configs/sandbox_config.schema.json`** unchanged. It helps your editor
check the YAML. Edit existing sections rather than adding duplicates.
Use spaces, not tabs, and keep the indentation shown.

### 1. Set the folders and gage

In `general`, **keep the recommended folder settings** and change only
`gages.ids` to your gage. Keep the quotes to preserve leading zeros.
If an older template shows directory placeholders, replace them with the
two paths shown here.

```yaml
general:
  input_dir: "../input"
  output_dir: "../output"
  resource_layout: gage
  domain: conus
  gages:
    option: ids
    ids: ["01308000"]
```

Paths are relative to the **YAML file** in `configs/`. During the run,
Sandbox creates `my_project/input/` and `my_project/output/`. Change
`input_dir` or `output_dir` only if you want to store that data elsewhere.
For a container, the location must also be accessible inside the image.

Sandbox uses the standard CONUS hydrofabric. To use another one, see
[Hydrofabric sources](configuration_reference.md#hydrofabric-sources).
For a CSV of gages or existing GeoPackages, see [Gage list](configuration_reference.md#gage-list).

### 2. Check the periods

Find the **`time` block under `simulation`** near the end of the YAML.
Keep these settings if your gage has observations for the scored years.
Each `start` marks the beginning of **spinup**, when the model initializes
its water stores. Only the following `evaluation` year is scored.

```yaml
simulation:
  tasks: [calibration, validation]
  gages: all
  label: pet_cfe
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
```

| Task | Spinup | Scored period |
| --- | --- | --- |
| Calibration: fit the parameters | Oct 2016 to Sep 2017 | Oct 2017 to Sep 2018 |
| Validation: test those parameters | Oct 2018 to Sep 2019 | Oct 2019 to Sep 2020 |

If you change `simulation.time.calibration` or `simulation.time.validations`,
keep the scored periods separate. Then find **`forcings.time`** near the
top of the file. Its dates must cover **both runs, including spinup**.
The starter's atmospheric forcing window is:

```yaml
forcings:
  # Keep the other forcing settings.
  time:
    start: "2016-10-01"
    end: "2020-09-30 23:00:00"
```

### 3. Choose how to get observed streamflow

**Option 1: Automatically download observed streamflow during the simulation**

Keep `observations: {}` unchanged. Sandbox retrieves observed streamflow
from USGS during calibration and validation. The computer or HPC compute
node running the simulation must have internet access.

**Option 2: Use locally stored observed streamflow**

Choose this option if the compute node has no internet access. We also
recommend it for experiments with many gages. Replace `observations: {}`
with the following block. Keep the literal `<gage_id>` in the path.

```yaml
observations:
  streamflow:
    layout: point
    path: "../observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

This tells Sandbox where to read the local files. They don't need to
exist yet. You'll download any missing files in **Run Your Project**.

### 4. Check the model and CPU settings

Leave `formulations` and `calibration` unchanged for your first experiment.
The starter uses PET, CFE and t-route, with DDS adjusting CFE parameters
over 10 iterations using KGE. This short run checks the workflow; it isn't
a full calibration.

For a single process like the tutorial, replace **only** the
`partitioning` block under `simulation` with the following. Keep the other
`simulation` settings, including `tasks: [calibration, validation]`.

```yaml
  partitioning:
    mode: serial
```

For a parallel run instead, keep the starter's `mode: parallel` and set
`max_procs` no higher than the number of CPU cores available to your job.
See [Formulations](formulations.md) for model choices and the
[Configuration Reference](configuration_reference.md) for other settings.

## Next: Run Your Project

Save **`configs/my_project.yaml`**. That's all for configuration.
Continue to [Run Your Project](workflow.md) to check the file, prepare
the inputs and run calibration and validation.
