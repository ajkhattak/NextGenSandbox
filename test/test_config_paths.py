"""Paths in a configuration, taken from its file's folder (src/sandbox_workflow/config_paths.py).

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_config_paths
"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import config_paths  # noqa: E402

BASE = Path("/project/configs")


def config_with(keys, value):
    """A configuration with ``value`` at ``keys`` ("[]" makes a one-item list)."""
    config = {}
    node = config
    for index, key in enumerate(keys[:-1]):
        following = keys[index + 1]
        if key == "[]":
            continue
        if following == "[]":
            item = {}
            node[key] = [item]
            node = item
        else:
            node = node.setdefault(key, {})
    node[keys[-1]] = value
    return config


def value_at(config, keys):
    node = config
    for key in keys:
        node = node[0] if key == "[]" else node[key]
    return node


def concrete(keys):
    return tuple("streamflow" if key == "*" else key for key in keys)


class TestEveryPathKey(unittest.TestCase):
    def test_a_relative_path_is_taken_from_the_folder(self):
        for keys, real in config_paths.PATH_KEYS:
            keys = concrete(keys)
            with self.subTest(key=".".join(keys)):
                config = config_with(keys, "data/thing")
                resolved = config_paths.resolve_config_paths(config, BASE)
                expected = BASE / "data" / "thing"
                self.assertEqual(value_at(resolved, keys), str(expected.resolve() if real else expected))
                self.assertEqual(value_at(config, keys), "data/thing")  # the input is not changed

    def test_full_paths_and_tilde(self):
        for keys, real in config_paths.PATH_KEYS:
            keys = concrete(keys)
            with self.subTest(key=".".join(keys)):
                resolved = config_paths.resolve_config_paths(config_with(keys, "/abs/thing"), BASE)
                self.assertEqual(value_at(resolved, keys), str(Path("/abs/thing").resolve() if real else "/abs/thing"))
                resolved = config_paths.resolve_config_paths(config_with(keys, "~/thing"), BASE)
                home = Path("~/thing").expanduser()
                self.assertEqual(value_at(resolved, keys), str(home.resolve() if real else home))


class TestLeftAsWritten(unittest.TestCase):
    def test_values_the_check_or_the_step_handles(self):
        for value in ("", "  ", "<path_to_input_directory>", "$HOME/inputs",
                      "s3://bucket/dem.vrt", "/vsicurl/https://host/dem.tif", 12, None):
            with self.subTest(value=value):
                config = {"general": {"input_dir": value}, "subsetting": {"dem": {"input_file": value}}}
                resolved = config_paths.resolve_config_paths(config, BASE)
                self.assertEqual(resolved, config)

    def test_gage_placeholders_stay_in_a_resolved_path(self):
        config = {"forcings": {"forcing_dir": "forcing/*<gage_id>*.nc"}}
        resolved = config_paths.resolve_config_paths(config, BASE)
        self.assertEqual(resolved["forcings"]["forcing_dir"], str(BASE / "forcing" / "*<gage_id>*.nc"))

    def test_keys_with_a_base_of_their_own_are_left_alone(self):
        config = {
            "subsetting": {"dem": {"output_dir": "dem"}},
            "simulation": {"outputs": {"metadata": {"file": "meta.yml", "index_dir": "index"}}},
            "formulations": {"cfe": {"model_instances": {"CFE": [{"basefile": "config_cfe.yaml"}]}}},
        }
        self.assertEqual(config_paths.resolve_config_paths(config, BASE), config)

    def test_not_a_mapping(self):
        self.assertIsNone(config_paths.resolve_config_paths(None, BASE))
        self.assertEqual(config_paths.resolve_config_paths([1], BASE), [1])


class TestRelativePaths(unittest.TestCase):
    def test_lists_the_keys_to_resolve(self):
        config = {
            "general": {"input_dir": "../input", "output_dir": "/abs/output"},
            "observations": {"streamflow": {"path": "obs/<gage_id>.csv"}, "et": {"path": "/abs/et.csv"}},
            "simulation": {"time": {"validations": [{"file": "periods.csv"}]}},
            "subsetting": {"hydrofabric": {"gpkg_path": "~/conus.gpkg"}},
        }
        self.assertEqual(
            sorted(config_paths.relative_paths(config)),
            [
                "general.input_dir",
                "observations.streamflow.path",
                "simulation.time.validations[0].file",
                "subsetting.hydrofabric.gpkg_path",
            ],
        )

    def test_none_for_full_paths(self):
        self.assertEqual(config_paths.relative_paths({"general": {"input_dir": "/abs"}}), [])
        self.assertEqual(config_paths.relative_paths(None), [])


if __name__ == "__main__":
    unittest.main()
