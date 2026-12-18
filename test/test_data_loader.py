"""Checks on the divide attributes that sandbox --conf reads from a geopackage.

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_data_loader
"""
import sys
import unittest
from pathlib import Path

import geopandas as gpd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import schema  # noqa: E402
from sandbox_workflow.data_loader import stop_if_derived_attributes_missing  # noqa: E402

GPKG = REPO / "test" / "input" / "01308000" / "data" / "gage_01308000.gpkg"


class TestDerivedDivideAttributes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.attributes = gpd.read_file(GPKG, layer="divide-attributes")

    def test_geopackage_with_attributes_passes(self):
        params = schema.get_schema_model_attributes(self.attributes)
        stop_if_derived_attributes_missing(params, GPKG)

    def test_geopackage_without_attributes_stops_with_advice(self):
        # Lynker Spatial's original geopackage lacks the attributes that
        # subsetting computes; its dist_4.twi still serves as twi.
        computed = ["twi", "width_dist", "giuh", "N_nash_surface", "K_nash_surface",
                    "terrain_slope", "terrain_aspect"]
        params = schema.get_schema_model_attributes(self.attributes.drop(columns=computed))
        with self.assertRaises(SystemExit) as stop:
            stop_if_derived_attributes_missing(params, "conus.gpkg")
        message = str(stop.exception)
        self.assertIn("conus.gpkg has no width_dist, giuh, N_nash_surface, K_nash_surface", message)
        self.assertIn("https://zenodo.org/records/25265509", message)
        self.assertIn("compute_divide_attributes: true", message)


if __name__ == "__main__":
    unittest.main()
