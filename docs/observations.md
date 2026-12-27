# Observations And Objectives

This guide explains the optional `observations` block in
`configs/sandbox_config.yaml` and how local observation data are passed to
ngen-cal plugins and objective functions.

## Observation Block

The optional `observations` block configures one or more local CSV or Parquet
datasets for the selected simulation gages. During configuration generation,
the sandbox resolves file paths and validates the file schema without loading
the observation values. When local streamflow observations are not configured,
the Sandbox downloads streamflow observations from the USGS Water Data API
during calibration (see [USGS Water Data API](#usgs-water-data-api)).

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/observations/streamflow/*<gage_id>*.parquet"
    time_column: value_time
    value_column: value
    units: "m3/sec"

  ET:
    layout: lumped
    path: "/path/to/observations/ET/*<gage_id>*.parquet"
    time_column: value_time
    value_column: value
    units: "m/d"
    simulated: ACTUAL_ET
```

Multiple observation types, such as streamflow and ET, may be loaded together.
`path` supports `<gage_id>` and `<variable>` placeholders. Ordinary `*`
wildcards may be used around them to accommodate arbitrary filename prefixes
and suffixes. A wildcard path must include `<gage_id>` and must match exactly
one file for each observation variable and gage.

Observation timestamps are interpreted in UTC. Timezone-aware values are
converted to UTC, then stored without timezone metadata to match NextGen and
ngen-cal simulation timestamps. Timezone-naive values are treated as UTC.

## Download Local USGS Streamflow

The utility `utils/python/download_usgs_streamflow.py` downloads USGS
instantaneous streamflow and writes one hourly CSV file per gage. Run it from
the NextGenSandbox repository with the Sandbox environment active.

`--start` and `--end` accept either `YYYY-MM-DD` or a timestamp such as
`YYYY-MM-DD HH:MM:SS`, interpreted as UTC. Data come from the USGS Water Data
API; set an API key first for more than a few gages (see
[USGS Water Data API](#usgs-water-data-api)).

When your configuration has the gages, periods, and streamflow folder already,
`sandbox download usgs_streamflow -i <config>` runs this utility with them,
after showing them and asking; see
[Prepare streamflow](workflow.md#prepare-streamflow). Use the utility itself
for a longer record, another folder, or the options below.

Select gages in exactly one of three ways.

### Read Gages From CSV

The CSV may be the same file used by Sandbox Launcher. Additional columns,
such as group names, are ignored. IDs are read as text so leading zeros are
preserved, and duplicate IDs are downloaded only once.

```bash
python utils/python/download_usgs_streamflow.py \
  --gages-file /path/to/gages.csv \
  --id-column gage_id \
  --start "2015-10-01 00:00:00" \
  --end "2022-09-30 23:00:00" \
  --output-dir /path/to/observations/streamflow
```

For example:

```csv
gage_id,group_name
01109403,humid
08070500,dry
```

### Provide Gages Directly

```bash
python utils/python/download_usgs_streamflow.py \
  --gages 01109403 08070500 \
  --start "2015-10-01 00:00:00" \
  --end "2022-09-30 23:00:00" \
  --output-dir /path/to/observations/streamflow
```

### Discover Gages From Geopackages

Quote the glob pattern so Python, rather than the shell, expands it.
Geopackage filenames must use `gage_<gage_id>.gpkg`.

```bash
python utils/python/download_usgs_streamflow.py \
  --gpkg-pattern "/path/to/inputs/*/hydrofabric/*.gpkg" \
  --start "2015-10-01 00:00:00" \
  --end "2022-09-30 23:00:00" \
  --output-dir /path/to/observations/streamflow
```

By default, each hourly value is the average of the gage's readings, usually
every 15 minutes, over the hour before it: 13:00 is the average of 12:00, 12:15,
12:30, and 12:45. Missing hours are kept as `NaN`. The utility never averages
values from different USGS time series of one gage; see
[Gages With Several Discharge Series](#gages-with-several-discharge-series). Add
`--no-aggregate` to retain only observations recorded exactly on the hour.
Downloads use two concurrent gage workers by default. Use `--workers 1` for
serial downloads or `--workers 3` for a third worker. Transient USGS errors are
retried with backoff. `--audit-existing` does not make network requests and
runs serially. `--skip-existing` downloads only gages that do not yet have a
file in `--output-dir` and audits the rest; use it to resume after reaching
the hourly request limit.

The downloader also writes `hourly_streamflow_qc.csv` and
`excluded_hourly_gages.csv` in `--output-dir`. The latter uses a `STAID`
column suitable for the basin selection notebook's exclusion file. QC defaults
to at least 95% of scored hours overall, at least 90% in every water year
(October through September, in UTC), and no continuous scored gap longer than
720 hours (30 days). A failed QC check does not delete the observation CSV.
Use `--qc-start` to exclude model spin-up from the scored period; a date-only
`--qc-end` includes the full last day. For example:

```bash
python utils/python/download_usgs_streamflow.py \
  --gages-file /path/to/gages.csv --id-column gage_id \
  --start "1998-10-01 00:00:00" --end "2023-09-30 23:00:00" \
  --qc-start 2000-10-01 --qc-end 2023-09-30 \
  --min-hourly-coverage 0.95 --min-water-year-coverage 0.90 \
  --max-gap-hours 720 \
  --output-dir /path/to/observations/streamflow
```

To audit the files already downloaded without another USGS request, run the
same command with `--audit-existing`. The audit treats missing files as QC
failures. `--qc-summary` can set the summary CSV path. Run the following for
all command options and embedded examples:

```bash
python utils/python/download_usgs_streamflow.py --help
```

Each generated file is named
`gage_<gage_id>_hourly_streamflow.csv`, contains `value_time` and `value`
columns, and stores streamflow in `m3/s`. Configure the files with:

```yaml
observations:
  streamflow:
    layout: point
    path: "/path/to/observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"
```

## USGS Water Data API

USGS streamflow comes from the modernized
[USGS Water Data API](https://api.waterdata.usgs.gov/) through the
`dataretrieval` package. It replaces the legacy NWIS WaterServices, which USGS
decommissions on February 22, 2027. Two parts of the Sandbox use it:

- `utils/python/download_usgs_streamflow.py`, described above;
- calibration runs without local streamflow observations, through the
  `sandbox_plugins.usgs_observations_plugin.UsgsWaterDataObservations` plugin.
  It averages the readings over each hour in the same way, in m3/s, so a run
  gives the same scores with downloaded files or without them.

Both choose one series for gages with several discharge series; see
[Gages With Several Discharge Series](#gages-with-several-discharge-series).

### API key

You don't need a key for installation, the offline example, or downloading
the shared datasets. Sandbox can request USGS observations without a key,
but the [request limit](#request-limits) is low. We recommend a personal
[free USGS API key](https://api.waterdata.usgs.gov/signup/) for campaigns
and shared networks, especially on HPC.

**Native or HPC container:** Add this line to `sandbox_settings.sh` (or the
settings file selected by `SANDBOX_SETTINGS`), replacing `your-key`:

```bash
export API_USGS_PAT="your-key"
```

From the repository folder, run `source ./sandbox_activate.sh` to load it.
The HPC container commands forward the key from the host.

**Docker:** In the host terminal, run the following command, paste the key
when the terminal waits, and press Enter. The key won't appear on screen.

```bash
read -s API_USGS_PAT && export API_USGS_PAT
```

Start the container from that terminal using the tutorial's `docker run`
command with `-e API_USGS_PAT`. If the container was already open, exit and
reopen it to pass in the key.

Keep your key out of project YAML files and version control. The R subset
scripts and Launcher jobs use the same variable.

### Request limits

| | Requests per hour |
|---|---|
| With an API key | 1,000 per key |
| Without a key | A few per IP address |

On an HPC cluster, the login and compute nodes often reach the
internet through one shared address, so every user without a key draws on the
same small allowance.

A year of 15-minute streamflow takes about one request per gage, so a 7-year
period for 100 gages needs about 700 requests. For calibration across many
gages, download the observations once with the utility and configure them in
the `observations` block, instead of having every calibration job request them.

### When a request is refused

The download utility, the calibration plugin, and the basin-area and subset
scripts explain USGS key and limit failures:

- **Limit reached without a key:** [set a key](#api-key) and repeat the request.
- **Limit reached with a key:** wait for the limit to reset, at most an hour.
- **Key refused:** the key in `API_USGS_PAT` is mistyped, expired, or revoked;
  check it in `sandbox_settings.sh` or register a new one.

Without a key, the download utility also warns before it starts. Once USGS
refuses a request, it stops requesting, so the remaining gages do not fail one
by one, and it ends with the fix and the gages not downloaded:

```text
[ERROR] Not downloaded because of this: 2 gage(s): 08070500, 07335700
[ERROR] Then rerun the same command with --skip-existing to keep the gages already downloaded.
```

After setting the key or waiting, rerun the same command with
`--skip-existing`.

### Gages With Several Discharge Series

USGS stores each gage's measurements as time series, and a gage can have more
than one discharge series: for example a provisional series next to the
reviewed one, a second sensor, or another measuring point at the site. The
download utility and the calibration plugin never average or mix
measurements from different series. When a gage returns more than one series,
they:

1. use the series USGS marks as **primary** (reviewed and approved), and leave
   out the others;
2. join series that follow one another without overlapping, for example after
   a sensor was replaced;
3. otherwise stop and list the series that overlap, with their IDs.

For a gage that returns one series, nothing changes. Choosing between series
takes one more USGS request, made only for gages that return more than one.

When a gage stops, the message lists each series with its ID, whether it is
primary, its description, where at the site it is measured, and the period of
its values:

```text
USGS gage 01491000 has 2 discharge time series with values for the same period, and USGS marks more than one of them as primary (reviewed and approved), so Sandbox cannot tell which one to use. Sandbox never averages or mixes measurements from different series:
  <series-ID-1>: primary; no description; values from 2015-10-01 00:00 to 2022-09-30 23:45 UTC
  <series-ID-2>: primary; From index velocity; measured at LEFT BANK; values from 2019-06-01 00:00 to 2022-09-30 23:45 UTC
```

Choose one with `--time-series-id` and run the download utility again. With
`--skip-existing`, the gages already downloaded are kept:

```bash
python utils/python/download_usgs_streamflow.py \
  --gages-file /path/to/gages.csv --id-column gage_id \
  --start "2015-10-01 00:00:00" --end "2022-09-30 23:00:00" \
  --output-dir /path/to/observations/streamflow \
  --time-series-id <series-ID-1> --skip-existing
```

`--time-series-id` takes several IDs, and each gage uses only its own, so one
command can settle several gages. The QC files list such gages with the reason
`overlapping_time_series` until a series is chosen.

A calibration run that downloads observations itself stops with the same list.
To choose a series for it, download that gage's observations with the utility
and `--time-series-id`, then configure the file in the `observations` block
(see [Download Local USGS Streamflow](#download-local-usgs-streamflow)).

## Layouts

`layout: point` describes one value per timestamp at a location. This is the
usual streamflow case: a time column and a value column.

`layout: lumped` describes one value per timestamp that has already been
aggregated over the basin, such as basin-average daily ET. It requires
`value_column` and does not compare columns with hydrofabric divide IDs or
perform additional area weighting.

`layout: distributed` describes one value per timestamp and sub-basin.
Distributed CSV or Parquet files may use either layout:

- Wide format: one time column and one column per sub-basin.
- Long format: provide `id_column` and `value_column` to identify the
  sub-basin and observed value columns.

Distributed observations are converted to basin-area-weighted series using
`areasqkm` from the basin geopackage.

## Objective Functions

Configure the calibration objective under `calibration.objective.function`.
Use `kge`, `nse`, or `nnse` for a single metric, or provide a metric-to-weight
mapping to construct a composite objective. Sandbox minimizes the resulting
objective value.

```yaml
calibration:
  objective:
    function:
      kge: 0.5
      q10_skill: 0.3
      q90_skill: 0.2
```

When one observation type is configured, ngen-cal receives an ordinary
datetime-indexed series. When multiple observation types are configured, the
local observation plugin returns one series indexed by `value_time` and
`variable`.

The bundled multi-variable objectives compute efficiency metrics independently
for each variable and minimize the L2 norm of their losses. `log_kge`, `fdc`,
`q10_skill`, `q90_skill`, and `nonzero_low_flow_log_mae` are
streamflow-specific; `kge`, `nse`, and `nnse` apply to every variable. Q10 is
the flow exceeded 10% of the time, and Q90 is exceeded 90% of the time. The
FDC component uses default exceedances for
both high flows `(0.01, 0.05, 0.10)` and low flows `(0.70, 0.90, 0.95)`.
`nonzero_low_flow_log_mae` evaluates mean absolute log10 error only where observed
streamflow is greater than `1e-6` and below the 30th percentile of positive
observed streamflow.

For multiple observation variables, both observed and simulated series must
contain a MultiIndex level named `variable`. The objective aligns each variable
independently before computing the metric, allowing variables with different
frequencies to be evaluated safely. Ordinary Series are also supported for a
single observation variable.

## Simulated Variables

The optional `simulated` value identifies which generated simulation output
corresponds to the observation variable. Its units are defined once under
`simulation.outputs.divide_variables`. `units` describes the observed values,
while the output variable's `units` describes the raw model output before
temporal aggregation.

```yaml
simulation:
  outputs:
    divide_variables:
      ACTUAL_ET:
        units: "m/h"
      POTENTIAL_ET:
        units: "m/h"
      INFILTRATION:
        units: "m/h"
```

When `divide_variables` is non-empty, catchment output is enabled automatically
and each requested BMI variable is written to every `cat-<divide_id>.csv`
file. Units are required for every requested output variable. They are recorded
for observation matching and are not passed to ngen.

The observation plugin reads the simulated column from `cat-<divide_id>.csv`
files in the current ngen-cal worker directory using `Time` as the timestamp
column. It computes a basin-area-weighted series and resamples it to the
observed variable frequency. ET is summed when resampled; SWE is averaged.
After resampling, supported simulated units are converted to the observation
units. For example, hourly simulated ET in `m/h` may be summed and converted
for comparison with daily observed ET in `mm/d`.

## Units And Time Alignment

Streamflow observation units must be `m3/s` or `m3/sec`. The workflow accepts
either label.

`units` is required for every observation type and every
`simulation.outputs.divide_variables` entry. The observation plugin currently
converts depth units between `m`, `mm`, `m/h`, `mm/h`, `m/d`, and `mm/d`.
Unsupported or temporally incompatible unit combinations raise an error.

The plugin trims all configured observation datasets to their common time
window before combining them. The common start is the latest dataset start,
and the common end is the earliest dataset end, limited by the requested
calibration period. Datasets retain their native frequencies; the plugin does
not resample or interpolate observed values.

## Simulation-Observation Output

With calibration output retention set to `best`, the
save-simulation-observation plugin keeps two files:

- `output_sim_obs/sim_obs_0.parquet` preserves the first iteration.
- `output_sim_obs/sim_obs_best.parquet` is overwritten whenever ngen-cal
  identifies a new best iteration.

Each file has a MultiIndex named `value_time` and `variable`, with `sim_flow`
and `obs_flow` columns. It preserves each variable's native timestamps, so
unmatched timestamps remain null. Load one variable and retain only aligned
pairs with:

```python
data = pd.read_parquet("output_sim_obs/sim_obs_best.parquet")
et_pairs = data.xs("ET", level="variable").dropna()
```

With `retention: all`, divide-level outputs are stored under
`output_<iteration>`, and simulation-observation outputs are stored as
`output_sim_obs/sim_obs_<iteration>.parquet`. This can require substantial
storage for long or highly distributed calibrations.
