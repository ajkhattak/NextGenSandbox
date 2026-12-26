"""Running a Sandbox Launcher configuration with sandbox (src/sandbox_workflow/launcher_files.py).

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_launcher_files
"""
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import config_schema, launcher_files  # noqa: E402
from sandbox_workflow.launcher import cli as launcher_cli  # noqa: E402

EXAMPLE = REPO / "configs" / "launcher" / "launcher_config.yaml"


def example_config() -> dict:
    return yaml.safe_load(EXAMPLE.read_text())


def with_relative_paths(config: dict) -> dict:
    config = copy.deepcopy(config)
    config["general"]["gages"] = {"option": "file", "file": {"path": "gages.csv", "column": "gage_id"}}
    config["forcings"]["forcing_dir"] = "forcing/*<gage_id>*.nc"
    config["observations"] = {
        "streamflow": {
            "layout": "point",
            "path": "obs/*<gage_id>*.csv",
            "time_column": "value_time",
            "value_column": "value",
            "units": "m3/s",
        }
    }
    config["general"]["output_dir"] = "~/campaign_outputs"
    return config


class TestValidation(unittest.TestCase):
    def test_shipped_launcher_example_validates_for_sandbox(self):
        with mock.patch.dict(os.environ, {"NGEN_DIR": str(REPO / "extern" / "ngen")}):
            report = config_schema.check_config(EXAMPLE, REPO)
        self.assertEqual(report.errors, [], report.format())
        notes = [issue for issue in report.issues if issue.level == "note" and issue.path == "launcher"]
        self.assertEqual(len(notes), 1)
        self.assertIn("ignores this block and each formulation's selection", notes[0].message)

    def test_several_formulations_still_need_the_launcher(self):
        config = example_config()
        config["formulations"]["second"] = copy.deepcopy(config["formulations"]["nom_cfe_s"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "campaign.yaml"
            path.write_text(yaml.safe_dump(config, sort_keys=False))
            _, report = config_schema.load_and_validate(path)
        messages = [issue.message for issue in report.errors]
        self.assertTrue(any("exactly one named formulation" in message for message in messages), messages)

    def test_selection_without_a_launcher_block_is_still_reported(self):
        config = example_config()
        del config["launcher"]
        config["general"]["input_dir"] = "/data/inputs"
        config["general"]["output_dir"] = "/data/outputs"
        report = config_schema.validate_config(config)
        self.assertEqual([issue.path for issue in report.errors], ["formulations.nom_cfe_s.selection"])
        self.assertIn("sandbox-launcher", report.errors[0].message)

    def test_subsetting_block_may_leave_out_the_hydrofabric(self):
        config = example_config()
        del config["launcher"]
        del config["formulations"]["nom_cfe_s"]["selection"]
        config["general"]["input_dir"] = "/data/inputs"
        config["general"]["output_dir"] = "/data/outputs"
        config["subsetting"] = {}
        self.assertEqual(config_schema.validate_config(config).errors, [])


class TestLauncherTutorial(unittest.TestCase):
    """examples/tutorial/3_launcher: one campaign, with or without the container."""

    FOLDER = REPO / "examples" / "tutorial" / "3_launcher"
    CONFIG = FOLDER / "launcher_config.yaml"
    GAGES = ["02082950", "08023080", "08050840", "08070500", "08166200"]
    CONTAINER_LINES = '  # container:\n  #   image: "../../../nextgen-sandbox.sif"\n'

    def check(self, path, *, use_container=False):
        with mock.patch.dict(os.environ, {"NGEN_DIR": str(REPO / "extern" / "ngen")}):
            report = config_schema.check_config(path, REPO)
        self.assertEqual(report.errors, [], report.format())
        ctx = launcher_cli.load_context(path, use_container=use_container)
        self.assertEqual(list(ctx.map_cfg["mapping"]), self.GAGES)
        return ctx

    def test_the_configuration_validates_and_reads_the_gage_file(self):
        self.assertIsNone(self.check(self.CONFIG).container)

    def test_uncommenting_the_container_lines_uses_the_image_in_the_repository_folder(self):
        text = self.CONFIG.read_text()
        self.assertEqual(text.count(self.CONTAINER_LINES), 1)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve() / "examples" / "tutorial" / "3_launcher"
            folder.mkdir(parents=True)
            (folder / "gages.csv").write_text((self.FOLDER / "gages.csv").read_text())
            path = folder / "launcher_config.yaml"
            path.write_text(text.replace(self.CONTAINER_LINES, self.CONTAINER_LINES.replace("# ", "")))
            self.assertIsNone(self.check(path).container)
            ctx = self.check(path, use_container=True)
            self.assertEqual(Path(ctx.container.image), Path(tmp).resolve() / "nextgen-sandbox.sif")

    def test_the_inputs_cover_both_periods(self):
        config = yaml.safe_load(self.CONFIG.read_text())
        self.assertEqual(
            config["forcings"]["time"], {"start": "2015-07-01", "end": "2017-09-30 23:00:00"}
        )
        self.assertEqual(config["simulation"]["time"]["calibration"]["start"], "2015-07-01")


class TestSameReadingAsTheLauncher(unittest.TestCase):
    def test_sandbox_resolves_relative_paths_as_the_launcher_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            config = with_relative_paths(example_config())
            view = launcher_files.as_sandbox_config(config, folder)

            # What sandbox-launcher does with the same file (launcher/cli.py).
            launcher = {key: copy.deepcopy(value) for key, value in config.items() if key not in {"formulations", "launcher"}}
            launcher_cli.resolve_project_paths(launcher, folder)
            launcher_cli.absolutize_launcher_resource_paths(launcher, folder)

            for key in ("input_dir", "output_dir"):
                self.assertEqual(view["general"][key], launcher["general"][key])
            self.assertEqual(view["forcings"]["forcing_dir"], launcher["forcings"]["forcing_dir"])
            self.assertEqual(view["observations"]["streamflow"]["path"], launcher["observations"]["streamflow"]["path"])
            self.assertEqual(
                view["general"]["gages"]["file"]["path"],
                str(launcher_cli.resolve_path(folder, "gages.csv")),  # load_launcher_gages
            )
            self.assertEqual(view["general"]["output_dir"], str(Path("~/campaign_outputs").expanduser().resolve()))
            self.assertEqual(view["general"]["input_dir"], str((folder / "inputs").resolve()))

    def test_launcher_settings_are_left_out_and_the_rest_kept(self):
        config = example_config()
        view = launcher_files.as_sandbox_config(config, Path("/campaign"))
        self.assertNotIn("launcher", view)
        self.assertNotIn("selection", view["formulations"]["nom_cfe_s"])
        self.assertEqual(view["simulation"], config["simulation"])
        self.assertIn("launcher", config)  # the loaded file is not changed

    def test_other_configurations_get_the_same_paths(self):
        config = {"general": {"input_dir": "relative"}}
        view = launcher_files.as_sandbox_config(config, Path("/x"))
        self.assertEqual(view["general"]["input_dir"], str(Path("/x/relative").resolve()))
        self.assertEqual(config["general"]["input_dir"], "relative")  # the loaded file is not changed


class TestDerivedFile(unittest.TestCase):
    def test_sandbox_writes_the_launcher_files_settings_next_to_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "launcher_dds.yaml"
            path.write_text(EXAMPLE.read_text())
            derived = launcher_files.sandbox_config_file(path)
            self.assertEqual(derived, Path(tmp) / ".launcher_dds.sandbox.yaml")
            text = derived.read_text()
            self.assertTrue(text.startswith("# Written by sandbox from launcher_dds.yaml"))
            config = yaml.safe_load(text)
            self.assertNotIn("launcher", config)
            self.assertEqual(config["general"]["input_dir"], str((Path(tmp) / "inputs").resolve()))
            self.assertEqual(config["general"]["gages"]["ids"], ["08070500"])  # still a quoted ID
            self.assertEqual(config_schema.validate_config(config, path=derived).errors, [])

    def test_a_sandbox_configuration_with_full_paths_is_used_as_it_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "my_project.yaml"
            config = yaml.safe_load((REPO / "configs" / "sandbox_config.yaml").read_text())
            config["general"]["input_dir"] = str(Path(tmp) / "input")
            config["general"]["output_dir"] = str(Path(tmp) / "output")
            path.write_text(yaml.safe_dump(config, sort_keys=False))
            self.assertEqual(launcher_files.sandbox_config_file(path), path)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["my_project.yaml"])

    def test_a_sandbox_configuration_with_relative_paths_is_written_with_full_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            path = folder / "my_project.yaml"
            config = yaml.safe_load((REPO / "examples" / "tutorial" / "2_online" / "sandbox_config.yaml").read_text())
            path.write_text(yaml.safe_dump(config, sort_keys=False))
            derived = launcher_files.sandbox_config_file(path)
            self.assertEqual(derived, folder / ".my_project.sandbox.yaml")
            text = derived.read_text()
            self.assertTrue(text.startswith("# Written by sandbox from my_project.yaml"))
            written = yaml.safe_load(text)
            self.assertEqual(written["general"]["input_dir"], str(folder / "input"))
            self.assertEqual(written["general"]["output_dir"], str(folder / "output"))
            self.assertEqual(written["general"]["gages"]["ids"], ["01308000"])  # still a quoted ID
            self.assertEqual(config_schema.validate_config(written, path=derived).errors, [])


if __name__ == "__main__":
    unittest.main()
