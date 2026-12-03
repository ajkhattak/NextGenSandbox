from pathlib import Path
import tempfile
import unittest

import pandas as pd

import ngen_cal_plugins.read_obs_nonhourly_plugin as plugin_module
from ngen_cal_plugins.read_obs_nonhourly_plugin import ReadObservedData


class TestReadObservedDataNonHourly(unittest.TestCase):
    def test_model_output_averages_simulation_to_observation_window(self):
        plugin = ReadObservedData()
        plugin.window = 24
        observation_index = pd.date_range("2020-01-01", periods=2, freq="D")
        plugin.proxy.set_proxy(pd.Series([1.0, 2.0], index=observation_index))
        simulation = pd.Series(
            [1.0] * 24 + [3.0] * 24,
            index=pd.date_range("2020-01-01", periods=48, freq="h"),
        )

        wrapper = plugin.ngen_cal_model_output(nexus=None)
        next(wrapper)
        with self.assertRaises(StopIteration) as finished:
            wrapper.send(simulation)

        daily = finished.exception.value
        self.assertEqual(daily.name, "sim_flow")
        self.assertEqual(list(daily.index), list(observation_index))
        self.assertEqual(daily.tolist(), [1.0, 3.0])

    def test_finish_creates_output_directory_and_writes_csv(self):
        index = pd.date_range("2020-01-01", periods=2, freq="D")
        previous = (
            plugin_module._workdir,
            plugin_module.ds_sim_test,
            plugin_module.ds_obs_test,
        )
        self.addCleanup(
            lambda: setattr(plugin_module, "_workdir", previous[0])
            or setattr(plugin_module, "ds_sim_test", previous[1])
            or setattr(plugin_module, "ds_obs_test", previous[2])
        )

        with tempfile.TemporaryDirectory() as tmp:
            plugin_module._workdir = Path(tmp)
            plugin_module.ds_sim_test = pd.Series([1.0, 2.0], index=index, name="sim_flow")
            plugin_module.ds_obs_test = pd.Series([1.5, 2.5], index=index, name="obs_flow")

            ReadObservedData.ngen_cal_finish(RuntimeError("calibration stopped"))

            output = Path(tmp) / "output_sim_obs" / "sim_obs_validation.csv"
            self.assertTrue(output.is_file())
            written = pd.read_csv(output)
            self.assertEqual(list(written.columns[-2:]), ["sim_flow", "obs_flow"])


if __name__ == "__main__":
    unittest.main()
