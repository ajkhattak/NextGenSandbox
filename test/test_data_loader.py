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


HYDROFABRIC_COLUMNS = yaml.safe_load((REPO / schema.HYDROFABRIC_MAPPING).read_text())["columns"]


class TestMappingFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "mapping.yaml"

    def read(self, text, models=(), ensemble=False):
        self.path.write_text(text)
        return schema.read_mapping(self.path, models, ensemble)

    def problems(self, text, models=(), ensemble=False):
        with self.assertRaises(schema.MappingError) as stop:
            self.read(text, models, ensemble)
        return str(stop.exception)

    def test_the_hydrofabric_mapping_lists_every_attribute(self):
        mapping = schema.load_mapping(REPO, None, ALL_MODELS, ensemble=True)
        self.assertEqual(list(mapping.columns), list(schema.DIVIDE_ATTRIBUTES))
        self.assertEqual(mapping.divide_id, "divide_id")

    def test_the_test_geopackage_has_the_columns(self):
        table = gpd.read_file(GPKG, layer="divide-attributes")
        mapping = schema.load_mapping(REPO, None, ALL_MODELS)
        found, missing = schema.find_columns(table.columns, list(schema.DIVIDE_ATTRIBUTES), mapping)
        self.assertEqual(missing, [])
        self.assertEqual(set(mapping.columns) - set(found), {"vegetation_fractions"})

    def test_the_default_and_the_id_column_may_be_left_out(self):
        mapping = self.read("columns:\n  giuh: [my_giuh, min]\n  soil_b: [bexp, dimensionless, 4]\n")
        self.assertEqual(mapping.divide_id, "divide_id")
        self.assertIsNone(mapping.columns["giuh"].default)
        self.assertEqual(mapping.columns["soil_b"], schema.MappedColumn("bexp", "dimensionless", 4))

    def test_every_attribute_stops_with_another_unit(self):
        for name, attribute in schema.DIVIDE_ATTRIBUTES.items():
            with self.subTest(name):
                message = self.problems(f"columns:\n  {name}: [mine, furlong]\n")
                self.assertIn(f"{name}: column mine is in furlong, but Sandbox needs {attribute.unit}", message)
                self.assertIn("Sandbox does not convert units yet", message)

    def test_every_problem_is_listed(self):
        message = self.problems(
            "divide: my_id\n"
            "columns:\n"
            "  elevation: [elev, m]\n"
            "  soil_ksat: [ksat]\n"
            "  soil_porosty: [por, m3/m3]\n"
            "  impervious: imperv\n"
            "  giuh: [giuh, min, 3]\n",
            ["PET", "CFE", "T-ROUTE"],
        )
        for problem in (
            "divide: is not a setting of this file",
            "elevation: column elev is in m, but Sandbox needs cm",
            "soil_ksat: has no unit; Sandbox needs m/s",
            "soil_porosty: is not an attribute that Sandbox uses; did you mean soil_porosity?",
            "impervious: must be [column, unit] or [column, unit, default], with the unit percent",
            "giuh: cannot have a default",
            "soil_porosity: is missing, needed by CFE",
            "vegetation_type: is missing, needed by PET",
        ):
            self.assertIn(problem, message)
        self.assertNotIn("terrain_slope", message)
        self.assertNotIn("vegetation_fractions", message)

    def test_an_ensemble_needs_the_vegetation_fractions(self):
        self.assertIn(
            "vegetation_fractions: is missing, needed by the ensemble",
            self.problems("columns: {}\n", ["CFE"], ensemble=True),
        )

    def test_a_default_is_a_number_or_an_attribute_with_the_same_unit(self):
        for default, others in (
            ("1e-5", ""),  # YAML reads this as text; 1.0e-5 is a number
            (".nan", ""),
            ("true", ""),
            ("no_such_attribute", ""),
            ("soil_ksat", ""),
            ("elevation", "  elevation: [elev, cm, 4]\n"),
        ):
            with self.subTest(default):
                message = self.problems(f"columns:\n  soil_ksat: [ksat, m/s, {default}]\n{others}")
                self.assertIn("soil_ksat: the default, ", message)

    def test_a_file_that_is_not_a_mapping_stops(self):
        for text in ("", "elevation: [elev, cm]\n", "columns: [a, b]\n"):
            with self.subTest(text):
                self.assertIn("must have a 'columns' section", self.problems(text))
        self.assertIn("cannot read", self.problems("columns:\n  impervious: [imperv, %]\n"))
        self.path.unlink()
        with self.assertRaisesRegex(schema.MappingError, "cannot read"):
            schema.read_mapping(self.path)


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

    def load(self, gpkg, parquet, models=ALL_MODELS, mapping=None):
        ctx = SimpleNamespace(
            ngen_dir="", sandbox_dir=REPO, verbosity=0, ensemble_enabled=False,
            divide_attributes=parquet, divide_attributes_mapping=mapping, formulation_models=models,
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

    def write_mapping(self, columns, divide_id="divide_id"):
        path = self.folder / "mapping.yaml"
        path.write_text(yaml.safe_dump({"divide_id": divide_id, "columns": columns}))
        return path

    def own_file(self, index=False):
        """The basin's attributes under other names and in another order, and their mapping."""
        columns = {name: [f"my {name}", *entry[1:]] for name, entry in HYDROFABRIC_COLUMNS.items()
                   if name != "vegetation_fractions"}
        names = {entry[0]: columns[name][0] for name, entry in HYDROFABRIC_COLUMNS.items() if name in columns}
        table = self.layer.rename(columns={**names, "divide_id": "my id"})[["my id", *reversed(names.values())]]
        if index:
            table.set_index("my id").to_parquet(self.parquet)
        else:
            table.to_parquet(self.parquet, index=False)
        return columns

    def test_a_file_with_other_names_gives_the_same_attributes(self):
        expected = pd.DataFrame(self.load(GPKG, None).gdf)
        for index in (False, True):
            with self.subTest(index=index):
                mapping = self.write_mapping(self.own_file(index), "my id")
                loaded = self.load(self.without_layer(), self.parquet, mapping=mapping)
                pd.testing.assert_frame_equal(pd.DataFrame(loaded.gdf), expected)

    def test_a_mapping_also_applies_to_the_layer(self):
        gpkg = self.edited('ALTER TABLE "divide-attributes" RENAME COLUMN "mean.elevation" TO elev')
        mapping = self.write_mapping({**HYDROFABRIC_COLUMNS, "elevation": ["elev", "cm"]})
        with self.assertRaises(SystemExit):  # the mapping lists vegetation_fractions, which the layer lacks
            self.load(gpkg, None, mapping=mapping)
        columns = {name: entry for name, entry in HYDROFABRIC_COLUMNS.items() if name != "vegetation_fractions"}
        loaded = self.load(gpkg, None, mapping=self.write_mapping({**columns, "elevation": ["elev", "cm"]}))
        pd.testing.assert_series_equal(loaded.gdf["elevation"], self.load(GPKG, None).gdf["elevation"])

    def test_mapped_columns_that_are_not_in_the_file_stop(self):
        columns = self.own_file()
        columns["elevation"] = ["my elevaton", "cm", 400]
        columns["vegetation_fractions"] = ["my tiles", "dimensionless", "vegetation_type"]
        mapping = self.write_mapping(columns, "my id")
        message = self.assert_stops("no columns for these divide attributes", parquet=self.parquet, mapping=mapping)
        self.assertIn(
            "elevation (column my elevaton), needed by PET, SNOW17; the file has my elevation", message
        )
        self.assertIn("vegetation_fractions (column my tiles), needed by NOM, PET", message)
        self.assertIn(f"Correct the column names in {mapping}", message)

    def test_a_wrong_unit_or_id_column_stops(self):
        columns = self.own_file()
        self.assert_stops("no column divide_id with the divide IDs", parquet=self.parquet,
                          mapping=self.write_mapping(columns))
        columns["elevation"][1] = "m"
        self.assert_stops("my elevation is in m, but Sandbox needs cm", parquet=self.parquet,
                          mapping=self.write_mapping(columns, "my id"))

    def test_the_mapping_is_checked_before_conf_but_not_for_run(self):
        def check(columns, mode="conf", divide_id="my id"):
            ctx = SandboxContext(REPO, "unused.yaml", mode=mode)
            ctx.sandbox_config = {"general": {
                "divide_attributes": str(self.parquet),
                "divide_attributes_mapping": str(self.write_mapping(columns, divide_id)),
            }}
            ctx.formulation_models, ctx.ensemble_enabled = ["PET", "CFE", "T-ROUTE"], False
            ctx.load_divide_attributes_config()
            ctx.check_divide_attributes()

        columns = self.own_file()
        check(columns)
        with self.assertRaisesRegex(schema.MappingError, "no column divide_id"):
            check(columns, divide_id="divide_id")
        with self.assertRaisesRegex(schema.MappingError, "elevation .column elev., needed by PET"):
            check({**columns, "elevation": ["elev", "cm"]})
        wrong_unit = {**columns, "elevation": ["my elevation", "m"]}
        with self.assertRaisesRegex(schema.MappingError, "but Sandbox needs cm"):
            check(wrong_unit)
        check(wrong_unit, mode="run")

    def assert_stops(self, message, gpkg=GPKG, parquet=None, models=ALL_MODELS, mapping=None):
        with self.assertRaises(SystemExit) as stop:
            self.load(gpkg, parquet, models, mapping)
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
