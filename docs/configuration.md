# Configure Your Project

In the [online tutorial](tutorial_online.md), you calibrated CFE and compared
it with two trained models. Now choose your own USGS gage, calibrate CFE,
and **validate** it by testing the calibrated parameters on a later period.

Start with the project template, not the tutorial files. It already includes
both periods and a short 10-iteration calibration. You'll edit one file,
`configs/my_project.yaml`, and check it before downloading any basin inputs.

## Before You Start

- Use a **new project folder** so your tutorial results stay intact. The
  commands below create `my_project/` next to the repository or, for Docker,
  next to `sandbox_data/`. If that name is taken, choose a different name
  throughout. If you've already created the project, skip the copy commands.
- Start with **one USGS gage** in the contiguous United States (CONUS) with
  hourly streamflow available for the years you want to study. You can keep
  the tutorial gage, `01308000`, to try the new validation step first.
- Reuse the data folder and [USGS key](observations.md#api-key) from the
  online tutorial. On HPC, choose writable project or scratch storage for
  your experiment.

**Coming from the online tutorial?** In the same native or HPC container
terminal, run `cd "$SANDBOX_DIR"` to return from `2_online/` to your
repository. With Docker, type `exit` if you're still inside the container
and stay in the host folder containing `sandbox_data/`.

Choose **one** option, then follow the same [editing steps](#edit-your-project)
for either installation.

| Project setup | Choose it if you completed |
| --- | --- |
| [Option 1: Configure with Native Sandbox](#option-1-configure-with-native-sandbox) | Native Installation on an HPC system or local computer. |
| [Option 2: Configure with a Container](#option-2-configure-with-a-container) | Container Installation (preview) with Apptainer, SingularityCE, or Docker. |

## Option 1: Configure with Native Sandbox

From the `NextGenSandbox` repository folder, activate your
[native installation](install.md#option-1-native-installation) and copy
the starter file and its editor schema:

```bash
source ./sandbox_activate.sh
mkdir -p ../my_project/configs
cp -i configs/sandbox_config.yaml ../my_project/configs/my_project.yaml
cp -i configs/sandbox_config.schema.json ../my_project/configs/
cd ../my_project
```

Stay in `my_project/`. Skip Option 2 and go to [Edit Your Project](#edit-your-project).

## Option 2: Configure with a Container

Use the **full** image from [Container Installation](install.md#option-2-container-installation).
You don't need a native build.

| Computer | Follow |
| --- | --- |
| **A. HPC system** | [Apptainer or SingularityCE](#apptainer-or-singularityce-on-hpc) |
| **B. Local Linux workstation or Mac** | [Docker](#docker-on-a-local-machine) |

### Apptainer or SingularityCE on HPC

Return to the `NextGenSandbox` repository folder **on the host** and run:

```bash
source ./sandbox_activate.sh
mkdir -p ../my_project/configs
cp -i configs/sandbox_config.yaml ../my_project/configs/my_project.yaml
cp -i configs/sandbox_config.schema.json ../my_project/configs/
cd ../my_project
```

Stay in `my_project/` on the host. Keep using `sandbox --container` as in
the online tutorial. It makes the current project folder
and your downloaded data available automatically. Skip Docker and go to
[Edit Your Project](#edit-your-project).

### Docker on a Local Machine

**On the host**, open a terminal in the folder containing `sandbox_data/`,
not inside it. Keep Docker running. If needed, [set your USGS key](tutorial_online.md#docker-on-a-local-machine)
in this terminal before starting the container.

```bash
mkdir -p my_project/configs
docker run --rm -it --platform linux/amd64 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e API_USGS_PAT \
  -v "$PWD/my_project:/work" -v "$PWD/sandbox_data:/data" \
  ghcr.io/ajkhattak/nextgen-sandbox:full bash
```

**Inside the container**, copy the starter and its editor schema from the image:

```bash
cp -i /opt/sandbox/configs/sandbox_config.yaml configs/my_project.yaml
cp -i /opt/sandbox/configs/sandbox_config.schema.json configs/
```

Keep this shell open in `/work`. That folder is `my_project/` on your
computer. Edit the file on your computer and run commands in this shell.

## Edit Your Project

Open **`configs/my_project.yaml`** inside the host's `my_project/` folder
in a text editor. Leave the `.json` file alone.
Edit the existing sections rather than adding a second
copy of them. Use spaces, not tabs, and keep the indentation shown.

### 1. Set the folders and gage

Replace the two directory placeholders and change the quoted ID to your
gage. Keep the quotes to preserve leading zeros.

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

Paths are relative to the **YAML file**, not your terminal. From `configs/`,
`../input` and `../output` put the inputs and results directly under
`my_project/`. Sandbox creates those folders as you run the workflow.
No host-specific paths are needed in the YAML.

Leave `subsetting` unchanged to use the [downloaded hydrofabric](download.md).
For a CSV of gages or existing GeoPackages, see [Gage list](configuration_reference.md#gage-list).

### 2. Check the periods

Keep the starter dates for the first run if your gage has observations for
these years. Each period starts with a year of **spinup** to initialize
model storage. Only the following year is scored.

| Task | Spinup | Scored period |
| --- | --- | --- |
| Calibration: fit the parameters | Oct 2016 to Sep 2017 | Oct 2017 to Sep 2018 |
| Validation: test those parameters | Oct 2018 to Sep 2019 | Oct 2019 to Sep 2020 |

To change the dates, edit `simulation.time.calibration` and the entry under
`simulation.time.validations`. Keep the scored periods separate. Then set
`forcings.time` to cover **both runs, including spinup**. For the starter,
that's `2016-10-01` through `2020-09-30 23:00:00`.

See [Time periods](configuration_reference.md#time-periods) for a single
run without calibration, or [Forcing sources](configuration_reference.md#forcing-sources)
to reuse local atmospheric forcing files.

### 3. Choose how to get observed streamflow

**One gage with internet access during the run:** keep `observations: {}`.
Sandbox retrieves the observed streamflow from USGS as in the tutorial.

**No internet during the run, or many gages:** replace `observations: {}`
with this block. Keep the literal `<gage_id>` in the path.

```yaml
observations:
  streamflow:
    layout: point
    path: "../observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

On the next page, complete [Prepare streamflow](workflow.md#prepare-streamflow)
while you still have internet access, before running the model.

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

## Check Your Configuration

Save the YAML file. Run **one** of the following checks from the project
folder, not from `configs/`.

**Native** (in `my_project/`) **or Docker** (inside `/work`):

```bash
sandbox validate -i configs/my_project.yaml
```

**Apptainer or SingularityCE** (on the host in `my_project/`):

```bash
sandbox --container validate -i configs/my_project.yaml
```

Look for `no problems found` or **0 errors**. A note that `input_dir`
doesn't exist yet is expected before subsetting. Fix any errors at the
reported lines, save, and repeat the check.

`sandbox validate` checks the file. It **doesn't run the model** or perform
the validation experiment in `simulation.tasks`.

## Next: Run Your Project

Stay in the same terminal and continue to [Prepare the Inputs](workflow.md#step-2-prepare-the-inputs).
You've already completed the configuration check. Start with `--subset`,
then `--forc`. Use the same `configs/my_project.yaml` for every step.
