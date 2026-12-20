# NextGenSandbox tutorial

NextGenSandbox's tutorial, in two stages, for gage 01308000 (Champlin Creek,
New York, three divides) and water year 2017.

| Folder | What it shows | Needs | Time |
|---|---|---|---|
| `1_offline/` | configuration, an ngen and t-route run, the outputs, the hydrograph against the observations | an installation (`./bootstrap.sh --all`); the data ships in `1_offline/data/` | under a minute |
| `2_online/` | subsetting, forcing, a CFE calibration, and LSTM and dHBV runs, plotted together | `sandbox download all`, and internet access | a few minutes, after the downloads |

From the repository folder, with the environment loaded
(`source ./sandbox_activate.sh`):

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

The guides, with what you should see and a walk through the outputs, are
[docs/tutorial_offline.md](../../docs/tutorial_offline.md) and
[docs/tutorial_online.md](../../docs/tutorial_online.md), which has stage 2's
commands.

For maintainers: `make_offline_data.py` writes `1_offline/data/` from the files
stage 2 makes in `2_online/input/` (`sandbox --subset` and `sandbox --forc`),
and the streamflow from `utils/python/download_usgs_streamflow.py`.
