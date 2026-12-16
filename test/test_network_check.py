import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from sandbox_workflow import network_check
from sandbox_workflow.network_check import (
    LYNKER_SPATIAL,
    USGS_WATER_DATA,
    check_data_sources,
    data_sources,
    remote_url,
    unreachable_reason,
)

REPO = Path(__file__).resolve().parents[1]
AORC = "https://noaa-nws-aorc-v1-1-1km.s3.amazonaws.com/"


def urls(config, step, sandbox_dir=REPO):
    return [url for url, _ in data_sources(config, step, sandbox_dir)]


class TestDataSources(unittest.TestCase):
    def test_remote_locations_become_https_urls(self):
        self.assertEqual(remote_url("s3://lynker-spatial/gridded/3DEP/x.vrt"), LYNKER_SPATIAL)
        self.assertEqual(remote_url("/vsis3/lynker-spatial/gridded-resources/twi.vrt"), LYNKER_SPATIAL)
        self.assertEqual(remote_url("https://example.org/data"), "https://example.org/data")
        self.assertIsNone(remote_url("/data/conus.gpkg"))
        self.assertIsNone(remote_url(None))

    def test_forcing_reads_the_aorc_bucket_from_the_basefile(self):
        self.assertEqual(urls({"forcings": {}}, "forc"), [AORC])

    def test_forcing_from_existing_netcdf_files_needs_no_internet(self):
        for forcing_dir in ("/data/forcing/<gage_id>.nc", "/data/forcing/*<gage_id>*.nc"):
            with self.subTest(forcing_dir=forcing_dir):
                self.assertEqual(urls({"forcings": {"forcing_dir": forcing_dir}}, "forc"), [])

    def test_forcing_from_a_local_aorc_copy_needs_no_internet(self):
        with tempfile.TemporaryDirectory() as tmp:
            basefiles = Path(tmp) / "configs" / "basefiles"
            basefiles.mkdir(parents=True)
            (basefiles / "config_aorc.yaml").write_text('aorc_source: "/data/aorc"\n')
            self.assertEqual(urls({"forcings": {}}, "forc", tmp), [])

    def test_subsetting_without_attributes_and_with_a_domain_needs_no_internet(self):
        config = {
            "general": {"domain": "conus"},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg", "compute_divide_attributes": False}},
        }
        self.assertEqual(urls(config, "subset"), [])

    def test_subsetting_with_attributes_reads_lynker_spatial(self):
        config = {
            "general": {"domain": "conus"},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg", "compute_divide_attributes": True}},
        }
        self.assertEqual(urls(config, "subset"), [LYNKER_SPATIAL])

    def test_subsetting_without_a_domain_looks_up_each_gage_at_usgs(self):
        config = {
            "general": {},
            "subsetting": {"hydrofabric": {"gpkg_path": "/data/conus.gpkg", "compute_divide_attributes": False}},
        }
        self.assertEqual(urls(config, "subset"), [USGS_WATER_DATA])


class TestCheck(unittest.TestCase):
    def test_any_http_answer_counts_as_reachable(self):
        error = urllib.error.HTTPError(AORC, 403, "Forbidden", {}, None)
        with patch.object(network_check.urllib.request, "urlopen", side_effect=error):
            self.assertIsNone(unreachable_reason(AORC))

    def test_failed_connections_are_reported(self):
        error = urllib.error.URLError("Name or service not known")
        with patch.object(network_check.urllib.request, "urlopen", side_effect=error):
            self.assertEqual(unreachable_reason(AORC), "Name or service not known")

    def test_message_names_each_unreachable_source(self):
        with (
            patch.dict(os.environ, {}, clear=False),
            patch.object(network_check, "unreachable_reason", return_value="timed out"),
        ):
            os.environ.pop(network_check.SKIP_ENV, None)
            message = check_data_sources({"forcings": {}}, "forc", REPO)
        self.assertIn("sandbox --forc downloads data, but this computer cannot reach", message)
        self.assertIn(f"AORC forcing data (s3://noaa-nws-aorc-v1-1-1km): {AORC} (timed out)", message)
        self.assertIn("interactive or login node", message)

    def test_the_check_can_be_skipped(self):
        with (
            patch.dict(os.environ, {network_check.SKIP_ENV: "1"}),
            patch.object(network_check, "unreachable_reason") as probe,
        ):
            self.assertIsNone(check_data_sources({"forcings": {}}, "forc", REPO))
        probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
