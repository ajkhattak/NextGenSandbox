"""Checks on the divide attributes that sandbox --conf reads.

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_data_loader
"""
import contextlib
import io
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import schema  # noqa: E402
from sandbox_workflow.context import SandboxContext  # noqa: E402
from sandbox_workflow.data_loader import SandboxData, read_divide_attributes, stop_if_attributes_missing  # noqa: E402

GPKG = REPO / "test" / "input" / "01308000" / "data" / "gage_01308000.gpkg"


class TestDerivedDivideAttributes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.attributes = gpd.read_file(GPKG, layer="divide-attributes")

    def test_geopackage_with_attributes_passes(self):
        params = schema.get_schema_model_attributes(self.attributes)
        stop_if_attributes_missing(params, GPKG)

    def test_geopackage_without_attributes_stops_with_advice(self):
        # Lynker Spatial's original geopackage lacks the attributes that
        # subsetting computes; its dist_4.twi still serves as twi.
        computed = ["twi", "width_dist", "giuh", "N_nash_surface", "K_nash_surface",
                    "terrain_slope", "terrain_aspect"]
        params = schema.get_schema_model_attributes(self.attributes.drop(columns=computed))
        with self.assertRaises(SystemExit) as stop:
            stop_if_attributes_missing(params, "conus.gpkg")
        message = str(stop.exception)
        self.assertIn("conus.gpkg has no width_dist, giuh, N_nash_surface, K_nash_surface", message)
        self.assertIn("https://zenodo.org/records/25265509", message)
        self.assertIn("compute_divide_attributes: true", message)


