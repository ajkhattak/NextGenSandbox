import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from hypy.hydrolocation.nwis_location import NWISLocation
from ngen.cal._hookspec import ModelHooks
from ngen.cal._plugin_system import setup_scoped_plugin_manager
from ngen.cal.ngen_hooks.observations import UsgsObservations

from sandbox_plugins.usgs_observations_plugin import UsgsWaterDataObservations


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
    def test_averages_the_readings_of_the_hour_before_each_step(self):
        times = pd.date_range("2019-12-31 23:00", "2020-01-01 03:00", freq="15min")
        frame = pd.DataFrame({"value_time": times, "value": [float(index) for index in range(len(times))]})
        frame.loc[5, "value"] = float("nan")  # 00:15: the other three are averaged
        frame = frame.drop(index=range(8, 12))  # no readings from 01:00 to 01:45
        service = FakeService(frame)
        plugin = UsgsWaterDataObservations(service_factory=lambda: service)
        start, end = datetime(2020, 1, 1, 0), datetime(2020, 1, 1, 3)

        series = plugin.ngen_cal_model_observations(nexus_for(), start, end, pd.Timedelta(hours=1))

        self.assertEqual(
            service.calls,
            [{"sites": "01491000", "startDT": datetime(2019, 12, 31, 23), "endDT": end}],
        )
        self.assertEqual(series.name, "obs_flow")
        self.assertEqual(list(series.index), list(pd.date_range(start, end, freq="h")))
        cfs = (series / plugin.CFS_TO_CMS).tolist()
        self.assertAlmostEqual(cfs[0], (0 + 1 + 2 + 3) / 4)
        self.assertAlmostEqual(cfs[1], (4 + 6 + 7) / 3)
        self.assertTrue(pd.isna(cfs[2]))
        self.assertAlmostEqual(cfs[3], (12 + 13 + 14 + 15) / 4)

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

    def test_overlapping_series_resample_using_the_primary_one(self):
        # USGS returned two series at the same times; resampling them together
        # failed with "cannot reindex on an axis with duplicate labels".
        from sandbox_workflow.usgs_waterdata import USGSWaterDataService

        times = pd.date_range("2020-01-01 00:00", "2020-01-01 02:45", freq="15min", tz="UTC")
        frame = pd.DataFrame(
            {
                "time_series_id": ["ts-a"] * len(times) + ["ts-b"] * len(times),
                "time": list(times) * 2,
                "value": [10.0] * len(times) + [99.0] * len(times),
                "unit_of_measure": ["ft^3/s"] * (2 * len(times)),
            }
        )
        metadata = pd.DataFrame({"time_series_id": ["ts-a", "ts-b"], "primary": ["Primary", None]})
        service = USGSWaterDataService(
            fetch=lambda **_query: frame, fetch_metadata=lambda **_query: metadata
        )
        plugin = UsgsWaterDataObservations(service_factory=lambda: service)

        series = plugin.ngen_cal_model_observations(
            nexus_for(), datetime(2020, 1, 1, 1), datetime(2020, 1, 1, 3), pd.Timedelta(hours=1)
        )

        self.assertEqual(series.tolist(), [10.0 * plugin.CFS_TO_CMS] * 3)

    def test_unresolved_overlapping_series_explain_how_to_choose_one(self):
        from sandbox_workflow.usgs_waterdata import SeriesSelectionError

        error = SeriesSelectionError(
            "01491000",
            "USGS marks more than one of them as primary (reviewed and approved)",
            [
                {
                    "id": "ts-a",
                    "primary": True,
                    "description": "",
                    "sublocation": "",
                    "first": pd.Timestamp("2020-01-01", tz="UTC"),
                    "last": pd.Timestamp("2020-01-02", tz="UTC"),
                }
            ],
        )
        plugin = UsgsWaterDataObservations(service_factory=lambda: FakeService(error=error))

        with self.assertRaises(RuntimeError) as raised:
            plugin.ngen_cal_model_observations(
                nexus_for(), datetime(2020, 1, 1), datetime(2020, 1, 2), pd.Timedelta(hours=1)
            )

        message = str(raised.exception)
        self.assertIn("ts-a: primary", message)
        self.assertIn("--gages 01491000 --time-series-id <ID>", message)
        self.assertIn('--start "2020-01-01 00:00:00"', message)
        self.assertIn("Gages With Several Discharge Series", message)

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
