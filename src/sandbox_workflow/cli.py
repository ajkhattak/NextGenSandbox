############################################################################################
# Author  : Ahmad Jan Khattak
# Contact : ajkhattak@gmail.com
# Date    : July 16, 2024
############################################################################################

import os
import re
import shlex
import shutil
import sys
import subprocess
import argparse
import tempfile
import yaml
from pathlib import Path
import platform


from . import (
    batch,
    datasets,
    forcing,
    driver,
    helper,
    launcher_files,
    network_check,
    runner,
    schema,
    streamflow_download,
    trained_models,
)
from .calibration_config import absolutize_optimizer_settings_file
from .config_schema import check_config, load_and_validate
from .context import SandboxContext
from .formulations_registry import get_supported_formulations
from .terrain import main as terrain_main

# Repository folder: src/sandbox_workflow/cli.py -> repository root.
sandbox_dir = Path(__file__).resolve().parents[2]


def check_required_env_vars():

    required_vars = [
        "SANDBOX_DIR",
        "SANDBOX_BUILD_DIR",
        "SANDBOX_DATA_DIR",
        "NGEN_DIR",
        "SANDBOX_ENV",
        "FORCING_ENV",
    ]

    missing = [
        var
        for var in required_vars
        if not os.environ.get(var)
    ]

    if missing:

        print("")
        print("Error: Required sandbox environment variables are not defined:")
        print("")

        for var in missing:
            print(f"{var}")

        print("")
        print("Source the Sandbox environment profile from the repository folder:")
        print("")
        print("  source ./sandbox_activate.sh")
        print("")

        sys.exit(1)


def check_environment_loaded() -> None:
    """Stop before any step when the Sandbox environment is not loaded in this shell.

    A shell on another node can inherit the variables that sandbox_activate.sh
    set, and find sandbox, without the modules of sandbox_settings.sh. The mpirun
    that sandbox_activate.sh noted is then missing.
    """
    check_required_env_vars()

    mpirun = os.environ.get("SANDBOX_MPIRUN")
    if not mpirun:
        return  # no MPI when the environment was loaded
    activate = f"source {shlex.quote(str(Path(os.environ['SANDBOX_DIR']) / 'sandbox_activate.sh'))}"
    found = shutil.which("mpirun")
    if found is None:
        sys.exit(
            "ERROR: The Sandbox environment is only partly loaded in this shell: its modules are missing\n"
            f"(mpirun was {mpirun} and is no longer found). This happens in a new shell, for example\n"
            "on a compute node, that inherits variables but not modules. Load the environment here:\n\n"
            f"  {activate}\n\n"
            "Then run the same command again."
        )
    if str(Path(mpirun).parent) not in os.environ.get("PATH", "").split(os.pathsep):
        print(
            f"WARNING: mpirun is now {found}; it was {mpirun} when the Sandbox environment\n"
            f"was loaded. Unless you changed it on purpose, run: {activate}",
            file=sys.stderr,
        )


def configure_runtime_environment():
    check_required_env_vars()

    sandbox_build_dir = Path(os.environ["SANDBOX_BUILD_DIR"])

    # Only configure R environment on HPC (Linux)
    if platform.system() == "Linux":
        venv_subset = sandbox_build_dir / "rvenv" / "venv_subset"
        rscript = venv_subset / "bin" / "Rscript"

        os.environ["R_LIBS_USER"] = str(venv_subset / "lib" / "R" / "library")
        os.environ["PROJ_LIB"] = str(venv_subset / "share" / "proj")
        os.environ["PATH"] = f"{venv_subset}/bin:" + os.environ.get("PATH", "")

    else:
        # macOS / local development
        rscript = Path("Rscript")  # assume system R

    return sandbox_build_dir, rscript


