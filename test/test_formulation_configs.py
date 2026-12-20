"""Generate configurations for every supported formulation on the test basin.

For each formulation listed by ``sandbox --formulations``, this runs the
``sandbox --conf`` step on the small geopackage in ``test/input/01308000``, then
``sandbox --run --dryrun``, which writes the ngen-cal configuration and runs the
workflow's own pre-run checks without starting ngen. Both a control run and
calibration with validation are covered. The test checks that both steps finish
and that the files they write hang together: the realizations and ngen-cal
configurations load, and every file they point to exists.

No ngen build, network access, or saved expected outputs are needed. Shared
libraries, the forcing file, and trained LSTM and dHBV models are stand-ins
created in a temporary folder. The three model parameter tables that config
generation reads (Noah-OWP-Modular SOILPARM.TBL and MPTABLE.TBL, and the CASAM
soil table) come from a built ngen (``NGEN_DIR``) or from the folder named by
``SANDBOX_TEST_MODEL_TABLES``; ``test/fetch_model_tables.sh`` downloads them at
the commits pinned in ``scripts/bootstrap/build_models.sh``. Without either,
the test is skipped.
"""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

REPO = Path(__file__).resolve().parents[1]
GAGE_ID = "01308000"
GPKG = REPO / "test" / "input" / GAGE_ID / "data" / f"gage_{GAGE_ID}.gpkg"
BASE_CONFIG = REPO / "examples" / "tutorial" / "2_online" / "sandbox_config.yaml"

# Model parameter tables read during config generation, by location in an ngen build.
MODEL_TABLES = {
    "SOILPARM.TBL": "extern/noah-owp-modular/noah-owp-modular/parameters",
    "MPTABLE.TBL": "extern/noah-owp-modular/noah-owp-modular/parameters",
    "vG_params_stat_nom_ordered.dat": "extern/CASAM/CASAM/data",
}

# ML models are never calibrated: the workflow runs formulations that include
# them as control runs (sandbox_workflow.context.ML_MODELS).
CONTROL_ONLY = ("LSTM", "DHBV")

TASKS = {
    "control": {
        "tasks": ["control"],
        "time": {
            "control": {"start": "2016-10-01 00:00:00", "spinup": "0 hours", "end": "2016-10-02 23:00:00"},
        },
    },
    "calibration and validation": {
        "tasks": ["calibration", "validation"],
        "time": {
            "calibration": {"start": "2016-10-01 00:00:00", "spinup": "1 day", "evaluation": "2 days"},
            "validations": [
                {"name": "validation", "start": "2016-10-05 00:00:00", "spinup": "1 day", "evaluation": "2 days"},
            ],
        },
    },
}


def find_model_tables():
    """Return {table name: path}, from SANDBOX_TEST_MODEL_TABLES or a built ngen, or None."""
    candidates = []
    if os.environ.get("SANDBOX_TEST_MODEL_TABLES"):
        folder = Path(os.environ["SANDBOX_TEST_MODEL_TABLES"])
        candidates.append({name: folder / name for name in MODEL_TABLES})
    if os.environ.get("NGEN_DIR"):
        ngen_dir = Path(os.environ["NGEN_DIR"])
        candidates.append({name: ngen_dir / where / name for name, where in MODEL_TABLES.items()})
    for tables in candidates:
        if all(path.is_file() for path in tables.values()):
            return tables
    return None


def write_stub_ngen(ngen_dir: Path, tables: dict) -> None:
    """An ngen folder with empty shared libraries and the real parameter tables."""
    from sandbox_workflow.model_instances import DEFAULT_MODEL_INSTANCES

    suffix = "so" if sys.platform.startswith("linux") else "dylib"
    repos = {i.repo_name for instances in DEFAULT_MODEL_INSTANCES.values() for i in instances if i.repo_name}
    for repo in repos:
        # Most libraries sit under extern/<repo>/<repo>; SLOTH and TOPMODEL under extern/<repo>.
        for root in (ngen_dir / "extern" / repo / repo, ngen_dir / "extern" / repo):
            (root / "cmake_build").mkdir(parents=True, exist_ok=True)
            (root / "cmake_build" / f"lib{repo.lower()}.{suffix}").touch()
    for name, source in tables.items():
        target = ngen_dir / MODEL_TABLES[name]
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target / name)


