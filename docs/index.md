# NextGenSandbox

NextGenSandbox is a workflow tool for setting up, running, calibrating, and
evaluating [NextGen/ngen](https://github.com/NOAA-OWP/ngen) hydrologic modeling
experiments. It brings hydrofabric subsetting, forcing preparation, model
configuration, calibration, validation, and large-scale job launching into one
repeatable workflow.

## Getting Started

First-time users should follow these guides in order. New to NextGen? Start
with **[NextGen in 5 minutes](nextgen_primer.md)**: the terms you will meet,
and how Sandbox turns a gage into a NextGen run.

1. **[Install NextGenSandbox](install.md)**

    Build the environments, ngen, models, and t-route with one command,
    `./bootstrap.sh --all`, or use the container image (preview), which has
    them built.

2. **[First run, offline](tutorial_offline.md)**

    Run a small basin for one year with data that ships in the repository,
    plot its streamflow against the observations, and find your way around
    the outputs. Under a minute, with no downloads.

3. **[Download data](download.md)**

    Download the CONUS hydrofabric and the LSTM and dHBV files, about 2.6 GB,
    once for every project with one command, `sandbox download all`.

4. **[Full workflow, online](tutorial_online.md)**

    The same basin with every input prepared from online sources: subset it,
    download its forcing and streamflow, calibrate CFE, and compare it with
    LSTM and dHBV.

5. **[Configure a project](configuration.md)**

    Set up the configuration file for your project: its folders, gages,
    models, and time periods.

6. **[Run a project](workflow.md)**

    Prepare hydrofabric and forcing resources, generate model files, inspect
    the command with dry run, and execute the simulation or calibration.

7. **[Scale with Sandbox Launcher](launcher.md)** *(optional)*

    Apply working configuration templates across many gages and formulations,
    run locally, or submit jobs through Slurm.

8. **[Launcher example, 5 gages](tutorial_launcher.md)** *(optional)*

    Read five gages from a CSV file, prepare their inputs, and calibrate and
    validate them with Sandbox Launcher, with or without the container.

## Reference Guides

Use the navigation menu or search to find focused guidance about directory
layouts, forcing data, formulations, model configuration, calibration,
observations, diagnostics, and testing.

## Source Repository

The source code, Markdown documentation, examples, and issue tracker are
available in the
[NextGenSandbox GitHub repository](https://github.com/ajkhattak/NextGenSandbox).
