"""Download hourly USGS streamflow observations for NextGenSandbox.

``sandbox download usgs_streamflow -i <config>`` runs this script with the
gages, simulation periods, and folder of a configuration. Run it directly for a
longer record, another folder, or its other options.

Exactly one gage source is required:

1. Read IDs from a CSV file (extra columns are ignored)::

       python utils/python/download_usgs_streamflow.py \
         --gages-file /path/to/gages.csv \
         --id-column gage_id \
         --start "2015-10-01 00:00:00" \
         --end "2022-09-30 23:00:00" \
         --output-dir /path/to/observations/streamflow

2. Provide IDs directly::

       python utils/python/download_usgs_streamflow.py \
         --gages 01109403 08070500 \
         --start "2015-10-01 00:00:00" \
         --end "2022-09-30 23:00:00" \
         --output-dir /path/to/observations/streamflow

3. Discover IDs from gage_<gage_id>.gpkg filenames::

       python utils/python/download_usgs_streamflow.py \
         --gpkg-pattern "/path/to/inputs/*/hydrofabric/*.gpkg" \
         --start "2015-10-01 00:00:00" \
         --end "2022-09-30 23:00:00" \
         --output-dir /path/to/observations/streamflow

By default, instantaneous observations are averaged to hourly values. Add
``--no-aggregate`` to retain only observations recorded exactly on the hour.

A gage can report discharge in more than one time series. Measurements from
different series are never averaged together: the series USGS marks as primary
(reviewed and approved) is used, and series that follow one another are joined.
If series overlap and none can be chosen by these rules, the gage fails with a
list of its series; choose one with ``--time-series-id`` and run again with
``--skip-existing``.
Each output is named ``gage_<gage_id>_hourly_streamflow.csv`` and contains
``value_time`` and ``value`` columns, with streamflow in m3/s.

Data come from the USGS Water Data API (api.waterdata.usgs.gov), which limits
requests per IP address per hour. Set ``API_USGS_PAT`` to a free key from
https://api.waterdata.usgs.gov/signup/ for a higher limit. If the limit is
reached, rerun with ``--skip-existing`` to keep gages already downloaded.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

# The USGS Water Data API client is shared with the ngen-cal observation plugin.
from sandbox_workflow.usgs_waterdata import (
    API_KEY_SETUP,
    SeriesSelectionError,
    USGSWaterDataService,
    access_guidance,
)

RESUME_HINT = (
    "Then rerun the same command with --skip-existing to keep the gages "
    "already downloaded."
)


# ============================================================
# STEP 2: Get gage IDs from local input directories
# ============================================================

def get_gage_ids_from_gpkgs(gpkg_pattern: str) -> list[str]:
    gage_ids = []

    for gpkg_path in glob.glob(gpkg_pattern):
        gpkg_file = Path(gpkg_path)
        match = re.match(r"gage_(\w+)\.gpkg", gpkg_file.name)
        if match:
            gage_id = match.group(1)
            gage_ids.append(gage_id)
            print(f"[FOUND] Gage ID: {gage_id}")
        else:
            print(f"[SKIPPED] {gpkg_file.name} (filename format didn't match)")

    print(f"Total gages found: {len(gage_ids)}\n")
    return gage_ids


def get_gage_ids_from_csv(
    gages_file: str | Path,
    id_column: str = "gage_id",
) -> list[str]:
    """Read unique gage IDs from a CSV file while preserving leading zeros."""
    path = Path(gages_file).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Gage CSV file does not exist: {path}")

    dataframe = pd.read_csv(path, dtype=str)
    if id_column not in dataframe.columns:
        available = ", ".join(str(column) for column in dataframe.columns)
        raise ValueError(
            f"Gage CSV column '{id_column}' was not found in {path}. "
            f"Available columns: {available or '(none)'}"
        )

    values = dataframe[id_column]
    if values.isna().any():
        rows = [str(index + 2) for index in values[values.isna()].index]
        raise ValueError(
            f"Gage CSV column '{id_column}' contains empty values on line(s): "
            f"{', '.join(rows)}"
        )

    gage_ids = []
    seen = set()
    for value in values:
        gage_id = value.strip()
        if not gage_id:
            raise ValueError(
                f"Gage CSV column '{id_column}' contains a blank gage ID"
            )
        if gage_id not in seen:
            seen.add(gage_id)
            gage_ids.append(gage_id)

    if not gage_ids:
        raise ValueError(f"No gage IDs were found in {path}")

    print(f"[INFO] Read {len(gage_ids)} unique gage IDs from {path}.")
    return gage_ids


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Download USGS instantaneous streamflow observations and write "
            "one hourly CSV file per gage."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  # Read gages from a CSV file
  python utils/python/download_usgs_streamflow.py \\
    --gages-file gages.csv --id-column gage_id \\
    --start "2015-10-01 00:00:00" --end "2022-09-30 23:00:00" \\
    --output-dir observations/streamflow

  # Provide gages directly
  python utils/python/download_usgs_streamflow.py \\
    --gages 01109403 08070500 \\
    --start "2015-10-01 00:00:00" --end "2022-09-30 23:00:00" \\
    --output-dir observations/streamflow

  # Discover gages from geopackage filenames
  python utils/python/download_usgs_streamflow.py \\
    --gpkg-pattern "/path/to/inputs/*/hydrofabric/*.gpkg" \\
    --start "2015-10-01 00:00:00" --end "2022-09-30 23:00:00" \\
    --output-dir observations/streamflow

  # Choose the series for a gage whose discharge series overlap; the failed
  # download lists the IDs, and --skip-existing keeps the gages already saved
  python utils/python/download_usgs_streamflow.py \\
    --gages-file gages.csv --id-column gage_id --time-series-id <ID> \\
    --start "2015-10-01 00:00:00" --end "2022-09-30 23:00:00" \\
    --output-dir observations/streamflow --skip-existing
""",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--gages",
        nargs="+",
        metavar="GAGE_ID",
        help="One or more USGS gage IDs.",
    )
    source.add_argument(
        "--gages-file",
        type=Path,
        help="CSV file containing USGS gage IDs.",
    )
    source.add_argument(
        "--gpkg-pattern",
        help='Glob pattern for geopackages, such as "/path/*/hydrofabric/*.gpkg".',
    )
    parser.add_argument(
        "--id-column",
        default="gage_id",
        help="Gage ID column in --gages-file (default: gage_id).",
    )
    parser.add_argument("--start", required=True, help="Download start time.")
    parser.add_argument("--end", required=True, help="Download end time.")
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
        help="Directory for generated streamflow CSV files.",
    )
    parser.add_argument(
        "--no-aggregate",
        action="store_false",
        dest="aggregate",
        help="Keep top-of-hour values instead of hourly averages.",
    )
    parser.add_argument(
        "--time-series-id",
        dest="time_series_ids",
        nargs="+",
        action="extend",
        default=[],
        metavar="ID",
        help=(
            "USGS time series to use for a gage whose discharge series overlap; "
            "the download lists the IDs. Gages without an ambiguity ignore it."
        ),
    )
    parser.add_argument(
        "--audit-existing",
        action="store_true",
        help="Audit existing hourly CSV files without downloading them again.",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help=(
            "Download only gages without an hourly CSV file in --output-dir; "
            "audit the rest. Use it to resume after the hourly request limit."
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        choices=(1, 2, 3),
        default=2,
        help="Concurrent gage downloads (default: 2; 1 runs serially).",
    )
    parser.add_argument(
        "--qc-start",
        help="First scored UTC hour; defaults to --start (exclude spin-up here).",
    )
    parser.add_argument(
        "--qc-end",
        help="Last scored UTC hour; a date alone includes its full day. Defaults to --end.",
    )
    parser.add_argument(
        "--min-hourly-coverage",
        type=float,
        default=0.95,
        help="Minimum fraction of scored hours available (default: 0.95).",
    )
    parser.add_argument(
        "--min-water-year-coverage",
        type=float,
        default=0.90,
        help="Minimum hourly coverage in every scored water year (default: 0.90).",
    )
    parser.add_argument(
        "--max-gap-hours",
        type=int,
        default=720,
        help="Maximum consecutive missing scored hours (default: 720, or 30 days).",
    )
    parser.add_argument(
        "--qc-summary",
        type=Path,
        help="QC CSV path; defaults to <output-dir>/hourly_streamflow_qc.csv.",
    )
    parser.set_defaults(aggregate=True)
    return parser.parse_args()


def resolve_gage_ids(args: argparse.Namespace) -> list[str]:
    if args.gages:
        return list(dict.fromkeys(str(gage_id).strip() for gage_id in args.gages))
    if args.gages_file:
        return get_gage_ids_from_csv(args.gages_file, args.id_column)

    gage_ids = get_gage_ids_from_gpkgs(args.gpkg_pattern)
    if not gage_ids:
        raise FileNotFoundError(
            f"No geopackages matched --gpkg-pattern: {args.gpkg_pattern}"
        )
    return gage_ids


def _qc_time(value: str, *, end: bool = False) -> pd.Timestamp:
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid QC timestamp: {value!r}") from exc
    if pd.isna(timestamp):
        raise ValueError(f"Invalid QC timestamp: {value!r}")
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    if end and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value).strip()):
        timestamp += pd.Timedelta(hours=23)
    return timestamp


