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
import time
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

    def test_downloads_unpacks_and_keeps_only_the_file_and_its_lock(self):
        path = self.ensure(self.dataset)
        self.assertEqual(path, self.data / "hydrofabric" / MEMBER)
        self.assertEqual(path.read_bytes(), CONTENT)
        self.assertEqual(
            sorted(p.name for p in path.parent.iterdir()),
            [f".{MEMBER}.lock", MEMBER],
        )

    def test_large_download_asks_for_patience_and_shows_the_time_taken(self):
        out = io.StringIO()
        with mock.patch.object(datasets, "SLOW_BYTES", 1):
            datasets.ensure(self.dataset, out=out)
        text = out.getvalue()
        self.assertIn("one-time download and can take a while", text)
        self.assertIn("please be patient", text)
        self.assertRegex(text, r"  100% \(\d+ KB, 0 s\)")
        self.assertIn(f"Unpacking {MEMBER} (17 KB); this can take a few minutes", text)

    def test_small_download_does_not_ask_for_patience(self):
        out = io.StringIO()
        datasets.ensure(self.dataset, out=out)
        text = out.getvalue()
        self.assertNotIn("patient", text)
        self.assertIn(f"Unpacking {MEMBER} (17 KB)\n", text)

    def test_elapsed_time_is_easy_to_read(self):
        self.assertEqual(datasets.elapsed(0.4), "0 s")
        self.assertEqual(datasets.elapsed(59), "59 s")
        self.assertEqual(datasets.elapsed(65), "1 min 05 s")
        self.assertEqual(datasets.elapsed(3725), "1 h 02 min")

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
        self.assertEqual([p.name for p in folder.iterdir()], [f".{MEMBER}.lock"])

    def test_retries_after_a_failed_download_never_overlap(self):
        # A failed attempt must not delete the lock file: a process already
        # waiting on it would lock the deleted file while a newcomer locks a
        # new one at the same path, and both would write the same temporary
        # files.
        active = 0
        overlaps = []
        guard = threading.Lock()

        def interrupted_download(dataset, target, out):
            nonlocal active
            with guard:
                active += 1
                overlaps.append(active)
            time.sleep(0.3)
            with guard:
                active -= 1
            raise datasets.DownloadError("interrupted")

        def attempt():
            with contextlib.suppress(datasets.DownloadError):
                self.ensure(self.dataset)

        threads = []
        with mock.patch.object(
            datasets, "_download_and_unpack", side_effect=interrupted_download
        ):
            # 1 downloads (0.0-0.3 s); 2 waits on the lock and downloads next
            # (0.3-0.6 s); 3 arrives while 2 is downloading.
            for gap in (0, 0.1, 0.35):
                time.sleep(gap)
                thread = threading.Thread(target=attempt)
                thread.start()
                threads.append(thread)
            for thread in threads:
                thread.join()

        self.assertEqual(len(overlaps), 3)
        self.assertEqual(max(overlaps), 1)
        self.assertTrue((self.data / "hydrofabric" / f".{MEMBER}.lock").is_file())

    def test_uses_a_lock_file_owned_by_another_user(self):
        lock_path = self.data / "hydrofabric" / f".{MEMBER}.lock"
        lock_path.parent.mkdir(parents=True)
        lock_path.touch()
        real_open = open

        def open_as_other_user(path, mode="r", *args, **kwargs):
            if Path(path) == lock_path and mode != "r":
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, mode, *args, **kwargs)

        with mock.patch.object(datasets, "open", open_as_other_user, create=True):
            path = self.ensure(self.dataset)
        self.assertEqual(path.read_bytes(), CONTENT)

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
        self.assertTrue(hf.url.startswith("https://zenodo.org/records/25584824/files/"))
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

    def _present(self, *group):
        for dataset in group:
            path = dataset.path()
            if dataset.is_folder():
                path.mkdir(parents=True)
                for name in dataset.files:
                    (path / name).write_bytes(b"x")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")

    def test_list_shows_each_name_its_sizes_and_status_and_downloads_nothing(self):
        self._present(datasets.LSTM_ATTRIBUTES, datasets.DHBV_ATTRIBUTES)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(datasets, "ensure") as ensure:
            self.assertEqual(cli.run_download(["--list"]), 0)
        ensure.assert_not_called()
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], f"Data folder: {self.tmp.name}   ($SANDBOX_DATA_DIR)")
        rows = {line.split()[0]: line for line in lines[1:]}
        self.assertEqual(sorted(rows), sorted(datasets.DOWNLOADS))
        self.assertIn("2.4 GB download, 5.8 GB on disk", rows["hydrofabric"])
        self.assertTrue(rows["hydrofabric"].endswith("not downloaded"))
        self.assertTrue(rows["dhbv"].endswith("partly downloaded (1 of 2 files)"))
        self.assertTrue(rows["lstm"].endswith(" downloaded"))
        self.assertNotIn("on disk", rows["lstm"])

    def test_list_is_used_on_its_own_and_a_name_is_needed_otherwise(self):
        for argv in (["--list", "lstm"], []):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.run_download(argv)

    def test_all_downloads_every_dataset_then_lists_them_and_the_next_step(self):
        self._present(datasets.HYDROFABRIC)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(network_check, "unreachable_reason", return_value=None), \
                mock.patch.object(datasets, "ensure") as ensure:
            self.assertEqual(cli.run_download(["all"]), 0)
        expected = [d for name, group in datasets.DOWNLOADS.items() if name != "hydrofabric" for d in group]
        self.assertEqual([call.args[0] for call in ensure.call_args_list], expected)
        text = out.getvalue()
        self.assertIn(f"Already downloaded: {datasets.HYDROFABRIC.path()}", text)
        self.assertIn("($SANDBOX_DATA_DIR)", text)
        self.assertIn("Next: the full workflow, online; see docs/tutorial_online.md", text)

    def test_one_name_downloads_only_its_datasets_and_prints_no_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(network_check, "unreachable_reason", return_value=None), \
                mock.patch.object(datasets, "ensure") as ensure:
            self.assertEqual(cli.run_download(["dhbv"]), 0)
        self.assertEqual(
            [call.args[0] for call in ensure.call_args_list],
            [datasets.DHBV_MODEL, datasets.DHBV_ATTRIBUTES],
        )
        self.assertNotIn("Data folder", out.getvalue())


if __name__ == "__main__":
    unittest.main()