def check_sandbox_venv(sandbox_build_dir):
    SANDBOX_ENV = Path(os.environ.get("SANDBOX_ENV"))

    # Check if the virtual environment exists
    if not SANDBOX_ENV.exists():
        print(f"Error: NextGen virtual environment {SANDBOX_ENV} not found under directory: {sandbox_build_dir}/venv")
        sys.exit(1)

    # Detect active Python environment
    VENV_ACTIVE  = Path(sys.prefix)
    CONDA_ACTIVE = os.environ.get("CONDA_PREFIX")

    # Resolve paths to handle symlinks
    expected = SANDBOX_ENV.resolve()
    active   = VENV_ACTIVE.resolve()
    conda_active = Path(CONDA_ACTIVE).resolve() if CONDA_ACTIVE else None

    # Check if either venv or conda env matches
    if not (active.samefile(expected) or (conda_active and conda_active.samefile(expected))):
        print("Error: sandbox is not running in the expected Python virtual environment.")
        print(f"Expected: {SANDBOX_ENV}")
        print(f"Active sys.prefix: {VENV_ACTIVE}")
        if CONDA_ACTIVE:
            print(f"Active CONDA_PREFIX: {CONDA_ACTIVE}")
        sys.exit(1)

    others = other_sandbox_libraries(SANDBOX_ENV)
    if others:
        print("Error: this shell also loads libraries from another NextGenSandbox environment:")
        for entry in others:
            print(f"  {entry}")
        print(
            f"ngen would mix them with this environment's ({SANDBOX_ENV}) and can fail,\n"
            'for example with an "undefined symbol" error. Run `source ./sandbox_activate.sh`\n'
            "again in this checkout, which removes them, or open a new terminal."
        )
        sys.exit(1)


def other_sandbox_libraries(sandbox_env, environ=None) -> list:
    """LD_PRELOAD and LD_LIBRARY_PATH entries of a Sandbox environment other than sandbox_env."""
    environ = os.environ if environ is None else environ
    own = Path(sandbox_env).resolve()
    found = []
    for name in ("LD_PRELOAD", "LD_LIBRARY_PATH"):
        for entry in re.split(r"[:\s]+", environ.get(name, "")):
            if not entry:
                continue
            path = Path(entry)
            lib = path if path.name == "lib" else path.parent  # a library folder, or a preloaded file
            env = lib.parent
            if (lib.name, env.name, env.parent.name) == ("lib", "sandbox", "venv") and env.resolve() != own:
                found.append(f"{name}: {entry}")
    return found


def selected_workflow_steps(args):
    return [
        name
        for name in ["subset", "forc", "conf", "run"]
        if getattr(args, name)
    ]


def normalize_dryrun_args(args):
    if not args.dryrun:
        return

    steps = selected_workflow_steps(args)
    if not steps:
        args.run = True
        return

    raise ValueError("--dryrun is a standalone workflow mode. Do not combine it with --run, --conf, --subset, or --forc.")


def validate_batch_args(args):
    """Check the options for running --subset or --forc in parallel (--jobs)."""
    batch_only = [
        name
        for name, given in (
            ("--resume", args.resume),
            ("--log-dir", args.log_dir is not None),
            ("--allow-oversubscribe", args.allow_oversubscribe),
        )
        if given
    ]
    if args.jobs is None:
        if batch_only:
            raise ValueError(
                f"{', '.join(batch_only)} can only be used with --jobs "
                "(use --jobs 1 to run one gage at a time)"
            )
        return

    steps = selected_workflow_steps(args)
    if args.dryrun or steps not in (["subset"], ["forc"]):
        raise ValueError("--jobs runs one step in parallel: use it with --subset or with --forc, alone")
    if args.gage_id:
        raise ValueError("--jobs runs every selected gage; do not combine it with --gage")
    if args.jobs < 1:
        raise ValueError("--jobs must be a positive integer")


