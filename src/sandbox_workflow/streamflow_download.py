"""``sandbox download usgs_streamflow``: a project's streamflow, from its configuration.

The gages, the period, and the folder come from the configuration: the gages
the simulation runs, the time from the first start (spinup included) to the
last end of its simulation periods, and the folder of
``observations.streamflow.path``. They are shown and confirmed before anything
is downloaded. ``utils/python/download_usgs_streamflow.py`` does the download;
run it directly for another period or folder.
"""
from __future__ import annotations

import fnmatch
import glob
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from sandbox_workflow import network_check
from sandbox_workflow.gages import load_general_gages, resolve_step_gages
from sandbox_workflow.launcher_files import LAUNCHER_BLOCK, as_sandbox_config
from sandbox_workflow.time_windows import (
    normalize_simulation_tasks,
    parse_timestamp,
    resolve_time_period,
    resolve_validation_periods,
)

SCRIPT = Path("utils") / "python" / "download_usgs_streamflow.py"
# What the script writes, and how the observations block must describe it.
FILE_NAME = "gage_{gage_id}_hourly_streamflow.csv"
COLUMNS = {"time_column": "value_time", "value_column": "value"}
UNITS = ("m3/s", "m3/sec")
# USGS limits requests; the script allows no more downloads at a time.
MAX_JOBS = 3
DEFAULT_JOBS = 2

EXAMPLE_BLOCK = """\
observations:
  streamflow:
    layout: point
    path: "observations/streamflow/*<gage_id>*.csv"
    time_column: value_time
    value_column: value
    units: "m3/s"\
"""


@dataclass(frozen=True)
class StreamflowPlan:
    """What to download, from one configuration."""

    config_file: Path
    gage_ids: tuple[str, ...]
    gage_source: tuple[str, ...]  # the script's options for the same gages
    periods: tuple[tuple[str, str, str], ...]  # name, start, end
    start: str
    end: str
    output_dir: Path

    def existing(self) -> list[str]:
        """The gages that already have a file in the output folder."""
        return [
            gage_id
            for gage_id in self.gage_ids
            if (self.output_dir / FILE_NAME.format(gage_id=gage_id)).is_file()
        ]


def load_plan(config_file: Path) -> StreamflowPlan:
    """Read the gages, period, and folder; raise ValueError when one is unusable.

    A Sandbox Launcher configuration may have any number of formulations.
    """
    config_file = Path(config_file)
    if not config_file.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_file}")
    with config_file.open() as file:
        raw = yaml.safe_load(file)
    if not isinstance(raw, dict):
        raise ValueError(f"{config_file} is not a Sandbox configuration")
    folder = config_file.resolve().parent
    config = as_sandbox_config(raw, folder)

    gage_ids, gage_source = _gages(config)
    periods = _periods(config, raw.get(LAUNCHER_BLOCK) or {}, folder)
    return StreamflowPlan(
        config_file=config_file,
        gage_ids=gage_ids,
        gage_source=gage_source,
        periods=periods,
        start=min(start for _, start, _ in periods),
        end=max(end for _, _, end in periods),
        output_dir=_output_dir(config, gage_ids),
    )


