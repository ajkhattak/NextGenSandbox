#!/usr/bin/env python3
"""Smoke test of parallel runs and an interrupted calibration, in any environment.

It uses the data of the first tutorial run (3 divides, no downloads):

1. A control run on 1 process and on 3 MPI processes gives the same flow.
2. A calibration on 3 MPI processes, stopped partway, continues from its
   checkpoint with a restart, and finishes.

With the Sandbox environment active:

    python test/smoke_test_mpi_restart.py --work /path/to/new_folder

In the container image, put the command that runs it after "--":

    python3 test/smoke_test_mpi_restart.py --work /path/to/new_folder -- \\
        apptainer run --cleanenv nextgen-sandbox.sif

Only the Python standard library is used, so the host needs no Sandbox
environment. The GitHub Actions workflow container.yml runs it with Apptainer.
"""
import argparse
import csv
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "examples" / "tutorial" / "1_offline" / "data"
GAGE = "01308000"
PROCESSES = 3
ITERATIONS = 8
STOP_AFTER = 3  # stop the calibration when this iteration is in its log
TIME = {"start": "2016-10-01", "spinup": "5 days", "end": "2016-12-31 23:00:00"}


def fail(message):
    sys.exit(f"FAILED: {message}")


def write_config(work, name, output, simulation):
    """Write a Sandbox configuration (JSON is also YAML) and return its path."""
    config = {
        "general": {
            "input_dir": "data",
            "output_dir": output,
            "gages": {"option": "gpkg", "gpkg": {"dir": "data/gage_<gage_id>.gpkg"}},
        },
        "forcings": {
            "format": ".nc",
            "forcing_dir": "data/forcing_<gage_id>.nc",
            "rechunk": False,
            "time": {"start": "2016-10-01", "end": "2017-09-30 23:00:00"},
            "gages": "all",
        },
        "observations": {
            "streamflow": {
                "layout": "point",
                "path": "data/streamflow_<gage_id>.csv",
                "time_column": "value_time",
                "value_column": "value",
                "units": "m3/s",
            }
        },
        "calibration": {
            "optimizer": {"algorithm": "dds", "iterations": ITERATIONS, "random_seed": 444},
            "objective": {"function": "kge"},
        },
        "formulations": {"pet_cfe": {"models": "PET, CFE, T-ROUTE", "verbosity": 0}},
        "simulation": {"gages": "all", **simulation},
    }
    path = work / f"{name}.yaml"
    path.write_text(json.dumps(config, indent=2) + "\n")
    return path


def partitioning(processes):
    if processes == 1:
        return {"mode": "serial"}
    return {"mode": "parallel", "max_nexus_per_proc": 1, "max_procs": processes}


def start(runner, config, log):
    command = [*runner, "sandbox", "--conf", "--run", "-i", str(config)]
    print(f"  {' '.join(command)}", flush=True)
    # Its own process group, so that the whole run can be stopped, as Slurm does.
    return subprocess.Popen(
        command, cwd=config.parent, stdout=log.open("w"), stderr=subprocess.STDOUT, start_new_session=True
    )


def run(runner, config):
    log = config.with_suffix(".log")
    code = start(runner, config, log).wait()
    text = log.read_text(errors="replace")
    if code != 0:
        print("\n".join(text.splitlines()[-40:]))
        fail(f"{config.name} ended with exit code {code}; see {log}")
    return text


def read_flow(folder):
    """Each nexus's time series: {file name: [(time, flow), ...]}."""
    flow = {}
    for path in sorted(folder.rglob("nex-*_output.csv")):
        with path.open(newline="") as file:
            flow[path.name] = [(row[-2].strip(), float(row[-1])) for row in csv.reader(file) if row]
    return flow


def check_mpi(runner, work):
    print(f"1. A control run on 1 and on {PROCESSES} processes")
    flow = {}
    for processes in (1, PROCESSES):
        name = f"control_{processes}"
        simulation = {"tasks": ["control"], "time": {"control": TIME}, "partitioning": partitioning(processes)}
        text = run(runner, write_config(work, name, f"output/{name}", simulation))
        if processes > 1 and f"mpirun -np {processes} " not in text:
            fail(f"ngen did not start with mpirun -np {processes}; see {name}.log")
        flow[processes] = read_flow(work / "output" / name)

    serial, parallel = flow[1], flow[PROCESSES]
    if len(serial) != 3 or serial.keys() != parallel.keys():
        fail(f"expected the same 3 nexus files, found {sorted(serial)} and {sorted(parallel)}")
    for name, rows in serial.items():
        others = parallel[name]
        if not rows or [time for time, _ in rows] != [time for time, _ in others]:
            fail(f"{name} has other times on {PROCESSES} processes")
        for (when, one), (_, other) in zip(rows, others):
            if not math.isclose(one, other, rel_tol=1e-6, abs_tol=1e-9):
                fail(f"{name} differs at {when}: {one} on 1 process, {other} on {PROCESSES}")
    if not any(value > 0 for rows in serial.values() for _, value in rows):
        fail("the control run gave no flow")
    print(f"  Same flow at {len(serial)} nexuses, {len(next(iter(serial.values())))} time steps each")