def validate_output_management_args(args):
    if args.replace_existing and args.reset_output:
        raise ValueError(
            "--replace-existing and --reset-output cannot be used together"
        )

    if args.reset_output and not args.conf:
        raise ValueError("--reset-output can only be used with --conf")

    if args.replace_existing and not (args.conf or args.run):
        raise ValueError(
            "--replace-existing can only be used with --conf or --run"
        )

    if args.replace_existing and args.conf and args.run:
        raise ValueError(
            "--replace-existing requires exactly one of --conf or --run"
        )

    if args.dryrun and (args.replace_existing or args.reset_output):
        raise ValueError(
            "--dryrun cannot be combined with output deletion options"
        )


def validate_output_management_task(args, task_type):
    state_dependent_tasks = {"validation", "restart"}
    if task_type not in state_dependent_tasks:
        return

    if args.reset_output:
        raise ValueError(
            f"--reset-output cannot be used with task_type: {task_type} because "
            "that task depends on existing calibration state"
        )

    if args.run and args.replace_existing:
        raise ValueError(
            f"--run --replace-existing cannot be used with task_type: "
            f"{task_type} because that task depends on existing calibration "
            "state"
        )


def Sandbox(args, sandbox_config, rscript, dryrun=False):

    if (args.subset):
        print ("Generating geopackages...", flush=True)

        try:
            subprocess.run(
                [
                    str(rscript),
                    str(sandbox_dir / "src/sandbox_subset/main.R"),
                    str(sandbox_config),
                    str(sandbox_dir),
                ],
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 2:
                sys.exit(
                    "Subsetting setup/configuration failed. "
                    "See the R error output above for the configuration issue."
                )
            if exc.returncode == 3:
                sys.exit(
                    "Subsetting failed for one or more gages/resources. "
                    "See the R error output above and "
                    "<input_dir>/failed_gages/<gage_id>/subsetting_error.txt "
                    "for gage/resource-specific details."
                )
            sys.exit(
                "Failed during geopackage generation/subsetting step. "
                f"R exited with status {exc.returncode}. "
                "See the R error output above for details."
            )
        print("NextGenSandbox subset step completed successfully.")

    if (args.forc):
        print ("Generating forcing data...")
        process_forcing = forcing.ForcingProcessor(sandbox_dir, sandbox_config)
        status          = process_forcing.download_forcing()

        if (status):
            sys.exit("Failed during downloading forcing data step...")
        else:
            print("NextGenSandbox forcing step completed successfully.")

    if not (args.conf or args.run):
        print ("**********************************")
        return

    mode = "conf" if args.conf else "run"

    ctx = SandboxContext(
        sandbox_dir=Path(sandbox_dir),
        sandbox_config_path=sandbox_config,
        dryrun=dryrun,
        mode=mode
    )

    try:
        ctx.initialize()
    except schema.MappingError as error:
        sys.exit(f"ERROR: {error}")
    validate_output_management_task(args, ctx.task_type)

    if (args.conf):
        # LSTM and dHBV read trained models and attribute files; download dHBV's
        # the first time, or stop with advice before any file is generated.
        try:
            trained_models.prepare(ctx.model_registry, ctx.sandbox_dir)
        except trained_models.TrainedModelError as error:
            sys.exit(f"ERROR: {error}")

        for output_dir in ctx.output_dirs:
            if ctx.task_type != "validation":
                if args.reset_output:
                    print(f"Resetting gage output directory: {output_dir}")
                elif args.replace_existing:
                    print(
                        "Replacing generated configs: "
                        f"{helper.configuration_dir(output_dir, ctx.task_type)}"
                    )
                helper.prepare_configuration_output(
                    output_dir,
                    ctx.task_type,
                    project_output_dir=ctx.output_dir,
                    replace_existing=args.replace_existing,
                    reset_output=args.reset_output,
                )

            if "validation" in ctx.simulation_tasks:
                validation_names = [
                    period.get("name", "validation")
                    for period in ctx.validation_periods
                ]
                if args.replace_existing:
                    print(
                        "Replacing generated validation configs: "
                        f"{output_dir / 'configs' / 'validation'}"
                    )
                helper.prepare_validation_configuration_output(
                    output_dir,
                    validation_names,
                    project_output_dir=ctx.output_dir,
                    replace_existing=args.replace_existing,
                )

        print ("Generating config files...")
        status = driver.Driver(ctx).run()

        if (status):
            sys.exit("Failed during generating config files step...")
        else:
            print("NextGenSandbox configuration step completed successfully.")

    if (args.run):
        if args.replace_existing:
            for output_dir in ctx.output_dirs:
                print(f"Replacing run artifacts: {output_dir}")
                helper.replace_run_output(
                    output_dir,
                    ctx.task_type,
                    project_output_dir=ctx.output_dir,
                    metadata_file=ctx.metadata_file if ctx.metadata_enabled else None,
                )

        print ("Running NextGen simulations...")

        status = runner.Runner(ctx).run()
        #status  = _runner.run()

        if (status):
            sys.exit("Failed during ngen-cal execution...")
        else:
            print("NextGenSandbox run step completed successfully.")

    print ("**********************************")


def write_gage_override_config(
    sandbox_config,
    gage_id,
    *,
    subset=False,
    forc=False,
    conf=False,
    run=False,
):
    with open(sandbox_config, "r") as file:
        config = yaml.safe_load(file)

    absolutize_optimizer_settings_file(config, sandbox_config)

    selected_steps = [
        name
        for name, enabled in {
            "subset": subset,
            "forc": forc,
            "conf": conf,
            "run": run,
        }.items()
        if enabled
    ]
    if len(selected_steps) != 1:
        raise ValueError("--gage can be used with exactly one workflow step")

    step = selected_steps[0]
    if step == "subset":
        # The block is optional, and may be left empty.
        config["subsetting"] = {**(config.get("subsetting") or {}), "gages": gage_id}
    elif step == "forc":
        config.setdefault("forcings", {})["gages"] = gage_id
    else:
        config.setdefault("simulation", {})["gages"] = gage_id

    temp_file = tempfile.NamedTemporaryFile(
        mode="w",
        prefix=f"sandbox_{step}_{gage_id}_",
        suffix=".yaml",
        delete=False,
    )
    with temp_file:
        yaml.safe_dump(config, temp_file, default_flow_style=False, sort_keys=False)

    temp_path = Path(temp_file.name)
    return temp_path, temp_path


OTHER_COMMANDS_HELP = """other commands:
  sandbox --container ...      run a command in the HPC image instead of on the host
  sandbox --container plot FILE [FILE ...]
                               plot one or more tutorial runs from their YAML files
  sandbox results OUTPUT       export metrics.parquet and streamflow.parquet
                               to OUTPUT/summary/
  sandbox terrain GPKG         generate terrain rasters and divide attributes for a
                               whole geopackage, or several with -i FILE
  sandbox validate [-i FILE]   check a configuration file and list every problem
  sandbox download NAME        download data into $SANDBOX_DATA_DIR ahead of time
                               (NAME: all, hydrofabric, dhbv, or lstm)
  sandbox download --list      list that data and what is downloaded
  sandbox download usgs_streamflow -i FILE
                               download the streamflow a configuration needs,
                               after showing the period and folder and asking
Run "sandbox validate -h" or "sandbox download -h" for their options."""


def default_config_path() -> Path:
    return sandbox_dir / "configs" / "sandbox_config.yaml"


def run_validate(argv) -> int:
    parser = argparse.ArgumentParser(
        prog="sandbox validate",
        description=(
            "Check a NextGenSandbox configuration file and list every problem: "
            "unknown or misspelled keys, wrong types or values, leftover "
            "placeholders, then dates, gage lists, calibration settings, and "
            "the formulation."
        ),
    )
    parser.add_argument("config", nargs="?", metavar="FILE", help="configuration file")
    parser.add_argument("-i", dest="config_option", metavar="FILE", help="configuration file (same as FILE)")
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="check keys, types, and values only; skip the dates, gage lists, and formulation checks",
    )
    args = parser.parse_args(argv)
    if args.config and args.config_option and args.config != args.config_option:
        parser.error("give the configuration file once, either as FILE or with -i")
    path = Path(args.config_option or args.config or default_config_path())
    if args.schema_only:
        _, report = load_and_validate(path)
    else:
        report = check_config(path, sandbox_dir)
    print(report.format())
    return 0 if report.ok else 1


