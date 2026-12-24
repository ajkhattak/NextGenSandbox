# Model Configuration

This guide explains formulation selection, model instances, model basefiles,
and special setup for ML-based models.

## Formulations

The `formulations.<name>.models` value lists the model components used by a
run. A regular Sandbox configuration contains one named formulation.

```yaml
formulations:
  nom_cfe:
    models: "NOM,CFE,T-ROUTE"
```

Run this command to list supported formulations:

```bash
sandbox --formulations
```

`T-ROUTE` may be omitted from a supported formulation; the workflow appends it
automatically. All other model components must match a registered formulation
exactly.

See [formulations.md](./formulations.md) for the supported formulation list.

## Model Instances

`models` selects model components. `model_instances` customizes the configured
instance used for a component.

For example, use `CFE` in `models`, then select the CFE-X, CFE with
Xinanjiang scheme, instance through `model_instances`:

```yaml
formulations:
  nom_cfe_x:
    models: "NOM,CFE,T-ROUTE"

    model_instances:
      CFE:
        - name: cfe-x
          basefile: "config_cfe-x.yaml"
          repo_name: "cfe"
          calib_params_block: "cfex_params"
```

Do not put `CFE-S` or `CFE-X` in `models`. `CFE` defaults to the
`cfe-s`/Schaake instance. Use `formulations.<name>.model_instances.CFE` to
select another configured instance such as `cfe-x`.

Official variant names are validated by family. For example, `cfe-s` fields
must contain CFE-S markers such as `cfe-s`/`cfes`, while `cfe-x` fields must
contain CFE-X markers such as `cfe-x`/`cfex`. Custom files and parameter blocks
are allowed within the same family:

```yaml
formulations:
  nom_cfe_x:
    models: "NOM,CFE,T-ROUTE"
    model_instances:
      CFE:
        - name: cfe-x
          basefile: "config_cfe-x_custom.yaml"
          calib_params_block: "cfex_params_custom"
          calib_params_file: "cfe-x-custom.yaml"
```

Mixed family markers are rejected. For example, `name: cfe-x` cannot use
`config_cfe-s.yaml` or `cfes_params`. Custom variant names, such as
`cfe-custom`, may use their own basefile, parameter block, and parameter file.

## Model Instance Fields

| Field | Meaning |
|---|---|
| `name` | Instance name and config subdirectory name, for example `cfe-x`. |
| `basefile` | Base configuration template under `configs/basefiles`. |
| `repo_name` | Model repository name under `$NGEN_DIR/extern`. |
| `calib_params_block` | Calibration parameter block name loaded from `configs/calibration/*.yaml`. |
| `calib_params_file` | Optional calibration parameter file under `configs/calibration/`. If omitted, the workflow tries the instance name, model name, and block name. |
| `ngen_cal_model_name` | Optional model name expected by `ngen-cal` if different from the sandbox model key. |
| `library_file` | Optional full path to a model shared library. If omitted, the workflow searches under `$NGEN_DIR/extern/<repo_name>`. |

The parent key, such as `CFE`, is the sandbox model component. The `name` field
is the configured instance of that component.

## Model Basefiles

Model basefiles live under:

```text
configs/basefiles/
```

These files are model initialization/configuration templates. The sandbox reads
them during `sandbox --conf`, applies dynamic values from the selected basin
and simulation settings, and writes generated model config files into each run
directory.

Users may edit these files when they need to change model initialization
values, trained-model paths, static attributes, or model-specific switches. For
example:

- `config_cfe-s.yaml` and `config_cfe-x.yaml` define CFE initialization values.
- `config_noahowp.input` defines Noah-OWP-Modular initialization settings.
- `config_lstm.yaml` points to LSTM trained data and attributes.
- `config_dhbv.yaml` points to dHBV trained data.

The name `basefiles` is kept for compatibility with the current code and
examples. Conceptually, these are model configuration templates; a future
rename to something like `configs/model_templates/` would be clearer but would
require a coordinated code and documentation update.

## Running LSTM

LSTM and dHBV run on the CPU. On Linux, Sandbox installs PyTorch's CPU-only
build, without the CUDA libraries, so neither uses a GPU.

LSTM reads a trained NeuralHydrology model and a table of divide attributes.
`configs/basefiles/config_lstm.yaml` sets both:

- `train_cfg_file`: the `config.yml` of a training run. The trained model that
  comes with NextGenSandbox, in the `extern/lstm` submodule, is the default:
  `./trained_neuralhydrology_models/nh_AORC_hourly_slope_elev_precip_temp_seq999_seed101_2801_191806/config.yml`.
