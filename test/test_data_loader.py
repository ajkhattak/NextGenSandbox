"""Checks on the divide attributes that sandbox --conf reads.

Run from the repository root with the Sandbox environment active:
    python -m unittest test.test_data_loader
"""
import contextlib
import io
import json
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
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from sandbox_workflow import schema  # noqa: E402
from sandbox_workflow.context import SandboxContext  # noqa: E402
from sandbox_workflow.data_loader import SandboxData, read_divide_attributes  # noqa: E402

GPKG = REPO / "test" / "input" / "01308000" / "data" / "gage_01308000.gpkg"


ALL_MODELS = ["NOM", "PET", "CFE", "SFT", "SMP", "CASAM", "TOPMODEL", "SNOW17", "SACSMA", "T-ROUTE"]


class TestHydrofabricMapping(unittest.TestCase):
    def test_it_lists_every_attribute_with_the_unit_the_code_expects(self):
        mapping = yaml.safe_load((REPO / schema.HYDROFABRIC_MAPPING).read_text())
        units = {name: unit for name, (_column, unit, *_default) in mapping["columns"].items()}
        self.assertEqual(units, {name: attribute.unit for name, attribute in schema.DIVIDE_ATTRIBUTES.items()})

    def test_the_test_geopackage_has_the_columns(self):
        table = gpd.read_file(GPKG, layer="divide-attributes")
        mapping = schema.read_mapping(REPO / schema.HYDROFABRIC_MAPPING)
        found, missing = schema.find_columns(table, list(schema.DIVIDE_ATTRIBUTES), mapping)
        self.assertEqual(missing, [])
        self.assertEqual(set(mapping) - set(found), {"vegetation_fractions"})

    def read(self, *entries):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mapping.yaml"
            path.write_text("columns:\n" + "".join(f"  {entry}\n" for entry in entries))
            return schema.read_mapping(path)

    def test_the_default_may_be_left_out(self):
        mapping = self.read("giuh: [my_giuh, min]", "soil_b: [bexp, dimensionless, 4]")
        self.assertIsNone(mapping["giuh"].default)
        self.assertEqual(mapping["soil_b"], schema.MappedColumn("bexp", "dimensionless", 4))

    def test_a_default_is_a_number_or_an_attribute_with_the_same_unit(self):
        for default, others in (
            ("1e-5", []),  # YAML reads this as text; 1.0e-5 is a number
            ("no_such_attribute", []),
            ("elevation", ["elevation: [elev, cm, 4]"]),
            ("soil_b", ["soil_b: [bexp, m/s, soil_ksat]"]),
        ):
            with self.subTest(default), self.assertRaisesRegex(ValueError, "default of soil_ksat"):
                self.read(f"soil_ksat: [ksat, m/s, {default}]", *others)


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

    def load(self, gpkg, parquet, models=ALL_MODELS):
        ctx = SimpleNamespace(
            ngen_dir="", sandbox_dir=REPO, verbosity=0, schema_type="noaa-owp", ensemble_enabled=False,
            divide_attributes=parquet, formulation_models=models,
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

    def assert_stops(self, message, gpkg=GPKG, parquet=None, models=ALL_MODELS):
        with self.assertRaises(SystemExit) as stop:
            self.load(gpkg, parquet, models)
        self.assertIn(message, str(stop.exception))
        return str(stop.exception)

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
        message = self.assert_stops("no columns for these divide attributes", parquet=self.parquet)
        self.assertIn("soil_b (column mode.bexp_soil_layers_stag.1), needed by CFE, SFT, SMP", message)
        self.assertNotIn("giuh", message)

    def test_columns_that_no_chosen_model_reads_are_not_needed(self):
        gpkg = self.edited(*(
            f'ALTER TABLE "divide-attributes" DROP COLUMN "{column}"'
            for column in ("mean.slope", "terrain_slope", "terrain_aspect", "twi", "width_dist")
        ))
        loaded = self.load(gpkg, None, ["PET", "CFE", "T-ROUTE"]).gdf
        self.assertNotIn("terrain_slope", loaded)
        self.assertIn("giuh", loaded)

    def test_soil_slope_does_not_stand_in_for_the_terrain_slope(self):
        gpkg = self.edited('ALTER TABLE "divide-attributes" DROP COLUMN terrain_slope')
        message = self.assert_stops("terrain_slope, needed by NOM", gpkg=gpkg, models=["NOM", "CFE", "T-ROUTE"])
        self.assertIn("https://zenodo.org/records/25584824", message)
        self.assertIn("compute_divide_attributes: true", message)

    def test_lstm_and_dhbv_need_no_attributes_in_the_geopackage(self):
        loaded = self.load(self.without_layer(), None, ["LSTM", "T-ROUTE"])
        self.assertEqual(list(loaded.gdf.index), self.ids)
        self.assertIn("divide_area", loaded.gdf)

    def test_names_with_an_equals_sign_are_the_same_columns(self):
        renamed = self.edited(*(
            f'ALTER TABLE "divide-attributes" RENAME COLUMN "{column}" TO "{column.replace("_stag.", "_stag=")}"'
            for column in self.layer.columns if "_stag." in column
        ))
        pd.testing.assert_frame_equal(
            pd.DataFrame(self.load(renamed, None).gdf), pd.DataFrame(self.load(GPKG, None).gdf)
        )

    def test_empty_values_are_filled_and_units_converted(self):
        first, second = self.ids[:2]
        columns = ("mode.bexp_soil_layers_stag.1", "mean.Zmax", "mean.Coeff", "mean.elevation", "mode.ISLTYP")
        empty = ", ".join(f'"{column}" = NULL' for column in columns)
        gpkg = self.edited(
            f'UPDATE "divide-attributes" SET {empty} WHERE divide_id = \'{first}\'',
            'UPDATE "divide-attributes" SET "mean.Zmax" = 50, "mean.Coeff" = 0.005, "mean.elevation" = 12000, '
            f'"mean.impervious" = 25, "mode.bexp_soil_layers_stag.1" = 0 WHERE divide_id = \'{second}\'',
        )
        with contextlib.redirect_stdout(io.StringIO()):
            loaded = self.load(gpkg, None).gdf
        self.assertEqual(loaded.loc[first, "soil_b"], 16)
        self.assertEqual(loaded.loc[first, "soil_type"], 1)
        self.assertEqual(loaded.loc[first, "gw_max_storage"], 0.01)
        self.assertEqual(loaded.loc[first, "elevation"], 4)
        self.assertEqual(loaded.loc[second, "gw_max_storage"], 0.05)
        self.assertAlmostEqual(loaded.loc[second, "gw_coeff"], 0.005 * 3600 / 7337700)
        self.assertEqual(loaded.loc[second, "elevation"], 120)
        self.assertEqual(loaded.loc[second, "impervious"], 0.25)
        self.assertEqual(loaded.loc[second, "soil_b"], loaded["soil_b"].min())
        self.assertGreater(loaded.loc[second, "soil_b"], 0)
        self.assertEqual(set(loaded["soil_refkdt"]), {3.0})

    def test_a_default_that_is_used_is_reported(self):
        gpkg = self.edited(
            f'UPDATE "divide-attributes" SET "mean.Zmax" = NULL WHERE divide_id = \'{self.ids[0]}\''
        )
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.load(gpkg, None)
        self.assertEqual(
            output.getvalue().strip(),
            f"NOTE: gw_max_storage (column mean.Zmax) is empty for 1 of {len(self.ids)} divides; "
            "using the default, 10.",
        )

    def test_an_empty_value_without_a_default_stops(self):
        gpkg = self.edited(f"UPDATE \"divide-attributes\" SET giuh = NULL WHERE divide_id = '{self.ids[1]}'")
        message = self.assert_stops("without a default", gpkg=gpkg)
        self.assertIn(f"giuh: 1 of {len(self.ids)} divides, for example {self.ids[1]}", message)
        self.load(gpkg, None, ["NOM", "PET"])

    def test_empty_vegetation_fractions_take_the_vegetation_type(self):
        first, second = self.ids[:2]
        tiles = json.dumps([{"v": 14, "frequency": 0.6}, {"v": 18, "frequency": 0.4}])
        gpkg = self.edited(
            'ALTER TABLE "divide-attributes" ADD COLUMN IVGTYP_nlcd TEXT',
            f"UPDATE \"divide-attributes\" SET IVGTYP_nlcd = '{tiles}'",
            f'UPDATE "divide-attributes" SET IVGTYP_nlcd = NULL, "mode.IVGTYP" = 7 WHERE divide_id = \'{first}\'',
        )
        with contextlib.redirect_stdout(io.StringIO()):
            loaded = self.load(gpkg, None).gdf["vegetation_fractions"]
        self.assertEqual(json.loads(loaded[first]), [{"v": 7, "frequency": 1.0}])
        self.assertEqual(json.loads(loaded[second]), json.loads(tiles))

    def test_one_vegetation_type_has_a_fraction_of_1(self):
        tiles = json.dumps([{"v": 14, "frequency": 0.6}, {"v": 18, "frequency": 0.4}])
        for column_type, value, expected in (("REAL", "14", [{"v": 14, "frequency": 1.0}]),
                                             ("TEXT", f"'{tiles}'", json.loads(tiles))):
            with self.subTest(column_type):
                loaded = self.load(self.edited(
                    f'ALTER TABLE "divide-attributes" ADD COLUMN IVGTYP_nlcd {column_type}',
                    f'UPDATE "divide-attributes" SET IVGTYP_nlcd = {value}',
                ), None).gdf
                self.assertEqual(json.loads(loaded["vegetation_fractions"].iloc[0]), expected)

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
