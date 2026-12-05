"""Run ``sandbox --subset`` or ``sandbox --forc`` for many gages in parallel.

``sandbox --subset --jobs N`` and ``sandbox --forc --jobs N`` call
:func:`run_batch`, which runs one serial ``sandbox --<step> --gage <id>``
command per gage, at most N at a time. Results are recorded in
``<general.input_dir>/sandbox_status.json`` so that ``--resume`` can skip gages
that already succeeded. Both steps download data, so run them on a node with
internet access (an interactive or login node), not in a batch job on a compute
node.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from sandbox_workflow import network_check
from sandbox_workflow.gages import load_general_gages, resolve_step_gages

STEP_BLOCK = {
    "subset": "subsetting",
    "forc": "forcings",
}

STATUS_BLOCK = {
    "subset": "subset",
    "forc": "forcing",
}


def validate_slurm_allocation(jobs: int, allow_oversubscribe: bool) -> None:
    cpus_per_task = os.environ.get("SLURM_CPUS_PER_TASK")
    if not cpus_per_task:
        return

    try:
        allocated_cpus = int(cpus_per_task)
    except ValueError:
        return

    if jobs <= allocated_cpus or allow_oversubscribe:
        return

    raise ValueError(
        f"--jobs {jobs} would run more simultaneous gages than the "
        f"allocated SLURM_CPUS_PER_TASK={allocated_cpus}. "
        "Request more CPUs (for example salloc --cpus-per-task), lower "
        "--jobs, or pass --allow-oversubscribe."
    )


def load_gages(config_path: Path, step: str) -> list[str]:
    with config_path.open("r") as file:
        config = yaml.safe_load(file)

    project_gages = load_general_gages(config)
    block_name = STEP_BLOCK[step]
    step_block = config.get(block_name) or {}
    return resolve_step_gages(
        project_gages=project_gages,
        step_value=step_block.get("gages"),
        field_name=f"{block_name}.gages",
    )


def duplicate_gages(gages: list[str]) -> list[str]:
    return sorted(gage_id for gage_id, count in Counter(gages).items() if count > 1)


def load_status(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "subset": {}, "forcing": {}}

    with path.open("r") as file:
        status = json.load(file)
    if not isinstance(status, dict):
        raise ValueError(f"Status file must contain a JSON object: {path}")

    status.setdefault("version", 1)
    status.setdefault("subset", {})
    status.setdefault("forcing", {})
    return status


def save_status(path: Path, status: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w") as file:
        json.dump(status, file, indent=2, sort_keys=True)
        file.write("\n")
    os.replace(temporary, path)


def set_gage_status(
    status: dict,
    step: str,
    gage_id: str,
    state: str,
    *,
    returncode: int | None = None,
) -> None:
    record = {
        "status": state,
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    if returncode is not None:
        record["returncode"] = returncode
    status[STATUS_BLOCK[step]][gage_id] = record


def pending_gages(
    status: dict,
    step: str,
    gages: list[str],
    resume: bool,
) -> tuple[list[str], list[str]]:
    if not resume:
        return list(gages), []

    step_status = status[STATUS_BLOCK[step]]
    completed = [
        gage_id
        for gage_id in gages
        if (step_status.get(gage_id) or {}).get("status") == "success"
    ]
    completed_set = set(completed)
    pending = [gage_id for gage_id in gages if gage_id not in completed_set]
    return pending, completed


def subset_domain_warning(config: dict, step: str, gage_count: int) -> str | None:
    """Warn when a local-hydrofabric batch will query USGS for every gage."""
    if step != "subset" or gage_count < 2:
        return None

    general = config.get("general") or {}
    hydrofabric = (config.get("subsetting") or {}).get("hydrofabric") or {}
    if general.get("domain") or not hydrofabric.get("gpkg_path"):
        return None

    return (
        "general.domain is not set. Sandbox will query USGS metadata "
        f"separately for all {gage_count} selected gages, which can make "
        "parallel subsetting very slow or appear stalled. Set general.domain "
        "to conus, hi, ak, or prvi when all selected gages share one domain."
    )


def run_one(step: str, config: Path, log_dir: Path, gage_id: str) -> tuple[str, int]:
    out_file = log_dir / f"{step}_{gage_id}.out"
    err_file = log_dir / f"{step}_{gage_id}.err"

    command = [
        "sandbox",
        f"--{step}",
        "-i",
        str(config),
        "--gage",
        gage_id,
    ]

    # The batch checked that the data sources can be reached before it started.
    env = {**os.environ, network_check.SKIP_ENV: "1"}
    with out_file.open("w") as stdout, err_file.open("w") as stderr:
        result = subprocess.run(command, stdout=stdout, stderr=stderr, env=env)

    return gage_id, result.returncode


def run_batch(
    step: str,
    config: Path,
    jobs: int,
    *,
    log_dir: Path | None = None,
    resume: bool = False,
    allow_oversubscribe: bool = False,
) -> int:
    """Run one step for every selected gage, ``jobs`` gages at a time.

    Returns 0 when every gage succeeds, 1 when any gage fails, and 2 when the
    batch cannot start.
    """
    config = Path(config)
    if not config.is_file():
        print(f"Configuration file not found: {config}", file=sys.stderr)
        return 2
    if jobs < 1:
        print("--jobs must be a positive integer", file=sys.stderr)
        return 2
    try:
        validate_slurm_allocation(jobs, allow_oversubscribe)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if not shutil.which("sandbox"):
        print(
            "sandbox command not found. Activate the Sandbox environment first.",
            file=sys.stderr,
        )
        return 2

    config = config.resolve()
    try:
        with config.open("r") as file:
            sandbox_config = yaml.safe_load(file)
        gages = load_gages(config, step)
    except Exception as exc:
        print(f"Failed to resolve gages from {config}: {exc}", file=sys.stderr)
        return 2

    if not gages:
        print(f"No gages selected for {step}", file=sys.stderr)
        return 2

    duplicates = duplicate_gages(gages)
    if duplicates:
        print(
            "Duplicate gage IDs cannot be run in parallel: "
            f"{', '.join(duplicates)}. Remove duplicate entries from the config.",
            file=sys.stderr,
        )
        return 2

    input_dir_value = (sandbox_config.get("general") or {}).get("input_dir")
    if not input_dir_value:
        print("general.input_dir must be provided", file=sys.stderr)
        return 2
    status_file = Path(input_dir_value).expanduser() / "sandbox_status.json"
    try:
        status = load_status(status_file)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Failed to read {status_file}: {exc}", file=sys.stderr)
        return 2

    run_gages, completed_gages = pending_gages(
        status,
        step,
        gages,
        resume,
    )

    if log_dir is None:
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        log_dir = Path("logs") / f"{step}_{timestamp}"
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    success_file = log_dir / "success_gages.txt"
    failed_file = log_dir / "failed_gages.txt"
    selected_file = log_dir / "selected_gages.txt"

    success_file.write_text(
        "" if not completed_gages else "\n".join(completed_gages) + "\n"
    )
    failed_file.write_text("")
    selected_file.write_text("\n".join(gages) + "\n")

    total = len(gages)
    workers = min(jobs, len(run_gages)) if run_gages else 0

    warning = subset_domain_warning(sandbox_config, step, total)
    if warning:
        print(f"WARNING: {warning}", file=sys.stderr)

    print(f"Selected             : {total}")
    print(f"Previously completed : {len(completed_gages)}")
    print(f"Remaining            : {len(run_gages)}")
    print(f"Config : {config}")
    print(f"Logs   : {log_dir}")
    print(f"Status : {status_file}")

    if not run_gages:
        print(f"All selected gages have completed the {step} step.")
        return 0

    print(
        f"Running sandbox --{step} with {workers} parallel job(s)."
    )

    for gage_id in run_gages:
        set_gage_status(status, step, gage_id, "pending")
    try:
        save_status(status_file, status)
    except OSError as exc:
        print(f"Failed to write {status_file}: {exc}", file=sys.stderr)
        return 2

    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(run_one, step, config, log_dir, gage): gage
            for gage in run_gages
        }
        for future in concurrent.futures.as_completed(futures):
            gage = futures[future]
            try:
                gage_id, returncode = future.result()
            except Exception as exc:
                failed.append(gage)
                set_gage_status(status, step, gage, "failed")
                save_status(status_file, status)
                with failed_file.open("a") as file:
                    file.write(f"{gage}\n")
                print(f"FAIL  {step} {gage}: {exc}", file=sys.stderr)
                continue

            if returncode == 0:
                set_gage_status(status, step, gage_id, "success")
                save_status(status_file, status)
                with success_file.open("a") as file:
                    file.write(f"{gage_id}\n")
                print(f"DONE  {step} {gage_id}")
            else:
                failed.append(gage_id)
                set_gage_status(
                    status,
                    step,
                    gage_id,
                    "failed",
                    returncode=returncode,
                )
                save_status(status_file, status)
                with failed_file.open("a") as file:
                    file.write(f"{gage_id}\n")
                print(
                    f"FAIL  {step} {gage_id}; "
                    f"see {log_dir / f'{step}_{gage_id}.out'} and "
                    f"{log_dir / f'{step}_{gage_id}.err'}",
                    file=sys.stderr,
                )

    success_count = len(completed_gages) + len(run_gages) - len(failed)
    print("")
    print(f"Completed {step} batch.")
    print(f"  Success: {success_count}")
    print(f"  Failed : {len(failed)}")
    print(f"  Logs   : {log_dir}")

    if failed:
        print("Failed gages:")
        for gage in failed:
            print(gage)
        return 1

    return 0
