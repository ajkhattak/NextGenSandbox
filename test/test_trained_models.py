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
    "dhbv_2_mts_ep24.pt": b"weights 24",
    "dhbv_2_mts_ep30.pt": b"weights 30",
}
ATTRIBUTES = b"PAR1 attributes PAR1"


def model_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("dhbv_2_mts/", b"")
        for name, content in MODEL_FILES.items():
            zf.writestr(f"dhbv_2_mts/{name}", content)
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
        self.server = Server({"/dhbv_2_mts.zip": body, "/dhbv_attrs.parquet": ATTRIBUTES})
        self.addCleanup(self.server.close)
        for name, value in (
            (
                "DHBV_MODEL",
                dataclasses.replace(
                    datasets.DHBV_MODEL,
                    url=f"{self.server.base}/dhbv_2_mts.zip",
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
        ):
            patcher = mock.patch.object(datasets, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        downloads = mock.patch.dict(datasets.DOWNLOADS, {"dhbv": (datasets.DHBV_MODEL, datasets.DHBV_ATTRIBUTES)})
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
        expected = self.data / "dhbv2" / "dhbv_2_mts" / "model" / "dhbv_2_mts"
        self.assertEqual(model_dir, expected)
        self.assertEqual(attributes, expected / "dhbv_attrs.parquet")
        self.assertEqual(sorted(p.name for p in expected.iterdir()), sorted([*MODEL_FILES, "dhbv_attrs.parquet"]))
        self.assertEqual((expected / "config.yaml").read_bytes(), MODEL_FILES["config.yaml"])
        self.assertEqual(attributes.read_bytes(), ATTRIBUTES)
        self.assertEqual(sorted(p.name for p in expected.parent.iterdir()), ["dhbv_2_mts"])  # no leftovers
        self.dhbv_files(download=True)
        self.assertEqual(self.server.requests, 2)

    def test_unpacking_the_model_keeps_an_attributes_file_already_there(self):
        folder = self.data / "dhbv2" / "dhbv_2_mts" / "model" / "dhbv_2_mts"
        folder.mkdir(parents=True)
        (folder / "dhbv_attrs.parquet").write_bytes(b"my attributes")
        _, attributes = self.dhbv_files(download=True)
        self.assertEqual(attributes.read_bytes(), b"my attributes")
        self.assertEqual(self.server.requests, 1)  # only the model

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
        self.assertIn(str(missing), message)
        self.assertIn("set model_dir: dhbv_2_mts/model/dhbv_2_mts", message)
        self.assertEqual(self.server.requests, 0)

    def test_model_installed_in_the_dhbv2_submodule_is_used(self):
        # where dHBV's own instructions install the model
        installed = self.sandbox / "extern/dhbv2/ngen_resources/data/dhbv_2_mts/model/dhbv_2_mts"
        installed.mkdir(parents=True)
        (installed / "config.yaml").write_text("{}")
        (installed / "dhbv_attrs.parquet").write_bytes(ATTRIBUTES)
        model_dir, attributes = self.dhbv_files(download=True)
        self.assertEqual((model_dir, attributes), (installed, installed / "dhbv_attrs.parquet"))
        self.assertEqual(self.server.requests, 0)

    def test_missing_attributes_next_to_an_installed_model_suggest_the_download(self):
        installed = self.sandbox / "extern/dhbv2/ngen_resources/data/dhbv_2_mts/model/dhbv_2_mts"
        installed.mkdir(parents=True)
        (installed / "config.yaml").write_text("{}")
        with self.assertRaises(trained_models.TrainedModelError) as caught:
            self.dhbv_files(download=True)
        message = str(caught.exception)
        self.assertIn("dHBV attributes file not found", message)
        self.assertIn(str(installed / "dhbv_attrs.parquet"), message)
        self.assertIn("sandbox download dhbv", message)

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
