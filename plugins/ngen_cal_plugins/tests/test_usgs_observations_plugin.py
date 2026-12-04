import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from hypy.hydrolocation.nwis_location import NWISLocation
from ngen.cal._hookspec import ModelHooks
from ngen.cal._plugin_system import setup_scoped_plugin_manager
from ngen.cal.ngen_hooks.observations import UsgsObservations

from ngen_cal_plugins.usgs_observations_plugin import UsgsWaterDataObservations


def fifteen_minute_cfs():
    times = pd.date_range("2020-01-01 00:00", "2020-01-01 05:45", freq="15min")
    values = [float(index) for index in range(len(times))]
    values[7] = float("nan")
    return pd.DataFrame({"value_time": times, "value": values})


class FakeService:
    def __init__(self, frame=None, error=None):
        self.frame = frame
        self.error = error
        self.calls = []

    def get(self, **query):
        self.calls.append(query)
        if self.error is not None:
            raise self.error
        return self.frame.copy()


def nexus_for(station_id="01491000"):
    return SimpleNamespace(_hydro_location=NWISLocation(station_id, "nex-1"))


class TestUsgsWaterDataObservations(unittest.TestCase):
    def test_matches_ngen_cal_builtin_provider_for_the_same_data(self):
        nexus = nexus_for()
        start = datetime(2020, 1, 1, 0)
        end = datetime(2020, 1, 1, 5)
        interval = pd.Timedelta(hours=1)

        with patch.object(NWISLocation, "get_data", return_value=fifteen_minute_cfs()):
            builtin = UsgsObservations().ngen_cal_model_observations(
                nexus, start, end, interval
            )
        service = FakeService(fifteen_minute_cfs())
        plugin = UsgsWaterDataObservations(service_factory=lambda: service)
        series = plugin.ngen_cal_model_observations(nexus, start, end, interval)

        pd.testing.assert_series_equal(series, builtin)
        self.assertEqual(
            service.calls,
            [{"sites": "01491000", "startDT": start, "endDT": end}],
        )

    def test_answers_before_ngen_cal_builtin_provider(self):
        service = FakeService(fifteen_minute_cfs())
        # The same manager ngen-cal builds for model hooks during a run.
        manager = setup_scoped_plugin_manager(ModelHooks, [UsgsObservations])
        manager.register(UsgsWaterDataObservations(service_factory=lambda: service))

        with patch.object(
            NWISLocation, "get_data", side_effect=AssertionError("legacy NWIS used")
        ):
            series = manager.hook.ngen_cal_model_observations(
                nexus=nexus_for(),
                start_time=datetime(2020, 1, 1, 0),
                end_time=datetime(2020, 1, 1, 5),
                simulation_interval=pd.Timedelta(hours=1),
            )

        self.assertEqual(series.name, "obs_flow")
        self.assertEqual(len(service.calls), 1)

    def test_defers_when_the_nexus_has_no_usgs_station(self):
        service = FakeService(fifteen_minute_cfs())
        plugin = UsgsWaterDataObservations(service_factory=lambda: service)

        result = plugin.ngen_cal_model_observations(
            SimpleNamespace(_hydro_location=None),
            datetime(2020, 1, 1),
            datetime(2020, 1, 2),
            pd.Timedelta(hours=1),
        )

        self.assertIsNone(result)
        self.assertEqual(service.calls, [])

    def test_rate_limit_failure_explains_the_api_key_and_local_files(self):
        class QuotaExhausted(Exception):
            pass

        service = FakeService(error=QuotaExhausted("429: Too many requests made."))
        plugin = UsgsWaterDataObservations(service_factory=lambda: service)

        with self.assertRaises(RuntimeError) as raised:
            plugin.ngen_cal_model_observations(
                nexus_for(), datetime(2020, 1, 1), datetime(2020, 1, 2), pd.Timedelta(hours=1)
            )

        message = str(raised.exception)
        self.assertIn("01491000", message)
        self.assertIn("API_USGS_PAT", message)
        self.assertIn("download_usgs_streamflow.py", message)

    def test_empty_response_is_an_error(self):
        empty = pd.DataFrame(columns=["value_time", "value"])
        plugin = UsgsWaterDataObservations(service_factory=lambda: FakeService(empty))

        with self.assertRaisesRegex(RuntimeError, "returned no streamflow"):
            plugin.ngen_cal_model_observations(
                nexus_for(), datetime(2020, 1, 1), datetime(2020, 1, 2), pd.Timedelta(hours=1)
            )

    def test_default_service_is_the_shared_water_data_client(self):
        from sandbox_workflow.usgs_waterdata import USGSWaterDataService

        self.assertIsInstance(UsgsWaterDataObservations()._service(), USGSWaterDataService)


if __name__ == "__main__":
    unittest.main()
