import argparse
import importlib.util
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd


def load_downloader_module():
    path = (
        Path(__file__).resolve().parents[1]
        / "utils/python/download_usgs_streamflow.py"
    )
    spec = importlib.util.spec_from_file_location(
        "download_usgs_streamflow",
        path,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


downloader = load_downloader_module()


class TestDownloadUsgsStreamflow(unittest.TestCase):
    def test_csv_gage_ids_preserve_leading_zeros_and_remove_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gages.csv"
            path.write_text(
                "gage_id,group_name\n"
                "01109403,humid\n"
                "08070500,dry\n"
                "01109403,benchmark\n"
            )

            self.assertEqual(
                downloader.get_gage_ids_from_csv(path),
                ["01109403", "08070500"],
            )

    def test_csv_requires_configured_id_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gages.csv"
            path.write_text("site_id\n01109403\n")

            with self.assertRaisesRegex(ValueError, "gage_id.*not found"):
                downloader.get_gage_ids_from_csv(path)

    def test_resolve_gage_ids_uses_direct_ids(self):
        args = argparse.Namespace(
            gages=["01109403", "08070500", "01109403"],
            gages_file=None,
            gpkg_pattern=None,
            id_column="gage_id",
        )

        self.assertEqual(
            downloader.resolve_gage_ids(args),
            ["01109403", "08070500"],
        )

    def test_driver_closes_http_service_after_downloads(self):
        class FakeService:
            def __init__(self, **settings):
                self.settings = settings
                self.closed = False

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.closed = True

        service = FakeService()
        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch(
                    "download_usgs_streamflow.USGSWaterDataService",
                    return_value=service,
                ) as service_factory,
                patch.object(
                    downloader,
                    "fetch_and_save_hourly_usgs_data",
                    return_value=True,
                ) as fetch,
            ):
                downloader.get_usgs_data_driver(
                    ["07335700"],
                    tmp,
                    "1998-10-01 00:00:00",
                    "2024-09-30 23:00:00",
                )

        service_factory.assert_called_once_with()
        fetch.assert_called_once()
        self.assertTrue(service.closed)

    def test_driver_downloads_two_gages_concurrently_with_separate_services(self):
        barrier = threading.Barrier(2)
        lock = threading.Lock()
        active = 0
        peak = 0
        services = []

        class FakeService:
            def __init__(self):
                self.closed = False
                services.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.closed = True

        def fake_fetch(*, gage_id, output_dir, **_kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait(timeout=5)
            pd.DataFrame(
                {
                    "value_time": ["2020-10-01 00:00:00", "2020-10-01 01:00:00"],
                    "value": [1.0, 1.0],
                }
            ).to_csv(Path(output_dir) / f"gage_{gage_id}_hourly_streamflow.csv", index=False)
            with lock:
                active -= 1
            return True

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch("download_usgs_streamflow.USGSWaterDataService", FakeService),
                patch.object(downloader, "fetch_and_save_hourly_usgs_data", side_effect=fake_fetch),
            ):
                downloader.get_usgs_data_driver(
                    ["01109403", "08070500"],
                    tmp,
                    "2020-10-01 00:00:00",
                    "2020-10-01 01:00:00",
                    workers=2,
                )
            qc = pd.read_csv(Path(tmp) / "hourly_streamflow_qc.csv", dtype={"gage_id": str})

        self.assertEqual(peak, 2)
        self.assertEqual(len(services), 2)
        self.assertTrue(all(service.closed for service in services))
        self.assertEqual(qc["gage_id"].tolist(), ["01109403", "08070500"])
        self.assertEqual(qc["passes_hourly_qc"].tolist(), [True, True])

    def test_failed_download_does_not_pass_qc_using_an_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gage_01109403_hourly_streamflow.csv"
            pd.DataFrame(
                {
                    "value_time": ["2020-10-01 00:00:00"],
                    "value": [1.0],
                }
            ).to_csv(path, index=False)
            with patch.object(downloader, "fetch_and_save_hourly_usgs_data", return_value=False):
                with self.assertRaisesRegex(RuntimeError, "01109403"):
                    downloader.get_usgs_data_driver(
                        ["01109403"], tmp, "2020-10-01", "2020-10-01",
                    )
            qc = pd.read_csv(Path(tmp) / "hourly_streamflow_qc.csv")
            excluded = pd.read_csv(
                Path(tmp) / "excluded_hourly_gages.csv", dtype={"STAID": str}
            )

        self.assertFalse(qc.loc[0, "passes_hourly_qc"])
        self.assertEqual(excluded.loc[0, "exclusion_reasons"], "download_failed")

    def test_service_requests_one_year_windows_from_the_water_data_api(self):
        calls = []

        def fake_fetch(**query):
            calls.append(query)
            return pd.DataFrame()

        service = downloader.USGSWaterDataService(fetch=fake_fetch)
        service.get(
            sites="02053500",
            startDT="2015-10-01 00:00:00",
            endDT="2022-09-30 23:00:00",
        )

        self.assertEqual(len(calls), 7)
        self.assertEqual(
            calls[0]["time"], "2015-10-01T00:00:00Z/2016-10-01T00:00:00Z"
        )
        self.assertEqual(
            calls[-1]["time"], "2021-10-01T00:00:00Z/2022-09-30T23:00:00Z"
        )
        for previous, current in zip(calls, calls[1:]):
            self.assertEqual(previous["time"].split("/")[1], current["time"].split("/")[0])
        for query in calls:
            self.assertEqual(query["monitoring_location_id"], "USGS-02053500")
            self.assertEqual(query["parameter_code"], "00060")
            start, end = (pd.Timestamp(part) for part in query["time"].split("/"))
            self.assertLessEqual(end - start, pd.Timedelta(days=366))

    def test_service_does_not_double_the_agency_prefix(self):
        calls = []
        service = downloader.USGSWaterDataService(
            fetch=lambda **query: calls.append(query) or pd.DataFrame()
        )
        service.get(sites="USGS-02053500", startDT="2020-01-01", endDT="2020-01-02")
        self.assertEqual(calls[0]["monitoring_location_id"], "USGS-02053500")

    def test_default_fetch_uses_supported_dataretrieval_arguments(self):
        import inspect

        from dataretrieval import waterdata

        captured = {}

        def fake_get_continuous(**query):
            inspect.signature(waterdata.get_continuous).bind(**query)
            captured.update(query)
            return pd.DataFrame(), None

        with patch.object(waterdata, "get_continuous", fake_get_continuous):
            downloader.USGSWaterDataService().get(
                sites="07335700", startDT="2020-01-01", endDT="2020-01-02"
            )

        self.assertEqual(captured["monitoring_location_id"], "USGS-07335700")
        self.assertIn("time", captured["properties"])
        self.assertIn("value", captured["properties"])

    def test_service_maps_water_data_rows_to_observations(self):
        windows = iter(
            [
                pd.DataFrame(
                    {
                        "monitoring_location_id": ["USGS-07335700"] * 2,
                        "time_series_id": ["ts-a", "ts-a"],
                        "time": pd.to_datetime(
                            ["2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"], utc=True
                        ),
                        "value": [12.5, 20.0],
                        "unit_of_measure": ["ft^3/s", "ft^3/s"],
                    }
                ),
                pd.DataFrame(
                    {
                        "monitoring_location_id": ["USGS-07335700"] * 2,
                        "time_series_id": ["ts-a", "ts-a"],
                        # The boundary time appears again in the next window.
                        "time": pd.to_datetime(
                            ["2021-01-01T00:00:00Z", "2021-01-01T00:15:00Z"], utc=True
                        ),
                        "value": [20.0, -999999.0],
                        "unit_of_measure": ["ft^3/s", "ft^3/s"],
                    }
                ),
            ]
        )
        service = downloader.USGSWaterDataService(fetch=lambda **_query: next(windows))

        dataframe = service.get(
            sites="07335700",
            startDT="2020-01-01 00:00:00",
            endDT="2021-01-01 00:15:00",
        )

        self.assertEqual(
            dataframe["value_time"].tolist(),
            list(pd.to_datetime(["2020-01-01 00:00", "2021-01-01 00:00", "2021-01-01 00:15"])),
        )
        self.assertIsNone(dataframe.loc[0, "value_time"].tzinfo)
        self.assertEqual(dataframe.loc[0, "value"], 12.5)
        self.assertTrue(pd.isna(dataframe.loc[2, "value"]))
        self.assertEqual(dataframe.loc[0, "usgs_site_code"], "07335700")
        self.assertEqual(dataframe.loc[0, "measurement_unit"], "ft^3/s")

    def test_service_rejects_streamflow_in_unexpected_units(self):
        frame = pd.DataFrame(
            {
                "time": pd.to_datetime(["2020-01-01T00:00:00Z"], utc=True),
                "value": [1.0],
                "unit_of_measure": ["m^3/s"],
            }
        )
        service = downloader.USGSWaterDataService(fetch=lambda **_query: frame)
        with self.assertRaisesRegex(ValueError, "expected ft\\^3/s"):
            service.get(sites="07335700", startDT="2020-01-01", endDT="2020-01-02")

    def test_service_rejects_an_end_before_start(self):
        service = downloader.USGSWaterDataService(fetch=lambda **_query: pd.DataFrame())

        with self.assertRaisesRegex(ValueError, "endDT must not be before startDT"):
            service.get(
                sites="02053500",
                startDT="2023-09-30 23:00:00",
                endDT="1998-10-01 00:00:00",
            )

    def test_rate_limit_error_prints_api_key_and_resume_hint(self):
        class QuotaExhausted(Exception):
            pass

        class FakeService:
            def get(self, **_kwargs):
                raise QuotaExhausted("429: Too many requests made.")

        with tempfile.TemporaryDirectory() as tmp:
            with patch("builtins.print") as output:
                success = downloader.fetch_and_save_hourly_usgs_data(
                    FakeService(), "07335700", "2020-01-01", "2020-01-02", output_dir=tmp
                )

        messages = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertFalse(success)
        self.assertIn("API_USGS_PAT", messages)
        self.assertIn("--skip-existing", messages)

    def test_driver_stops_requesting_after_the_hourly_limit_and_lists_the_rest(self):
        class RateLimited(Exception):
            pass

        requests = []

        class LimitedService:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def get(self, **query):
                requests.append(query["sites"])
                raise RateLimited("429: Too many requests made.")

        with tempfile.TemporaryDirectory() as tmp:
            with (
                patch.dict("os.environ", {}, clear=True),
                patch.object(downloader, "USGSWaterDataService", LimitedService),
                patch("builtins.print") as output,
            ):
                with self.assertRaises(RuntimeError) as raised:
                    downloader.get_usgs_data_driver(
                        ["01109403", "08070500", "07335700"],
                        tmp,
                        "2020-10-01",
                        "2020-10-02",
                        workers=1,
                    )
            qc = pd.read_csv(Path(tmp) / "hourly_streamflow_qc.csv", dtype={"gage_id": str})

        messages = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertEqual(requests, ["01109403"])
        self.assertEqual(
            qc["exclusion_reasons"].tolist(),
            ["download_failed", "download_not_attempted", "download_not_attempted"],
        )
        self.assertIn("Not downloaded because of this: 2 gage(s): 08070500, 07335700", messages)
        self.assertIn('export API_USGS_PAT="your-key"', messages)
        self.assertIn("--skip-existing", messages)
        error = str(raised.exception)
        self.assertIn("01109403, 08070500, 07335700", error)
        self.assertIn("Each user needs their own free USGS API key", error)

    def test_skip_existing_keeps_downloaded_gages_and_fetches_the_rest(self):
        fetched = []

        def fake_fetch(*, gage_id, output_dir, **_kwargs):
            fetched.append(gage_id)
            pd.DataFrame(
                {"value_time": ["2020-10-01 00:00:00"], "value": [1.0]}
            ).to_csv(Path(output_dir) / f"gage_{gage_id}_hourly_streamflow.csv", index=False)
            return True

        with tempfile.TemporaryDirectory() as tmp:
            pd.DataFrame({"value_time": ["2020-10-01 00:00:00"], "value": [1.0]}).to_csv(
                Path(tmp) / "gage_01109403_hourly_streamflow.csv", index=False
            )
            with patch.object(downloader, "fetch_and_save_hourly_usgs_data", side_effect=fake_fetch):
                downloader.get_usgs_data_driver(
                    ["01109403", "08070500"],
                    tmp,
                    "2020-10-01 00:00:00",
                    "2020-10-01 00:00:00",
                    skip_existing=True,
                    workers=1,
                )
            qc = pd.read_csv(Path(tmp) / "hourly_streamflow_qc.csv", dtype={"gage_id": str})

        self.assertEqual(fetched, ["08070500"])
        self.assertEqual(qc["gage_id"].tolist(), ["01109403", "08070500"])

    def test_driver_mentions_api_key_only_when_downloading_without_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            for env, audit, expected in (
                ({}, False, True),
                ({"API_USGS_PAT": "key"}, False, False),
                ({}, True, False),
            ):
                with (
                    patch.dict("os.environ", env, clear=True),
                    patch.object(downloader, "fetch_and_save_hourly_usgs_data", return_value=True),
                    patch("builtins.print") as output,
                ):
                    try:
                        downloader.get_usgs_data_driver(
                            ["01109403"], tmp, "2020-10-01", "2020-10-01", audit_existing=audit
                        )
                    except RuntimeError:
                        pass
                messages = "\n".join(str(call.args[0]) for call in output.call_args_list)
                self.assertEqual("API_USGS_PAT" in messages, expected, (env, audit))

    def test_hourly_missing_message_distinguishes_separate_gaps(self):
        class FakeService:
            def get(self, **_kwargs):
                return pd.DataFrame(
                    {
                        "value_time": pd.to_datetime(
                            [
                                "2020-01-01 00:00:00",
                                "2020-01-01 00:15:00",
                                "2020-01-01 02:00:00",
                            ]
                        ),
                        "value": [1.0, 3.0, 5.0],
                    }
                )

        with tempfile.TemporaryDirectory() as tmp:
            with patch("builtins.print") as output:
                success = downloader.fetch_and_save_hourly_usgs_data(
                    FakeService(),
                    "0214657975",
                    "2020-01-01 00:00:00",
                    "2020-01-01 03:00:00",
                    output_dir=tmp,
                )

        messages = "\n".join(str(call.args[0]) for call in output.call_args_list)
        self.assertTrue(success)
        self.assertIn("hourly coverage=50.00% (2/4 hours available; 2 missing)", messages)
        self.assertIn("missing observations occur in 2 separate gap(s)", messages)
        self.assertIn("longest continuous gap=1 hours (0.0 days)", messages)

    def test_hourly_qc_excludes_spinup_and_checks_water_years_and_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gage_02146211_hourly_streamflow.csv"
            hours = pd.date_range("2019-10-01", "2021-09-30 23:00", freq="h")
            values = pd.Series(1.0, index=hours)
            values.loc["2019-10-01":"2020-09-30 23:00"] = float("nan")
            values.loc["2020-10-02":"2020-11-30 23:00"] = float("nan")
            pd.DataFrame({"value_time": hours, "value": values.to_numpy()}).to_csv(
                path, index=False
            )

            qc = downloader.audit_hourly_streamflow(
                path,
                "02146211",
                "2020-10-01",
                "2021-09-30",
                min_hourly_coverage=0.80,
                min_water_year_coverage=0.90,
                max_gap_hours=720,
            )

        self.assertEqual(qc["expected_hours"], 365 * 24)
        self.assertEqual(qc["longest_gap_hours"], 60 * 24)
        self.assertEqual(qc["failed_water_years"], "2021")
        self.assertEqual(qc["exclusion_reasons"], "water_year_coverage;longest_gap")

    def test_audit_existing_writes_reusable_exclusion_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            path = output_dir / "gage_01109403_hourly_streamflow.csv"
            hours = pd.date_range("2020-10-01", "2020-10-02 23:00", freq="h")
            pd.DataFrame({"value_time": hours, "value": 1.0}).to_csv(path, index=False)
            with patch(
                "download_usgs_streamflow.USGSWaterDataService",
                side_effect=AssertionError("audit must not access USGS"),
            ):
                downloader.get_usgs_data_driver(
                    ["01109403", "02146211"],
                    output_dir,
                    "2020-10-01",
                    "2020-10-02 23:00:00",
                    audit_existing=True,
                )

            qc = pd.read_csv(output_dir / "hourly_streamflow_qc.csv", dtype={"gage_id": str})
            excluded = pd.read_csv(
                output_dir / "excluded_hourly_gages.csv", dtype={"STAID": str}
            )
            self.assertEqual(qc["passes_hourly_qc"].tolist(), [True, False])
            self.assertEqual(excluded["STAID"].tolist(), ["02146211"])
            self.assertEqual(excluded["exclusion_reasons"].tolist(), ["missing_hourly_file"])


if __name__ == "__main__":
    unittest.main()
