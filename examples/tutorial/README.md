# NextGenSandbox tutorial

NextGenSandbox's tutorial, in three stages. The first two use gage 01308000
(Champlin Creek, New York, three divides) and are scored on January to September
2017, after spinup; the third runs five other gages with Sandbox Launcher.

| Folder | What it shows | Needs | Time |
|---|---|---|---|
| `1_offline/` | configuration, an ngen and t-route run, the outputs, the hydrograph against the observations | an installation (`./bootstrap.sh --all`); the data ships in `1_offline/data/` | under a minute |
| `2_online/` | subsetting, forcing, a CFE calibration, and LSTM and dHBV runs, plotted together | `sandbox download all`, and internet access | a few minutes, after the downloads |
| `3_launcher/` | a Sandbox Launcher campaign for the gages in `gages.csv`: subsetting, forcing, streamflow, then calibration and validation, with or without the container | the hydrofabric (`sandbox download hydrofabric`), internet access for the inputs, and Slurm or a workstation | depends on the connection and the queue |

From the repository folder, with the environment loaded
(`source ./sandbox_activate.sh`):

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

The guides, with what you should see and a walk through the outputs, are
[docs/tutorial_offline.md](../../docs/tutorial_offline.md),
[docs/tutorial_online.md](../../docs/tutorial_online.md), and
[docs/tutorial_launcher.md](../../docs/tutorial_launcher.md), which have the
commands of stages 2 and 3.

For maintainers: `make_offline_data.py` writes `1_offline/data/` from the files
stage 2 makes in `2_online/input/` (`sandbox --subset` and `sandbox --forc`),
and the streamflow from `utils/python/download_usgs_streamflow.py`.