STREAMFLOW = "usgs_streamflow"


def run_download(argv) -> int:
    names = sorted(datasets.DOWNLOADS)
    parser = argparse.ArgumentParser(
        prog="sandbox download",
        description=(
            "Download data that Sandbox uses into $SANDBOX_DATA_DIR ahead of time, "
            "for example on a login node with internet access. Steps that need the "
            "data also download it themselves the first time. usgs_streamflow is "
            "different: it downloads one project's streamflow, for the gages, the "
            "simulation periods, and the observations.streamflow folder of its "
            "configuration (-i), and asks you to confirm them first."
        ),
    )
    parser.add_argument(
        "name",
        nargs="?",
        choices=["all", *names, STREAMFLOW],
        help="; ".join(
            [f"all: every dataset below except {STREAMFLOW}"]
            + [f"{name}: {datasets.DOWNLOAD_HELP[name]}" for name in names]
            + [f"{STREAMFLOW}: the USGS streamflow that the configuration given with -i needs"]
        ),
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the datasets, their sizes, and which are downloaded; downloads nothing",
    )
    project = parser.add_argument_group(f"options for {STREAMFLOW}")
    project.add_argument("-i", dest="config", metavar="FILE", help="Sandbox or Sandbox Launcher configuration file")
    project.add_argument(
        "--jobs", type=int, metavar="N", choices=range(1, streamflow_download.MAX_JOBS + 1),
        help=(
            f"download N gages at a time, 1 to {streamflow_download.MAX_JOBS} because USGS "
            f"limits requests (default: {streamflow_download.DEFAULT_JOBS})"
        ),
    )
    project.add_argument(
        "--skip-existing", action="store_true",
        help="download only the gages without a file yet, for example after USGS's request limit",
    )
    project.add_argument(
        "--time-series-id", dest="time_series_ids", nargs="+", action="extend", default=[], metavar="ID",
        help="USGS time series to use for a gage whose discharge series overlap; the download lists them",
    )
    project.add_argument("--yes", action="store_true", help="download without asking, for scripts")
    args = parser.parse_args(argv)
    project_options = args.config or args.jobs or args.skip_existing or args.time_series_ids or args.yes
    if args.name != STREAMFLOW and project_options:
        parser.error(f"-i, --jobs, --skip-existing, --time-series-id, and --yes are for {STREAMFLOW} only")
    if args.name == STREAMFLOW:
        if args.list:
            parser.error("use --list on its own")
        if not args.config:
            parser.error(f"{STREAMFLOW} needs a configuration file: -i FILE")
        return streamflow_download.download(
            Path(args.config),
            sandbox_dir,
            jobs=args.jobs or streamflow_download.DEFAULT_JOBS,
            skip_existing=args.skip_existing,
            time_series_ids=tuple(args.time_series_ids),
            assume_yes=args.yes,
        )
    if args.list:
        if args.name:
            parser.error("use --list on its own")
        print("\n".join(datasets.download_table()))
        return 0
    if not args.name:
        parser.error("name a dataset to download, or all, or use --list")

    selected = names if args.name == "all" else [args.name]
    for name in selected:
        for dataset in datasets.DOWNLOADS[name]:
            if dataset.present():
                print(f"Already downloaded: {dataset.path()}")
                continue
            problem = network_check.unreachable_reason(dataset.url)
            if problem:
                print(f"ERROR: Cannot reach {dataset.url}: {problem}", file=sys.stderr)
                return 1
            try:
                datasets.ensure(dataset)
            except datasets.DownloadError as error:
                print(f"ERROR: {error}", file=sys.stderr)
                return 1
    if args.name == "all":
        print()
        print("\n".join(datasets.download_table()))
        print()
        print("Next: the full workflow, online; see docs/tutorial_online.md")
        print("(https://ajkhattak.github.io/NextGenSandbox/tutorial_online/).")
    return 0


