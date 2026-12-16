"""Downloading data into $SANDBOX_DATA_DIR (src/sandbox_workflow/datasets.py).

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_datasets
"""
import contextlib
import dataclasses
import hashlib
import http.server
import io
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import cli, datasets, network_check  # noqa: E402

MEMBER = "hydrofabric.gpkg"
CONTENT = b"geopackage bytes " * 1000


def make_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MEMBER, CONTENT)
        zf.writestr("__MACOSX/._" + MEMBER, b"finder metadata")
    return buffer.getvalue()


class Server:
    """A local web server that serves one archive and counts requests."""

    def __init__(self, body: bytes):
        self.requests = 0
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                server.requests += 1
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/archive.zip"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


class TestDatasets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        env = mock.patch.dict(os.environ, {"SANDBOX_DATA_DIR": str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)
        body = make_zip()
        self.server = Server(body)
        self.addCleanup(self.server.close)
        self.dataset = dataclasses.replace(
            datasets.HYDROFABRIC,
            url=self.server.url,
            md5=hashlib.md5(body).hexdigest(),
            size=len(body),
            member=MEMBER,
            member_size=len(CONTENT),
        )

    def ensure(self, dataset):
        return datasets.ensure(dataset, out=io.StringIO())

    def test_downloads_unpacks_and_keeps_only_the_file(self):
        path = self.ensure(self.dataset)
        self.assertEqual(path, self.data / "hydrofabric" / MEMBER)
        self.assertEqual(path.read_bytes(), CONTENT)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), [MEMBER])

    def test_second_call_does_not_download_again(self):
        self.ensure(self.dataset)
        self.ensure(self.dataset)
        self.assertEqual(self.server.requests, 1)

    def test_checksum_mismatch_leaves_nothing_behind(self):
        bad = dataclasses.replace(self.dataset, md5="0" * 32)
        with self.assertRaises(datasets.DownloadError) as caught:
            self.ensure(bad)
        self.assertIn("does not match its checksum", str(caught.exception))
        folder = self.data / "hydrofabric"
        self.assertEqual(list(folder.iterdir()), [])

    def test_stops_before_downloading_without_enough_space(self):
        usage = mock.Mock(free=10)
        with mock.patch.object(datasets.shutil, "disk_usage", return_value=usage):
            with self.assertRaises(datasets.DownloadError) as caught:
                self.ensure(self.dataset)
        self.assertIn("Not enough free space", str(caught.exception))
        self.assertIn("SANDBOX_DATA_DIR", str(caught.exception))
        self.assertEqual(self.server.requests, 0)

    def test_hydrofabric_entry_names_the_zenodo_file(self):
        hf = datasets.HYDROFABRIC
        self.assertTrue(hf.url.startswith("https://zenodo.org/records/25265509/files/"))
        self.assertIn(hf.archive, hf.url)
        self.assertEqual(hf.archive, hf.member + ".zip")
        self.assertRegex(hf.md5, r"^[0-9a-f]{32}$")


class TestResolveHydrofabric(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"SANDBOX_DATA_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_configured_file_is_used_as_given(self):
        gpkg = Path(self.tmp.name) / "mine.gpkg"
        gpkg.write_bytes(b"x")
        config = {"subsetting": {"hydrofabric": {"gpkg_path": str(gpkg)}}}
        self.assertEqual(datasets.resolve_hydrofabric(config), gpkg)
        self.assertFalse(datasets.hydrofabric_needs_download(config))

    def test_missing_configured_file_stops_with_advice(self):
        config = {"subsetting": {"hydrofabric": {"gpkg_path": "/no/such/file.gpkg"}}}
        with self.assertRaises(datasets.DownloadError) as caught:
            datasets.resolve_hydrofabric(config)
        message = str(caught.exception)
        self.assertIn("gpkg_path does not exist: /no/such/file.gpkg", message)
        self.assertIn("remove gpkg_path", message)

    def test_without_gpkg_path_the_default_is_downloaded(self):
        config = {"subsetting": {"hydrofabric": {"version": "2.2"}}}
        self.assertTrue(datasets.hydrofabric_needs_download(config))
        with mock.patch.object(datasets, "ensure", return_value=Path("/x.gpkg")) as ensure:
            self.assertEqual(datasets.resolve_hydrofabric(config), Path("/x.gpkg"))
        ensure.assert_called_once()
        self.assertEqual(ensure.call_args.args[0], datasets.HYDROFABRIC)

    def test_internet_check_includes_zenodo_only_when_downloading(self):
        config = {"general": {"domain": "conus"}, "subsetting": {"hydrofabric": {}}}
        urls = [url for url, _ in network_check.data_sources(config, "subset", REPO)]
        self.assertIn(datasets.HYDROFABRIC.url, urls)

        default = datasets.HYDROFABRIC.path()
        default.parent.mkdir(parents=True)
        default.write_bytes(b"x")
        urls = [url for url, _ in network_check.data_sources(config, "subset", REPO)]
        self.assertNotIn(datasets.HYDROFABRIC.url, urls)

    def test_download_command_reports_an_existing_file(self):
        default = datasets.HYDROFABRIC.path()
        default.parent.mkdir(parents=True)
        default.write_bytes(b"x")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.run_download(["hydrofabric"]), 0)
        self.assertIn(f"Already downloaded: {default}", out.getvalue())

    def test_download_command_rejects_unknown_names(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.run_download(["lstm-weights"])


if __name__ == "__main__":
    unittest.main()
