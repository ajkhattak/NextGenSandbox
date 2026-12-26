from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
import yaml

from sandbox_workflow.results import main


class TestResults(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.metrics = self.root / "summary" / "metrics.parquet"
        self.streamflow = self.root / "summary" / "streamflow.parquet"
        self.folder = self.root / "pet_cfe" / "low" / "01308000"
        self.folder.mkdir(parents=True)
        self.window = {"start_time": "2017-01-02 00:00:00", "end_time": "2017-01-03 00:00:00"}

    def index(self, *entries):
        runs = [dict(gage_id="01308000", status="completed", evaluation_time=self.window) | entry
                for entry in entries]
        (self.folder / "run_index.yml").write_text(yaml.safe_dump({"runs": runs}))

    def export(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return main([str(self.root)])

    def flows(self, worker, suffix, values):
        folder = worker / "output_sim_obs"
        folder.mkdir()
        index = pd.MultiIndex.from_product(
            [pd.date_range("2017-01-01", periods=3), ["streamflow", "temperature"]],
            names=["value_time", "variable"],
        )
        pd.DataFrame({
            "obs_flow": [0, 99, 1, 99, 2, 99],
            "sim_flow": [0, 99, values[0], 99, values[1], 99],
        }, index=index).to_parquet(folder / f"sim_obs_{suffix}.parquet")

    def test_restart_and_named_validation_use_index_not_directory_age(self):
        worker = self.folder / "old_worker"
        worker.mkdir()
        (worker / "best_params.txt").write_text("8\n2\n0.3\n")
        scores = ["kling_gupta_efficiency", "nash_sutcliffe_efficiency"]
        pd.DataFrame({2: [0.7, 0.6], 8: [0.2, 0.1]}, index=scores).to_parquet(worker / "metrics.parquet")
        self.flows(worker, 2, [0.8, 2.1])
        valid = self.folder / "valid_worker"
        valid.mkdir()
        pd.DataFrame({"validation": [0.5]}, index=scores[:1]).to_parquet(valid / "metrics.parquet")
        self.flows(valid, "validation", [0.4, 2.3])
        self.index(
            dict(task_type="validation", name="stale", worker_dirs=["stale_worker"]),
            dict(task_type="restart", state_file="/work/old_worker/state.parquet", worker_dirs=[]),
            dict(task_type="validation", name="WY2017", worker_dirs=["/work/valid_worker"]),
            dict(task_type="validation", name="WY2017", status="failed", worker_dirs=[]),
        )
        self.assertEqual(self.export(), 0)
        table = pd.read_parquet(self.metrics)
        self.assertEqual(table.gage_id.tolist(), ["01308000", "01308000"])
        self.assertEqual(table.formulation.tolist(), ["pet_cfe", "pet_cfe"])
        self.assertEqual(table.scenario.tolist(), ["low", "low"])
        self.assertEqual(table.period.tolist(), ["calibration", "validation"])
        self.assertEqual(table.period_name.tolist(), ["calibration", "WY2017"])
        self.assertEqual(table.best_iteration.tolist(), [2, 2])
        self.assertEqual(table.kling_gupta_efficiency.tolist(), [0.7, 0.5])
        self.assertTrue(pd.isna(table.nash_sutcliffe_efficiency[1]))
        self.assertNotIn("sim_flow", table.columns)
        flows = pd.read_parquet(self.streamflow)
        self.assertNotIn("kling_gupta_efficiency", flows.columns)
        self.assertEqual(flows.period_name.tolist(), ["calibration"] * 2 + ["WY2017"] * 2)
        self.assertEqual(flows.best_iteration.tolist(), [2] * 4)
        self.assertEqual(flows.value_time.tolist(), list(pd.date_range("2017-01-02", periods=2)) * 2)
        self.assertEqual(flows.obs_flow.tolist(), [1, 2, 1, 2])
        self.assertEqual(flows.sim_flow.tolist(), [0.8, 2.1, 0.4, 2.3])

    def test_pso_uses_global_best_and_failed_export_keeps_previous_summary(self):
        best = self.folder / "pso_global_best"
        best.mkdir()
        (best / "best_params.txt").write_text("50\nglobal_best\n0.2\n")
        (self.folder / "pso_progress.json").write_text('{"global_best": {"generation": 4}}')
        pd.DataFrame({4: [0.8]}, index=["kling_gupta_efficiency"]).to_parquet(best / "metrics.parquet")
        self.flows(best, "best", [0.6, 2.2])
        valid = self.folder / "valid_worker"
        valid.mkdir()
        pd.DataFrame({"validation": [0.6]}, index=["kling_gupta_efficiency"]).to_parquet(valid / "metrics.parquet")
        self.flows(valid, "validation", [1.3, 1.8])
        self.index(
            dict(task_type="calibration", state_file=str(best / "state.parquet"),
                 worker_dirs=["particle1_worker", "particle2_worker"]),
            dict(task_type="validation", name="validation", worker_dirs=[str(valid)]),
        )
        self.assertEqual(self.export(), 0)
        table = pd.read_parquet(self.metrics)
        self.assertEqual(table.kling_gupta_efficiency.tolist(), [0.8, 0.6])
        self.assertEqual(table.best_iteration.tolist(), [4, 4])
        flows = pd.read_parquet(self.streamflow)
        self.assertEqual(flows.best_iteration.tolist(), [4] * 4)
        self.assertEqual(flows.sim_flow.tolist(), [0.6, 2.2, 1.3, 1.8])
        original = [self.metrics.read_bytes(), self.streamflow.read_bytes()]
        (valid / "output_sim_obs/sim_obs_validation.parquet").unlink()
        self.assertEqual(self.export(), 1)
        self.assertEqual([self.metrics.read_bytes(), self.streamflow.read_bytes()], original)
