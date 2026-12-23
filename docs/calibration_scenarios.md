# Calibration Scenarios

This is an optional, advanced feature of [Sandbox Launcher](launcher.md). Most
campaigns don't need it.

A `launcher.calibration_scenarios` block calibrates each assigned
gage and formulation more than once: on selected years that share a label,
such as high-runoff or dry years, and optionally on the whole period. Each
scenario is a separate calibration with its own output folder,
`<output_dir>/<formulation>/<scenario>/<gage_id>`.

```yaml
launcher:
  calibration_scenarios:
    period:                         # years that may be selected
      start: "2013-10-01 00:00:00"
      end: "2023-09-30 23:00:00"
      spinup: "12 months"
      year_type: water_year         # or calendar_year
    full_period: true               # also calibrate on every year of the period

    source:
      file: "./year_classes.csv"    # one table for all gages
      gage_column: GID
      year_column: Water_Year
      label_column: Regime

    labels:                         # scenario name: label(s) in label_column
      high_runoff: High_Runoff_Response
      low_runoff: [Low_Runoff_Response, Very_Low_Runoff]

    min_years: 3                    # fewer matching years: the gage skips the scenario
    max_years: 5
    year_selection: first           # first, last, or middle

    execution:                      # optional
      mode: priority
      order: [full_period, high_runoff, low_runoff]
```

## The Year Table

`source.file` is one CSV for all gages, with one row per gage and year; you
provide it from your own classification. The path is relative to the launcher
file. The three columns are named by `gage_column`, `year_column`, and
`label_column`:

```text
GID,Water_Year,Regime
08070500,2015,High_Runoff_Response
08070500,2016,Low_Runoff_Response
01109403,2015,Unclassified_Missing_Signature
```

- Keep the leading zeros of gage IDs. Spreadsheets often drop them
  (`8070500`); the launcher then reports that the gage is not in the table.
- Labels are compared without regard to case. Labels that no scenario lists,
  rows without a label, and gages that are not in the campaign are ignored.
- A label under `labels` that no gage has in the table stops the launcher,
  listing the labels found, which catches misspellings.
- Years outside the period, and the spinup years at its start, are never
  selected.

## Scenarios

- `full_period: true` adds the `full_period` scenario, which calibrates on
  every year of the period, as a run without scenarios would. It needs no
  table.
- Each entry under `labels` adds a scenario that calibrates on the gage's
  years with that label, or with any of several labels given as a list.
  Scenario names use lowercase letters, numbers, periods, underscores, or
  hyphens; `full_period` is reserved.

For each label scenario, the launcher takes the gage's matching years in the
period and keeps up to `max_years` of them (all of them when `max_years` is not
set):

| `year_selection` | Keeps |
| --- | --- |
| `first` (default) | the earliest matching years |
| `last` | the latest matching years |
| `middle` | the matching years around the middle of the gage's matching years, one more before the middle when the count is uneven |

For example, with matching years 2001, 2004, 2005, 2009, 2012, 2015, and 2018
and `max_years: 5`, `first` keeps 2001 to 2012, `last` keeps 2005 to 2018, and
`middle` keeps 2004 to 2015.

The calibration simulates from the first kept year, minus spinup, to the end
of the last kept year, and scores only the kept years. Years between them are
simulated but not scored; later years are not simulated at all.

A gage with fewer matching years than `min_years` (default 1), or a gage that
is not in the table, skips that scenario; its other scenarios still run.
`sandbox-launcher check` lists every skipped scenario and why; `run`,
`dryrun`, `submit`, and `status` say how many were skipped.

## Execution Order

Without an `execution` block, scenarios run with `mode: priority` in the
order they are configured: `full_period` first, then the labels as written.
`priority` admits scenarios in that order while still using remaining campaign
capacity when an earlier scenario cannot fit the configured limits; `parallel`
admits them in any order. An `order` must list every scenario once.

## Upgrading From regime_calibration

`launcher.regime_calibration` is replaced by `launcher.calibration_scenarios`,
and a launcher file that still has it stops with this list:

| `regime_calibration` | `calibration_scenarios` |
| --- | --- |
| `reference` | `period` |
| the `ref` scenario, always added | `full_period: true` |
| one CSV per gage, `<gage_id>` in `source.file` | one CSV for all gages, with `source.gage_column` |
| `source.regime_column` | `source.label_column` |
| `selection.regimes` | `labels` |
| `selection.max_years` | `max_years` |
| `selection.order: earliest` | `year_selection: first` |
| `selection.exclude_labels` | not needed: unlisted labels are ignored |

The `ref` scenario's outputs were in `<formulation>/ref/`; the
`full_period` scenario writes to `<formulation>/full_period/`.
