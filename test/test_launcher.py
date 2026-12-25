import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

from sandbox_workflow.launcher import cli as launcher


class TestLauncherSelection(unittest.TestCase):
    def test_launcher_import_does_not_load_scientific_libraries(self):
        subprocess.run(
            [sys.executable, "-c",
             "import sys; from sandbox_workflow.launcher import cli; "
             "assert not {'pandas', 'xarray', 'geopandas'}.intersection(sys.modules)"],
            cwd=REPO_ROOT,
            check=True,
        )

    def test_load_yaml_preserves_safe_loader_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("gage: '02146507'\nenabled: true\niterations: 50\n")
            self.assertEqual(
                launcher.load_yaml(path), yaml.safe_load(path.read_text()),
            )
            path.write_text("!!python/object:builtins.object {}\n")
            with self.assertRaises(yaml.constructor.ConstructorError):
                launcher.load_yaml(path)

    def test_launcher_sample_does_not_duplicate_profile_modules(self):
        config_file = (
            REPO_ROOT / "configs" / "launcher" / "launcher_config.yaml"
        )
        config = yaml.safe_load(config_file.read_text())

        self.assertNotIn("modules", config["launcher"]["slurm"])

    def test_starter_launcher_config_runs_plain_calibration(self):
        config_file = REPO_ROOT / "configs" / "launcher" / "launcher_config.yaml"
        self.assertNotIn("regime_calibration", yaml.safe_load(config_file.read_text())["launcher"])

        context = launcher.load_context(config_file)

        self.assertEqual(
            {gage: [s.name for s in scenarios] for gage, scenarios in context.calibration_scenarios.items()},
            {"08070500": [None]},
        )

    def test_calibration_scenarios_run_once_the_year_table_exists(self):
        starter = REPO_ROOT / "configs" / "launcher" / "launcher_config.yaml"
        config = yaml.safe_load(starter.read_text())
        config["general"]["gages"]["ids"] = ["08070500", "01109403"]
        config["launcher"]["calibration_scenarios"] = {
            "period": {
                "start": "2013-10-01 00:00:00",
                "end": "2023-09-30 23:00:00",
                "spinup": "12 months",
                "year_type": "water_year",
            },
            "full_period": True,
            "source": {
                "file": "./year_classes.csv",
                "gage_column": "GID",
                "year_column": "Water_Year",
                "label_column": "Regime",
            },
            "labels": {
                "high_runoff": "High_Runoff_Response",
                "low_runoff": "Low_Runoff_Response",
            },
            "min_years": 2,
            "max_years": 5,
            "year_selection": "middle",
        }
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "launcher_scenarios.yaml"
            config_file.write_text(yaml.safe_dump(config, sort_keys=False))

            with self.assertRaises(FileNotFoundError) as missing:
                launcher.load_context(config_file)
            self.assertIn("one CSV for all gages", str(missing.exception))
            self.assertIn("GID, Water_Year, Regime", str(missing.exception))

            (Path(tmp) / "year_classes.csv").write_text(
                "GID,Water_Year,Regime\n"
                + "".join(
                    f"08070500,{year},{'High' if year % 2 else 'Low'}_Runoff_Response\n"
                    for year in range(2014, 2024)
                )
                + "01109403,2015,High_Runoff_Response\n"
            )
            context = launcher.load_context(config_file)
            (Path(tmp) / "inputs").mkdir()

            report = StringIO()
            with redirect_stdout(report), patch.object(launcher, "validate_launcher_resources"):
                launcher.print_check_report(context)

        self.assertEqual(
            [scenario.name for scenario in context.calibration_scenarios["08070500"]],
            ["full_period", "high_runoff", "low_runoff"],
        )
        high = context.calibration_scenarios["08070500"][1]
        # High runoff years 2015-2023 (odd); five around the middle of them.
        self.assertEqual(high.selected_years, (2015, 2017, 2019, 2021, 2023))
        self.assertEqual(
            [scenario.name for scenario in context.calibration_scenarios["01109403"]],
            ["full_period"],
        )
        self.assertEqual(context.scenario_execution_mode, "priority")
        self.assertEqual(context.scenario_order, ("full_period", "high_runoff", "low_runoff"))
        self.assertIn("Skipped calibration scenarios", report.getvalue())
        self.assertIn(
            "01109403 | high_runoff | 1 matching water year(s) in the period, fewer than min_years (2)",
            report.getvalue(),
        )
        self.assertIn("01109403 | low_runoff | 0 matching water year(s)", report.getvalue())

        summary = StringIO()
        with redirect_stdout(summary):
            launcher.print_skipped_scenarios(context)
        self.assertIn("2 calibration scenario(s) skipped: 01109403/high_runoff, 01109403/low_runoff", summary.getvalue())
        self.assertIn("sandbox-launcher check --config", summary.getvalue())

    def test_regime_calibration_block_names_its_replacement(self):
        starter = REPO_ROOT / "configs" / "launcher" / "launcher_config.yaml"
        config = yaml.safe_load(starter.read_text())
        config["launcher"]["regime_calibration"] = {"reference": {}}
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "launcher.yaml"
            config_file.write_text(yaml.safe_dump(config, sort_keys=False))
            with self.assertRaises(ValueError) as raised:
                launcher.load_context(config_file)

        message = str(raised.exception)
        self.assertIn("replaced by launcher.calibration_scenarios", message)
        self.assertIn("reference -> period", message)
        self.assertIn("full_period: true", message)

    @staticmethod
    def _write_launcher_metadata(
        metadata_index_dir: Path,
        gage_id: str,
        output_dir: Path,
    ) -> None:
        metadata_index_dir.mkdir(parents=True, exist_ok=True)
        manifest = (
            output_dir
            / "configs"
            / "calibration"
            / "configuration_manifest.yml"
        )
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text("schema_version: 1\n")
        (metadata_index_dir / f"run_{gage_id}.yml").write_text(
            yaml.safe_dump({"output_dir": str(output_dir)})
        )

    def test_formulation_selections_merge_for_repeated_gage_groups(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = tmp_path / "gages.csv"
            csv_path.write_text(
                "STAID,group_name\n"
                "01109403,snowy\n"
                "01109403,benchmark\n"
                "02299950,arid\n"
            )

            config = {
                "general": {
                    "gages": {
                        "option": "file",
                        "file": {
                            "path": str(csv_path),
                            "column": "STAID",
                            "group_column": "group_name",
                        },
                    }
                },
                "simulation": {"gages": "all"},
                "formulations": {
                    "pet_cfe_s": {
                        "models": "PET, CFE, T-route",
                        "selection": {"groups": ["snowy"]},
                    },
                    "pet_cfe_x": {
                        "models": "PET, CFE, T-route",
                        "selection": {"groups": ["benchmark"]},
                    },
                    "pet_topmodel": {
                        "models": "PET, TopModel, T-route",
                        "selection": {"groups": ["arid"]},
                    },
                },
            }

            map_config, summary = launcher.build_map_from_formulations(
                config,
                tmp_path,
            )

            self.assertEqual(
                map_config["mapping"]["01109403"],
                ["pet_cfe_s", "pet_cfe_x"],
            )
            self.assertEqual(
                map_config["mapping"]["02299950"],
                ["pet_topmodel"],
            )
            self.assertEqual(summary["pet_cfe_s"], 1)
            self.assertEqual(summary["pet_cfe_x"], 1)
            self.assertNotIn(
                "selection",
                map_config["formulations"]["pet_cfe_s"],
            )

    def test_launcher_rejects_id_column_alias(self):
        config = {
            "general": {
                "gages": {
                    "option": "file",
                    "file": {
                        "path": "gages.csv",
                        "id_column": "STAID",
                    },
                }
            }
        }

        with self.assertRaisesRegex(ValueError, "use general.gages.file.column"):
            launcher.load_launcher_gages(config, Path.cwd())

    def test_formulation_selection_combines_groups_and_ids(self):
        gage_groups = {
            "01109403": ["snowy"],
            "02299950": ["arid"],
            "03366500": ["humid"],
        }

        selected = launcher.resolve_formulation_gages(
            "pet_cfe",
            {
                "models": "PET, CFE, T-route",
                "selection": {
                    "groups": ["snowy"],
                    "ids": ["03366500"],
                },
            },
            gage_groups,
        )

        self.assertEqual(selected, ["01109403", "03366500"])

    def test_formulation_selection_is_required(self):
        with self.assertRaisesRegex(ValueError, "selection.*required"):
            launcher.resolve_formulation_gages(
                "pet_cfe",
                {"models": "PET, CFE, T-route"},
                {"01109403": []},
            )

    def test_formulation_selection_rejects_unknown_ids(self):
        with self.assertRaisesRegex(ValueError, "outside the selected"):
            launcher.resolve_formulation_gages(
                "pet_cfe",
                {
                    "models": "PET, CFE, T-route",
                    "selection": {"ids": ["99999999"]},
                },
                {"01109403": []},
            )

    def test_formulation_selection_rejects_unknown_groups(self):
        with self.assertRaisesRegex(ValueError, "unknown gage group"):
            launcher.resolve_formulation_gages(
                "pet_cfe",
                {
                    "models": "PET, CFE, T-route",
                    "selection": {"groups": ["snowy"]},
                },
                {"01109403": ["arid"]},
            )

    def test_simulation_gages_limits_formulation_assignments(self):
        config = {
            "general": {
                "gages": {
                    "option": "ids",
                    "ids": ["01109403", "02299950"],
                }
            },
            "simulation": {"gages": ["02299950"]},
            "formulations": {
                "pet_cfe": {
                    "models": "PET, CFE, T-route",
                    "selection": "all",
                }
            },
        }

        map_config, summary = launcher.build_map_from_formulations(
            config,
            Path("/tmp"),
        )

        self.assertEqual(map_config["mapping"], {"02299950": ["pet_cfe"]})
        self.assertEqual(summary, {"pet_cfe": 1})

    def test_selected_gages_must_all_receive_a_formulation(self):
        config = {
            "general": {
                "gages": {
                    "option": "ids",
                    "ids": ["01109403", "02299950"],
                }
            },
            "simulation": {"gages": "all"},
            "formulations": {
                "pet_cfe": {
                    "models": "PET, CFE, T-route",
                    "selection": {"ids": ["01109403"]},
                }
            },
        }

        with self.assertRaisesRegex(ValueError, "not assigned.*02299950"):
            launcher.build_map_from_formulations(
                config,
                Path("/tmp"),
            )

    def test_launcher_requires_config(self):
        with (
            patch.object(sys, "argv", ["sandbox-launcher", "submit"]),
            patch.object(sys, "stderr", new_callable=StringIO) as stderr,
            self.assertRaises(SystemExit) as error,
        ):
            launcher.parse_args()
        self.assertEqual(error.exception.code, 2)
        self.assertIn("required: --config", stderr.getvalue())

    def test_missing_launcher_config_never_loads_repository_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                launcher.load_context(Path(tmp) / "launcher_config.yaml")

    def test_dryrun_is_a_standalone_launcher_mode(self):
        with patch.object(
            sys,
            "argv",
            ["sandbox-launcher", "dryrun", "--backend", "local", "--config", "launcher.yaml"],
        ):
            args = launcher.parse_args()

        self.assertEqual(args.mode, "dryrun")
        self.assertEqual(args.backend, "local")
        self.assertFalse(hasattr(args, "dryrun"))

    def test_submit_is_a_standalone_launcher_mode(self):
        with patch.object(
            sys,
            "argv",
            ["sandbox-launcher", "submit", "--config", "launcher_pso.yaml"],
        ):
            args = launcher.parse_args()

        self.assertEqual(args.mode, "submit")
        self.assertEqual(args.config, "launcher_pso.yaml")

    def test_submit_accepts_reset(self):
        with patch.object(
            sys,
            "argv",
            [
                "sandbox-launcher",
                "submit",
                "--reset",
                "--config",
                "launcher_pso.yaml",
            ],
        ):
            args = launcher.parse_args()

        self.assertTrue(args.reset)

    def test_status_defaults_to_summary_view(self):
        with patch.object(
            sys,
            "argv",
            ["sandbox-launcher", "status", "--config", "launcher.yaml"],
        ):
            args = launcher.parse_args()

        self.assertEqual(args.status_view, "summary")

    def test_status_accepts_detailed_view(self):
        with patch.object(
            sys,
            "argv",
            [
                "sandbox-launcher",
                "status",
                "--detailed",
                "--config",
                "launcher.yaml",
            ],
        ):
            args = launcher.parse_args()

        self.assertEqual(args.status_view, "detailed")

    def test_status_accepts_explicit_summary(self):
        with patch.object(
            sys,
            "argv",
            [
                "sandbox-launcher",
                "status",
                "--summary",
                "--config",
                "launcher.yaml",
            ],
        ):
            args = launcher.parse_args()

        self.assertEqual(args.status_view, "summary")

    def test_status_accepts_all_state_filters(self):
        for view_name in launcher.STATUS_FILTERS:
            with self.subTest(view_name=view_name), patch.object(
                sys,
                "argv",
                [
                    "sandbox-launcher",
                    "status",
                    f"--{view_name.replace('_', '-')}",
                    "--config",
                    "launcher.yaml",
                ],
            ):
                args = launcher.parse_args()

            self.assertEqual(args.status_view, view_name)

    def test_launcher_stages_are_explicit(self):
        self.assertEqual(
            launcher.load_launcher_stages(
                {"simulation": {"tasks": ["calibration", "validation"]}}
            ),
            ("calibration", "validation"),
        )

    def test_launcher_rejects_missing_stages(self):
        with self.assertRaisesRegex(ValueError, "simulation.tasks must be one of"):
            launcher.load_launcher_stages({})

    def test_launcher_rejects_validation_before_calibration(self):
        with self.assertRaisesRegex(ValueError, "simulation.tasks must be one of"):
            launcher.load_launcher_stages(
                {"simulation": {"tasks": ["validation", "calibration"]}}
            )

    def test_dryrun_mode_previews_without_running(self):
        context = object()
        args = SimpleNamespace(
            mode="dryrun",
            container=False,
            backend="local",
            config="launcher_config.yaml",
        )
        with (
            patch.object(launcher, "parse_args", return_value=args),
            patch.object(launcher, "load_context", return_value=context),
            patch.object(launcher, "validate_context") as validate,
            patch.object(
                launcher,
                "validate_launcher_resources",
            ) as validate_resources,
            patch.object(launcher, "runner") as run,
        ):
            launcher.main()

        validate.assert_called_once_with(context)
        validate_resources.assert_called_once_with(context)
        run.assert_called_once_with(
            context,
            use_slurm=False,
            dryrun=True,
        )

    def test_launcher_requires_metadata_index(self):
        config = {
            "general": {
                "input_dir": "/tmp/inputs",
                "output_dir": "/tmp/outputs",
                "gages": {"option": "ids", "ids": []},
            },
            "forcings": {"gages": "all"},
            "formulation": {"models": "PET, CFE, T-route"},
            "simulation": {"gages": []},
        }

        with self.assertRaisesRegex(ValueError, "metadata.enabled"):
            launcher.validate_sandbox_config(config)

    def test_launcher_does_not_require_injected_placeholders(self):
        config = {
            "general": {
                "input_dir": "/tmp/inputs",
                "output_dir": "/tmp/outputs",
            },
            "forcings": {"gages": "all"},
            "simulation": {
                "outputs": {
                    "metadata": {
                        "enabled": True,
                        "index_dir": "metadata",
                    }
                },
            },
        }

        launcher.validate_sandbox_config(config)

    def test_launcher_loads_single_file_sandbox_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_file = root / "launcher_dds.yaml"
            environment_script = root / "sandbox_activate.sh"
            environment_script.write_text("#!/usr/bin/env bash\n")
            config_file.write_text(
                yaml.safe_dump(
                    {
                        "general": {
                            "input_dir": "inputs",
                            "output_dir": "outputs",
                            "resource_layout": "gage",
                            "gages": {"option": "ids", "ids": ["01109403"]},
                        },
                        "forcings": {"gages": "all"},
                        "calibration": {
                            "optimizer": {"algorithm": "dds", "iterations": 25},
                            "objective": {"function": "kge"},
                        },
                        "simulation": {
                            "tasks": ["calibration", "validation"],
                            "gages": "all",
                            "time": {
                                "calibration": {
                                    "start": "2015-10-01",
                                    "spinup": "12 months",
                                    "evaluation": "2 years",
                                }
                            },
                        },
                        "formulations": {
                            "pet_cfe": {
                                "models": "PET, CFE, T-route",
                                "selection": "all",
                            }
                        },
                        "launcher": {
                            "campaign_name": "launcher_dds",
                            "environment_script": "sandbox_activate.sh",
                        },
                    }
                )
            )

            context = launcher.load_context(config_file)

            self.assertEqual(
                context.sandbox_cfg["general"]["input_dir"],
                str((root / "inputs").resolve()),
            )
            self.assertEqual(
                context.sandbox_cfg["calibration"]["optimizer"]["iterations"],
                25,
            )
            self.assertEqual(context.campaign_name, "launcher_dds")
            self.assertEqual(
                context.environment_script,
                environment_script.resolve(),
            )
            self.assertEqual(context.stages, ("calibration", "validation"))
            self.assertTrue(
                context.sandbox_cfg["simulation"]["outputs"]["metadata"]["enabled"]
            )
            self.assertEqual(
                context.log_dir,
                (root / "outputs").resolve() / "logs",
            )

            config = yaml.safe_load(config_file.read_text())
            del config["launcher"]["environment_script"]
            config_file.write_text(yaml.safe_dump(config))
            with patch.dict(
                os.environ,
                {"SANDBOX_PROFILE": str(environment_script)},
                clear=False,
            ):
                inherited_context = launcher.load_context(config_file)

            self.assertEqual(
                inherited_context.environment_script,
                environment_script.resolve(),
            )

    def test_general_path_validation_reports_missing_input_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = SimpleNamespace(
                input_dir=root / "missing-inputs",
                output_dir=root / "outputs",
                launcher_config_file=root / "launcher.yaml",
            )

            with self.assertRaisesRegex(
                FileNotFoundError,
                "general.input_dir does not exist",
            ):
                launcher.validate_project_paths(context)

    def test_launcher_resource_preflight_resolves_gage_forcing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gage_id = "08070500"
            hydrofabric = root / "inputs" / gage_id / "hydrofabric"
            forcing = root / "inputs" / gage_id / "forcing" / "2000_to_2024"
            hydrofabric.mkdir(parents=True)
            forcing.mkdir(parents=True)
            (hydrofabric / f"gage_{gage_id}.gpkg").touch()
            forcing_file = forcing / f"gage_{gage_id}_corrected.nc"
            forcing_file.touch()
            context = SimpleNamespace(
                input_dir=root / "inputs",
                launcher_dir=root,
                map_cfg={"mapping": {gage_id: ["pet_cfe"]}},
                sandbox_cfg={
                    "general": {"resource_layout": "gage"},
                    "forcings": {
                        "format": ".nc",
                        "time": {
                            "start": "2000-10-01",
                            "end": "2023-09-30 23:00:00",
                        },
                        "use_corrected": True,
                        "rechunk": False,
                    },
                    "observations": {},
                },
            )

            launcher.validate_launcher_resources(context)
            self.assertEqual(
                launcher.resolve_launcher_forcing(context, gage_id),
                forcing_file,
            )

    def test_launcher_resource_preflight_reports_mismatched_gage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual_gage = "08070500"
            requested_gage = "08075400"
            hydrofabric = root / "inputs" / actual_gage / "hydrofabric"
            forcing = (
                root
                / "inputs"
                / actual_gage
                / "forcing"
                / "2000_to_2024"
            )
            hydrofabric.mkdir(parents=True)
            forcing.mkdir(parents=True)
            (hydrofabric / f"gage_{actual_gage}.gpkg").touch()
            (forcing / f"gage_{actual_gage}_corrected.nc").touch()
            context = SimpleNamespace(
                input_dir=root / "inputs",
                launcher_dir=root,
                map_cfg={"mapping": {requested_gage: ["pet_cfe"]}},
                sandbox_cfg={
                    "general": {"resource_layout": "gage"},
                    "forcings": {
                        "format": ".nc",
                        "time": {
                            "start": "2000-10-01",
                            "end": "2023-09-30 23:00:00",
                        },
                        "use_corrected": True,
                        "rechunk": False,
                    },
                    "observations": {},
                },
            )

            with self.assertRaisesRegex(
                FileNotFoundError,
                "08075400.*2000_to_2024",
            ):
                launcher.validate_launcher_resources(context)

    def test_general_path_validation_rejects_unwritable_output_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "inputs"
            input_dir.mkdir()
            context = SimpleNamespace(
                input_dir=input_dir,
                output_dir=root / "missing" / "outputs",
                launcher_config_file=root / "launcher.yaml",
            )

            with patch.object(launcher.os, "access", return_value=False):
                with self.assertRaisesRegex(
                    PermissionError,
                    "general.output_dir cannot be created",
                ):
                    launcher.validate_project_paths(context)

    def test_launcher_rejects_legacy_project_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "launcher_config.yaml"
            config_file.write_text("project: {}\n")

            with self.assertRaisesRegex(ValueError, "Unsupported legacy launcher field"):
                launcher.load_context(config_file)

    def test_launcher_rejects_unrecognized_template_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "launcher_config.yaml"
            config_file.write_text(
                "templates:\n  sandbox_config: sandbox_config.yaml\n"
            )

            with self.assertRaisesRegex(ValueError, "Unsupported legacy launcher field"):
                launcher.load_context(config_file)

    def test_launcher_rejects_top_level_gages_and_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_file = Path(tmp) / "launcher_config.yaml"
            config_file.write_text("gages: {}\nassignment: {}\n")

            with self.assertRaisesRegex(ValueError, "Unsupported legacy launcher field"):
                launcher.load_context(config_file)

    def test_generated_configs_use_only_sandbox_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = SimpleNamespace(
                sandbox_cfg={
                    "general": {
                        "input_dir": "/tmp/inputs",
                        "output_dir": "/tmp/outputs",
                    },
                    "calibration": {
                        "optimizer": {
                            "algorithm": "dds",
                            "iterations": 25,
                        },
                        "objective": {"function": "kge"},
                    },
                    "simulation": {
                        "time": {},
                    },
                },
                output_dir=root / "outputs",
            )

            with patch.object(launcher.subprocess, "run") as run:
                launcher.generate_config_files_for_gage(
                    ctx,
                    "pet_cfe",
                    {"models": "PET, CFE, T-ROUTE"},
                    "pet_cfe",
                    "01109403",
                    root / "configs",
                    root / "metadata",
                )

            paths = launcher.generated_config_paths(
                root / "configs",
                "01109403",
            )
            self.assertEqual(
                set(paths),
                {
                    "sandbox_main",
                    "sandbox_restart",
                    "pso_settings",
                    "sandbox_pso_warm_start",
                    "pso_warm_start_settings",
                    "sandbox_validation",
                },
            )
            generated = yaml.safe_load(paths["sandbox_main"].read_text())
            self.assertEqual(
                generated["general"]["output_dir"],
                str(root / "outputs"),
            )
            self.assertNotIn("scenario", generated["simulation"])
            self.assertFalse(paths["pso_settings"].exists())
            self.assertNotIn("settings_file", generated["calibration"]["optimizer"])
            restart = yaml.safe_load(paths["sandbox_restart"].read_text())
            self.assertEqual(
                restart["simulation"]["tasks"],
                ["restart"],
            )
            self.assertEqual(
                set(restart["formulations"]),
                {"pet_cfe"},
            )
            self.assertEqual(
                restart["simulation"]["restart_dir"],
                str(root / "outputs" / "pet_cfe" / "01109403"),
            )
            self.assertEqual(restart["simulation"]["label"], "")
            self.assertNotIn("-j", run.call_args.args[0])

    def test_pso_jobs_run_with_the_settings_their_resources_are_for(self):
        """The host's default PSO settings and the image's can differ, and the
        file can change while a job waits; the job uses the saved copy."""

        def write_default(sandbox_dir, pool):
            settings = sandbox_dir / "configs" / "optimizers" / "pso.yaml"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(
                yaml.safe_dump({"particles": 16, "pool": pool, "options": {"w": 0.9}})
            )
            return settings

        for settings_file in (None, "my_pso.yaml"):
            with self.subTest(settings_file=settings_file), \
                    tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                host, image = root / "host", root / "image"
                host_settings = write_default(host, 6)
                write_default(image, 4)
                optimizer = {"algorithm": "pso", "iterations": 25}
                if settings_file is not None:
                    optimizer["settings_file"] = settings_file
                    host_settings = host_settings.rename(root / settings_file)
                config_file = root / "launcher_pso.yaml"
                config_file.write_text(
                    yaml.safe_dump(
                        {
                            "general": {
                                "input_dir": "inputs",
                                "output_dir": "outputs",
                                "gages": {"option": "ids", "ids": ["01109403"]},
                            },
                            "forcings": {"gages": "all"},
                            "calibration": {
                                "optimizer": optimizer,
                                "objective": {"function": "kge"},
                            },
                            "simulation": {
                                "tasks": ["calibration", "validation"],
                                "gages": "all",
                                "time": {
                                    "calibration": {
                                        "start": "2015-10-01",
                                        "spinup": "12 months",
                                        "evaluation": "2 years",
                                    }
                                },
                            },
                            "formulations": {
                                "pet_cfe": {
                                    "models": "PET, CFE, T-route",
                                    "selection": "all",
                                }
                            },
                            "launcher": {"container": {"image": "sandbox.sif"}},
                        }
                    )
                )
                paths = launcher.generated_config_paths(root / "outputs", "01109403")

                def load_and_generate():
                    with patch.object(launcher, "REPO_ROOT", host):
                        context = launcher.load_context(config_file, use_container=True)
                    self.assertTrue(
                        launcher.generated_configs_need_refresh(
                            paths,
                            expected_optimizer_settings=context.optimizer_settings,
                        )
                    )
                    launcher.generate_config_files_for_gage(
                        context,
                        "pet_cfe",
                        {"models": "PET, CFE, T-ROUTE"},
                        "pet_cfe",
                        "01109403",
                        root / "outputs",
                        root / "metadata",
                        configure=False,
                    )
                    self.assertFalse(
                        launcher.generated_configs_need_refresh(
                            paths,
                            expected_optimizer_settings=context.optimizer_settings,
                        )
                    )
                    return context.calibration_workers

                def pools_in_the_image():
                    pools = set()
                    for name in ("sandbox_main", "sandbox_restart", "sandbox_validation"):
                        settings = launcher.load_calibration_settings(
                            yaml.safe_load(paths[name].read_text()), paths[name], image
                        )
                        pools.add(launcher.optimizer_worker_count(settings))
                    return pools

                self.assertEqual(load_and_generate(), 6)
                self.assertEqual(pools_in_the_image(), {6})

                # An edit applies to neither until the launcher reads it again.
                host_settings.write_text(
                    yaml.safe_dump({"particles": 16, "pool": 8, "options": {"w": 0.9}})
                )
                self.assertEqual(pools_in_the_image(), {6})
                self.assertEqual(load_and_generate(), 8)
                self.assertEqual(pools_in_the_image(), {8})

    def test_stale_generated_configs_are_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root, "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)
            for path, task_type in (
                (paths["sandbox_main"], "calibration"),
                (paths["sandbox_restart"], "restart"),
                (paths["sandbox_validation"], "validation"),
            ):
                path.write_text(
                    yaml.safe_dump(
                        {
                            "formulation": {"models": "PET, CFE"},
                            "simulation": {"task_type": task_type},
                        }
                    )
                )

            self.assertTrue(launcher.generated_configs_need_refresh(paths))

    def test_generated_configs_with_expanded_output_path_are_refreshed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root, "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)
            for path, task in (
                (paths["sandbox_main"], "calibration"),
                (paths["sandbox_restart"], "restart"),
                (paths["sandbox_validation"], "validation"),
            ):
                path.write_text(
                    yaml.safe_dump(
                        {
                            "general": {
                                "output_dir": str(root / "outputs" / "pet_cfe")
                            },
                            "formulations": {"pet_cfe": {}},
                            "simulation": {"tasks": [task]},
                        }
                    )
                )

            self.assertTrue(
                launcher.generated_configs_need_refresh(
                    paths,
                    expected_output_dir=root / "outputs",
                )
            )

    def test_generated_formulation_label_is_refreshed_when_not_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root, "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)
            for path, task in (
                (paths["sandbox_main"], "calibration"),
                (paths["sandbox_restart"], "restart"),
                (paths["sandbox_validation"], "validation"),
            ):
                path.write_text(
                    yaml.safe_dump(
                        {
                            "formulations": {"pet_cfe": {}},
                            "simulation": {
                                "tasks": [task],
                                "label": "pet_cfe",
                            },
                        }
                    )
                )

            self.assertTrue(
                launcher.generated_configs_need_refresh(
                    paths,
                    expected_label="",
                )
            )

    def test_refreshing_generated_configs_preserves_calibration_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = SimpleNamespace(
                sandbox_cfg={
                    "general": {"input_dir": "/tmp/inputs", "output_dir": "/tmp/outputs"},
                    "calibration": {
                        "optimizer": {"algorithm": "dds", "iterations": 25},
                        "objective": {"function": "kge"},
                    },
                    "simulation": {"time": {}},
                },
                output_dir=root / "outputs",
            )
            config_dir = root / "configs"
            paths = launcher.generated_config_paths(config_dir, "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)
            paths["sandbox_restart"].write_text("formulation: {}\n")
            worker = root / "outputs" / "pet_cfe" / "01109403_pet_cfe" / "old_worker"
            worker.mkdir(parents=True)
            checkpoint = worker / "state_parameter_df_state.parquet"
            checkpoint.touch()

            with patch.object(launcher.subprocess, "run") as run:
                launcher.generate_config_files_for_gage(
                    ctx,
                    "pet_cfe",
                    {"models": "PET, CFE, T-ROUTE"},
                    "pet_cfe",
                    "01109403",
                    config_dir,
                    root / "metadata",
                    configure=False,
                )

            self.assertFalse(run.called)
            self.assertTrue(checkpoint.is_file())
            self.assertFalse(launcher.generated_configs_need_refresh(paths))

    def test_scenario_configs_use_scenario_output_and_calibration_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = SimpleNamespace(
                sandbox_cfg={
                    "general": {
                        "input_dir": "/tmp/inputs",
                        "output_dir": "/tmp/outputs",
                        "gages": {"option": "ids", "ids": []},
                    },
                    "calibration": {
                        "optimizer": {"algorithm": "dds", "iterations": 25},
                        "objective": {"function": "kge"},
                    },
                    "formulation": {"models": ""},
                    "simulation": {
                        "tasks": ["calibration", "validation"],
                        "label": "old_label",
                        "gages": [],
                        "time": {"calibration": {}},
                    },
                },
                output_dir=root / "outputs",
                metadata_index_dir_name="metadata",
            )
            scenario = launcher.CalibrationScenario(
                name="dry",
                calibration={
                    "start": "2016-10-01 00:00:00",
                    "end": "2023-09-30 23:00:00",
                    "spinup": "12 months",
                    "evaluation": {
                        "years": [2018, 2020, 2021, 2022, 2023],
                        "year_type": "water_year",
                    },
                },
                selected_years=(2018, 2020, 2021, 2022, 2023),
            )
            config_dir, metadata_dir = launcher.experiment_dirs(
                ctx,
                "pet_cfe",
                scenario.name,
            )

            with patch.object(launcher.subprocess, "run"):
                launcher.generate_config_files_for_gage(
                    ctx,
                    "pet_cfe",
                    {"models": "PET, CFE, T-ROUTE"},
                    "pet_cfe",
                    "01109403",
                    config_dir,
                    metadata_dir,
                    scenario=scenario,
                )

            paths = launcher.generated_config_paths(config_dir, "01109403")
            generated = yaml.safe_load(paths["sandbox_main"].read_text())
            self.assertEqual(
                generated["general"]["output_dir"],
                str(root / "outputs"),
            )
            self.assertEqual(generated["simulation"]["scenario"], "dry")
            self.assertEqual(
                generated["simulation"]["time"]["calibration"],
                scenario.calibration,
            )
            self.assertEqual(generated["simulation"]["label"], "old_label")
            restart = yaml.safe_load(paths["sandbox_restart"].read_text())
            self.assertEqual(
                restart["simulation"]["restart_dir"],
                str(
                    root
                    / "outputs"
                    / "pet_cfe"
                    / "dry"
                    / "01109403_old_label"
                ),
            )

    def test_generated_configs_preserve_explicit_simulation_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = SimpleNamespace(
                sandbox_cfg={
                    "general": {"input_dir": "/tmp/inputs"},
                    "simulation": {"label": "dds", "time": {}},
                },
                output_dir=root / "outputs",
            )

            with patch.object(launcher.subprocess, "run"):
                launcher.generate_config_files_for_gage(
                    ctx,
                    "pet_cfe",
                    {"models": "PET, CFE, T-ROUTE"},
                    "pet_cfe",
                    "01109403",
                    root / "configs",
                    root / "metadata",
                )

            paths = launcher.generated_config_paths(root / "configs", "01109403")
            restart = yaml.safe_load(paths["sandbox_restart"].read_text())
            self.assertEqual(restart["simulation"]["label"], "dds")
            self.assertEqual(
                restart["simulation"]["restart_dir"],
                str(root / "outputs" / "pet_cfe" / "01109403_dds"),
            )

    def test_dds_restart_config_targets_exact_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root / "configs", "01109403")
            restart_config = paths["sandbox_restart"]
            restart_config.parent.mkdir(parents=True)
            restart_config.write_text(
                yaml.safe_dump(
                    {
                        "simulation": {
                            "tasks": ["restart"],
                            "restart_dir": str(root / "output"),
                        }
                    }
                )
            )
            checkpoint = (
                root
                / "output"
                / "worker"
                / "ngen_cal_parameter_df_state.parquet"
            )
            checkpoint.parent.mkdir(parents=True)
            checkpoint.touch()

            selected = launcher.prepare_dds_restart_config(paths, checkpoint)

            self.assertEqual(selected, restart_config)
            generated = yaml.safe_load(restart_config.read_text())
            self.assertEqual(
                generated["simulation"]["restart_dir"],
                str(checkpoint.resolve()),
            )

    def test_max_iterations_comes_from_sandbox_calibration_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root, "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)
            paths["sandbox_main"].write_text(
                yaml.safe_dump(
                    {
                        "calibration": {
                            "optimizer": {"iterations": 75},
                        }
                    }
                )
            )
            self.assertEqual(
                launcher.get_max_iter(root, "01109403"),
                75,
            )

    def test_slurm_command_requests_one_cpu_per_mpi_task(self):
        command = launcher.build_slurm_submit_command(
            Path("/tmp/submit_gage.slurm"),
            Path("/tmp/sandbox_config.yaml"),
            "pet_cfe_01109403",
            num_mpi_tasks=4,
            delay_seconds=10,
            stage="calibration",
        )

        self.assertIn("--ntasks-per-node=4", command)
        self.assertIn("--cpus-per-task=1", command)
        self.assertIn("--parsable", command)
        self.assertIn("--no-requeue", command)
        self.assertNotIn("--cpus-per-task=4", command)
        self.assertIn("SANDBOX_STAGE=calibration", command[-2])

    def test_slurm_command_applies_launcher_resource_overrides(self):
        command = launcher.build_slurm_submit_command(
            Path("/tmp/submit_gage.slurm"),
            Path("/tmp/sandbox_config.yaml"),
            "pet_cfe_wet_01109403",
            num_mpi_tasks=4,
            delay_seconds=10,
            stage="validation",
            slurm={
                "account": "project123",
                "partition": "shared",
                "time": "12:00:00",
                "memory": "8G",
                "mpi_tasks": "auto",
            },
        )

        self.assertIn("--account=project123", command)
        self.assertIn("--partition=shared", command)
        self.assertIn("--time=12:00:00", command)
        self.assertIn("--mem=8G", command)
        self.assertIn("--no-requeue", command)
        self.assertIn("SANDBOX_STAGE=validation", command[-2])

    def test_slurm_command_routes_worker_logs_to_output_directory(self):
        command = launcher.build_slurm_submit_command(
            Path("/tmp/submit_gage.slurm"),
            Path("/tmp/sandbox_config.yaml"),
            "pet_cfe_01109403",
            num_mpi_tasks=4,
            delay_seconds=0,
            stage="calibration",
            log_dir=Path("/project/outputs/logs"),
            work_dir=Path("/project/outputs"),
        )

        self.assertIn(
            "--output=/project/outputs/logs/%x_%j.out",
            command,
        )
        self.assertIn(
            "--error=/project/outputs/logs/%x_%j.err",
            command,
        )
        self.assertIn("--chdir=/project/outputs", command)

    def test_launcher_submit_command_uses_config_and_output_paths(self):
        context = SimpleNamespace(
            campaign_name="launcher_pso",
            launcher_config_file=Path("/project/launcher_pso.yaml"),
            output_dir=Path("/project/outputs/pso"),
            log_dir=Path("/project/outputs/pso/logs"),
            slurm={"account": "project123", "partition": "shared"},
        )

        command = launcher.build_launcher_submit_command(context)

        self.assertIn("--job-name=launcher_pso_launcher", command)
        self.assertIn("--parsable", command)
        self.assertNotIn("--no-requeue", command)
        self.assertIn(
            "--output=/project/outputs/pso/logs/%x_%j.out",
            command,
        )
        self.assertIn("--chdir=/project/outputs/pso", command)
        self.assertIn("--account=project123", command)
        self.assertIn("--partition=shared", command)
        self.assertIn("--time=1-00:00:00", command)
        self.assertFalse(any(value.startswith("--mem=") for value in command))
        self.assertIn(
            "--export=ALL,LAUNCHER_CONFIG=/project/launcher_pso.yaml",
            command,
        )
        self.assertEqual(
            Path(command[-1]),
            launcher.LAUNCHER_PACKAGE_DIR / "submit_launcher.sh",
        )

    def test_launcher_submit_command_exports_environment_script(self):
        context = SimpleNamespace(
            campaign_name="launcher_pso",
            launcher_config_file=Path("/project/launcher_pso.yaml"),
            environment_script=Path("/project/sandbox_activate.sh"),
            output_dir=Path("/project/outputs/pso"),
            log_dir=Path("/project/outputs/pso/logs"),
            slurm={},
        )

        command = launcher.build_launcher_submit_command(context)

        self.assertIn(
            "--export=ALL,LAUNCHER_CONFIG=/project/launcher_pso.yaml,"
            "SANDBOX_PROFILE=/project/sandbox_activate.sh",
            command,
        )

    def test_launcher_followup_waits_for_worker_jobs(self):
        context = SimpleNamespace(
            campaign_name="launcher_pso",
            launcher_config_file=Path("/project/launcher_pso.yaml"),
            output_dir=Path("/project/outputs/pso"),
            log_dir=Path("/project/outputs/pso/logs"),
            slurm={"account": "project123", "partition": "shared"},
        )

        command = launcher.build_launcher_submit_command(
            context,
            ("123", "456"),
        )

        self.assertIn(
            "--dependency=afterany:123?afterany:456",
            command,
        )

    def test_launcher_coordinator_resources_can_be_configured(self):
        context = SimpleNamespace(
            campaign_name="launcher_pso",
            launcher_config_file=Path("/project/launcher_pso.yaml"),
            output_dir=Path("/project/outputs/pso"),
            log_dir=Path("/project/outputs/pso/logs"),
            slurm={
                "coordinator": {"time": "01:00:00", "memory": "4G"},
            },
        )

        command = launcher.build_launcher_submit_command(context)

        self.assertIn("--time=01:00:00", command)
        self.assertIn("--mem=4G", command)

    def test_launcher_coordinator_uses_package_directory(self):
        self.assertTrue(
            (launcher.LAUNCHER_PACKAGE_DIR / "submit_launcher.sh").is_file()
        )
        coordinator = (
            launcher.LAUNCHER_PACKAGE_DIR / "submit_launcher.sh"
        ).read_text()
        self.assertNotIn("scontrol requeue", coordinator)
        self.assertNotIn("LAUNCHER_WALLCLOCK", coordinator)
        self.assertNotIn("#SBATCH --mem", coordinator)
        self.assertIn("--coordinator", coordinator)

    def test_coordinator_renewal_must_exceed_poll_interval(self):
        with self.assertRaisesRegex(
            ValueError,
            "renew_before_seconds must be greater",
        ):
            launcher.validate_slurm_config(
                {
                    "modules": [],
                    "environment": {},
                    "max_active_jobs": 10,
                    "max_total_mpi_tasks": 10,
                    "max_total_allocated_cpus": 10,
                    "startup_delay_seconds": 0,
                    "coordinator": {
                        "poll_interval_seconds": 300,
                        "renew_before_seconds": 300,
                    },
                    "calibration": {"time": "01:00:00", "memory": "8G"},
                    "validation": {"time": "01:00:00", "memory": "8G"},
                }
            )

    def test_persistent_coordinator_stops_when_campaign_is_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = SimpleNamespace(
                campaign_name="launcher_dds",
                output_dir=Path(tmp),
                slurm={"coordinator": {"poll_interval_seconds": 60}},
            )
            with (
                patch.dict(os.environ, {"SLURM_JOB_ID": "123"}, clear=True),
                patch.object(
                    launcher,
                    "runner",
                    return_value=launcher.LauncherCycleResult(False),
                ) as runner,
            ):
                launcher.run_persistent_coordinator(context)

            runner.assert_called_once_with(
                context,
                use_slurm=True,
                schedule_followup=False,
                quiet=True,
            )
            state = yaml.safe_load(
                launcher.coordinator_state_path(context).read_text()
            )
            self.assertEqual(state["state"], "COMPLETED")
            self.assertEqual(state["cycle"], 1)

    def test_persistent_coordinator_polls_until_work_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = SimpleNamespace(
                campaign_name="launcher_dds",
                output_dir=Path(tmp),
                slurm={"coordinator": {"poll_interval_seconds": 60}},
            )
            with (
                patch.dict(os.environ, {"SLURM_JOB_ID": "123"}, clear=True),
                patch.object(
                    launcher,
                    "runner",
                    side_effect=(
                        launcher.LauncherCycleResult(True),
                        launcher.LauncherCycleResult(False),
                    ),
                ) as runner,
                patch.object(launcher.time, "sleep") as sleep,
            ):
                launcher.run_persistent_coordinator(context)

            self.assertEqual(runner.call_count, 2)
            sleep.assert_called_once_with(60)

    def test_persistent_coordinator_renews_before_wallclock(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = SimpleNamespace(
                campaign_name="launcher_dds",
                output_dir=Path(tmp),
                slurm={
                    "coordinator": {
                        "poll_interval_seconds": 60,
                        "renew_before_seconds": 600,
                    }
                },
            )
            end_time = str(int(launcher.time.time()) + 120)
            with (
                patch.dict(
                    os.environ,
                    {
                        "SLURM_JOB_ID": "123",
                        "SLURM_JOB_END_TIME": end_time,
                    },
                    clear=True,
                ),
                patch.object(
                    launcher,
                    "runner",
                    return_value=launcher.LauncherCycleResult(True),
                ),
                patch.object(
                    launcher,
                    "submit_launcher",
                    return_value="456",
                ) as submit,
            ):
                launcher.run_persistent_coordinator(context)

            submit.assert_called_once_with(context, ("123",))
            state = yaml.safe_load(
                launcher.coordinator_state_path(context).read_text()
            )
            self.assertEqual(state["state"], "RENEWING")
            self.assertEqual(state["successor_job_id"], "456")

    def test_worker_script_contains_configured_modules_and_environment(self):
        script = launcher.render_slurm_worker_script(
            {
                "modules": ["openmpi/4.1.6", "netcdf-fortran/4.6.1"],
                "environment": {
                    "OMP_NUM_THREADS": "1",
                    "MODEL_MODE": "test value",
                },
            }
        )

        self.assertIn("module load openmpi/4.1.6", script)
        self.assertIn("module load netcdf-fortran/4.6.1", script)
        self.assertIn("export OMP_NUM_THREADS=1", script)
        self.assertIn("export MODEL_MODE='test value'", script)
        self.assertIn('"$SANDBOX_COMMAND" --run -i "$SANDBOX_FILE"', script)

    def test_worker_script_sources_environment_profile(self):
        profile = Path("/project/sandbox profile.sh")

        script = launcher.render_slurm_worker_script({}, profile)

        self.assertIn("SANDBOX_PROFILE='/project/sandbox profile.sh'", script)
        self.assertIn('source "$SANDBOX_PROFILE"', script)

    def test_local_command_sources_environment_profile(self):
        context = SimpleNamespace(
            environment_script=Path("/project/sandbox_activate.sh")
        )

        command = launcher.command_with_launcher_environment(
            context,
            ["sandbox", "--run", "-i", "/project/config.yaml"],
        )

        self.assertEqual(command[:4], [
            "bash",
            "-c",
            'source "$1" || exit $?; shift; exec "$@"',
            "sandbox-profile",
        ])
        self.assertEqual(command[4], "/project/sandbox_activate.sh")
        self.assertEqual(command[5:], [
            "sandbox",
            "--run",
            "-i",
            "/project/config.yaml",
        ])

    def test_environment_profile_and_slurm_modules_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "sandbox_activate.sh"
            profile.write_text("#!/usr/bin/env bash\n")
            context = SimpleNamespace(
                environment_script=profile,
                local={"max_workers": 1, "startup_delay_seconds": 0},
                slurm={"modules": ["openmpi/4.1.6"]},
            )

            with self.assertRaisesRegex(ValueError, "mutually exclusive"):
                launcher.validate_context(context)

    def test_slurm_rejects_reserved_environment_variable(self):
        with self.assertRaisesRegex(ValueError, "cannot override"):
            launcher.validate_slurm_config(
                {
                    "modules": [],
                    "environment": {"SANDBOX_FILE": "/tmp/config.yaml"},
                    "startup_delay_seconds": 0,
                    "calibration": {"time": "01:00:00", "memory": "8G"},
                    "validation": {"time": "01:00:00", "memory": "8G"},
                }
            )

    def test_submit_mode_creates_output_logs_and_submits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = SimpleNamespace(
                campaign_name="launcher_dds",
                launcher_config_file=root / "launcher_dds.yaml",
                output_dir=root / "outputs" / "dds",
                log_dir=root / "outputs" / "dds" / "logs",
                slurm={
                    "max_active_jobs": 2,
                    "max_total_mpi_tasks": 8,
                    "max_total_allocated_cpus": 16,
                },
            )
            completed = SimpleNamespace(stdout="123\n")

            with patch.object(
                launcher.subprocess,
                "run",
                return_value=completed,
            ) as run:
                job_id = launcher.submit_launcher(context)

            self.assertTrue(context.log_dir.is_dir())
            worker_script = launcher.worker_script_path(context)
            self.assertTrue(worker_script.is_file())
            self.assertTrue(worker_script.stat().st_mode & 0o100)
            run.assert_called_once()
            self.assertTrue(run.call_args.kwargs["check"])
            self.assertEqual(job_id, "123")

    def test_submit_mode_requires_slurm_settings(self):
        context = SimpleNamespace(slurm={})

        with self.assertRaisesRegex(ValueError, "requires a slurm block"):
            launcher.submit_launcher(context)

    def test_reset_archives_history_and_preserves_outputs_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = SimpleNamespace(
                campaign_name="regime_dds",
                output_dir=root / "outputs",
                log_dir=root / "outputs" / "logs",
            )
            history = launcher.submission_history_path(context)
            state = launcher.coordinator_state_path(context)
            history.parent.mkdir(parents=True)
            history.write_text(
                '{"job_id": "101", "job_name": "pet_cfe_ref_01109403"}\n'
            )
            state.write_text("state: FAILED\n")
            context.log_dir.mkdir(parents=True)
            log_file = context.log_dir / "pet_cfe_ref_01109403_101.err"
            log_file.write_text("old failure\n")
            result_file = context.output_dir / "pet_cfe" / "result.txt"
            result_file.parent.mkdir(parents=True)
            result_file.write_text("completed result\n")

            with (
                patch.object(
                    launcher,
                    "expected_slurm_job_names",
                    return_value={"pet_cfe_ref_01109403"},
                ),
                patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
            ):
                archive = launcher.reset_launcher_history(context)

            self.assertIsNotNone(archive)
            self.assertEqual(history.read_text(), "")
            self.assertFalse(state.exists())
            self.assertTrue((archive / history.name).is_file())
            self.assertTrue((archive / state.name).is_file())
            self.assertEqual(log_file.read_text(), "old failure\n")
            self.assertEqual(result_file.read_text(), "completed result\n")

    def test_reset_refuses_when_campaign_job_is_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = SimpleNamespace(
                campaign_name="regime_dds",
                output_dir=Path(tmp) / "outputs",
            )
            with (
                patch.object(
                    launcher,
                    "expected_slurm_job_names",
                    return_value={"pet_cfe_ref_01109403"},
                ),
                patch.object(
                    launcher,
                    "get_active_slurm_jobs",
                    return_value=[
                        launcher.ActiveSlurmJob(
                            "101",
                            "pet_cfe_ref_01109403",
                            1,
                            "RUNNING",
                        )
                    ],
                ),
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "campaign jobs are active.*101",
                ):
                    launcher.reset_launcher_history(context)

    def test_empty_history_after_reset_does_not_restore_old_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = SimpleNamespace(
                campaign_name="regime_dds",
                output_dir=root / "outputs",
                log_dir=root / "outputs" / "logs",
            )
            history = launcher.submission_history_path(context)
            history.parent.mkdir(parents=True)
            history.touch()
            context.log_dir.mkdir(parents=True)
            (context.log_dir / "pet_cfe_ref_01109403_101.err").touch()

            jobs = launcher.submitted_worker_jobs(
                context,
                {"pet_cfe_ref_01109403"},
            )

            self.assertEqual(jobs, {})

    def test_current_slurm_log_recovers_dds_restart_timing_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            job = launcher.ActiveSlurmJob(
                "456",
                "pet_cfe_ref_01109403",
                4,
                "RUNNING",
            )
            (log_dir / "pet_cfe_ref_01109403_456.out").write_text(
                "Starting calib\nStarting Iteration: 3\n"
            )

            baseline = launcher.slurm_log_timing_baseline(
                log_dir,
                job,
                "dds",
            )

        self.assertEqual(baseline, 3)

    def test_slurm_uses_stage_specific_resources(self):
        slurm = {
            "account": "project123",
            "calibration": {"time": "04:00:00", "memory": "8G"},
            "validation": {"time": "12:00:00", "memory": "64G"},
        }

        self.assertEqual(
            launcher.slurm_settings_for_stage(slurm, "calibration"),
            {
                "account": "project123",
                "time": "04:00:00",
                "memory": "8G",
            },
        )
        self.assertEqual(
            launcher.slurm_settings_for_stage(slurm, "validation"),
            {
                "account": "project123",
                "time": "12:00:00",
                "memory": "64G",
            },
        )

    def test_pso_pool_sets_concurrent_calibration_workers(self):
        settings = SimpleNamespace(
            algorithm="pso",
            optimizer_settings={"particles": 16, "pool": 4},
            optimizer_settings_file=Path("/tmp/pso.yaml"),
        )

        self.assertEqual(launcher.optimizer_worker_count(settings), 4)

    def test_pso_pool_is_limited_by_particle_count(self):
        settings = SimpleNamespace(
            algorithm="pso",
            optimizer_settings={"particles": 3, "pool": 8},
            optimizer_settings_file=Path("/tmp/pso.yaml"),
        )

        self.assertEqual(launcher.optimizer_worker_count(settings), 3)

    def test_pso_scales_calibration_memory_and_mpi_tasks(self):
        context = SimpleNamespace(calibration_workers=4)
        slurm = {
            "calibration": {"time": "04:00:00", "memory": "8G"},
            "validation": {"time": "12:00:00", "memory": "64G"},
        }

        settings = launcher.slurm_settings_for_stage(
            slurm,
            "calibration",
            workers=launcher.stage_worker_count(context, "calibration"),
        )

        self.assertEqual(settings["memory"], "32G")
        self.assertEqual(launcher.stage_mpi_tasks(context, 2, "calibration"), 8)
        self.assertEqual(launcher.stage_mpi_tasks(context, 2, "validation"), 2)

    def test_calibration_memory_per_cpu_uses_basin_tasks_and_pool(self):
        slurm = {
            "calibration": {"time": "04:00:00", "mem_per_cpu": "2G"},
            "validation": {"time": "12:00:00", "memory": "64G"},
        }

        settings = launcher.slurm_settings_for_stage(
            slurm, "calibration", workers=6, model_mpi_tasks=8
        )

        self.assertEqual(settings["memory"], "96G")
        self.assertNotIn("mem_per_cpu", settings)
        self.assertEqual(
            launcher.slurm_settings_for_stage(
                slurm, "calibration", model_mpi_tasks=16
            )["memory"],
            "32G",
        )

    def test_validation_memory_per_cpu_uses_basin_tasks_without_pool(self):
        slurm = {
            "calibration": {"time": "04:00:00", "memory": "8G"},
            "validation": {"time": "12:00:00", "mem_per_cpu": "2G"},
        }

        launcher.validate_slurm_config({"startup_delay_seconds": 5, **slurm})
        settings = launcher.slurm_settings_for_stage(
            slurm, "validation", model_mpi_tasks=8
        )

        self.assertEqual(settings["memory"], "16G")
        self.assertNotIn("mem_per_cpu", settings)

    def test_validation_memory_per_cpu_rejects_fixed_memory(self):
        with self.assertRaisesRegex(
            ValueError, "slurm.validation must specify exactly one"
        ):
            launcher.validate_slurm_config(
                {
                    "startup_delay_seconds": 5,
                    "calibration": {"time": "04:00:00", "memory": "8G"},
                    "validation": {
                        "time": "12:00:00", "memory": "64G", "mem_per_cpu": "2G"
                    },
                }
            )

    def test_calibration_memory_per_cpu_rejects_fixed_memory(self):
        with self.assertRaisesRegex(ValueError, "exactly one"):
            launcher.validate_slurm_config(
                {
                    "startup_delay_seconds": 5,
                    "calibration": {
                        "time": "04:00:00", "memory": "8G", "mem_per_cpu": "2G"
                    },
                    "validation": {"time": "12:00:00", "memory": "64G"},
                }
            )

    def test_calibration_memory_per_cpu_rejects_ambiguous_units(self):
        with self.assertRaisesRegex(ValueError, "optional K, M, G, or T"):
            launcher.validate_slurm_config(
                {
                    "startup_delay_seconds": 5,
                    "calibration": {"time": "04:00:00", "mem_per_cpu": "2GB"},
                    "validation": {"time": "12:00:00", "memory": "64G"},
                }
            )

    def test_pso_memory_scaling_rejects_ambiguous_units(self):
        with self.assertRaisesRegex(ValueError, "optional K, M, G, or T"):
            launcher.scale_slurm_memory("8GB", 4)

    def test_slurm_requires_resources_for_both_stages(self):
        with self.assertRaisesRegex(ValueError, "slurm.validation"):
            launcher.validate_slurm_config(
                {
                    "max_active_jobs": 2,
                    "max_total_mpi_tasks": 8,
                    "max_total_allocated_cpus": 16,
                    "startup_delay_seconds": 5,
                    "calibration": {
                        "time": "04:00:00",
                        "memory": "8G",
                    },
                }
            )

    def test_slurm_execution_requires_active_job_limit(self):
        with self.assertRaisesRegex(ValueError, "max_active_jobs"):
            launcher.slurm_limits({})

    def test_slurm_execution_requires_mpi_task_limit(self):
        with self.assertRaisesRegex(ValueError, "max_total_mpi_tasks"):
            launcher.slurm_limits({"max_active_jobs": 4})

    def test_slurm_execution_requires_allocated_cpu_limit(self):
        with self.assertRaisesRegex(ValueError, "max_total_allocated_cpus"):
            launcher.slurm_limits(
                {
                    "max_active_jobs": 4,
                    "max_total_mpi_tasks": 16,
                }
            )

    def test_local_status_without_squeue_does_not_require_a_username(self):
        config = REPO_ROOT / "examples/tutorial/3_launcher/launcher_config.yaml"
        context = launcher.load_context(config, status_only=True)
        with (
            patch.object(launcher.shutil, "which", return_value=None),
            patch.object(launcher.getpass, "getuser") as getuser,
        ):
            statuses, error = launcher.collect_campaign_status(context)
        getuser.assert_not_called()
        self.assertIn("squeue", error)
        self.assertEqual(len(statuses), 5)

    def test_active_slurm_jobs_use_requested_mpi_tasks(self):
        with (
            patch.object(launcher.shutil, "which", return_value="/usr/bin/squeue"),
            patch.object(
                launcher.subprocess,
                "check_output",
                return_value=(
                    "101 pet_cfe_01109403 4 5 2026-08-25T01:00:00 RUNNING\n"
                    "102 pet_cfe_08070500 12 18 N/A PENDING\n"
                ),
            ) as check_output,
        ):
            jobs = launcher.get_active_slurm_jobs()

        command = check_output.call_args.args[0]
        self.assertIn("NumTasks", command[-1])
        self.assertIn("NumCPUs", command[-1])
        self.assertNotIn("%C", command[-1])

        self.assertEqual(
            jobs,
            [
                launcher.ActiveSlurmJob(
                    "101",
                    "pet_cfe_01109403",
                    4,
                    "RUNNING",
                    5,
                    launcher.datetime.fromisoformat(
                        "2026-08-25T01:00:00"
                    ).timestamp(),
                ),
                launcher.ActiveSlurmJob(
                    "102", "pet_cfe_08070500", 12, "PENDING", 18
                ),
            ],
        )

    def test_slurm_history_reports_latest_terminal_state_per_experiment(self):
        submitted = {
            "101": "pet_cfe_01109403",
            "102": "pet_cfe_01109403",
            "103": "pet_cfe_08070500",
        }
        with patch.object(
            launcher.subprocess,
            "check_output",
            return_value=(
                "101|TIMEOUT|0:0\n"
                "102|OUT_OF_MEMORY|0:125\n"
                "103|CANCELLED by 1234|0:15\n"
            ),
        ):
            history = launcher.get_slurm_job_history(submitted)

        self.assertEqual(
            history["pet_cfe_01109403"].state,
            "OUT_OF_MEMORY",
        )
        self.assertEqual(
            history["pet_cfe_08070500"].state,
            "CANCELLED",
        )

    def test_slurm_failure_count_resets_after_success(self):
        submitted = {
            "101": "pet_cfe_01109403",
            "102": "pet_cfe_01109403",
            "103": "pet_cfe_01109403",
            "104": "pet_cfe_01109403",
            "201": "pet_cfe_08070500",
            "202": "pet_cfe_08070500",
        }
        with patch.object(
            launcher.subprocess,
            "check_output",
            return_value=(
                "104|NODE_FAIL\n"
                "102|FAILED\n"
                "101|FAILED\n"
                "103|COMPLETED\n"
                "201|TIMEOUT\n"
                "202|OUT_OF_MEMORY\n"
            ),
        ):
            failures = launcher.get_slurm_failure_counts(submitted)

        self.assertEqual(failures["pet_cfe_01109403"], 1)
        self.assertEqual(failures["pet_cfe_08070500"], 1)

    def test_terminal_campaign_states_are_distinct(self):
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=4,
        )
        states = {
            state: launcher.terminal_campaign_state(
                progress,
                launcher.SlurmJobHistory("101", "job", state, "0:1"),
            )
            for state in (
                "TIMEOUT",
                "OUT_OF_MEMORY",
                "FAILED",
                "CANCELLED",
            )
        }

        self.assertEqual(
            states,
            {
                "TIMEOUT": "TIMEOUT",
                "OUT_OF_MEMORY": "OUT_OF_MEMORY",
                "FAILED": "FAILED",
                "CANCELLED": "CANCELLED",
            },
        )
        self.assertEqual(
            launcher.terminal_campaign_state(progress, None),
            "WILL_BE_REQUEUED",
        )
        self.assertEqual(
            launcher.terminal_campaign_state(
                progress,
                launcher.SlurmJobHistory(
                    "102",
                    "job",
                    "OUT_OF_ME",
                    "0:125",
                ),
            ),
            "OUT_OF_MEMORY",
        )
        self.assertEqual(
            launcher.terminal_campaign_state(
                launcher.ExperimentProgress(configured=True),
                None,
            ),
            "NOT_SUBMITTED",
        )

    def test_status_summary_prints_lifecycle_and_failure_categories(self):
        statuses = [
            launcher.CampaignStatus(
                gage_id="01109403",
                formulation="pet_cfe",
                scenario="default",
                state="OUT_OF_MEMORY",
                current_iteration=3,
                max_iterations=40,
                objective_value=0.5,
                validation="-",
                average_iteration_seconds=None,
                estimated_remaining_seconds=None,
            )
        ]
        output = StringIO()
        with (
            patch.object(
                launcher,
                "collect_campaign_status",
                return_value=(statuses, None),
            ) as collect,
            redirect_stdout(output),
        ):
            launcher.check_status(SimpleNamespace(), detailed=False)

        self.assertFalse(collect.call_args.kwargs["include_timing"])
        report = output.getvalue()
        labels = [
            "TOTAL",
            "COMPLETED",
            "RUNNING",
            "QUEUED",
            "WILL_BE_REQUEUED",
            "NOT_SUBMITTED",
            "TIMEOUT",
            "OUT_OF_MEMORY",
            "FAILED",
            "CANCELLED",
        ]
        positions = [report.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("OUT_OF_MEMORY      | 1", report)

    def test_status_summary_reports_missing_coordinator(self):
        statuses = [
            launcher.CampaignStatus(
                gage_id="01109403",
                formulation="pet_cfe",
                scenario="default",
                state="WILL_BE_REQUEUED",
                current_iteration=40,
                max_iterations=40,
                objective_value=0.5,
                validation="-",
                average_iteration_seconds=None,
                estimated_remaining_seconds=None,
            )
        ]
        context = SimpleNamespace(
            campaign_name="regime",
            slurm={"max_active_jobs": 10},
        )
        output = StringIO()
        with (
            patch.object(
                launcher,
                "collect_campaign_status",
                return_value=(statuses, None),
            ),
            patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
            redirect_stdout(output),
        ):
            launcher.check_status(context)

        self.assertIn(
            "Coordinator status  : MISSING while campaign work remains",
            output.getvalue(),
        )

    def test_status_summary_reports_active_coordinator(self):
        context = SimpleNamespace(
            campaign_name="regime",
            slurm={"max_active_jobs": 10},
        )
        output = StringIO()
        with (
            patch.object(
                launcher,
                "collect_campaign_status",
                return_value=([], None),
            ),
            patch.object(
                launcher,
                "get_active_slurm_jobs",
                return_value=[
                    launcher.ActiveSlurmJob(
                        "123", "regime_launcher", 1, "PENDING"
                    )
                ],
            ),
            redirect_stdout(output),
        ):
            launcher.check_status(context)

        self.assertIn("Coordinator status  : 123 PENDING", output.getvalue())

    def test_cancelled_status_prints_job_and_gage_ids(self):
        statuses = [
            launcher.CampaignStatus(
                gage_id="02143500",
                formulation="nom_cfe_s",
                scenario="dry",
                state="CANCELLED",
                current_iteration=4,
                max_iterations=40,
                objective_value=0.5,
                validation="-",
                average_iteration_seconds=None,
                estimated_remaining_seconds=None,
                slurm_job_id="20139787",
            )
        ]
        output = StringIO()
        with (
            patch.object(
                launcher,
                "collect_campaign_status",
                return_value=(statuses, None),
            ),
            redirect_stdout(output),
        ):
            launcher.check_status(
                SimpleNamespace(),
                state_filter="CANCELLED",
            )

        report = output.getvalue()
        self.assertIn("20139787", report)
        self.assertIn("02143500", report)
        self.assertIn("nom_cfe_s", report)
        self.assertNotIn("Campaign Status Summary", report)

    def test_parse_sbatch_job_id_supports_parsable_cluster_output(self):
        self.assertEqual(
            launcher.parse_sbatch_job_id("12345;anvil\n"),
            "12345",
        )

    def test_campaign_status_distinguishes_running_and_queued(self):
        gages = ("01109403", "08070500")
        context = SimpleNamespace(
            campaign_name="test_campaign",
            output_dir=Path("/tmp/outputs"),
            metadata_index_dir_name="metadata",
            stages=("calibration",),
            slurm={"max_active_jobs": 2},
            map_cfg={
                "mapping": {gage_id: ["pet_cfe"] for gage_id in gages},
                "formulations": {"pet_cfe": {"models": "PET,CFE"}},
                "groups": {},
            },
            calibration_scenarios={
                gage_id: (
                    launcher.CalibrationScenario(
                        name=None,
                        calibration={},
                    ),
                )
                for gage_id in gages
            },
        )

        with (
            patch.object(
                launcher,
                "get_active_slurm_jobs",
                return_value=[
                    launcher.ActiveSlurmJob(
                        "101", "pet_cfe_01109403", 4, "RUNNING"
                    ),
                    launcher.ActiveSlurmJob(
                        "102", "pet_cfe_08070500", 4, "PENDING"
                    ),
                ],
            ),
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=launcher.ExperimentProgress(configured=True),
            ),
            patch.object(launcher, "get_max_iter", return_value=40),
            patch.object(
                launcher, "read_metadata_index_file",
                return_value={"output_dir": "/tmp/outputs/worker"},
            ),
            patch.object(
                launcher, "estimate_attempt_timing", return_value=(60, 2400),
            ) as estimate,
        ):
            statuses, scheduler_error = launcher.collect_campaign_status(
                context
            )
            self.assertEqual(estimate.call_count, len(gages))
            estimate.reset_mock()
            summary_statuses, summary_error = launcher.collect_campaign_status(
                context, include_timing=False,
            )
            estimate.assert_not_called()

        self.assertIsNone(scheduler_error)
        self.assertIsNone(summary_error)
        self.assertEqual(
            [status.state for status in summary_statuses],
            [status.state for status in statuses],
        )
        self.assertTrue(all(
            status.average_iteration_seconds is None
            and status.estimated_remaining_seconds is None
            for status in summary_statuses
        ))
        self.assertEqual(
            [status.state for status in statuses],
            ["RUNNING", "QUEUED"],
        )
        self.assertEqual(
            [status.validation for status in statuses],
            ["-", "-"],
        )

    def test_campaign_status_marks_completed_validation_as_done(self):
        gage_id = "01109403"
        context = SimpleNamespace(
            output_dir=Path("/tmp/outputs"),
            metadata_index_dir_name="metadata",
            stages=("calibration", "validation"),
            slurm={},
            map_cfg={
                "mapping": {gage_id: ["pet_cfe"]},
                "formulations": {"pet_cfe": {"models": "PET,CFE"}},
                "groups": {},
            },
            calibration_scenarios={
                gage_id: (
                    launcher.CalibrationScenario(
                        name=None,
                        calibration={},
                    ),
                )
            },
        )

        with (
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=launcher.ExperimentProgress(
                    configured=True,
                    current_iteration=40,
                    completed_iterations=40,
                ),
            ),
            patch.object(launcher, "get_max_iter", return_value=40),
            patch.object(launcher, "check_validation_exists", return_value=True),
        ):
            statuses, _ = launcher.collect_campaign_status(context)

        self.assertEqual(statuses[0].validation, "DONE")

    def test_calibration_timing_estimates_remaining_iterations(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            worker = output_dir / "202608250100_ngen_test_worker"
            worker.mkdir()
            objective_log = worker / "objective_log.txt"
            objective_log.write_text("0, 0.8\n1, 0.6\n2, 0.5\n")
            start = launcher.datetime.strptime(
                "202608250100",
                "%Y%m%d%H%M",
            ).timestamp()
            os.utime(objective_log, (start + 180, start + 180))

            average, remaining = launcher.estimate_calibration_timing(
                output_dir,
                launcher.ExperimentProgress(
                    configured=True,
                    current_iteration=2,
                    completed_iterations=2,
                    algorithm="dds",
                ),
                max_iterations=5,
            )

        self.assertEqual(average, 60.0)
        self.assertEqual(remaining, 180.0)
        self.assertEqual(launcher.format_duration(remaining), "3m 0s")
        self.assertEqual(launcher.format_estimated_minutes(208), "3 min")
        self.assertEqual(launcher.format_estimated_minutes(223), "4 min")
        self.assertEqual(launcher.format_estimated_minutes(3568), "59 min")

    def test_calibration_timing_uses_only_current_slurm_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            worker = output_dir / "202608250100_ngen_test_worker"
            worker.mkdir()
            objective_log = worker / "objective_log.txt"
            objective_log.write_text(
                "0, 0.8\n1, 0.6\n2, 0.5\n3, 0.4\n"
            )
            attempt_start = launcher.datetime.strptime(
                "202608270100",
                "%Y%m%d%H%M",
            ).timestamp()
            os.utime(
                objective_log,
                (attempt_start + 120, attempt_start + 120),
            )

            average, remaining = launcher.estimate_calibration_timing(
                output_dir,
                launcher.ExperimentProgress(
                    configured=True,
                    current_iteration=3,
                    completed_iterations=3,
                    algorithm="dds",
                ),
                max_iterations=5,
                attempt_start_time=attempt_start,
                baseline_samples=3,
            )

        self.assertEqual(average, 120.0)
        self.assertEqual(remaining, 240.0)

    def test_timing_falls_back_to_new_worker_without_submission_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            start = launcher.datetime(2026, 10, 20, 16, 0).timestamp()
            for name, elapsed in (
                ("202610181600_ngen_old_worker", 100000),
                ("202610201600_ngen_new_worker", 600),
            ):
                worker = output_dir / name
                worker.mkdir()
                log = worker / "objective_log.txt"
                log.write_text("0, 1.2\n1, 1.1\n")
                os.utime(log, (start + elapsed, start + elapsed))
            progress = launcher.ExperimentProgress(
                configured=True, current_iteration=1, algorithm="dds"
            )
            self.assertEqual(
                launcher.estimate_calibration_timing(
                    output_dir, progress, 300, worker_created_after=start
                ),
                (300, 89700),
            )
            self.assertEqual(
                launcher.estimate_calibration_timing(
                    output_dir, progress, 300, worker_created_after=start + 3600
                ),
                (None, None),
            )

    def test_status_times_reused_worker_without_history_or_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            worker = root / "202610181600_ngen_old_worker"
            worker.mkdir()
            log = worker / "objective_log.txt"
            log.write_text("7, 1.2\n")
            start = launcher.datetime(2026, 10, 20, 16).timestamp()
            job = launcher.ActiveSlurmJob("123", "dds", 1, "RUNNING", 1, start)

            def estimate(iteration, timestamp, active_job=job):
                os.utime(log, (timestamp, timestamp))
                return launcher.estimate_attempt_timing(
                    root,
                    launcher.ExperimentProgress(
                        configured=True, current_iteration=iteration,
                        algorithm="dds", checkpoint_file=worker / "state.parquet",
                    ),
                    300, active_job, None, root / "logs",
                )

            self.assertEqual(estimate(7, start - 86400), (None, None))
            self.assertEqual(estimate(8, start + 300), (None, None))
            self.assertEqual(estimate(10, start + 900), (300, 87000))
            # Polling unchanged progress retains the measured duration.
            self.assertEqual(estimate(10, start + 900), (300, 87000))
            next_job = launcher.ActiveSlurmJob(
                "124", "dds", 1, "RUNNING", 1, start + 10000
            )
            self.assertEqual(estimate(11, start + 10300, next_job), (None, None))
            self.assertEqual(estimate(12, start + 10900, next_job), (600, 172800))

    def test_restart_walltime_uses_observed_iteration_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            worker = output_dir / "202608250100_ngen_test_worker"
            worker.mkdir()
            objective_log = worker / "objective_log.txt"
            objective_log.write_text("0, 0.8\n1, 0.6\n2, 0.5\n")
            start = launcher.datetime.strptime(
                "202608250100",
                "%Y%m%d%H%M",
            ).timestamp()
            os.utime(objective_log, (start + 360, start + 360))

            settings = launcher.slurm_settings_for_restart(
                {
                    "calibration": {"time": "24:00:00", "memory": "8G"},
                },
                output_dir,
                launcher.ExperimentProgress(
                    configured=True,
                    current_iteration=3,
                    completed_iterations=3,
                    algorithm="dds",
                ),
                max_iterations=5,
            )

        self.assertEqual(settings["time"], "00:16:00")
        self.assertEqual(settings["memory"], "8G")

    def test_restart_uses_basin_memory_per_cpu(self):
        settings = launcher.slurm_settings_for_restart(
            {"calibration": {"time": "24:00:00", "mem_per_cpu": "2G"}},
            None,
            launcher.ExperimentProgress(configured=True, algorithm="dds"),
            max_iterations=5,
            model_mpi_tasks=8,
        )

        self.assertEqual(settings["memory"], "16G")

    def test_restart_walltime_never_exceeds_calibration_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            worker = output_dir / "202608250100_ngen_test_worker"
            worker.mkdir()
            objective_log = worker / "objective_log.txt"
            objective_log.write_text("0, 0.8\n")
            start = launcher.datetime.strptime(
                "202608250100",
                "%Y%m%d%H%M",
            ).timestamp()
            os.utime(objective_log, (start + 3600, start + 3600))

            settings = launcher.slurm_settings_for_restart(
                {
                    "calibration": {"time": "00:30:00", "memory": "8G"},
                },
                output_dir,
                launcher.ExperimentProgress(
                    configured=True,
                    current_iteration=1,
                    completed_iterations=1,
                    algorithm="dds",
                ),
                max_iterations=5,
            )

        self.assertEqual(settings["time"], "00:30:00")

    def test_detailed_status_sort_order(self):
        statuses = [
            SimpleNamespace(
                state=state,
                gage_id="01109403",
                formulation="nom_cfe_s",
                scenario="ref",
            )
            for state in (
                "NOT_SUBMITTED",
                "FAILED",
                "COMPLETED",
                "RUNNING",
            )
        ]

        ordered = sorted(statuses, key=launcher.detailed_status_sort_key)

        self.assertEqual(
            [status.state for status in ordered],
            ["RUNNING", "COMPLETED", "FAILED", "NOT_SUBMITTED"],
        )

    def test_running_statuses_are_sorted_by_estimated_remaining_time(self):
        statuses = [
            SimpleNamespace(
                state="RUNNING",
                gage_id=gage_id,
                formulation="nom_cfe_s",
                scenario="ref",
                estimated_remaining_seconds=remaining,
            )
            for gage_id, remaining in (
                ("slow", 600),
                ("unknown", None),
                ("fast", 120),
            )
        ]

        ordered = sorted(statuses, key=launcher.detailed_status_sort_key)

        self.assertEqual(
            [status.gage_id for status in ordered],
            ["fast", "slow", "unknown"],
        )

    def test_failed_status_does_not_print_estimated_remaining_time(self):
        status = launcher.CampaignStatus(
            gage_id="02096846",
            formulation="nom_cfe_s",
            scenario="dry",
            state="FAILED",
            current_iteration=180,
            max_iterations=300,
            objective_value=0.538,
            validation="-",
            average_iteration_seconds=60,
            estimated_remaining_seconds=9480,
        )
        output = StringIO()
        with (
            patch.object(
                launcher,
                "collect_campaign_status",
                return_value=([status], None),
            ),
            redirect_stdout(output),
        ):
            launcher.check_status(SimpleNamespace(), detailed=True)

        detail_line = next(
            line for line in output.getvalue().splitlines()
            if line.startswith("02096846")
        )
        self.assertIn("1 min", detail_line)
        self.assertNotIn("158 min", detail_line)

    def test_slurm_runner_schedules_followup_after_active_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gage_id = "01109403"
            context = SimpleNamespace(
                campaign_name="regime",
                output_dir=root / "outputs",
                log_dir=root / "outputs" / "logs",
                metadata_index_dir_name="metadata",
                stages=("calibration", "validation"),
                slurm={
                    "max_active_jobs": 4,
                    "max_total_mpi_tasks": 16,
                    "max_total_allocated_cpus": 32,
                    "startup_delay_seconds": 0,
                },
                map_cfg={
                    "mapping": {gage_id: ["pet_cfe"]},
                    "formulations": {"pet_cfe": {"models": "PET,CFE"}},
                    "groups": {},
                },
                calibration_scenarios={
                    gage_id: (
                        launcher.CalibrationScenario(
                            name=None,
                            calibration={},
                        ),
                    )
                },
            )

            with (
                patch.object(launcher, "write_slurm_worker_script"),
                patch.object(
                    launcher,
                    "get_active_slurm_jobs",
                    return_value=[
                        launcher.ActiveSlurmJob(
                            "123",
                            "pet_cfe_01109403",
                            4,
                            "RUNNING",
                        )
                    ],
                ),
                patch.object(
                    launcher,
                    "is_experiment_complete",
                    return_value=False,
                ),
                patch.object(launcher, "submit_launcher") as submit,
            ):
                launcher.runner(context, use_slurm=True)

            submit.assert_called_once_with(context, ("123",))

    def test_slurm_runner_counts_other_user_jobs_against_cpu_cap(self):
        gage_id = "01109403"
        context = SimpleNamespace(
            campaign_name="regime",
            output_dir=Path("/tmp/outputs"),
            log_dir=Path("/tmp/outputs/logs"),
            metadata_index_dir_name="metadata",
            sandbox_cfg={"simulation": {}},
            stages=("calibration",),
            slurm={
                "max_active_jobs": 4,
                "max_total_mpi_tasks": 16,
                "max_total_allocated_cpus": 32,
                "startup_delay_seconds": 0,
            },
            map_cfg={
                "mapping": {gage_id: ["pet_cfe"]},
                "formulations": {"pet_cfe": {"models": "PET,CFE"}},
                "groups": {},
            },
            calibration_scenarios={
                gage_id: (
                    launcher.CalibrationScenario(name=None, calibration={}),
                )
            },
        )
        outside_job = launcher.ActiveSlurmJob(
            "123", "other_work", 16, "RUNNING", 32
        )

        with (
            patch.object(launcher, "write_slurm_worker_script"),
            patch.object(
                launcher, "get_active_slurm_jobs", return_value=[outside_job]
            ),
            patch.object(launcher, "submitted_worker_jobs", return_value={}),
            patch.object(launcher, "is_experiment_complete", return_value=False),
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=launcher.ExperimentProgress(configured=True),
            ),
            patch.object(
                launcher, "generated_configs_need_refresh", return_value=False
            ),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher, "run_experiment") as run,
        ):
            result = launcher.runner(
                context, use_slurm=True, schedule_followup=False, quiet=True
            )

        self.assertTrue(result.incomplete)
        run.assert_not_called()

    def test_slurm_runner_stops_after_failed_attempt_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gage_id = "02479980"
            job_name = "nom_cfe_s_wet_02479980"
            context = SimpleNamespace(
                campaign_name="regime",
                output_dir=root / "outputs",
                log_dir=root / "outputs" / "logs",
                metadata_index_dir_name="metadata",
                stages=("calibration", "validation"),
                slurm={
                    "max_active_jobs": 4,
                    "max_total_mpi_tasks": 16,
                    "max_total_allocated_cpus": 32,
                    "max_failed_attempts": 2,
                    "startup_delay_seconds": 0,
                },
                map_cfg={
                    "mapping": {gage_id: ["nom_cfe_s"]},
                    "formulations": {
                        "nom_cfe_s": {"models": "NOM,CFE,T-route"}
                    },
                    "groups": {},
                },
                calibration_scenarios={
                    gage_id: (
                        launcher.CalibrationScenario(
                            name="wet",
                            calibration={},
                        ),
                    )
                },
            )

            with (
                patch.object(launcher, "write_slurm_worker_script"),
                patch.object(
                    launcher,
                    "get_active_slurm_jobs",
                    return_value=[],
                ),
                patch.object(
                    launcher,
                    "submitted_worker_jobs",
                    return_value={"101": job_name, "102": job_name},
                ),
                patch.object(
                    launcher,
                    "get_slurm_failure_counts",
                    return_value={job_name: 2},
                ),
                patch.object(
                    launcher,
                    "is_experiment_complete",
                    return_value=False,
                ),
                patch.object(launcher, "run_experiment") as run,
                patch.object(launcher, "submit_launcher") as submit,
                patch("builtins.print") as output,
            ):
                launcher.runner(context, use_slurm=True)

            run.assert_not_called()
            submit.assert_not_called()
            messages = "\n".join(
                " ".join(str(value) for value in call.args)
                for call in output.call_args_list
            )
            self.assertIn("Automatic retry limit reached", messages)
            self.assertIn("Launcher follow-up stopped", messages)

    def test_priority_scheduler_uses_spare_capacity_for_wet_job(self):
        gages = ("01109403", "02299950")
        scenarios = tuple(
            launcher.CalibrationScenario(name=name, calibration={})
            for name in ("ref", "wet", "dry")
        )
        context = SimpleNamespace(
            campaign_name="regime",
            output_dir=Path("/tmp/outputs"),
            log_dir=Path("/tmp/outputs/logs"),
            sandbox_cfg={"simulation": {}},
            metadata_index_dir_name="metadata",
            stages=("calibration",),
            local={"max_workers": 2, "startup_delay_seconds": 0},
            slurm={
                "max_active_jobs": 2,
                "max_total_mpi_tasks": 150,
                "max_total_allocated_cpus": 200,
                "startup_delay_seconds": 0,
            },
            map_cfg={
                "mapping": {gage_id: ["nom_cfe_s"] for gage_id in gages},
                "formulations": {
                    "nom_cfe_s": {"models": "NOM,CFE,T-route"}
                },
                "groups": {},
            },
            calibration_scenarios={gage_id: scenarios for gage_id in gages},
            scenario_execution_mode="priority",
            scenario_order=("ref", "wet", "dry"),
        )

        def num_cpus(metadata_dir, gage_id):
            if gage_id == "01109403" and "wet" in str(metadata_dir):
                return 20
            return 120

        with (
            patch.object(launcher, "write_slurm_worker_script"),
            patch.object(
                launcher,
                "get_active_slurm_jobs",
                return_value=[
                    launcher.ActiveSlurmJob(
                        "100",
                        "nom_cfe_s_ref_01109403",
                        40,
                        "RUNNING",
                    )
                ],
            ),
            patch.object(
                launcher,
                "is_experiment_complete",
                return_value=False,
            ),
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=launcher.ExperimentProgress(configured=True),
            ),
            patch.object(
                launcher,
                "generated_configs_need_refresh",
                return_value=False,
            ),
            patch.object(launcher, "get_num_cpus", side_effect=num_cpus),
            patch.object(
                launcher,
                "run_experiment",
                return_value=launcher.ExperimentRun(
                    Path("/tmp/wet.yaml"),
                    "200",
                ),
            ) as run,
            patch.object(launcher, "submit_launcher") as submit,
        ):
            launcher.runner(context, use_slurm=True)

        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[3], "nom_cfe_s_wet_01109403")
        submit.assert_called_once_with(context, ("100", "200"))

    def test_slurm_job_limit_defers_submission(self):
        reason = launcher.slurm_limit_reason(
            active_jobs=4,
            active_mpi_tasks=20,
            active_allocated_cpus=30,
            requested_mpi_tasks=2,
            requested_allocated_cpus=5,
            max_active_jobs=4,
            max_total_mpi_tasks=32,
            max_total_allocated_cpus=64,
        )

        self.assertIn("active-job limit", reason)

    def test_slurm_mpi_task_limit_defers_submission(self):
        reason = launcher.slurm_limit_reason(
            active_jobs=2,
            active_mpi_tasks=30,
            active_allocated_cpus=30,
            requested_mpi_tasks=4,
            requested_allocated_cpus=5,
            max_active_jobs=4,
            max_total_mpi_tasks=32,
            max_total_allocated_cpus=64,
        )

        self.assertIn("MPI-task limit", reason)

    def test_single_run_cannot_exceed_slurm_mpi_task_limit(self):
        with self.assertRaisesRegex(ValueError, "requires 40 MPI tasks"):
            launcher.slurm_limit_reason(
                active_jobs=0,
                active_mpi_tasks=0,
                active_allocated_cpus=0,
                requested_mpi_tasks=40,
                requested_allocated_cpus=40,
                max_active_jobs=4,
                max_total_mpi_tasks=32,
                max_total_allocated_cpus=64,
            )

    def test_slurm_allocated_cpu_limit_defers_submission(self):
        reason = launcher.slurm_limit_reason(
            active_jobs=2,
            active_mpi_tasks=8,
            active_allocated_cpus=60,
            requested_mpi_tasks=1,
            requested_allocated_cpus=5,
            max_active_jobs=10,
            max_total_mpi_tasks=64,
            max_total_allocated_cpus=64,
        )

        self.assertIn("allocated-CPU limit", reason)

    def test_slurm_startup_delay_uses_global_run_sequence(self):
        self.assertEqual(
            [
                launcher.startup_delay_seconds(index, 5)
                for index in range(4)
            ],
            [0, 5, 10, 15],
        )

    def test_local_startup_delay_cycles_across_worker_slots(self):
        self.assertEqual(
            [
                launcher.startup_delay_seconds(index, 5, cycle_size=2)
                for index in range(6)
            ],
            [0, 5, 0, 5, 0, 5],
        )

    @staticmethod
    def scenario_block(**changes):
        block = {
            "period": {
                "start": "2013-10-01 00:00:00",
                "end": "2023-09-30 23:00:00",
                "spinup": "12 months",
                "year_type": "water_year",
            },
            "full_period": True,
            "source": {
                "file": "year_classes.csv",
                "gage_column": "GID",
                "year_column": "Water_Year",
                "label_column": "Regime",
            },
            "labels": {
                "high_runoff": "High_Runoff_Response",
                "low_runoff": ["Low_Runoff_Response", "Very_Low_Runoff"],
            },
            "max_years": 3,
        }
        block.update(changes)
        return block

    @staticmethod
    def year_table(rows):
        """GID,Water_Year,Regime rows: {gage: {year: label}}."""
        return "GID,Water_Year,Regime\n" + "".join(
            f"{gage},{year},{label}\n"
            for gage, years in rows.items()
            for year, label in years.items()
        )

    def resolve_scenarios(self, block, table, gages=("01109403",)):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "year_classes.csv").write_text(table)
            return launcher.resolve_calibration_scenarios(
                {"calibration_scenarios": block},
                {"mapping": {gage: ["nom_cfe_s"] for gage in gages}},
                {},
                Path(tmp),
            )

    def test_scenarios_select_years_from_one_table_for_all_gages(self):
        labels = ["High_Runoff_Response", "Low_Runoff_Response", "Very_Low_Runoff", "Unclassified"]
        table = self.year_table(
            {
                "01109403": {year: labels[year % 4] for year in range(2014, 2024)},
                "02299950": {year: "High_Runoff_Response" for year in range(2014, 2024)},
            }
        )

        by_gage, skipped, names = self.resolve_scenarios(
            self.scenario_block(), table, gages=("01109403", "02299950")
        )

        self.assertEqual(names, ("full_period", "high_runoff", "low_runoff"))
        # 02299950 has only high-runoff years.
        self.assertEqual(
            skipped,
            (
                launcher.SkippedScenario(
                    "02299950",
                    "low_runoff",
                    "0 matching water year(s) in the period, fewer than min_years (1)",
                ),
            ),
        )
        scenarios = {scenario.name: scenario for scenario in by_gage["01109403"]}
        self.assertEqual(list(scenarios), ["full_period", "high_runoff", "low_runoff"])
        self.assertEqual(
            scenarios["full_period"].calibration,
            {"start": "2013-10-01 00:00:00", "end": "2023-09-30 23:00:00", "spinup": "12 months"},
        )
        # 2014 is spinup; high runoff is year % 4 == 0, low is 1 or 2 (two labels)
        self.assertEqual(scenarios["high_runoff"].selected_years, (2016, 2020))
        self.assertEqual(scenarios["low_runoff"].selected_years, (2017, 2018, 2021))
        self.assertEqual(
            scenarios["low_runoff"].calibration,
            {
                "start": "2015-10-01 00:00:00",
                "end": "2021-09-30 23:00:00",
                "spinup": "12 months",
                "evaluation": {"years": [2017, 2018, 2021], "year_type": "water_year"},
            },
        )
        other = {scenario.name: scenario for scenario in by_gage["02299950"]}
        self.assertEqual(other["high_runoff"].selected_years, (2015, 2016, 2017))
        self.assertNotIn("low_runoff", other)

    def test_year_selection_takes_the_first_last_or_middle_matching_years(self):
        years = [2001, 2004, 2005, 2009, 2012, 2015, 2018]
        self.assertEqual(launcher.select_years(years, 5, "first"), [2001, 2004, 2005, 2009, 2012])
        self.assertEqual(launcher.select_years(years, 5, "last"), [2005, 2009, 2012, 2015, 2018])
        self.assertEqual(launcher.select_years(years, 5, "middle"), [2004, 2005, 2009, 2012, 2015])
        # One year too many: middle leans earlier.
        self.assertEqual(launcher.select_years(years[:6], 5, "middle"), years[:5])
        self.assertEqual(launcher.select_years(years, None, "middle"), years)
        self.assertEqual(launcher.select_years(years[:2], 5, "last"), years[:2])

    def test_a_gage_skips_scenarios_it_has_too_few_years_for(self):
        table = self.year_table(
            {
                "01109403": {2015: "High_Runoff_Response", 2016: "High_Runoff_Response"},
                "2299950": {2015: "High_Runoff_Response"},
            }
        )
        by_gage, skipped, _ = self.resolve_scenarios(
            self.scenario_block(min_years=2, labels={"high_runoff": "High_Runoff_Response"}),
            table,
            gages=("01109403", "02299950", "03010655"),
        )

        self.assertEqual(
            {gage: [scenario.name for scenario in scenarios] for gage, scenarios in by_gage.items()},
            {
                "01109403": ["full_period", "high_runoff"],
                "02299950": ["full_period"],
                "03010655": ["full_period"],
            },
        )
        reasons = {item.gage_id: item.reason for item in skipped}
        self.assertEqual(set(reasons), {"02299950", "03010655"})
        self.assertIn("keep the leading zeros in GID", reasons["02299950"])
        self.assertIn("it has 2299950", reasons["02299950"])
        self.assertEqual(reasons["03010655"], "gage 03010655 is not in year_classes.csv")

        _, skipped, _ = self.resolve_scenarios(
            self.scenario_block(min_years=3, labels={"high_runoff": "High_Runoff_Response"}),
            table,
        )
        self.assertEqual(
            skipped[0].reason,
            "2 matching water year(s) in the period, fewer than min_years (3)",
        )

    def test_unlisted_labels_are_ignored_but_a_label_no_gage_has_stops(self):
        table = self.year_table({"01109403": {2015: "Wet", 2016: "Unclassified_Missing_Signature"}})
        by_gage, _, _ = self.resolve_scenarios(
            self.scenario_block(labels={"wet": "wet"}, full_period=False), table
        )
        self.assertEqual(by_gage["01109403"][0].selected_years, (2015,))

        with self.assertRaisesRegex(
            ValueError, r"no gage .* has the label\(s\) Dry\. Labels in Regime: Unclassified_Missing_Signature, Wet"
        ):
            self.resolve_scenarios(self.scenario_block(labels={"wet": "Wet", "dry": "Dry"}), table)

    def test_scenario_settings_are_checked(self):
        cases = {
            "reserved for the whole period": self.scenario_block(labels={"full_period": "Wet"}),
            "instead of <gage_id>": self.scenario_block(
                source={**self.scenario_block()["source"], "file": "<gage_id>.csv"}
            ),
            "min_years cannot be larger": self.scenario_block(min_years=4),
            "year_selection must be one of": self.scenario_block(year_selection="earliest"),
            "needs labels, full_period: true, or both": self.scenario_block(labels={}, full_period=False),
            "unsupported field": self.scenario_block(exclude_labels=["Wet"]),
            "full_period must be true or false": self.scenario_block(full_period="yes"),
            "source.gage_column is required": self.scenario_block(
                source={"file": "x.csv", "year_column": "Water_Year", "label_column": "Regime"}
            ),
            "listed twice": self.scenario_block(labels={"wet": "Wet", "WET": "Wet"}),
        }
        for message, block in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex((ValueError, TypeError), message):
                launcher.parse_calibration_scenarios(block, Path("/tmp"))

    def test_scenario_execution_defaults_to_the_configured_order(self):
        settings = {"calibration_scenarios": self.scenario_block()}
        names = ("full_period", "high_runoff", "low_runoff")
        self.assertEqual(launcher.resolve_scenario_execution(settings, names), ("priority", names))

        settings["calibration_scenarios"]["execution"] = {"order": ["full_period", "high_runoff"]}
        with self.assertRaisesRegex(ValueError, "missing: low_runoff"):
            launcher.resolve_scenario_execution(settings, names)
        self.assertEqual(launcher.resolve_scenario_execution({}, ("default",)), ("parallel", ("default",)))

    def test_scenario_priority_runs_each_scenario_for_every_gage_in_turn(self):
        gages = ("01109403", "02299950")
        scenarios = tuple(
            launcher.CalibrationScenario(name=name, calibration={})
            for name in ("full_period", "high_runoff", "low_runoff")
        )
        context = SimpleNamespace(
            map_cfg={
                "mapping": {gage_id: ["nom_cfe_s"] for gage_id in gages},
                "formulations": {"nom_cfe_s": {"models": "NOM,CFE,T-route"}},
                "groups": {},
            },
            calibration_scenarios={gage_id: scenarios for gage_id in gages},
            scenario_execution_mode="priority",
            scenario_order=("full_period", "high_runoff", "low_runoff"),
        )

        units = launcher.launcher_run_units(context)

        self.assertEqual(
            [unit.scenario.display_name for unit in units],
            ["full_period", "full_period", "high_runoff", "high_runoff", "low_runoff", "low_runoff"],
        )

    def test_unconfigured_experiment_has_no_iteration(self):
        with tempfile.TemporaryDirectory() as tmp:
            progress = launcher.get_experiment_progress(
                Path(tmp) / "metadata",
                "01109403",
            )

            self.assertFalse(progress.configured)
            self.assertFalse(progress.started)
            self.assertIsNone(progress.current_iteration)

    def test_configured_experiment_is_distinct_from_started_iteration_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            output_dir.mkdir()
            self._write_launcher_metadata(
                metadata_dir,
                "01109403",
                output_dir,
            )

            configured = launcher.get_experiment_progress(
                metadata_dir,
                "01109403",
                status=True,
            )
            self.assertTrue(configured.configured)
            self.assertFalse(configured.started)

            worker_dir = output_dir / "202607180225_ngen_test_worker"
            worker_dir.mkdir()
            (worker_dir / "best_params.txt").write_text("0\n0\n0.75\n")
            checkpoint = (
                worker_dir
                / "ngen_cal_nex-1_parameter_df_state.parquet"
            )
            checkpoint.write_bytes(b"PAR1PAR1")

            started = launcher.get_experiment_progress(
                metadata_dir,
                "01109403",
                status=True,
            )
            self.assertTrue(started.configured)
            self.assertTrue(started.started)
            self.assertEqual(started.current_iteration, 0)
            self.assertEqual(started.completed_iterations, 0)
            self.assertEqual(started.objective_value, 0.75)
            self.assertEqual(started.checkpoint_file, checkpoint)

    def test_unreadable_best_params_blocks_the_experiment(self):
        for content, expected in (
            ("", "is empty"),
            ("12\n", "has 1 line(s); expected at least 3"),
            ("iteration\n12\nobjective\n", "does not hold an iteration and an objective value"),
        ):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                metadata_dir = root / "metadata"
                output_dir = root / "output"
                self._write_launcher_metadata(metadata_dir, "01109403", output_dir)
                worker_dir = output_dir / "202607180225_ngen_test_worker"
                worker_dir.mkdir()
                (worker_dir / "best_params.txt").write_text(content)
                (worker_dir / "ngen_cal_nex-1_parameter_df_state.parquet").write_bytes(b"PAR1PAR1")

                progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)

                self.assertTrue(progress.configured)
                self.assertFalse(progress.started)
                self.assertIn(expected, progress.progress_error)
                self.assertFalse(launcher.calibration_is_complete(progress, 0))
                for stages in (("calibration",), ("validation",)):
                    problem = launcher.experiment_blocking_problem(progress, 40, stages)
                    self.assertIn("a progress file cannot be read", problem)
                    self.assertIn(expected, problem)
                    self.assertIn(f"move {worker_dir} aside", problem)

    def test_unreadable_pso_progress_blocks_the_experiment(self):
        for content, expected in (
            ("{not json", "is not valid JSON"),
            ("[]", "has no valid completed_generations"),
            ('{"completed_generations": -1}', "has no valid completed_generations"),
        ):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                metadata_dir = root / "metadata"
                output_dir = root / "output"
                output_dir.mkdir()
                sandbox_config = root / "sandbox_config.yaml"
                sandbox_config.write_text(
                    yaml.safe_dump({"calibration": {"optimizer": {"algorithm": "pso"}}})
                )
                metadata_dir.mkdir()
                (metadata_dir / "run_01109403.yml").write_text(
                    yaml.safe_dump({"output_dir": str(output_dir), "sandbox_config": str(sandbox_config)})
                )
                global_best = output_dir / "pso_global_best"
                global_best.mkdir()
                (global_best / "best_params.txt").write_text("40\n40\n0.25\n")
                (global_best / "global_parameter_df_state.parquet").write_bytes(b"PAR1PAR1")
                (output_dir / "pso_progress.json").write_text(content)

                progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)

                self.assertTrue(progress.started)
                self.assertIn(expected, progress.progress_error)
                # The best iteration alone does not make the run complete.
                self.assertFalse(launcher.calibration_is_complete(progress, 40))
                problem = launcher.experiment_blocking_problem(progress, 40, ("calibration",))
                self.assertIn("a progress file cannot be read", problem)
                self.assertIn("pso_progress.json", problem)

    @staticmethod
    def write_checkpoint(path: Path, columns) -> None:
        import pandas as pd

        frame = pd.DataFrame({"param": ["a", "b"], "model": ["CFE", "CFE"]})
        for column in columns:
            frame[str(column)] = [0.1, 0.2]
        frame.to_parquet(path)

    def dds_worker(self, root: Path, log: str, columns=range(6)) -> tuple[Path, Path]:
        metadata_dir = root / "metadata"
        output_dir = root / "output"
        self._write_launcher_metadata(metadata_dir, "01109403", output_dir)
        worker_dir = output_dir / "202607180225_ngen_test_worker"
        worker_dir.mkdir()
        (worker_dir / "best_params.txt").write_text("")
        (worker_dir / "objective_log.txt").write_text(log)
        self.write_checkpoint(worker_dir / "ngen_cal_nex-1_parameter_df_state.parquet", columns)
        return metadata_dir, worker_dir

    def test_dds_best_params_is_rebuilt_from_the_objective_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Iteration 5's line was cut off while it was written; read as a
            # number, it would be the lowest score.
            metadata_dir, worker_dir = self.dds_worker(
                Path(tmp), "0, 0.9\n1, 0.5\n2, 0.7\n3, 0.5\n4, 0.6\n5, 0."
            )

            progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)

            self.assertFalse(progress.started)
            self.assertIn("is empty", progress.progress_error)
            # ngen-cal keeps the latest of equal scores, as here iteration 3.
            self.assertEqual(progress.repair.content, "4\n3\n0.5\n")
            problem = launcher.experiment_blocking_problem(progress, 40, ("calibration",))
            self.assertIn("The launcher rebuilds it from objective_log.txt", problem)
            self.assertIn("iteration 4, best iteration 3 (score 0.5)", problem)

            backup = launcher.apply_progress_repair(progress.repair)

            self.assertEqual((worker_dir / "best_params.txt").read_text(), "4\n3\n0.5\n")
            self.assertEqual(backup.read_text(), "")
            self.assertTrue(backup.name.startswith("best_params.txt.damaged-"))
            repaired = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)
            self.assertEqual((repaired.current_iteration, repaired.objective_value), (4, 0.5))
            self.assertIsNone(repaired.progress_error)
            self.assertIsNone(
                launcher.experiment_blocking_problem(repaired, 40, ("calibration",))
            )

    def test_best_params_follows_the_calibration_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir, worker_dir = self.dds_worker(Path(tmp), "0, 0.2\n1, 0.9\n2, 0.4\n")
            config = worker_dir.parent / "configs" / "calibration" / "ngen-cal_calib_config.yaml"
            for target, content in (("max", "2\n1\n0.9\n"), (0.45, "2\n2\n0.4\n")):
                with self.subTest(target=target):
                    config.write_text(yaml.safe_dump({"model": {"eval_params": {"target": target}}}))
                    progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)
                    self.assertEqual(progress.repair.content, content)

    def test_best_params_is_not_rebuilt_from_files_that_disagree(self):
        cases = (
            (None, range(6), "objective_log.txt is missing"),
            ("0, 0.9\n1, 0.5\n2, 0.7\n", range(2), "has no column for iteration 2"),
            ("0, 0.9\nnot a line\n2, 0.7\n", range(6), "line 2 is malformed"),
            ("0, nan\n", range(6), "has no finite scores"),
        )
        for log, columns, reason in cases:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                metadata_dir, worker_dir = self.dds_worker(Path(tmp), log or "", columns)
                if log is None:
                    (worker_dir / "objective_log.txt").unlink()

                progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)

                self.assertIsNone(progress.repair)
                self.assertIn("cannot be rebuilt automatically", progress.progress_error)
                self.assertIn(reason, progress.progress_error)
                problem = launcher.experiment_blocking_problem(progress, 40, ("calibration",))
                self.assertIn(f"move {worker_dir} aside", problem)

    def test_unreadable_pso_best_params_uses_pso_progress(self):
        def pso_run(root: Path, columns, progress: dict) -> tuple[Path, Path]:
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            output_dir.mkdir()
            sandbox_config = root / "sandbox_config.yaml"
            sandbox_config.write_text(
                yaml.safe_dump({"calibration": {"optimizer": {"algorithm": "pso"}}})
            )
            metadata_dir.mkdir()
            (metadata_dir / "run_01109403.yml").write_text(
                yaml.safe_dump({"output_dir": str(output_dir), "sandbox_config": str(sandbox_config)})
            )
            global_best = output_dir / "pso_global_best"
            global_best.mkdir()
            (global_best / "best_params.txt").write_text("")
            self.write_checkpoint(global_best / "global_parameter_df_state.parquet", columns)
            (output_dir / "pso_progress.json").write_text(json.dumps(progress))
            return metadata_dir, global_best

        saved_swarm = {
            "completed_generations": 12,
            "global_best": {"score": 0.25},
            "optimizer_state": {"iterations": 40},
        }
        with tempfile.TemporaryDirectory() as tmp:
            # During the run: the restart resumes from the saved swarm.
            metadata_dir, _ = pso_run(Path(tmp), range(13), saved_swarm)
            progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)
            self.assertEqual((progress.current_iteration, progress.objective_value), (12, 0.25))
            self.assertIsNone(progress.progress_error)
            self.assertIn("resumes from the saved swarm", progress.progress_note)
            self.assertIsNone(launcher.experiment_blocking_problem(progress, 40, ("calibration",)))

        with tempfile.TemporaryDirectory() as tmp:
            # A finished run: rewritten as ngen-cal writes it at the end.
            metadata_dir, _ = pso_run(
                Path(tmp), [*range(41), "global_best"], {**saved_swarm, "completed_generations": 40}
            )
            progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)
            self.assertEqual(progress.repair.content, "40\nglobal_best\n0.25\n")

        with tempfile.TemporaryDirectory() as tmp:
            # No saved swarm: the restart would need best_params.txt.
            metadata_dir, _ = pso_run(
                Path(tmp), range(13), {"completed_generations": 12, "global_best": {"score": 0.25}}
            )
            progress = launcher.get_experiment_progress(metadata_dir, "01109403", status=True)
            self.assertIn("has no saved swarm", progress.progress_error)

    def test_metadata_without_calibration_manifest_is_not_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            output_dir.mkdir()
            metadata_dir.mkdir()
            (metadata_dir / "run_01109403.yml").write_text(
                yaml.safe_dump({"output_dir": str(output_dir)})
            )

            progress = launcher.get_experiment_progress(
                metadata_dir,
                "01109403",
                status=True,
            )

            self.assertFalse(progress.configured)
            self.assertFalse(progress.started)

    def test_iteration_zero_checkpoint_selects_restart_config(self):
        paths = {
            "sandbox_main": Path("/tmp/main.yaml"),
            "sandbox_restart": Path("/tmp/restart.yaml"),
            "sandbox_validation": Path("/tmp/validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=0,
            objective_value=0.75,
            checkpoint_file=Path("/tmp/state_parameter_df_state.parquet"),
        )

        self.assertEqual(
            launcher.select_experiment_config(
                paths,
                progress,
                max_iter=100,
                stages=("calibration",),
            ),
            paths["sandbox_restart"],
        )

    def test_completed_calibration_only_experiment_has_no_next_config(self):
        paths = {
            "sandbox_main": Path("/tmp/main.yaml"),
            "sandbox_restart": Path("/tmp/restart.yaml"),
            "sandbox_validation": Path("/tmp/validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=100,
            completed_iterations=100,
            checkpoint_file=Path("/tmp/state.parquet"),
        )

        self.assertIsNone(
            launcher.select_experiment_config(
                paths,
                progress,
                max_iter=100,
                stages=("calibration",),
            )
        )

    def test_validation_only_requires_completed_calibration(self):
        paths = {
            "sandbox_main": Path("/tmp/main.yaml"),
            "sandbox_restart": Path("/tmp/restart.yaml"),
            "sandbox_validation": Path("/tmp/validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=25,
            completed_iterations=25,
            checkpoint_file=Path("/tmp/state.parquet"),
        )

        with self.assertRaisesRegex(
            launcher.ExperimentBlocked,
            "calibration is incomplete",
        ):
            launcher.select_experiment_config(
                paths,
                progress,
                max_iter=100,
                stages=("validation",),
            )

    def test_started_experiment_without_checkpoint_is_rejected(self):
        paths = {
            "sandbox_main": Path("/tmp/main.yaml"),
            "sandbox_restart": Path("/tmp/restart.yaml"),
            "sandbox_validation": Path("/tmp/validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=0,
            objective_value=0.75,
        )

        with self.assertRaisesRegex(
            launcher.ExperimentBlocked,
            "there is no .*checkpoint",
        ):
            launcher.select_experiment_config(
                paths,
                progress,
                max_iter=100,
                stages=("calibration",),
            )

    def test_unusable_checkpoint_blocks_experiment_without_restart(self):
        paths = {
            "sandbox_main": Path("/tmp/main.yaml"),
            "sandbox_restart": Path("/tmp/restart.yaml"),
            "sandbox_validation": Path("/tmp/validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=12,
            objective_value=0.75,
            checkpoint_error="the Parquet footer is missing",
            worker_dir=Path("/tmp/outputs/run_worker"),
        )

        with self.assertRaises(launcher.ExperimentBlocked) as caught:
            launcher.select_experiment_config(
                paths,
                progress,
                max_iter=100,
                stages=("calibration",),
            )

        message = str(caught.exception)
        self.assertIn("the Parquet footer is missing", message)
        self.assertIn("/tmp/outputs/run_worker", message)
        self.assertIn("restart this experiment from iteration 0", message)

    def blocked_campaign_context(self, gages, **overrides):
        values = dict(
            campaign_name="regime",
            output_dir=Path("/tmp/outputs"),
            log_dir=Path("/tmp/outputs/logs"),
            launcher_config_file=Path("/tmp/launcher.yaml"),
            sandbox_cfg={"simulation": {}},
            metadata_index_dir_name="metadata",
            stages=("calibration",),
            local={"max_workers": 2, "startup_delay_seconds": 0},
            slurm={
                "max_active_jobs": 4,
                "max_total_mpi_tasks": 16,
                "max_total_allocated_cpus": 32,
                "max_failed_attempts": 2,
                "startup_delay_seconds": 0,
            },
            map_cfg={
                "mapping": {gage_id: ["pet_cfe"] for gage_id in gages},
                "formulations": {"pet_cfe": {"models": "PET,CFE"}},
                "groups": {},
            },
            calibration_scenarios={
                gage_id: (
                    launcher.CalibrationScenario(name=None, calibration={}),
                )
                for gage_id in gages
            },
        )
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_unusable_checkpoint_does_not_stop_other_experiments(self):
        gages = ("01109403", "08070500")
        context = self.blocked_campaign_context(gages)
        unusable = launcher.ExperimentProgress(
            configured=True,
            current_iteration=12,
            objective_value=0.5,
            checkpoint_error="the Parquet footer is missing",
            worker_dir=Path("/tmp/outputs/run_worker"),
        )

        def progress(metadata_dir, gage_id, **kwargs):
            if gage_id == gages[0]:
                return unusable
            return launcher.ExperimentProgress(configured=True)

        with (
            patch.object(launcher, "write_slurm_worker_script"),
            patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
            patch.object(launcher, "submitted_worker_jobs", return_value={}),
            patch.object(launcher, "get_slurm_failure_counts", return_value={}),
            patch.object(launcher, "is_experiment_complete", return_value=False),
            patch.object(
                launcher, "get_experiment_progress", side_effect=progress
            ),
            patch.object(
                launcher, "generated_configs_need_refresh", return_value=False
            ),
            patch.object(launcher, "get_max_iter", return_value=40),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(
                launcher,
                "run_experiment",
                return_value=launcher.ExperimentRun(
                    Path("/tmp/main.yaml"),
                    "200",
                ),
            ) as run,
            patch("builtins.print") as output,
        ):
            result = launcher.runner(
                context,
                use_slurm=True,
                schedule_followup=False,
                quiet=True,
            )

        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[3], "pet_cfe_08070500")
        self.assertTrue(result.incomplete)
        self.assertEqual(result.blocked_jobs, ("pet_cfe_01109403",))
        messages = "\n".join(
            " ".join(str(value) for value in call.args)
            for call in output.call_args_list
        )
        self.assertIn("BLOCKED 'pet_cfe_01109403'", messages)
        self.assertIn("the Parquet footer is missing", messages)
        self.assertIn(
            "sandbox-launcher status --blocked --config /tmp/launcher.yaml",
            messages,
        )

    def test_empty_best_params_does_not_stop_other_experiments(self):
        gages = ("01109403", "08070500")
        context = self.blocked_campaign_context(gages)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            self._write_launcher_metadata(metadata_dir, gages[0], output_dir)
            worker_dir = output_dir / "202607180225_ngen_test_worker"
            worker_dir.mkdir()
            (worker_dir / "best_params.txt").write_text("")
            real_progress = launcher.get_experiment_progress

            def progress(metadata_index_dir, gage_id, **kwargs):
                if gage_id == gages[0]:
                    return real_progress(metadata_dir, gage_id, **kwargs)
                return launcher.ExperimentProgress(configured=True)

            with (
                patch.object(launcher, "write_slurm_worker_script"),
                patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
                patch.object(launcher, "submitted_worker_jobs", return_value={}),
                patch.object(launcher, "get_slurm_failure_counts", return_value={}),
                patch.object(launcher, "is_experiment_complete", return_value=False),
                patch.object(launcher, "get_experiment_progress", side_effect=progress),
                patch.object(launcher, "generated_configs_need_refresh", return_value=False),
                patch.object(launcher, "get_max_iter", return_value=40),
                patch.object(launcher, "get_num_cpus", return_value=4),
                patch.object(
                    launcher,
                    "run_experiment",
                    return_value=launcher.ExperimentRun(Path("/tmp/main.yaml"), "200"),
                ) as run,
                patch("builtins.print") as output,
            ):
                result = launcher.runner(
                    context, use_slurm=True, schedule_followup=False, quiet=True
                )

        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[3], "pet_cfe_08070500")
        self.assertEqual(result.blocked_jobs, ("pet_cfe_01109403",))
        messages = "\n".join(
            " ".join(str(value) for value in call.args) for call in output.call_args_list
        )
        self.assertIn("best_params.txt is empty", messages)

    def test_runner_rebuilds_best_params_and_runs_the_experiment(self):
        gages = ("01109403", "08070500")
        context = self.blocked_campaign_context(gages)
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir, worker_dir = self.dds_worker(Path(tmp), "0, 0.9\n1, 0.5\n")
            real_progress = launcher.get_experiment_progress

            def progress(metadata_index_dir, gage_id, **kwargs):
                if gage_id == gages[0]:
                    return real_progress(metadata_dir, gage_id, **kwargs)
                return launcher.ExperimentProgress(configured=True)

            with (
                patch.object(launcher, "write_slurm_worker_script"),
                patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
                patch.object(launcher, "submitted_worker_jobs", return_value={}),
                patch.object(launcher, "get_slurm_failure_counts", return_value={}),
                patch.object(launcher, "is_experiment_complete", return_value=False),
                patch.object(launcher, "get_experiment_progress", side_effect=progress),
                patch.object(launcher, "generated_configs_need_refresh", return_value=False),
                patch.object(launcher, "get_max_iter", return_value=40),
                patch.object(launcher, "get_num_cpus", return_value=4),
                patch.object(
                    launcher,
                    "run_experiment",
                    return_value=launcher.ExperimentRun(Path("/tmp/main.yaml"), "200"),
                ) as run,
                patch("builtins.print") as output,
            ):
                result = launcher.runner(
                    context, use_slurm=True, schedule_followup=False, quiet=True
                )
            rebuilt = (worker_dir / "best_params.txt").read_text()

        self.assertEqual(rebuilt, "1\n1\n0.5\n")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[3], "pet_cfe_01109403")
        self.assertEqual(run.call_args_list[0].args[6].current_iteration, 1)
        self.assertEqual(result.blocked_jobs, ())
        messages = "\n".join(
            " ".join(str(value) for value in call.args) for call in output.call_args_list
        )
        self.assertIn("Rebuilt", messages)
        self.assertIn("iteration 1, best iteration 1 (score 0.5)", messages)
        self.assertIn("The damaged file is kept as best_params.txt.damaged-", messages)

    def test_local_runner_continues_when_a_run_leaves_an_unusable_checkpoint(self):
        from concurrent.futures import ThreadPoolExecutor

        gages = ("01109403", "08070500")
        context = self.blocked_campaign_context(gages)
        finished = []

        def worker(job):
            if job[2] == gages[0]:
                raise launcher.ExperimentBlocked("checkpoint is unusable")
            finished.append(job[3])

        with (
            patch.object(launcher, "is_experiment_complete", return_value=False),
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=launcher.ExperimentProgress(configured=True),
            ),
            patch.object(
                launcher, "generated_configs_need_refresh", return_value=False
            ),
            patch.object(launcher, "ProcessPoolExecutor", ThreadPoolExecutor),
            patch.object(launcher, "local_worker", side_effect=worker),
            patch("builtins.print"),
        ):
            result = launcher.runner(context, use_slurm=False)

        self.assertEqual(finished, ["pet_cfe_08070500"])
        self.assertEqual(result.blocked_jobs, ("pet_cfe_01109403",))

    def test_persistent_coordinator_keeps_running_past_blocked_experiment(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = SimpleNamespace(
                campaign_name="launcher_dds",
                output_dir=Path(tmp),
                launcher_config_file=Path("/tmp/launcher.yaml"),
                slurm={"coordinator": {"poll_interval_seconds": 60}},
            )
            blocked = ("pet_cfe_01109403",)
            with (
                patch.dict(os.environ, {"SLURM_JOB_ID": "123"}, clear=True),
                patch.object(
                    launcher,
                    "runner",
                    side_effect=(
                        launcher.LauncherCycleResult(
                            True, blocked_jobs=blocked
                        ),
                        launcher.LauncherCycleResult(
                            False, blocked_jobs=blocked
                        ),
                    ),
                ) as runner,
                patch.object(launcher.time, "sleep") as sleep,
                redirect_stdout(StringIO()),
            ):
                launcher.run_persistent_coordinator(context)

            self.assertEqual(runner.call_count, 2)
            sleep.assert_called_once_with(60)
            state = yaml.safe_load(
                launcher.coordinator_state_path(context).read_text()
            )
            self.assertEqual(state["state"], "BLOCKED")
            self.assertIn("pet_cfe_01109403", state["message"])
            self.assertIn("status --blocked", state["message"])

    def test_campaign_status_reports_blocked_experiment_and_recovery(self):
        gage_id = "01109403"
        context = self.blocked_campaign_context((gage_id,), slurm={})
        unusable = launcher.ExperimentProgress(
            configured=True,
            current_iteration=12,
            objective_value=0.5,
            checkpoint_error="the Parquet footer is missing",
            worker_dir=Path("/tmp/outputs/run_worker"),
        )

        with (
            patch.object(
                launcher, "get_experiment_progress", return_value=unusable
            ),
            patch.object(launcher, "get_max_iter", return_value=40),
            patch.object(
                launcher, "read_metadata_index_file", return_value=None
            ),
        ):
            statuses, _ = launcher.collect_campaign_status(context)

        self.assertEqual(statuses[0].state, "BLOCKED")
        self.assertIn("iteration 0", statuses[0].note)

        for state_filter, expected in (
            ("BLOCKED", "the Parquet footer is missing"),
            (None, "sandbox-launcher status --blocked --config"),
        ):
            output = StringIO()
            with (
                self.subTest(state_filter=state_filter),
                patch.object(
                    launcher,
                    "collect_campaign_status",
                    return_value=(statuses, None),
                ),
                redirect_stdout(output),
            ):
                launcher.check_status(
                    SimpleNamespace(
                        launcher_config_file=Path("/tmp/launcher.yaml")
                    ),
                    state_filter=state_filter,
                )
                self.assertIn(expected, output.getvalue())

    def test_pso_progress_uses_global_best_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            output_dir.mkdir()
            sandbox_config = root / "sandbox_config.yaml"
            sandbox_config.write_text(
                yaml.safe_dump(
                    {
                        "calibration": {
                            "optimizer": {
                                "algorithm": "pso",
                            }
                        }
                    }
                )
            )
            metadata_dir.mkdir()
            (metadata_dir / "run_01109403.yml").write_text(
                yaml.safe_dump(
                    {
                        "output_dir": str(output_dir),
                        "sandbox_config": str(sandbox_config),
                    }
                )
            )

            particle_dir = output_dir / "202607180225_ngen_particle_worker"
            particle_dir.mkdir()
            (particle_dir / "best_params.txt").write_text("39\n39\n9.0\n")
            (particle_dir / "particle_parameter_df_state.parquet").touch()

            global_best_dir = output_dir / "pso_global_best"
            global_best_dir.mkdir()
            (global_best_dir / "best_params.txt").write_text("12\n12\n0.25\n")
            global_checkpoint = (
                global_best_dir
                / "global_parameter_df_state.parquet"
            )
            global_checkpoint.write_bytes(b"PAR1PAR1")
            (output_dir / "pso_progress.json").write_text(
                '{"completed_generations": 40}'
            )

            progress = launcher.get_experiment_progress(
                metadata_dir,
                "01109403",
                status=True,
            )

            self.assertEqual(progress.algorithm, "pso")
            self.assertEqual(progress.current_iteration, 12)
            self.assertEqual(progress.completed_iterations, 40)
            self.assertEqual(progress.objective_value, 0.25)
            self.assertEqual(progress.checkpoint_file, global_checkpoint)

            paths = {
                "sandbox_main": Path("/tmp/main.yaml"),
                "sandbox_restart": Path("/tmp/restart.yaml"),
                "sandbox_validation": Path("/tmp/validation.yaml"),
            }
            self.assertEqual(
                launcher.select_experiment_config(
                    paths,
                    progress,
                    max_iter=40,
                    stages=("calibration", "validation"),
                ),
                paths["sandbox_validation"],
            )

    def test_empty_checkpoint_is_not_available_for_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metadata_dir = root / "metadata"
            output_dir = root / "output"
            output_dir.mkdir()
            self._write_launcher_metadata(
                metadata_dir,
                "01109403",
                output_dir,
            )
            worker_dir = output_dir / "202607180225_ngen_test_worker"
            worker_dir.mkdir()
            (worker_dir / "best_params.txt").write_text("11\n7\n0.75\n")
            checkpoint = (
                worker_dir
                / "ngen_cal_nex-1_parameter_df_state.parquet"
            )
            checkpoint.touch()

            progress = launcher.get_experiment_progress(
                metadata_dir,
                "01109403",
                status=True,
            )

            self.assertTrue(progress.started)
            self.assertFalse(progress.checkpoint_available)
            self.assertIn("0 bytes", progress.checkpoint_error)
            with self.assertRaisesRegex(RuntimeError, "checkpoint is unusable"):
                launcher.select_experiment_config(
                    {
                        "sandbox_main": Path("/tmp/main.yaml"),
                        "sandbox_restart": Path("/tmp/restart.yaml"),
                        "sandbox_validation": Path("/tmp/validation.yaml"),
                    },
                    progress,
                    max_iter=300,
                    stages=("calibration",),
                )

    def test_incomplete_pso_warm_starts_from_global_best(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = launcher.generated_config_paths(root / "configs", "01109403")
            paths["sandbox_main"].parent.mkdir(parents=True)

            source_settings = root / "pso.yaml"
            source_settings.write_text(
                yaml.safe_dump(
                    {
                        "particles": 8,
                        "initialization": {
                            "nearby_fraction": 0.25,
                            "noise_fraction": 0.1,
                        },
                    },
                    sort_keys=False,
                )
            )
            paths["sandbox_main"].write_text(
                yaml.safe_dump(
                    {
                        "calibration": {
                            "optimizer": {
                                "algorithm": "pso",
                                "iterations": 40,
                                "settings_file": str(source_settings),
                            }
                        },
                        "simulation": {
                            "tasks": ["calibration"],
                        },
                    },
                    sort_keys=False,
                )
            )

            checkpoint = (
                root
                / "output"
                / "pso_global_best"
                / "state_parameter_df_state.parquet"
            )
            checkpoint.parent.mkdir(parents=True)
            checkpoint.touch()
            (checkpoint.parent / "best_params.txt").write_text("9\n9\n0.25\n")
            progress = launcher.ExperimentProgress(
                configured=True,
                current_iteration=9,
                completed_iterations=10,
                objective_value=0.25,
                checkpoint_file=checkpoint,
                algorithm="pso",
            )

            selected = launcher.select_experiment_config(
                paths,
                progress,
                max_iter=40,
                stages=("calibration",),
            )

            self.assertEqual(selected, paths["sandbox_pso_warm_start"])
            warm_config = yaml.safe_load(selected.read_text())
            self.assertEqual(
                warm_config["simulation"]["tasks"],
                ["calibration"],
            )
            self.assertEqual(
                warm_config["calibration"]["optimizer"]["iterations"],
                40,
            )
            self.assertEqual(
                warm_config["calibration"]["optimizer"]["settings_file"],
                str(paths["pso_warm_start_settings"].resolve()),
            )
            warm_settings = yaml.safe_load(
                paths["pso_warm_start_settings"].read_text()
            )
            self.assertEqual(
                warm_settings["initialization"]["best_path"],
                str(checkpoint.resolve()),
            )
            self.assertEqual(
                warm_settings["initialization"]["start_generation"],
                10,
            )
            self.assertNotIn(
                "best_path",
                yaml.safe_load(source_settings.read_text())["initialization"],
            )

    def test_local_worker_runs_calibration_then_validation(self):
        main_config = Path("/tmp/sandbox_main.yaml")
        validation_config = Path("/tmp/sandbox_validation.yaml")
        initial_progress = launcher.ExperimentProgress(configured=True)
        completed_progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=10,
            completed_iterations=10,
            objective_value=0.25,
            checkpoint_file=Path("/tmp/state.parquet"),
        )
        args = (
            object(),
            "pet_cfe",
            "01109403",
            "pet_cfe_01109403",
            Path("/tmp/configs"),
            Path("/tmp/metadata"),
            initial_progress,
            5,
            False,
        )

        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={
                    "sandbox_main": main_config,
                    "sandbox_validation": validation_config,
                },
            ),
            patch.object(
                launcher,
                "run_experiment",
                side_effect=[
                    launcher.ExperimentRun(main_config),
                    launcher.ExperimentRun(validation_config),
                ],
            ) as run,
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=completed_progress,
            ),
            patch.object(
                launcher,
                "check_validation_exists",
                return_value=True,
            ),
        ):
            launcher.local_worker(args)

        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[7], 5)
        self.assertEqual(run.call_args_list[1].args[6], completed_progress)
        self.assertEqual(run.call_args_list[1].args[7], 0)

    def test_local_validation_generates_configs_before_run(self):
        validation_config = Path("/tmp/sandbox_validation.yaml")
        paths = {
            "sandbox_main": Path("/tmp/sandbox_main.yaml"),
            "sandbox_restart": Path("/tmp/sandbox_restart.yaml"),
            "sandbox_validation": validation_config,
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=10,
            completed_iterations=10,
            checkpoint_file=Path("/tmp/state.parquet"),
        )

        with (
            patch.object(
                launcher,
                "check_validation_exists",
                return_value=False,
            ),
            patch.object(
                launcher,
                "generated_config_paths",
                return_value=paths,
            ),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher.time, "sleep"),
            patch.object(launcher.subprocess, "run") as run,
        ):
            selected = launcher.run_experiment(
                SimpleNamespace(stages=("calibration", "validation")),
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                progress,
                0,
                use_slurm=False,
            )

        self.assertEqual(selected.config_file, validation_config)
        self.assertEqual(
            run.call_args_list[0].args[0],
            ["sandbox", "--conf", "-i", str(validation_config)],
        )
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["sandbox", "--run", "-i", str(validation_config)],
        )

    def test_local_restart_generates_configs_before_run(self):
        restart_config = Path("/tmp/sandbox_restart.yaml")
        paths = {
            "sandbox_main": Path("/tmp/sandbox_main.yaml"),
            "sandbox_restart": restart_config,
            "sandbox_validation": Path("/tmp/sandbox_validation.yaml"),
        }
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=5,
            completed_iterations=5,
            checkpoint_file=Path("/tmp/state.parquet"),
        )

        with (
            patch.object(launcher, "generated_config_paths", return_value=paths),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(
                launcher,
                "prepare_dds_restart_config",
                return_value=restart_config,
            ) as prepare_restart,
            patch.object(launcher.time, "sleep"),
            patch.object(launcher.subprocess, "run") as run,
        ):
            selected = launcher.run_experiment(
                SimpleNamespace(stages=("calibration",)),
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                progress,
                0,
                use_slurm=False,
            )

        self.assertEqual(selected.config_file, restart_config)
        prepare_restart.assert_called_once_with(paths, progress.checkpoint_file)
        self.assertEqual(
            run.call_args_list[0].args[0],
            ["sandbox", "--conf", "-i", str(restart_config)],
        )
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["sandbox", "--run", "-i", str(restart_config)],
        )

    def test_slurm_run_returns_submitted_worker_job_id(self):
        main_config = Path("/tmp/sandbox_main.yaml")
        paths = {
            "sandbox_main": main_config,
            "sandbox_restart": Path("/tmp/sandbox_restart.yaml"),
            "sandbox_validation": Path("/tmp/sandbox_validation.yaml"),
        }
        context = SimpleNamespace(
            stages=("calibration",),
            slurm={
                "calibration": {"time": "24:00:00", "memory": "8G"},
            },
            log_dir=Path("/tmp/logs"),
            output_dir=Path("/tmp/outputs"),
            campaign_name="test",
        )

        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value=paths,
            ),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(
                launcher.subprocess,
                "run",
                return_value=SimpleNamespace(stdout="456;anvil\n"),
            ),
            patch.object(launcher, "record_slurm_submission") as record,
        ):
            result = launcher.run_experiment(
                context,
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                launcher.ExperimentProgress(configured=True),
                0,
                use_slurm=True,
            )

        self.assertEqual(result.config_file, main_config)
        self.assertEqual(result.slurm_job_id, "456")
        record.assert_called_once_with(
            context,
            job_id="456",
            job_name="pet_cfe_01109403",
            stage="calibration",
            timing_baseline_samples=None,
        )

    def test_slurm_releases_held_worker_within_cpu_cap(self):
        main_config = Path("/tmp/sandbox_main.yaml")
        context = SimpleNamespace(
            campaign_name="test",
            stages=("calibration",),
            slurm={"calibration": {"time": "24:00:00", "memory": "8G"}},
            log_dir=Path("/tmp/logs"),
            output_dir=Path("/tmp/outputs"),
        )
        held_job = launcher.ActiveSlurmJob(
            "456", "pet_cfe_01109403", 4, "PENDING", 8
        )
        other_job = launcher.ActiveSlurmJob(
            "123", "other_campaign", 50, "RUNNING", 90
        )
        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={
                    "sandbox_main": main_config,
                    "sandbox_restart": Path("/tmp/restart.yaml"),
                    "sandbox_validation": Path("/tmp/validation.yaml"),
                },
            ),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(
                launcher.subprocess,
                "run",
                side_effect=[
                    SimpleNamespace(stdout="456\n"),
                    SimpleNamespace(stdout=""),
                ],
            ) as run,
            patch.object(
                launcher, "get_active_slurm_jobs", return_value=[held_job, other_job]
            ),
            patch.object(launcher, "record_slurm_submission") as record,
        ):
            result = launcher.run_experiment(
                context,
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                launcher.ExperimentProgress(configured=True),
                0,
                use_slurm=True,
                max_total_allocated_cpus=100,
            )

        self.assertIn("--hold", run.call_args_list[0].args[0])
        self.assertEqual(run.call_args_list[1].args[0], ["scontrol", "release", "456"])
        self.assertEqual(result.allocated_cpus, 8)
        record.assert_called_once()

    def test_slurm_cancels_held_worker_exceeding_cpu_cap(self):
        main_config = Path("/tmp/sandbox_main.yaml")
        context = SimpleNamespace(
            campaign_name="test",
            stages=("calibration",),
            slurm={"calibration": {"time": "24:00:00", "memory": "8G"}},
            log_dir=Path("/tmp/logs"),
            output_dir=Path("/tmp/outputs"),
        )
        held_job = launcher.ActiveSlurmJob(
            "456", "pet_cfe_01109403", 4, "PENDING", 8
        )
        other_job = launcher.ActiveSlurmJob(
            "123", "other_campaign", 50, "RUNNING", 95
        )
        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={
                    "sandbox_main": main_config,
                    "sandbox_restart": Path("/tmp/restart.yaml"),
                    "sandbox_validation": Path("/tmp/validation.yaml"),
                },
            ),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(
                launcher.subprocess,
                "run",
                side_effect=[
                    SimpleNamespace(stdout="456\n"),
                    SimpleNamespace(stdout=""),
                ],
            ) as run,
            patch.object(
                launcher, "get_active_slurm_jobs", return_value=[held_job, other_job]
            ),
            patch.object(launcher, "record_slurm_submission") as record,
        ):
            result = launcher.run_experiment(
                context,
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                launcher.ExperimentProgress(configured=True),
                0,
                use_slurm=True,
                max_total_allocated_cpus=100,
            )

        self.assertEqual(run.call_args_list[1].args[0], ["scancel", "456"])
        self.assertTrue(result.deferred)
        record.assert_not_called()

    def test_slurm_cancels_worker_when_held_allocation_cannot_be_verified(self):
        context = SimpleNamespace(
            campaign_name="test",
            stages=("calibration",),
            slurm={"calibration": {"time": "24:00:00", "memory": "8G"}},
            log_dir=Path("/tmp/logs"),
            output_dir=Path("/tmp/outputs"),
        )
        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={
                    "sandbox_main": Path("/tmp/sandbox_main.yaml"),
                    "sandbox_restart": Path("/tmp/restart.yaml"),
                    "sandbox_validation": Path("/tmp/validation.yaml"),
                },
            ),
            patch.object(launcher, "get_max_iter", return_value=10),
            patch.object(launcher, "get_num_cpus", return_value=4),
            patch.object(launcher.time, "sleep"),
            patch.object(launcher, "get_active_slurm_jobs", return_value=[]),
            patch.object(
                launcher.subprocess,
                "run",
                side_effect=[
                    SimpleNamespace(stdout="456\n"),
                    SimpleNamespace(stdout=""),
                ],
            ) as run,
            patch.object(launcher, "record_slurm_submission") as record,
        ):
            with self.assertRaisesRegex(RuntimeError, "Cannot verify Slurm CPU"):
                launcher.run_experiment(
                    context,
                    "pet_cfe",
                    "01109403",
                    "pet_cfe_01109403",
                    Path("/tmp/configs"),
                    Path("/tmp/metadata"),
                    launcher.ExperimentProgress(configured=True),
                    0,
                    use_slurm=True,
                    max_total_allocated_cpus=100,
                )

        self.assertEqual(run.call_args_list[1].args[0], ["scancel", "456"])
        record.assert_not_called()

    def test_slurm_pso_run_scales_worker_resources(self):
        main_config = Path("/tmp/sandbox_main.yaml")
        paths = {
            "sandbox_main": main_config,
            "sandbox_restart": Path("/tmp/sandbox_restart.yaml"),
            "sandbox_validation": Path("/tmp/sandbox_validation.yaml"),
        }
        context = SimpleNamespace(
            stages=("calibration",),
            calibration_workers=4,
            slurm={
                "calibration": {"time": "24:00:00", "memory": "8G"},
            },
            log_dir=Path("/tmp/logs"),
            output_dir=Path("/tmp/outputs"),
            campaign_name="test",
        )

        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value=paths,
            ),
            patch.object(launcher, "get_max_iter", return_value=40),
            patch.object(launcher, "get_num_cpus", return_value=1),
            patch.object(
                launcher.subprocess,
                "run",
                return_value=SimpleNamespace(stdout="456;anvil\n"),
            ) as submit,
            patch.object(launcher, "record_slurm_submission"),
        ):
            launcher.run_experiment(
                context,
                "pet_cfe",
                "01109403",
                "pet_cfe_01109403",
                Path("/tmp/configs"),
                Path("/tmp/metadata"),
                launcher.ExperimentProgress(configured=True),
                0,
                use_slurm=True,
            )

        command = submit.call_args.args[0]
        self.assertIn("--ntasks-per-node=4", command)
        self.assertIn("--mem=32G", command)

    def test_local_worker_rejects_missing_validation_output(self):
        validation_config = Path("/tmp/sandbox_validation.yaml")
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=10,
            completed_iterations=10,
            checkpoint_file=Path("/tmp/state.parquet"),
        )
        args = (
            object(),
            "pet_cfe",
            "01109403",
            "pet_cfe_01109403",
            Path("/tmp/configs"),
            Path("/tmp/metadata"),
            progress,
            0,
            False,
        )

        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={"sandbox_validation": validation_config},
            ),
            patch.object(
                launcher,
                "run_experiment",
                return_value=launcher.ExperimentRun(validation_config),
            ),
            patch.object(
                launcher,
                "check_validation_exists",
                return_value=False,
            ),
            self.assertRaisesRegex(RuntimeError, "no sim_obs_validation"),
        ):
            launcher.local_worker(args)

    def test_local_worker_rejects_stalled_calibration(self):
        restart_config = Path("/tmp/sandbox_restart.yaml")
        progress = launcher.ExperimentProgress(
            configured=True,
            current_iteration=5,
            completed_iterations=5,
            objective_value=0.5,
            checkpoint_file=Path("/tmp/state.parquet"),
        )
        args = (
            object(),
            "pet_cfe",
            "01109403",
            "pet_cfe_01109403",
            Path("/tmp/configs"),
            Path("/tmp/metadata"),
            progress,
            0,
            False,
        )

        with (
            patch.object(
                launcher,
                "generated_config_paths",
                return_value={
                    "sandbox_validation": Path("/tmp/validation.yaml"),
                },
            ),
            patch.object(
                launcher,
                "run_experiment",
                return_value=launcher.ExperimentRun(restart_config),
            ),
            patch.object(
                launcher,
                "get_experiment_progress",
                return_value=progress,
            ),
            self.assertRaisesRegex(RuntimeError, "did not advance"),
        ):
            launcher.local_worker(args)



