# Tutorial stage 1: a first run, offline

Gage 01308000, water year 2017 (scored from January, after a 3-month spinup),
PET + CFE + t-route, with the data in `data/`: no downloads and no internet.
From the repository folder, run `source ./sandbox_activate.sh` and choose
one block. For Docker, follow the [Docker instructions](https://ajkhattak.github.io/NextGenSandbox/tutorial_offline/#docker-on-a-local-machine).

**Native**

```bash
sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
python examples/tutorial/plot_hydrograph.py examples/tutorial/1_offline/sandbox_config.yaml
```

**HPC container**

```bash
sandbox --container --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml
sandbox --container plot examples/tutorial/1_offline/sandbox_config.yaml
```

The run writes `output/` here (ignored by git). Guide:
[First Run (Offline)](https://ajkhattak.github.io/NextGenSandbox/tutorial_offline/).