- `attributes_file`: `conus_div_attributes_hfv2.2_for_lstm_20261223.parquet`, with the
  mean elevation (m), terrain slope (m/km), and area (km²) of every
  hydrofabric v2.2 divide, published with the
  [NextGenSandbox hydrofabric](https://zenodo.org/records/25584824).
  `sandbox --conf` downloads it into `$SANDBOX_DATA_DIR/lstm/` the first time
  (39 MB). On HPC systems, compute nodes usually have no internet access, so
  download it on a login node first:

    ```bash
    sandbox download lstm
    ```

    To download it yourself, use either `curl` or `wget`:

    ```bash
    mkdir -p "$SANDBOX_DATA_DIR/lstm"
    curl -L -o "$SANDBOX_DATA_DIR/lstm/conus_div_attributes_hfv2.2_for_lstm_20261223.parquet" "https://zenodo.org/records/25584824/files/conus_div_attributes_hfv2.2_for_lstm_20261223.parquet?download=1"
    ```

    ```bash
    mkdir -p "$SANDBOX_DATA_DIR/lstm"
    wget -O "$SANDBOX_DATA_DIR/lstm/conus_div_attributes_hfv2.2_for_lstm_20261223.parquet" "https://zenodo.org/records/25584824/files/conus_div_attributes_hfv2.2_for_lstm_20261223.parquet?download=1"
    ```

Sandbox looks for a relative `train_cfg_file` or `attributes_file` in
`$SANDBOX_DATA_DIR/lstm/`, then in `extern/lstm/`, then in the repository
folder; a full path is used as given. Before it generates any file,
`sandbox --conf` checks that both exist and names any that is missing.

To use your own trained model, copy its training run, for example under
`$SANDBOX_DATA_DIR/lstm/trained_neuralhydrology_models/`, and point
`train_cfg_file` to its `config.yml`. The run folder must contain
`train_data/train_data_scaler.yml` and the `model_epoch*.pt` files. Sandbox
sets `run_dir` to the folder of each `config.yml`, so you do not need to edit
it. For LSTM ensembles, both `train_cfg_file` and `attributes_file` may be
lists; see the examples in `configs/basefiles/config_lstm.yaml`.

If you make your own attributes file, use the units of the training data. The
LSTM that comes with NextGenSandbox needs the slope in m/km, but
`terrain_slope` in a hydrofabric geopackage is in degrees:
m/km = 1000 × tan(degrees).

LSTM is not calibrated: it runs as a control run, so set
`simulation.time.control`.

## Running dHBV

dHBV 2.1 MTS, from [MHPI](https://github.com/mhpi/dhbv2) (the `extern/dhbv2`
submodule), reads two files that are not part of the repository:

- its trained model: the weights, normalization statistics, and `config.yaml`
  (`dhbv_2.1_mts.zip`, 207 KB);
- `dhbv_attrs.parquet`: the attributes of every hydrofabric v2.2 divide that
  dHBV reads (164 MB).

`sandbox --conf` downloads both the first time into `$SANDBOX_DATA_DIR/dhbv2/`
and reuses them afterward. The download needs internet access. On HPC systems,
compute nodes usually have none, so download the files on a login node first:

```bash
sandbox download dhbv
```

To download them yourself, use either `curl`:

```bash
curl -L -O https://mhpi-spatial.s3.us-east-2.amazonaws.com/mhpi-release/models/owp/dhbv_2.1_mts.zip
curl -L -O https://communityhydrofabric.s3.us-east-1.amazonaws.com/hydrofabrics/community/resources/dhbv_attrs.parquet
```

or `wget`:

```bash
wget https://mhpi-spatial.s3.us-east-2.amazonaws.com/mhpi-release/models/owp/dhbv_2.1_mts.zip
wget https://communityhydrofabric.s3.us-east-1.amazonaws.com/hydrofabrics/community/resources/dhbv_attrs.parquet
```

then put them where Sandbox looks:

```bash
mkdir -p "$SANDBOX_DATA_DIR/dhbv2"
unzip dhbv_2.1_mts.zip -d "$SANDBOX_DATA_DIR/dhbv2"
mv dhbv_attrs.parquet "$SANDBOX_DATA_DIR/dhbv2/"
```

The folder then holds:

```text
$SANDBOX_DATA_DIR/dhbv2/
  dhbv_2.1_mts/
    config.yaml
    normalization_statistics.json
    dhbv_2_mts_ep30.pt
  dhbv_attrs.parquet
```

`configs/basefiles/config_dhbv.yaml` names the trained model with `model_dir:
dhbv_2.1_mts`. To use another trained model, set `model_dir` to its folder,
which must contain `config.yaml`: a relative path is looked up in
`$SANDBOX_DATA_DIR/dhbv2/`, and a full path is used as given.
`attributes_file` is optional: without it, Sandbox uses `dhbv_attrs.parquet`
from `$SANDBOX_DATA_DIR/dhbv2/`, or else from `model_dir`. Sandbox downloads
only the default files; a missing file elsewhere stops `sandbox --conf` with a
message that names it.

dHBV is not calibrated: it runs as a control run, so set
`simulation.time.control`.

## Examples

### PET + Default CFE

```yaml
formulations:
  pet_cfe:
    models: "PET,CFE,T-ROUTE"
```

### NOM + CFE-X

```yaml
formulations:
  nom_cfe_x:
    models: "NOM,CFE,T-ROUTE"
    model_instances:
      CFE:
        - name: cfe-x
          basefile: "config_cfe-x.yaml"
          repo_name: "cfe"
          calib_params_block: "cfex_params"
```

### SNOW17 + PET + SACSMA

```yaml
formulations:
  snow_pet_sacsma:
    models: "SNOW17,PET,SACSMA,T-ROUTE"
```

### CASAM

```yaml
formulations:
  nom_casam:
    models: "NOM,CASAM,T-ROUTE"
```
