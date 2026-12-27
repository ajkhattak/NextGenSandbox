import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from sandbox_workflow import cli, config_schema

REPO = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO / "configs" / "sandbox_config.yaml"
REFERENCE_CONFIG = REPO / "configs" / "sandbox_config_reference.yaml"
TUTORIAL_CONFIGS = sorted((REPO / "examples" / "tutorial").glob("*/sandbox_config*.yaml"))


def ready_config(tmp: Path) -> dict:
    """Use temporary project folders for tests that modify the starter."""
    config = yaml.safe_load(DEFAULT_CONFIG.read_text())
    config["general"].update(input_dir=str(tmp / "inputs"), output_dir=str(tmp / "outputs"))
    return config


def issues(config, text=None):
    report = config_schema.validate_config(config, text=text)
    return report, {(issue.level, issue.path): issue.message for issue in report.issues}


class TestShippedConfigs(unittest.TestCase):
    def test_reference_config_needs_only_its_placeholders_replaced(self):
        _, report = config_schema.load_and_validate(REFERENCE_CONFIG)
        self.assertTrue(report.errors)
        for issue in report.errors:
            self.assertIn("replace the placeholder", issue.message, issue.format())

    def test_tutorial_configs_are_valid(self):
        # Their relative paths are taken from their folders.
        self.assertEqual(len(TUTORIAL_CONFIGS), 4)
        for path in TUTORIAL_CONFIGS:
            with self.subTest(path=str(path.relative_to(REPO))):
                _, report = config_schema.load_and_validate(path)
                self.assertEqual(report.errors, [], report.format())

    def test_default_config_is_valid_with_project_relative_folders(self):
        config, report = config_schema.load_and_validate(DEFAULT_CONFIG)
        self.assertEqual(report.errors + report.warnings, [], report.format())
        self.assertEqual(config["general"]["input_dir"], "../input")
        self.assertEqual(config["general"]["output_dir"], "../output")

    def test_json_schema_file_matches_the_models(self):
        committed = json.loads((REPO / "configs" / config_schema.SCHEMA_FILE).read_text())
        self.assertEqual(
            committed,
            config_schema.json_schema(),
            "Regenerate configs/sandbox_config.schema.json with: python -c "
            "\"from sandbox_workflow.config_schema import write_json_schema; "
            "write_json_schema('configs/sandbox_config.schema.json')\"",
        )

    def test_shipped_configs_point_editors_to_the_schema(self):
        for path in (DEFAULT_CONFIG, REFERENCE_CONFIG, *TUTORIAL_CONFIGS):
            with self.subTest(path=str(path.relative_to(REPO))):
                first = path.read_text().splitlines()[0]
                self.assertTrue(first.startswith("# yaml-language-server: $schema="))
                target = (path.parent / first.split("=", 1)[1]).resolve()
                self.assertEqual(target, REPO / "configs" / config_schema.SCHEMA_FILE)

    def test_launcher_generated_configs_are_valid(self):
        for algorithm in ("dds", "pso"):
            with self.subTest(algorithm=algorithm):
                self._check_launcher_configs(algorithm)

    def _check_launcher_configs(self, algorithm):
        from sandbox_workflow.launcher import cli as launcher

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = ready_config(root)
            project["calibration"]["optimizer"]["algorithm"] = algorithm
            ctx = SimpleNamespace(sandbox_cfg=project, output_dir=root / "outputs")
            with patch.object(launcher.subprocess, "run"):
                launcher.generate_config_files_for_gage(
                    ctx,
                    "pet_cfe",
                    {"models": "PET, CFE, T-ROUTE"},
                    "pet_cfe",
                    "01308000",
                    root / "configs",
                    root / "metadata",
                )
            paths = launcher.generated_config_paths(root / "configs", "01308000")
            for key in ("sandbox_main", "sandbox_restart", "sandbox_pso_warm_start", "sandbox_validation"):
                if key == "sandbox_pso_warm_start" and not paths[key].exists():
                    continue  # written only for the PSO optimizer
                with self.subTest(config=key):
                    _, report = config_schema.load_and_validate(paths[key])
                    self.assertEqual(report.errors, [], report.format())


class TestSchemaMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ready_config(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_misspelled_keys_get_suggestions(self):
        self.config["simulation"]["lable"] = self.config["simulation"].pop("label")
        calibration = self.config["simulation"]["time"]["calibration"]
        calibration["spinnup"] = calibration.pop("spinup")
        self.config["formulations"]["pet_cfe"]["verbosty"] = 0

        report, found = issues(self.config)

        self.assertIn("Did you mean 'label'?", found[("error", "simulation.lable")])
        self.assertIn("Did you mean 'spinup'?", found[("error", "simulation.time.calibration.spinnup")])
        self.assertIn("Did you mean 'verbosity'?", found[("error", "formulations.pet_cfe.verbosty")])
        # The suggestion already explains the missing key.
        self.assertNotIn(("error", "simulation.time.calibration.spinup"), found)

    def test_types_and_allowed_values_are_explained(self):
        self.config["forcings"]["rechunk"] = "yes please"
        self.config["calibration"]["optimizer"]["iterations"] = "400x"
        self.config["simulation"]["outputs"]["calibration"]["retention"] = "some"
        self.config["simulation"]["partitioning"]["max_procs"] = 0

        _, found = issues(self.config)

        self.assertEqual(found[("error", "forcings.rechunk")], "must be true or false (got 'yes please')")
        self.assertEqual(found[("error", "calibration.optimizer.iterations")], "must be a whole number (got '400x')")
        self.assertEqual(
            found[("error", "simulation.outputs.calibration.retention")],
            "must be one of: best, all (got 'some')",
        )
        self.assertIn("greater than 0", found[("error", "simulation.partitioning.max_procs")])

    def test_choices_follow_the_runtime_case_rules(self):
        self.config["calibration"]["optimizer"]["algorithm"] = "DDS"  # lower-cased at run time
        report, _ = issues(self.config)
        self.assertTrue(report.ok, report.format())

        self.config["general"]["resource_layout"] = "Gage"  # compared exactly at run time
        _, found = issues(self.config)
        self.assertIn(("error", "general.resource_layout"), found)

    def test_missing_required_sections_and_keys(self):
        del self.config["forcings"]
        del self.config["general"]["output_dir"]
        _, found = issues(self.config)
        self.assertEqual(found[("error", "forcings")], "is required")
        self.assertEqual(found[("error", "general.output_dir")], "is required")

    def test_gage_option_needs_its_block(self):
        self.config["general"]["gages"] = {"option": "file"}
        _, found = issues(self.config)
        self.assertIn("general.gages.file is required", found[("error", "general.gages")])

    def test_retired_keys_say_what_to_use_instead(self):
        self.config["formulation"] = "PET, CFE"
        self.config["forcings"]["time"]["start_time"] = self.config["forcings"]["time"].pop("start")
        _, found = issues(self.config)
        self.assertIn("named formulations block", found[("error", "formulation")])
        self.assertIn("use forcings.time.start", found[("error", "forcings.time.start_time")])

    def test_numeric_gage_ids(self):
        self.config["general"]["gages"]["ids"] = yaml.safe_load("[01234567, 12345678]")
        _, found = issues(self.config)
        self.assertIn("octal", found[("error", "general.gages.ids[0]")])
        self.assertIn('quote it, for example "12345678"', found[("warning", "general.gages.ids[1]")])

    def test_subsetting_block_is_optional(self):
        for block in ({}, {"subsetting": None}, {"subsetting": {"gages": "all"}}):
            with self.subTest(block=block):
                config = {key: value for key, value in self.config.items() if key != "subsetting"}
                report, _ = issues({**config, **block})
                self.assertEqual(report.errors, [], report.format())

    def test_placeholders_outside_general_are_warnings(self):
        self.config["subsetting"] = {"hydrofabric": {"gpkg_path": "<path_to>/conus.gpkg"}}
        self.config["general"]["input_dir"] = "<path_to_input_directory>"
        report, found = issues(self.config)
        self.assertIn(("warning", "subsetting.hydrofabric.gpkg_path"), found)
        self.assertIn(("error", "general.input_dir"), found)

    def test_project_folders_may_be_relative_or_start_with_a_tilde(self):
        for value in ("inputs", "./inputs", "../inputs", "~/inputs"):
            with self.subTest(value=value):
                self.config["general"]["input_dir"] = value
                self.config["general"]["output_dir"] = value.replace("inputs", "outputs")
                _, found = issues(self.config)
                self.assertNotIn(("error", "general.input_dir"), found)
                self.assertNotIn(("error", "general.output_dir"), found)

    def test_project_folders_with_variables_or_empty_are_errors(self):
        cases = {
            "$HOME/inputs": ("does not expand environment variables", os.path.expanduser("~/inputs")),
            "/data/$USER/inputs": ("does not expand environment variables", None),
            "  ": ("is empty", None),
        }
        for value, (problem, suggestion) in cases.items():
            with self.subTest(value=value):
                self.config["general"]["input_dir"] = value
                _, found = issues(self.config)
                message = found[("error", "general.input_dir")]
                self.assertIn(problem, message)
                if suggestion:
                    self.assertIn(suggestion, message)

    def test_launcher_configs_may_use_relative_project_folders(self):
        # Sandbox Launcher resolves them against its configuration file's folder.
        self.config["general"]["input_dir"] = "inputs"
        self.config["launcher"] = {"campaign_name": "x"}
        _, found = issues(self.config)
        self.assertNotIn(("error", "general.input_dir"), found)

    def test_relative_paths_are_taken_from_the_file_folder(self):
        folder = Path(self.tmp.name) / "project"
        folder.mkdir()
        self.config["general"]["input_dir"] = "inputs"
        path = folder / "config.yaml"
        path.write_text(yaml.safe_dump(self.config))
        _, report = config_schema.load_and_validate(path)
        self.assertEqual(report.errors, [], report.format())
        # The missing input folder is reported with its full path from the file's folder.
        notes = {issue.path: issue.message for issue in report.notes}
        self.assertIn(str(folder.resolve() / "inputs"), notes["general.input_dir"])

    def test_a_missing_input_folder_is_a_note(self):
        path = Path(self.tmp.name) / "config.yaml"
        path.write_text(yaml.safe_dump(self.config))
        _, report = config_schema.load_and_validate(path)
        self.assertTrue(report.ok, report.format())
        self.assertEqual([issue.path for issue in report.notes], ["general.input_dir"])
        self.assertIn("sandbox --subset creates it", report.notes[0].message)

        Path(self.config["general"]["input_dir"]).mkdir()
        _, report = config_schema.load_and_validate(path)
        self.assertEqual(report.notes, [])

    def test_old_plugin_package_name_is_a_warning(self):
        self.config["calibration"]["objective"]["function"] = "ngen_cal_plugins.objectives.kge_multi_variable"
        _, found = issues(self.config)
        self.assertIn("'sandbox_plugins.objectives.kge_multi_variable'", found[("warning", "calibration.objective.function")])

    def test_gage_placeholders_are_allowed(self):
        self.config["forcings"]["forcing_dir"] = "/data/forcing/*<gage_id>*_corrected.nc"
        report, _ = issues(self.config)
        self.assertTrue(report.ok, report.format())

    def test_unquoted_yaml_dates_are_accepted(self):
        self.config["forcings"]["time"] = yaml.safe_load("start: 2016-10-01\nend: 2020-09-30")
        report, _ = issues(self.config)
        self.assertTrue(report.ok, report.format())

    def test_invalid_dates_and_durations(self):
        self.config["forcings"]["time"]["end"] = "2020-13-45"
        self.config["simulation"]["time"]["calibration"]["spinup"] = "12 moons"
        _, found = issues(self.config)
        self.assertIn("not a valid date or time", found[("error", "forcings.time.end")])
        self.assertIn(("error", "simulation.time.calibration.spinup"), found)

    def test_unsupported_task_combinations(self):
        self.config["simulation"]["tasks"] = ["validation", "calibration"]
        _, found = issues(self.config)
        self.assertIn("[validation, calibration]", found[("error", "simulation.tasks")])

    def test_several_formulations_are_an_error(self):
        self.config["formulations"]["nom_cfe"] = {"models": "NOM, CFE, T-ROUTE"}
        _, found = issues(self.config)
        self.assertIn("sandbox-launcher", found[("error", "formulations")])

    def test_older_flat_time_keys_still_validate_with_a_warning(self):
        simulation = self.config["simulation"]
        del simulation["time"]
        simulation["calibration_time"] = {"start_time": "2016-10-01", "end_time": "2018-09-30"}
        simulation["calib_eval_time"] = {"start_time": "2017-10-01", "end_time": "2018-09-30"}
        simulation["validation_time"] = {"start_time": "2018-10-01", "end_time": "2020-09-30"}
        simulation["valid_eval_time"] = {"start_time": "2019-10-01", "end_time": "2020-09-30"}
        report, found = issues(self.config)
        self.assertTrue(report.ok, report.format())
        self.assertIn("older flat time keys", found[("warning", "simulation.calibration_time")])

    def test_messages_carry_line_numbers(self):
        text = DEFAULT_CONFIG.read_text().replace("  verbosity: 0", "  verbosty: 0")
        report = config_schema.validate_config(yaml.safe_load(text), text=text)
        issue = next(issue for issue in report.issues if issue.path.endswith("verbosty"))
        expected = next(n for n, line in enumerate(text.splitlines(), 1) if "verbosty" in line)
        self.assertEqual(issue.line, expected)

    def test_invalid_yaml_is_reported_with_its_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.yaml"
            path.write_text("general:\n  input_dir: [unclosed\n")
            _, report = config_schema.load_and_validate(path)
        self.assertIn("invalid YAML", report.errors[0].message)
        self.assertIsNotNone(report.errors[0].line)


class TestParkedBlocksAndLauncher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ready_config(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_blocks_suggest_parking_them(self):
        self.config["simulation"]["time"]["calibration_wet"] = {"start": "2013-10-01", "spinup": "12 months"}
        _, found = issues(self.config)
        message = found[("error", "simulation.time.calibration_wet")]
        self.assertIn("Did you mean 'calibration'? To keep an unused block", message)
        self.assertIn("_calibration_wet", message)

    def test_keys_starting_with_underscore_are_ignored(self):
        self.config["simulation"]["time"]["_calibration_wet"] = {"start": "2013-10-01"}
        self.config["_observations_old"] = {"streamflow": {"layout": "point"}}
        report, _ = issues(self.config)
        self.assertTrue(report.ok, report.format())

    def test_a_parked_formulation_still_counts_as_a_formulation(self):
        self.config["formulations"]["_nom_cfe"] = {"models": "NOM, CFE, T-ROUTE"}
        _, found = issues(self.config)
        self.assertIn(("error", "formulations"), found)

    def test_ignored_gage_blocks_are_notes_not_shown_before_a_run(self):
        self.config["general"]["gages"]["file"] = {"path": "gages.csv"}
        report, found = issues(self.config)
        self.assertIn(("note", "general.gages.file"), found)
        self.assertTrue(report.ok)
        self.assertEqual(report.format(include_notes=False).splitlines()[0].split(": ")[-1], "no problems found.")

    def test_retired_gpkg_pattern_and_launcher_only_keys(self):
        # A launcher file with one formulation runs with sandbox, which ignores
        # its launcher block and selection; selection alone is still reported.
        self.config["general"]["gages"]["gpkg"] = {"dir": "/data/*<gage_id>*.gpkg", "pattern": "gage_"}
        self.config["launcher"] = {"campaign_name": "x"}
        self.config["formulations"]["pet_cfe"]["selection"] = "all"
        _, found = issues(self.config)
        self.assertIn("general.gages.gpkg.dir", found[("error", "general.gages.gpkg.pattern")])
        self.assertIn("sandbox-launcher uses them", found[("note", "launcher")])
        self.assertNotIn(("error", "formulations.pet_cfe.selection"), found)

        del self.config["launcher"]
        _, found = issues(self.config)
        self.assertIn("sandbox-launcher", found[("error", "formulations.pet_cfe.selection")])

    def test_shipped_launcher_config_passes_the_launcher_check(self):
        path = REPO / "configs" / "launcher" / "launcher_config.yaml"
        text = path.read_text()
        config = yaml.safe_load(text)
        sandbox = {key: value for key, value in config.items() if key not in {"formulations", "launcher"}}
        report = config_schema.check_launcher_sandbox_config(sandbox, config["formulations"], text=text)
        self.assertEqual(report.errors, [], report.format())

    def test_launcher_stops_on_a_misspelled_key_before_any_job(self):
        from sandbox_workflow.launcher import cli as launcher

        path = Path(self.tmp.name) / "launcher_config.yaml"
        text = (REPO / "configs" / "launcher" / "launcher_config.yaml").read_text()
        # An optional key: earlier versions silently ignored the misspelling.
        self.assertIn("  rechunk:", text)
        path.write_text(text.replace("  rechunk:", "  rechunck:", 1))
        with self.assertRaisesRegex(ValueError, "Did you mean 'rechunk'"):
            launcher.load_context(path)


class TestWorkflowChecks(unittest.TestCase):
    def test_check_config_runs_the_workflow_checks_after_the_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = ready_config(Path(tmp))
            config["forcings"]["time"] = {"start": "2020-10-01", "end": "2016-09-30"}
            path = Path(tmp) / "config.yaml"
            path.write_text(yaml.safe_dump(config))
            with patch.dict("os.environ", {}, clear=False) as env:
                env.pop("NGEN_DIR", None)
                report = config_schema.check_config(path, REPO)
                self.assertNotIn("NGEN_DIR", env)
        self.assertIn("forcings.time.start_time must be less than or equal", report.errors[0].message)

    def test_check_config_passes_a_ready_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(yaml.safe_dump(ready_config(Path(tmp))))
            report = config_schema.check_config(path, REPO)
        self.assertTrue(report.ok, report.format())


class TestCommands(unittest.TestCase):
    def run_command(self, function, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = function(argv)
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_validate_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.yaml"
            good.write_text(yaml.safe_dump(ready_config(Path(tmp))))
            (Path(tmp) / "inputs").mkdir()
            bad = Path(tmp) / "bad.yaml"
            config = ready_config(Path(tmp))
            config["simulation"]["lable"] = "x"
            bad.write_text(yaml.safe_dump(config))

            code, out, _ = self.run_command(cli.run_validate, ["-i", str(good)])
            self.assertEqual(code, 0, out)
            self.assertIn("no problems found", out)

            code, out, _ = self.run_command(cli.run_validate, [str(bad), "--schema-only"])
            self.assertEqual(code, 1)
            self.assertIn("Did you mean 'label'?", out)

    def test_run_stops_before_any_step_when_the_config_has_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = ready_config(Path(tmp))
            config["forcings"]["rechunk"] = "maybe"
            path = Path(tmp) / "bad.yaml"
            path.write_text(yaml.safe_dump(config))
            with (
                patch.object(cli.sys, "argv", ["sandbox", "--conf", "-i", str(path)]),
                patch.object(cli, "check_environment_loaded"),
                patch.object(cli, "configure_runtime_environment") as runtime,
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as stop,
            ):
                cli.main()
        self.assertEqual(stop.exception.code, 1)
        runtime.assert_not_called()
        self.assertIn("sandbox validate -i", err.getvalue())

    def test_sandbox_validate_runs_from_the_main_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(yaml.safe_dump(ready_config(Path(tmp))))
            with (
                patch.object(cli.sys, "argv", ["sandbox", "validate", "--schema-only", str(path)]),
                contextlib.redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit) as stop,
            ):
                cli.main()
        self.assertEqual(stop.exception.code, 0, out.getvalue())
        self.assertIn("Checked", out.getvalue())


if __name__ == "__main__":
    unittest.main()
