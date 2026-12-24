from __future__ import annotations

import argparse
import csv
import copy
import fcntl
import getpass
import json
import math
import multiprocessing
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

LAUNCHER_PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCHER_CONFIG_DIR = REPO_ROOT / "configs" / "launcher"
CAMPAIGN_STATUS_ORDER = (
    "COMPLETED",
    "RUNNING",
    "QUEUED",
    "WILL_BE_REQUEUED",
    "NOT_SUBMITTED",
    "TIMEOUT",
    "OUT_OF_MEMORY",
    "FAILED",
    "CANCELLED",
    "BLOCKED",
)
STATUS_FILTERS = {
    "completed": "COMPLETED",
    "running": "RUNNING",
    "queued": "QUEUED",
    "will_be_requeued": "WILL_BE_REQUEUED",
    "not_submitted": "NOT_SUBMITTED",
    "timeout": "TIMEOUT",
    "out_of_memory": "OUT_OF_MEMORY",
    "failed": "FAILED",
    "cancelled": "CANCELLED",
    "blocked": "BLOCKED",
}
DETAILED_STATUS_ORDER = {
    state: index
    for index, state in enumerate(
        (
            "RUNNING",
            "COMPLETED",
            "FAILED",
            "NOT_SUBMITTED",
            "QUEUED",
            "WILL_BE_REQUEUED",
            "TIMEOUT",
            "OUT_OF_MEMORY",
            "CANCELLED",
            "BLOCKED",
            "UNKNOWN",
        )
    )
}
RESTART_TIME_SAFETY_FACTOR = 1.5
RESTART_TIME_BUFFER_SECONDS = 10 * 60
RESTART_MINIMUM_TIME_SECONDS = 15 * 60
DEFAULT_MAX_FAILED_ATTEMPTS = 2
DEFAULT_COORDINATOR_POLL_SECONDS = 300
DEFAULT_COORDINATOR_RENEW_SECONDS = 600
HARD_FAILURE_STATES = {
    "BOOT_FAIL",
    "DEADLINE",
    "FAILED",
    "NODE_FAIL",
    "OUT_OF_MEMORY",
    "OUT_OF_ME",
    "OOM",
    "SPECIAL_EXIT",
}
from sandbox_workflow import helper
from sandbox_workflow.config_schema import check_launcher_sandbox_config
from sandbox_workflow.config_paths import (  # how sandbox reads paths too
    existing_folder,
    named_folders,
    resolve_config_paths,
    resolve_path,
)
from sandbox_workflow.calibration_config import (
    absolutize_optimizer_settings_file,
    load_calibration_settings,
)
from sandbox_workflow.forcing_files import (
    resolve_netcdf_forcing_pattern,
    select_netcdf_forcing_file,
    select_prepared_forcing_file,
)
from sandbox_workflow.resource_paths import (
    forcing_dir_for_resource,
    find_gpkg_file,
    has_gage_placeholder,
    render_gage_path,
    resource_hydrofabric_dir,
    resource_id,
)
from sandbox_workflow.time_windows import (
    NGEN_TIMESTEP,
    format_timestamp,
    normalize_forcing_time_config,
    normalize_simulation_tasks,
    parse_duration,
    parse_timestamp,
    resolve_time_period,
    start_for_year,
)


# Container runtimes, in the order tried: Apptainer, then SingularityCE.
CONTAINER_RUNTIMES = ("apptainer", "singularity")

# The user's USGS API key, for runs that download observations. It is passed into
# the container as APPTAINERENV_<name>: --env would show it in the process list.
CONTAINER_KEY = "API_USGS_PAT"
MAKE_IMAGE = (
    "Make it from the image of the version you run the launcher from: "
    "apptainer pull --force nextgen-sandbox.sif "
    "docker://ghcr.io/ajkhattak/nextgen-sandbox"
)


@dataclass(frozen=True)
class ContainerSettings:
    """Image and mounts for sandbox-launcher --container."""

    # A .sif file (absolute) or an image URI such as docker://ghcr.io/...
    image: str
    # More host folders the runs read, mounted at the same path.
    bind: tuple[Path, ...] = ()

    @property
    def image_is_file(self) -> bool:
        return "://" not in self.image


@dataclass(frozen=True)
class CalibrationScenario:
    name: str | None
    calibration: dict[str, Any]
    selected_years: tuple[int, ...] = ()

    @property
    def display_name(self) -> str:
        return self.name or "default"


@dataclass(frozen=True)
class LauncherContext:
    launcher_dir: Path
    launcher_config_file: Path
    campaign_name: str
    environment_script: Path | None
    sandbox_cfg: dict[str, Any]
    map_cfg: dict[str, Any]
    output_dir: Path
    input_dir: Path
    metadata_index_dir_name: str
    stages: tuple[str, ...]
    local: dict[str, Any]
    selection_summary: dict[str, int]
    calibration_scenarios: dict[str, tuple[CalibrationScenario, ...]]
    scenario_execution_mode: str
    scenario_order: tuple[str, ...]
    calibration_workers: int
    slurm: dict[str, Any]
    skipped_scenarios: tuple["SkippedScenario", ...] = ()
    container: ContainerSettings | None = None
    # The PSO settings behind calibration_workers; None for DDS. Each gage's
    # configuration names a saved copy, so its job runs with the same values.
    optimizer_settings: dict[str, Any] | None = None

    @property
    def log_dir(self) -> Path:
        return self.output_dir / "logs"


@dataclass(frozen=True)
class ExperimentProgress:
    configured: bool
    current_iteration: int | None = None
    completed_iterations: int | None = None
    objective_value: float | None = None
    checkpoint_file: Path | None = None
    checkpoint_error: str | None = None
    algorithm: str | None = None
    worker_dir: Path | None = None
    # A progress file (best_params.txt, pso_progress.json) that cannot be read.
    progress_error: str | None = None
    # How the launcher rebuilds an unreadable best_params.txt, when it can.
    repair: "ProgressRepair | None" = None
    # Progress taken from another file, worth telling the user.
    progress_note: str | None = None

    @property
    def started(self) -> bool:
        return self.current_iteration is not None

    @property
    def checkpoint_available(self) -> bool:
        return self.checkpoint_file is not None


def parquet_checkpoint_error(path: Path) -> str | None:
    """Return a concise error when a Parquet checkpoint is incomplete."""
    try:
        size = path.stat().st_size
    except OSError as error:
        return f"cannot access {path}: {error}"
    if size == 0:
        return f"{path} is empty (0 bytes)"
    if size < 8:
        return f"{path} is too small to be a valid Parquet file ({size} bytes)"
    try:
        with path.open("rb") as stream:
            header = stream.read(4)
            stream.seek(-4, os.SEEK_END)
            footer = stream.read(4)
    except OSError as error:
        return f"cannot read {path}: {error}"
    if header != b"PAR1" or footer != b"PAR1":
        return f"{path} does not contain a complete Parquet header and footer"
    return None


@dataclass(frozen=True)
class ActiveSlurmJob:
    job_id: str
    name: str
    num_tasks: int
    state: str
    num_cpus: int | None = None
    start_time: float | None = None


@dataclass(frozen=True)
class SlurmJobHistory:
    job_id: str
    name: str
    state: str
    exit_code: str


@dataclass(frozen=True)
class ExperimentRun:
    config_file: Path | None
    slurm_job_id: str | None = None
    allocated_cpus: int | None = None
    deferred: bool = False


@dataclass(frozen=True)
class LauncherCycleResult:
    incomplete: bool
    retry_limited_jobs: tuple[str, ...] = ()
    blocked_jobs: tuple[str, ...] = ()