def run_terrain(argv) -> int:
    def find_rscript():
        check_environment_loaded()
        sandbox_build_dir, rscript = configure_runtime_environment()
        check_sandbox_venv(sandbox_build_dir)
        return rscript

    return terrain_main(argv, sandbox_dir, find_rscript)


def run_results(argv) -> int:
    from .results import main

    return main(argv)


SUBCOMMANDS = {
    "validate": run_validate,
    "download": run_download,
    "terrain": run_terrain,
    "results": run_results,
}


def check_config_before_run(path) -> None:
    """Stop before any workflow step when the configuration has structural errors."""
    _, report = load_and_validate(path)
    if report.errors:
        print(report.format(), file=sys.stderr)
        print(
            "\nFix the errors above, then run the command again. To check the file "
            f"on its own: sandbox validate -i {path}",
            file=sys.stderr,
        )
        sys.exit(1)
    if report.warnings:
        print(report.format(include_notes=False))


def main():

    if sys.argv[1:2] == ["--container"]:
        # Use the same entry point as an installation without host Python.
        wrapper = Path(os.environ.get("SANDBOX_DIR", sandbox_dir)) / "scripts/bootstrap/container-cli/sandbox"
        if not os.access(wrapper, os.X_OK):
            sys.exit("Container wrapper not found. Source ./sandbox_activate.sh from the repository.")
        os.execv(wrapper, [str(wrapper), *sys.argv[1:]])

    if len(sys.argv) > 1 and sys.argv[1] in SUBCOMMANDS:
        sys.exit(SUBCOMMANDS[sys.argv[1]](sys.argv[2:]))

    parser = argparse.ArgumentParser(
        description="NextGenSandbox workflow",
        epilog=OTHER_COMMANDS_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--subset", action='store_true',    help="Subset basin")
    parser.add_argument("--forc",   action='store_true',    help="Download forcing data")
    parser.add_argument("--conf",   action='store_true',    help="Generate config files")
    parser.add_argument("--run",    action='store_true',    help="Run NextGen simulations")
    parser.add_argument("-i",       dest="sandbox_infile",  type=str, required=False, metavar="FILE", help="sandbox config file")
    parser.add_argument("--gage",   dest="gage_id",         type=str, required=False, help="Run selected workflow step for one gage ID")
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help=(
            "With --conf, replace generated configs. With --run, remove "
            "existing run artifacts while preserving configs."
        ),
    )
    parser.add_argument(
        "--reset-output",
        action="store_true",
        help=(
            "With --conf, delete each selected gage output directory before "
            "generating fresh configs."
        ),
    )

    parser.add_argument(
        "--dryrun",
        action="store_true",
        help=(
            "Prepare and print run commands without executing ngen/ngen-cal. "
            "Use as a standalone workflow mode."
        ),
    )
    parser.add_argument("--formulations", action="store_true", help="List supported formulations and exit")

    parallel = parser.add_argument_group(
        "parallel subsetting and forcing",
        "Run --subset or --forc for several gages at once, one gage per job.\n"
        "Both steps need internet access: run them on an interactive or login\n"
        "node, not in a batch job on a compute node.",
    )
    parallel.add_argument(
        "--jobs", type=int, metavar="N",
        help="with --subset or --forc, run N gages at a time",
    )
    parallel.add_argument(
        "--resume", action="store_true",
        help="with --jobs, skip gages already recorded as successful in <general.input_dir>/sandbox_status.json",
    )
    parallel.add_argument(
        "--log-dir", type=Path, metavar="DIR",
        help="with --jobs, folder for per-gage logs (default: logs/<step>_<time> in the current folder)",
    )
    parallel.add_argument(
        "--allow-oversubscribe", action="store_true",
        help="with --jobs, allow more jobs than the CPUs Slurm allocated (SLURM_CPUS_PER_TASK)",
    )

    args = parser.parse_args()

    try:
        normalize_dryrun_args(args)
        validate_output_management_args(args)
        validate_batch_args(args)
    except ValueError as exc:
        parser.error(str(exc))

    if args.formulations:
        print("Formulations supported:\n")
        print("\n".join(get_supported_formulations()))
        print(
            "\n[INFO]: Formulations that omit T-ROUTE are allowed "
            "(e.g., NOM, CFE). All formulation components must be "
            "specified exactly as supported."
        )
        sys.exit(0)

    if len(sys.argv) >= 2:
        check_environment_loaded()

    if (args.sandbox_infile):
        if (os.path.exists(args.sandbox_infile)):
            sandbox_config = Path(args.sandbox_infile).resolve()
        else:
            parser.error(
                f"Sandbox config file does not exist: {args.sandbox_infile}"
            )
    else:
        sandbox_config = f"{sandbox_dir}/configs/sandbox_config.yaml"

    if len(sys.argv) >= 2:
        check_config_before_run(sandbox_config)
        # Relative paths, or a Sandbox Launcher file with one formulation: every
        # step, including the R subsetting and parallel jobs, reads the copy with
        # full paths that sandbox writes next to the file.
        config_file = Path(sandbox_config)
        sandbox_config = launcher_files.sandbox_config_file(config_file)
        if sandbox_config != config_file:
            ignored = (
                "its launcher settings are ignored, and "
                if launcher_files.is_launcher_config(yaml.safe_load(config_file.read_text()))
                else ""
            )
            print(
                f"Running {config_file.name}: {ignored}relative paths are taken from "
                f"{config_file.resolve().parent}. Settings used: {sandbox_config}"
            )

    # --subset and --forc download data; stop at once when it cannot be reached.
    for step in ("subset", "forc"):
        if getattr(args, step):
            with open(sandbox_config) as file:
                problem = network_check.check_data_sources(yaml.safe_load(file) or {}, step, sandbox_dir)
            if problem:
                print(problem, file=sys.stderr)
                sys.exit(1)

    # The hydrofabric that --subset cuts each gage from: subsetting.hydrofabric.gpkg_path,
    # or the NextGenSandbox hydrofabric, downloaded once to $SANDBOX_DATA_DIR/hydrofabric
    # (before any parallel runs start). The R subsetting reads it from the environment.
    if args.subset:
        with open(sandbox_config) as file:
            config_data = yaml.safe_load(file) or {}
        try:
            os.environ["SANDBOX_HYDROFABRIC_GPKG"] = str(datasets.resolve_hydrofabric(config_data))
        except datasets.DownloadError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            sys.exit(1)

    if args.jobs is not None:
        sys.exit(
            batch.run_batch(
                "subset" if args.subset else "forc",
                Path(sandbox_config),
                args.jobs,
                log_dir=args.log_dir,
                resume=args.resume,
                allow_oversubscribe=args.allow_oversubscribe,
            )
        )

    temp_config = None
    if args.gage_id:
        sandbox_config, temp_config = write_gage_override_config(
            sandbox_config,
            args.gage_id,
            subset=args.subset,
            forc=args.forc,
            conf=args.conf,
            run=args.run,
        )

    if (len(sys.argv) < 2):
        print ("No arguments are provide")
        sys.exit(0)

    sandbox_build_dir, rscript = configure_runtime_environment()

    # check if expected Python virtual env exists and activated
    check_sandbox_venv(sandbox_build_dir)

    try:
        Sandbox(args, sandbox_config, rscript, args.dryrun)
    finally:
        if temp_config:
            temp_config.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
