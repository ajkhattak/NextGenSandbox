import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd
import yaml

from sandbox_workflow.models.troute import TRouteConfigurationGenerator


class TestTRouteConfigurationGenerator(unittest.TestCase):
    def test_all_tasks_subset_single_netcdf_to_terminal_nexus_and_flowpaths(self):
        network = pd.DataFrame(
            {
                "id": ["wb-423185", "wb-423184"],
                "hl_uri": ["gages-02299950", None],
                "toid": ["nex-423186", "nex-423186"],
            }
        )
        attributes = {
            "key": "id",
            "downstream": "toid",
            "mainstem": "mainstem",
            "dx": "Length_m",
            "n": "n",
            "ncc": "nCC",
            "s0": "So",
            "bw": "BtmWdth",
            "waterbody": "WaterbodyID",
            "gages": "gage",
            "tw": "TopWdth",
            "twcc": "TopWdthCC",
            "musk": "MusK",
            "musx": "MusX",
            "cs": "ChSlp",
            "alt": "alt",
        }

        for task_type in (
            "calibration",
            "validation",
            "restart",
            "control",
        ):
            with (
                self.subTest(task_type=task_type),
                tempfile.TemporaryDirectory() as tmp,
            ):
                root = Path(tmp)
                config_dir = root / "configs"
                config_dir.mkdir()
                static_data = SimpleNamespace(
                    gdf=pd.DataFrame(),
                    catids=[],
                    config_dir=config_dir,
                    gpkg_file=str(root / "gage_02299950.gpkg"),
                    gage_id="02299950",
                    get_flowpath_attributes=lambda **kwargs: attributes,
                )
                context = SimpleNamespace(
                    sandbox_dir=Path(__file__).resolve().parents[1],
                    task_type=task_type,
                    per_formulation_nexus_files=False,
                    simulation_time={
                        "start_time": "2015-10-01 00:00:00",
                        "end_time": "2015-10-02 00:00:00",
                    },
                )
                generator = TRouteConfigurationGenerator(
                    context,
                    static_data,
                    root / "output",
                )

                with patch(
                    "sandbox_workflow.models.troute.gpd.read_file",
                    return_value=network,
                ):
                    generator.write_troute_input_files()

                subset_file = config_dir / "subset_output.yaml"
                troute_config = yaml.safe_load(
                    (config_dir / "troute_config.yaml").read_text()
                )
                netcdf_output = troute_config["output_parameters"]["netcdf_output"]

                self.assertEqual(
                    yaml.safe_load(subset_file.read_text()),
                    {
                        "nexuses": [423186],
                        "feature_ids": [423185, 423184],
                    },
                )
                self.assertEqual(netcdf_output["subset_file"], str(subset_file))
                expected_output = (
                    "troute_output_201510010000.nc"
                    if task_type != "control"
                    else str(
                        root
                        / "output"
                        / "outputs"
                        / "troute"
                        / "troute_output_201510010000.nc"
                    )
                )
                self.assertEqual(
                    netcdf_output["output_path"],
                    expected_output,
                )
                self.assertEqual(netcdf_output["output_interval"], 3600)
                self.assertNotIn("stream_output", troute_config["output_parameters"])

                forcing = troute_config["compute_parameters"][
                    "forcing_parameters"
                ]
                self.assertEqual(forcing["qlat_file_pattern_filter"], "nex-*")
                self.assertNotIn("qlat_input_file", forcing)
                self.assertEqual(forcing["max_loop_size"], 720)

    def test_per_formulation_nexus_output_uses_netcdf_forcing(self):
        network = pd.DataFrame(
            {
                "id": ["wb-423185"],
                "hl_uri": ["gages-02299950"],
                "toid": ["nex-423186"],
            }
        )
        attributes = {
            "key": "id",
            "downstream": "toid",
            "mainstem": "mainstem",
            "dx": "Length_m",
            "n": "n",
            "ncc": "nCC",
            "s0": "So",
            "bw": "BtmWdth",
            "waterbody": "WaterbodyID",
            "gages": "gage",
            "tw": "TopWdth",
            "twcc": "TopWdthCC",
            "musk": "MusK",
            "musx": "MusX",
            "cs": "ChSlp",
            "alt": "alt",
        }

        for task_type in ("calibration", "validation", "restart", "control"):
            with (
                self.subTest(task_type=task_type),
                tempfile.TemporaryDirectory() as tmp,
            ):
                root = Path(tmp)
                config_dir = root / "configs"
                config_dir.mkdir()
                static_data = SimpleNamespace(
                    gdf=pd.DataFrame(),
                    catids=[],
                    config_dir=config_dir,
                    gpkg_file=str(root / "gage_02299950.gpkg"),
                    gage_id="02299950",
                    get_flowpath_attributes=lambda **kwargs: attributes,
                )
                context = SimpleNamespace(
                    sandbox_dir=Path(__file__).resolve().parents[1],
                    task_type=task_type,
                    per_formulation_nexus_files=True,
                    simulation_time={
                        "start_time": "2015-10-01 00:00:00",
                        "end_time": "2015-10-02 00:00:00",
                    },
                )

                with patch(
                    "sandbox_workflow.models.troute.gpd.read_file",
                    return_value=network,
                ):
                    TRouteConfigurationGenerator(
                        context,
                        static_data,
                        root / "output",
                    ).write_troute_input_files()

                troute_config = yaml.safe_load(
                    (config_dir / "troute_config.yaml").read_text()
                )
                forcing = troute_config["compute_parameters"][
                    "forcing_parameters"
                ]
                expected_folder = (
                    "./"
                    if task_type != "control"
                    else str(root / "output" / "outputs" / "div")
                )
                self.assertEqual(forcing["qlat_input_folder"], expected_folder)
                self.assertEqual(
                    forcing["qlat_input_file"],
                    "formulation_default_nexuses.nc",
                )
                self.assertIsNone(forcing["qlat_file_pattern_filter"])
                self.assertEqual(forcing["max_loop_size"], 720)

    def test_max_loop_size_minus_one_uses_full_simulation(self):
        self.assertEqual(
            TRouteConfigurationGenerator._resolve_max_loop_size(-1, 86400),
            24,
        )
        self.assertEqual(
            TRouteConfigurationGenerator._resolve_max_loop_size(-1, 1),
            1,
        )

    def test_max_loop_size_preserves_positive_hours(self):
        self.assertEqual(
            TRouteConfigurationGenerator._resolve_max_loop_size(720, 86400),
            720,
        )

    def test_max_loop_size_rejects_invalid_values(self):
        for value in (True, 0, -2, 1.5, "720", None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    ValueError,
                    "must be -1 or a positive integer",
                ):
                    TRouteConfigurationGenerator._resolve_max_loop_size(
                        value,
                        86400,
                    )

    def test_terminal_flowpath_mask_rejects_missing_contributors(self):
        network = pd.DataFrame(
            {
                "id": ["wb-1"],
                "toid": ["nex-2"],
            }
        )

        with self.assertRaisesRegex(ValueError, "No contributing flowpaths"):
            TRouteConfigurationGenerator._terminal_flowpath_ids(
                network,
                "nex-3",
                key_column="id",
                downstream_column="toid",
                gpkg_file="/tmp/gage.gpkg",
            )

    def test_terminal_nexus_uses_explicit_gage_id(self):
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-03366000", "gages-02299950"],
                "toid": ["nex-1", "nex-423186"],
            }
        )

        result = TRouteConfigurationGenerator._terminal_nexus_id(
            network,
            "02299950",
            "/tmp/usgs-gage_02299950-ngen.gpkg",
        )

        self.assertEqual(result, "nex-423186")

    def test_terminal_nexus_reports_missing_gage(self):
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-03366000"],
                "toid": ["nex-1"],
            }
        )

        with self.assertRaisesRegex(
            ValueError,
            "No terminal nexus found for gage '02299950'",
        ):
            TRouteConfigurationGenerator._terminal_nexus_id(
                network,
                "02299950",
                "/tmp/custom.gpkg",
            )

    def test_terminal_nexus_uses_network_for_colocated_gages(self):
        flowpaths = pd.DataFrame(
            {
                "gage": ["02146315"],
                "gage_nex_id": ["nex-262234"],
            }
        )
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-02146315", "gages-02146300"],
                "toid": ["nex-262234", "nex-262234"],
            }
        )

        result = TRouteConfigurationGenerator._terminal_nexus_id(
            network,
            "02146300",
            "/tmp/gage_02146300.gpkg",
            flowpath_attributes_loader=Mock(return_value=flowpaths),
        )

        self.assertEqual(result, "nex-262234")

    def test_terminal_nexus_falls_back_to_flowpath_attributes(self):
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-03366000"],
                "toid": ["nex-1"],
            }
        )
        flowpaths = pd.DataFrame(
            {
                "gage": ["02299950"],
                "gage_nex_id": ["nex-423186"],
            }
        )

        flowpath_loader = Mock(return_value=flowpaths)
        result = TRouteConfigurationGenerator._terminal_nexus_id(
            network,
            "02299950",
            "/tmp/custom.gpkg",
            flowpath_attributes_loader=flowpath_loader,
        )

        self.assertEqual(result, "nex-423186")
        flowpath_loader.assert_called_once_with()

    def test_terminal_nexus_rejects_ambiguous_network_matches(self):
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-02146300", "gages-02146300"],
                "toid": ["nex-1", "nex-2"],
            }
        )

        with self.assertRaisesRegex(
            ValueError,
            "Multiple terminal nexuses found for gage '02146300'",
        ):
            TRouteConfigurationGenerator._terminal_nexus_id(
                network,
                "02146300",
                "/tmp/gage_02146300.gpkg",
            )

    def test_terminal_nexus_rejects_ambiguous_matches(self):
        network = pd.DataFrame(
            {
                "hl_uri": ["gages-03366000"],
                "toid": ["nex-3"],
            }
        )
        flowpaths = pd.DataFrame(
            {
                "gage": ["02299950", "02299950"],
                "gage_nex_id": ["nex-1", "nex-2"],
            }
        )

        with self.assertRaisesRegex(
            ValueError,
            "Multiple terminal nexuses found for gage '02299950'",
        ):
            TRouteConfigurationGenerator._terminal_nexus_id(
                network,
                "02299950",
                "/tmp/custom.gpkg",
                flowpath_attributes=flowpaths,
            )


if __name__ == "__main__":
    unittest.main()
