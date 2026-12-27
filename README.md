# NextGenSandbox

NextGenSandbox is a workflow tool for setting up, running, calibrating, and
evaluating [NextGen/ngen](https://github.com/NOAA-OWP/ngen) hydrologic modeling
experiments. It brings hydrofabric subsetting, forcing preparation, model
configuration, calibration, validation, and large-scale job launching into one
repeatable workflow.

## Documentation

Read the complete
[NextGenSandbox documentation](https://ajkhattak.github.io/NextGenSandbox/).

## Getting Started

First-time users should follow these guides in order. New to NextGen? Start
with **[NextGen in 5 minutes](https://ajkhattak.github.io/NextGenSandbox/nextgen_primer/)**: the terms you will
meet, and how Sandbox turns a gage into a NextGen run.

1. **[Install NextGenSandbox](https://ajkhattak.github.io/NextGenSandbox/install/)**

   Build the environments, ngen, models, and t-route with one command,
   `./bootstrap.sh --all`, or use the container image (preview), which has
   them built.

2. **[First run, offline](https://ajkhattak.github.io/NextGenSandbox/tutorial_offline/)**

   Run a small basin for one year with data that ships in the repository,
   plot its streamflow against the observations, and find your way around
   the outputs. Under a minute, with no downloads.

3. **[Download data](https://ajkhattak.github.io/NextGenSandbox/download/)**

   Download the CONUS hydrofabric and the LSTM and dHBV files, about 2.6 GB,
   once for every project with one command, `sandbox download all`.

4. **[Full workflow, online](https://ajkhattak.github.io/NextGenSandbox/tutorial_online/)**

   The same basin with every input prepared from online sources: subset it,
   download its forcing and streamflow, calibrate CFE, and compare it with
   LSTM and dHBV.

5. **[Configure a project](https://ajkhattak.github.io/NextGenSandbox/configuration/)**

   Set up the configuration file for your project: its folders, gages,
   models, and time periods.

6. **[Run a project](https://ajkhattak.github.io/NextGenSandbox/workflow/)**

   Prepare hydrofabric and forcing resources, generate model files, inspect
   the command with dry run, and execute the simulation or calibration.

7. **[Scale with Sandbox Launcher](https://ajkhattak.github.io/NextGenSandbox/launcher/)** *(optional)*

   Apply working configuration templates across many gages and formulations,
   run locally, or submit jobs through Slurm.

8. **[Launcher example, 5 gages](https://ajkhattak.github.io/NextGenSandbox/tutorial_launcher/)** *(optional)*

   Read five gages from a CSV file, prepare their inputs, and calibrate and
   validate them with Sandbox Launcher, with or without the container.

Each guide ends with the next step in this sequence. Complete the first run
before configuring a custom project, and validate one normal project before
scaling it with Launcher.

## Reference Guides

Use these guides when the main sequence directs you to a specific topic:

| Topic | Guide |
|---|---|
| Directory organization | [Directory layout](https://ajkhattak.github.io/NextGenSandbox/directory_layout/) |
| Forcing files and rechunking | [Forcing data](https://ajkhattak.github.io/NextGenSandbox/forcing/) |
| Supported model combinations | [Formulations](https://ajkhattak.github.io/NextGenSandbox/formulations/) |
| Every configuration setting | [Configuration reference](https://ajkhattak.github.io/NextGenSandbox/configuration_reference/) |
| Model instances and basefiles | [Model configuration](https://ajkhattak.github.io/NextGenSandbox/model_configuration/) |
| Calibration, DDS, and PSO | [Calibration](https://ajkhattak.github.io/NextGenSandbox/calibration/) |
| Local observations and objectives | [Observations](https://ajkhattak.github.io/NextGenSandbox/observations/) |
| Docker and Apptainer images (preview) | [Container](https://ajkhattak.github.io/NextGenSandbox/container/) |
| Common setup and workflow errors | [Diagnostics](https://ajkhattak.github.io/NextGenSandbox/diagnostics/) |
| Contributor test suites | [Testing](https://ajkhattak.github.io/NextGenSandbox/testing/) |

## Supported Formulations

After installation, list the currently registered formulation components with:

```bash
sandbox --formulations
```

See the [formulations guide](https://ajkhattak.github.io/NextGenSandbox/formulations/) for supported combinations,
model variants, and setup notes.
