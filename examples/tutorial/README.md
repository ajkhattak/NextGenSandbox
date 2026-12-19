# NextGenSandbox tutorial

A first run of NextGenSandbox, for gage 01308000 (Champlin Creek, New York,
three divides) and water year 2017.

| Folder | What it shows | Needs | Time |
|---|---|---|---|
| `1_offline/` | configuration, an ngen and t-route run, the outputs, the hydrograph against the observations | an installation (`./bootstrap.sh --all`); the data ships in `1_offline/data/` | under a minute |

From the repository folder, with the environment loaded
(`source ./sandbox_activate.sh`):

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

The guide, with what you should see and a walk through the outputs, is
[docs/tutorial_offline.md](../../docs/tutorial_offline.md).

For maintainers: `make_offline_data.py` writes `1_offline/data/` from the files
the full workflow makes for the same gage and period (`sandbox --subset`,
`sandbox --forc`, and `utils/python/download_usgs_streamflow.py`).