def audit_hourly_streamflow(
    path: Path,
    gage_id: str,
    qc_start: str,
    qc_end: str,
    min_hourly_coverage: float = 0.95,
    min_water_year_coverage: float = 0.90,
    max_gap_hours: int = 720,
) -> dict[str, object]:
    """Assess complete UTC hours in the scored interval, grouped by water year."""
    start = _qc_time(qc_start).ceil("h")
    end = _qc_time(qc_end, end=True).floor("h")
    if start > end:
        raise ValueError("QC end must be on or after QC start")
    if not 0 <= min_hourly_coverage <= 1 or not 0 <= min_water_year_coverage <= 1:
        raise ValueError("QC coverage thresholds must be between 0 and 1")
    if max_gap_hours < 0:
        raise ValueError("--max-gap-hours must be nonnegative")

    result: dict[str, object] = {
        "gage_id": gage_id,
        "qc_start": start.isoformat(),
        "qc_end": end.isoformat(),
        "file_exists": path.is_file(),
        "expected_hours": 0,
        "available_hours": 0,
        "overall_hourly_coverage": 0.0,
        "minimum_water_year_coverage": 0.0,
        "failed_water_years": "",
        "water_year_coverage": "",
        "longest_gap_hours": 0,
        "longest_gap_start": "",
        "longest_gap_end": "",
        "passes_hourly_qc": False,
        "exclusion_reasons": "",
    }
    if not path.is_file():
        result["exclusion_reasons"] = "missing_hourly_file"
        return result

    try:
        frame = pd.read_csv(path, usecols=["value_time", "value"])
    except (OSError, ValueError, pd.errors.ParserError):
        result["exclusion_reasons"] = "unreadable_hourly_file"
        return result
    times = pd.to_datetime(frame["value_time"], utc=True, errors="coerce")
    if times.isna().any():
        result["exclusion_reasons"] = "invalid_timestamps"
        return result
    times = times.dt.tz_localize(None)
    if times.duplicated().any():
        result["exclusion_reasons"] = "duplicate_timestamps"
        return result

    values = pd.to_numeric(frame["value"], errors="coerce")
    series = pd.Series(values.to_numpy(), index=pd.DatetimeIndex(times))
    hours = pd.date_range(start, end, freq="h")
    available = np.isfinite(series.reindex(hours).to_numpy(dtype=float))
    expected = len(hours)
    total_coverage = float(available.mean())
    water_years = hours.year + (hours.month >= 10)
    yearly = pd.DataFrame({"water_year": water_years, "available": available})
    yearly_coverage = yearly.groupby("water_year", sort=True)["available"].mean()
    failed_years = yearly_coverage[yearly_coverage < min_water_year_coverage].index.tolist()

    missing_positions = np.flatnonzero(~available)
    if len(missing_positions):
        breaks = np.flatnonzero(np.diff(missing_positions) != 1) + 1
        runs = np.split(missing_positions, breaks)
        longest = max(runs, key=len)
        result["longest_gap_hours"] = len(longest)
        result["longest_gap_start"] = hours[longest[0]].isoformat()
        result["longest_gap_end"] = hours[longest[-1]].isoformat()

    reasons = []
    if total_coverage < min_hourly_coverage:
        reasons.append("overall_coverage")
    if failed_years:
        reasons.append("water_year_coverage")
    if result["longest_gap_hours"] > max_gap_hours:
        reasons.append("longest_gap")

    result.update(
        expected_hours=expected,
        available_hours=int(available.sum()),
        overall_hourly_coverage=total_coverage,
        minimum_water_year_coverage=float(yearly_coverage.min()),
        failed_water_years=";".join(map(str, failed_years)),
        water_year_coverage=";".join(
            f"{year}:{coverage:.4f}" for year, coverage in yearly_coverage.items()
        ),
        passes_hourly_qc=not reasons,
        exclusion_reasons=";".join(reasons),
    )
    return result