@dataclass(frozen=True)
class CampaignStatus:
    gage_id: str
    formulation: str
    scenario: str
    state: str
    current_iteration: int | None
    max_iterations: int
    objective_value: float | None
    validation: str
    average_iteration_seconds: float | None
    estimated_remaining_seconds: float | None
    slurm_job_id: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class LauncherRunUnit:
    gage_id: str
    formulation_name: str
    formulation_spec: dict[str, Any]
    scenario: CalibrationScenario


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r") as file:
        data = yaml.load(file, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {path}")
    return data


def command_with_launcher_environment(
    ctx: LauncherContext,
    command: list[str],
) -> list[str]:
    """Run a child command after sourcing the configured runtime profile. A
    container also gets the USGS API key, which may be set in that profile."""
    environment_script = getattr(ctx, "environment_script", None)
    pass_key = ""
    if command[0] in CONTAINER_RUNTIMES:
        pass_key = (
            f'if [ -n "${{{CONTAINER_KEY}:-}}" ]; then '
            f'export "{command[0].upper()}ENV_{CONTAINER_KEY}=${CONTAINER_KEY}"; fi; '
        )
    if environment_script is None:
        if not pass_key:
            return command
        return ["bash", "-c", pass_key + 'exec "$@"', "sandbox-container", *command]
    return [
        "bash",
        "-c",
        'source "$1" || exit $?; shift; ' + pass_key + 'exec "$@"',
        "sandbox-profile",
        str(environment_script),
        *command,
    ]


def container_runtime() -> str:
    """The container command on this computer: apptainer, else singularity."""
    for name in CONTAINER_RUNTIMES:
        if shutil.which(name):
            return name
    raise FileNotFoundError(
        "launcher.container needs Apptainer (or SingularityCE), but neither "
        "apptainer nor singularity was found in PATH. Run `source "
        "./sandbox_activate.sh` from the NextGenSandbox folder in this shell. If "
        "it is still missing, load its module in sandbox_settings.sh (or in "
        "launcher.environment_script)."
    )


def container_data_dir(ctx: LauncherContext) -> Path | None:
    """The host's data folder, used in the container instead of /data, which
    is read-only there. It may not exist yet: see create_container_data_dir."""
    value = os.environ.get("SANDBOX_DATA_DIR")
    return Path(value).expanduser().resolve() if value else None


def container_data_dir_problem(ctx: LauncherContext) -> str | None:
    """Why the data folder is missing and cannot be created, or None."""
    data_dir = container_data_dir(ctx)
    if data_dir is None or os.path.isdir(data_dir):
        return None
    parent = data_dir
    # os.path: a folder that may not be read counts as missing, not an error.
    while not os.path.exists(parent):
        parent = parent.parent
    if os.path.isdir(parent) and os.access(parent, os.W_OK | os.X_OK):
        return None
    return (
        f"SANDBOX_DATA_DIR cannot be created: {data_dir} ({parent} is not a "
        "folder you can write to). Set it in sandbox_settings.sh to a folder "
        "that exists or that you can create."
    )


def create_container_data_dir(ctx: LauncherContext) -> None:
    """Create a missing data folder, as Sandbox does on the host when it first
    downloads data: a container can only mount a folder that exists."""
    data_dir = container_data_dir(ctx)
    if data_dir is None or os.path.isdir(data_dir):
        return
    problem = container_data_dir_problem(ctx)
    if problem is not None:
        raise FileNotFoundError(problem)
    data_dir.mkdir(parents=True, exist_ok=True)
    print(f"[INFO] Created the data folder (SANDBOX_DATA_DIR): {data_dir}")


def pso_start_folder(ctx: LauncherContext) -> Path | None:
    """The folder of initialization.best_path in the PSO settings, if it is a
    full path that exists: the earlier run the swarm starts from."""
    settings = getattr(ctx, "optimizer_settings", None) or {}
    initialization = settings.get("initialization")
    if not isinstance(initialization, dict) or not initialization.get("best_path"):
        return None
    path = Path(str(initialization["best_path"])).expanduser()
    return existing_folder(str(path)) if path.is_absolute() else None


def container_bind_paths(ctx: LauncherContext) -> list[str]:
    """Host folders mounted at the same path, so configuration paths work:
    the campaign's, the data folder, those of the files the configuration
    names (forcing, observations, geopackages, ...) and the PSO settings'
    best_path, and container.bind."""
    folders = [ctx.output_dir, ctx.input_dir, ctx.launcher_dir]
    data_dir = container_data_dir(ctx)
    if data_dir is not None:
        folders.append(data_dir)
    paths = [str(Path(folder).expanduser().resolve()) for folder in folders]
    named = named_folders(getattr(ctx, "sandbox_cfg", None))
    pso_start = pso_start_folder(ctx)
    if pso_start is not None:
        named.append(pso_start)
    for folder in named:
        # Second, the real folder: a link inside a mounted folder leads there.
        for path in (folder, folder.resolve()):
            if not any(path.is_relative_to(mounted) for mounted in paths):
                paths.append(str(path))
                break
    paths.extend(str(folder) for folder in ctx.container.bind)
    for path in paths:
        if "," in path or ":" in path:
            raise ValueError(
                "launcher.container mounts this folder at the same path in the "
                f"container, which needs a path without ',' or ':': {path}"
            )
    return unique_ordered(paths)


def container_temporary_dir() -> str | None:
    """This process's TMPDIR, when the container can use it. Runs with
    outputs.local_routing_output write t-route output there."""
    path = os.environ.get("TMPDIR", "")
    if not path.startswith("/") or "," in path or ":" in path:
        return None
    return path if os.path.isdir(path) and os.access(path, os.W_OK) else None


def container_command(
    ctx: LauncherContext,
    runtime: str,
    args: list[str],
    temporary_dir: str | None = None,
    *,
    program: str = "sandbox",
    bind_paths: list[str] | None = None,
) -> list[str]:
    """``<runtime> run`` of the image's entry point, which loads the Sandbox
    environment, with a clean environment (no host Sandbox, LD_PRELOAD or
    Slurm variables, so the image's own mpirun starts ngen on this node)."""
    command = [runtime, "run", "--cleanenv"]
    data_dir = container_data_dir(ctx)
    if data_dir is not None:
        command.extend(["--env", f"SANDBOX_DATA_DIR={data_dir}"])
    for path in container_bind_paths(ctx) if bind_paths is None else bind_paths:
        command.extend(["--bind", path])
    if temporary_dir is not None:
        command.extend(["--env", f"TMPDIR={temporary_dir}", "--bind", temporary_dir])
    command.extend([ctx.container.image, program, *args])
    return command


def sandbox_command(
    ctx: LauncherContext,
    args: list[str],
    *,
    dryrun: bool = False,
) -> list[str]:
    """A sandbox command: on the host, or in launcher.container's image.
    A dry run only shows the command, so it needs no container runtime."""
    if getattr(ctx, "container", None) is None:
        return ["sandbox", *args]
    if dryrun:
        runtime = next(
            (name for name in CONTAINER_RUNTIMES if shutil.which(name)),
            CONTAINER_RUNTIMES[0],
        )
    else:
        runtime = container_runtime()
        create_container_data_dir(ctx)
    return container_command(ctx, runtime, args, container_temporary_dir())


def container_image_problem(container: ContainerSettings) -> str | None:
    """Why the image file cannot be an Apptainer image, from its first bytes."""
    if not container.image_is_file:
        return None
    try:
        with open(container.image, "rb") as file:
            header = file.read(42)
    except OSError as error:
        return f"launcher.container.image cannot be read: {error}"
    if header[32:41] == b"SIF_MAGIC":
        return None
    what = "is empty" if not header else "is not an Apptainer image file (.sif)"
    return f"launcher.container.image {what}: {container.image}. {MAKE_IMAGE}"


# Where Apptainer keeps the labels of the Docker image it converted. The marks
# separate them from the other output of the image check.
IMAGE_LABELS = "/.singularity.d/labels.json"
LABEL_MARKS = ("<<<image-labels", "image-labels>>>")


def container_image_record_path(ctx: LauncherContext) -> Path:
    return ctx.output_dir / "launcher" / f"{ctx.campaign_name}_container_image.jsonl"


def container_image_id(container: ContainerSettings) -> str | None:
    """The ID that Apptainer gave the image file when it made it."""
    if not container.image_is_file:
        return None
    try:
        with open(container.image, "rb") as file:
            header = file.read(64)
    except OSError:
        return None
    if header[32:41] != b"SIF_MAGIC" or len(header) < 64:
        return None
    return str(uuid.UUID(bytes=header[48:64]))


def split_image_labels(output: str) -> tuple[dict[str, str], str]:
    """The image's labels, and the output of the image check without them."""
    begin, end = LABEL_MARKS
    match = re.search(rf"^{begin}\n(.*?)\n?{end}\n", output, re.DOTALL | re.MULTILINE)
    if match is None:
        return {}, output
    try:
        labels = json.loads(match.group(1))
    except json.JSONDecodeError:
        labels = {}
    return (
        labels if isinstance(labels, dict) else {},
        output[: match.start()] + output[match.end():],
    )


def launcher_commit() -> str | None:
    """The commit of the repository this launcher runs from."""
    try:
        result = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def report_container_image(
    ctx: LauncherContext, labels: dict[str, str], *, record: bool
) -> None:
    """Show which build the image is and, when a campaign starts, add it to the
    campaign's record, so that its results can be reproduced later."""
    prefix = "org.opencontainers.image."
    image = {
        "started_at": datetime.now().astimezone().isoformat(),
        "image": ctx.container.image,
        "image_commit": labels.get(prefix + "revision"),
        "image_version": labels.get(prefix + "version"),
        "image_created": labels.get(prefix + "created"),
        "image_file_id": container_image_id(ctx.container),
        "launcher_commit": launcher_commit(),
    }
    print(f"[INFO] Image commit   : {image['image_commit'] or 'unknown (the image has no commit label)'}")
    print(f"[INFO] Launcher commit: {image['launcher_commit'] or 'unknown'}")
    if not record:
        return
    path = container_image_record_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        lines = path.read_text().splitlines()
        try:
            previous = json.loads(lines[-1]) if lines else {}
        except json.JSONDecodeError:
            previous = {}
        # The commit tells more: another file of the same commit is the same
        # build, pulled again.
        both_have_commit = previous.get("image_commit") and image["image_commit"]
        key = "image_commit" if both_have_commit else "image_file_id"
        if previous.get(key) and previous[key] != image[key]:
            print(
                "[WARNING] The container image is not the one this campaign last "
                "started with. Its results come from both; see "
                f"{path}",
                flush=True,
            )
    with path.open("a") as file:
        file.write(json.dumps(image) + "\n")


def check_container_image(ctx: LauncherContext, *, record: bool = False) -> None:
    """Start the image once and let its own Sandbox check a configuration of
    each formulation, the files the launcher hands to it. This finds an image
    that cannot run here, is not NextGenSandbox's, or is of a version that does
    not know the campaign's settings, before any gage is prepared. ``record``
    adds the image to the campaign's record."""
    if getattr(ctx, "container", None) is None:
        return
    units = {}
    for unit in launcher_run_units(ctx):
        units.setdefault(unit.formulation_name, unit)
    if not units:
        return
    image = ctx.container.image
    print(
        f"[INFO] Checking the container image: {image} "
        "(the first start on a computer can take a minute or more)",
        flush=True,
    )
    with tempfile.TemporaryDirectory(prefix="sandbox_image_check_") as folder:
        files = []
        for number, unit in enumerate(units.values(), start=1):
            path = Path(folder).resolve() / f"formulation_{number}.yaml"
            config = gage_sandbox_config(
                ctx,
                unit.formulation_name,
                unit.formulation_spec,
                unit.gage_id,
                unit.scenario,
            )
            path.write_text(yaml.safe_dump(config, sort_keys=False))
            files.append(path)
        # Before the first run, the output and data folders may not exist yet.
        bind_paths = [path for path in container_bind_paths(ctx) if os.path.isdir(path)]
        command = container_command(
            ctx,
            container_runtime(),
            [
                "-c",
                f"echo '{LABEL_MARKS[0]}'; cat {IMAGE_LABELS} 2>/dev/null; "
                f"echo; echo '{LABEL_MARKS[1]}'; "
                'for file in "$@"; do sandbox validate -i "$file" || exit 1; done',
                "image-check",
                *(str(path) for path in files),
            ],
            container_temporary_dir(),
            program="bash",
            bind_paths=[*bind_paths, str(Path(folder).resolve())],
        )
        started = time.monotonic()
        result = subprocess.run(
            command_with_launcher_environment(ctx, command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        # sandbox validate reports each file: "Checked <file>: ...", then "  ERROR ...".
        labels, text = split_image_labels(result.stdout)
        reports = len(re.findall(r"^Checked ", text, re.MULTILINE))
        rejected = reports and re.search(r"^  ERROR ", text, re.MULTILINE)
        if result.returncode == 0 and reports >= len(files):
            print(
                "[INFO] The container image runs, and accepts the campaign's "
                f"configuration ({time.monotonic() - started:.0f} s)."
            )
            report_container_image(ctx, labels, record=record)
            return
        output = "\n".join(f"    {line}" for line in text.splitlines()[-20:])
        if result.returncode != 0 and rejected:
            from sandbox_workflow.config_schema import check_config

            if not check_config(files[reports - 1], REPO_ROOT).ok:
                raise ValueError(
                    f"The campaign's configuration has an error:\n{output}"
                )
            raise RuntimeError(
                "The Sandbox in the container image does not accept this "
                f"campaign's configuration, but this launcher does: {image}\n"
                f"{output}\nThe image is probably of another version. {MAKE_IMAGE}"
            )
        raise RuntimeError(
            f"The container image does not run Sandbox on {socket.gethostname()}: "
            f"{image}\nIt ended with exit code {result.returncode}:\n{output}\n"
            'See "Before You Start" in docs/container_hpc.md for what Apptainer needs.'
        )


def default_config_file() -> Path:
    return LAUNCHER_CONFIG_DIR / "launcher_config.yaml"


def worker_script_path(ctx: LauncherContext) -> Path:
    return ctx.output_dir / "launcher" / f"{ctx.campaign_name}_worker.slurm"


def as_list(value: Any, field_name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    raise TypeError(f"{field_name} must be a string or list")


def unique_ordered(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def load_launcher_stages(sandbox_cfg: dict[str, Any]) -> tuple[str, ...]:
    simulation = sandbox_cfg.get("simulation") or {}
    normalized = normalize_simulation_tasks(simulation)
    supported = {
        ("calibration",),
        ("validation",),
        ("calibration", "validation"),
    }
    if normalized not in supported:
        raise ValueError(
            "simulation.tasks must be one of: [calibration], [validation], "
            "or [calibration, validation]"
        )
    return normalized


def split_group_value(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [
        item.strip()
        for item in re.split(r"[,;|]", str(value))
        if item.strip()
    ]


def load_launcher_gages(
    sandbox_cfg: dict[str, Any],
    launcher_dir: Path,
) -> dict[str, list[str]]:
    general = sandbox_cfg.get("general")
    if not isinstance(general, dict):
        raise ValueError("launcher_config.yaml must define a general block")

    gages_cfg = general.get("gages")
    if not isinstance(gages_cfg, dict):
        raise ValueError("launcher_config.yaml must define general.gages")

    option = str(gages_cfg.get("option", "")).lower()
    if option == "ids":
        gage_ids = unique_ordered(
            [
                gage.strip()
                for gage in as_list(gages_cfg.get("ids"), "general.gages.ids")
                if gage.strip()
            ]
        )
        return {gage: [] for gage in gage_ids}

    if option != "file":
        raise ValueError("general.gages.option must be one of: ids, file")

    file_cfg = gages_cfg.get("file") or {}
    if not isinstance(file_cfg, dict):
        raise TypeError("general.gages.file must be a mapping")
    path_value = file_cfg.get("path")
    if not isinstance(path_value, str) or not path_value.strip():
        raise ValueError("general.gages.file.path must be provided")
    path = resolve_path(launcher_dir, path_value)
    if "id_column" in file_cfg:
        raise ValueError(
            "general.gages.file.id_column is not supported; "
            "use general.gages.file.column"
        )
    column = file_cfg.get("column", "gage_id")
    group_column = file_cfg.get("group_column")

    if not path.exists():
        raise FileNotFoundError(f"general.gages.file.path not found: {path}")

    gage_groups: dict[str, list[str]] = {}
    with path.open(newline="") as file:
        reader = csv.DictReader(file)
        if column not in (reader.fieldnames or []):
            raise ValueError(f"{path} must contain gage ID column '{column}'")
        if group_column and group_column not in (reader.fieldnames or []):
            raise ValueError(f"{path} must contain group column '{group_column}'")

        for row in reader:
            gage_id = str(row[column]).strip()
            if not gage_id:
                continue
            groups = split_group_value(row.get(group_column)) if group_column else []
            existing = gage_groups.setdefault(gage_id, [])
            existing.extend(groups)

    return {gage: unique_ordered(groups) for gage, groups in gage_groups.items()}


def resolve_simulation_gages(
    sandbox_cfg: dict[str, Any],
    gage_groups: dict[str, list[str]],
) -> dict[str, list[str]]:
    selected = (sandbox_cfg.get("simulation") or {}).get("gages", "all")
    if isinstance(selected, str) and selected.strip().lower() == "all":
        return gage_groups
    if isinstance(selected, (list, tuple, set)):
        selected_ids = unique_ordered([str(item).strip() for item in selected])
    elif isinstance(selected, str):
        selected_ids = [selected.strip()]
    else:
        raise TypeError(
            "simulation.gages must be all, a gage ID string, or a list of IDs"
        )
    unknown = sorted(set(selected_ids) - set(gage_groups))
    if unknown:
        raise ValueError(
            "simulation.gages contains gages outside general.gages: "
            + ", ".join(unknown)
        )
    return {gage_id: gage_groups[gage_id] for gage_id in selected_ids}


def resolve_formulation_gages(
    formulation_name: str,
    formulation: dict[str, Any],
    gage_groups: dict[str, list[str]],
) -> list[str]:
    field_name = f"formulations.{formulation_name}.selection"
    selection = formulation.get("selection")

    if isinstance(selection, str):
        if selection.strip().lower() != "all":
            raise ValueError(f"{field_name} must be 'all' or a mapping")
        return list(gage_groups)

    if not isinstance(selection, dict):
        raise ValueError(f"{field_name} is required and must be 'all' or a mapping")

    unknown_fields = sorted(set(selection) - {"groups", "ids"})
    if unknown_fields:
        raise ValueError(
            f"{field_name} contains unsupported field(s): "
            f"{', '.join(unknown_fields)}"
        )

    selected_groups = unique_ordered(
        [
            group.strip()
            for group in as_list(selection.get("groups"), f"{field_name}.groups")
            if group.strip()
        ]
    )
    selected_ids = unique_ordered(
        [
            gage.strip()
            for gage in as_list(selection.get("ids"), f"{field_name}.ids")
            if gage.strip()
        ]
    )
    if not selected_groups and not selected_ids:
        raise ValueError(f"{field_name} must contain groups and/or ids")

    unknown_ids = sorted(set(selected_ids) - set(gage_groups))
    if unknown_ids:
        raise ValueError(
            f"{field_name}.ids contains gages outside the selected "
            "general/simulation gages: "
            f"{', '.join(unknown_ids)}"
        )

    known_groups = {
        group
        for groups in gage_groups.values()
        for group in groups
    }
    unknown_groups = sorted(set(selected_groups) - known_groups)
    if unknown_groups:
        raise ValueError(
            f"{field_name}.groups references unknown gage group(s): "
            f"{', '.join(unknown_groups)}"
        )

    selected_id_set = set(selected_ids)
    selected_group_set = set(selected_groups)
    resolved = [
        gage_id
        for gage_id, groups in gage_groups.items()
        if gage_id in selected_id_set or selected_group_set.intersection(groups)
    ]
    if not resolved:
        raise ValueError(f"{field_name} resolves to zero project gages")
    return resolved


def build_map_from_formulations(
    sandbox_cfg: dict[str, Any],
    launcher_dir: Path,
) -> tuple[dict[str, Any], dict[str, int]]:
    configured_formulations = sandbox_cfg.get("formulations")
    if not isinstance(configured_formulations, dict) or not configured_formulations:
        raise ValueError("launcher_config.yaml must define a non-empty formulations block")

    gage_groups = load_launcher_gages(sandbox_cfg, launcher_dir)
    if not gage_groups:
        raise ValueError("No gages were resolved from general.gages")
    gage_groups = resolve_simulation_gages(sandbox_cfg, gage_groups)
    if not gage_groups:
        raise ValueError("simulation.gages resolves to zero general.gages")

    mapping: dict[str, list[str]] = {gage_id: [] for gage_id in gage_groups}
    formulations: dict[str, dict[str, Any]] = {}
    summary: dict[str, int] = {}

    for formulation_name, formulation in configured_formulations.items():
        if not isinstance(formulation, dict):
            raise TypeError(f"formulations.{formulation_name} must be a mapping")
        if not formulation.get("models"):
            raise ValueError(f"formulations.{formulation_name}.models must be provided")

        selected_gages = resolve_formulation_gages(
            formulation_name,
            formulation,
            gage_groups,
        )
        summary[formulation_name] = len(selected_gages)
        formulations[formulation_name] = {
            key: copy.deepcopy(value)
            for key, value in formulation.items()
            if key != "selection"
        }
        for gage_id in selected_gages:
            mapping[gage_id].append(formulation_name)

    unassigned = [gage_id for gage_id, selected in mapping.items() if not selected]
    if unassigned:
        raise ValueError(
            "The selected general/simulation gages are not assigned to any "
            "formulation: "
            f"{', '.join(unassigned)}"
        )

    return {
        "formulations": formulations,
        "mapping": mapping,
    }, summary


def resolve_project_paths(
    sandbox_cfg: dict[str, Any],
    launcher_dir: Path,
) -> None:
    general = sandbox_cfg.get("general") or {}
    for field_name in ("input_dir", "output_dir"):
        value = general.get(field_name)
        if not isinstance(value, (str, Path)) or not str(value).strip():
            raise ValueError(f"general.{field_name} must be a non-empty path")
        general[field_name] = str(resolve_path(launcher_dir, value).resolve())


def absolutize_launcher_resource_paths(
    sandbox_cfg: dict[str, Any],
    launcher_dir: Path,
) -> None:
    forcings = sandbox_cfg.get("forcings") or {}
    forcing_dir = forcings.get("forcing_dir")
    if forcing_dir and not Path(str(forcing_dir)).expanduser().is_absolute():
        forcings["forcing_dir"] = str(resolve_path(launcher_dir, forcing_dir))

    observations = sandbox_cfg.get("observations") or {}
    for settings in observations.values():
        if not isinstance(settings, dict):
            continue
        path = settings.get("path")
        if path and not Path(str(path)).expanduser().is_absolute():
            settings["path"] = str(resolve_path(launcher_dir, path))


def enable_launcher_metadata(sandbox_cfg: dict[str, Any]) -> None:
    """Enable the metadata required to resume and monitor launcher jobs."""
    simulation = sandbox_cfg.setdefault("simulation", {})
    outputs = simulation.setdefault("outputs", {})
    if not isinstance(outputs, dict):
        raise TypeError("simulation.outputs must be a mapping")
    metadata = outputs.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        raise TypeError("simulation.outputs.metadata must be a mapping")
    metadata["enabled"] = True
    metadata.setdefault("index_dir", "metadata")
    metadata.setdefault("file", "simulation_metadata.yml")


SCENARIOS_KEY = "launcher.calibration_scenarios"
FULL_PERIOD_SCENARIO = "full_period"
YEAR_SELECTION_METHODS = ("first", "last", "middle")
CALIBRATION_SCENARIO_FIELDS = (
    "period",
    "full_period",
    "source",
    "labels",
    "min_years",
    "max_years",
    "year_selection",
    "execution",
)
RETIRED_REGIME_CALIBRATION = (
    "launcher.regime_calibration is replaced by launcher.calibration_scenarios. "
    "Rename the block, then: reference -> period; selection.regimes -> labels "
    "(scenario name: label); the per-gage CSVs (<gage_id> in source.file) -> "
    "one CSV for all gages, with source.gage_column; source.regime_column -> "
    "source.label_column; selection.max_years -> max_years; selection.order: "
    "earliest -> year_selection: first; remove selection.exclude_labels "
    "(labels that are not listed are ignored); the ref scenario -> "
    'full_period: true. See docs/calibration_scenarios.md.'
)


@dataclass(frozen=True)
class SkippedScenario:
    """A calibration scenario that one gage does not run, and why."""

    gage_id: str
    scenario: str
    reason: str


@dataclass(frozen=True)
class ScenarioSettings:
    """launcher.calibration_scenarios, checked."""

    period: dict[str, Any]
    year_type: str
    full_period: bool
    source_file: Path | None
    gage_column: str
    year_column: str
    label_column: str
    labels: dict[str, tuple[str, ...]]
    min_years: int
    max_years: int | None
    year_selection: str
    execution: Any

    @property
    def names(self) -> tuple[str, ...]:
        return ((FULL_PERIOD_SCENARIO,) if self.full_period else ()) + tuple(self.labels)


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError(f"{name} must be a YAML dictionary/object")
    return value


def _check_fields(value: dict[str, Any], allowed: tuple[str, ...], name: str) -> None:
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise ValueError(
            f"{name} contains unsupported field(s): {', '.join(unknown)} "
            f"(supported: {', '.join(allowed)})"
        )


def _count(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive whole number")
    return value


def parse_calibration_scenarios(config: Any, launcher_dir: Path) -> ScenarioSettings:
    """Check launcher.calibration_scenarios without reading its CSV."""
    key = SCENARIOS_KEY
    _check_fields(_mapping(config, key), CALIBRATION_SCENARIO_FIELDS, key)

    period = _mapping(config.get("period"), f"{key}.period")
    _check_fields(period, ("start", "end", "spinup", "year_type"), f"{key}.period")
    for field in ("start", "end", "spinup"):
        if field not in period:
            raise ValueError(f"{key}.period.{field} is required")
    year_type = str(period.get("year_type", "water_year")).strip().lower()
    if year_type not in {"water_year", "calendar_year"}:
        raise ValueError(f"{key}.period.year_type must be water_year or calendar_year")

    full_period = config.get("full_period", False)
    if not isinstance(full_period, bool):
        raise TypeError(f"{key}.full_period must be true or false")

    labels: dict[str, tuple[str, ...]] = {}
    for raw_name, raw_labels in _mapping(config.get("labels") or {}, f"{key}.labels").items():
        name = model_name_to_dir(str(raw_name))
        if not name or name != str(raw_name).strip().lower():
            raise ValueError(
                f"{key}.labels: scenario name {raw_name!r} must use letters, "
                "numbers, periods, underscores, or hyphens"
            )
        if name == FULL_PERIOD_SCENARIO:
            raise ValueError(
                f"{key}.labels: {FULL_PERIOD_SCENARIO!r} is reserved for the "
                "whole period; set full_period: true instead"
            )
        if name in labels:
            raise ValueError(f"{key}.labels: scenario {name!r} is listed twice")
        values = raw_labels if isinstance(raw_labels, list) else [raw_labels]
        if not values or any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(
                f"{key}.labels.{name} must be a label from the label column, "
                "or a list of labels"
            )
        labels[name] = tuple(dict.fromkeys(value.strip() for value in values))
    if not labels and not full_period:
        raise ValueError(f"{key} needs labels, full_period: true, or both")

    source_file = None
    columns = {"gage_column": "", "year_column": "", "label_column": ""}
    source = config.get("source")
    if labels or source is not None:
        source = _mapping(source, f"{key}.source")
        _check_fields(source, ("file", *columns), f"{key}.source")
        for field in ("file", *columns):
            if not isinstance(source.get(field), str) or not source[field].strip():
                raise ValueError(f"{key}.source.{field} is required")
        if "<gage_id>" in source["file"]:
            raise ValueError(
                f"{key}.source.file is one CSV for all gages; name the gage "
                "column with source.gage_column instead of <gage_id> in the path"
            )
        source_file = resolve_path(launcher_dir, source["file"].strip())
        columns = {field: source[field].strip() for field in columns}

    min_years = _count(config.get("min_years", 1), f"{key}.min_years")
    max_years = config.get("max_years")
    if max_years is not None:
        max_years = _count(max_years, f"{key}.max_years")
        if min_years > max_years:
            raise ValueError(f"{key}.min_years cannot be larger than max_years")
    year_selection = str(config.get("year_selection", "first")).strip().lower()
    if year_selection not in YEAR_SELECTION_METHODS:
        raise ValueError(
            f"{key}.year_selection must be one of: {', '.join(YEAR_SELECTION_METHODS)}"
        )

    return ScenarioSettings(
        period=period,
        year_type=year_type,
        full_period=full_period,
        source_file=source_file,
        labels=labels,
        min_years=min_years,
        max_years=max_years,
        year_selection=year_selection,
        execution=config.get("execution"),
        **columns,
    )


def _complete_evaluation_years(period: dict[str, Any], year_type: str) -> list[int]:
    resolved = resolve_time_period(period, f"{SCENARIOS_KEY}.period")
    evaluation = resolved["evaluation_time"]
    eval_start = parse_timestamp(evaluation["start_time"], f"{SCENARIOS_KEY}.period start")
    eval_end = parse_timestamp(evaluation["end_time"], f"{SCENARIOS_KEY}.period end")

    years = []
    for year in range(eval_start.year - 1, eval_end.year + 2):
        year_start = start_for_year(year, year_type)
        year_end = start_for_year(year + 1, year_type) - NGEN_TIMESTEP
        if year_start >= eval_start and year_end <= eval_end:
            years.append(year)

    if not years:
        raise ValueError(
            f"{SCENARIOS_KEY}.period has no complete post-spinup "
            f"{year_type.replace('_', ' ')}s"
        )
    return years


def _load_year_labels(settings: ScenarioSettings) -> tuple[dict[str, dict[int, str]], dict[str, str]]:
    """Read the scenario table: the label of each gage's years, and every label found.

    Labels are compared without regard to case. A row without a label is a
    year that no scenario selects.
    """
    source_file = settings.source_file
    columns = (settings.gage_column, settings.year_column, settings.label_column)
    if source_file is None or not source_file.is_file():
        raise FileNotFoundError(
            f"{SCENARIOS_KEY}.source.file not found: {source_file}\n"
            "It is one CSV for all gages, with one row per gage and year and "
            f"the columns {', '.join(columns)}. Create it, or remove labels to "
            "run only the full period (see docs/calibration_scenarios.md)."
        )

    years_by_gage: dict[str, dict[int, str]] = {}
    found: dict[str, str] = {}
    with source_file.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        fields = reader.fieldnames or []
        missing = [column for column in columns if column not in fields]
        if missing:
            raise ValueError(
                f"{source_file} has no column(s) {', '.join(missing)}; its "
                f"columns are: {', '.join(fields) or 'none'}"
            )
        for line_number, row in enumerate(reader, start=2):
            gage_id, year_text, label = (str(row.get(column) or "").strip() for column in columns)
            if not (gage_id or year_text or label):
                continue
            if not gage_id:
                raise ValueError(f"Missing gage ID in {source_file} line {line_number}")
            try:
                year = int(year_text)
            except ValueError as error:
                raise ValueError(
                    f"Invalid year {year_text!r} in {source_file} line {line_number}"
                ) from error
            if not label:
                continue
            years = years_by_gage.setdefault(gage_id, {})
            if year in years:
                raise ValueError(
                    f"{source_file} line {line_number}: gage {gage_id} has year "
                    f"{year} more than once"
                )
            years[year] = label.casefold()
            found.setdefault(label.casefold(), label)
    return years_by_gage, found


def select_years(years: list[int], max_years: int | None, method: str) -> list[int]:
    """Choose up to max_years of a gage's matching years.

    first and last take them from either end; middle takes them around the
    middle of the matching years, leaning earlier when the count is uneven.
    """
    if max_years is None or len(years) <= max_years:
        return list(years)
    if method == "first":
        return years[:max_years]
    if method == "last":
        return years[-max_years:]
    start = (len(years) - max_years) // 2
    return years[start:start + max_years]


def resolve_calibration_scenarios(
    launcher_settings: dict[str, Any],
    map_cfg: dict[str, Any],
    sandbox_cfg: dict[str, Any],
    launcher_dir: Path,
) -> tuple[dict[str, tuple[CalibrationScenario, ...]], tuple[SkippedScenario, ...], tuple[str, ...]]:
    """Each gage's calibration scenarios, the ones skipped, and every scenario name."""
    gage_ids = list(map_cfg["mapping"])
    config = launcher_settings.get("calibration_scenarios")
    if config is None:
        calibration = (
            sandbox_cfg.get("simulation", {})
            .get("time", {})
            .get("calibration")
        )
        if not isinstance(calibration, dict):
            raise ValueError("simulation.time must define calibration")
        scenario = CalibrationScenario(name=None, calibration=copy.deepcopy(calibration))
        return {gage_id: (scenario,) for gage_id in gage_ids}, (), ("default",)

    settings = parse_calibration_scenarios(config, launcher_dir)
    period = settings.period
    eligible_years = _complete_evaluation_years(period, settings.year_type)
    years_by_gage: dict[str, dict[int, str]] = {}
    if settings.labels:
        years_by_gage, found = _load_year_labels(settings)
        unknown = [
            label
            for labels in settings.labels.values()
            for label in labels
            if label.casefold() not in found
        ]
        if unknown:
            shown = sorted(found.values(), key=str.casefold)
            raise ValueError(
                f"{SCENARIOS_KEY}.labels: no gage in {settings.source_file} has "
                f"the label(s) {', '.join(dict.fromkeys(unknown))}. Labels in "
                f"{settings.label_column}: {', '.join(shown[:20]) or 'none'}"
                + (", ..." if len(shown) > 20 else "")
            )
    spinup = parse_duration(period["spinup"], f"{SCENARIOS_KEY}.period.spinup")
    year_kind = settings.year_type.replace("_", " ")

    full_period = None
    if settings.full_period:
        full_period = CalibrationScenario(
            name=FULL_PERIOD_SCENARIO,
            calibration={
                "start": format_timestamp(parse_timestamp(period["start"], f"{SCENARIOS_KEY}.period.start")),
                "end": format_timestamp(parse_timestamp(period["end"], f"{SCENARIOS_KEY}.period.end")),
                "spinup": period["spinup"],
            },
        )

    without_zeros = {gage_id.lstrip("0"): gage_id for gage_id in years_by_gage}
    by_gage: dict[str, tuple[CalibrationScenario, ...]] = {}
    skipped: list[SkippedScenario] = []
    for gage_id in gage_ids:
        scenarios = [full_period] if full_period else []
        gage_years = years_by_gage.get(gage_id)
        for name, labels in settings.labels.items():
            if gage_years is None:
                reason = f"gage {gage_id} is not in {settings.source_file.name}"
                written = without_zeros.get(gage_id.lstrip("0"))
                if written is not None:
                    reason += (
                        f"; it has {written}, so keep the leading zeros in "
                        f"{settings.gage_column}"
                    )
                skipped.append(SkippedScenario(gage_id, name, reason))
                continue
            wanted = {label.casefold() for label in labels}
            matching = [year for year in eligible_years if gage_years.get(year) in wanted]
            if len(matching) < settings.min_years:
                skipped.append(
                    SkippedScenario(
                        gage_id,
                        name,
                        f"{len(matching)} matching {year_kind}(s) in the period, "
                        f"fewer than min_years ({settings.min_years})",
                    )
                )
                continue
            selected = select_years(matching, settings.max_years, settings.year_selection)
            simulation_start = start_for_year(selected[0], settings.year_type) - spinup
            simulation_end = start_for_year(selected[-1] + 1, settings.year_type) - NGEN_TIMESTEP
            calibration = {
                "start": format_timestamp(simulation_start),
                "end": format_timestamp(simulation_end),
                "spinup": period["spinup"],
                "evaluation": {"years": selected, "year_type": settings.year_type},
            }
            resolve_time_period(
                calibration,
                f"{SCENARIOS_KEY}.labels.{name} for gage {gage_id}",
                allow_selected_years=True,
            )
            scenarios.append(
                CalibrationScenario(
                    name=name,
                    calibration=calibration,
                    selected_years=tuple(selected),
                )
            )
        by_gage[gage_id] = tuple(scenarios)
    return by_gage, tuple(skipped), settings.names


def resolve_scenario_execution(
    launcher_settings: dict[str, Any],
    scenario_names: tuple[str, ...],
) -> tuple[str, tuple[str, ...]]:
    """The execution mode and the order of the scenarios.

    Without an execution block, scenarios run by priority in the order they
    are configured: full_period first, then the labels as written.
    """
    config = launcher_settings.get("calibration_scenarios")
    if config is None:
        return "parallel", ("default",)

    key = f"{SCENARIOS_KEY}.execution"
    execution = config.get("execution") or {}
    _check_fields(_mapping(execution, key), ("mode", "order"), key)

    mode = str(execution.get("mode", "priority")).strip().lower()
    if mode not in {"priority", "parallel"}:
        raise ValueError(f"{key}.mode must be one of: priority, parallel")

    configured_order = execution.get("order", list(scenario_names))
    if not isinstance(configured_order, list) or not configured_order:
        raise TypeError(f"{key}.order must be a non-empty YAML list")
    order = tuple(str(name).strip().lower() for name in configured_order)
    if any(not name for name in order) or len(order) != len(set(order)):
        raise ValueError(f"{key}.order must contain unique, non-empty scenario names")
    missing = sorted(set(scenario_names) - set(order))
    unknown_names = sorted(set(order) - set(scenario_names))
    if missing or unknown_names:
        details = []
        if missing:
            details.append(f"missing: {', '.join(missing)}")
        if unknown_names:
            details.append(f"unknown: {', '.join(unknown_names)}")
        raise ValueError(
            f"{key}.order must list every configured scenario exactly once "
            f"({'; '.join(details)})"
        )
    return mode, order


def optimizer_worker_count(calibration_settings: Any) -> int:
    """Return the number of model simulations an optimizer runs concurrently."""
    if calibration_settings.algorithm != "pso":
        return 1

    settings = calibration_settings.optimizer_settings
    particles = settings.get("particles", 4)
    workers = settings.get("pool", 1)
    for value, field_name in (
        (particles, "particles"),
        (workers, "pool"),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(
                f"PSO {field_name} must be a positive integer in "
                f"{calibration_settings.optimizer_settings_file}"
            )
    if particles < 2:
        raise ValueError(
            "PSO particles must be at least 2 in "
            f"{calibration_settings.optimizer_settings_file}"
        )
    return min(workers, particles)


def calibration_worker_count(ctx: Any) -> int:
    """Return optimizer concurrency, defaulting old/test contexts to DDS."""
    return int(getattr(ctx, "calibration_workers", 1))


def stage_worker_count(ctx: Any, stage: str) -> int:
    """Return concurrent model workers for one launcher stage."""
    return calibration_worker_count(ctx) if stage == "calibration" else 1


def stage_mpi_tasks(ctx: Any, model_mpi_tasks: int, stage: str) -> int:
    """Return total MPI ranks needed by all concurrent stage workers."""
    return model_mpi_tasks * stage_worker_count(ctx, stage)


def load_container_settings(
    value: Any,
    launcher_dir: Path,
) -> ContainerSettings | None:
    """Read launcher.container; relative paths are taken from launcher_dir."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(
            "launcher.container must be a YAML dictionary/object with an image"
        )
    unknown = sorted(set(value) - {"image", "bind"})
    if unknown:
        raise ValueError(
            "launcher.container contains unsupported field(s): "
            f"{', '.join(unknown)}. Use image and bind."
        )
    image = value.get("image")
    if not isinstance(image, str) or not image.strip():
        raise ValueError(
            "launcher.container.image must be the path of an Apptainer image "
            "(.sif), for example one made with: apptainer pull "
            "nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox"
        )
    image = image.strip()
    if "://" not in image:
        image = str(resolve_path(launcher_dir, image).resolve())

    bind = []
    for entry in as_list(value.get("bind"), "launcher.container.bind"):
        if not entry.strip():
            raise ValueError("launcher.container.bind entries must be folder paths")
        if "," in entry or ":" in entry:
            raise ValueError(
                "launcher.container.bind lists host folders, mounted at the "
                f"same path in the container; remove ',' and ':' from: {entry}"
            )
        bind.append(resolve_path(launcher_dir, entry).resolve())
    return ContainerSettings(image=image, bind=tuple(bind))


def load_context(
    config_file: Path, *, status_only: bool = False, use_container: bool = False
) -> LauncherContext:
    config_file = config_file.expanduser()
    if not config_file.is_absolute():
        config_file = Path.cwd() / config_file
    if not config_file.exists():
        fallback = default_config_file()
        if config_file.name == "launcher_config.yaml" and fallback.exists():
            config_file = fallback
        else:
            raise FileNotFoundError(f"Launcher config file not found: {config_file}")

    config_file = config_file.resolve()
    launcher_dir = config_file.parent
    launcher_cfg = load_yaml(config_file)

    legacy_fields = [
        field_name
        for field_name in (
            "project",
            "sandbox",
            "experiments",
            "stages",
            "local",
            "slurm",
            "regime_calibration",
            "mapping_config",
            "templates",
            "sandbox_config",
            "gages",
            "assignment",
            "submit_script",
            "execution",
        )
        if field_name in launcher_cfg
    ]
    if legacy_fields:
        raise ValueError(
            "Unsupported legacy launcher field(s): "
            f"{', '.join(legacy_fields)}. Keep Sandbox settings at the top "
            "level, use formulations for model assignments, and put "
            "launcher-only settings under launcher."
        )

    supported_blocks = {
        "general",
        "subsetting",
        "forcings",
        "observations",
        "calibration",
        "simulation",
        "formulations",
        "launcher",
    }
    unsupported_blocks = sorted(set(launcher_cfg) - supported_blocks)
    if unsupported_blocks:
        raise ValueError(
            "Unsupported launcher configuration block(s): "
            f"{', '.join(unsupported_blocks)}. Use normal Sandbox blocks, "
            "formulations, and launcher."
        )

    launcher_settings = launcher_cfg.get("launcher")
    if not isinstance(launcher_settings, dict):
        raise ValueError("launcher_config.yaml must define a launcher block")
    unknown_launcher = sorted(
        set(launcher_settings)
        - {
            "campaign_name",
            "container",
            "environment_script",
            "local",
            "slurm",
            "calibration_scenarios",
        }
    )
    if "regime_calibration" in launcher_settings:
        raise ValueError(RETIRED_REGIME_CALIBRATION)
    if unknown_launcher:
        raise ValueError(
            "launcher contains unsupported field(s): "
            f"{', '.join(unknown_launcher)}"
        )

    environment_script_value = launcher_settings.get("environment_script")
    if environment_script_value is None:
        loaded_profile = os.environ.get("SANDBOX_PROFILE")
        environment_script = (
            Path(loaded_profile).expanduser().resolve()
            if loaded_profile
            else None
        )
    elif (
        not isinstance(environment_script_value, str)
        or not environment_script_value.strip()
    ):
        raise TypeError("launcher.environment_script must be a non-empty path")
    else:
        environment_script = resolve_path(
            launcher_dir,
            environment_script_value,
        ).resolve()

    sandbox_cfg = {
        key: copy.deepcopy(value)
        for key, value in launcher_cfg.items()
        if key not in {"formulations", "launcher"}
    }
    if not sandbox_cfg:
        raise ValueError("launcher_config.yaml must include Sandbox configuration blocks")
    if "formulation" in sandbox_cfg:
        raise ValueError(
            "Launcher configs use formulations, not formulation. Move the "
            "model definition into formulations.<name>."
        )
    stages = load_launcher_stages(sandbox_cfg)

    local = launcher_settings.get("local") or {}
    if not isinstance(local, dict):
        raise TypeError("launcher.local must be a YAML dictionary/object")
    local = copy.deepcopy(local)
    local.setdefault("max_workers", 2)
    local.setdefault("startup_delay_seconds", 5)

    resolve_project_paths(sandbox_cfg, launcher_dir)
    absolutize_launcher_resource_paths(sandbox_cfg, launcher_dir)
    enable_launcher_metadata(sandbox_cfg)
    absolutize_optimizer_settings_file(
        sandbox_cfg,
        config_file,
    )
    # The other paths (hydrofabric, DEM, NLCD, restart and validation files),
    # taken from the launcher file's folder as sandbox takes them.
    sandbox_cfg.update(resolve_config_paths(sandbox_cfg, launcher_dir))
    validate_sandbox_config(sandbox_cfg)
    if not status_only:
        # Catch misspelled keys and wrong values before any job is submitted.
        schema_report = check_launcher_sandbox_config(
            sandbox_cfg,
            launcher_cfg.get("formulations"),
            text=Path(config_file).read_text(),
            path=config_file,
        )
        if not schema_report.ok:
            raise ValueError(schema_report.format())
        if schema_report.warnings:
            print(schema_report.format())
    calibration_settings = load_calibration_settings(
        sandbox_cfg,
        config_file,
        REPO_ROOT,
    )
    calibration_workers = optimizer_worker_count(calibration_settings)

    formulation_config = copy.deepcopy(sandbox_cfg)
    formulation_config["formulations"] = copy.deepcopy(
        launcher_cfg.get("formulations")
    )
    map_cfg, selection_summary = build_map_from_formulations(
        formulation_config,
        launcher_dir,
    )

    output_dir = Path(sandbox_cfg["general"]["output_dir"]).expanduser()
    input_dir = Path(sandbox_cfg["general"]["input_dir"]).expanduser()
    metadata = (
        sandbox_cfg.get("simulation", {})
        .get("outputs", {})
        .get("metadata", {})
    )
    metadata_index_dir_name = metadata.get("index_dir", "metadata")
    calibration_scenarios, skipped_scenarios, scenario_names = resolve_calibration_scenarios(
        launcher_settings,
        map_cfg,
        sandbox_cfg,
        launcher_dir,
    )
    scenario_execution_mode, scenario_order = resolve_scenario_execution(
        launcher_settings,
        scenario_names,
    )
    slurm_value = launcher_settings.get("slurm")
    if slurm_value is None:
        slurm = {}
    elif not isinstance(slurm_value, dict):
        raise TypeError("slurm must be a YAML dictionary/object")
    else:
        slurm = copy.deepcopy(slurm_value)
        slurm.setdefault("startup_delay_seconds", 5)
        slurm.setdefault(
            "max_failed_attempts",
            DEFAULT_MAX_FAILED_ATTEMPTS,
        )

    campaign_name = model_name_to_dir(
        launcher_settings.get("campaign_name") or config_file.stem
    )
    if not campaign_name:
        raise ValueError(
            "launcher.campaign_name or the launcher config filename must "
            "contain a usable name"
        )

    container = None
    if use_container:
        container = load_container_settings(launcher_settings.get("container"), launcher_dir)
        if container is None:
            repo = Path(os.environ.get("SANDBOX_DIR", REPO_ROOT))
            image = os.environ.get("SANDBOX_CONTAINER_IMAGE") or repo / "nextgen-sandbox.sif"
            container = ContainerSettings(image=str(Path(image).expanduser().resolve()))

    return LauncherContext(
        launcher_dir=launcher_dir,
        launcher_config_file=config_file,
        campaign_name=campaign_name,
        environment_script=environment_script,
        sandbox_cfg=sandbox_cfg,
        map_cfg=map_cfg,
        output_dir=output_dir,
        input_dir=input_dir,
        metadata_index_dir_name=metadata_index_dir_name,
        stages=stages,
        local=local,
        selection_summary=selection_summary,
        calibration_scenarios=calibration_scenarios,
        scenario_execution_mode=scenario_execution_mode,
        scenario_order=scenario_order,
        calibration_workers=calibration_workers,
        slurm=slurm,
        skipped_scenarios=skipped_scenarios,
        container=container,
        optimizer_settings=(
            calibration_settings.optimizer_settings
            if calibration_settings.algorithm == "pso"
            else None
        ),
    )


def validate_sandbox_config(config: dict[str, Any]) -> None:
    general = config.get("general") or {}
    simulation = config.get("simulation") or {}
    forcings = config.get("forcings") or {}

    if "layout" in general:
        raise ValueError("general.layout is no longer supported; use general.resource_layout")
    if "gage_ids_input" in simulation:
        raise ValueError("simulation.gage_ids_input is no longer supported; use simulation.gages")
    if "select" in forcings:
        raise ValueError("forcings.select is no longer supported; use forcings.gages")
    if "sandbox_launcher" in config:
        raise ValueError(
            "sandbox_launcher is no longer supported; use "
            "simulation.outputs.metadata"
        )
    if "input_dir" not in general or "output_dir" not in general:
        raise ValueError(
            "Project paths are missing. Define general.input_dir and "
            "general.output_dir in launcher_config.yaml."
        )
    metadata = simulation.get("outputs", {}).get("metadata", {})
    if not metadata.get("enabled"):
        raise ValueError(
            "Launcher requires simulation.outputs.metadata.enabled: true "
            "in the generated Sandbox configuration"
        )
    if not metadata.get("index_dir"):
        raise ValueError("Launcher requires simulation.outputs.metadata.index_dir")


def validate_mapping_config(map_cfg: dict[str, Any]) -> None:
    formulations = map_cfg.get("formulations")
    mapping = map_cfg.get("mapping")
    if not isinstance(formulations, dict) or not formulations:
        raise ValueError("Resolved launcher formulations must be a non-empty mapping")
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Resolved launcher gage assignments must be a non-empty mapping")

    groups = map_cfg.get("groups", {}) or {}
    for name, spec in formulations.items():
        if not isinstance(spec, dict):
            raise ValueError(f"formulations.{name} must be a mapping")
        if not spec.get("models"):
            raise ValueError(f"formulations.{name}.models must be provided")

    known = set(formulations) | set(groups)
    for gage_id, entries in mapping.items():
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"mapping.{gage_id} must be a non-empty list")
        missing = [entry for entry in entries if entry not in known]
        if missing:
            raise ValueError(
                f"mapping.{gage_id} references unknown formulation/group(s): "
                f"{', '.join(missing)}"
            )

    for group_name, entries in groups.items():
        missing = [entry for entry in entries if entry not in formulations]
        if missing:
            raise ValueError(
                f"groups.{group_name} references unknown formulation(s): "
                f"{', '.join(missing)}"
            )


def validate_context(ctx: LauncherContext) -> None:
    unknown_local = sorted(
        set(ctx.local) - {"max_workers", "startup_delay_seconds"}
    )
    if unknown_local:
        raise ValueError(
            f"local contains unsupported field(s): {', '.join(unknown_local)}"
        )
    max_workers = ctx.local.get("max_workers")
    if (
        isinstance(max_workers, bool)
        or not isinstance(max_workers, int)
        or max_workers < 1
    ):
        raise ValueError("local.max_workers must be a positive integer")
    local_delay = ctx.local.get("startup_delay_seconds")
    if (
        isinstance(local_delay, bool)
        or not isinstance(local_delay, int)
        or local_delay < 0
    ):
        raise ValueError(
            "local.startup_delay_seconds must be a non-negative integer"
        )
    environment_script = getattr(ctx, "environment_script", None)
    if environment_script is not None:
        if not environment_script.is_file():
            raise FileNotFoundError(
                "launcher.environment_script does not exist or is not a file: "
                f"{environment_script}"
            )
        if not os.access(environment_script, os.R_OK):
            raise PermissionError(
                "launcher.environment_script is not readable: "
                f"{environment_script}"
            )
        if ctx.slurm.get("modules"):
            raise ValueError(
                "launcher.environment_script and launcher.slurm.modules are "
                "mutually exclusive. Load modules in the environment script "
                "or list them under slurm.modules, but not both."
            )
    validate_container_settings(getattr(ctx, "container", None))
    validate_slurm_config(ctx.slurm)
    if ctx.slurm:
        slurm_settings_for_stage(
            ctx.slurm,
            "calibration",
            workers=calibration_worker_count(ctx),
        )
    validate_sandbox_config(ctx.sandbox_cfg)
    validate_mapping_config(ctx.map_cfg)
    validate_project_paths(ctx)


def validate_project_paths(ctx: LauncherContext) -> None:
    if not ctx.input_dir.exists():
        raise FileNotFoundError(
            "general.input_dir does not exist: "
            f"{ctx.input_dir}. Update general.input_dir in "
            f"{ctx.launcher_config_file}."
        )
    if not ctx.input_dir.is_dir():
        raise NotADirectoryError(
            f"general.input_dir is not a directory: {ctx.input_dir}"
        )

    if ctx.output_dir.exists():
        if not ctx.output_dir.is_dir():
            raise NotADirectoryError(
                f"general.output_dir is not a directory: {ctx.output_dir}"
            )
        return

    existing_parent = ctx.output_dir.parent
    while (
        not existing_parent.exists()
        and existing_parent != existing_parent.parent
    ):
        existing_parent = existing_parent.parent
    if not existing_parent.is_dir() or not os.access(existing_parent, os.W_OK):
        raise PermissionError(
            "general.output_dir cannot be created: "
            f"{ctx.output_dir}. The nearest existing parent is not writable: "
            f"{existing_parent}. Update general.output_dir in "
            f"{ctx.launcher_config_file}."
        )


def resolve_launcher_hydrofabric(ctx: LauncherContext, gage_id: str) -> Path:
    resource_layout = ctx.sandbox_cfg["general"].get(
        "resource_layout",
        "gage",
    )
    if resource_layout == "gage":
        return find_gpkg_file(ctx.input_dir / gage_id)

    candidates = [
        path
        for path in sorted(resource_hydrofabric_dir(ctx.input_dir).glob("*.gpkg"))
        if resource_id(path) == gage_id
    ]
    if not candidates:
        raise FileNotFoundError(
            f"No geopackage found for gage {gage_id} under "
            f"{resource_hydrofabric_dir(ctx.input_dir)}"
        )
    if len(candidates) > 1:
        raise ValueError(
            f"Multiple geopackages found for gage {gage_id}: "
            f"{', '.join(str(path) for path in candidates)}"
        )
    return candidates[0]


def resolve_launcher_forcing(
    ctx: LauncherContext,
    gage_id: str,
) -> Path:
    forcings = ctx.sandbox_cfg.get("forcings") or {}
    forcing_time = normalize_forcing_time_config(forcings.get("time"))
    start_year = parse_timestamp(
        forcing_time["start_time"],
        "forcings.time.start",
    ).year
    end_year = parse_timestamp(
        forcing_time["end_time"],
        "forcings.time.end",
    ).year + 1
    resource_layout = ctx.sandbox_cfg["general"].get(
        "resource_layout",
        "gage",
    )

    configured_path = forcings.get("forcing_dir")
    if configured_path:
        if not has_gage_placeholder(configured_path) and len(ctx.map_cfg["mapping"]) > 1:
            raise ValueError(
                "forcings.forcing_dir must contain <gage_id> for a "
                "multi-gage launcher campaign"
            )
        forcing_path = (
            render_gage_path(configured_path, gage_id)
            if has_gage_placeholder(configured_path)
            else Path(configured_path)
        )
    else:
        resource = (
            ctx.input_dir / gage_id
            if resource_layout == "gage"
            else Path(gage_id)
        )
        forcing_path = forcing_dir_for_resource(
            ctx.input_dir,
            resource,
            start_year,
            end_year,
            resource_layout,
        )

    forcing_format = str(forcings.get("format", ".nc")).lower()
    if forcing_format == ".csv":
        if not forcing_path.is_dir():
            raise FileNotFoundError(
                f"CSV forcing directory does not exist: {forcing_path}"
            )
        return forcing_path

    rechunk_enabled = bool(forcings.get("rechunk", True))
    forcing_path = resolve_netcdf_forcing_pattern(
        forcing_path,
        rechunk_enabled=rechunk_enabled,
    )
    if not forcing_path.exists():
        raise FileNotFoundError(
            f"Forcing directory or file does not exist: {forcing_path}"
        )
    if forcing_path.is_dir():
        forcing_file = select_netcdf_forcing_file(
            forcing_path,
            use_corrected=bool(forcings.get("use_corrected", True)),
        )
    elif forcing_path.suffix.lower() == ".nc":
        forcing_file = forcing_path
    else:
        raise ValueError(
            f"NetCDF forcing path must resolve to a .nc file: {forcing_path}"
        )
    return select_prepared_forcing_file(
        forcing_file,
        rechunk_enabled=rechunk_enabled,
    )


def validate_container_settings(container: ContainerSettings | None) -> None:
    """The image file and the extra folders of launcher.container exist."""
    if container is None:
        return
    if container.image_is_file and not Path(container.image).is_file():
        raise FileNotFoundError(
            "launcher.container.image does not exist or is not a file: "
            f"{container.image}\nMake it with: apptainer pull "
            "nextgen-sandbox.sif docker://ghcr.io/ajkhattak/nextgen-sandbox"
        )
    for folder in container.bind:
        if not folder.is_dir():
            raise NotADirectoryError(
                f"launcher.container.bind folder does not exist: {folder}"
            )


def validate_launcher_resources(
    ctx: LauncherContext,
    *,
    verbose: bool = False,
) -> None:
    errors = []
    if getattr(ctx, "container", None) is not None:
        try:
            container_runtime()
        except FileNotFoundError as error:
            errors.append(f"container: {error}")
        for problem in (
            container_image_problem(ctx.container),
            container_data_dir_problem(ctx),
        ):
            if problem is not None:
                errors.append(f"container: {problem}")
    resolved = []
    for gage_id in ctx.map_cfg["mapping"]:
        try:
            hydrofabric = resolve_launcher_hydrofabric(ctx, gage_id)
        except (
            FileNotFoundError,
            NotADirectoryError,
            TypeError,
            ValueError,
        ) as error:
            hydrofabric = None
            errors.append(f"{gage_id} hydrofabric: {error}")

        try:
            forcing = resolve_launcher_forcing(ctx, gage_id)
        except (
            FileNotFoundError,
            NotADirectoryError,
            TypeError,
            ValueError,
        ) as error:
            forcing = None
            errors.append(f"{gage_id} forcing: {error}")

        resolved.append((gage_id, hydrofabric, forcing))

    observations = ctx.sandbox_cfg.get("observations") or {}
    if observations:
        from sandbox_workflow.observations import ObservationLoader

        try:
            ObservationLoader(
                observations=observations,
                config_dir=ctx.launcher_dir,
            ).validate(list(ctx.map_cfg["mapping"]))
        except (FileNotFoundError, TypeError, ValueError) as error:
            errors.append(f"observations: {error}")

    if verbose:
        print("\nResource preflight")
        print("------------------")
        for gage_id, hydrofabric, forcing in resolved:
            print(f"{gage_id} | hydrofabric: {hydrofabric or 'MISSING'}")
            print(f"{gage_id} | forcing    : {forcing or 'MISSING'}")
        if observations:
            status = "valid" if not any(
                error.startswith("observations:") for error in errors
            ) else "INVALID"
            print(f"observations | {status}")

    if errors:
        details = "\n".join(f"  - {error}" for error in errors)
        raise FileNotFoundError(
            "Launcher resource preflight failed:\n" + details
        )


def validate_slurm_config(slurm: dict[str, Any]) -> None:
    if not slurm:
        return

    unknown_slurm = sorted(
        set(slurm)
        - {
            "account",
            "partition",
            "mpi_tasks",
            "max_active_jobs",
            "max_total_mpi_tasks",
            "max_total_allocated_cpus",
            "max_failed_attempts",
            "startup_delay_seconds",
            "modules",
            "environment",
            "coordinator",
            "calibration",
            "validation",
        }
    )
    if unknown_slurm:
        raise ValueError(
            f"slurm contains unsupported field(s): {', '.join(unknown_slurm)}"
        )
    if "mpi_tasks" in slurm and slurm["mpi_tasks"] != "auto":
        raise ValueError("slurm.mpi_tasks must be: auto")

    modules = slurm.get("modules", [])
    if not isinstance(modules, list) or any(
        not isinstance(module, str) or not module.strip()
        for module in modules
    ):
        raise ValueError("slurm.modules must be a list of non-empty module names")

    environment = slurm.get("environment", {})
    if not isinstance(environment, dict):
        raise ValueError("slurm.environment must be a mapping of names to values")
    reserved_environment = {
        "LAUNCHER_CONFIG",
        "SANDBOX_ENV",
        "SANDBOX_FILE",
        "SANDBOX_PROFILE",
        "SANDBOX_STAGE",
        "START_DELAY",
    }
    for name, value in environment.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*",
            name,
        ):
            raise ValueError(
                f"Invalid environment variable name in slurm.environment: {name!r}"
            )
        if name in reserved_environment:
            raise ValueError(
                f"slurm.environment cannot override launcher variable {name}"
            )
        if value is None or isinstance(value, (dict, list)):
            raise ValueError(
                f"slurm.environment.{name} must be a scalar value"
            )
    for field_name in (
        "max_active_jobs",
        "max_total_mpi_tasks",
        "max_total_allocated_cpus",
        "max_failed_attempts",
    ):
        value = slurm.get(field_name)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 1
        ):
            raise ValueError(f"slurm.{field_name} must be a positive integer")
    slurm_delay = slurm.get("startup_delay_seconds")
    if (
        isinstance(slurm_delay, bool)
        or not isinstance(slurm_delay, int)
        or slurm_delay < 0
    ):
        raise ValueError(
            "slurm.startup_delay_seconds must be a non-negative integer"
        )

    coordinator_value = slurm.get("coordinator")
    if coordinator_value is None:
        coordinator = {}
    elif not isinstance(coordinator_value, dict):
        raise TypeError("slurm.coordinator must be a YAML dictionary/object")
    else:
        coordinator = coordinator_value
    unknown_coordinator = sorted(
        set(coordinator)
        - {
            "mode",
            "poll_interval_seconds",
            "renew_before_seconds",
            "time",
            "memory",
        }
    )
    if unknown_coordinator:
        raise ValueError(
            "slurm.coordinator contains unsupported field(s): "
            f"{', '.join(unknown_coordinator)}"
        )
    mode = coordinator.get("mode", "persistent")
    if mode != "persistent":
        raise ValueError("slurm.coordinator.mode must be: persistent")
    coordinator_intervals = {}
    for field_name, default in (
        ("poll_interval_seconds", DEFAULT_COORDINATOR_POLL_SECONDS),
        ("renew_before_seconds", DEFAULT_COORDINATOR_RENEW_SECONDS),
    ):
        value = coordinator.get(field_name, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(
                f"slurm.coordinator.{field_name} must be a positive integer"
            )
        coordinator_intervals[field_name] = value
    if (
        coordinator_intervals["renew_before_seconds"]
        <= coordinator_intervals["poll_interval_seconds"]
    ):
        raise ValueError(
            "slurm.coordinator.renew_before_seconds must be greater than "
            "slurm.coordinator.poll_interval_seconds"
        )
    value = coordinator.get("time", "1-00:00:00")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("slurm.coordinator.time must be a non-empty string")
    if "memory" in coordinator:
        value = coordinator["memory"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                "slurm.coordinator.memory must be a non-empty string when provided"
            )

    for stage in ("calibration", "validation"):
        settings = slurm.get(stage)
        if not isinstance(settings, dict):
            raise ValueError(
                f"slurm.{stage} must be provided as a mapping with explicit "
                "time and memory settings"
            )
        allowed_settings = {"time", "memory", "mem_per_cpu"}
        unknown_settings = sorted(set(settings) - allowed_settings)
        if unknown_settings:
            raise ValueError(
                f"slurm.{stage} contains unsupported field(s): "
                f"{', '.join(unknown_settings)}"
            )
        if not isinstance(settings.get("time"), str) or not settings["time"].strip():
            raise ValueError(f"slurm.{stage}.time must be provided")
        memory_fields = {"memory", "mem_per_cpu"} & settings.keys()
        if len(memory_fields) != 1:
            raise ValueError(
                f"slurm.{stage} must specify exactly one of memory or mem_per_cpu"
            )
        field_name = memory_fields.pop()
        value = settings[field_name]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"slurm.{stage}.{field_name} must be provided")
        if field_name == "mem_per_cpu":
            scale_slurm_memory(value, 2, field_name="mem_per_cpu", stage=stage)


def slurm_settings_for_stage(
    slurm: dict[str, Any],
    stage: str,
    *,
    workers: int = 1,
    model_mpi_tasks: int = 1,
) -> dict[str, Any]:
    if stage not in {"calibration", "validation"}:
        raise ValueError(f"Unsupported launcher stage: {stage}")

    settings = {
        key: slurm[key]
        for key in ("account", "partition", "mpi_tasks")
        if key in slurm
    }
    settings.update(slurm[stage])
    per_cpu = settings.pop("mem_per_cpu", None)
    if per_cpu is not None:
        task_count = model_mpi_tasks * (workers if stage == "calibration" else 1)
        settings["memory"] = scale_slurm_memory(
            per_cpu, task_count, field_name="mem_per_cpu", stage=stage
        )
    elif stage == "calibration" and workers > 1:
        settings["memory"] = scale_slurm_memory(settings["memory"], workers)
    return settings


def scale_slurm_memory(
    value: str,
    workers: int,
    *,
    field_name: str = "memory",
    stage: str = "calibration",
) -> str:
    """Scale a Slurm memory request by the number of workers or MPI tasks."""
    if workers < 1:
        raise ValueError("Memory multiplier must be greater than zero")

    text = str(value).strip()
    if workers == 1:
        return text

    match = re.fullmatch(r"(?P<size>\d+)(?P<unit>[KMGT]?)", text, re.IGNORECASE)
    if match is None:
        raise ValueError(
            f"slurm.{stage}.{field_name} must be an integer with an optional "
            "K, M, G, or T suffix when scaled; "
            f"received {value!r}"
        )
    size = int(match.group("size"))
    if size < 1:
        raise ValueError(f"slurm.{stage}.{field_name} must be greater than zero")
    unit = match.group("unit").upper()
    return f"{size * workers}{unit}"


def slurm_walltime_seconds(value: str) -> int | None:
    """Parse common Slurm walltime forms without constraining Slurm itself."""
    text = str(value).strip()
    if text.isdigit():
        return int(text) * 60

    match = re.fullmatch(
        r"(?:(?P<days>\d+)-)?(?P<hours>\d{1,2}):(?P<minutes>\d{2})(?::(?P<seconds>\d{2}))?",
        text,
    )
    if match is None:
        return None

    days = int(match.group("days") or 0)
    hours = int(match.group("hours"))
    minutes = int(match.group("minutes"))
    seconds = int(match.group("seconds") or 0)
    if minutes >= 60 or seconds >= 60:
        return None
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def format_slurm_walltime(seconds: float) -> str:
    """Return a Slurm walltime string rounded up to a whole minute."""
    total_minutes = max(1, math.ceil(seconds / 60.0))
    days, remainder = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(remainder, 60)
    if days:
        return f"{days}-{hours:02d}:{minutes:02d}:00"
    return f"{hours:02d}:{minutes:02d}:00"


def slurm_settings_for_restart(
    slurm: dict[str, Any],
    output_dir: Path | None,
    progress: ExperimentProgress,
    max_iterations: int,
    *,
    model_mpi_tasks: int = 1,
) -> dict[str, Any]:
    """Size a DDS restart from observed iteration timing when available."""
    settings = slurm_settings_for_stage(
        slurm, "calibration", model_mpi_tasks=model_mpi_tasks
    )
    if output_dir is None:
        return settings

    _, remaining_seconds = estimate_calibration_timing(
        output_dir,
        progress,
        max_iterations,
    )
    if remaining_seconds is None:
        return settings

    requested_seconds = max(
        RESTART_MINIMUM_TIME_SECONDS,
        remaining_seconds * RESTART_TIME_SAFETY_FACTOR
        + RESTART_TIME_BUFFER_SECONDS,
    )
    configured_limit = slurm_walltime_seconds(settings["time"])
    if configured_limit is not None:
        requested_seconds = min(requested_seconds, configured_limit)
    settings["time"] = format_slurm_walltime(requested_seconds)
    return settings


def model_name_to_dir(name: str) -> str:
    return helper.formulation_dir_name(name)


def get_formulations_for_gage(ctx: LauncherContext, gage_id: str) -> list[tuple[str, dict[str, Any]]]:
    formulations = ctx.map_cfg["formulations"]
    groups = ctx.map_cfg.get("groups", {}) or {}
    entries = ctx.map_cfg["mapping"][gage_id]

    names: list[str] = []
    for entry in entries:
        if entry in groups:
            names.extend(groups[entry])
        else:
            names.append(entry)

    return [(name, formulations[name]) for name in names]


def get_calibration_scenarios(
    ctx: LauncherContext,
    gage_id: str,
) -> tuple[CalibrationScenario, ...]:
    return ctx.calibration_scenarios[gage_id]


def launcher_run_units(ctx: LauncherContext) -> list[LauncherRunUnit]:
    units = [
        LauncherRunUnit(
            gage_id=gage_id,
            formulation_name=formulation_name,
            formulation_spec=formulation_spec,
            scenario=scenario,
        )
        for gage_id in ctx.map_cfg["mapping"]
        for formulation_name, formulation_spec in get_formulations_for_gage(
            ctx,
            gage_id,
        )
        for scenario in get_calibration_scenarios(ctx, gage_id)
    ]
    if getattr(ctx, "scenario_execution_mode", "parallel") != "priority":
        return units

    scenario_order = getattr(ctx, "scenario_order", ())
    priority = {name: index for index, name in enumerate(scenario_order)}
    return sorted(
        units,
        key=lambda unit: priority.get(
            unit.scenario.display_name,
            len(priority),
        ),
    )


def experiment_output_dir(
    ctx: LauncherContext,
    model_dir: str,
    scenario_name: str | None = None,
) -> Path:
    model_output_dir = ctx.output_dir / model_dir
    if scenario_name:
        model_output_dir = model_output_dir / scenario_name
    return model_output_dir


def experiment_dirs(
    ctx: LauncherContext,
    model_dir: str,
    scenario_name: str | None = None,
) -> tuple[Path, Path]:
    model_output_dir = experiment_output_dir(ctx, model_dir, scenario_name)
    return model_output_dir / "configs", model_output_dir / ctx.metadata_index_dir_name


def generated_config_paths(exp_config_dir: Path, gage_id: str) -> dict[str, Path]:
    gage_dir = exp_config_dir / gage_id
    return {
        "sandbox_main": gage_dir / f"sandbox_config_{gage_id}.yaml",
        "sandbox_restart": gage_dir / f"sandbox_config_{gage_id}_restart.yaml",
        "pso_settings": gage_dir / f"pso_settings_{gage_id}.yaml",
        "sandbox_pso_warm_start": (
            gage_dir / f"sandbox_config_{gage_id}_pso_warm_start.yaml"
        ),
        "pso_warm_start_settings": (
            gage_dir / f"pso_settings_{gage_id}_warm_start.yaml"
        ),
        "sandbox_validation": gage_dir / f"sandbox_config_{gage_id}_validation.yaml",
    }


def launcher_simulation_label(sandbox_cfg: dict[str, Any]) -> str:
    """Return the optional output suffix requested by the launcher user."""
    value = sandbox_cfg.get("simulation", {}).get("label", "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError("simulation.label must be a string")
    return value.strip()


def generated_configs_need_refresh(
    paths: dict[str, Path],
    *,
    expected_label: str | None = None,
    expected_output_dir: Path | None = None,
    expected_scenario: str | None = None,
    expected_partitioning: dict[str, Any] | None = None,
    expected_optimizer_settings: dict[str, Any] | None = None,
) -> bool:
    """Return whether launcher-owned YAML files use an obsolete schema."""
    if expected_optimizer_settings is not None:
        try:
            if load_yaml(paths["pso_settings"]) != expected_optimizer_settings:
                return True
        except (OSError, yaml.YAMLError, ValueError):
            return True
    expected_tasks = {
        "sandbox_main": ["calibration"],
        "sandbox_restart": ["restart"],
        "sandbox_validation": ["validation"],
    }
    for name, expected in expected_tasks.items():
        path = paths[name]
        if not path.is_file():
            return True
        try:
            config = load_yaml(path)
        except (OSError, yaml.YAMLError, TypeError):
            return True
        if not isinstance(config, dict) or "formulation" in config:
            return True
        if not isinstance(config.get("formulations"), dict):
            return True
        simulation = config.get("simulation", {})
        if simulation.get("tasks") != expected:
            return True
        if expected_output_dir is not None:
            configured_output = config.get("general", {}).get("output_dir")
            if not configured_output or Path(configured_output) != Path(
                expected_output_dir
            ):
                return True
        if simulation.get("scenario") != expected_scenario:
            return True
        if (
            expected_partitioning is not None
            and (simulation.get("partitioning") or {}) != expected_partitioning
        ):
            return True
        if expected_optimizer_settings is not None:
            optimizer = (config.get("calibration") or {}).get("optimizer") or {}
            if optimizer.get("settings_file") != str(paths["pso_settings"].resolve()):
                return True
        if expected_label is not None:
            current_label = simulation.get("label") or ""
            if current_label != expected_label:
                return True
    return False


def gage_sandbox_config(
    ctx: LauncherContext,
    formulation_name: str,
    formulation_spec: dict[str, Any],
    gage_id: str,
    scenario: CalibrationScenario | None = None,
) -> dict[str, Any]:
    """The Sandbox configuration of one gage's calibration."""
    sandbox_cfg = copy.deepcopy(ctx.sandbox_cfg)
    general = sandbox_cfg.setdefault("general", {})
    general["output_dir"] = str(ctx.output_dir)
    general["gages"] = {
        "option": "ids",
        "ids": [gage_id],
    }
    sandbox_cfg.pop("formulation", None)
    sandbox_cfg["formulations"] = {
        formulation_name: copy.deepcopy(formulation_spec)
    }
    simulation = sandbox_cfg.setdefault("simulation", {})
    simulation["gages"] = [gage_id]
    simulation["tasks"] = ["calibration"]
    simulation["label"] = launcher_simulation_label(sandbox_cfg)
    simulation.pop("scenario", None)
    if scenario is not None:
        simulation["scenario"] = scenario.name
        simulation.setdefault("time", {})["calibration"] = (
            copy.deepcopy(scenario.calibration)
        )
    return sandbox_cfg


def generate_config_files_for_gage(
    ctx: LauncherContext,
    formulation_name: str,
    formulation_spec: dict[str, Any],
    model_dir: str,
    gage_id: str,
    exp_config_dir: Path,
    metadata_index_dir: Path,
    *,
    scenario: CalibrationScenario | None = None,
    dryrun: bool = False,
    configure: bool = True,
) -> None:
    sandbox_cfg = gage_sandbox_config(
        ctx, formulation_name, formulation_spec, gage_id, scenario
    )
    simulation_label = sandbox_cfg["simulation"]["label"]
    scenario_name = scenario.name if scenario else None
    output_dir = experiment_output_dir(ctx, model_dir, scenario_name)
    paths = generated_config_paths(exp_config_dir, gage_id)

    if dryrun:
        print(
            f"[DRYRUN] Would generate configs for {gage_id} / "
            f"{formulation_name} / {scenario.display_name if scenario else 'default'}: "
            f"{paths['sandbox_main']}"
        )
        return

    paths["sandbox_main"].parent.mkdir(parents=True, exist_ok=True)
    metadata_index_dir.mkdir(parents=True, exist_ok=True)

    optimizer_settings = getattr(ctx, "optimizer_settings", None)
    if optimizer_settings is not None:
        # The job reads the settings when it starts, in a container from the
        # image's files. This copy keeps it on the values its resources are for.
        with paths["pso_settings"].open("w") as file:
            yaml.safe_dump(
                optimizer_settings, file, default_flow_style=False, sort_keys=False
            )
        sandbox_cfg["calibration"]["optimizer"]["settings_file"] = str(
            paths["pso_settings"].resolve()
        )

    with paths["sandbox_main"].open("w") as file:
        yaml.safe_dump(sandbox_cfg, file, default_flow_style=False, sort_keys=False)

    sandbox_restart_cfg = copy.deepcopy(sandbox_cfg)
    sandbox_restart_cfg["simulation"]["tasks"] = ["restart"]
    output_name = (
        f"{gage_id}_{simulation_label}"
        if simulation_label
        else gage_id
    )
    sandbox_restart_cfg["simulation"]["restart_dir"] = str(
        output_dir / output_name
    )
    with paths["sandbox_restart"].open("w") as file:
        yaml.safe_dump(
            sandbox_restart_cfg,
            file,
            default_flow_style=False,
            sort_keys=False,
        )

    sandbox_val_cfg = copy.deepcopy(sandbox_cfg)
    sandbox_val_cfg["simulation"]["tasks"] = ["validation"]
    with paths["sandbox_validation"].open("w") as file:
        yaml.safe_dump(sandbox_val_cfg, file, default_flow_style=False, sort_keys=False)

    if configure:
        subprocess.run(
            command_with_launcher_environment(
                ctx,
                sandbox_command(
                    ctx,
                    ["--conf", "-i", str(paths["sandbox_main"])],
                ),
            ),
            check=True,
        )


def get_max_iter(exp_config_dir: Path, gage_id: str) -> int:
    sandbox_file = generated_config_paths(exp_config_dir, gage_id)["sandbox_main"]
    if not sandbox_file.exists():
        return 0
    cfg = load_yaml(sandbox_file)
    return int(cfg["calibration"]["optimizer"]["iterations"])


def read_metadata_index_file(metadata_index_dir: Path, gage_id: str) -> dict[str, Any] | None:
    metadata_file = metadata_index_dir / f"run_{gage_id}.yml"
    if not metadata_file.exists():
        return None
    return load_yaml(metadata_file)


def parse_best_params(path: Path) -> tuple[int, float]:
    """The iteration and objective value in ngen-cal's best_params.txt."""
    lines = [line.strip() for line in path.read_text().splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"{path} is empty")
    if len(lines) < 3:
        raise ValueError(f"{path} has {len(lines)} line(s); expected at least 3")

    def value(line: str) -> str:
        return line.split("=", 1)[1].strip() if "=" in line else line.strip()

    try:
        return int(float(value(lines[0]))), round(float(value(lines[2])), 3)
    except ValueError as error:
        raise ValueError(
            f"{path} does not hold an iteration and an objective value ({error})"
        ) from error


def calibration_algorithm(metadata: dict[str, Any]) -> str | None:
    sandbox_config = metadata.get("sandbox_config")
    if not sandbox_config:
        return None

    config_path = Path(sandbox_config)
    if not config_path.is_file():
        return None

    config = load_yaml(config_path)
    algorithm = (
        (config.get("calibration") or {})
        .get("optimizer", {})
        .get("algorithm")
    )
    return str(algorithm).lower() if algorithm else None


def pso_best_params_files(output_dir: Path) -> list[Path]:
    candidates = [output_dir / "pso_global_best" / "best_params.txt"]
    candidates.extend(
        worker_dir / "pso_global_best" / "best_params.txt"
        for worker_dir in sorted(output_dir.glob("*_worker"))
    )
    return [path for path in candidates if path.is_file()]


def pso_completed_generations(output_dir: Path, current_iteration: int) -> int:
    progress_file = output_dir / "pso_progress.json"
    if not progress_file.is_file():
        return current_iteration + 1

    try:
        progress = json.loads(progress_file.read_text())
    except json.JSONDecodeError as error:
        raise ValueError(f"{progress_file} is not valid JSON ({error})") from error
    completed = progress.get("completed_generations") if isinstance(progress, dict) else None
    if isinstance(completed, bool) or not isinstance(completed, int) or completed < 0:
        raise ValueError(
            f"{progress_file} has no valid completed_generations"
        )
    return completed


@dataclass(frozen=True)
class ProgressRepair:
    """A rebuilt best_params.txt, to replace an unreadable one."""

    path: Path
    content: str
    source: str
    summary: str


@dataclass(frozen=True)
class BestParamsRecovery:
    """What can be done about an unreadable best_params.txt."""

    current_iteration: int | None = None
    objective_value: float | None = None
    repair: ProgressRepair | None = None
    note: str | None = None


def _checkpoint_columns(worker_dir: Path) -> dict[Path, set[str]]:
    """The column names of each checkpoint in a worker directory."""
    try:
        import pyarrow.parquet as parquet
    except ImportError as error:
        raise ValueError(f"pyarrow is needed to read checkpoints ({error})") from error

    state_files = sorted(worker_dir.glob("*_parameter_df_state.parquet"))
    if not state_files:
        raise ValueError(f"{worker_dir} has no *_parameter_df_state.parquet checkpoint")
    columns = {}
    for state_file in state_files:
        try:
            columns[state_file] = set(parquet.read_schema(state_file).names)
        except Exception as error:  # pyarrow raises several error types
            raise ValueError(f"{state_file} cannot be read ({error})") from error
    return columns


def _calibration_target(output_dir: Path) -> str | float:
    """The calibration target (min, max, or a value); Sandbox writes min."""
    config_file = output_dir / "configs" / "calibration" / "ngen-cal_calib_config.yaml"
    target: Any = "min"
    if config_file.is_file():
        config = load_yaml(config_file) or {}
        target = ((config.get("model") or {}).get("eval_params") or {}).get("target", "min")
    if target in ("min", "max"):
        return target
    if isinstance(target, (int, float)) and not isinstance(target, bool):
        return float(target)
    raise ValueError(f"unsupported calibration target {target!r} in {config_file}")


def _objective_log_scores(objective_log: Path) -> dict[int, float]:
    """Each logged iteration's score; a cut-off last line is ignored."""
    if not objective_log.is_file():
        raise ValueError(f"{objective_log} is missing")
    text = objective_log.read_text()
    lines = text.splitlines()
    if text and not text.endswith("\n"):
        # ngen-cal ends each line with a newline: the last line was cut off
        # while it was written, and its score may be incomplete.
        lines = lines[:-1]
    scores: dict[int, float] = {}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        fields = [field.strip() for field in line.split(",")]
        try:
            if len(fields) != 2:
                raise ValueError(line)
            scores[int(fields[0])] = float(fields[1])
        except ValueError:
            raise ValueError(f"{objective_log} line {number} is malformed: {line!r}") from None
    if not scores:
        raise ValueError(f"{objective_log} has no complete iterations")
    return scores


def _best_iteration(scores: dict[int, float], target: str | float) -> tuple[int, float]:
    """The best iteration as ngen-cal chooses it: the latest of equal scores."""
    best_iteration: int | None = None
    best_score = float("-inf") if target == "max" else float("inf")
    for iteration in sorted(scores):
        score = scores[iteration]
        if target == "min":
            better = score <= best_score
        elif target == "max":
            better = score >= best_score
        else:
            better = abs(score - target) <= abs(best_score - target)
        if better:
            best_iteration, best_score = iteration, score
    if best_iteration is None:
        raise ValueError("the objective log has no finite scores")
    return best_iteration, best_score


def recover_best_params(
    best_params: Path,
    output_dir: Path,
    algorithm: str | None,
) -> BestParamsRecovery:
    """Rebuild an unreadable best_params.txt from what ngen-cal writes alongside it.

    DDS logs every iteration's score in objective_log.txt and keeps every
    iteration's parameters in the checkpoint, so best_params.txt can be
    rebuilt from them. A PSO run in progress resumes from the saved swarm in
    pso_progress.json and does not read best_params.txt; a finished PSO run's
    file is rebuilt in the form ngen-cal writes at the end. Raises ValueError
    when the other files cannot support a rebuild.
    """
    worker_dir = best_params.parent
    if algorithm == "pso":
        progress_file = output_dir / "pso_progress.json"
        try:
            progress = json.loads(progress_file.read_text())
            completed = progress["completed_generations"]
            score = float(progress["global_best"]["score"])
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{progress_file} cannot be used ({error})") from error
        if isinstance(completed, bool) or not isinstance(completed, int) or completed < 0:
            raise ValueError(f"{progress_file} has no valid completed_generations")
        columns = _checkpoint_columns(worker_dir)
        if all("global_best" in names for names in columns.values()):
            return BestParamsRecovery(
                current_iteration=completed,
                objective_value=round(score, 3),
                repair=ProgressRepair(
                    path=best_params,
                    content=f"{completed}\nglobal_best\n{score}\n",
                    source=progress_file.name,
                    summary=f"generation {completed}, best score {score}",
                ),
            )
        if not progress.get("optimizer_state"):
            raise ValueError(
                f"{progress_file} has no saved swarm, so a restart would need "
                f"{best_params.name}"
            )
        return BestParamsRecovery(
            current_iteration=completed,
            objective_value=round(score, 3),
            note=(
                f"{best_params} cannot be read; the PSO run resumes from the "
                f"saved swarm in {progress_file.name}"
            ),
        )

    objective_log = worker_dir / "objective_log.txt"
    scores = _objective_log_scores(objective_log)
    last_iteration = max(scores)
    best_iteration, best_score = _best_iteration(scores, _calibration_target(output_dir))
    for state_file, names in _checkpoint_columns(worker_dir).items():
        for iteration in (last_iteration, best_iteration):
            if str(iteration) not in names:
                raise ValueError(f"{state_file.name} has no column for iteration {iteration}")
    return BestParamsRecovery(
        repair=ProgressRepair(
            path=best_params,
            content=f"{last_iteration}\n{best_iteration}\n{best_score}\n",
            source=objective_log.name,
            summary=(
                f"iteration {last_iteration}, best iteration {best_iteration} "
                f"(score {best_score})"
            ),
        ),
    )


def apply_progress_repair(repair: ProgressRepair) -> Path:
    """Write a rebuilt file, keeping the damaged one beside it.

    The damaged file is copied first and the rebuilt one then renamed into
    place, so the experiment never lacks a best_params.txt, whose absence
    would make it look unstarted. This is the one file in a calibration
    worker directory that the launcher writes.
    """
    stamp = time.strftime("%Y%m%d%H%M%S")
    backup = repair.path.with_name(f"{repair.path.name}.damaged-{stamp}")
    shutil.copy2(repair.path, backup)
    temporary = repair.path.with_name(f".{repair.path.name}.rebuilt")
    with temporary.open("w") as stream:
        stream.write(repair.content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, repair.path)
    return backup


def get_experiment_progress(
    metadata_index_dir: Path,
    gage_id: str,
    *,
    status: bool = False,
) -> ExperimentProgress:
    metadata = read_metadata_index_file(metadata_index_dir, gage_id)
    if metadata is None:
        return ExperimentProgress(configured=False)

    output_dir = Path(metadata["output_dir"])
    algorithm = calibration_algorithm(metadata)
    pso_files = pso_best_params_files(output_dir)
    if algorithm == "pso" or (algorithm is None and pso_files):
        algorithm = "pso"
        best_param_files = pso_files
    else:
        best_param_files = list(output_dir.glob("*_worker/best_params.txt"))

    best_param_files = sorted(
        best_param_files,
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    if not best_param_files:
        if not status:
            print(f"INFO: [{gage_id}] Calibration has not started.")
        manifest = (
            output_dir
            / "configs"
            / "calibration"
            / "configuration_manifest.yml"
        )
        return ExperimentProgress(
            configured=manifest.is_file(),
            algorithm=algorithm,
        )

    best_params = best_param_files[0]
    progress_note = None
    try:
        current_iteration, objective_value = parse_best_params(best_params)
    except (OSError, ValueError) as error:
        # Progress exists but cannot be read. Never treat the experiment as
        # unstarted, which would restart it from iteration 0: rebuild the file
        # from what ngen-cal writes alongside it, or block the experiment.
        try:
            recovery = recover_best_params(best_params, output_dir, algorithm)
        except (OSError, ValueError) as reason:
            return ExperimentProgress(
                configured=True,
                algorithm=algorithm,
                worker_dir=best_params.parent,
                progress_error=f"{error}; it cannot be rebuilt automatically: {reason}",
            )
        if recovery.repair is not None:
            return ExperimentProgress(
                configured=True,
                algorithm=algorithm,
                worker_dir=best_params.parent,
                progress_error=str(error),
                repair=recovery.repair,
            )
        current_iteration = recovery.current_iteration
        objective_value = recovery.objective_value
        progress_note = recovery.note
    state_files = sorted(
        best_params.parent.glob("*_parameter_df_state.parquet"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    checkpoint_file = state_files[0] if state_files else None
    checkpoint_error = (
        parquet_checkpoint_error(checkpoint_file)
        if checkpoint_file is not None
        else None
    )
    if checkpoint_error is not None:
        checkpoint_file = None
    completed_iterations = current_iteration
    progress_error = None
    if algorithm == "pso":
        try:
            completed_iterations = pso_completed_generations(output_dir, current_iteration)
        except (OSError, ValueError) as error:
            completed_iterations = None
            progress_error = str(error)

    return ExperimentProgress(
        configured=True,
        current_iteration=current_iteration,
        completed_iterations=completed_iterations,
        objective_value=objective_value,
        checkpoint_file=checkpoint_file,
        checkpoint_error=checkpoint_error,
        algorithm=algorithm,
        worker_dir=best_params.parent,
        progress_error=progress_error,
        progress_note=progress_note,
    )


def get_num_cpus(metadata_index_dir: Path, gage_id: str) -> int:
    metadata = read_metadata_index_file(metadata_index_dir, gage_id)
    if metadata is None:
        return 1
    return int(metadata.get("num_cpus", 1))


def refresh_partition_metadata(
    ctx: LauncherContext,
    metadata_index_dir: Path,
    gage_id: str,
) -> None:
    metadata_path = metadata_index_dir / f"run_{gage_id}.yml"
    metadata = load_yaml(metadata_path)
    gpkg_file = find_gpkg_file(Path(metadata["input_dir"]))
    partitioning = (
        ctx.sandbox_cfg.get("simulation", {}).get("partitioning") or {}
    )
    metadata["num_cpus"] = helper.prepare_basin_partitioning(
        REPO_ROOT,
        gpkg_file,
        partitioning,
        create_par_file=False,
    )

    metadata_files = [metadata_path]
    metadata_name = (
        ctx.sandbox_cfg.get("simulation", {})
        .get("outputs", {})
        .get("metadata", {})
        .get("file", "simulation_metadata.yml")
    )
    output_metadata_path = Path(metadata["output_dir"]) / metadata_name
    if output_metadata_path.is_file():
        metadata_files.append(output_metadata_path)

    for path in metadata_files:
        current = load_yaml(path)
        current["num_cpus"] = metadata["num_cpus"]
        with path.open("w") as file:
            yaml.safe_dump(current, file, default_flow_style=False, sort_keys=False)


def prepare_pso_warm_start_config(
    paths: dict[str, Path],
    checkpoint_file: Path,
    completed_generations: int,
) -> Path:
    sandbox_config = load_yaml(paths["sandbox_main"])
    calibration = sandbox_config.get("calibration") or {}
    optimizer = calibration.get("optimizer") or {}
    if str(optimizer.get("algorithm", "")).strip().lower() != "pso":
        raise ValueError(
            "Cannot prepare a PSO warm start from a non-PSO sandbox config: "
            f"{paths['sandbox_main']}"
        )

    settings_value = optimizer.get("settings_file")
    if settings_value:
        settings_file = Path(settings_value).expanduser()
        if not settings_file.is_absolute():
            settings_file = (
                paths["sandbox_main"].resolve().parent / settings_file
            ).resolve()
    else:
        settings_file = REPO_ROOT / "configs" / "optimizers" / "pso.yaml"

    settings = load_yaml(settings_file)
    initialization = settings.setdefault("initialization", {})
    if not isinstance(initialization, dict):
        raise TypeError(
            f"PSO initialization must be a mapping in {settings_file}"
        )
    initialization["best_path"] = str(checkpoint_file.resolve())
    initialization["start_generation"] = completed_generations

    warm_settings_file = paths["pso_warm_start_settings"]
    warm_settings_file.parent.mkdir(parents=True, exist_ok=True)
    with warm_settings_file.open("w") as file:
        yaml.safe_dump(settings, file, default_flow_style=False, sort_keys=False)

    optimizer["settings_file"] = str(warm_settings_file.resolve())
    simulation = sandbox_config.setdefault("simulation", {})
    simulation["tasks"] = ["calibration"]
    simulation.pop("restart_dir", None)

    warm_config_file = paths["sandbox_pso_warm_start"]
    with warm_config_file.open("w") as file:
        yaml.safe_dump(
            sandbox_config,
            file,
            default_flow_style=False,
            sort_keys=False,
        )

    print(
        f"INFO: Resuming PSO from generation {completed_generations} "
        f"using {checkpoint_file}."
    )
    return warm_config_file


def prepare_dds_restart_config(
    paths: dict[str, Path],
    checkpoint_file: Path,
) -> Path:
    """Point a DDS restart at the exact interrupted-run checkpoint."""
    restart_config_file = paths["sandbox_restart"]
    restart_config = load_yaml(restart_config_file)
    simulation = restart_config.setdefault("simulation", {})
    simulation["tasks"] = ["restart"]
    simulation["restart_dir"] = str(checkpoint_file.resolve())

    with restart_config_file.open("w") as file:
        yaml.safe_dump(
            restart_config,
            file,
            default_flow_style=False,
            sort_keys=False,
        )
    return restart_config_file


def check_validation_exists(metadata_index_dir: Path, gage_id: str, *, status: bool = False) -> bool:
    metadata = read_metadata_index_file(metadata_index_dir, gage_id)
    if metadata is None:
        return False

    output_dir = Path(metadata["output_dir"])
    validation_files = list(output_dir.glob("*_worker/output_sim_obs/sim_obs_validation.*"))
    if validation_files:
        if not status:
            print(f"INFO: [{gage_id}] Validation output found; skipping validation run.")
        return True
    return False


def build_slurm_submit_command(
    worker_script: Path,
    sandbox_file: Path,
    job_name: str,
    num_mpi_tasks: int,
    delay_seconds: int,
    stage: str,
    slurm: dict[str, Any] | None = None,
    log_dir: Path | None = None,
    work_dir: Path | None = None,
) -> list[str]:
    command = [
        "sbatch",
        "--parsable",
        "--no-requeue",
        "--cpus-per-task=1",
        f"--ntasks-per-node={num_mpi_tasks}",
        f"--job-name={job_name}",
    ]
    slurm = slurm or {}
    option_names = {
        "account": "account",
        "partition": "partition",
        "time": "time",
        "memory": "mem",
    }
    for config_name, option_name in option_names.items():
        value = slurm.get(config_name)
        if value is not None and str(value).strip():
            command.append(f"--{option_name}={value}")
    if log_dir is not None:
        command.extend(
            [
                f"--output={log_dir}/%x_%j.out",
                f"--error={log_dir}/%x_%j.err",
            ]
        )
    if work_dir is not None:
        command.append(f"--chdir={work_dir}")
    command.extend(
        [
            "--export=ALL,"
            f"SANDBOX_FILE={sandbox_file},"
            f"SANDBOX_STAGE={stage},"
            f"START_DELAY={delay_seconds}",
            str(worker_script),
        ]
    )
    return command


def render_slurm_worker_script(
    slurm: dict[str, Any],
    environment_script: Path | None = None,
    container_run: list[str] | None = None,
) -> str:
    """The worker job script. container_run is the container command after
    the runtime (run ... <image> sandbox), from launcher.container."""
    lines = [
        "#!/usr/bin/env bash",
        "",
        "set -euo pipefail",
        "",
        'echo "Allocated MPI tasks: ${SLURM_NTASKS:-1}"',
        'echo "CPUs per task: ${SLURM_CPUS_PER_TASK:-1}"',
    ]

    if environment_script is not None:
        lines.extend(
            [
                "",
                f"SANDBOX_PROFILE={shlex.quote(str(environment_script))}",
                'if [ ! -r "$SANDBOX_PROFILE" ]; then',
                '    echo "ERROR: Launcher environment script is not readable: $SANDBOX_PROFILE"',
                "    exit 1",
                "fi",
                'source "$SANDBOX_PROFILE"',
            ]
        )

    modules = slurm.get("modules", [])
    if modules:
        lines.extend(
            [
                "",
                "if ! command -v module >/dev/null 2>&1; then",
                '    echo "ERROR: The module command is unavailable in this Slurm job."',
                "    exit 1",
                "fi",
            ]
        )
        lines.extend(
            f"module load {shlex.quote(module)}"
            for module in modules
        )

    environment = slurm.get("environment", {})
    if environment:
        lines.append("")
        for name, value in environment.items():
            if isinstance(value, bool):
                value = str(value).lower()
            lines.append(f"export {name}={shlex.quote(str(value))}")

    if container_run is not None:
        lines.extend(render_container_worker_lines(environment, container_run))
        return "\n".join(lines) + "\n"

    lines.extend(
        [
            "",
            "unset PYTHONPATH",
            'if [ -z "${SANDBOX_ENV:-}" ]; then',
            '    echo "ERROR: SANDBOX_ENV is not set. Configure launcher.environment_script or source ./sandbox_activate.sh before submitting."',
            "    exit 1",
            "fi",
            "",
            'SANDBOX_PYTHON="$SANDBOX_ENV/bin/python"',
            'SANDBOX_COMMAND="$SANDBOX_ENV/bin/sandbox"',
            'if [ ! -x "$SANDBOX_PYTHON" ] || [ ! -x "$SANDBOX_COMMAND" ]; then',
            '    echo "ERROR: The Sandbox environment is incomplete: $SANDBOX_ENV"',
            '    echo "Run ./bootstrap.sh --sandbox to build it."',
            "    exit 1",
            "fi",
            'export PATH="$SANDBOX_ENV/bin:$PATH"',
            "",
            'if [ -z "${SANDBOX_FILE:-}" ]; then',
            '    echo "ERROR: SANDBOX_FILE must be exported by the launcher."',
            "    exit 1",
            "fi",
            'if [ "${SANDBOX_STAGE:-}" != "calibration" ] && [ "${SANDBOX_STAGE:-}" != "restart" ] && [ "${SANDBOX_STAGE:-}" != "validation" ]; then',
            '    echo "ERROR: SANDBOX_STAGE must be calibration, restart, or validation."',
            "    exit 1",
            "fi",
            "",
            'echo "Python executable: $SANDBOX_PYTHON"',
            'echo "SANDBOX_FILE = $SANDBOX_FILE"',
            'echo "SANDBOX_STAGE = $SANDBOX_STAGE"',
            "",
            'if [ -n "${START_DELAY:-}" ] && [ "$START_DELAY" -gt 0 ]; then',
            '    echo "Applying startup delay: ${START_DELAY}s"',
            '    sleep "$START_DELAY"',
            "fi",
            "",
            'if [ "$SANDBOX_STAGE" = "restart" ] || [ "$SANDBOX_STAGE" = "validation" ]; then',
            '    echo "Generating ${SANDBOX_STAGE} configuration files..."',
            '    "$SANDBOX_COMMAND" --conf -i "$SANDBOX_FILE"',
            "fi",
            '"$SANDBOX_COMMAND" --run -i "$SANDBOX_FILE"',
        ]
    )
    return "\n".join(lines) + "\n"


def render_container_worker_lines(
    environment: dict[str, Any],
    container_run: list[str],
) -> list[str]:
    """Worker steps that run sandbox in launcher.container's image."""
    # The image and "sandbox" come last, after the job's own options.
    options = " ".join(shlex.quote(part) for part in container_run[:-2])
    image = " ".join(shlex.quote(part) for part in container_run[-2:])
    lines = [
        "",
        "unset PYTHONPATH",
        "if command -v apptainer >/dev/null 2>&1; then",
        "    CONTAINER_RUNTIME=apptainer",
        "    CONTAINER_ENV_PREFIX=APPTAINERENV_",
        "elif command -v singularity >/dev/null 2>&1; then",
        "    CONTAINER_RUNTIME=singularity",
        "    CONTAINER_ENV_PREFIX=SINGULARITYENV_",
        "else",
        '    echo "ERROR: launcher.container needs apptainer or singularity in this Slurm job."',
        '    echo "Load its module in sandbox_settings.sh, launcher.environment_script, or launcher.slurm.modules."',
        "    exit 1",
        "fi",
    ]
    if environment:
        lines.append("# slurm.environment, passed into the clean container environment")
        lines.extend(
            f'export "${{CONTAINER_ENV_PREFIX}}{name}=${{{name}}}"'
            for name in environment
        )
    lines.extend(
        [
            "# The USGS API key, for runs that download observations",
            f'if [ -n "${{{CONTAINER_KEY}:-}}" ]; then',
            f'    export "${{CONTAINER_ENV_PREFIX}}{CONTAINER_KEY}=${{{CONTAINER_KEY}}}"',
            "fi",
            f'SANDBOX_COMMAND=("$CONTAINER_RUNTIME" {options})',
            "# The job's temporary folder, used by outputs.local_routing_output",
            'case "${TMPDIR:-}" in',
            "    *[:,]*) ;;",
            "    /*)",
            '        if [ -d "$TMPDIR" ] && [ -w "$TMPDIR" ]; then',
            '            SANDBOX_COMMAND+=(--env "TMPDIR=$TMPDIR" --bind "$TMPDIR")',
            "        fi",
            "        ;;",
            "esac",
            f"SANDBOX_COMMAND+=({image})",
            "",
            'if [ -z "${SANDBOX_FILE:-}" ]; then',
            '    echo "ERROR: SANDBOX_FILE must be exported by the launcher."',
            "    exit 1",
            "fi",
            'if [ "${SANDBOX_STAGE:-}" != "calibration" ] && [ "${SANDBOX_STAGE:-}" != "restart" ] && [ "${SANDBOX_STAGE:-}" != "validation" ]; then',
            '    echo "ERROR: SANDBOX_STAGE must be calibration, restart, or validation."',
            "    exit 1",
            "fi",
            "",
            'echo "Container: ${SANDBOX_COMMAND[*]}"',
            'echo "SANDBOX_FILE = $SANDBOX_FILE"',
            'echo "SANDBOX_STAGE = $SANDBOX_STAGE"',
            "",
            'if [ -n "${START_DELAY:-}" ] && [ "$START_DELAY" -gt 0 ]; then',
            '    echo "Applying startup delay: ${START_DELAY}s"',
            '    sleep "$START_DELAY"',
            "fi",
            "",
            'if [ "$SANDBOX_STAGE" = "restart" ] || [ "$SANDBOX_STAGE" = "validation" ]; then',
            '    echo "Generating ${SANDBOX_STAGE} configuration files..."',
            '    "${SANDBOX_COMMAND[@]}" --conf -i "$SANDBOX_FILE"',
            "fi",
            '"${SANDBOX_COMMAND[@]}" --run -i "$SANDBOX_FILE"',
        ]
    )
    return lines


def write_slurm_worker_script(ctx: LauncherContext) -> Path:
    path = worker_script_path(ctx)
    container_run = None
    if getattr(ctx, "container", None) is not None:
        create_container_data_dir(ctx)
        # The runtime is found in the job itself ("$CONTAINER_RUNTIME").
        container_run = container_command(ctx, "RUNTIME", [])[1:]
    content = render_slurm_worker_script(
        ctx.slurm,
        getattr(ctx, "environment_script", None),
        container_run,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != content:
        path.write_text(content)
    path.chmod(0o700)
    return path


def build_launcher_submit_command(
    ctx: LauncherContext,
    dependency_job_ids: tuple[str, ...] = (),
) -> list[str]:
    coordinator = ctx.slurm.get("coordinator") or {}
    coordinator_time = coordinator.get("time", "1-00:00:00")
    coordinator_memory = coordinator.get("memory")
    command = [
        "sbatch",
        "--parsable",
        "--nodes=1",
        "--ntasks=1",
        "--cpus-per-task=1",
        f"--time={coordinator_time}",
        f"--job-name={ctx.campaign_name}_launcher",
        f"--output={ctx.log_dir}/%x_%j.out",
        f"--error={ctx.log_dir}/%x_%j.err",
        f"--chdir={ctx.output_dir}",
    ]
    if coordinator_memory:
        command.append(f"--mem={coordinator_memory}")
    for name in ("account", "partition"):
        value = ctx.slurm.get(name)
        if value is not None and str(value).strip():
            command.append(f"--{name}={value}")
    if dependency_job_ids:
        command.append(
            "--dependency="
            + "?".join(
                f"afterany:{job_id}" for job_id in dependency_job_ids
            )
        )
    exported = [f"LAUNCHER_CONFIG={ctx.launcher_config_file}"]
    environment_script = getattr(ctx, "environment_script", None)
    if environment_script is not None:
        exported.append(f"SANDBOX_PROFILE={environment_script}")
    command.extend(
        [
            "--export=ALL," + ",".join(exported),
            str(LAUNCHER_PACKAGE_DIR / "submit_launcher.sh"),
        ]
    )
    if getattr(ctx, "container", None) is not None:
        # A script argument, not an sbatch option. Renewals use this path too.
        command.append("--container")
    return command


def parse_sbatch_job_id(output: str) -> str:
    text = output.strip()
    if not text:
        raise RuntimeError("Slurm submission did not return a job ID")

    last_line = text.splitlines()[-1].strip()
    if last_line.startswith("Submitted batch job "):
        last_line = last_line.removeprefix("Submitted batch job ").strip()
    job_id = last_line.split(";", 1)[0]
    if not job_id.isdigit():
        raise RuntimeError(
            f"Unable to parse Slurm job ID from sbatch output: {text!r}"
        )
    return job_id


def submission_history_path(ctx: LauncherContext) -> Path:
    return (
        ctx.output_dir
        / "launcher"
        / f"{ctx.campaign_name}_submitted_jobs.jsonl"
    )


def coordinator_state_path(ctx: LauncherContext) -> Path:
    return (
        ctx.output_dir
        / "launcher"
        / f"{ctx.campaign_name}_coordinator_state.yaml"
    )


def coordinator_lock_path(ctx: LauncherContext) -> Path:
    return (
        ctx.output_dir
        / "launcher"
        / f"{ctx.campaign_name}_coordinator.lock"
    )


def reset_launcher_history(ctx: LauncherContext) -> Path | None:
    """Archive campaign tracking while preserving experiment results."""
    expected_names = expected_slurm_job_names(ctx)
    expected_names.add(f"{ctx.campaign_name}_launcher")

    history_path = submission_history_path(ctx)
    if history_path.is_file():
        for line in history_path.read_text().splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            job_name = str(record.get("job_name", "")).strip()
            if job_name:
                expected_names.add(job_name)

    active_jobs = [
        job for job in get_active_slurm_jobs() if job.name in expected_names
    ]
    if active_jobs:
        details = ", ".join(
            f"{job.job_id} ({job.name}, {job.state})" for job in active_jobs
        )
        raise RuntimeError(
            "Cannot reset launcher history while campaign jobs are active: "
            f"{details}. Cancel or wait for these jobs, then retry."
        )

    launcher_dir = history_path.parent
    launcher_dir.mkdir(parents=True, exist_ok=True)
    lock_path = coordinator_lock_path(ctx)
    with lock_path.open("a+") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(
                "Cannot reset launcher history while the campaign "
                "coordinator owns its lock. Cancel or wait for the "
                "coordinator, then retry."
            ) from error

        tracked_files = (
            history_path,
            coordinator_state_path(ctx),
        )
        existing_files = [path for path in tracked_files if path.is_file()]
        archive_dir = None
        if existing_files:
            timestamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
            archive_dir = (
                launcher_dir
                / "archive"
                / f"{ctx.campaign_name}_{timestamp}"
            )
            archive_dir.mkdir(parents=True)
            for path in existing_files:
                path.replace(archive_dir / path.name)

        # An empty history file marks a new campaign generation and prevents
        # legacy log-file discovery from restoring archived Slurm attempts.
        history_path.touch()

    if archive_dir is None:
        print(
            f"No previous launcher history found for '{ctx.campaign_name}'."
        )
    else:
        print(f"Archived previous launcher history: {archive_dir}")
    print("Experiment outputs and logs were preserved.")
    return archive_dir


def write_coordinator_state(
    ctx: LauncherContext,
    *,
    state: str,
    cycle: int,
    started_at: str,
    next_poll_at: str | None = None,
    successor_job_id: str | None = None,
    message: str | None = None,
) -> None:
    path = coordinator_state_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "campaign": ctx.campaign_name,
        "job_id": os.environ.get("SLURM_JOB_ID"),
        "state": state,
        "cycle": cycle,
        "started_at": started_at,
        "last_heartbeat": datetime.now().astimezone().isoformat(),
        "next_poll_at": next_poll_at,
        "successor_job_id": successor_job_id,
        "message": message,
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(yaml.safe_dump(payload, sort_keys=False))
    temporary.replace(path)


def read_coordinator_state(ctx: LauncherContext) -> dict[str, Any] | None:
    path = coordinator_state_path(ctx)
    if not path.is_file():
        return None
    try:
        value = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError):
        return None
    return value if isinstance(value, dict) else None


def record_slurm_submission(
    ctx: LauncherContext,
    *,
    job_id: str,
    job_name: str,
    stage: str,
    timing_baseline_samples: int | None = None,
) -> None:
    path = submission_history_path(ctx)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "job_id": job_id,
        "job_name": job_name,
        "stage": stage,
        "submitted_at": datetime.now().astimezone().isoformat(),
    }
    if timing_baseline_samples is not None:
        record["timing_baseline_samples"] = timing_baseline_samples
    with path.open("a") as file:
        file.write(json.dumps(record, sort_keys=True) + "\n")


def submit_launcher(
    ctx: LauncherContext,
    dependency_job_ids: tuple[str, ...] = (),
) -> str:
    if not ctx.slurm:
        raise ValueError(
            "Slurm submission requires a slurm block in the launcher configuration"
        )
    slurm_limits(ctx.slurm)
    try:
        ctx.output_dir.mkdir(parents=True, exist_ok=True)
        ctx.log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RuntimeError(
            f"Unable to create general.output_dir {ctx.output_dir}: {error}"
        ) from error
    worker_script = write_slurm_worker_script(ctx)
    print(f"Generated Slurm worker script: {worker_script}")
    command = build_launcher_submit_command(ctx, dependency_job_ids)
    if dependency_job_ids:
        print(
            "Scheduling launcher follow-up after worker job(s): "
            f"{', '.join(dependency_job_ids)}"
        )
    else:
        print(f"Submitting launcher campaign '{ctx.campaign_name}'...")
    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "The sbatch command was not found. Submit Slurm campaigns from "
            "an HPC login node with Slurm available."
        ) from error
    except subprocess.CalledProcessError as error:
        details = (error.stderr or error.stdout or str(error)).strip()
        raise RuntimeError(f"Slurm launcher submission failed: {details}") from error
    message = result.stdout.strip()
    if message:
        print(message)
    job_id = parse_sbatch_job_id(result.stdout)
    print(f"Launcher coordinator job ID: {job_id}")
    print(f"Launcher logs: {ctx.log_dir}")
    return job_id


def slurm_coordinator_remaining_seconds() -> int | None:
    value = os.environ.get("SLURM_JOB_END_TIME", "").strip()
    if not value.isdigit():
        return None
    return max(0, int(value) - int(time.time()))


def launcher_invocation(ctx: LauncherContext) -> str:
    return "sandbox-launcher --container" if getattr(ctx, "container", None) else "sandbox-launcher"


def run_persistent_coordinator(ctx: LauncherContext) -> None:
    job_id = os.environ.get("SLURM_JOB_ID", "").strip()
    if not job_id.isdigit():
        raise RuntimeError(
            "The persistent coordinator must run inside a Slurm allocation. "
            f"Start it with '{launcher_invocation(ctx)} submit --config <file>'."
        )

    coordinator = ctx.slurm.get("coordinator") or {}
    poll_seconds = int(
        coordinator.get(
            "poll_interval_seconds",
            DEFAULT_COORDINATOR_POLL_SECONDS,
        )
    )
    renew_seconds = int(
        coordinator.get(
            "renew_before_seconds",
            DEFAULT_COORDINATOR_RENEW_SECONDS,
        )
    )
    started_at = datetime.now().astimezone().isoformat()
    lock_path = coordinator_lock_path(ctx)
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with lock_path.open("a+") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                "[INFO] Another persistent coordinator already owns this "
                f"campaign lock: {lock_path}"
            )
            return

        print(
            "[INFO] Persistent coordinator started: "
            f"job={job_id}, poll={poll_seconds}s, "
            f"renew-before={renew_seconds}s"
        )
        # Once per campaign start: not again in a successor coordinator.
        previous = read_coordinator_state(ctx) or {}
        if str(previous.get("successor_job_id") or "") != job_id:
            try:
                check_container_image(ctx, record=True)
            except Exception as error:
                write_coordinator_state(
                    ctx,
                    state="FAILED",
                    cycle=0,
                    started_at=started_at,
                    message=str(error),
                )
                raise
        cycle = 0
        while True:
            cycle += 1
            print(f"\n=== Coordinator cycle {cycle} @ {datetime.now()} ===")
            write_coordinator_state(
                ctx,
                state="RUNNING",
                cycle=cycle,
                started_at=started_at,
                message="Reconciling campaign state and worker capacity",
            )
            try:
                cycle_result = runner(
                    ctx,
                    use_slurm=True,
                    schedule_followup=False,
                    quiet=True,
                )
            except Exception as error:
                write_coordinator_state(
                    ctx,
                    state="FAILED",
                    cycle=cycle,
                    started_at=started_at,
                    message=str(error),
                )
                raise

            attention = []
            if cycle_result.retry_limited_jobs:
                attention.append(
                    "Automatic retry limits reached: "
                    + ", ".join(cycle_result.retry_limited_jobs)
                )
            if cycle_result.blocked_jobs:
                attention.append(
                    "Blocked until their saved state is fixed (see "
                    f"{launcher_invocation(ctx)} status --blocked --config "
                    f"{getattr(ctx, 'launcher_config_file', '<file>')}): "
                    + ", ".join(cycle_result.blocked_jobs)
                )
            if attention and not cycle_result.incomplete:
                write_coordinator_state(
                    ctx,
                    state="BLOCKED",
                    cycle=cycle,
                    started_at=started_at,
                    message="; ".join(attention),
                )
                print("[WARNING] Coordinator stopped. " + "; ".join(attention))
                return

            if not cycle_result.incomplete:
                write_coordinator_state(
                    ctx,
                    state="COMPLETED",
                    cycle=cycle,
                    started_at=started_at,
                    message="No runnable or active campaign work remains",
                )
                print("[INFO] Campaign coordination is complete.")
                return

            remaining_seconds = slurm_coordinator_remaining_seconds()
            if (
                remaining_seconds is not None
                and remaining_seconds <= renew_seconds
            ):
                successor_job_id = submit_launcher(ctx, (job_id,))
                write_coordinator_state(
                    ctx,
                    state="RENEWING",
                    cycle=cycle,
                    started_at=started_at,
                    successor_job_id=successor_job_id,
                    message=(
                        "Coordinator is approaching its wallclock limit; "
                        "a successor was submitted"
                    ),
                )
                print(
                    "[INFO] Coordinator successor submitted: "
                    f"{successor_job_id}"
                )
                return

            next_poll = datetime.fromtimestamp(
                time.time() + poll_seconds
            ).astimezone().isoformat()
            write_coordinator_state(
                ctx,
                state="SLEEPING",
                cycle=cycle,
                started_at=started_at,
                next_poll_at=next_poll,
                message="; ".join(
                    ["Waiting for the next campaign reconciliation", *attention]
                ),
            )
            print(f"[INFO] Next coordinator poll: {next_poll}")
            time.sleep(poll_seconds)


class ExperimentBlocked(RuntimeError):
    """An experiment whose saved state the launcher cannot use safely.

    The launcher skips such an experiment, keeps running the rest of the
    campaign, and reports the recovery step. It never restarts the experiment
    from iteration 0 on its own.
    """


def experiment_blocking_problem(
    progress: ExperimentProgress,
    max_iter: int,
    stages: tuple[str, ...],
) -> str | None:
    """Explain why an experiment cannot run until someone fixes it, or None."""
    calibration_requested = "calibration" in stages
    worker = (
        str(progress.worker_dir)
        if progress.worker_dir is not None
        else "the experiment's worker directory"
    )
    if progress.progress_error:
        if progress.repair is not None:
            return (
                "Calibration progress was found, but a progress file cannot be "
                f"read: {progress.progress_error}. The launcher rebuilds it "
                f"from {progress.repair.source} the next time it runs "
                f"({progress.repair.summary}), keeping the damaged file."
            )
        return (
            "Calibration progress was found, but a progress file cannot be "
            f"read: {progress.progress_error}. To continue, replace it with a "
            "valid copy; to restart this experiment from iteration 0, move "
            f"{worker} aside."
        )
    if not progress.started:
        if not calibration_requested:
            return (
                "Validation was requested, but calibration has not started. "
                "Run the launcher with simulation.tasks: [calibration] or "
                "simulation.tasks: [calibration, validation] first."
            )
        return None

    recovery = (
        f"To continue, restore a valid *_parameter_df_state.parquet "
        f"checkpoint in {worker}; to restart this experiment from iteration "
        "0, move that directory aside."
    )
    if not progress.checkpoint_available:
        if progress.checkpoint_error:
            return (
                "Calibration progress was found, but its checkpoint is "
                f"unusable: {progress.checkpoint_error}. {recovery}"
            )
        return (
            "Calibration progress was found, but there is no "
            f"*_parameter_df_state.parquet checkpoint, so the launcher "
            f"cannot restart or validate this experiment safely. {recovery}"
        )

    completed_iterations = (
        progress.completed_iterations
        if progress.completed_iterations is not None
        else progress.current_iteration
    )
    if completed_iterations < max_iter and not calibration_requested:
        return (
            "Validation was requested, but calibration is incomplete "
            f"({completed_iterations}/{max_iter} iterations). Run or "
            "resume calibration first."
        )
    return None


def experiment_max_iter(
    exp_config_dir: Path,
    gage_id: str,
    progress: ExperimentProgress,
) -> int:
    """The iteration count run_experiment uses for this experiment."""
    max_iter = get_max_iter(exp_config_dir, gage_id)
    if max_iter == 0 and not progress.configured:
        max_iter = 1
    return max_iter


def report_blocked_experiment(gage_id: str, job_name: str, problem: str) -> None:
    print(
        f"[{gage_id}] BLOCKED '{job_name}': {problem} The launcher skips this "
        "experiment and continues with the rest of the campaign."
    )


def select_experiment_config(
    paths: dict[str, Path],
    progress: ExperimentProgress,
    max_iter: int,
    stages: tuple[str, ...],
    *,
    validation_exists: bool = False,
) -> Path | None:
    validation_requested = "validation" in stages

    problem = experiment_blocking_problem(progress, max_iter, stages)
    if problem is not None:
        raise ExperimentBlocked(problem)

    if not progress.started:
        return paths["sandbox_main"]

    completed_iterations = (
        progress.completed_iterations
        if progress.completed_iterations is not None
        else progress.current_iteration
    )
    if completed_iterations < max_iter:
        if progress.algorithm == "pso":
            return prepare_pso_warm_start_config(
                paths,
                progress.checkpoint_file,
                completed_iterations,
            )
        return paths["sandbox_restart"]

    if validation_requested and not validation_exists:
        return paths["sandbox_validation"]
    return None


def run_experiment(
    ctx: LauncherContext,
    model_dir: str,
    gage_id: str,
    job_name: str,
    exp_config_dir: Path,
    metadata_index_dir: Path,
    progress: ExperimentProgress,
    delay_seconds: int,
    *,
    use_slurm: bool,
    dryrun: bool = False,
    max_total_allocated_cpus: int | None = None,
) -> ExperimentRun:
    paths = generated_config_paths(exp_config_dir, gage_id)
    max_iter = experiment_max_iter(exp_config_dir, gage_id, progress)
    validation_exists = (
        "validation" in ctx.stages
        and check_validation_exists(metadata_index_dir, gage_id)
    )
    sandbox_file = select_experiment_config(
        paths,
        progress,
        max_iter,
        ctx.stages,
        validation_exists=validation_exists,
    )
    if sandbox_file is None:
        return ExperimentRun(None)
    if sandbox_file == paths["sandbox_validation"]:
        stage = "validation"
    elif sandbox_file == paths["sandbox_restart"]:
        stage = "restart"
        sandbox_file = prepare_dds_restart_config(
            paths,
            progress.checkpoint_file,
        )
    else:
        stage = "calibration"

    if use_slurm:
        model_mpi_tasks = get_num_cpus(metadata_index_dir, gage_id)
        workers = stage_worker_count(ctx, stage)
        num_mpi_tasks = stage_mpi_tasks(ctx, model_mpi_tasks, stage)
        metadata = read_metadata_index_file(metadata_index_dir, gage_id)
        output_dir = (
            Path(metadata["output_dir"])
            if metadata is not None and metadata.get("output_dir")
            else None
        )
        slurm_settings = (
            slurm_settings_for_restart(
                ctx.slurm,
                output_dir,
                progress,
                max_iter,
                model_mpi_tasks=model_mpi_tasks,
            )
            if stage == "restart"
            else slurm_settings_for_stage(
                ctx.slurm,
                stage,
                workers=workers,
                model_mpi_tasks=model_mpi_tasks,
            )
        )
        if workers > 1:
            print(
                f"[{gage_id}] PSO resources: {workers} concurrent workers x "
                f"{model_mpi_tasks} MPI task(s); total memory "
                f"{slurm_settings['memory']}."
            )
        cmd = build_slurm_submit_command(
            worker_script_path(ctx),
            sandbox_file,
            job_name,
            num_mpi_tasks,
            delay_seconds,
            stage,
            slurm_settings,
            log_dir=ctx.log_dir,
            work_dir=ctx.output_dir,
        )
        if max_total_allocated_cpus is not None and not dryrun:
            cmd.insert(2, "--hold")
        if dryrun:
            print(f"[DRYRUN] [{gage_id}] Would submit: {' '.join(cmd)}")
        else:
            print(f"[{gage_id}] Submitting: {' '.join(cmd)}")
    else:
        sandbox_run_command = sandbox_command(
            ctx,
            ["--run", "-i", str(sandbox_file)],
            dryrun=dryrun,
        )
        cmd = command_with_launcher_environment(ctx, sandbox_run_command)
        if dryrun:
            if stage in {"restart", "validation"}:
                conf_command = sandbox_command(
                    ctx, ["--conf", "-i", str(sandbox_file)], dryrun=True
                )
                print(
                    f"[DRYRUN] [{gage_id}] Would generate {stage} "
                    f"configs: {' '.join(conf_command)}"
                )
            print(
                f"[DRYRUN] [{gage_id}] Would run locally: "
                f"{' '.join(sandbox_run_command)}"
            )

    if dryrun:
        return ExperimentRun(sandbox_file)

    timing_baseline_samples = (
        calibration_timing_sample_count(output_dir, progress)
        if use_slurm
        and stage in {"calibration", "restart"}
        and output_dir is not None
        else None
    )

    if not use_slurm:
        time.sleep(delay_seconds)
        if stage in {"restart", "validation"}:
            conf_command = sandbox_command(ctx, ["--conf", "-i", str(sandbox_file)])
            print(
                f"[{gage_id}] Generating {stage} configs: "
                f"{' '.join(conf_command)}"
            )
            subprocess.run(
                command_with_launcher_environment(ctx, conf_command),
                check=True,
            )
        print(f"[{gage_id}] Running locally: {' '.join(sandbox_run_command)}")
    if use_slurm:
        result = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
        )
        message = result.stdout.strip()
        if message:
            print(message)
        job_id = parse_sbatch_job_id(result.stdout)
        allocated_cpus = None
        if max_total_allocated_cpus is not None:
            try:
                for _ in range(5):
                    jobs = get_active_slurm_jobs()
                    held_job = next(
                        (job for job in jobs if job.job_id == job_id), None
                    )
                    if held_job is not None:
                        break
                    time.sleep(1)
                if (
                    held_job is None
                    or held_job.state != "PENDING"
                    or held_job.num_cpus is None
                    or held_job.num_cpus < num_mpi_tasks
                ):
                    raise RuntimeError(
                        f"Cannot verify Slurm CPU allocation for held job {job_id}"
                    )
                allocated_cpus = held_job.num_cpus
                total_cpus = sum(
                    job.num_cpus if job.num_cpus is not None else job.num_tasks
                    for job in jobs
                )
                if total_cpus > max_total_allocated_cpus:
                    print(
                        f"[{gage_id}] Deferring '{job_name}': Slurm requests "
                        f"{allocated_cpus} CPUs; active user jobs plus this "
                        f"job would use {total_cpus}/{max_total_allocated_cpus}."
                    )
                    subprocess.run(["scancel", job_id], check=True)
                    return ExperimentRun(
                        sandbox_file, allocated_cpus=allocated_cpus, deferred=True
                    )
                subprocess.run(["scontrol", "release", job_id], check=True)
            except Exception:
                subprocess.run(["scancel", job_id], check=True)
                raise
        record_slurm_submission(
            ctx,
            job_id=job_id,
            job_name=job_name,
            stage=stage,
            timing_baseline_samples=timing_baseline_samples,
        )
        return ExperimentRun(
            sandbox_file,
            job_id,
            allocated_cpus,
        )

    subprocess.run(cmd, check=True)
    return ExperimentRun(sandbox_file)


def local_worker(args: tuple[Any, ...]) -> None:
    (
        ctx,
        model_dir,
        gage_id,
        job_name,
        exp_config_dir,
        metadata_index_dir,
        progress,
        delay_seconds,
        dryrun,
    ) = args
    if dryrun:
        run_experiment(
            ctx,
            model_dir,
            gage_id,
            job_name,
            exp_config_dir,
            metadata_index_dir,
            progress,
            delay_seconds,
            use_slurm=False,
            dryrun=True,
        )
        return

    paths = generated_config_paths(exp_config_dir, gage_id)
    current_progress = progress
    current_delay = delay_seconds

    while True:
        run_result = run_experiment(
            ctx,
            model_dir,
            gage_id,
            job_name,
            exp_config_dir,
            metadata_index_dir,
            current_progress,
            current_delay,
            use_slurm=False,
        )
        current_delay = 0

        selected_config = run_result.config_file
        if selected_config is None:
            return

        if selected_config == paths["sandbox_validation"]:
            if not check_validation_exists(
                metadata_index_dir,
                gage_id,
                status=True,
            ):
                raise RuntimeError(
                    f"Validation command completed for gage {gage_id}, but "
                    "no sim_obs_validation output was found. Review the "
                    "validation worker output before rerunning the launcher."
                )
            return

        next_progress = get_experiment_progress(
            metadata_index_dir,
            gage_id,
            status=True,
        )
        previous_state = (
            current_progress.current_iteration,
            current_progress.completed_iterations,
            current_progress.objective_value,
            current_progress.checkpoint_file,
        )
        next_state = (
            next_progress.current_iteration,
            next_progress.completed_iterations,
            next_progress.objective_value,
            next_progress.checkpoint_file,
        )
        if not next_progress.started or next_state == previous_state:
            raise RuntimeError(
                f"Calibration command completed for gage {gage_id}, but "
                "calibration progress did not advance. Review the calibration "
                "worker output before rerunning the launcher."
            )
        current_progress = next_progress


def calibration_is_complete(
    progress: ExperimentProgress,
    max_iterations: int,
) -> bool:
    if not progress.started or progress.progress_error:
        return False
    completed = (
        progress.completed_iterations
        if progress.completed_iterations is not None
        else progress.current_iteration
    )
    return completed is not None and completed >= max_iterations


def worker_start_time(worker_dir: Path) -> float | None:
    match = re.match(r"^(\d{12})_.*_worker$", worker_dir.name)
    if match is None:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d%H%M").timestamp()
    except ValueError:
        return None


def objective_log_evaluations(path: Path) -> int:
    evaluations = 0
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return 0
    for line in lines:
        fields = line.split(",", 1)
        if len(fields) != 2:
            continue
        try:
            int(fields[0].strip())
            float(fields[1].strip())
        except ValueError:
            continue
        evaluations += 1
    return evaluations


def calibration_timing_sample_count(
    output_dir: Path,
    progress: ExperimentProgress,
) -> int:
    if progress.algorithm == "pso":
        progress_file = output_dir / "pso_progress.json"
        if not progress_file.is_file():
            return 0
        try:
            completed = json.loads(progress_file.read_text()).get(
                "completed_generations",
                0,
            )
        except (OSError, json.JSONDecodeError):
            return 0
        return (
            completed
            if isinstance(completed, int)
            and not isinstance(completed, bool)
            and completed >= 0
            else 0
        )

    return sum(
        objective_log_evaluations(path)
        for path in output_dir.glob("*_worker/objective_log.txt")
    )


def estimate_calibration_timing(
    output_dir: Path,
    progress: ExperimentProgress,
    max_iterations: int,
    *,
    attempt_start_time: float | None = None,
    baseline_samples: int = 0,
    worker_created_after: float | None = None,
) -> tuple[float | None, float | None]:
    if not progress.started:
        return None, None

    elapsed_seconds = 0.0
    completed_samples = 0
    if attempt_start_time is not None:
        current_samples = calibration_timing_sample_count(output_dir, progress)
        completed_samples = max(0, current_samples - baseline_samples)
        if progress.algorithm == "pso":
            evidence_file = output_dir / "pso_progress.json"
            evidence_files = [evidence_file] if evidence_file.is_file() else []
        else:
            evidence_files = list(
                output_dir.glob("*_worker/objective_log.txt")
            )
        try:
            evidence_time = max(
                path.stat().st_mtime for path in evidence_files
            )
        except (OSError, ValueError):
            evidence_time = 0.0
        elapsed_seconds = max(0.0, evidence_time - attempt_start_time)
    elif progress.algorithm == "pso":
        progress_file = output_dir / "pso_progress.json"
        worker_starts = [
            start
            for worker_dir in output_dir.glob("*_worker")
            if (start := worker_start_time(worker_dir)) is not None
            and (worker_created_after is None or start >= worker_created_after - 60)
        ]
        if progress_file.is_file() and worker_starts:
            try:
                pso_progress = json.loads(progress_file.read_text())
                progress_mtime = progress_file.stat().st_mtime
            except (OSError, json.JSONDecodeError):
                pso_progress = {}
                progress_mtime = 0.0
            completed = pso_progress.get("completed_generations", 0)
            if (
                isinstance(completed, int)
                and not isinstance(completed, bool)
                and completed > 0
            ):
                elapsed_seconds = max(
                    0.0,
                    progress_mtime - max(worker_starts),
                )
                completed_samples = completed
    else:
        objective_logs = sorted(
            output_dir.glob("*_worker/objective_log.txt"),
            key=lambda path: worker_start_time(path.parent) or 0,
            reverse=True,
        )
        for objective_log in objective_logs:
            start = worker_start_time(objective_log.parent)
            if start is None:
                continue
            if worker_created_after is not None and start < worker_created_after - 60:
                continue
            evaluations = objective_log_evaluations(objective_log)
            try:
                elapsed = max(0.0, objective_log.stat().st_mtime - start)
            except OSError:
                continue
            if evaluations == 0 or elapsed == 0:
                continue
            elapsed_seconds += elapsed
            completed_samples += evaluations
            break

    if completed_samples == 0 or elapsed_seconds == 0:
        return None, None

    average_seconds = elapsed_seconds / completed_samples
    completed_iterations = (
        progress.completed_iterations
        if progress.completed_iterations is not None
        else progress.current_iteration
    )
    remaining_iterations = max(
        0,
        max_iterations - (completed_iterations or 0),
    )
    return average_seconds, average_seconds * remaining_iterations


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    total_seconds = max(0, int(round(seconds)))
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def format_estimated_minutes(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    minutes = max(0, int(seconds / 60.0 + 0.5))
    return f"{minutes} min"


def detailed_status_sort_key(
    status: CampaignStatus,
) -> tuple[int, float, str, str, str]:
    remaining_seconds = getattr(status, "estimated_remaining_seconds", None)
    if status.state == "RUNNING":
        time_order = (
            float(remaining_seconds)
            if remaining_seconds is not None
            else float("inf")
        )
    else:
        time_order = 0.0
    return (
        DETAILED_STATUS_ORDER.get(status.state, len(DETAILED_STATUS_ORDER)),
        time_order,
        status.gage_id,
        status.formulation,
        status.scenario,
    )


def read_submission_records(ctx: LauncherContext) -> list[dict[str, Any]]:
    try:
        lines = submission_history_path(ctx).read_text().splitlines()
    except OSError:
        return []
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def submitted_worker_jobs(
    ctx: LauncherContext,
    expected_names: set[str],
    records: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Return submitted Slurm worker job IDs mapped to experiment names."""
    jobs: dict[str, str] = {}
    history_path = submission_history_path(ctx)
    history_exists = history_path.is_file()
    if history_exists:
        for record in read_submission_records(ctx) if records is None else records:
            job_id = str(record.get("job_id", "")).strip()
            job_name = str(record.get("job_name", "")).strip()
            if job_id.isdigit() and job_name in expected_names:
                jobs[job_id] = job_name

    # Recover campaigns submitted before the history file was introduced from
    # their persistent Slurm output/error filenames. An empty history file is
    # also a deliberate reset marker, so do not recover logs when one exists.
    log_dir = getattr(ctx, "log_dir", ctx.output_dir / "logs")
    if not history_exists and log_dir.is_dir():
        for path in log_dir.iterdir():
            match = re.match(r"^(.+)_(\d+)\.(?:out|err)$", path.name)
            if match is None:
                continue
            job_name, job_id = match.groups()
            if job_name in expected_names:
                jobs[job_id] = job_name
    return jobs


def latest_submission_records(
    records: list[dict[str, Any]],
    expected_names: set[str],
) -> dict[str, dict[str, Any]]:
    """Return the latest recorded submission for each experiment."""
    latest: dict[str, dict[str, Any]] = {}
    for record in records:
        job_name = str(record.get("job_name", "")).strip()
        job_id = str(record.get("job_id", "")).strip()
        if job_name not in expected_names or not job_id.isdigit():
            continue
        previous = latest.get(job_name)
        if previous is None or int(job_id) > int(previous["job_id"]):
            latest[job_name] = record
    return latest


def slurm_log_timing_baseline(
    log_dir: Path,
    job: ActiveSlurmJob,
    algorithm: str | None,
) -> int | None:
    """Recover a DDS restart baseline from the current Slurm output."""
    if algorithm == "pso":
        return None
    output_file = log_dir / f"{job.name}_{job.job_id}.out"
    try:
        text = output_file.read_text()
    except OSError:
        return None
    matches = re.findall(r"^Starting Iteration:\s*(\d+)\s*$", text, re.MULTILINE)
    return int(matches[-1]) if matches else None


def normalize_slurm_state(state: str) -> str:
    return state.strip().upper().split()[0].rstrip("+")


def get_slurm_job_history(
    jobs_by_id: dict[str, str],
) -> dict[str, SlurmJobHistory]:
    """Return the latest accounting record for each submitted experiment."""
    if not jobs_by_id:
        return {}

    latest: dict[str, SlurmJobHistory] = {}
    job_ids = sorted(jobs_by_id, key=int)
    for start in range(0, len(job_ids), 500):
        chunk = job_ids[start : start + 500]
        cmd = [
            "sacct",
            "-X",
            "-n",
            "-P",
            "-j",
            ",".join(chunk),
            "-o",
            "JobIDRaw,State%30,ExitCode",
        ]
        try:
            output = subprocess.check_output(cmd, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            raise RuntimeError(
                "Unable to query completed Slurm jobs with sacct."
            ) from error

        for line in output.splitlines():
            if not line.strip():
                continue
            fields = line.split("|", 2)
            if len(fields) != 3:
                continue
            job_id, state, exit_code = (field.strip() for field in fields)
            job_name = jobs_by_id.get(job_id)
            if job_name is None:
                continue
            record = SlurmJobHistory(
                job_id=job_id,
                name=job_name,
                state=normalize_slurm_state(state),
                exit_code=exit_code,
            )
            previous = latest.get(job_name)
            if previous is None or int(job_id) > int(previous.job_id):
                latest[job_name] = record
    return latest


def get_slurm_failure_counts(
    jobs_by_id: dict[str, str],
) -> dict[str, int]:
    """Count hard failures since each experiment's last successful job."""
    if not jobs_by_id:
        return {}

    records: dict[str, list[tuple[int, str]]] = {}
    job_ids = sorted(jobs_by_id, key=int)
    for start in range(0, len(job_ids), 500):
        chunk = job_ids[start : start + 500]
        cmd = [
            "sacct",
            "-X",
            "-n",
            "-P",
            "-j",
            ",".join(chunk),
            "-o",
            "JobIDRaw,State%30",
        ]
        try:
            output = subprocess.check_output(cmd, text=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            raise RuntimeError(
                "Unable to query failed Slurm job attempts with sacct."
            ) from error

        for line in output.splitlines():
            if not line.strip():
                continue
            fields = line.split("|", 1)
            if len(fields) != 2:
                continue
            job_id, state = (field.strip() for field in fields)
            job_name = jobs_by_id.get(job_id)
            if job_name is None:
                continue
            records.setdefault(job_name, []).append(
                (int(job_id), normalize_slurm_state(state))
            )

    failure_counts: dict[str, int] = {}
    for job_name, attempts in records.items():
        count = 0
        for _, state in sorted(attempts):
            if state == "COMPLETED":
                count = 0
            elif state in HARD_FAILURE_STATES:
                count += 1
        failure_counts[job_name] = count
    return failure_counts


def terminal_campaign_state(
    progress: ExperimentProgress,
    history: SlurmJobHistory | None,
) -> str:
    if history is None:
        return "WILL_BE_REQUEUED" if progress.started else "NOT_SUBMITTED"

    state = history.state
    if state == "TIMEOUT":
        return "TIMEOUT"
    if state in {"OUT_OF_MEMORY", "OUT_OF_ME", "OOM"}:
        return "OUT_OF_MEMORY"
    if state == "CANCELLED":
        return "CANCELLED"
    if state == "COMPLETED":
        return "WILL_BE_REQUEUED"
    if state in {"PENDING", "CONFIGURING", "REQUEUED", "RESIZING"}:
        return "QUEUED"
    if state in {"RUNNING", "COMPLETING", "SUSPENDED"}:
        return "RUNNING"
    if state in {
        "BOOT_FAIL",
        "DEADLINE",
        "FAILED",
        "NODE_FAIL",
        "PREEMPTED",
        "REVOKED",
        "SPECIAL_EXIT",
    }:
        return "FAILED"
    return "FAILED"


def observed_attempt_timing(
    output_dir: Path,
    progress: ExperimentProgress,
    max_iterations: int,
    job: ActiveSlurmJob,
) -> tuple[float | None, float | None]:
    """Measure completed progress between status checks within one job."""
    completed = progress.completed_iterations
    if completed is None:
        completed = progress.current_iteration
    if completed is None or job.state != "RUNNING":
        return None, None
    if progress.algorithm == "pso":
        evidence = output_dir / "pso_progress.json"
    elif progress.checkpoint_file is not None:
        evidence = progress.checkpoint_file.parent / "objective_log.txt"
    else:
        logs = list(output_dir.glob("*_worker/objective_log.txt"))
        if not logs:
            return None, None
        evidence = max(logs, key=lambda path: path.stat().st_mtime)
    try:
        timestamp = evidence.stat().st_mtime
        if job.start_time is not None and timestamp < job.start_time:
            return None, None
        identity = [job.job_id, job.start_time, progress.algorithm, str(evidence)]
        # Lock the small observation file so simultaneous status calls cannot
        # overwrite each other's baseline. Never modify calibration artifacts.
        with (output_dir / "launcher_timing.json").open("a+") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            stream.seek(0)
            try:
                previous = json.load(stream)
            except (ValueError, OSError):
                previous = {}
            if not isinstance(previous, dict):
                previous = {}
            if (
                previous.get("identity") != identity
                or completed < previous.get("completed", completed)
                or timestamp < previous.get("timestamp", timestamp)
            ):
                previous = {}
            average = previous.get("average_seconds")
            if previous and completed > previous["completed"]:
                elapsed = timestamp - previous["timestamp"]
                if elapsed > 0:
                    average = elapsed / (completed - previous["completed"])
            if not previous or completed > previous["completed"]:
                stream.seek(0)
                stream.truncate()
                json.dump({
                    "identity": identity,
                    "completed": completed,
                    "timestamp": timestamp,
                    "average_seconds": average,
                }, stream)
        if average is not None:
            return average, average * max(0, max_iterations - completed)
    except OSError:
        pass
    return None, None


def estimate_attempt_timing(
    output_dir: Path,
    progress: ExperimentProgress,
    max_iterations: int,
    job: ActiveSlurmJob | None,
    submission: dict[str, Any] | None,
    log_dir: Path,
) -> tuple[float | None, float | None]:
    """Select the timing evidence for the current status row."""
    if job is None:
        return estimate_calibration_timing(output_dir, progress, max_iterations)

    observed = observed_attempt_timing(output_dir, progress, max_iterations, job)
    if observed[0] is not None:
        return observed
    if submission is None or str(submission.get("job_id")) != job.job_id:
        if job.start_time is None:
            return None, None
        return estimate_calibration_timing(
            output_dir, progress, max_iterations,
            worker_created_after=job.start_time,
        )

    has_baseline = "timing_baseline_samples" in submission
    baseline = submission.get("timing_baseline_samples", 0)
    baseline_samples = (
        max(0, baseline)
        if isinstance(baseline, int) and not isinstance(baseline, bool)
        else 0
    )
    if not has_baseline:
        recovered = slurm_log_timing_baseline(log_dir, job, progress.algorithm)
        if recovered is not None:
            baseline_samples = recovered
            has_baseline = True

    if job.start_time is not None and has_baseline:
        return estimate_calibration_timing(
            output_dir, progress, max_iterations,
            attempt_start_time=job.start_time,
            baseline_samples=baseline_samples,
        )

    worker_cutoff = job.start_time
    if worker_cutoff is None:
        try:
            worker_cutoff = datetime.fromisoformat(submission["submitted_at"]).timestamp()
        except (KeyError, TypeError, ValueError):
            return None, None
    return estimate_calibration_timing(
        output_dir, progress, max_iterations,
        worker_created_after=worker_cutoff,
    )


def collect_campaign_status(
    ctx: LauncherContext,
    *,
    include_timing: bool = True,
) -> tuple[list[CampaignStatus], str | None]:
    scheduler_error = None
    active_by_name: dict[str, ActiveSlurmJob] = {}
    history_by_name: dict[str, SlurmJobHistory] = {}
    submissions_by_name: dict[str, dict[str, Any]] = {}
    if ctx.slurm:
        try:
            expected_names = expected_slurm_job_names(ctx)
            for job in get_active_slurm_jobs():
                if job.name not in expected_names:
                    continue
                existing = active_by_name.get(job.name)
                if existing is None or job.state == "RUNNING":
                    active_by_name[job.name] = job
            records = read_submission_records(ctx)
            submitted_jobs = submitted_worker_jobs(ctx, expected_names, records)
            history_by_name = get_slurm_job_history(submitted_jobs)
            submissions_by_name = latest_submission_records(
                records,
                expected_names,
            )
        except RuntimeError as error:
            scheduler_error = str(error)
    else:
        scheduler_error = "Slurm is not configured for this campaign."

    statuses = []
    for gage_id in ctx.map_cfg["mapping"]:
        for formulation_name, _ in get_formulations_for_gage(ctx, gage_id):
            model_dir = model_name_to_dir(formulation_name)
            for scenario in get_calibration_scenarios(ctx, gage_id):
                scenario_suffix = f"_{scenario.name}" if scenario.name else ""
                job_name = f"{model_dir}{scenario_suffix}_{gage_id}"
                active_job = active_by_name.get(job_name)
                submission = submissions_by_name.get(job_name)
                exp_config_dir, metadata_index_dir = experiment_dirs(
                    ctx,
                    model_dir,
                    scenario.name,
                )
                progress = get_experiment_progress(
                    metadata_index_dir,
                    gage_id,
                    status=True,
                )
                max_iter = get_max_iter(exp_config_dir, gage_id)
                metadata = (
                    read_metadata_index_file(metadata_index_dir, gage_id)
                    if include_timing else None
                )
                if metadata is not None and metadata.get("output_dir"):
                    average_seconds, remaining_seconds = estimate_attempt_timing(
                        Path(metadata["output_dir"]),
                        progress,
                        max_iter,
                        active_job,
                        submission,
                        getattr(ctx, "log_dir", ctx.output_dir / "logs"),
                    )
                else:
                    average_seconds, remaining_seconds = None, None
                calibration_complete = calibration_is_complete(
                    progress,
                    max_iter,
                )
                if "validation" in ctx.stages:
                    validation_exists = check_validation_exists(
                        metadata_index_dir,
                        gage_id,
                        status=True,
                    )
                    validation = "DONE" if validation_exists else "-"
                    finished = calibration_complete and validation_exists
                else:
                    validation = "-"
                    finished = calibration_complete

                history = history_by_name.get(job_name)
                note = None
                if finished:
                    state = "COMPLETED"
                elif active_job is not None and active_job.state == "PENDING":
                    state = "QUEUED"
                elif active_job is not None:
                    state = "RUNNING"
                elif (
                    note := experiment_blocking_problem(
                        progress,
                        max_iter,
                        ctx.stages,
                    )
                ) is not None:
                    state = "BLOCKED"
                elif scheduler_error is not None:
                    state = "UNKNOWN"
                else:
                    state = terminal_campaign_state(
                        progress,
                        history,
                    )

                current_iteration = (
                    progress.completed_iterations
                    if progress.completed_iterations is not None
                    else progress.current_iteration
                )
                statuses.append(
                    CampaignStatus(
                        gage_id=gage_id,
                        formulation=formulation_name,
                        scenario=scenario.display_name,
                        state=state,
                        current_iteration=current_iteration,
                        max_iterations=max_iter,
                        objective_value=progress.objective_value,
                        validation=validation,
                        average_iteration_seconds=average_seconds,
                        estimated_remaining_seconds=remaining_seconds,
                        slurm_job_id=(
                            active_job.job_id
                            if active_job is not None
                            else history.job_id if history is not None else None
                        ),
                        note=note,
                    )
                )
    return statuses, scheduler_error


def print_status_filter(
    statuses: list[CampaignStatus],
    state: str,
) -> None:
    matches = [status for status in statuses if status.state == state]
    title = f"{state.replace('_', ' ').title()} Experiments"
    if matches and state == "RUNNING":
        print_detailed_status(matches, title=title, include_job_id=True)
        return
    print(f"\n{title}")
    print("=" * len(title))
    if not matches:
        print(f"No experiments currently have status {state}.")
        return

    header = (
        f"{'Job ID':<14} {'Gage':<14} {'Formulation':<24} "
        f"{'Scenario':<14}"
    )
    print(header)
    print("-" * len(header))
    for status in matches:
        print(
            f"{(status.slurm_job_id or '-'):<14} "
            f"{status.gage_id:<14} {status.formulation:<24} "
            f"{status.scenario:<14}"
        )
        if status.note:
            print(f"    {status.note}")
    if state == "BLOCKED":
        print(
            "\nThe launcher skips blocked experiments and runs the rest of "
            "the campaign. A running coordinator picks up a fixed experiment "
            "at its next poll; if the coordinator has stopped, submit the "
            "campaign again."
        )


def check_status(
    ctx: LauncherContext,
    *,
    detailed: bool = False,
    state_filter: str | None = None,
) -> None:
    statuses, scheduler_error = collect_campaign_status(
        ctx, include_timing=detailed or state_filter == "RUNNING",
    )
    if state_filter is not None:
        print_status_filter(statuses, state_filter)
        if scheduler_error is not None:
            print(f"Scheduler status unavailable: {scheduler_error}")
        return

    counts = {
        state: sum(status.state == state for status in statuses)
        for state in (*CAMPAIGN_STATUS_ORDER, "UNKNOWN")
    }

    print("\nCampaign Status Summary")
    print("========================")
    print(f"{'TOTAL':<18} | {len(statuses)}")
    for state in CAMPAIGN_STATUS_ORDER:
        print(f"{state:<18} | {counts[state]}")
    if counts["UNKNOWN"]:
        print(f"{'UNKNOWN':<18} | {counts['UNKNOWN']}")
    print("========================")
    print_skipped_scenarios(ctx)
    if counts["BLOCKED"]:
        print(
            f"{counts['BLOCKED']} experiment(s) need attention before they "
            "can continue. To see why and how to fix each one: "
            f"{launcher_invocation(ctx)} status --blocked --config "
            f"{getattr(ctx, 'launcher_config_file', '<file>')}"
        )
    if scheduler_error is not None:
        print(f"Scheduler status    : unavailable ({scheduler_error})")
    elif getattr(ctx, "slurm", {}):
        coordinator_name = f"{ctx.campaign_name}_launcher"
        try:
            coordinator_jobs = [
                job
                for job in get_active_slurm_jobs()
                if job.name == coordinator_name
            ]
        except RuntimeError as error:
            print(f"Coordinator status  : unavailable ({error})")
        else:
            if coordinator_jobs:
                description = ", ".join(
                    f"{job.job_id} {job.state}"
                    for job in sorted(
                        coordinator_jobs,
                        key=lambda job: int(job.job_id),
                    )
                )
                print(f"Coordinator status  : {description}")
            elif any(status.state != "COMPLETED" for status in statuses):
                print(
                    "Coordinator status  : MISSING while campaign work "
                    "remains"
                )
        coordinator_state = (
            read_coordinator_state(ctx)
            if getattr(ctx, "output_dir", None) is not None
            else None
        )
        if coordinator_state is not None:
            heartbeat_state = coordinator_state.get("state", "UNKNOWN")
            heartbeat_time = coordinator_state.get("last_heartbeat", "unknown")
            print(
                "Coordinator heartbeat : "
                f"{heartbeat_state} at {heartbeat_time}"
            )
            next_poll = coordinator_state.get("next_poll_at")
            if next_poll:
                print(f"Coordinator next poll : {next_poll}")

    if not detailed:
        return

    print_detailed_status(statuses)


def print_detailed_status(
    statuses: list[CampaignStatus],
    *,
    title: str = "Detailed Experiment Status",
    include_job_id: bool = False,
) -> None:
    print(f"\n{title}")
    print("=" * len(title))
    header = (
        f"{'Gage':<12} {'Formulation':<24} {'Scenario':<12} "
        f"{'State':<20} {'Calib (cur|max|obj)':<24} "
        f"{'Est. avg/iter':<14} {'Est. remaining':<15} {'Validation':<14}"
    )
    if include_job_id:
        header = f"{'Job ID':<14} " + header
    print(header)
    print("-" * len(header))
    for status in sorted(statuses, key=detailed_status_sort_key):
        current_iter = (
            str(status.current_iteration)
            if status.current_iteration is not None
            else "-"
        )
        obj_value = (
            str(status.objective_value)
            if status.objective_value is not None
            else "-"
        )
        calibration = (
            f"{current_iter} | {status.max_iterations} | {obj_value}"
        )
        average_time = format_estimated_minutes(
            status.average_iteration_seconds
        )
        if status.state in {"FAILED", "OUT_OF_MEMORY", "CANCELLED", "BLOCKED"}:
            remaining_time = "-"
        elif (
            status.current_iteration is not None
            and status.current_iteration >= status.max_iterations
        ):
            remaining_time = "DONE"
        elif status.estimated_remaining_seconds is not None:
            remaining_time = format_estimated_minutes(
                status.estimated_remaining_seconds
            )
        else:
            remaining_time = "-"
        print(
            (f"{(status.slurm_job_id or '-'):<14} " if include_job_id else "")
            + f"{status.gage_id:<12} {status.formulation:<24} "
            f"{status.scenario:<12} {status.state:<20} "
            f"{calibration:<24} {average_time:<14} "
            f"{remaining_time:<15} {status.validation:<14}"
        )
    print("-" * len(header))


def is_experiment_complete(
    ctx: LauncherContext,
    gage_id: str,
    model_dir: str,
    scenario_name: str | None = None,
) -> bool:
    exp_config_dir, metadata_index_dir = experiment_dirs(
        ctx,
        model_dir,
        scenario_name,
    )
    progress = get_experiment_progress(metadata_index_dir, gage_id, status=True)
    max_iter = get_max_iter(exp_config_dir, gage_id)
    calibration_complete = calibration_is_complete(progress, max_iter)
    if not calibration_complete:
        return False
    if "validation" not in ctx.stages:
        return True
    return check_validation_exists(
        metadata_index_dir,
        gage_id,
        status=True,
    )


def get_active_slurm_jobs() -> list[ActiveSlurmJob]:
    # NumTasks represents MPI ranks. NumCPUs represents the scheduler's CPU
    # request, which can be larger when a job requests substantial memory.
    user = getpass.getuser()
    cmd = [
        "squeue",
        "-u",
        user,
        "-h",
        "-O",
        "JobID:20,Name:200,NumTasks:12,NumCPUs:12,StartTime:32,State:30",
    ]
    try:
        output = subprocess.check_output(cmd, text=True)
    except (FileNotFoundError, subprocess.CalledProcessError) as error:
        raise RuntimeError(
            "Unable to query active Slurm jobs with squeue; refusing to "
            "submit because launcher limits cannot be enforced."
        ) from error

    jobs = []
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            job_id, name, num_tasks, num_cpus, start_time, state = line.split(
                maxsplit=5
            )
            try:
                start_timestamp = datetime.fromisoformat(start_time).timestamp()
            except ValueError:
                start_timestamp = None
            jobs.append(
                ActiveSlurmJob(
                    job_id.strip(),
                    name.strip(),
                    int(num_tasks.strip()),
                    state.strip().upper(),
                    int(num_cpus.strip()),
                    start_timestamp,
                )
            )
        except (TypeError, ValueError) as error:
            raise RuntimeError(
                f"Unexpected squeue output while enforcing Slurm limits: {line!r}"
            ) from error
    return jobs


def expected_slurm_job_names(ctx: LauncherContext) -> set[str]:
    names = set()
    for gage_id in ctx.map_cfg["mapping"]:
        for formulation_name, _ in get_formulations_for_gage(ctx, gage_id):
            model_dir = model_name_to_dir(formulation_name)
            for scenario in get_calibration_scenarios(ctx, gage_id):
                scenario_suffix = f"_{scenario.name}" if scenario.name else ""
                names.add(f"{model_dir}{scenario_suffix}_{gage_id}")
    return names


def slurm_limits(slurm: dict[str, Any]) -> tuple[int, int, int]:
    max_active_jobs = slurm.get("max_active_jobs")
    if max_active_jobs is None:
        raise ValueError(
            "Slurm execution requires slurm.max_active_jobs in "
            "launcher_config.yaml to prevent unbounded job submission."
        )
    max_total_mpi_tasks = slurm.get("max_total_mpi_tasks")
    if max_total_mpi_tasks is None:
        raise ValueError(
            "Slurm execution requires slurm.max_total_mpi_tasks in "
            "launcher_config.yaml to cap aggregate MPI ranks."
        )
    max_total_allocated_cpus = slurm.get("max_total_allocated_cpus")
    if max_total_allocated_cpus is None:
        raise ValueError(
            "Slurm execution requires slurm.max_total_allocated_cpus in "
            "launcher_config.yaml to cap scheduler-allocated CPUs."
        )
    return (
        int(max_active_jobs),
        int(max_total_mpi_tasks),
        int(max_total_allocated_cpus),
    )


def slurm_limit_reason(
    *,
    active_jobs: int,
    active_mpi_tasks: int,
    active_allocated_cpus: int,
    requested_mpi_tasks: int,
    requested_allocated_cpus: int,
    max_active_jobs: int,
    max_total_mpi_tasks: int,
    max_total_allocated_cpus: int,
) -> str | None:
    if active_jobs >= max_active_jobs:
        return f"active-job limit reached ({active_jobs}/{max_active_jobs})"
    if requested_mpi_tasks > max_total_mpi_tasks:
        raise ValueError(
            f"A run requires {requested_mpi_tasks} MPI tasks, which exceeds "
            "slurm.max_total_mpi_tasks="
            f"{max_total_mpi_tasks}. Increase the limit or "
            "reduce simulation.partitioning."
        )
    if active_mpi_tasks + requested_mpi_tasks > max_total_mpi_tasks:
        return (
            "MPI-task limit reached "
            f"({active_mpi_tasks}+{requested_mpi_tasks}>"
            f"{max_total_mpi_tasks})"
        )
    if requested_allocated_cpus > max_total_allocated_cpus:
        raise ValueError(
            f"A run requires {requested_allocated_cpus} allocated CPUs, "
            "which exceeds slurm.max_total_allocated_cpus="
            f"{max_total_allocated_cpus}. Increase the limit or reduce the "
            "run's MPI tasks or memory request."
        )
    if (
        active_allocated_cpus + requested_allocated_cpus
        > max_total_allocated_cpus
    ):
        return (
            "allocated-CPU limit reached "
            f"({active_allocated_cpus}+{requested_allocated_cpus}>"
            f"{max_total_allocated_cpus})"
        )
    return None


def startup_delay_seconds(
    run_index: int,
    interval_seconds: int,
    *,
    cycle_size: int | None = None,
) -> int:
    """Return a deterministic startup delay for a scheduled run."""
    position = run_index if cycle_size is None else run_index % cycle_size
    return position * interval_seconds


def runner(
    ctx: LauncherContext,
    *,
    use_slurm: bool,
    dryrun: bool = False,
    schedule_followup: bool = True,
    quiet: bool = False,
) -> LauncherCycleResult:
    incomplete_exists = False
    retry_limited_jobs: list[str] = []
    blocked_jobs: list[str] = []
    local_jobs: list[tuple[Any, ...]] = []
    active_job_names: set[str] = set()
    dependency_job_ids: set[str] = set()
    active_job_count = 0
    active_mpi_tasks = 0
    active_allocated_cpus = 0
    observed_cpus_per_task = 1.0
    max_active_jobs = 0
    max_total_mpi_tasks = 0
    max_total_allocated_cpus = 0
    max_failed_attempts = DEFAULT_MAX_FAILED_ATTEMPTS
    failed_attempts_by_name: dict[str, int] = {}
    scheduled_run_index = 0

    if use_slurm:
        if not dryrun:
            ctx.log_dir.mkdir(parents=True, exist_ok=True)
            write_slurm_worker_script(ctx)
        (
            max_active_jobs,
            max_total_mpi_tasks,
            max_total_allocated_cpus,
        ) = slurm_limits(ctx.slurm)
        max_failed_attempts = int(
            ctx.slurm.get(
                "max_failed_attempts",
                DEFAULT_MAX_FAILED_ATTEMPTS,
            )
        )
        if not dryrun:
            expected_names = expected_slurm_job_names(ctx)
            user_jobs = get_active_slurm_jobs()
            campaign_jobs = [
                job
                for job in user_jobs
                if job.name in expected_names
            ]
            active_job_names = {job.name for job in campaign_jobs}
            dependency_job_ids = {job.job_id for job in campaign_jobs}
            active_job_count = len(campaign_jobs)
            active_mpi_tasks = sum(job.num_tasks for job in campaign_jobs)
            active_allocated_cpus = sum(
                job.num_cpus if job.num_cpus is not None else job.num_tasks
                for job in user_jobs
            )
            observed_cpus_per_task = max(
                (
                    job.num_cpus / job.num_tasks
                    for job in campaign_jobs
                    if job.num_cpus is not None and job.num_tasks > 0
                ),
                default=1.0,
            )
            submitted_jobs = submitted_worker_jobs(ctx, expected_names)
            failed_attempts_by_name = get_slurm_failure_counts(
                submitted_jobs
            )
        print(
            "[INFO] Slurm launcher capacity: "
            f"jobs={active_job_count}/{max_active_jobs}, "
            f"MPI tasks={active_mpi_tasks}/{max_total_mpi_tasks}, "
            "allocated CPUs="
            f"{active_allocated_cpus}/{max_total_allocated_cpus}"
        )

    for unit in launcher_run_units(ctx):
        gage_id = unit.gage_id
        formulation_name = unit.formulation_name
        formulation_spec = unit.formulation_spec
        scenario = unit.scenario
        model_dir = model_name_to_dir(formulation_name)
        scenario_suffix = f"_{scenario.name}" if scenario.name else ""
        job_name = f"{model_dir}{scenario_suffix}_{gage_id}"
        exp_config_dir, metadata_index_dir = experiment_dirs(
            ctx,
            model_dir,
            scenario.name,
        )

        if not quiet:
            print("----------------------------------------------")
            print(f"---------  Processing Gage: {gage_id} ---------")
            print(
                f"--- Formulation: {formulation_name} | "
                f"Scenario: {scenario.display_name} ---"
            )

        if is_experiment_complete(
            ctx,
            gage_id,
            model_dir,
            scenario.name,
        ):
            if not quiet:
                print(
                    f"[{gage_id}] Experiment '{job_name}' already "
                    "completed. Skipping."
                )
            continue

        if job_name in active_job_names:
            if not quiet:
                print(
                    f"[{gage_id}] Job '{job_name}' is already running "
                    "or pending. Skipping."
                )
            incomplete_exists = True
            continue

        failed_attempts = failed_attempts_by_name.get(job_name, 0)
        if use_slurm and failed_attempts >= max_failed_attempts:
            if not quiet:
                print(
                    f"[{gage_id}] Automatic retry limit reached for "
                    f"'{job_name}' ({failed_attempts}/{max_failed_attempts} "
                    "failed attempts). Not submitting it again."
                )
            retry_limited_jobs.append(job_name)
            continue

        progress = get_experiment_progress(metadata_index_dir, gage_id)
        generated_paths = generated_config_paths(exp_config_dir, gage_id)
        refresh_generated_configs = generated_configs_need_refresh(
            generated_paths,
            expected_label=launcher_simulation_label(ctx.sandbox_cfg),
            expected_output_dir=ctx.output_dir,
            expected_scenario=scenario.name if scenario else None,
            expected_partitioning=(
                ctx.sandbox_cfg.get("simulation", {}).get("partitioning") or {}
            ),
            expected_optimizer_settings=getattr(ctx, "optimizer_settings", None),
        )
        if not progress.configured or refresh_generated_configs:
            if not progress.configured and "calibration" not in ctx.stages:
                report_blocked_experiment(
                    gage_id,
                    job_name,
                    "Validation was requested, but no configured calibration "
                    "run was found. Run calibration first.",
                )
                blocked_jobs.append(job_name)
                continue
            action = (
                "refreshing generated configuration files"
                if progress.configured
                else "generating configs"
            )
            print(f"[{gage_id}] Setup step for {scenario.display_name}; {action}.")
            generate_config_files_for_gage(
                ctx,
                formulation_name,
                formulation_spec,
                model_dir,
                gage_id,
                exp_config_dir,
                metadata_index_dir,
                scenario=scenario,
                dryrun=dryrun,
                configure=not progress.configured,
            )
            if progress.configured and not dryrun:
                refresh_partition_metadata(
                    ctx,
                    metadata_index_dir,
                    gage_id,
                )
            if not dryrun:
                progress = get_experiment_progress(
                    metadata_index_dir,
                    gage_id,
                )

        if progress.repair is not None:
            repair = progress.repair
            try:
                backup = apply_progress_repair(repair)
            except OSError as error:
                report_blocked_experiment(
                    gage_id,
                    job_name,
                    f"{repair.path} cannot be read, and rebuilding it failed: {error}.",
                )
                blocked_jobs.append(job_name)
                continue
            print(
                f"[{gage_id}] Rebuilt {repair.path} from {repair.source}: "
                f"{repair.summary}. The damaged file is kept as {backup.name}."
            )
            progress = get_experiment_progress(metadata_index_dir, gage_id)
        elif progress.progress_note and not quiet:
            print(f"[{gage_id}] {progress.progress_note}.")

        # One experiment whose saved state cannot be used must not stop the
        # campaign: skip it, explain the fix, and never restart it from zero.
        problem = experiment_blocking_problem(
            progress,
            experiment_max_iter(exp_config_dir, gage_id, progress),
            ctx.stages,
        )
        if problem is not None:
            report_blocked_experiment(gage_id, job_name, problem)
            blocked_jobs.append(job_name)
            continue

        incomplete_exists = True

        if use_slurm:
            model_mpi_tasks = get_num_cpus(
                metadata_index_dir,
                gage_id,
            )
            max_iter = get_max_iter(exp_config_dir, gage_id)
            pending_stage = (
                "validation"
                if calibration_is_complete(progress, max_iter)
                else "calibration"
            )
            requested_mpi_tasks = stage_mpi_tasks(
                ctx,
                model_mpi_tasks,
                pending_stage,
            )
            limit_reason = slurm_limit_reason(
                active_jobs=active_job_count,
                active_mpi_tasks=active_mpi_tasks,
                active_allocated_cpus=active_allocated_cpus,
                requested_mpi_tasks=requested_mpi_tasks,
                requested_allocated_cpus=min(
                    max_total_allocated_cpus,
                    math.ceil(requested_mpi_tasks * observed_cpus_per_task),
                ),
                max_active_jobs=max_active_jobs,
                max_total_mpi_tasks=max_total_mpi_tasks,
                max_total_allocated_cpus=max_total_allocated_cpus,
            )
            if limit_reason:
                if not quiet:
                    print(
                        f"[{gage_id}] Deferring '{job_name}': "
                        f"{limit_reason}."
                    )
                continue
            delay_seconds = startup_delay_seconds(
                scheduled_run_index,
                ctx.slurm["startup_delay_seconds"],
            )
            run_result = run_experiment(
                ctx,
                model_dir,
                gage_id,
                job_name,
                exp_config_dir,
                metadata_index_dir,
                progress,
                delay_seconds,
                use_slurm=True,
                dryrun=dryrun,
                max_total_allocated_cpus=(
                    max_total_allocated_cpus if not dryrun else None
                ),
            )
            if run_result.deferred:
                if run_result.allocated_cpus is not None:
                    observed_cpus_per_task = max(
                        observed_cpus_per_task,
                        run_result.allocated_cpus / requested_mpi_tasks,
                    )
                continue
            if run_result.slurm_job_id is not None:
                dependency_job_ids.add(run_result.slurm_job_id)
            active_job_names.add(job_name)
            active_job_count += 1
            active_mpi_tasks += requested_mpi_tasks
            active_allocated_cpus += (
                run_result.allocated_cpus
                if run_result.allocated_cpus is not None
                else requested_mpi_tasks
            )
            if run_result.allocated_cpus is not None:
                observed_cpus_per_task = max(
                    observed_cpus_per_task,
                    run_result.allocated_cpus / requested_mpi_tasks,
                )
            scheduled_run_index += 1
        elif dryrun:
            delay_seconds = startup_delay_seconds(
                scheduled_run_index,
                ctx.local["startup_delay_seconds"],
                cycle_size=ctx.local["max_workers"],
            )
            run_experiment(
                ctx,
                model_dir,
                gage_id,
                job_name,
                exp_config_dir,
                metadata_index_dir,
                progress,
                delay_seconds,
                use_slurm=False,
                dryrun=True,
            )
            scheduled_run_index += 1
        else:
            delay_seconds = startup_delay_seconds(
                scheduled_run_index,
                ctx.local["startup_delay_seconds"],
                cycle_size=ctx.local["max_workers"],
            )
            local_jobs.append(
                (
                    ctx,
                    model_dir,
                    gage_id,
                    job_name,
                    exp_config_dir,
                    metadata_index_dir,
                    progress,
                    delay_seconds,
                    dryrun,
                )
            )
            scheduled_run_index += 1

    if not use_slurm and local_jobs:
        max_workers = min(ctx.local["max_workers"], multiprocessing.cpu_count())
        print(f"\n[INFO] Running locally with up to {max_workers} parallel workers\n")
        with ProcessPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(local_worker, job): job for job in local_jobs
            }
            for future in as_completed(futures):
                try:
                    future.result()
                except ExperimentBlocked as error:
                    # A run can leave a checkpoint that the next stage cannot
                    # use; report it and let the other workers finish.
                    _, _, gage_id, job_name, *_ = futures[future]
                    report_blocked_experiment(gage_id, job_name, str(error))
                    blocked_jobs.append(job_name)

    if not quiet:
        print("\n=== Launcher Finished ===\n")

    if blocked_jobs:
        config_file = getattr(ctx, "launcher_config_file", None)
        status_command = f"{launcher_invocation(ctx)} status --blocked --config " + (
            str(config_file) if config_file else "<file>"
        )
        print(
            "[WARNING] Skipped until their saved state is fixed: "
            + ", ".join(sorted(blocked_jobs))
            + f". To see why and how to fix each one: {status_command}"
        )

    if use_slurm and not dryrun and schedule_followup:
        if incomplete_exists:
            if not dependency_job_ids:
                raise RuntimeError(
                    "Launcher work remains incomplete, but no active or newly "
                    "submitted worker job IDs are available for a follow-up "
                    "dependency. Review the launcher output and Slurm limits."
                )
            submit_launcher(
                ctx,
                tuple(sorted(dependency_job_ids, key=int)),
            )
        elif retry_limited_jobs:
            print(
                "[WARNING] Launcher follow-up stopped because automatic "
                "retry limits were reached for: "
                + ", ".join(sorted(retry_limited_jobs))
            )
            print(
                "Review those job logs before increasing "
                "launcher.slurm.max_failed_attempts and submitting the "
                "campaign again."
            )
        elif blocked_jobs:
            print(
                "[WARNING] Launcher follow-up stopped: the remaining "
                "experiments are blocked (see above). Submit the campaign "
                "again after fixing them."
            )
        else:
            print("[INFO] All launcher work is complete.")
    elif use_slurm and not dryrun and not incomplete_exists:
        if retry_limited_jobs:
            print(
                "[WARNING] Persistent coordinator stopped because automatic "
                "retry limits were reached for: "
                + ", ".join(sorted(retry_limited_jobs))
            )
        elif blocked_jobs:
            print(
                "[WARNING] Persistent coordinator stopped: the remaining "
                "experiments are blocked (see above)."
            )
        else:
            print("[INFO] All launcher work is complete.")

    return LauncherCycleResult(
        incomplete=incomplete_exists,
        retry_limited_jobs=tuple(sorted(retry_limited_jobs)),
        blocked_jobs=tuple(sorted(blocked_jobs)),
    )


def print_skipped_scenarios(ctx: LauncherContext, *, full: bool = False) -> None:
    """List the calibration scenarios that gages skip, with why, or count them."""
    skipped = getattr(ctx, "skipped_scenarios", ())
    if not skipped:
        return
    if full:
        print("\nSkipped calibration scenarios")
        print("-----------------------------")
        for item in skipped:
            print(f"{item.gage_id} | {item.scenario} | {item.reason}")
        return
    names = ", ".join(f"{item.gage_id}/{item.scenario}" for item in skipped[:10])
    if len(skipped) > 10:
        names += ", ..."
    print(
        f"[INFO] {len(skipped)} calibration scenario(s) skipped: {names}. "
        f"To see why: {launcher_invocation(ctx)} check --config "
        f"{getattr(ctx, 'launcher_config_file', '<file>')}"
    )


def print_check_report(ctx: LauncherContext) -> None:
    validate_context(ctx)
    print("Launcher Check")
    print("==============")
    print(f"Launcher config : {ctx.launcher_config_file}")
    print(f"Campaign name   : {ctx.campaign_name}")
    print(
        "Environment     : "
        + (str(ctx.environment_script) if ctx.environment_script else "inherited")
    )
    print("Sandbox settings: top-level blocks in the launcher configuration")
    print("Formulations    : resolved from the formulations block")
    container = getattr(ctx, "container", None)
    if container is None:
        print("Container       : none (sandbox runs on this computer)")
    else:
        runtime = next(
            (name for name in CONTAINER_RUNTIMES if shutil.which(name)),
            "NOT FOUND (source ./sandbox_activate.sh, or load the apptainer module)",
        )
        print(f"Container       : {container.image}")
        print(f"Container tool  : {runtime}")
        print("Container binds : " + ", ".join(container_bind_paths(ctx)))
        data_dir = container_data_dir(ctx)
        if data_dir is None:
            print("Container data  : none (SANDBOX_DATA_DIR is not set)")
        elif os.path.isdir(data_dir):
            print(f"Container data  : {data_dir}")
        elif container_data_dir_problem(ctx) is None:
            print(f"Container data  : {data_dir} (missing; the first run creates it)")
        else:
            print(f"Container data  : {data_dir} (MISSING, and cannot be created)")
    print(f"Worker script   : {worker_script_path(ctx)} (generated for Slurm runs)")
    print(f"Input dir       : {ctx.input_dir}")
    print(f"Output dir      : {ctx.output_dir}")
    print(f"Slurm logs      : {ctx.log_dir}")
    print(f"Tasks           : {', '.join(ctx.stages)}")
    print(
        "Scenario order  : "
        f"{ctx.scenario_execution_mode} "
        f"({', '.join(ctx.scenario_order)})"
    )
    print(f"Local workers   : {ctx.local['max_workers']}")
    print(f"Local delay     : {ctx.local['startup_delay_seconds']} sec")
    print(f"Calibration workers: {calibration_worker_count(ctx)}")
    print(f"Mapped gages    : {len(ctx.map_cfg['mapping'])}")
    print(f"Formulations    : {len(ctx.map_cfg['formulations'])}")
    if ctx.slurm:
        common_slurm = {
            key: value
            for key, value in ctx.slurm.items()
            if key not in {
                "calibration",
                "validation",
                "modules",
                "environment",
            }
        }
        print("Slurm settings  : " + ", ".join(
            f"{key}={value}" for key, value in common_slurm.items()
        ))
        modules = ctx.slurm.get("modules", [])
        environment = ctx.slurm.get("environment", {})
        print(
            "Slurm modules   : "
            + (", ".join(modules) if modules else "none")
        )
        print(
            "Slurm environment: "
            + (
                ", ".join(f"{name}={value}" for name, value in environment.items())
                if environment
                else "none"
            )
        )
        for stage in ("calibration", "validation"):
            settings = ctx.slurm[stage]
            workers = (
                calibration_worker_count(ctx)
                if stage == "calibration"
                else 1
            )
            if "mem_per_cpu" in settings:
                memory_text = f"{settings['mem_per_cpu']} per MPI task (varies by basin)"
            else:
                total_memory = scale_slurm_memory(settings["memory"], workers)
                memory_text = settings["memory"]
                if workers > 1:
                    memory_text += (
                        f" per worker ({total_memory} total for {workers} workers)"
                    )
            print(
                f"Slurm {stage:<11}: time={settings['time']}, "
                f"memory={memory_text}"
            )
    if ctx.selection_summary:
        print("\nResolved formulation selection")
        print("-------------------------------")
        for formulation_name, gage_count in ctx.selection_summary.items():
            print(f"{formulation_name}: {gage_count} gage(s)")
    print("\nResolved calibration plan")
    print("-------------------------")
    for gage_id in ctx.map_cfg["mapping"]:
        formulations = get_formulations_for_gage(ctx, gage_id)
        model_dir = model_name_to_dir(formulations[0][0])
        for scenario in get_calibration_scenarios(ctx, gage_id):
            resolved_period = resolve_time_period(
                scenario.calibration,
                f"launcher plan {gage_id}.{scenario.display_name}",
                allow_selected_years=True,
            )
            simulation_time = resolved_period["simulation_time"]
            _, metadata_index_dir = experiment_dirs(
                ctx,
                model_dir,
                scenario.name,
            )
            metadata_file = metadata_index_dir / f"run_{gage_id}.yml"
            if metadata_file.is_file():
                model_tasks = get_num_cpus(metadata_index_dir, gage_id)
                workers = calibration_worker_count(ctx)
                tasks = str(model_tasks * workers)
                if workers > 1:
                    tasks += f" ({workers} workers x {model_tasks})"
            else:
                tasks = "pending config"
            years = (
                ",".join(str(year) for year in scenario.selected_years)
                if scenario.selected_years
                else "all post-spinup values"
            )
            print(
                f"{gage_id} | {scenario.display_name} | "
                f"{simulation_time['start_time']} to "
                f"{simulation_time['end_time']} | "
                f"years: {years} | MPI tasks: {tasks} | "
                f"formulations: {len(formulations)}"
            )
    print_skipped_scenarios(ctx, full=True)
    validate_launcher_resources(ctx, verbose=True)
    if container is not None and not container.image_is_file:
        print(
            "\n[INFO] The container image is not checked here: it is downloaded "
            "when the campaign starts, and checked then."
        )
    else:
        check_container_image(ctx)
    print("Launcher configuration and required resources look valid.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="sandbox-launcher", description="Run or inspect Sandbox Launcher jobs.")
    parser.add_argument(
        "--container", action="store_true",
        help="Run Sandbox in the HPC image; keep the launcher on the host.",
    )
    parser.add_argument(
        "mode",
        choices=["run", "submit", "dryrun", "status", "check"],
        help=(
            "Run locally, submit to Slurm, preview execution, show status, "
            "or validate launcher inputs."
        ),
    )
    parser.add_argument(
        "--backend",
        choices=["slurm", "local"],
        default="slurm",
        help="Execution backend for run and dryrun modes.",
    )
    parser.add_argument(
        "--config",
        default="launcher_config.yaml",
        help=(
            "Path to any launcher YAML configuration file. Defaults to the "
            "repository example."
        ),
    )
    parser.add_argument(
        "--coordinator",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help=(
            "Before submit, archive this campaign's launcher history and "
            "retry counts while preserving experiment outputs and logs."
        ),
    )
    status_view = parser.add_mutually_exclusive_group()
    status_view.add_argument(
        "--summary",
        dest="status_view",
        action="store_const",
        const="summary",
        help="Print campaign status totals (the default status view).",
    )
    status_view.add_argument(
        "--detailed",
        dest="status_view",
        action="store_const",
        const="detailed",
        help="Print campaign totals and one line per resolved experiment.",
    )
    for view_name, state in STATUS_FILTERS.items():
        status_view.add_argument(
            f"--{view_name.replace('_', '-')}",
            dest="status_view",
            action="store_const",
            const=view_name,
            help=(
                f"Print only {state.lower().replace('_', ' ')} jobs and "
                "their gage IDs."
            ),
        )
    parser.set_defaults(status_view="summary")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    reset_requested = getattr(args, "reset", False)
    if reset_requested and args.mode != "submit":
        raise ValueError("--reset may only be used with 'submit'")
    ctx = load_context(Path(args.config), status_only=args.mode == "status", use_container=args.container)
    print(f"\n=== Sandbox Launcher Started @ {datetime.now()} ===")

    if args.mode == "check":
        print_check_report(ctx)
        return

    validate_context(ctx)
    if args.mode == "status":
        check_status(
            ctx,
            detailed=args.status_view == "detailed",
            state_filter=STATUS_FILTERS.get(args.status_view),
        )
        return
    validate_launcher_resources(ctx)
    print_skipped_scenarios(ctx)
    if args.mode == "submit":
        if reset_requested:
            reset_launcher_history(ctx)
        submit_launcher(ctx)
        return

    if getattr(args, "coordinator", False):
        if args.mode != "run" or args.backend != "slurm":
            parser_error = (
                "--coordinator is an internal option requiring "
                "'run --backend slurm'"
            )
            raise ValueError(parser_error)
        run_persistent_coordinator(ctx)
        return

    if args.mode == "run":
        check_container_image(ctx, record=True)
    runner(
        ctx,
        use_slurm=args.backend == "slurm",
        dryrun=args.mode == "dryrun",
    )


if __name__ == "__main__":
    main()
