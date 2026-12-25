# NextGenSandbox

NextGenSandbox is a workflow tool for setting up, running, calibrating, and
evaluating [NextGen/ngen](https://github.com/NOAA-OWP/ngen) hydrologic modeling
experiments. It brings hydrofabric subsetting, forcing preparation, model
configuration, calibration, validation, and large-scale job launching into one
repeatable workflow.

## Getting Started

New to NextGen? Start with **[NextGen in 5 Minutes](nextgen_primer.md)**.
Then follow Steps 1 to 6 in order. Choose one installation and use its
commands throughout:

| Installation | Where to run Sandbox commands |
| --- | --- |
| Native (HPC or local) | In your activated terminal, use `sandbox` and `sandbox-launcher`. |
| HPC container (Apptainer or SingularityCE) | Stay on the host. Use `sandbox --container` and `sandbox-launcher --container`. |
| Local container (Docker) | Start Docker commands on the host. Inside the image, use the **Native or Docker** commands without `--container`. |

1. **[Install NextGenSandbox](install.md)**

    Build the software natively or use a prebuilt container image (preview).

2. **[First run, offline](tutorial_offline.md)**

    Run a small basin for one year using bundled inputs and compare simulated
    streamflow with observations.

3. **[Download data](download.md)**

    Download the CONUS hydrofabric and the LSTM and dHBV files once
    (about 2.6 GB). Reuse the same data folder across projects.

4. **[Full workflow, online](tutorial_online.md)**

    Prepare the same basin from online sources, calibrate CFE, and compare
    its streamflow with LSTM, dHBV, and USGS observations.

5. **[Configure a project](configuration.md)**

    Set up the configuration file for your project: its folders, gages,
    models, and time periods.

6. **[Run a project](workflow.md)**

    Prepare basin and atmospheric forcing inputs, preview the run, then
    calibrate and validate your model.

7. **[Scale with Sandbox Launcher](launcher.md)** *(optional)*

    Extend your project to two gages and run locally or submit jobs through Slurm.

8. **[Launcher example, 5 gages](tutorial_launcher.md)** *(optional)*

    Run a ready-made campaign from a CSV of gages. You can start this
    example after Step 3 without creating your own project.

## Reference Guides

Use the navigation menu or search to find focused guidance about directory
layouts, forcing data, formulations, model configuration, calibration,
observations, diagnostics, and testing.

## Source Repository

The source code, Markdown documentation, examples, and issue tracker are
available in the
[NextGenSandbox GitHub repository](https://github.com/ajkhattak/NextGenSandbox).
