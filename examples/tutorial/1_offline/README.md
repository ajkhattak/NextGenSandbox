# Tutorial stage 1: a first run, offline

Gage 01308000, water year 2017 (scored from January, after a 3-month spinup),
PET + CFE + t-route, with the data in `data/`: no downloads and no internet. From the repository folder, with the
environment loaded:

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

The run writes `output/` here (ignored by git). Guide:
[docs/tutorial_offline.md](../../../docs/tutorial_offline.md).
