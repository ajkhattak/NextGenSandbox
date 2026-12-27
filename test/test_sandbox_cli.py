import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import yaml

from sandbox_workflow import cli as sandbox


class TestSandboxCommandLine(unittest.TestCase):
    def test_container_prefix_delegates_before_native_processing(self):
        root = Path(__file__).resolve().parents[1]
        args = ["--container", "--conf", "-i", "my config.yaml"]
        with (
            patch.dict(os.environ, SANDBOX_DIR=str(root)),
            patch.object(sys, "argv", ["sandbox", *args]),
            patch.object(os, "execv", side_effect=SystemExit) as run,
            self.assertRaises(SystemExit),
        ):
            sandbox.main()
        wrapper = root / "scripts/bootstrap/container-cli/sandbox"
        run.assert_called_once_with(wrapper, [str(wrapper), *args])

    def test_missing_config_file_exits_with_command_line_error(self):
        missing_config = "/tmp/nextgensandbox-missing-config.yaml"
        stderr = io.StringIO()

        with patch.object(
            sys,
            "argv",
            ["sandbox", "--conf", "-i", missing_config],
        ), patch.object(sandbox, "check_environment_loaded"), redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            sandbox.main()

        self.assertEqual(raised.exception.code, 2)
        self.assertIn(
            f"Sandbox config file does not exist: {missing_config}",
            stderr.getvalue(),
        )

    def test_gage_option_works_without_or_with_an_empty_subsetting_block(self):
        for block in ("", "subsetting:\n", "subsetting:\n  hydrofabric: {gpkg_path: /data/conus.gpkg}\n  gages: all\n"):
            with self.subTest(block=block), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "config.yaml"
                path.write_text("general: {domain: conus}\n" + block)
                written, _ = sandbox.write_gage_override_config(path, "01308000", subset=True)
                self.addCleanup(written.unlink)
                before = yaml.safe_load(block) or {}
                expected = {**(before.get("subsetting") or {}), "gages": "01308000"}
                self.assertEqual(yaml.safe_load(written.read_text())["subsetting"], expected)

    def parse_error(self, argv):
        stderr = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            sandbox.main()
        self.assertEqual(raised.exception.code, 2)
        return stderr.getvalue()

    def test_jobs_needs_exactly_one_of_subset_or_forc(self):
        for argv in (
            ["sandbox", "--conf", "--jobs", "2"],
            ["sandbox", "--subset", "--forc", "--jobs", "2"],
            ["sandbox", "--jobs", "2"],
        ):
            with self.subTest(argv=argv):
                self.assertIn("use it with --subset or with --forc", self.parse_error(argv))

    def test_jobs_and_gage_cannot_be_combined(self):
        self.assertIn("do not combine it with --gage", self.parse_error(["sandbox", "--forc", "--jobs", "2", "--gage", "01000001"]))

    def test_batch_options_need_jobs(self):
        self.assertIn("--resume can only be used with --jobs", self.parse_error(["sandbox", "--forc", "--resume"]))

    def test_jobs_runs_the_batch_after_checking_the_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.yaml"
            config.write_text("general: {}\n")
            seen = {}
            with (
                patch.object(sys, "argv", ["sandbox", "--subset", "-i", str(config), "--jobs", "3", "--resume"]),
                patch.object(sandbox, "check_environment_loaded"),
                patch.object(sandbox, "check_config_before_run") as checked,
                patch.object(sandbox.network_check, "check_data_sources", return_value=None),
                patch.object(sandbox.datasets, "resolve_hydrofabric", return_value=Path("/data/hf.gpkg")) as resolved,
                patch.dict(os.environ),
                patch.object(
                    sandbox.batch, "run_batch",
                    side_effect=lambda *a, **k: seen.update(gpkg=os.environ.get("SANDBOX_HYDROFABRIC_GPKG")) or 0,
                ) as run_batch,
                self.assertRaises(SystemExit) as raised,
            ):
                sandbox.main()
        self.assertEqual(raised.exception.code, 0)
        checked.assert_called_once()
        # The hydrofabric is ready (downloaded if needed) before the parallel runs start.
        resolved.assert_called_once()
        self.assertEqual(seen["gpkg"], "/data/hf.gpkg")
        run_batch.assert_called_once_with(
            "subset", config.resolve(), 3, log_dir=None, resume=True, allow_oversubscribe=False
        )

    def test_subset_and_forc_stop_when_the_data_cannot_be_reached(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.yaml"
            config.write_text("general: {}\n")
            stderr = io.StringIO()
            with (
                patch.object(sys, "argv", ["sandbox", "--forc", "-i", str(config), "--jobs", "2"]),
                patch.object(sandbox, "check_environment_loaded"),
                patch.object(sandbox, "check_config_before_run"),
                patch.object(sandbox.network_check, "check_data_sources", return_value="ERROR: cannot reach"),
                patch.object(sandbox.batch, "run_batch") as run_batch,
                redirect_stderr(stderr),
                self.assertRaises(SystemExit) as raised,
            ):
                sandbox.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("ERROR: cannot reach", stderr.getvalue())
        run_batch.assert_not_called()


class TestEnvironmentLoaded(unittest.TestCase):
    """A shell that inherits the variables of sandbox_activate.sh but not the modules."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mpirun = self.tool("openmpi")
        names = ("SANDBOX_DIR", "SANDBOX_BUILD_DIR", "SANDBOX_DATA_DIR", "NGEN_DIR", "SANDBOX_ENV", "FORCING_ENV")
        self.environ = {name: str(self.root) for name in names}

    def tool(self, folder):
        path = self.root / folder / "mpirun"
        path.parent.mkdir()
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    def check(self, path, **environ):
        err = io.StringIO()
        with patch.dict(os.environ, {**self.environ, "PATH": str(path), **environ}, clear=True), redirect_stderr(err):
            sandbox.check_environment_loaded()
        return err.getvalue()

    def test_loaded_environment_passes(self):
        self.assertEqual(self.check(self.mpirun.parent, SANDBOX_MPIRUN=str(self.mpirun)), "")

    def test_computer_without_mpi_passes(self):
        self.assertEqual(self.check("/nowhere"), "")

    def test_missing_modules_stop_with_the_command_to_run(self):
        with self.assertRaises(SystemExit) as raised:
            self.check("/nowhere", SANDBOX_MPIRUN=str(self.mpirun))
        self.assertIn("only partly loaded", raised.exception.code)
        self.assertIn(f"source {self.root}/sandbox_activate.sh", raised.exception.code)

    def test_another_mpirun_only_warns(self):
        other = self.tool("system")
        self.assertIn(f"mpirun is now {other}", self.check(other.parent, SANDBOX_MPIRUN=str(self.mpirun)))
        # A module loaded on top of the environment's own was chosen on purpose.
        both = f"{other.parent}:{self.mpirun.parent}"
        self.assertEqual(self.check(both, SANDBOX_MPIRUN=str(self.mpirun)), "")

    def test_every_step_stops_before_reading_the_configuration(self):
        for step in ("--subset", "--forc", "--conf", "--run", "--dryrun"):
            with (
                self.subTest(step=step),
                patch.dict(os.environ, {**self.environ, "PATH": "/nowhere", "SANDBOX_MPIRUN": str(self.mpirun)}, clear=True),
                patch.object(sys, "argv", ["sandbox", step, "-i", __file__]),
                patch.object(sandbox, "check_config_before_run") as checked,
                self.assertRaises(SystemExit) as raised,
            ):
                sandbox.main()
            self.assertIn("only partly loaded", raised.exception.code)
            checked.assert_not_called()


class TestOtherSandboxEnvironment(unittest.TestCase):
    def test_libraries_of_another_checkout_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "ng_sandbox_x" / "build" / "gcc" / "venv" / "sandbox"
            (own / "lib").mkdir(parents=True)
            link = Path(tmp) / "env_link"
            link.symlink_to(own)
            other = Path(tmp) / "NextGenSandbox" / "build" / "gcc" / "venv" / "sandbox"
            environ = {
                "LD_PRELOAD": f"{own}/lib/libexpat.so.1:{other}/lib/libstdc++.so.6",
                "LD_LIBRARY_PATH": f"{link}/lib:{other}/lib:/opt/netcdf/lib",
            }
            self.assertEqual(
                sandbox.other_sandbox_libraries(own, environ),
                [f"LD_PRELOAD: {other}/lib/libstdc++.so.6", f"LD_LIBRARY_PATH: {other}/lib"],
            )
            self.assertEqual(sandbox.other_sandbox_libraries(own, {"LD_LIBRARY_PATH": f"{own}/lib"}), [])

    def test_sandbox_stops_before_running_with_another_environment_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "build" / "venv" / "sandbox"
            (own / "lib").mkdir(parents=True)
            other = "/scratch/other/build/gcc/venv/sandbox/lib"
            out = io.StringIO()
            environ = {"SANDBOX_ENV": str(own), "CONDA_PREFIX": str(own), "LD_LIBRARY_PATH": other}
            with patch.dict(os.environ, environ), redirect_stdout(out), self.assertRaises(SystemExit) as raised:
                sandbox.check_sandbox_venv(Path(tmp) / "build")
            self.assertEqual(raised.exception.code, 1)
            self.assertIn(f"LD_LIBRARY_PATH: {other}", out.getvalue())
            self.assertIn("source ./sandbox_activate.sh", out.getvalue())


if __name__ == "__main__":
    unittest.main()