def fetch_and_save_hourly_usgs_data(service,
                                    gage_id,
                                    start,
                                    end,
                                    cfs_to_cms=0.028316847,
                                    output_dir=".",
                                    aggregate=True,
                                    access_problems=None,
                                    time_series_ids=(),
                                    ambiguous_gages=None,
                                    ) -> bool:
    """
    Fetches 15-min USGS streamflow data for a given gage ID, filters to hourly values,
    converts units, and saves to CSV.

    Parameters:
        service:          USGS data service client (e.g., from dataretrieval or ulmo)
        gage_id:          str, USGS site ID (e.g., '10011500')
        start:            str or datetime, start date (e.g., '2015-10-01 00:00:00')
        end:              str or datetime, end date (e.g., '2015-11-01 00:00:00')
        cfs_to_cms:       float, conversion factor from ft3/s to m3/s
        output_dir:       str, directory to save the CSV file in
        access_problems:  list collecting USGS API key or request-limit guidance;
                          when omitted, the guidance is printed here
        time_series_ids:  USGS time series chosen for gages whose series overlap
        ambiguous_gages:  list collecting gages whose series overlap
    """
    try:
        # Fetch data
        observations_data = service.get(
            sites=gage_id,
            startDT=start,
            endDT=end,
            time_series_ids=time_series_ids,
        )

        if observations_data.empty:
            print(f"[WARNING] No data returned for site {gage_id}")
            return False

        # Parse datetime and convert units
        observations_data['value_time'] = pd.to_datetime(observations_data['value_time'])
        observations_data['value'] = observations_data['value'] * cfs_to_cms

        if (aggregate):
            # Set datetime as index for resampling
            observations_data = observations_data.set_index('value_time')

            # Aggregate to hourly averages, label by end of hour (averaging period)
            hourly = (
                observations_data['value']
                .resample('1h', label='right', closed='left')
                .mean()
            )

            # Keep a complete hourly time axis so missing observation hours
            # remain explicit as NaN instead of being silently dropped. The
            # calibration/scoring plugin can then ignore paired sim/obs rows
            # where obs is NaN, while we still know how many observation hours
            # were unavailable.
            start_hour = pd.Timestamp(start).ceil('h')
            end_hour = pd.Timestamp(end).floor('h')
            full_hours = pd.date_range(start=start_hour, end=end_hour, freq='1h')

            hourly = hourly.reindex(full_hours)
            hourly.index.name = 'value_time'

            missing_count = int(hourly.isna().sum())
            total_count = int(hourly.shape[0])
            available_count = total_count - missing_count
            coverage_pct = (
                100.0 * available_count / total_count if total_count else 0.0
            )
            print(
                f"[INFO] Gage {gage_id}: hourly coverage={coverage_pct:.2f}% "
                f"({available_count}/{total_count} hours available; "
                f"{missing_count} missing)"
            )

            if missing_count > 0:
                missing_times = hourly[hourly.isna()].index
                missing_frame = pd.DataFrame({"missing_time": missing_times})
                missing_frame["gap_id"] = (
                    missing_frame["missing_time"]
                    .diff()
                    .ne(pd.Timedelta(hours=1))
                    .cumsum()
                )
                gaps = missing_frame.groupby("gap_id")["missing_time"].agg(
                    start="min",
                    end="max",
                    hours="size",
                )
                longest_gap = gaps.loc[gaps["hours"].idxmax()]
                longest_hours = int(longest_gap["hours"])
                longest_days = longest_hours / 24.0
                print(
                    f"[WARNING] Gage {gage_id}: missing observations occur "
                    f"in {len(gaps)} separate gap(s); earliest missing="
                    f"{missing_times.min()}, latest missing={missing_times.max()}; "
                    f"longest continuous gap={longest_hours} hours "
                    f"({longest_days:.1f} days), from {longest_gap['start']} "
                    f"to {longest_gap['end']}"
                )

            hourly_df = hourly.rename('value').reset_index()
        else:
            hourly_only = observations_data[
                (observations_data['value_time'].dt.minute == 0) &
                (observations_data['value_time'].dt.second == 0)
            ]

            # Select only value_time and value
            hourly_df = hourly_only[['value_time', 'value']].copy()


        # Save to file
        output_path = f"{output_dir}/gage_{gage_id}_hourly_streamflow.csv"
        hourly_df.to_csv(output_path, index=False)
        print(f"[INFO] Saved hourly data for gage {gage_id} to {output_path}")
        return True

    except SeriesSelectionError as e:
        print(
            f"[ERROR] {e}\n[ERROR] Choose one for gage {gage_id} with "
            "--time-series-id <ID> and run again with --skip-existing."
        )
        if ambiguous_gages is not None:
            ambiguous_gages.append(gage_id)
        return False

    except Exception as e:
        print(f"[ERROR] Failed to fetch/process data for gage {gage_id}: {e}")
        guidance = access_guidance(e)
        if guidance is not None:
            if access_problems is None:
                print(f"[ERROR] {guidance}\n{RESUME_HINT}")
            else:
                access_problems.append(guidance)
        return False


