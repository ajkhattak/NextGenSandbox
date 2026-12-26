"""sandbox download usgs_streamflow (src/sandbox_workflow/streamflow_download.py).

Nothing is downloaded: the script's command is recorded instead of run.

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_streamflow_download
"""
import contextlib
import copy
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import cli, streamflow_download  # noqa: E402

TUTORIAL = REPO / "examples" / "tutorial" / "3_launcher" / "launcher_config.yaml"
GAGES = ("02082950", "08023080", "08050840", "08070500", "08166200")


def script_arguments(command):
    """The recorded command, read by the script's own argument parser."""
    spec = importlib.util.spec_from_file_location("streamflow_script", command[1])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with mock.patch.object(sys, "argv", command[1:]):
        return module.parse_args()


class StreamflowDownloadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        (self.folder / "gages.csv").write_text((TUTORIAL.parent / "gages.csv").read_text())
        self.config = yaml.safe_load(TUTORIAL.read_text())

    def write(self, config=None, name="campaign.yaml"):
        path = self.folder / name
        path.write_text(yaml.safe_dump(config or self.config, sort_keys=False))
        return path

    def run_command(self, *options, answer="y", tty=True, returncode=0, reachable=None):
        """Run sandbox download usgs_streamflow; returns (exit code, output, script command)."""
        output = io.StringIO()
        with (
            mock.patch.object(streamflow_download.subprocess, "run") as run,
            mock.patch.object(streamflow_download.network_check, "unreachable_reason", return_value=reachable),
            mock.patch.object(streamflow_download.sys, "stdin", SimpleNamespace(isatty=lambda: tty)),
            mock.patch("builtins.input", return_value=answer) as ask,
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            run.return_value = SimpleNamespace(returncode=returncode)
            code = cli.run_download(["usgs_streamflow", *options])
        self.asked = ask.called
        command = run.call_args.args[0] if run.called else None
        return code, output.getvalue(), command


class TestPlan(StreamflowDownloadTest):
    def test_tutorial_campaign(self):
        plan = streamflow_download.load_plan(TUTORIAL)
        self.assertEqual(plan.gage_ids, GAGES)
        self.assertEqual((plan.start, plan.end), ("2015-07-01 00:00:00", "2017-09-30 23:00:00"))
        self.assertEqual(plan.output_dir, TUTORIAL.parent / "observations" / "streamflow")
        self.assertEqual([name for name, _, _ in plan.periods], ["calibration", "validation"])

    def test_the_period_follows_the_tasks(self):
        self.config["simulation"]["tasks"] = ["validation"]
        plan = streamflow_download.load_plan(self.write())
        self.assertEqual((plan.start, plan.end), ("2016-07-01 00:00:00", "2017-09-30 23:00:00"))

        self.config["simulation"]["tasks"] = ["control"]
        self.config["simulation"]["time"] = {
            "control": {"start": "2010-01-01", "spinup": "1 year", "end": "2012-12-31 23:00:00"}
        }
        plan = streamflow_download.load_plan(self.write())
        self.assertEqual((plan.start, plan.end), ("2010-01-01 00:00:00", "2012-12-31 23:00:00"))

    def test_a_validation_before_calibration_sets_the_start(self):
        self.config["simulation"]["time"]["validations"][0]["start"] = "2005-10-01"
        plan = streamflow_download.load_plan(self.write())
        self.assertEqual((plan.start, plan.end), ("2005-10-01 00:00:00", "2016-09-30 23:00:00"))

    def test_calibration_scenarios_use_their_own_period(self):
        del self.config["simulation"]["time"]["calibration"]
        self.config["launcher"]["calibration_scenarios"] = {
            "period": {"start": "2000-10-01", "end": "2014-09-30 23:00:00", "spinup": "1 year"},
            "full_period": True,
        }
        plan = streamflow_download.load_plan(self.write())
        self.assertEqual((plan.start, plan.end), ("2000-10-01 00:00:00", "2017-09-30 23:00:00"))

    def test_only_the_gages_the_simulation_runs(self):
        self.config["simulation"]["gages"] = ["08050840"]
        plan = streamflow_download.load_plan(self.write())
        self.assertEqual(plan.gage_ids, ("08050840",))
        self.assertEqual(plan.gage_source, ("--gages", "08050840"))

    def test_a_campaign_with_several_formulations(self):
        self.config["formulations"]["second"] = copy.deepcopy(self.config["formulations"]["pet_cfe"])
        self.assertEqual(streamflow_download.load_plan(self.write()).gage_ids, GAGES)

    def test_settings_that_cannot_be_used_are_explained(self):
        streamflow = self.config["observations"]["streamflow"]
        cases = {
            "observations.streamflow is not set": {},
            "in its folder": {**streamflow, "path": "obs/<gage_id>/flow.csv"},
            "would not find the downloaded file": {**streamflow, "path": "obs/<gage_id>.csv"},
            "time_column: time (the files have value_time)": {**streamflow, "time_column": "time"},
        }
        for message, settings in cases.items():
            with self.subTest(message=message):
                self.config["observations"] = {"streamflow": settings} if settings else {}
                code, output, command = self.run_command("-i", str(self.write()))
                self.assertEqual((code, command, self.asked), (1, None, False))
                self.assertIn(message, output)


class TestCommand(StreamflowDownloadTest):
    def test_shows_the_settings_asks_and_runs_the_script(self):
        path = self.write()
        code, output, command = self.run_command("-i", str(path), "--jobs", "3")
        self.assertEqual(code, 0)
        self.assertTrue(self.asked)
        for text in (
            "5 (02082950, 08023080, 08050840, 08070500, 08166200)",
            "Start         : 2015-07-01 00:00:00 UTC",
            "End           : 2017-09-30 23:00:00 UTC",
            f"Output folder : {self.folder}/observations/streamflow",
        ):
            self.assertIn(text, output)
        self.assertEqual(command[1], str(REPO / "utils" / "python" / "download_usgs_streamflow.py"))
        args = script_arguments(command)
        self.assertEqual(tuple(args.gages), GAGES)
        self.assertEqual((args.start, args.end), ("2015-07-01 00:00:00", "2017-09-30 23:00:00"))
        self.assertEqual(args.output_dir, self.folder / "observations" / "streamflow")
        self.assertEqual((args.workers, args.skip_existing, args.time_series_ids), (3, False, []))

    def test_any_other_answer_downloads_nothing_and_shows_the_script(self):
        for answer in ("", "n", "maybe"):
            with self.subTest(answer=answer):
                code, output, command = self.run_command("-i", str(self.write()), answer=answer)
                self.assertEqual((code, command), (1, None))
                self.assertIn("Nothing was downloaded", output)
                self.assertIn(f"--gages-file {self.folder}/gages.csv --id-column STAID", output)

    def test_without_a_terminal_it_needs_yes(self):
        code, output, command = self.run_command("-i", str(self.write()), tty=False)
        self.assertEqual((code, command, self.asked), (1, None, False))
        self.assertIn("add --yes", output)
        code, output, command = self.run_command("-i", str(self.write()), "--yes", tty=False)
        self.assertEqual((code, self.asked), (0, False))
        self.assertIn("Output folder", output)
        self.assertIsNotNone(command)

    def test_existing_files_are_reported(self):
        folder = self.folder / "observations" / "streamflow"
        folder.mkdir(parents=True)
        (folder / "gage_08050840_hourly_streamflow.csv").write_text("value_time,value\n")
        _, output, _ = self.run_command("-i", str(self.write()))
        self.assertIn("1 gage(s), replaced; add --skip-existing", output)
        _, output, command = self.run_command(
            "-i", str(self.write()), "--skip-existing", "--time-series-id", "abc"
        )
        self.assertIn("1 gage(s), kept", output)
        args = script_arguments(command)
        self.assertEqual((args.skip_existing, args.time_series_ids, args.workers), (True, ["abc"], 2))

    def test_failures_set_the_exit_code(self):
        self.assertEqual(self.run_command("-i", str(self.write()), returncode=1)[0], 1)
        with mock.patch.dict(os.environ, {"SANDBOX_SKIP_NETWORK_CHECK": ""}):
            code, output, command = self.run_command("-i", str(self.write()), reachable="timed out")
        self.assertEqual((code, command), (1, None))
        self.assertIn("use a login node", output)
        code, output, _ = self.run_command("-i", str(self.folder / "missing.yaml"))
        self.assertEqual(code, 1)
        self.assertIn("Configuration file not found", output)

    def test_wrong_options(self):
        for argv in (
            ["usgs_streamflow"],
            ["usgs_streamflow", "-i", "x.yaml", "--jobs", "5"],
            ["usgs_streamflow", "--list"],
            ["hydrofabric", "-i", "x.yaml"],
            ["all", "--yes"],
        ):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    cli.run_download(argv)
                self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
