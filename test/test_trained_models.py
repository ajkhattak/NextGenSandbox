"""Trained-model files for LSTM and dHBV (src/sandbox_workflow/trained_models.py).

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_trained_models
"""
import contextlib
import dataclasses
import hashlib
import http.server
import io
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import cli, datasets, trained_models  # noqa: E402

MODEL_FILES = {
    "config.yaml": b"model: dhbv\n",
    "normalization_statistics.json": b"{}",
    "dhbv_2_mts_ep30.pt": b"weights 30",
}
ATTRIBUTES = b"PAR1 attributes PAR1"
LSTM_ATTRIBUTES = b"PAR1 lstm attributes PAR1"


def model_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("dhbv_2.1_mts/", b"")
        for name, content in MODEL_FILES.items():
            zf.writestr(f"dhbv_2.1_mts/{name}", content)
    return buffer.getvalue()


class Server:
    """A local web server for the two dHBV downloads; counts requests."""

    def __init__(self, files: dict):
        self.requests = 0
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                server.requests += 1
                body = files[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


class TrainedModelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.sandbox = self.root / "sandbox"
        basefiles = self.sandbox / "configs" / "basefiles"
        basefiles.mkdir(parents=True)
        for name in ("config_dhbv.yaml", "config_lstm.yaml"):
            shutil.copy(REPO / "configs" / "basefiles" / name, basefiles / name)
        env = mock.patch.dict(os.environ, {"SANDBOX_DATA_DIR": str(self.data), "SANDBOX_SKIP_NETWORK_CHECK": ""})
        env.start()
        self.addCleanup(env.stop)

        body = model_zip()
        self.server = Server(
            {"/dhbv_2.1_mts.zip": body, "/dhbv_attrs.parquet": ATTRIBUTES, "/lstm_attrs.parquet": LSTM_ATTRIBUTES}
        )
        self.addCleanup(self.server.close)
        for name, value in (
            (
                "DHBV_MODEL",
                dataclasses.replace(
                    datasets.DHBV_MODEL,
                    url=f"{self.server.base}/dhbv_2.1_mts.zip",
                    md5=hashlib.md5(body).hexdigest(),
                    size=len(body),
                    member_size=sum(len(c) for c in MODEL_FILES.values()),
                ),
            ),
            (
                "DHBV_ATTRIBUTES",
                dataclasses.replace(
                    datasets.DHBV_ATTRIBUTES,
                    url=f"{self.server.base}/dhbv_attrs.parquet",
                    md5=hashlib.md5(ATTRIBUTES).hexdigest(),
                    size=len(ATTRIBUTES),
                ),
            ),
            (
                "LSTM_ATTRIBUTES",
                dataclasses.replace(
                    datasets.LSTM_ATTRIBUTES,
                    url=f"{self.server.base}/lstm_attrs.parquet",
                    md5=hashlib.md5(LSTM_ATTRIBUTES).hexdigest(),
                    size=len(LSTM_ATTRIBUTES),
                ),
            ),
        ):
            patcher = mock.patch.object(datasets, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        downloads = mock.patch.dict(
            datasets.DOWNLOADS,
            {"dhbv": (datasets.DHBV_MODEL, datasets.DHBV_ATTRIBUTES), "lstm": (datasets.LSTM_ATTRIBUTES,)},
        )
        downloads.start()
        self.addCleanup(downloads.stop)

    def basefile(self, name="config_dhbv.yaml") -> Path:
        return self.sandbox / "configs" / "basefiles" / name

    def set_basefile(self, name, **values):
        path = self.basefile(name)
        text = path.read_text()
        for key, value in values.items():
            text = text.replace(f"\n{key}:", f"\n_old_{key}:", 1) + f"\n{key}: {value}\n"
        path.write_text(text)

    def dhbv_files(self, **kwargs):
        return trained_models.dhbv_files(self.basefile(), self.sandbox, out=io.StringIO(), **kwargs)


class TestDhbv(TrainedModelTest):
    def test_conf_downloads_the_default_model_and_attributes_once(self):
        model_dir, attributes = self.dhbv_files(download=True)
        folder = self.data / "dhbv2"
        self.assertEqual(model_dir, folder / "dhbv_2.1_mts")
        self.assertEqual(attributes, folder / "dhbv_attrs.parquet")
        self.assertEqual(sorted(p.name for p in model_dir.iterdir()), sorted(MODEL_FILES))
        self.assertEqual((model_dir / "config.yaml").read_bytes(), MODEL_FILES["config.yaml"])
        self.assertEqual(attributes.read_bytes(), ATTRIBUTES)
        self.assertEqual(
            sorted(p.name for p in folder.iterdir()),
            [".dhbv_2.1_mts.lock", ".dhbv_attrs.parquet.lock", "dhbv_2.1_mts", "dhbv_attrs.parquet"],
        )  # the datasets and their lock files, no leftovers
        self.dhbv_files(download=True)
        self.assertEqual(self.server.requests, 2)

    def test_attributes_already_downloaded_are_reused(self):
        (self.data / "dhbv2").mkdir(parents=True)
        (self.data / "dhbv2" / "dhbv_attrs.parquet").write_bytes(b"my attributes")
        _, attributes = self.dhbv_files(download=True)
        self.assertEqual(attributes.read_bytes(), b"my attributes")
        self.assertEqual(self.server.requests, 1)  # only the model

    def test_unpacking_the_model_keeps_other_files_in_its_folder(self):
        folder = self.data / "dhbv2" / "dhbv_2.1_mts"
        folder.mkdir(parents=True)
        (folder / "notes.txt").write_text("mine")
        model_dir, _ = self.dhbv_files(download=True)
        self.assertEqual((model_dir / "notes.txt").read_text(), "mine")
        self.assertTrue((model_dir / "config.yaml").is_file())

    def test_offline_computer_is_told_to_download_on_a_login_node(self):
        with mock.patch.object(trained_models.network_check, "unreachable_reason", return_value="Name or service not known"):
            with self.assertRaises(trained_models.TrainedModelError) as caught:
                self.dhbv_files(download=True)
        message = str(caught.exception)
        self.assertIn("cannot reach", message)
        self.assertIn("sandbox download dhbv", message)
        self.assertIn("login node", message)
        self.assertEqual(self.server.requests, 0)

    def test_missing_custom_model_dir_names_the_setting_and_does_not_download(self):
        missing = self.root / "my_dhbv"
        self.set_basefile("config_dhbv.yaml", model_dir=str(missing))
        with self.assertRaises(trained_models.TrainedModelError) as caught:
            self.dhbv_files(download=True)
        message = str(caught.exception)
        self.assertIn("dHBV trained model (a folder with config.yaml) not found", message)
        self.assertIn("model_dir in configs/basefiles/config_dhbv.yaml is: " + str(missing), message)
        self.assertIn("set model_dir: dhbv_2.1_mts", message)
        self.assertEqual(self.server.requests, 0)

    def test_custom_model_with_its_own_attributes_downloads_nothing(self):
        custom = self.root / "my_dhbv"
        custom.mkdir()
        (custom / "config.yaml").write_text("{}")
        (custom / "dhbv_attrs.parquet").write_bytes(ATTRIBUTES)
        self.set_basefile("config_dhbv.yaml", model_dir=str(custom))
        self.assertEqual(self.dhbv_files(download=True), (custom, custom / "dhbv_attrs.parquet"))
        self.assertEqual(self.server.requests, 0)

    def test_custom_model_without_attributes_gets_the_default_attributes(self):
        custom = self.root / "my_dhbv"
        custom.mkdir()
        (custom / "config.yaml").write_text("{}")
        self.set_basefile("config_dhbv.yaml", model_dir=str(custom))
        _, attributes = self.dhbv_files(download=True)
        self.assertEqual(attributes, self.data / "dhbv2" / "dhbv_attrs.parquet")
        self.assertEqual(self.server.requests, 1)  # only the attributes

    def test_missing_custom_attributes_file_suggests_the_download(self):
        missing = self.root / "attrs.parquet"
        self.set_basefile("config_dhbv.yaml", attributes_file=str(missing))
        with self.assertRaises(trained_models.TrainedModelError) as caught:
            self.dhbv_files(download=True)
        message = str(caught.exception)
        self.assertIn("dHBV attributes file not found", message)
        self.assertIn(str(missing), message)
        self.assertIn("sandbox download dhbv", message)
        self.assertEqual(self.server.requests, 1)  # the model only

    def test_download_command_gets_both_files_then_reports_them(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.run_download(["dhbv"]), 0)
            self.assertEqual(cli.run_download(["dhbv"]), 0)
        self.assertEqual(self.server.requests, 2)
        self.assertEqual(out.getvalue().count("Already downloaded:"), 2)
        self.dhbv_files()  # everything --conf needs is in place


class TestLstm(TrainedModelTest):
    def check(self):
        trained_models.check_lstm(self.basefile("config_lstm.yaml"), self.sandbox)

    def lstm_training_run(self, folder: Path):
        run = folder / "trained_neuralhydrology_models" / "run1"
        run.mkdir(parents=True)
        (run / "config.yml").write_text("{}")
        return run

    def test_training_run_in_the_lstm_submodule_is_found(self):
        self.lstm_training_run(self.sandbox / "extern" / "lstm")
        (self.data / "lstm").mkdir(parents=True)
        (self.data / "lstm" / "attrs.parquet").write_bytes(b"PAR1")
        self.set_basefile(
            "config_lstm.yaml",
            train_cfg_file="./trained_neuralhydrology_models/run1/config.yml",
            attributes_file="./attrs.parquet",
        )
        self.check()
        found = trained_models.lstm_path("./trained_neuralhydrology_models/run1/config.yml", self.sandbox)
        self.assertEqual(found, self.sandbox / "extern/lstm/trained_neuralhydrology_models/run1/config.yml")

    def test_missing_attributes_file_names_the_setting_and_the_folder(self):
        self.lstm_training_run(self.sandbox / "extern" / "lstm")
        self.set_basefile(
            "config_lstm.yaml",
            train_cfg_file="./trained_neuralhydrology_models/run1/config.yml",
            attributes_file="./attrs.parquet",
        )
        with self.assertRaises(trained_models.TrainedModelError) as caught:
            self.check()
        message = str(caught.exception)
        self.assertIn("LSTM attributes file not found", message)
        self.assertIn("attributes_file in configs/basefiles/config_lstm.yaml is: ./attrs.parquet", message)
        self.assertIn(str(self.data / "lstm"), message)

    def test_missing_training_run_points_to_the_lstm_submodule(self):
        with self.assertRaises(trained_models.TrainedModelError) as caught:
            self.check()
        message = str(caught.exception)
        self.assertIn("LSTM training configuration not found", message)
        self.assertIn("git submodule update --init extern/lstm", message)


class TestLstmDownload(TrainedModelTest):
    """The default LSTM basefile: the trained model in extern/lstm, the attributes from Zenodo."""

    def setUp(self):
        super().setUp()
        import yaml

        value = yaml.safe_load(self.basefile("config_lstm.yaml").read_text())["train_cfg_file"]
        config = self.sandbox / "extern" / "lstm" / value
        config.parent.mkdir(parents=True)
        config.write_text("{}")

    def check(self):
        trained_models.check_lstm(self.basefile("config_lstm.yaml"), self.sandbox, download=True, out=io.StringIO())

    def test_conf_downloads_the_default_attributes_once(self):
        self.check()
        path = self.data / "lstm" / "conus_div_attributes_hfv2.2_for_lstm_20261223.parquet"
        self.assertEqual(path.read_bytes(), LSTM_ATTRIBUTES)
        self.assertEqual(
            sorted(p.name for p in path.parent.iterdir()), [f".{path.name}.lock", path.name]
        )  # the file and its lock file, no leftovers
        self.check()
        self.assertEqual(self.server.requests, 1)

    def test_offline_computer_is_told_to_download_on_a_login_node(self):
        with mock.patch.object(trained_models.network_check, "unreachable_reason", return_value="timed out"):
            with self.assertRaises(trained_models.TrainedModelError) as caught:
                self.check()
        self.assertIn("sandbox download lstm", str(caught.exception))
        self.assertIn("login node", str(caught.exception))
        self.assertEqual(self.server.requests, 0)

    def test_download_command_gets_the_attributes(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.run_download(["lstm"]), 0)
        trained_models.check_lstm(self.basefile("config_lstm.yaml"), self.sandbox)  # in place, no download needed
        self.assertEqual(self.server.requests, 1)


class TestRepository(unittest.TestCase):
    def test_shipped_lstm_basefile_finds_the_trained_model_in_extern_lstm(self):
        lstm = REPO / "extern" / "lstm" / "trained_neuralhydrology_models"
        if not lstm.is_dir():
            self.skipTest("the extern/lstm submodule is not checked out")
        import yaml

        value = yaml.safe_load((REPO / "configs/basefiles/config_lstm.yaml").read_text())["train_cfg_file"]
        with tempfile.TemporaryDirectory() as data, mock.patch.dict(os.environ, {"SANDBOX_DATA_DIR": data}):
            self.assertTrue(trained_models.lstm_path(value, REPO).is_file())


if __name__ == "__main__":
    unittest.main()