class TestDivideAttributesParquet(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.parquet = self.folder / "region.parquet"
        self.layer = pd.DataFrame(gpd.read_file(GPKG, layer="divide-attributes")).drop(
            columns="geometry", errors="ignore"
        )
        self.ids = list(gpd.read_file(GPKG, layer="divides").divide_id)

    def write_region(self, attributes=None):
        """A regional file: the basin's divides in another order, among others."""
        attributes = self.layer if attributes is None else attributes
        others = attributes.assign(divide_id=[f"cat-other-{i}" for i in range(len(attributes))])
        pd.concat([others, attributes.iloc[::-1]]).to_parquet(self.parquet, index=False)

    def load(self, gpkg, parquet):
        ctx = SimpleNamespace(
            ngen_dir="", verbosity=0, schema_type="noaa-owp", ensemble_enabled=False, divide_attributes=parquet
        )
        with mock.patch.object(SandboxData, "get_soil_class_NWM", return_value=(None, None)):
            return SandboxData(ctx, "01308000", gpkg, self.folder)

    def without_layer(self):
        gpkg = self.folder / "gage_01308000.gpkg"
        shutil.copy(GPKG, gpkg)
        connection = sqlite3.connect(gpkg)
        connection.execute('DROP TABLE "divide-attributes"')
        connection.execute("DELETE FROM gpkg_contents WHERE table_name = 'divide-attributes'")
        connection.commit()
        connection.close()
        return gpkg

    def test_parquet_gives_the_same_attributes_as_the_layer(self):
        self.write_region()
        from_layer = self.load(GPKG, None)
        from_parquet = self.load(self.without_layer(), self.parquet)
        self.assertEqual(from_parquet.catids, from_layer.catids)
        pd.testing.assert_frame_equal(pd.DataFrame(from_parquet.gdf), pd.DataFrame(from_layer.gdf))

    def test_each_divide_keeps_its_own_shape(self):
        self.write_region()
        shapes = gpd.read_file(GPKG, layer="divides").to_crs("EPSG:4326").set_index("divide_id").geometry
        loaded = self.load(GPKG, self.parquet).gdf.geometry
        self.assertTrue(all(loaded[i].equals(shapes[i]) for i in self.ids))

    def edited(self, *statements):
        gpkg = self.folder / "edited.gpkg"
        shutil.copy(GPKG, gpkg)
        connection = sqlite3.connect(gpkg)
        for (trigger,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            connection.execute(f'DROP TRIGGER "{trigger}"')
        for statement in statements:
            connection.execute(statement)
        connection.commit()
        connection.close()
        return gpkg

    def test_length_comes_from_the_flowpath_when_divides_have_none(self):
        expected = self.load(GPKG, None).gdf["flowpath_length"]
        loaded = self.load(self.edited("ALTER TABLE divides DROP COLUMN lengthkm"), None).gdf["flowpath_length"]
        self.assertGreater(expected.nunique(), 1)
        pd.testing.assert_series_equal(loaded, expected)

    def test_length_of_the_divide_is_used_first(self):
        gpkg = self.edited("UPDATE flowpaths SET lengthkm = 99")
        self.assertNotIn(99, list(self.load(gpkg, None).gdf["flowpath_length"]))

    def test_landscape_divides_are_skipped_and_need_no_attributes(self):
        landscape = self.ids[0]
        gpkg = self.edited(
            f"UPDATE divides SET type = 'landscape', divide_id = 'lnd-1' WHERE divide_id = '{landscape}'",
            f"DELETE FROM \"divide-attributes\" WHERE divide_id = '{landscape}'",
        )
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            loaded = self.load(gpkg, None)
        self.assertEqual(list(loaded.gdf.index), self.ids[1:])
        self.assertEqual([f"cat-{i}" for i in loaded.catids], self.ids[1:])
        self.assertIn(f"skipping 1 of {len(self.ids)} divides", output.getvalue())

    def test_only_landscape_divides_stop(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assert_stops("only landscape divides", gpkg=self.edited("UPDATE divides SET type = 'landscape'"))

    def assert_stops(self, message, gpkg=GPKG, parquet=None):
        with self.assertRaises(SystemExit) as stop:
            self.load(gpkg, parquet)
        self.assertIn(message, str(stop.exception))

    def test_missing_divides_stop(self):
        self.write_region(self.layer.iloc[1:])
        self.assert_stops(f"no attributes for 1 of the {len(self.ids)} divides", parquet=self.parquet)

    def test_repeated_divides_stop(self):
        self.write_region(pd.concat([self.layer, self.layer.iloc[:1]]))
        self.assert_stops("more than one row for 1 divides", parquet=self.parquet)

    def test_terrain_attributes_alone_stop(self):
        terrain = ["divide_id", "giuh", "twi", "width_dist", "N_nash_surface", "K_nash_surface",
                   "terrain_slope", "terrain_aspect"]
        self.write_region(self.layer[terrain])
        self.assert_stops("has no columns for soil_b,", parquet=self.parquet)

    def test_no_layer_and_no_parquet_stops_with_advice(self):
        self.assert_stops("Set general.divide_attributes", gpkg=self.without_layer())

    def test_attributes_come_in_the_order_asked_for(self):
        self.write_region()
        self.assertEqual(list(read_divide_attributes(GPKG, self.ids, self.parquet).index), self.ids)

    def test_the_file_is_checked_before_conf_but_not_for_run(self):
        def context(path, mode="conf"):
            ctx = SandboxContext(REPO, "unused.yaml", mode=mode)
            ctx.sandbox_config = {"general": {"divide_attributes": path}}
            ctx.load_divide_attributes_config()
            return ctx.divide_attributes

        self.assertIsNone(context(None))
        with self.assertRaisesRegex(FileNotFoundError, "general.divide_attributes does not exist"):
            context(str(self.parquet))
        with self.assertRaisesRegex(ValueError, "must be a .parquet file"):
            context(str(GPKG))
        self.assertEqual(context(str(self.parquet), mode="run"), self.parquet)
        self.write_region()
        self.assertEqual(context(str(self.parquet)), self.parquet)


if __name__ == "__main__":
    unittest.main()