def read_objectives(output):
    """The calibration's worker folder and log: [(iteration, objective), ...]."""
    logs = list(output.rglob("objective_log.txt"))
    if len(logs) > 1:
        fail(f"the restart made another worker folder: {[str(log.parent) for log in logs]}")
    if not logs:
        return None, []
    # A last line without its end is still being written.
    lines = [line for line in logs[0].read_text().splitlines(keepends=True) if line.endswith("\n")]
    return logs[0].parent, [(int(line.split(",")[0]), float(line.split(",")[1])) for line in lines if line.strip()]


def stop(process):
    """End the run and everything it started: SIGTERM, then SIGKILL, as Slurm does."""
    for signal_number, seconds in ((signal.SIGTERM, 20), (signal.SIGKILL, 5)):
        try:
            os.killpg(process.pid, signal_number)
        except ProcessLookupError:
            break
        try:
            process.wait(seconds)
        except subprocess.TimeoutExpired:
            continue
    process.wait()


def check_restart(runner, work, timeout):
    print(f"2. A calibration on {PROCESSES} processes, stopped after iteration {STOP_AFTER} of {ITERATIONS}")
    output = work / "output" / "calibration"
    shared = {"time": {"calibration": TIME}, "partitioning": partitioning(PROCESSES)}
    config = write_config(work, "calibration", "output/calibration", {"tasks": ["calibration"], **shared})
    log = config.with_suffix(".log")
    process = start(runner, config, log)
    deadline = time.monotonic() + timeout
    while True:
        _, before = read_objectives(output)
        if before and before[-1][0] >= STOP_AFTER:
            break
        if process.poll() is not None:
            print("\n".join(log.read_text(errors="replace").splitlines()[-40:]))
            fail(f"the calibration ended before it was stopped; see {log}")
        if time.monotonic() > deadline:
            stop(process)
            fail(f"the calibration did not reach iteration {STOP_AFTER} in {timeout} s; see {log}")
        time.sleep(0.2)
    stop(process)
    time.sleep(2)  # for ngen processes that end after mpirun does

    worker, before = read_objectives(output)
    if before[-1][0] >= ITERATIONS:
        fail("the calibration finished before it was stopped, so the restart is not tested")
    print(f"  Stopped with iterations 0 to {before[-1][0]} in the log")

    simulation = {"tasks": ["restart"], "restart_dir": str(worker), **shared}
    run(runner, write_config(work, "restart", "output/calibration", simulation))
    _, after = read_objectives(output)
    added = after[len(before):]
    if after[: len(before)] != before:
        fail("the restart changed the iterations that were already in the log")
    # The iteration that was being saved when the run stopped may run again.
    if not added or added[0][0] < before[-1][0] or added[-1][0] != ITERATIONS:
        fail(f"expected iterations {before[-1][0] + 1} to {ITERATIONS} after the restart, found {added}")
    if int((worker / "best_params.txt").read_text().split()[0]) != ITERATIONS:
        fail(f"best_params.txt is not at iteration {ITERATIONS}")
    print(f"  The restart continued with iterations {added[0][0]} to {added[-1][0]}, in the same worker folder")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, required=True, help="new folder for the inputs, outputs, and logs")
    parser.add_argument("--timeout", type=int, default=600, help="seconds the calibration may take to be stopped")
    parser.add_argument("runner", nargs="*", metavar="COMMAND", help="command that runs the container, after --")
    args = parser.parse_args()
    work = args.work.resolve()
    if work.exists() and any(work.iterdir()):
        parser.error(f"--work must be a new or empty folder: {work}")
    work.mkdir(parents=True, exist_ok=True)
    # The runs start in the work folder.
    runner = [os.path.abspath(part) if os.path.isfile(part) else part for part in args.runner]
    shutil.copytree(DATA, work / "data")

    check_mpi(runner, work)
    check_restart(runner, work, args.timeout)
    print("PASSED: MPI and calibration restart")


if __name__ == "__main__":
    main()
