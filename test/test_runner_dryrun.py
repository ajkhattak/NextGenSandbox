import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from sandbox_workflow.runner import Runner


class TestRunnerDryRun(unittest.TestCase):
    def test_slurm_single_process_requires_mpirun(self):
        with patch("sandbox_workflow.runner.shutil.which", return_value="/usr/bin/mpirun"):
            runner = Runner(SimpleNamespace())

        with patch.dict(os.environ, {"SLURM_JOB_ID": "12345"}, clear=False):
            self.assertTrue(runner.slurm_requires_mpi_launcher())

    def test_single_process_outside_slurm_does_not_require_mpirun(self):
        with patch("sandbox_workflow.runner.shutil.which", return_value="/usr/bin/mpirun"):
            runner = Runner(SimpleNamespace())

        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(runner.slurm_requires_mpi_launcher())

    def test_parallel_run_requires_mpirun_in_path(self):
        with patch("sandbox_workflow.runner.shutil.which", return_value=None):
            runner = Runner(SimpleNamespace())

        with self.assertRaisesRegex(RuntimeError, "mpirun was not found"):
            runner.validate_mpi_launcher(2)

    def test_slurm_single_process_requires_mpirun_in_path(self):
        with patch("sandbox_workflow.runner.shutil.which", return_value=None):
            runner = Runner(SimpleNamespace())

        with patch.dict(os.environ, {"SLURM_JOB_ID": "12345"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "mpirun was not found"):
                runner.validate_mpi_launcher(1)

    def test_linux_runtime_is_scoped_to_spawned_processes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sandbox_env = Path(temp_dir) / "sandbox"
            runtime = sandbox_env / "lib" / "libstdc++.so.6"
            runtime.parent.mkdir(parents=True)
            runtime.touch()

            runner = Runner(SimpleNamespace())
            runner.os_name = "Linux"
            original_library_path = os.environ.get("LD_LIBRARY_PATH")
            original_preload = os.environ.get("LD_PRELOAD")
            with patch.dict(
                os.environ,
                {
                    "SANDBOX_ENV": str(sandbox_env),
                    "LD_LIBRARY_PATH": "/hpc/netcdf/lib:/hpc/gcc/lib",
                },
                clear=False,
            ):
                os.environ.pop("LD_PRELOAD", None)
                run_env = runner.subprocess_environment()

                self.assertEqual(
                    run_env["LD_LIBRARY_PATH"].split(os.pathsep),
                    [
                        str(runtime.parent),
                        "/hpc/netcdf/lib",
                        "/hpc/gcc/lib",
                    ],
                )
                self.assertEqual(run_env["LD_PRELOAD"], str(runtime))
                self.assertNotIn("LD_PRELOAD", os.environ)

            self.assertEqual(
                os.environ.get("LD_LIBRARY_PATH"),
                original_library_path,
            )
            self.assertEqual(os.environ.get("LD_PRELOAD"), original_preload)

    def test_linux_runtime_preloads_the_environments_expat(self):
        # A pixi environment has no libstdc++.so.6, but its Python needs its own
        # expat even when ngen's libraries have loaded an older one.
        for files, expected in (
            (["libexpat.so.1"], ["libexpat.so.1"]),
            (["libstdc++.so.6", "libexpat.so.1"], ["libstdc++.so.6", "libexpat.so.1"]),
        ):
            with self.subTest(files=files), tempfile.TemporaryDirectory() as temp_dir:
                library_dir = Path(temp_dir) / "sandbox" / "lib"
                library_dir.mkdir(parents=True)
                for name in files:
                    (library_dir / name).touch()
                runner = Runner(SimpleNamespace())
                runner.os_name = "Linux"
                with patch.dict(
                    os.environ,
                    {"SANDBOX_ENV": str(library_dir.parent), "LD_PRELOAD": "/site/libfoo.so"},
                    clear=False,
                ):
                    run_env = runner.subprocess_environment()
                self.assertEqual(
                    run_env["LD_PRELOAD"].split(os.pathsep),
                    [str(library_dir / name) for name in expected] + ["/site/libfoo.so"],
                )
                self.assertEqual(run_env["LD_LIBRARY_PATH"].split(os.pathsep)[0], str(library_dir))

    def test_calibration_run_rejects_mismatched_resource_counts(self):
        ctx = SimpleNamespace(
            formulation="CFE",
            simulation_tasks=("calibration",),
            task_type="calibration",
            gage_ids=["12345678", "87654321"],
            gpkg_dirs=[Path("gage_12345678.gpkg"), Path("gage_87654321.gpkg")],
            output_dirs=[Path("12345678"), Path("87654321")],
            forcing_files=[Path("forcing_12345678.nc")],
        )
        runner = Runner(ctx)

        with self.assertRaises(ValueError):
            runner.run()

    def test_control_run_uses_context_resolved_resource_layout_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            gpkg_file = root / "inputs" / "hydrofabric" / "gage_12345678.gpkg"
            output_dir = root / "outputs" / "12345678"
            gpkg_file.parent.mkdir(parents=True)
            config_dir = output_dir / "configs" / "control"
            config_dir.mkdir(parents=True)
            gpkg_file.touch()
            (config_dir / "realization_test.json").touch()

            ctx = SimpleNamespace(
                gage_ids=["12345678"],
                gpkg_dirs=[gpkg_file],
                output_dirs=[output_dir],
                forcing_files=[root / "forcing.nc"],
                ngen_dir=root / "ngen",
                sandbox_dir=root,
                sandbox_config={"simulation": {"partitioning": {}}},
                simulation_time={
                    "start_time": "2010-01-01 00:00:00",
                    "end_time": "2010-01-02 00:00:00",
                },
                dryrun=True,
            )
            runner = Runner(ctx)

            with patch(
                "sandbox_workflow.runner.helper.prepare_basin_partitioning",
                return_value=(None, 1),
            ) as prepare_partitioning, patch("sandbox_workflow.runner.os.chdir"), patch(
                "sandbox_workflow.runner.os.getcwd",
                return_value=str(output_dir),
            ), patch.object(
                runner,
                "validate_configuration_profile",
            ):
                runner.run_ngen_without_calibration()

            prepare_partitioning.assert_called_once_with(
                root,
                gpkg_file,
                {},
                config_dir=config_dir,
            )

    def test_control_rerun_removes_the_nexus_file_ngen_does_not_replace(self):
        for dryrun in (True, False):
            with self.subTest(dryrun=dryrun), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                output_dir = root / "12345678"
                config_dir = output_dir / "configs" / "control"
                config_dir.mkdir(parents=True)
                (config_dir / "realization_test.json").touch()
                results = output_dir / "outputs" / "div"
                results.mkdir(parents=True)
                nexus_file = results / "formulation_default_nexuses.nc"
                other_file = results / "cat-1.csv"
                nexus_file.touch()
                other_file.touch()
                gpkg_file = root / "gage_12345678.gpkg"
                gpkg_file.touch()
                runner = Runner(
                    SimpleNamespace(
                        gage_ids=["12345678"],
                        gpkg_dirs=[gpkg_file],
                        output_dirs=[output_dir],
                        forcing_files=[root / "forcing.nc"],
                        ngen_dir=root / "ngen",
                        sandbox_dir=root,
                        sandbox_config={"simulation": {"partitioning": {}}},
                        simulation_time={},
                        dryrun=dryrun,
                    )
                )
                present_at_start = []

                def run_ngen(*args, **kwargs):
                    present_at_start.append(nexus_file.exists())
                    return SimpleNamespace(returncode=0)

                with patch(
                    "sandbox_workflow.runner.helper.prepare_basin_partitioning",
                    return_value=(None, 1),
                ), patch("sandbox_workflow.runner.os.chdir"), patch.object(
                    runner, "validate_configuration_profile"
                ), patch.object(
                    runner, "validate_mpi_launcher"
                ), patch.object(
                    runner, "subprocess_environment", return_value={"PYTHONEXECUTABLE": ""}
                ), patch(
                    "sandbox_workflow.runner.subprocess.run", side_effect=run_ngen
                ):
                    runner.run_ngen_without_calibration()

                self.assertEqual(present_at_start, [] if dryrun else [False])
                self.assertEqual(nexus_file.exists(), dryrun)
                self.assertTrue(other_file.exists())

    def test_combined_dryrun_skips_validation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            input_dir = root / "input"
            output_dir = root / "output"
            (input_dir / "data").mkdir(parents=True)
            output_dir.mkdir()
            (input_dir / "data" / "gage_12345678.gpkg").touch()

            ctx = SimpleNamespace(
                simulation_tasks=("calibration", "validation"),
                task_type="calibration",
                dryrun=True,
                sandbox_dir=root,
                sandbox_config={"simulation": {"partitioning": {}}},
                model_registry={},
            )
            runner = Runner(ctx)

            with patch(
                "sandbox_workflow.runner.helper.prepare_basin_partitioning",
                return_value=(None, 1),
            ), patch.object(runner, "run_ngen_experiment") as run_experiment, patch(
                "sandbox_workflow.runner.os.chdir"
            ):
                runner.run_ngen_with_calibration(
                    ("12345678", input_dir, output_dir, None)
                )

            run_experiment.assert_called_once_with(
                "calibration",
                input_dir / "data" / "gage_12345678.gpkg",
                output_dir,
                None,
                "12345678",
                forcing_file=None,
            )


if __name__ == "__main__":
    unittest.main()