def write_stub_forcing(path: Path) -> None:
    """A NetCDF forcing file whose time axis covers every test period."""
    import numpy as np
    import pandas as pd
    import xarray as xr

    times = pd.date_range("2016-10-01", "2016-10-10", freq="h")
    seconds = ((times - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")).to_numpy(dtype="float64")
    xr.Dataset(
        {"Time": (("catchment-id", "time"), seconds[np.newaxis, :], {"units": "seconds since 1970-01-01 00:00:00"})}
    ).to_netcdf(path)


def write_attributes(path: Path, columns, catchments) -> None:
    import pandas as pd

    frame = pd.DataFrame({column: [1.0] * len(catchments) for column in sorted(set(columns))})
    frame.insert(0, "divide_id", catchments)
    frame.to_parquet(path)


def write_stub_ml_models(data_dir: Path, catchments) -> None:
    """Trained-model stand-ins at the locations the LSTM and dHBV basefiles name."""
    lstm = yaml.safe_load((REPO / "configs/basefiles/config_lstm.yaml").read_text())
    training = lstm["static_attributes"]["training"]
    run_dir = (data_dir / "lstm" / lstm["train_cfg_file"]).parent
    (run_dir / "train_data").mkdir(parents=True)
    (run_dir / "config.yml").write_text(yaml.safe_dump({"static_attributes": list(training), "epochs": 1}))
    (run_dir / "train_data" / "train_data_scaler.yml").write_text("{}\n")
    (run_dir / "model_epoch001.pt").touch()
    write_attributes(
        data_dir / "lstm" / lstm["attributes_file"],
        list(training.values()) + list(lstm["static_attributes"].get("bmi", {}).values()),
        catchments,
    )

    dhbv = yaml.safe_load((REPO / "configs/basefiles/config_dhbv.yaml").read_text())
    model_dir = data_dir / "dhbv2" / dhbv["model_dir"]
    model_dir.mkdir(parents=True)
    (model_dir / "config.yaml").write_text("{}\n")
    attributes = model_dir / Path(dhbv.get("attributes_file") or "dhbv_attrs.parquet").name
    write_attributes(attributes, dhbv["static_attributes"]["training"].values(), catchments)


def referenced_files(value, catchments):
    """Yield the files a realization points to, with {{id}} filled in."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"init_config", "library_file", "t_route_config_file_with_path", "path"} and isinstance(item, str):
                if "{{id}}" in item:
                    for catchment in catchments:
                        yield key, item.replace("{{id}}", catchment)
                elif item:
                    yield key, item
            else:
                yield from referenced_files(item, catchments)
    elif isinstance(value, list):
        for item in value:
            yield from referenced_files(item, catchments)


class TestFormulationConfigs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tables = find_model_tables()
        if tables is None and os.environ.get("SANDBOX_TEST_MODEL_TABLES"):
            raise RuntimeError(
                "SANDBOX_TEST_MODEL_TABLES is set, but it does not hold "
                f"{', '.join(MODEL_TABLES)}. Run: bash test/fetch_model_tables.sh "
                f"{os.environ['SANDBOX_TEST_MODEL_TABLES']}"
            )
        if tables is None:
            raise unittest.SkipTest(
                "Model parameter tables not found. Build ngen (./bootstrap.sh --ngen --models) and set "
                "NGEN_DIR, or download them with: bash test/fetch_model_tables.sh <folder> and set "
                "SANDBOX_TEST_MODEL_TABLES=<folder>"
            )
        import geopandas as gpd

        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.catchments = sorted(gpd.read_file(GPKG, layer="divides")["divide_id"])
        write_stub_ngen(cls.root / "ngen", tables)
        write_stub_forcing(cls.root / "forcing.nc")
        write_stub_ml_models(cls.root / "data", cls.catchments)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write_config(self, folder: Path, models: str, task: dict) -> Path:
        input_dir = folder / "input"
        (input_dir / GAGE_ID / "data").mkdir(parents=True)
        shutil.copy(GPKG, input_dir / GAGE_ID / "data")
        config = yaml.safe_load(BASE_CONFIG.read_text())
        config["general"]["input_dir"] = str(input_dir)
        config["general"]["output_dir"] = str(folder / "output")
        config["forcings"]["forcing_dir"] = str(self.root / "forcing.nc")
        config["forcings"]["rechunk"] = False
        name = re.sub(r"[^a-z0-9]+", "_", models.lower()).strip("_")
        config["formulations"] = {name: {"models": models}}
        config["simulation"]["label"] = name
        config["simulation"]["tasks"] = task["tasks"]
        config["simulation"]["time"] = task["time"]
        path = folder / "sandbox_config.yaml"
        path.write_text(yaml.safe_dump(config, sort_keys=False))
        return path

    def generate(self, config_path: Path):
        """Run sandbox --conf, then sandbox --run --dryrun."""
        from sandbox_workflow import driver, runner
        from sandbox_workflow.context import SandboxContext

        environment = {
            "NGEN_DIR": str(self.root / "ngen"),
            "SANDBOX_DATA_DIR": str(self.root / "data"),
            "SANDBOX_DIR": str(REPO),
        }
        previous = os.getcwd()
        log = io.StringIO()
        try:
            with (
                patch.dict(os.environ, environment),
                # T-ROUTE is a Python package built by ./bootstrap.sh --troute.
                patch("sandbox_workflow.helper.ensure_troute_available"),
                contextlib.redirect_stdout(log),
            ):
                ctx = SandboxContext(sandbox_dir=REPO, sandbox_config_path=str(config_path), mode="conf")
                ctx.initialize()
                generated = driver.Driver(ctx).main()
                os.chdir(previous)
                ctx = SandboxContext(
                    sandbox_dir=REPO, sandbox_config_path=str(config_path), mode="run", dryrun=True
                )
                ctx.initialize()
                runner.Runner(ctx).run()
        except BaseException as error:  # include sys.exit from the generators
            raise AssertionError(f"failed: {error!r}\n{log.getvalue()[-3000:]}") from error
        finally:
            os.chdir(previous)  # the generators change folders
        self.assertEqual(generated, 1, log.getvalue()[-3000:])

    def check_outputs(self, output_dir: Path, models: str, task_name: str):
        realizations = sorted(output_dir.rglob("realization_*.json"))
        expected = 1 if task_name == "control" else 2
        self.assertEqual(len(realizations), expected, [str(path) for path in realizations])

        for realization_path in realizations:
            realization = json.loads(realization_path.read_text())
            missing = [
                f"{key}: {path}"
                for key, path in referenced_files(realization, self.catchments)
                if not Path(path).exists()
            ]
            self.assertEqual(missing, [], f"{realization_path.name} points to missing files")
            if "T-ROUTE" in models:
                self.assertIn("routing", realization, realization_path.name)

        if "SMP" in models:
            # SMP's soil storage model must match the model it is coupled with.
            expected_storage = "conceptual" if "CFE" in models else "layered"
            for path in output_dir.rglob("smp_cfg_cat-*.txt"):
                self.assertIn(f"soil_storage_model={expected_storage}", path.read_text(), path.name)

        if task_name != "control":
            # The dry run writes the calibration's ngen-cal configuration; validation
            # needs a finished calibration, so its configuration is not written.
            written = sorted(output_dir.rglob("ngen-cal_calib_config.yaml"))
            self.assertEqual(len(written), 1, "expected one ngen-cal configuration")
            model = yaml.safe_load(written[0].read_text())["model"]
            for key in ("realization", "hydrofabric"):
                self.assertTrue(Path(model[key]).exists(), f"ngen-cal model.{key} is missing: {model[key]}")
            self.assertTrue(any(model.get("params", {}).values()), "ngen-cal configuration has no parameters")

    def test_every_supported_formulation(self):
        from sandbox_workflow.formulations_registry import get_supported_formulations

        formulations = get_supported_formulations()
        self.assertTrue(formulations)
        for models in formulations:
            for task_name, task in TASKS.items():
                if task_name != "control" and any(model in models for model in CONTROL_ONLY):
                    continue
                with self.subTest(formulation=models, task=task_name):
                    folder = self.root / "runs" / f"{re.sub(r'[^A-Za-z0-9]+', '_', models)}_{task['tasks'][0]}"
                    config_path = self.write_config(folder, models, task)
                    self.generate(config_path)
                    self.check_outputs(folder / "output", models, task_name)

    def test_ml_formulations_run_as_control(self):
        # Asked for calibration and validation, an ML formulation runs as a control run.
        task = {
            "tasks": ["calibration", "validation"],
            "time": {**TASKS["calibration and validation"]["time"], **TASKS["control"]["time"]},
        }
        for models in ("LSTM,T-ROUTE", "DHBV,T-ROUTE"):
            with self.subTest(formulation=models):
                folder = self.root / "runs" / f"{re.sub(r'[^A-Za-z0-9]+', '_', models)}_asked_calibration"
                self.generate(self.write_config(folder, models, task))
                self.check_outputs(folder / "output", models, "control")
                self.assertEqual(list((folder / "output").rglob("ngen-cal_calib_config.yaml")), [])

    def test_cfe_spatial_parameters_stop_config_generation(self):
        # CFE spatial parameters are not ready yet: --conf must stop with a clear message.
        real_safe_load = yaml.safe_load

        def with_spatial(stream):
            data = real_safe_load(stream)
            if isinstance(data, dict) and "surface_runoff_scheme" in data:  # a CFE basefile
                data["spatial"] = ["refkdt"]
            return data

        folder = self.root / "runs" / "cfe_spatial"
        config_path = self.write_config(folder, "PET,CFE,T-ROUTE", TASKS["control"])
        with patch("sandbox_workflow.models.cfe.yaml.safe_load", side_effect=with_spatial):
            with self.assertRaises(AssertionError) as caught:
                self.generate(config_path)
        message = str(caught.exception)
        self.assertIn("CFE spatial parameters are not ready yet", message)
        self.assertIn("config_cfe-s.yaml has a 'spatial:' section (refkdt)", message)
        self.assertEqual(list((folder / "output").rglob("cfe_cfg_cat-*.txt")), [])


if __name__ == "__main__":
    unittest.main()
