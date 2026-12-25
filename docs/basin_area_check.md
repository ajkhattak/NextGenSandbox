# Check Subset Basins

After `sandbox --subset` (see [Run Your Project](workflow.md#prepare-the-hydrofabric-basin-subsetting)),
you can check that each subset basin agrees with the drainage area that USGS
reports, before preparing forcing or model configurations. The check is
optional; the basic workflow does not need it.

## Run the Check

```bash
bash utils/check_hydrofabric_basin_area.sh \
  --input /path/to/source/geopackages \
  --output-dir basin_area_check
```

## Areas and Classifications

The utility finds `*.gpkg` files recursively, extracts the gage ID from each
filename, and evaluates three independently useful areas: the sum of
`areasqkm` in the hydrofabric `divides` layer, the network-derived NLDI basin
area, and the documented USGS drainage area (`drainage_area` from the USGS
Water Data API monitoring locations, formerly NWIS `drain_area_va`). Set
`API_USGS_PAT` for more than a few gages (see
[USGS Water Data API](observations.md#usgs-water-data-api)). The default classifications are:

- `CLEAN_PASS`: hydrofabric–NLDI difference is no more than 5%, and NLDI–NWIS
  difference is no more than 10%.
- `ACCEPTABLE_OUTLET_OFFSET`: hydrofabric–NLDI difference is no more than 5%,
  and NLDI–NWIS difference is greater than 10% but no more than 20%.
- `OBSERVATION_DOMAIN_MISMATCH`: NLDI–NWIS difference exceeds 20%.
- `SUBSETTER_OR_TOPOLOGY_FAILURE`: hydrofabric–NLDI difference exceeds 5%.
- `HF_NWIS_AGREEMENT_NLDI_OUTLIER`: NLDI–NWIS exceeds 20%, but hydrofabric–
  NWIS is no more than 10%. This accepts the hydrofabric using agreement with
  the documented USGS area while retaining an explicit NLDI-outlier flag.

Change these limits with `--hf-nldi-threshold-pct`, `--clean-threshold-pct`,
`--threshold-pct`, and `--hf-nwis-fallback-threshold-pct`, respectively. The
NLDI-outlier fallback is deliberately strict: it is used only when NLDI exceeds
the maximum NLDI–NWIS tolerance, not merely when the NLDI boundary differs from
the hydrofabric. The utility returns exit status 1 when any
basin is not selected or cannot be compared, and writes the complete audit to
the requested CSV. The selected CSV uses the shared calibration-facing schema
`STAID`, `STANAME`, and `DRAIN_SQKM`. `STAID` is the gage identifier, `STANAME`
is the NWIS station name, and `DRAIN_SQKM` is the documented NWIS drainage area
converted to square kilometers. It contains all selected categories:
`CLEAN_PASS`, `ACCEPTABLE_OUTLET_OFFSET`, and
`HF_NWIS_AGREEMENT_NLDI_OUTLIER`.

## Selected Gages and Cleaned Geopackages

Use `--passed-csv /path/to/name.csv` to choose the location or filename of
the selected-gages CSV.
When `--cleaned-gpkg-dir` is supplied, the original GeoPackages remain
unchanged. The utility copies each one, removes divides for which at least 50%
and at least 0.1 km² lie outside the NLDI boundary. These two conditions apply
to divides that partially overlap the boundary. A divide that is effectively
100% outside is always removed, even when its total area is less than 0.1 km².
This exception is important for small external connector divides: retaining
one can leave a retained flowpath draining into a removed branch and correctly
trigger the topology safety check. The utility then removes associated
flowpath and attribute rows, checks that the deletion does not remove the
target gage or sever retained downstream connectivity, and recalculates
accumulated drainage-area attributes. Configure the two deletion limits with
`--delete-outside-fraction-pct` and `--minimum-outside-area-sqkm`. The audit
records original and corrected classifications, while `removed_divides.csv`
records every deleted divide and its outside-area measurements. Existing
cleaned files are protected unless `--overwrite-cleaned-gpkg` is supplied.
After corrected classification, accepted GeoPackages are retained in
`--cleaned-gpkg-dir` and all successfully processed but rejected GeoPackages
are moved to `--rejected-gpkg-dir`. If the rejected directory is omitted, it
defaults to `rejected_hydrofabric` beside the cleaned directory. Cleanup errors
produce no GeoPackage. The utility also writes `rejected_gages.csv`, including
the rejection status, output disposition, audit path, and cleanup error. Thus,
`cleaned_hydrofabric/*.gpkg` is intentionally safe for Sandbox forcing and
simulation workflows that discover basins with a glob. Do not glob the parent
output directory recursively because it also contains the rejected audit set.

## Figures

When `--figure-dir` is supplied, the utility also retrieves the network-derived
NLDI basin boundary. `--figure-format pdf` writes one multi-page
`basin_boundary_comparisons.pdf`, ordered with failed basins first and passing
basins last. `--figure-format jpeg` writes one image per gage. The audit CSV
records the report path and page number. Omit `--figure-dir` for the faster
area-only check. Use `--figure-scope attention` to plot only failures, cleanup
errors, and basins with removed divides; use `--figure-scope all` for every
basin. NLDI boundaries downloaded for the area check are reused during cleanup
and plotting rather than downloaded again.
Accepted `HF_NWIS_AGREEMENT_NLDI_OUTLIER` basins remain in the attention report
because the fallback should be visible and reviewable even though the gage is
included in `selected_gages.csv`. When NLDI is larger than an agreeing HF/NWIS
pair, cleanup does not attempt to invent or add missing divides; the copied
hydrofabric remains unchanged.

## Recommended Command

For the recommended 5%/10%/20% thresholds and a consolidated PDF, the shell
wrapper keeps the command short:

```bash
bash utils/check_hydrofabric_basin_area.sh \
  --input '/path/to/inputs/*/hydrofabric/gage_*.gpkg' \
  --output-dir basin_area_check
```

Quote a glob so the Python utility, rather than the shell, expands it. The
output directory must be outside a directory supplied directly through
`--input`; otherwise generated GeoPackages could be rediscovered on a rerun.
The wrapper writes the audit, `selected_gages.csv`, `rejected_gages.csv`,
`removed_divides.csv`, selected-only cleaned GeoPackages, quarantined rejected
GeoPackages, and the PDF report beneath the specified output directory.
For faster batch execution, it uses eight NLDI workers and the `attention`
figure scope. Additional utility options may be appended to the wrapper command;
append `--figure-scope all` when a page for every basin is required.

## Rerun After Changing Thresholds

To rerun cleanup after changing its rules or thresholds, overwrite the earlier
corrected copies explicitly:

```bash
bash utils/check_hydrofabric_basin_area.sh \
  --input /path/to/inputs \
  --output-dir basin_area_check \
  --overwrite-cleaned-gpkg
```

The source GeoPackages are never overwritten by this option; it replaces only
files beneath `basin_area_check/cleaned_hydrofabric`. Use `--nldi-workers 1`,
`2`, or `4` to reduce concurrent network requests when running with limited
resources. The worker count controls simultaneous web requests, not a required
number of CPU cores.