# ============================================================
# STEP 4: Loop over all discovered gages
# ============================================================
def get_usgs_data_driver(
    gage_ids: list[str],
    output_dir: str | Path,
    start: str,
    end: str,
    aggregate: bool = True,
    *,
    audit_existing: bool = False,
    skip_existing: bool = False,
    qc_start: str | None = None,
    qc_end: str | None = None,
    min_hourly_coverage: float = 0.95,
    min_water_year_coverage: float = 0.90,
    max_gap_hours: int = 720,
    qc_summary: str | Path | None = None,
    workers: int = 2,
    time_series_ids: list[str] | tuple[str, ...] = (),
):
    """
    Download hourly streamflow data for each supplied USGS gage ID.

    Parameters
    ----------
    gage_ids : list[str]
        USGS gage IDs to download.
    output_dir : str
        Output directory for CSV files.
    start, end : str
        Date range for download.
    aggregate : bool, optional
        If True, resample to hourly mean. If False, keep top-of-hour values.
    time_series_ids : list[str], optional
        USGS time series to use for gages whose discharge series overlap.
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    if not gage_ids:
        raise ValueError("At least one gage ID must be provided")
    print(f"[INFO] Processing {len(gage_ids)} gage IDs.")

    qc_start = qc_start or start
    qc_end = qc_end or end
    # Validate settings even when no gage file is present.
    if _qc_time(qc_start).ceil("h") > _qc_time(qc_end, end=True).floor("h"):
        raise ValueError("QC end must be on or after QC start")
    if not 0 <= min_hourly_coverage <= 1 or not 0 <= min_water_year_coverage <= 1:
        raise ValueError("QC coverage thresholds must be between 0 and 1")
    if max_gap_hours < 0:
        raise ValueError("--max-gap-hours must be nonnegative")
    if workers not in (1, 2, 3):
        raise ValueError("--workers must be 1, 2, or 3")

    if not audit_existing and not os.environ.get("API_USGS_PAT", "").strip():
        print(
            "[WARN] No USGS API key is set in API_USGS_PAT. Without one, USGS "
            "allows only a few requests per hour, and downloads stop when the "
            "limit is reached.\n" + API_KEY_SETUP
        )

    failed_gages = []
    not_attempted = []
    qc_rows = []
    output_dir = Path(output_dir)
    # Once USGS refuses the key or the hourly limit is reached, every further
    # request fails the same way; stop requesting and report once.
    access_problems: list[str] = []
    access_lock = threading.Lock()
    reported = []
    ambiguous_gages: list[str] = []

    def process_gage(gage_id: str) -> tuple[str, bool, dict[str, object]]:
        success = True
        attempted = True
        output_path = output_dir / f"gage_{gage_id}_hourly_streamflow.csv"
        if skip_existing and not audit_existing and output_path.is_file():
            print(f"[INFO] Gage {gage_id}: keeping existing {output_path} (--skip-existing)")
        elif not audit_existing and access_problems:
            success = False
            attempted = False
        elif not audit_existing:
            with USGSWaterDataService() as service:
                success = fetch_and_save_hourly_usgs_data(
                    service=service,
                    gage_id=gage_id,
                    start=start,
                    end=end,
                    output_dir=output_dir,
                    aggregate=aggregate,
                    access_problems=access_problems,
                    time_series_ids=time_series_ids,
                    ambiguous_gages=ambiguous_gages,
                )
            with access_lock:
                if access_problems and not reported:
                    reported.append(True)
                    reason = access_problems[0].splitlines()[0]
                    print(
                        f"[ERROR] {reason}\n"
                        "[ERROR] Stopping further USGS requests; how to fix this is "
                        "shown at the end."
                    )
        qc = audit_hourly_streamflow(
            output_path,
            gage_id,
            qc_start,
            qc_end,
            min_hourly_coverage,
            min_water_year_coverage,
            max_gap_hours,
        )
        if not success:
            qc["passes_hourly_qc"] = False
            if gage_id in ambiguous_gages:
                qc["exclusion_reasons"] = "overlapping_time_series"
            else:
                qc["exclusion_reasons"] = (
                    "download_failed" if attempted else "download_not_attempted"
                )
        return gage_id, success, qc

    def record_result(result: tuple[str, bool, dict[str, object]]) -> None:
        gage_id, success, qc = result
        if not success and qc["exclusion_reasons"] == "download_not_attempted":
            not_attempted.append(gage_id)
        elif not success:
            failed_gages.append(gage_id)
        qc_rows.append(qc)
        status = "PASS" if qc["passes_hourly_qc"] else "FAIL"
        print(
            f"[QC {status}] Gage {gage_id}: "
            f"coverage={qc['overall_hourly_coverage']:.2%}, "
            f"minimum water-year coverage={qc['minimum_water_year_coverage']:.2%}, "
            f"longest scored gap={qc['longest_gap_hours']} hours; "
            f"reasons={qc['exclusion_reasons'] or 'none'}"
        )

    if audit_existing or workers == 1 or len(gage_ids) == 1:
        for gage_id in gage_ids:
            record_result(process_gage(gage_id))
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for result in executor.map(process_gage, gage_ids):
                record_result(result)

    summary_path = Path(qc_summary) if qc_summary else output_dir / "hourly_streamflow_qc.csv"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(qc_rows).to_csv(summary_path, index=False)
    print(f"[INFO] Saved hourly QC for {len(qc_rows)} gages to {summary_path}")
    excluded_path = summary_path.with_name("excluded_hourly_gages.csv")
    excluded = pd.DataFrame(
        [
            {"STAID": row["gage_id"], "exclusion_reasons": row["exclusion_reasons"]}
            for row in qc_rows
            if not row["passes_hourly_qc"]
        ],
        columns=["STAID", "exclusion_reasons"],
    )
    excluded.to_csv(excluded_path, index=False)
    print(f"[INFO] Saved {len(excluded)} hourly QC exclusions to {excluded_path}")

    if access_problems:
        print(f"[ERROR] {access_problems[0]}")
        if not_attempted:
            print(
                f"[ERROR] Not downloaded because of this: {len(not_attempted)} gage(s): "
                + ", ".join(not_attempted)
            )
        print(f"[ERROR] {RESUME_HINT}")
    if ambiguous_gages:
        print(
            "[ERROR] Overlapping discharge series, listed above with their IDs: "
            + ", ".join(sorted(ambiguous_gages))
            + ". Choose one series for each with --time-series-id and run again "
            "with --skip-existing."
        )
    if failed_gages or not_attempted:
        message = "USGS streamflow download failed for gage(s): " + ", ".join(
            failed_gages + not_attempted
        )
        if access_problems:
            message += f"\n{access_problems[0]}\n{RESUME_HINT}"
        raise RuntimeError(message)

    passed = sum(bool(row["passes_hourly_qc"]) for row in qc_rows)
    print(
        f"Hourly QC complete: {passed}/{len(qc_rows)} gages passed; "
        f"exclude the other {len(qc_rows) - passed} before calibration.",
        flush=True,
    )


# ============================================================
if __name__ == "__main__":
    args = parse_args()
    try:
        get_usgs_data_driver(
            gage_ids=resolve_gage_ids(args),
            output_dir=args.output_dir,
            start=args.start,
            end=args.end,
            aggregate=args.aggregate,
            audit_existing=args.audit_existing,
            skip_existing=args.skip_existing,
            qc_start=args.qc_start,
            qc_end=args.qc_end,
            min_hourly_coverage=args.min_hourly_coverage,
            min_water_year_coverage=args.min_water_year_coverage,
            max_gap_hours=args.max_gap_hours,
            qc_summary=args.qc_summary,
            workers=args.workers,
            time_series_ids=args.time_series_ids,
        )
    except RuntimeError as error:
        # The details and how to fix them were printed above.
        print(f"[ERROR] {str(error).splitlines()[0]}", file=sys.stderr)
        sys.exit(1)