class TestLauncherContainer(unittest.TestCase):
    """launcher.container: sandbox runs in an Apptainer image."""

    def make_context(self, root, *, bind=(), image=None, slurm=None):
        for name in ("outputs", "inputs", "data", "extra"):
            (root / name).mkdir(exist_ok=True)
        image = image or str(root / "sandbox.sif")
        return SimpleNamespace(
            container=launcher.ContainerSettings(image=image, bind=tuple(bind)),
            output_dir=root / "outputs",
            input_dir=root / "inputs",
            launcher_dir=root,
            slurm=slurm or {},
            environment_script=None,
            campaign_name="campaign",
        )

    def test_settings_take_relative_paths_from_the_launcher_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            settings = launcher.load_container_settings(
                {"image": "images/sandbox.sif", "bind": ["extra"]},
                root,
            )

            self.assertEqual(settings.image, str(root / "images" / "sandbox.sif"))
            self.assertTrue(settings.image_is_file)
            self.assertEqual(settings.bind, (root / "extra",))

    def test_settings_keep_image_uris(self):
        uri = "docker://ghcr.io/ajkhattak/nextgen-sandbox:latest"

        settings = launcher.load_container_settings({"image": uri}, Path("/project"))

        self.assertEqual(settings.image, uri)
        self.assertFalse(settings.image_is_file)
        self.assertEqual(settings.bind, ())

    def test_settings_are_optional(self):
        self.assertIsNone(launcher.load_container_settings(None, Path("/project")))

    def test_settings_reject_wrong_values(self):
        cases = [
            ("sandbox.sif", TypeError, "dictionary"),
            ({}, ValueError, "image must be the path"),
            ({"image": "  "}, ValueError, "image must be the path"),
            ({"image": "a.sif", "options": "-B /x"}, ValueError, "unsupported field"),
            ({"image": "a.sif", "bind": ["/data:/data"]}, ValueError, "same path"),
            ({"image": "a.sif", "bind": ["/a,/b"]}, ValueError, "same path"),
            ({"image": "a.sif", "bind": [""]}, ValueError, "folder paths"),
        ]
        for value, error, message in cases:
            with self.subTest(value=value):
                with self.assertRaisesRegex(error, message):
                    launcher.load_container_settings(value, Path("/project"))

    def test_load_context_reads_launcher_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            config_file = root / "launcher_dds.yaml"
            config_file.write_text(
                yaml.safe_dump(
                    {
                        "general": {
                            "input_dir": "inputs",
                            "output_dir": "outputs",
                            "resource_layout": "gage",
                            "gages": {"option": "ids", "ids": ["01109403"]},
                        },
                        "forcings": {"gages": "all"},
                        "calibration": {
                            "optimizer": {"algorithm": "dds", "iterations": 25},
                            "objective": {"function": "kge"},
                        },
                        "simulation": {
                            "tasks": ["calibration", "validation"],
                            "gages": "all",
                            "time": {
                                "calibration": {
                                    "start": "2015-10-01",
                                    "spinup": "12 months",
                                    "evaluation": "2 years",
                                }
                            },
                        },
                        "formulations": {
                            "pet_cfe": {
                                "models": "PET, CFE, T-route",
                                "selection": "all",
                            }
                        },
                        "launcher": {
                            "campaign_name": "launcher_dds",
                            "container": {"image": "nextgen-sandbox.sif"},
                        },
                    }
                )
            )

            self.assertIsNone(launcher.load_context(config_file).container)
            context = launcher.load_context(config_file, use_container=True)

            self.assertEqual(
                context.container,
                launcher.ContainerSettings(
                    image=str(root / "nextgen-sandbox.sif"),
                ),
            )

    def test_without_a_container_sandbox_runs_on_the_host(self):
        context = SimpleNamespace(container=None)

        self.assertEqual(
            launcher.sandbox_command(context, ["--run", "-i", "x.yaml"]),
            ["sandbox", "--run", "-i", "x.yaml"],
        )
        self.assertEqual(
            launcher.sandbox_command(SimpleNamespace(), ["--conf"]),
            ["sandbox", "--conf"],
        )

    def test_container_command_mounts_the_campaign_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            context = self.make_context(root, bind=[root / "extra"])
            environment = {"SANDBOX_DATA_DIR": str(root / "data"), "TMPDIR": tmp}
            with patch.dict(os.environ, environment), \
                    patch.object(
                        launcher.shutil,
                        "which",
                        side_effect=lambda name: f"/usr/bin/{name}" if name == "apptainer" else None,
                    ):
                command = launcher.sandbox_command(context, ["--conf", "-i", "x.yaml"])

            self.assertEqual(
                command,
                [
                    "apptainer", "run", "--cleanenv",
                    "--env", f"SANDBOX_DATA_DIR={root / 'data'}",
                    "--bind", str(root / "outputs"),
                    "--bind", str(root / "inputs"),
                    "--bind", str(root),
                    "--bind", str(root / "data"),
                    "--bind", str(root / "extra"),
                    "--env", f"TMPDIR={tmp}",
                    "--bind", tmp,
                    str(root / "sandbox.sif"),
                    "sandbox", "--conf", "-i", "x.yaml",
                ],
            )

    def test_container_uses_only_a_writable_temporary_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            odd = Path(tmp) / "a,b"
            odd.mkdir()
            for value, expected in (
                (tmp, tmp),
                ("", None),
                ("relative", None),
                (f"{tmp}/missing", None),
                (str(odd), None),
            ):
                with self.subTest(value=value), \
                        patch.dict(os.environ, {"TMPDIR": value}):
                    self.assertEqual(launcher.container_temporary_dir(), expected)

    def test_container_mounts_the_folders_the_configuration_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            root = top / "campaign"
            root.mkdir()
            context = self.make_context(root, bind=[root / "extra"])
            for name in ("obs", "forcing", "nlcd", "gpkgs", "elsewhere"):
                (top / name).mkdir()
            (top / "nlcd" / "nlcd.tif").write_text("")
            (root / "inputs" / "linked").symlink_to(top / "elsewhere")
            context.sandbox_cfg = {
                "general": {
                    "input_dir": str(root / "inputs"),
                    "gages": {"gpkg": {"dir": str(top / "gpkgs")}},
                },
                "observations": {
                    "streamflow": {"path": f"{top}/obs/gage_<gage_id>_<variable>.csv"},
                    "swe": {"path": f"{root}/inputs/linked/*<gage_id>*.csv"},
                },
                "forcings": {"forcing_dir": f"{top}/forcing/<gage_id>/forcing.nc"},
                "subsetting": {
                    "hydrofabric": {"gpkg_path": str(top / "missing" / "conus.gpkg")},
                    "vegetation": {"nlcd_path": str(top / "nlcd" / "nlcd.tif")},
                },
            }
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": ""}):
                paths = launcher.container_bind_paths(context)

            self.assertEqual(
                paths,
                [
                    str(root / "outputs"),
                    str(root / "inputs"),
                    str(root),
                    str(top / "gpkgs"),
                    str(top / "nlcd"),
                    str(top / "forcing"),
                    str(top / "obs"),
                    # Where the link inside the mounted input folder leads.
                    str(top / "elsewhere"),
                    str(root / "extra"),
                ],
            )

    def test_container_mounts_the_folder_pso_starts_from(self):
        """ngen-cal only warns, and starts from the default parameters, when
        it cannot read initialization.best_path."""
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            root = top / "campaign"
            root.mkdir()
            earlier = top / "earlier" / "pso_global_best"
            earlier.mkdir(parents=True)
            state = earlier / "a_parameter_df_state.parquet"
            state.touch()
            context = self.make_context(root)
            campaign = [str(root / "outputs"), str(root / "inputs"), str(root)]
            cases = [
                (str(earlier), [str(earlier)]),
                (str(state), [str(earlier)]),
                ("~/earlier/pso_global_best", [str(earlier)]),
                (str(root / "outputs" / "old"), []),
                (str(top / "missing"), []),
                ("earlier/pso_global_best", []),
                (None, []),
            ]
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": "", "HOME": str(top)}):
                for best_path, mounted in cases:
                    with self.subTest(best_path=best_path):
                        context.optimizer_settings = {
                            "initialization": {"best_path": best_path}
                        }
                        self.assertEqual(
                            launcher.container_bind_paths(context), campaign + mounted
                        )
                for settings in (None, {}, {"initialization": None}):
                    with self.subTest(settings=settings):
                        context.optimizer_settings = settings
                        self.assertEqual(launcher.container_bind_paths(context), campaign)

    def test_container_never_mounts_the_root_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = self.make_context(Path(tmp).resolve())
            context.sandbox_cfg = {
                "observations": {"streamflow": {"path": "/<gage_id>/flow.csv"}},
                "forcings": {"forcing_dir": "s3://bucket/<gage_id>.nc"},
            }

            self.assertNotIn("/", launcher.container_bind_paths(context))

    def test_a_missing_data_folder_is_created_and_used(self):
        """Without it, a first LSTM or dHBV download would go to the image's
        read-only /data. Sandbox creates the folder itself on the host."""
        for name, build in (
            ("command", lambda context: launcher.sandbox_command(context, ["--conf"])),
            ("job", launcher.write_slurm_worker_script),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / "campaign"
                root.mkdir()
                context = self.make_context(root)
                data = root.parent / "data" / "sandbox"
                with patch.dict(os.environ, {"SANDBOX_DATA_DIR": str(data)}), \
                        patch.object(launcher, "container_runtime", return_value="apptainer"):
                    # A dry run shows the same command and creates nothing.
                    shown = launcher.sandbox_command(context, ["--conf"], dryrun=True)
                    self.assertFalse(data.exists())
                    built = build(context)

                self.assertTrue(data.is_dir())
                text = shlex.join(built) if name == "command" else built.read_text()
                for command in (shlex.join(shown), text):
                    self.assertIn(f"--env SANDBOX_DATA_DIR={data}", command)
                    self.assertIn(f"--bind {data}", command)

    def test_check_reports_a_data_folder_that_cannot_be_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            context = self.make_context(root)
            context.map_cfg = {"mapping": {}}
            context.sandbox_cfg = {}
            (root / "file").write_text("")
            (root / "sandbox.sif").write_bytes(self.SIF_HEADER)
            with patch.object(launcher, "container_runtime", return_value="apptainer"):
                for value, valid in (
                    ("", True),
                    (str(root / "data"), True),
                    (str(root / "new" / "folder"), True),
                    (str(root / "file"), False),
                    (str(root / "file" / "folder"), False),
                ):
                    with self.subTest(value=value), \
                            patch.dict(os.environ, {"SANDBOX_DATA_DIR": value}):
                        if valid:
                            launcher.validate_launcher_resources(context)
                            continue
                        message = "SANDBOX_DATA_DIR cannot be created"
                        with self.assertRaisesRegex(FileNotFoundError, message):
                            launcher.validate_launcher_resources(context)
                        with self.assertRaisesRegex(FileNotFoundError, message):
                            launcher.sandbox_command(context, ["--conf"])
            self.assertFalse((root / "new").exists())
            # Runs on the host are not affected.
            context.container = None
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": str(root / "file")}):
                launcher.validate_launcher_resources(context)

    def test_without_a_data_folder_setting_nothing_is_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = self.make_context(Path(tmp).resolve())
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": ""}):
                command = launcher.container_command(context, "apptainer", [])

            self.assertNotIn("--env", command)

    def test_singularity_is_used_without_apptainer(self):
        with patch.object(
            launcher.shutil,
            "which",
            side_effect=lambda name: "/usr/bin/singularity" if name == "singularity" else None,
        ):
            self.assertEqual(launcher.container_runtime(), "singularity")

    def test_missing_runtime_names_the_module_to_load(self):
        with patch.object(launcher.shutil, "which", return_value=None):
            with self.assertRaisesRegex(FileNotFoundError, "sandbox_settings.sh"):
                launcher.container_runtime()
            # A dry run only shows the command.
            with tempfile.TemporaryDirectory() as tmp:
                context = self.make_context(Path(tmp).resolve())
                command = launcher.sandbox_command(context, ["--run"], dryrun=True)
            self.assertEqual(command[:3], ["apptainer", "run", "--cleanenv"])

    def test_validation_checks_the_image_and_bind_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            image = root / "sandbox.sif"
            with self.assertRaisesRegex(FileNotFoundError, "apptainer pull"):
                launcher.validate_container_settings(
                    launcher.ContainerSettings(image=str(image)),
                )
            image.write_text("")
            launcher.validate_container_settings(
                launcher.ContainerSettings(image=str(image)),
            )
            launcher.validate_container_settings(
                launcher.ContainerSettings(image="docker://ghcr.io/x/y"),
            )
            with self.assertRaisesRegex(NotADirectoryError, "bind folder"):
                launcher.validate_container_settings(
                    launcher.ContainerSettings(
                        image=str(image),
                        bind=(root / "missing",),
                    ),
                )
            launcher.validate_container_settings(None)

    def test_preflight_rejects_a_file_that_is_not_an_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            image = root / "sandbox.sif"
            context = self.make_context(root)
            context.map_cfg = {"mapping": {}}
            context.sandbox_cfg = {}
            with patch.object(launcher, "container_runtime", return_value="apptainer"), \
                    patch.dict(os.environ, {"SANDBOX_DATA_DIR": ""}):
                for content, message in (
                    (b"", "is empty"),
                    (b"<html>Not found</html>" * 5, "is not an Apptainer image"),
                ):
                    image.write_bytes(content)
                    with self.assertRaisesRegex(FileNotFoundError, message):
                        launcher.validate_launcher_resources(context)
                image.write_bytes(self.SIF_HEADER)
                launcher.validate_launcher_resources(context)
            # An image address is downloaded later.
            address = launcher.ContainerSettings(image="docker://ghcr.io/x/y")
            self.assertIsNone(launcher.container_image_problem(address))

    SIF_HEADER = b"#!/usr/bin/env run-singularity\n".ljust(32, b"\0") + b"SIF_MAGIC\0"

    def check_image(self, root, script, models="PET, CFE, T-route", record=False):
        """check_container_image with ``script`` as the image's bash."""
        tools = root / "bin"
        tools.mkdir(exist_ok=True)
        runtime = tools / "apptainer"
        # Skip the options and the image; keep the program and its arguments.
        runtime.write_text(
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$@" > "$CALLS"\n'
            'while [ "$1" != bash ]; do shift; done\n' + script
        )
        runtime.chmod(0o755)
        context = self.make_context(root, image=str(root / "sandbox.sif"))
        context.output_dir = root / "not_there_yet"
        window = {"start": "2015-10-01", "spinup": "12 months", "evaluation": "2 years"}
        context.sandbox_cfg = {
            "general": {"input_dir": str(root / "inputs")},
            "forcings": {
                "gages": "all",
                "time": {"start": "2014-10-01", "end": "2017-09-30"},
            },
            "calibration": {
                "optimizer": {"algorithm": "dds", "iterations": 25},
                "objective": {"function": "kge"},
            },
            "simulation": {"time": {"calibration": window}},
        }
        context.map_cfg = {
            "formulations": {"one": {"models": models}, "two": {"models": models}},
            "mapping": {"01109403": ["one", "two"], "01109404": ["one"]},
        }
        scenarios = (launcher.CalibrationScenario(name=None, calibration=window),)
        context.calibration_scenarios = dict.fromkeys(context.map_cfg["mapping"], scenarios)
        environment = {
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(root / "calls.txt"),
            "SANDBOX_DATA_DIR": "",
        }
        output = StringIO()
        with patch.dict(os.environ, environment), redirect_stdout(output):
            launcher.check_container_image(context, record=record)
        return output.getvalue(), (root / "calls.txt").read_text().splitlines()

    # What the image's bash runs, with this checkout's sandbox.
    REAL_SANDBOX = (
        f'sandbox() {{ "{sys.executable}" -m sandbox_workflow.cli "$@"; }}\n'
        'export -f sandbox\nexec "$@"\n'
    )

    def test_image_check_runs_the_images_sandbox_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            output, call = self.check_image(root, self.REAL_SANDBOX)

            self.assertIn("accepts the campaign's configuration", output)
            # One start, and one configuration for each formulation.
            self.assertEqual(sum("formulation_" in item for item in call), 2)
            self.assertIn(str(root / "inputs"), call)
            # The output folder does not exist before the first run.
            self.assertNotIn(str(root / "not_there_yet"), call)
            self.assertFalse((root / "not_there_yet").exists())

    def test_campaign_start_records_the_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            image = root / "sandbox.sif"
            path = root / "not_there_yet" / "launcher" / "campaign_container_image.jsonl"

            def start(commit, file_id, **options):
                image.write_bytes(self.SIF_HEADER.ljust(48, b"\0") + bytes([file_id]) * 16)
                # The labels Apptainer keeps in the image.
                labels = root / "labels.json"
                prefix = "org.opencontainers.image."
                labels.write_text(
                    json.dumps({prefix + "revision": commit, prefix + "version": "latest"}, indent=1)
                )
                with patch.object(launcher, "IMAGE_LABELS", str(labels)):
                    return self.check_image(root, self.REAL_SANDBOX, **options)[0]

            # sandbox-launcher check shows the image, and writes nothing.
            self.assertIn("Image commit   : aaa", start("aaa", 1))
            self.assertFalse(path.exists())

            self.assertNotIn("WARNING", start("aaa", 1, record=True))
            # The same build, pulled again, is not another image.
            self.assertNotIn("WARNING", start("aaa", 2, record=True))
            self.assertIn("not the one this campaign last", start("bbb", 3, record=True))
            records = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([item["image_commit"] for item in records], ["aaa", "aaa", "bbb"])
            self.assertEqual(records[0]["image"], str(image))
            self.assertEqual(records[0]["image_version"], "latest")
            self.assertEqual(records[0]["image_file_id"], "01010101-0101-0101-0101-010101010101")
            self.assertEqual(records[0]["launcher_commit"], launcher.launcher_commit())

    def test_an_image_without_labels_is_recorded_by_its_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "sandbox.sif").write_bytes(self.SIF_HEADER.ljust(48, b"\0") + b"\1" * 16)
            output, _ = self.check_image(root, self.REAL_SANDBOX, record=True)
            self.assertIn("unknown (the image has no commit label)", output)
            path = root / "not_there_yet" / "launcher" / "campaign_container_image.jsonl"
            record = json.loads(path.read_text())
            self.assertIsNone(record["image_commit"])
            self.assertTrue(record["image_file_id"])

    def test_image_check_explains_what_is_wrong(self):
        rejects = (
            "echo 'Checked x: 1 error, 0 warnings'\n"
            "echo '  ERROR   simulation.new_setting: unknown key'\nexit 1\n"
        )
        cases = [
            # The image's Sandbox does not know a setting that this one does.
            (rejects, "PET, CFE, T-route", RuntimeError, "(?s)new_setting.*another version"),
            # An error of the configuration itself is not the image's fault.
            (self.REAL_SANDBOX, "PET, NOPE", ValueError, "configuration has an error"),
            ("echo 'squashfuse not found'\nexit 255\n", "PET, CFE, T-route",
             RuntimeError, "(?s)does not run Sandbox.*exit code 255.*squashfuse"),
            ("echo 'sandbox: command not found'\nexit 1\n", "PET, CFE, T-route",
             RuntimeError, "does not run Sandbox"),
            # Another image, whose entry point ignores the command.
            ("echo hello\n", "PET, CFE, T-route", RuntimeError, "does not run Sandbox"),
        ]
        for script, models, error, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(error, message):
                    self.check_image(Path(tmp).resolve(), script, models)

    def test_image_check_runs_at_campaign_start_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            context = self.make_context(Path(tmp).resolve())
            cycles = [launcher.LauncherCycleResult(True), launcher.LauncherCycleResult(False)]

            def coordinate(**check):
                with patch.dict(os.environ, {"SLURM_JOB_ID": "123"}), \
                        patch.object(launcher, "runner", side_effect=cycles) as runner, \
                        patch.object(launcher.time, "sleep"), \
                        patch.object(launcher, "check_container_image", **check) as image, \
                        redirect_stdout(StringIO()):
                    try:
                        launcher.run_persistent_coordinator(context)
                    finally:
                        coordinate.calls = image.call_count, runner.call_count
                return coordinate.calls

            # Once, not in each polling cycle.
            self.assertEqual(coordinate(), (1, 2))
            # A bad image stops the campaign, and its state file says why.
            with self.assertRaisesRegex(RuntimeError, "bad image"):
                coordinate(side_effect=RuntimeError("bad image"))
            self.assertEqual(coordinate.calls, (1, 0))
            state = launcher.read_coordinator_state(context)
            self.assertEqual((state["state"], state["message"]), ("FAILED", "bad image"))
            # The coordinator that takes over from this campaign's earlier one.
            launcher.write_coordinator_state(
                context, state="RENEWING", cycle=5, started_at="", successor_job_id="123"
            )
            self.assertEqual(coordinate(), (0, 2))

    def test_worker_script_runs_sandbox_in_the_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            context = self.make_context(
                root,
                slurm={"environment": {"OMP_NUM_THREADS": 2}},
            )
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": str(root / "data")}):
                path = launcher.write_slurm_worker_script(context)
            script = path.read_text()

            self.assertIn("CONTAINER_RUNTIME=apptainer", script)
            self.assertIn("CONTAINER_RUNTIME=singularity", script)
            self.assertIn(
                'export "${CONTAINER_ENV_PREFIX}OMP_NUM_THREADS=${OMP_NUM_THREADS}"',
                script,
            )
            self.assertIn(
                'SANDBOX_COMMAND=("$CONTAINER_RUNTIME" run --cleanenv ',
                script,
            )
            self.assertIn(f"{root / 'sandbox.sif'} sandbox)", script)
            self.assertIn('"${SANDBOX_COMMAND[@]}" --conf -i "$SANDBOX_FILE"', script)
            self.assertIn('"${SANDBOX_COMMAND[@]}" --run -i "$SANDBOX_FILE"', script)
            # The host's Sandbox environment is not needed in the job.
            self.assertNotIn("SANDBOX_ENV", script)
            subprocess.run(["bash", "-n", str(path)], check=True)

    def test_worker_script_runs_the_command_it_shows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            context = self.make_context(root, slurm={"environment": {"FOO": "a b"}})
            with patch.dict(os.environ, {"SANDBOX_DATA_DIR": ""}):
                path = launcher.write_slurm_worker_script(context)
            tools = root / "bin"
            tools.mkdir()
            fake = tools / "apptainer"
            fake.write_text(
                "#!/usr/bin/env bash\n"
                'printf "%s\\n" "$@" > "$CALLS"\n'
                'echo "FOO=$APPTAINERENV_FOO" >> "$CALLS"\n'
            )
            fake.chmod(0o755)
            calls = root / "calls.txt"
            subprocess.run(
                ["bash", str(path)],
                check=True,
                capture_output=True,
                env={
                    "PATH": f"{tools}:/usr/bin:/bin",
                    "CALLS": str(calls),
                    "FOO": "a b",
                    "SANDBOX_FILE": "/project/x.yaml",
                    "SANDBOX_STAGE": "calibration",
                },
            )
            lines = calls.read_text().splitlines()

            # The fake apptainer prints its arguments, then the variable the
            # script passed into the clean environment.
            self.assertEqual(lines[:3], ["run", "--cleanenv", "--bind"])
            self.assertEqual(
                lines[-6:],
                [
                    str(root / "sandbox.sif"),
                    "sandbox",
                    "--run",
                    "-i",
                    "/project/x.yaml",
                    "FOO=a b",
                ],
            )


    KEY = "secret-key"

    def fake_runtime(self, root, name="apptainer"):
        """A container runtime that records its arguments and the key it gets."""
        tools = root / "bin"
        tools.mkdir()
        fake = tools / name
        fake.write_text(
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$@" > "$CALLS"\n'
            f'echo "KEY=${{{name.upper()}ENV_API_USGS_PAT-unset}}" > "$CALLS.key"\n'
        )
        fake.chmod(0o755)
        return {"PATH": f"{tools}:/usr/bin:/bin", "CALLS": str(root / "calls")}

    def test_worker_script_passes_the_usgs_key_without_showing_it(self):
        for name in ("apptainer", "singularity"):
            for key in (self.KEY, None):
                with self.subTest(name=name, key=key), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve()
                    environment = self.fake_runtime(root, name)
                    given = {"API_USGS_PAT": key} if key else {}
                    with patch.dict(os.environ, given):
                        path = launcher.write_slurm_worker_script(self.make_context(root))
                    result = subprocess.run(
                        ["bash", str(path)], check=True, capture_output=True, text=True,
                        env={**environment, **given, "SANDBOX_FILE": "/x.yaml", "SANDBOX_STAGE": "calibration"},
                    )
                    self.assertEqual((root / "calls.key").read_text(), f"KEY={key or 'unset'}\n")
                    for text in (path.read_text(), result.stdout, result.stderr, (root / "calls").read_text()):
                        self.assertNotIn(self.KEY, text)

    def test_direct_runs_pass_the_usgs_key_without_showing_it(self):
        for where in ("environment", "profile", None):
            with self.subTest(where=where), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                environment = self.fake_runtime(root)
                context = self.make_context(root)
                if where == "environment":
                    environment["API_USGS_PAT"] = self.KEY
                elif where == "profile":
                    context.environment_script = root / "profile.sh"
                    context.environment_script.write_text(f'export API_USGS_PAT="{self.KEY}"\n')
                with patch.dict(os.environ, environment):
                    command = launcher.command_with_launcher_environment(
                        context, launcher.sandbox_command(context, ["--conf", "-i", "a b.yaml"])
                    )
                self.assertNotIn(self.KEY, " ".join(command))
                subprocess.run(command, check=True, env=environment)
                self.assertEqual((root / "calls.key").read_text(), f"KEY={self.KEY if where else 'unset'}\n")
                self.assertEqual((root / "calls").read_text().splitlines()[-4:], ["sandbox", "--conf", "-i", "a b.yaml"])

    def test_runs_on_the_host_are_not_wrapped_for_the_key(self):
        with patch.dict(os.environ, {"API_USGS_PAT": self.KEY}):
            command = launcher.command_with_launcher_environment(SimpleNamespace(), ["sandbox", "--conf"])
        self.assertEqual(command, ["sandbox", "--conf"])

    def test_worker_script_passes_the_jobs_temporary_folder(self):
        """outputs.local_routing_output needs TMPDIR, which --cleanenv drops."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            job_tmp = root / "job 42"
            job_tmp.mkdir()
            context = self.make_context(root)
            # The folder is the job's, not that of the process writing the script.
            with patch.dict(os.environ, {"TMPDIR": str(root / "extra")}):
                path = launcher.write_slurm_worker_script(context)
            self.assertNotIn(f"TMPDIR={root}", path.read_text())
            tools = root / "bin"
            tools.mkdir()
            fake = tools / "apptainer"
            fake.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$CALLS"\n')
            fake.chmod(0o755)
            calls = root / "calls.txt"
            image_and_run = [
                str(root / "sandbox.sif"), "sandbox", "--run", "-i", "/project/x.yaml",
            ]
            passed = ["--env", f"TMPDIR={job_tmp}", "--bind", str(job_tmp)]
            for value, expected in (
                (str(job_tmp), passed),
                (str(root / "missing"), []),
                (None, []),
            ):
                with self.subTest(TMPDIR=value):
                    env = {
                        "PATH": f"{tools}:/usr/bin:/bin",
                        "CALLS": str(calls),
                        "SANDBOX_FILE": "/project/x.yaml",
                        "SANDBOX_STAGE": "calibration",
                    }
                    if value is not None:
                        env["TMPDIR"] = value
                    subprocess.run(
                        ["bash", str(path)], check=True, capture_output=True, env=env
                    )
                    lines = calls.read_text().splitlines()

                    self.assertEqual(lines[-5:], image_and_run)
                    self.assertEqual(lines[-9:-5] if expected else [], expected)
                    self.assertEqual(
                        any("TMPDIR" in line for line in lines), bool(expected)
                    )


if __name__ == "__main__":
    unittest.main()
