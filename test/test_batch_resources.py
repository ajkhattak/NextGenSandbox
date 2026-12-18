import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from sandbox_workflow import batch
from sandbox_workflow.batch import (
    duplicate_gages,
    load_status,
    pending_gages,
    run_batch,
    save_status,
    set_gage_status,
    subset_domain_warning,
)


class TestParallelResourceBatch(unittest.TestCase):
    def test_duplicate_gages_are_reported_once_in_sorted_order(self):
        self.assertEqual(
            duplicate_gages(
                ["03366500", "01109403", "03366500", "01109403", "02299950"]
            ),
            ["01109403", "03366500"],
        )

    def test_unique_gages_are_accepted(self):
        self.assertEqual(
            duplicate_gages(["01109403", "02299950", "03366500"]),
            [],
        )

    def test_large_local_subset_without_domain_warns(self):
        config = {
            "general": {"gages": {"option": "ids"}},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg"}},
        }

        warning = subset_domain_warning(config, "subset", 170)

        self.assertIsNotNone(warning)
        self.assertIn("all 170 selected gages", warning)

    def test_configured_subset_domain_does_not_warn(self):
        config = {
            "general": {"domain": "conus", "gages": {"option": "ids"}},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg"}},
        }

        self.assertIsNone(subset_domain_warning(config, "subset", 170))

    def test_forcing_batch_does_not_use_subset_domain_warning(self):
        config = {
            "general": {"gages": {"option": "ids"}},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg"}},
        }

        self.assertIsNone(subset_domain_warning(config, "forc", 170))

    def test_resume_skips_only_successful_gages_for_selected_step(self):
        status = {"version": 1, "subset": {}, "forcing": {}}
        set_gage_status(status, "subset", "01109403", "success")
        set_gage_status(status, "subset", "02299950", "failed")
        set_gage_status(status, "forc", "02299950", "success")

        pending, completed = pending_gages(
            status,
            "subset",
            ["01109403", "02299950", "03366500"],
            resume=True,
        )

        self.assertEqual(completed, ["01109403"])
        self.assertEqual(pending, ["02299950", "03366500"])

    def test_status_file_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sandbox_status.json"
            status = load_status(path)
            set_gage_status(status, "forc", "01109403", "success")
            save_status(path, status)

            loaded = load_status(path)

        self.assertEqual(loaded["forcing"]["01109403"]["status"], "success")



class TestRunBatch(unittest.TestCase):
    """sandbox --forc --jobs N runs one sandbox command per gage."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "sandbox_config.yaml"
        self.config.write_text(
            yaml.safe_dump(
                {
                    "general": {
                        "input_dir": str(self.root / "inputs"),
                        "output_dir": str(self.root / "outputs"),
                        "gages": {"option": "ids", "ids": ["01000001", "01000002", "01000003"]},
                    },
                    "forcings": {"gages": "all"},
                }
            )
        )
        self.commands = []
        self.environments = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake_run(self, failing=()):
        def run(command, stdout, stderr, env):
            self.commands.append(command)
            self.environments.append(env)
            return subprocess.CompletedProcess(command, 1 if command[-1] in failing else 0)
        return run

    def run_batch(self, failing=(), **options):
        output = io.StringIO()
        with (
            patch.object(batch.shutil, "which", return_value="/usr/bin/sandbox"),
            patch.object(batch.subprocess, "run", side_effect=self.fake_run(failing)),
            patch.dict(os.environ, {}, clear=False),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            os.environ.pop("SLURM_CPUS_PER_TASK", None)
            code = run_batch("forc", self.config, 2, log_dir=self.root / "logs", **options)
        return code, output.getvalue()

    def test_runs_every_gage_and_records_the_result(self):
        code, output = self.run_batch(failing={"01000002"})

        self.assertEqual(code, 1, output)
        self.assertEqual(
            sorted(command[-1] for command in self.commands),
            ["01000001", "01000002", "01000003"],
        )
        self.assertEqual(
            self.commands[0][:4], ["sandbox", "--forc", "-i", str(self.config.resolve())]
        )
        status = load_status(self.root / "inputs" / "sandbox_status.json")["forcing"]
        self.assertEqual(status["01000001"]["status"], "success")
        self.assertEqual(status["01000002"]["status"], "failed")
        self.assertEqual(
            sorted((self.root / "logs" / "success_gages.txt").read_text().split()),
            ["01000001", "01000003"],
        )

    def test_gages_skip_the_internet_check_that_the_batch_already_ran(self):
        self.run_batch()
        self.assertTrue(all(env["SANDBOX_SKIP_NETWORK_CHECK"] == "1" for env in self.environments))

    def test_resume_runs_only_gages_that_did_not_succeed(self):
        self.run_batch(failing={"01000002"})
        self.commands.clear()

        code, output = self.run_batch(resume=True)

        self.assertEqual(code, 0, output)
        self.assertEqual([command[-1] for command in self.commands], ["01000002"])

    def test_jobs_may_not_exceed_the_slurm_allocation(self):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"SLURM_CPUS_PER_TASK": "1"}),
            contextlib.redirect_stderr(output),
        ):
            code = run_batch("forc", self.config, 2, log_dir=self.root / "logs")
        self.assertEqual(code, 2)
        self.assertIn("SLURM_CPUS_PER_TASK=1", output.getvalue())


if __name__ == "__main__":
    unittest.main()
