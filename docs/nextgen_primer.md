# NextGen in 5 Minutes

The words you meet in Sandbox, its configuration, and its outputs, and how
Sandbox turns a USGS gage into a NextGen run. Read it before the
[first run](tutorial_offline.md), or come back to it when a term is new. The
examples are the tutorial's basin, gage 01308000.

## The Framework

NextGen, the Next Generation Water Resources Modeling Framework from NOAA's
Office of Water Prediction ([ngen](https://github.com/NOAA-OWP/ngen)), does
not simulate hydrology itself. It runs hydrologic models as components: it
gives each one its inputs, passes variables from one to the next, converts
units, and writes the outputs. Because every model talks to ngen the same way,
one model can be swapped for another without changing the rest.

<figure markdown>
  ![The NextGen framework: model inputs go to ngen, which runs one formulation of snow, potential evapotranspiration, rainfall-runoff, and routing components to predict streamflow. Below, two formulations differ only in their snow model, Snow-17 or Noah-OWP.](images/nextgen_framework.jpg){ width="560" }
  <figcaption>The NextGen framework, and two formulations that differ in one
  component (from Khattak et al., AGU 2026).</figcaption>
</figure>

## Glossary

**Hydrofabric**
: The map NextGen runs on: the land divided into small catchments, the
  streams that connect them, and attributes such as soils, slope, and land
  cover for each. Sandbox uses the CONUS hydrofabric v2.2 (see
  [Download Data](download.md)). It is stored as a geopackage (`.gpkg`), a
  file of map layers.

**Divide**
: One catchment of the hydrofabric, the unit models run on, with an ID like
  `cat-109788`. Every model runs once for each divide. The tutorial basin has
  three divides, 58.5 km² in all.

**Flowpath**
: The stream segment that drains a divide, with an ID like `wb-109788` (the
  same number as its divide).

**Nexus**
: The point where a flowpath ends and water passes on, with an ID like
  `nex-109789`. Each divide sends its runoff to a nexus. The tutorial's water
  goes `cat-109788` → `nex-109789` → `wb-109789` → `nex-109790` →
  `wb-109790` → `nex-109791`, the outlet at the gage.

**Gage**
: A USGS streamflow gage, such as 01308000. Sandbox works gage by gage: each
  gage's basin is the set of divides upstream of it, and its observations are
  what calibration compares the simulation with.

**Subset**
: The part of the hydrofabric upstream of one gage, cut out into its own small
  geopackage (`gage_01308000.gpkg`) by `sandbox --subset`.

**Forcing**
: Atmospheric forcing inputs drive the models: precipitation, temperature,
  radiation, humidity, wind, and pressure. The `sandbox --forc` command
  averages NOAA's hourly gridded AORC data over each divide
  ([Forcing Data](forcing.md)).

**Model** (or module)
: One hydrologic component: PET computes potential evapotranspiration, CFE
  turns rainfall into runoff, Snow-17 melts snow, LSTM and dHBV are trained
  machine-learning models that compute runoff directly.

**BMI**
: The Basic Model Interface: the common set of functions (initialize, update,
  get and set variables, finalize) that every model implements, so ngen can
  run any of them the same way.

**Formulation**
: The models that run together for each divide, in order, such as
  `PET, CFE, T-ROUTE`: PET passes evapotranspiration to CFE, CFE makes runoff,
  t-route routes it. In a Sandbox configuration, `formulations` names one
  ([Formulations](formulations.md)).

**Realization**
: The file that tells ngen what to run: the formulation, each model's
  configuration file for each divide, the forcing, and the time period. It is
  a JSON file, such as `realization_pet_cfe_t-route.json`, which
  `sandbox --conf` writes.

**t-route**
: The routing model. It takes the water reaching each nexus and moves it down
  the stream network, through the flowpaths, to the gage
  ([t-route](https://github.com/NOAA-OWP/t-route)). ngen runs it at the end of
  each run.

**Calibration**
: Adjusting a model's parameters until its streamflow matches the gage's
  observations. Sandbox calibrates with
  [ngen-cal](https://github.com/NOAA-OWP/ngen-cal), which runs ngen again and
  again, each time with new parameters, and keeps the best
  ([Calibration](calibration.md)). Trained models such as LSTM and dHBV are
  not calibrated.

**Control run**
: A single run with the parameters as they are, without calibration
  (`simulation.tasks: [control]`). The [first run](tutorial_offline.md) is a
  control run.

**Validation**
: Testing the calibrated parameters against observations from a separate
  period, without adjusting the parameters again.

**Spinup**
: The first part of a run, left out of the scores, while the model's soil,
  groundwater, and snow stores fill from their starting values.

**KGE and NSE**
: Kling-Gupta and Nash-Sutcliffe efficiencies. Both reach 1 for a perfect
  match. An NSE below 0 means the observed mean would predict streamflow
  better. KGE does not use the same zero benchmark.

## From a Gage to Streamflow

The [online tutorial](tutorial_online.md) follows all four steps below.
The [offline example](tutorial_offline.md) starts at `--conf` because its
`data/` folder already contains the inputs. These are command names, not
complete instructions. The tutorials include the configuration paths and
the `--container` flag for HPC container users.

```mermaid
%%{init: {"themeVariables": {"fontSize": "18px"}, "flowchart": {"wrappingWidth": 600}}}%%
flowchart TD
    G(["USGS gage 01308000"]) --> S["<b>sandbox #45;#45;subset</b> cuts the basin out of the hydrofabric<br/><i>gage_01308000.gpkg</i>"]
    S --> F["<b>sandbox #45;#45;forc</b> averages AORC atmospheric forcing over each divide<br/><i>forcing .nc</i>"]
    F --> C["<b>sandbox #45;#45;conf</b> writes the realization and the model files<br/><i>realization .json</i>"]
    C --> N["<b>sandbox #45;#45;run</b>: ngen runs the formulation for each divide<br/><i>nex-*_output.csv</i>, the flow at each nexus"]
    N --> T["<b>t-route</b> routes the flow down the streams to the gage<br/><i>troute_output_*.nc</i>, streamflow at the gage"]
    T --> O(["KGE and NSE against the USGS observations"])
    O -. "calibration: ngen-cal tries new parameters" .-> N
```

| Command | Reads | Writes |
|---|---|---|
| `sandbox --subset` | the CONUS hydrofabric | `<input_dir>/<gage>/hydrofabric/gage_<gage>.gpkg` |
| `sandbox --forc` | the geopackage, AORC from AWS | `<input_dir>/<gage>/forcing/` |
| `sandbox --conf` | the geopackage, the forcing, the configuration | `<output_dir>/<formulation>/<gage>/configs/<task>/` |
| `sandbox --run` | the realization | `outputs/div/` and `outputs/troute/` for a control run; a `*_worker` folder for a calibration |

[Directory Layout](directory_layout.md) describes every folder, and
[Run a Project](workflow.md) each step's options.

## Learn More

- [ngen](https://github.com/NOAA-OWP/ngen): the framework, its realization
  file, and the models it can run.
- [The hydrofabric](https://noaa-owp.github.io/hydrofabric/): how the
  divides, flowpaths, and nexuses are made.
- [Formulations](formulations.md) and [Model Configuration](model_configuration.md):
  the models Sandbox supports.

## Next: Install

Continue to [Install](install.md).
