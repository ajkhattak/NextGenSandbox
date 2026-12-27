# NextGenSandbox tutorial

NextGenSandbox's tutorial, in three stages. The first two use gage 01308000
(Champlin Creek, New York, three divides) and are scored on January to September
2017, after spinup; the third runs five other gages with Sandbox Launcher.

| Folder | What it shows | Needs | Time |
|---|---|---|---|
| `1_offline/` | configuration, an ngen and t-route run, the outputs, the hydrograph against the observations | [native or container installation](https://ajkhattak.github.io/NextGenSandbox/install/); the data ships in `1_offline/data/` | under a minute |
| `2_online/` | subsetting, forcing, a CFE calibration, and LSTM and dHBV runs, plotted together | [Download Data](https://ajkhattak.github.io/NextGenSandbox/download/) and internet access | a few minutes, after the downloads |
| `3_launcher/` | a Sandbox Launcher campaign for the gages in `gages.csv`: subsetting, forcing, streamflow, then calibration and validation | the hydrofabric, internet access for the inputs, and Slurm or a workstation | depends on the connection and the queue |

Follow [First Run (Offline)](https://ajkhattak.github.io/NextGenSandbox/tutorial_offline/),
[Full Workflow (Online)](https://ajkhattak.github.io/NextGenSandbox/tutorial_online/), then the
[five-gage launcher example](https://ajkhattak.github.io/NextGenSandbox/tutorial_launcher/).
On HPC with Apptainer or SingularityCE, use the `sandbox --container`
commands on the host for every step, including plotting.

For maintainers: `make_offline_data.py` writes `1_offline/data/` from the files
stage 2 makes in `2_online/input/` (`sandbox --subset` and `sandbox --forc`),
and the streamflow from `utils/python/download_usgs_streamflow.py`.