def _gages(config: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    project = load_general_gages(config)
    selected = resolve_step_gages(
        project_gages=project,
        step_value=(config.get("simulation") or {}).get("gages"),
        field_name="simulation.gages",
    )
    gage_ids = tuple(dict.fromkeys(gage_id.strip() for gage_id in selected))
    if not gage_ids:
        raise ValueError("the configuration selects no gages")
    general = config["general"]["gages"]
    if str(general.get("option")).lower() == "file" and set(selected) == set(project):
        source = general["file"]
        return gage_ids, (
            "--gages-file", str(source["path"]),
            "--id-column", str(source.get("column", "gage_id")),
        )
    return gage_ids, ("--gages", *gage_ids)


def _periods(config: dict, launcher: dict, folder: Path) -> tuple[tuple[str, str, str], ...]:
    simulation = config.get("simulation")
    tasks = normalize_simulation_tasks(simulation)
    times = simulation.get("time")
    if not isinstance(times, dict):
        raise ValueError("simulation.time must define the simulation periods")

    found = []
    if "control" in tasks:
        found.append(_period("control", times.get("control"), "simulation.time.control"))
    if "calibration" in tasks or "restart" in tasks:
        scenarios = launcher.get("calibration_scenarios")
        if scenarios:
            # Every scenario's years are within this period.
            period = scenarios.get("period") if isinstance(scenarios, dict) else None
            name = "launcher.calibration_scenarios.period"
        else:
            period, name = times.get("calibration"), "simulation.time.calibration"
        found.append(_period("calibration", period, name))
    if "validation" in tasks:
        for period in resolve_validation_periods(times, config_dir=folder):
            window = period["simulation_time"]
            found.append((str(period["name"]), window["start_time"], window["end_time"]))
    return tuple(found)


def _period(label: str, period, name: str) -> tuple[str, str, str]:
    if period is None:
        raise ValueError(f"{name} is required")
    window = resolve_time_period(period, name, allow_selected_years=True)["simulation_time"]
    return label, window["start_time"], window["end_time"]


def _output_dir(config: dict, gage_ids: tuple[str, ...]) -> Path:
    settings = (config.get("observations") or {}).get("streamflow")
    if not settings:
        raise ValueError(
            "observations.streamflow is not set, so there is no folder to download to.\n"
            "Calibration then downloads each gage's streamflow itself. To download it\n"
            "ahead of time, add this to the configuration:\n\n" + EXAMPLE_BLOCK
        )
    template = str(settings.get("path") or "").replace("<variable>", "streamflow")
    if not template:
        raise ValueError("observations.streamflow.path must be provided")
    path = Path(os.path.expandvars(os.path.expanduser(template)))
    folder = path.parent
    if glob.has_magic(str(folder)) or "<gage_id>" in str(folder):
        raise ValueError(
            f"observations.streamflow.path has <gage_id> or a wildcard in its folder: {path}\n"
            "The files of every gage go to one folder; use a path such as\n"
            '"observations/streamflow/*<gage_id>*.csv".'
        )
    for gage_id in gage_ids:
        name = FILE_NAME.format(gage_id=gage_id)
        if not fnmatch.fnmatchcase(name, path.name.replace("<gage_id>", gage_id)):
            raise ValueError(
                f"observations.streamflow.path would not find the downloaded file {name}:\n"
                f"  {path}\n"
                'End it with "*<gage_id>*.csv" to read the files this command writes.'
            )
    wrong = [
        f"{key}: {settings.get(key)} (the files have {value})"
        for key, value in COLUMNS.items()
        if settings.get(key) != value
    ]
    if settings.get("units") not in UNITS:
        wrong.append(f"units: {settings.get('units')} (the files are in m3/s)")
    if wrong:
        raise ValueError(
            "observations.streamflow does not describe the files this command writes:\n  "
            + "\n  ".join(wrong)
        )
    return folder


def script_command(plan: StreamflowPlan) -> str:
    """The same download with the script, to edit for another period or folder."""
    lines = [
        f"python {SCRIPT}",
        shlex.join(plan.gage_source),
        f'--start "{plan.start}" --end "{plan.end}"',
        f"--output-dir {shlex.quote(str(plan.output_dir))}",
    ]
    return " \\\n    ".join(lines)


def describe(plan: StreamflowPlan, *, jobs: int, skip_existing: bool) -> str:
    shown = ", ".join(plan.gage_ids[:10])
    if len(plan.gage_ids) > 10:
        shown += f", ... and {len(plan.gage_ids) - 10} more"
    lines = [
        "USGS streamflow to download",
        f"  Configuration : {plan.config_file}",
        f"  Gages         : {len(plan.gage_ids)} ({shown})",
        f"  Start         : {plan.start} UTC",
        f"  End           : {plan.end} UTC",
        "  Covers        : "
        + "\n                  ".join(
            f"{name}, {start} to {end}, spinup included" for name, start, end in plan.periods
        ),
        f"  Output folder : {plan.output_dir}",
        f"  At a time     : {min(jobs, len(plan.gage_ids))} gage(s)",
    ]
    existing = plan.existing()
    if existing:
        action = "kept (--skip-existing)" if skip_existing else "replaced; add --skip-existing to keep them"
        lines.append(f"  Existing files: {len(existing)} gage(s), {action}")
    if not os.environ.get("API_USGS_PAT", "").strip():
        lines.append("  USGS API key  : not set (API_USGS_PAT); USGS allows only a few requests per hour")
    return "\n".join(lines)


def confirmed() -> bool:
    try:
        answer = input("Are the period and the output folder right? Download now? [y/N] ")
    except EOFError:
        print()
        return False
    return answer.strip().lower() in {"y", "yes"}


def download(
    config_file: Path,
    sandbox_dir: Path,
    *,
    jobs: int = DEFAULT_JOBS,
    skip_existing: bool = False,
    time_series_ids: tuple[str, ...] = (),
    assume_yes: bool = False,
) -> int:
    """Show what a configuration needs, ask, and download it."""
    try:
        plan = load_plan(config_file)
    except (OSError, TypeError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(describe(plan, jobs=jobs, skip_existing=skip_existing))
    if parse_timestamp(plan.end, "end") > parse_timestamp("now", "now"):
        print("WARNING: the period ends in the future; those hours will be missing.")
    print()
    if not assume_yes:
        if not sys.stdin.isatty():
            print(
                "ERROR: This needs your confirmation, and there is no terminal to ask in. "
                "Check the settings above, then add --yes.",
                file=sys.stderr,
            )
            return 1
        if not confirmed():
            print(
                "Nothing was downloaded. Change simulation.time or observations.streamflow.path "
                "in the\nconfiguration, or download another period or to another folder with:\n\n"
                f"  {script_command(plan)}"
            )
            return 1

    problem = None
    if os.environ.get(network_check.SKIP_ENV, "").strip() in {"", "0"}:
        problem = network_check.unreachable_reason(network_check.USGS_WATER_DATA)
    if problem:
        print(
            f"ERROR: Cannot reach {network_check.USGS_WATER_DATA}: {problem}\n"
            "HPC compute nodes usually have no internet access; use a login node.",
            file=sys.stderr,
        )
        return 1

    command = [
        sys.executable, str(Path(sandbox_dir) / SCRIPT),
        "--gages", *plan.gage_ids,
        "--start", plan.start,
        "--end", plan.end,
        "--output-dir", str(plan.output_dir),
        "--workers", str(jobs),
    ]
    if skip_existing:
        command.append("--skip-existing")
    if time_series_ids:
        command.extend(["--time-series-id", *time_series_ids])
    sys.stdout.flush()
    return subprocess.run(command, check=False).returncode
