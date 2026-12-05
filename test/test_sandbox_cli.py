import io
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stderr
from unittest.mock import patch

from sandbox_workflow import cli as sandbox


class TestSandboxCommandLine(unittest.TestCase):
    def test_missing_config_file_exits_with_command_line_error(self):
        missing_config = "/tmp/nextgensandbox-missing-config.yaml"
        stderr = io.StringIO()

        with patch.object(
            sys,
            "argv",
            ["sandbox", "--conf", "-i", missing_config],
        ), redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            sandbox.main()

        self.assertEqual(raised.exception.code, 2)
        self.assertIn(
            f"Sandbox config file does not exist: {missing_config}",
            stderr.getvalue(),
        )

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
            with (
                patch.object(sys, "argv", ["sandbox", "--subset", "-i", str(config), "--jobs", "3", "--resume"]),
                patch.object(sandbox, "check_config_before_run") as checked,
                patch.object(sandbox.batch, "run_batch", return_value=0) as run_batch,
                self.assertRaises(SystemExit) as raised,
            ):
                sandbox.main()
        self.assertEqual(raised.exception.code, 0)
        checked.assert_called_once()
        run_batch.assert_called_once_with(
            "subset", config.resolve(), 3, log_dir=None, resume=True, allow_oversubscribe=False
        )


if __name__ == "__main__":
    unittest.main()
