import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from sandbox_workflow import pyarrow_exit

REPO = Path(__file__).resolve().parents[1]


def fake_pyarrow_fs(*, shuts_down_s3_itself=False, with_s3=True):
    """A stand-in for pyarrow.fs: 11 or older by default, 12+ if asked."""
    fs = types.ModuleType("pyarrow.fs")
    if with_s3:
        fs.finalize_s3 = MagicMock()
    if shuts_down_s3_itself:
        fs.ensure_s3_initialized = MagicMock()
    return fs


def run_hook_with(fs):
    with patch.dict(sys.modules):
        if fs is None:
            sys.modules.pop("pyarrow.fs", None)
        else:
            sys.modules["pyarrow.fs"] = fs
        pyarrow_exit.shut_down_pyarrow_s3()


class TestShutDownPyarrowS3(unittest.TestCase):
    def test_pyarrow_11_s3_client_is_shut_down(self):
        fs = fake_pyarrow_fs()
        run_hook_with(fs)
        fs.finalize_s3.assert_called_once_with()

    def test_pyarrow_12_or_later_is_left_to_shut_down_s3_itself(self):
        fs = fake_pyarrow_fs(shuts_down_s3_itself=True)
        run_hook_with(fs)
        fs.finalize_s3.assert_not_called()

    def test_nothing_happens_when_pyarrow_fs_was_never_imported(self):
        run_hook_with(None)

    def test_pyarrow_built_without_s3_is_left_alone(self):
        run_hook_with(fake_pyarrow_fs(with_s3=False))

    def test_a_failed_shutdown_does_not_stop_python_from_exiting(self):
        fs = fake_pyarrow_fs()
        fs.finalize_s3.side_effect = RuntimeError("already finalized")
        run_hook_with(fs)
        fs.finalize_s3.assert_called_once_with()

    def test_hook_is_registered_only_once(self):
        with patch.object(pyarrow_exit, "_registered", False), \
                patch.object(pyarrow_exit.atexit, "register") as register:
            pyarrow_exit.register_pyarrow_s3_shutdown()
            pyarrow_exit.register_pyarrow_s3_shutdown()
        register.assert_called_once_with(pyarrow_exit.shut_down_pyarrow_s3)


@unittest.skipUnless(sys.platform.startswith("linux"), "uses glibc's MALLOC_PERTURB_")
class TestPythonExitsCleanlyAfterParquet(unittest.TestCase):
    """pyarrow 11 read freed memory at exit; MALLOC_PERTURB_ makes that crash every time."""

    def test_writing_parquet_does_not_crash_python_at_exit(self):
        try:
            import pandas  # noqa: F401
            import pyarrow  # noqa: F401
        except ImportError:
            self.skipTest("pandas and pyarrow are not installed")
        env = dict(os.environ, MALLOC_PERTURB_="165")
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(REPO / "src"), os.environ.get("PYTHONPATH")])
        )
        with tempfile.TemporaryDirectory() as tmp:
            script = (
                "import sys, sandbox_workflow, pandas as pd\n"
                "pd.DataFrame({'q': [1.0]}).to_parquet(sys.argv[1])\n"
            )
            result = subprocess.run(
                [sys.executable, "-c", script, str(Path(tmp) / "flow.parquet")],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
