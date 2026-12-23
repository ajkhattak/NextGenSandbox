import contextlib
import io
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from sandbox_workflow import cli, terrain, terrain_config, terrain_gpkg

ROOT = Path(__file__).resolve().parents[1]
R_DIR = ROOT / "src" / "sandbox_subset"


class TestTerrainCommand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.gpkg = self.folder / "hi_ngen.gpkg"
        self.dem = self.folder / "dem.tif"
        self.gpkg.touch()
        self.dem.touch()
        self.output = self.folder / "out"

    def run_terrain(self, *extra, gpkg=None, dem="default", returncode=0):
        argv = [str(gpkg or self.gpkg), "--output", str(self.output), *(str(arg) for arg in extra)]
        if dem is not None:
            argv += ["--dem", str(self.dem if dem == "default" else dem)]
        self.stdout, self.stderr = io.StringIO(), io.StringIO()

        def finish(*_, **__):
            # The R step leaves the rasters it generates in the output folder.
            if returncode == 0:
                self.write_rasters(self.output / "dem" / "hi_ngen")
            return mock.Mock(returncode=returncode)

        with mock.patch.object(terrain.subprocess, "run", side_effect=finish) as run:
            with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
                code = terrain.main(argv, ROOT, lambda: "Rscript")
        return code, run.call_args.args[0]

    def write_rasters(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        for name in terrain.RASTERS:
            (folder / name).touch()

    def assert_rejected(self, message, *extra, **kwargs):
        with self.assertRaises(SystemExit):
            self.run_terrain(*extra, **kwargs)
        self.assertIn(message, " ".join(self.stderr.getvalue().split()))

    def command(self, dem="", rasters="", factor="1", nlcd=""):
        return [
            "Rscript", str(R_DIR / "terrain.R"), str(self.gpkg), str(dem), str(rasters),
            str(self.output), factor, str(nlcd), str(ROOT),
        ]

    def test_geopackage_without_a_gage_id_runs(self):
        code, command = self.run_terrain("--aggregate-factor", "2")
        self.assertEqual(code, 0)
        self.assertEqual(command, self.command(dem=self.dem, factor="2"))

    def test_dem_address_is_passed_unchanged(self):
        _, command = self.run_terrain(dem="s3://bucket/dem.vrt")
        self.assertEqual(command, self.command(dem="s3://bucket/dem.vrt"))

    def test_nlcd_is_passed(self):
        nlcd = self.folder / "nlcd.tif"
        self.assert_rejected("NLCD file not found", "--nlcd", nlcd)
        nlcd.touch()
        _, command = self.run_terrain("--nlcd", nlcd)
        self.assertEqual(command, self.command(dem=self.dem, nlcd=nlcd))

    def test_failure_is_reported(self):
        code, _ = self.run_terrain(returncode=1)
        self.assertEqual(code, 1)

    def test_bad_arguments(self):
        self.assert_rejected("not a geopackage file", gpkg=self.folder / "missing.gpkg")
        self.assert_rejected("DEM file not found", dem=self.folder / "missing.tif")
        self.assert_rejected("must be 1 or more", "--aggregate-factor", "0")
        self.assert_rejected("there are no rasters to reuse", dem=None)
        self.assert_rejected("--rebuild needs a DEM", "--rebuild", dem=None)
        self.assert_rejected("--resume needs a configuration file", "--resume")
        self.assert_rejected("use either --rasters", "--rebuild", "--rasters", self.folder)

    def test_second_run_reuses_the_rasters_and_rebuild_does_not(self):
        rasters = self.output / "dem" / "hi_ngen"
        self.run_terrain()
        for dem in ("default", None):
            _, command = self.run_terrain(dem=dem)
            self.assertEqual(command, self.command(rasters=rasters))
        _, command = self.run_terrain("--rebuild")
        self.assertEqual(command, self.command(dem=self.dem))

    def test_rasters_from_another_dem_or_resolution_are_not_reused(self):
        self.run_terrain()
        other = self.folder / "other.tif"
        other.touch()
        self.assert_rejected("made from another DEM", dem=other)
        self.assert_rejected("made with aggregate factor 1", "--aggregate-factor", "3")
        self.dem.write_text("changed")
        self.assert_rejected("it has changed since")
        self.assertEqual(self.run_terrain(dem=None)[0], 0)

    def test_changed_geopackage_is_noted(self):
        self.run_terrain()
        self.gpkg.write_text("changed")
        self.assertEqual(self.run_terrain()[0], 0)
        self.assertIn("GIUH depends on its flowpaths", self.stdout.getvalue())

    def test_rasters_from_another_folder(self):
        elsewhere = self.folder / "dem" / "VPUID09"
        self.write_rasters(elsewhere)
        _, command = self.run_terrain("--rasters", elsewhere, dem=None)
        self.assertEqual(command, self.command(rasters=elsewhere))
        self.assertIn("is not known", self.stdout.getvalue())
        (elsewhere / "twi.tif").unlink()
        self.assert_rejected("has no twi.tif", "--rasters", elsewhere, dem=None)

    def test_sandbox_terrain_is_a_subcommand(self):
        self.assertIs(cli.SUBCOMMANDS["terrain"], cli.run_terrain)
        self.assertIn("sandbox terrain", cli.OTHER_COMMANDS_HELP)


class TestTerrainConfig(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        (self.folder / "dem.tif").touch()
        for number in ("01", "02"):
            (self.folder / f"HUC_VPUID{number}.gpkg").touch()
        self.output = self.folder / "out"

    def write(self, **changes):
        settings = {"gpkgs": "HUC_*.gpkg", "dem": "dem.tif", "output_dir": "out", **changes}
        path = self.folder / "terrain.yaml"
        path.write_text(yaml.safe_dump({"terrain": {k: v for k, v in settings.items() if v is not None}}))
        return path

    def write_rasters(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        for name in terrain.RASTERS:
            (folder / name).touch()

    def run_config(self, *extra, fail=(), ids=None, **changes):
        """Run with a stand-in for the R step; returns the exit code and its commands."""
        path = self.write(**changes)
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        commands = []

        def r_step(command):
            commands.append(command)
            name = Path(command[2]).stem
            if name in fail:
                return mock.Mock(returncode=1)
            if not command[4]:
                self.write_rasters(self.output / "dem" / name)
            rows = (ids or {}).get(name, [f"{name}-1", f"{name}-2"])
            pd.DataFrame({"divide_id": rows, "twi": "[]"}).to_parquet(
                self.output / f"{name}_divide_attributes.parquet"
            )
            return mock.Mock(returncode=0)

        with mock.patch.object(terrain.subprocess, "run", side_effect=r_step):
            with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
                code = terrain.main(["-i", str(path), *extra], ROOT, lambda: "Rscript")
        return code, commands

    def names(self, commands):
        return [Path(command[2]).stem for command in commands]

    def test_every_geopackage_runs_and_the_combined_file_has_all_divides(self):
        code, commands = self.run_config(combined_parquet=True)
        self.assertEqual(code, 0, self.stderr.getvalue())
        self.assertEqual(self.names(commands), ["HUC_VPUID01", "HUC_VPUID02"])
        self.assertEqual({command[3] for command in commands}, {str(self.folder / "dem.tif")})
        combined = pd.read_parquet(self.output / terrain.COMBINED)
        self.assertEqual(
            list(combined.divide_id), ["HUC_VPUID01-1", "HUC_VPUID01-2", "HUC_VPUID02-1", "HUC_VPUID02-2"]
        )

    def test_rasters_are_reused_unless_rebuild(self):
        self.run_config()
        _, commands = self.run_config()
        self.assertEqual([command[4] for command in commands],
                         [str(self.output / "dem" / name) for name in ("HUC_VPUID01", "HUC_VPUID02")])
        _, commands = self.run_config("--rebuild")
        self.assertEqual([command[4] for command in commands], ["", ""])

    def test_star_in_rasters_is_what_it_matches_in_gpkgs(self):
        for number in ("01", "02"):
            self.write_rasters(self.folder / "dem" / f"VPUID{number}")
        code, commands = self.run_config(gpkgs="HUC_VPUID*.gpkg", rasters="dem/VPUID*", dem=None)
        self.assertEqual(code, 0, self.stderr.getvalue())
        self.assertEqual([command[4] for command in commands],
                         [str(self.folder / "dem" / f"VPUID{number}") for number in ("01", "02")])

    def test_nothing_runs_when_one_geopackage_has_a_problem(self):
        self.write_rasters(self.folder / "dem" / "VPUID01")
        code, commands = self.run_config(gpkgs="HUC_VPUID*.gpkg", rasters="dem/VPUID*", dem=None)
        self.assertEqual((code, commands), (1, []))
        self.assertIn("HUC_VPUID02.gpkg", self.stderr.getvalue())
        self.assertNotIn("HUC_VPUID01.gpkg", self.stderr.getvalue())

    def test_a_failure_does_not_stop_the_others_and_resume_runs_only_it(self):
        code, commands = self.run_config(fail=["HUC_VPUID01"], combined_parquet=True)
        self.assertEqual((code, len(commands)), (1, 2))
        self.assertIn("1 of 2 geopackages failed: HUC_VPUID01.gpkg", self.stderr.getvalue())
        self.assertFalse((self.output / terrain.COMBINED).exists())
        code, commands = self.run_config("--resume", combined_parquet=True)
        self.assertEqual((code, self.names(commands)), (0, ["HUC_VPUID01"]))
        self.assertEqual(len(pd.read_parquet(self.output / terrain.COMBINED)), 4)

    def test_divides_in_two_geopackages_are_not_combined(self):
        ids = {"HUC_VPUID01": ["cat-1"], "HUC_VPUID02": ["cat-1"]}
        code, _ = self.run_config(ids=ids, combined_parquet=True)
        self.assertEqual(code, 1)
        self.assertIn("more than one geopackage, for example cat-1", self.stderr.getvalue())
        self.assertFalse((self.output / terrain.COMBINED).exists())

    def test_every_problem_in_the_file_is_listed(self):
        path = self.write(gpkgs=["missing.gpkg", "none_*.gpkg"], output_dir=None, aggregate_factor=0,
                          combined_parquet="yes", rebild=True, raster="x")
        with self.assertRaises(terrain_config.TerrainConfigError) as caught:
            terrain_config.load(path)
        message = str(caught.exception)
        for part in ("not a geopackage file", "no geopackages match", "terrain.output_dir", "terrain.aggregate_factor",
                     "terrain.combined_parquet", "terrain.rebild", "did you mean rasters?"):
            self.assertIn(part, message)

    def test_settings_that_cannot_work_together(self):
        for changes, message in (
            ({"rasters": "dem/VPUID01"}, "one folder cannot serve several"),
            ({"gpkgs": ["HUC_VPUID01.gpkg", "HUC_VPUID02.gpkg"], "rasters": "dem/*"}, "one pattern with one *"),
        ):
            with self.assertRaisesRegex(terrain_config.TerrainConfigError, re.escape(message)):
                terrain_config.load(self.write(**changes))
        (self.folder / "copy").mkdir()
        (self.folder / "copy" / "HUC_VPUID01.gpkg").touch()
        with self.assertRaisesRegex(terrain_config.TerrainConfigError, "need different names"):
            terrain_config.load(self.write(gpkgs=["HUC_*.gpkg", "copy/*.gpkg"]))
        for argv in (["--dem", "x"], ["--rebuild", "--resume"]):
            with self.assertRaises(SystemExit):
                self.run_config(*argv)

    def test_sandbox_config_is_rejected_and_the_sample_has_known_settings(self):
        with self.assertRaisesRegex(terrain_config.TerrainConfigError, "no terrain section"):
            terrain_config.load(ROOT / "configs" / "sandbox_config.yaml")
        # Only the names: people edit the paths in their copy.
        sample = yaml.safe_load((ROOT / "configs" / "terrain_config.yaml").read_text())
        self.assertEqual(list(sample), ["terrain"])
        self.assertLessEqual(set(sample["terrain"]), set(terrain_config.KEYS))


class TestTerrainGeopackage(unittest.TestCase):
    """base_gpkg and output_gpkg, with a stand-in for the R step."""

    COLUMNS = [*terrain_gpkg.TERRAIN_COLUMNS, terrain_gpkg.VEGETATION_COLUMN]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for name in ("dem.tif", "nlcd.tif"):
            (self.folder / name).touch()
        # Regions in another order than the base, which has another order than the results.
        self.regions = {"HUC_01": ["cat-9", "cat-10"], "HUC_02": ["cat-2"]}
        for name, ids in self.regions.items():
            self.write_gpkg(self.folder / f"{name}.gpkg", ids)
        self.base = self.folder / "conus.gpkg"
        self.write_gpkg(self.base, ["cat-2", "cat-9", "cat-10"])
        self.new = self.folder / "new" / "conus_new.gpkg"

    def write_gpkg(self, path, ids, columns=None):
        columns = self.COLUMNS if columns is None else columns
        connection = sqlite3.connect(path)
        with connection:
            connection.execute("CREATE TABLE divides (fid INTEGER PRIMARY KEY, divide_id TEXT)")
            connection.execute(
                'CREATE TABLE "divide-attributes" (fid INTEGER PRIMARY KEY, divide_id TEXT, "mean.slope" REAL'
                + "".join(f', "{name}"' for name in columns) + ")"
            )
            connection.execute("CREATE TABLE gpkg_contents (table_name TEXT, last_change TEXT)")
            connection.execute("INSERT INTO gpkg_contents VALUES ('divide-attributes', 'old'), ('divides', 'old')")
            connection.executemany("INSERT INTO divides (divide_id) VALUES (?)", [(i,) for i in ids])
            connection.executemany(
                f'INSERT INTO "divide-attributes" VALUES (NULL, ?, 5.5{", ?" * len(columns)})',
                [(i, *["old"] * len(columns)) for i in ids],
            )
        connection.close()

    def read(self, path, columns, table="divide-attributes"):
        connection = sqlite3.connect(path)
        try:
            selected = ", ".join(f'"{name}"' for name in columns)
            return connection.execute(f'SELECT {selected} FROM "{table}" ORDER BY rowid').fetchall()
        finally:
            connection.close()

    def run_config(self, *extra, fail=(), **changes):
        settings = {"gpkgs": "HUC_*.gpkg", "dem": "dem.tif", "nlcd": "nlcd.tif", "output_dir": "out",
                    "base_gpkg": "conus.gpkg", "output_gpkg": "new/conus_new.gpkg", **changes}
        path = self.folder / "terrain.yaml"
        path.write_text(yaml.safe_dump({"terrain": {k: v for k, v in settings.items() if v is not None}}))
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        commands = []

        def r_step(command):
            commands.append(Path(command[2]).stem)
            if commands[-1] in fail:
                return mock.Mock(returncode=1)
            rasters = Path(command[5]) / "dem" / commands[-1]
            rasters.mkdir(parents=True, exist_ok=True)
            for name in terrain.RASTERS:
                (rasters / name).touch()
            ids = sorted(self.regions[commands[-1]])
            number = [float(i[4:]) for i in ids]
            data = {"divide_id": ids, **{
                name: number if kind == "REAL" else [f"{name} {i}" for i in ids]
                for name, kind in terrain_gpkg.TERRAIN_COLUMNS.items()
            }}
            # As in R: without NLCD the column is copied from the geopackage.
            data["IVGTYP_nlcd"] = [None if i == "cat-9" else f"veg {i}" for i in ids] if command[7] else ["old"] * len(ids)
            table = pa.table(data).replace_schema_metadata({"sandbox_nlcd": command[7]})
            pq.write_table(table, Path(command[5]) / f"{commands[-1]}_divide_attributes.parquet")
            return mock.Mock(returncode=0)

        with mock.patch.object(terrain.subprocess, "run", side_effect=r_step):
            with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
                code = terrain.main(["-i", str(path), *extra], ROOT, lambda: "Rscript")
        return code, commands

    def test_computed_columns_are_replaced_by_divide_id_and_nothing_else(self):
        before = self.base.read_bytes()
        code, _ = self.run_config()
        self.assertEqual(code, 0, self.stderr.getvalue())
        self.assertEqual(
            self.read(self.new, ["fid", "divide_id", "mean.slope", "terrain_slope", "giuh", "IVGTYP_nlcd"]),
            [(1, "cat-2", 5.5, 2.0, "giuh cat-2", "veg cat-2"),
             (2, "cat-9", 5.5, 9.0, "giuh cat-9", None),
             (3, "cat-10", 5.5, 10.0, "giuh cat-10", "veg cat-10")],
        )
        changes = dict(self.read(self.new, ["table_name", "last_change"], "gpkg_contents"))
        self.assertEqual(changes["divides"], "old")
        self.assertNotEqual(changes["divide-attributes"], "old")
        self.assertEqual(self.base.read_bytes(), before)
        self.assertEqual([path.name for path in self.new.parent.iterdir()], ["conus_new.gpkg"])

    def test_without_nlcd_the_vegetation_stays_and_is_noted(self):
        code, _ = self.run_config(nlcd=None)
        self.assertEqual(code, 0, self.stderr.getvalue())
        self.assertEqual({row[0] for row in self.read(self.new, ["IVGTYP_nlcd"])}, {"old"})
        self.assertIn("NOTE: IVGTYP_nlcd is as in", self.stdout.getvalue())

    def test_missing_columns_are_added(self):
        self.base.unlink()
        self.write_gpkg(self.base, ["cat-2", "cat-9", "cat-10"], columns=[])
        self.assertEqual(self.run_config()[0], 0, self.stderr.getvalue())
        self.assertEqual(self.read(self.new, ["terrain_slope"]), [(2.0,), (9.0,), (10.0,)])

    def test_problems_are_found_before_the_run(self):
        for ids in (["cat-2", "cat-9"], ["cat-2", "cat-9", "cat-10", "cat-11"], ["cat-2", "cat-9", "cat-10", "cat-10"]):
            self.base.unlink()
            self.write_gpkg(self.base, ids)
            self.assertEqual(self.run_config(), (1, []))
        self.base.write_text("not a geopackage")
        self.assertEqual(self.run_config(), (1, []))
        self.assertIn("cannot read the divide IDs", self.stderr.getvalue())
        self.new.parent.mkdir()
        self.new.touch()
        self.assertEqual(self.run_config(), (1, []))
        self.assertIn("already exists", self.stderr.getvalue())

    def test_nothing_is_written_after_a_failure_and_resume_finishes(self):
        self.assertEqual(self.run_config(fail=["HUC_02"]), (1, ["HUC_01", "HUC_02"]))
        self.assertFalse(self.new.exists())
        self.assertEqual(self.run_config("--resume"), (0, ["HUC_02"]))
        self.assertTrue(self.new.exists())

    def test_resume_repeats_results_without_this_vegetation(self):
        self.run_config(nlcd=None, base_gpkg=None, output_gpkg=None)
        self.assertEqual(self.run_config("--resume"), (0, ["HUC_01", "HUC_02"]))
        self.assertEqual(self.read(self.new, ["IVGTYP_nlcd"]), [("veg cat-2",), (None,), ("veg cat-10",)])

    def test_settings_are_checked(self):
        for changes, message in (
            ({"output_gpkg": None}, "give both, or neither"),
            ({"output_gpkg": "new.parquet"}, "must end in .gpkg"),
            ({"base_gpkg": "missing.gpkg"}, "terrain.base_gpkg: file not found"),
            ({"nlcd": "missing.tif"}, "terrain.nlcd: file not found"),
        ):
            self.assertEqual(self.run_config(**changes), (1, []))
            self.assertIn(message, self.stderr.getvalue())


@unittest.skipIf(shutil.which("Rscript") is None, "Rscript is not available")
class TestTerrainR(unittest.TestCase):
    def run_r(self, script, expression):
        return subprocess.run(
            ["Rscript", "-e", f"source('{R_DIR / script}'); {expression}"],
            capture_output=True,
            text=True,
        )

    def test_computed_attributes_are_matched_by_divide_id(self):
        # execute_zonal() returns cat-10 before cat-9; the layer has them the other way.
        result = self.run_r(
            "divide_attributes.R",
            "a <- data.frame(divide_id = c('cat-9', 'cat-10'), soil = 1:2, twi = 0); "
            "b <- data.frame(divide_id = c('cat-10', 'cat-9'), twi = c(100, 90)); "
            "x <- join_divide_attributes(a, b); "
            "cat(x$divide_id, x$soil, x$twi)",
        )
        self.assertEqual(result.stdout, "cat-9 cat-10 1 2 90 100", result.stderr)

    def test_different_or_repeated_divides_stop(self):
        for ids, message in (("c('cat-1', 'cat-3')", "different divides"), ("c('cat-1', 'cat-1')", "repeated")):
            result = self.run_r(
                "divide_attributes.R",
                f"join_divide_attributes(data.frame(divide_id = c('cat-1', 'cat-2')), data.frame(divide_id = {ids}))",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)

    def test_raster_lists_agree(self):
        result = self.run_r("terrain.R", "cat(SUMMARIZED_RASTERS)")
        self.assertEqual(result.stdout.split(), list(terrain.RASTERS), result.stderr)

    def test_projection_for_each_region(self):
        result = self.run_r(
            "terrain.R",
            "cat(terrain_crs(-157, 20), terrain_crs(-147, 61), terrain_crs(-66, 18), "
            "terrain_crs(-95, 40), terrain_crs(-81, 26))",
        )
        self.assertEqual(
            result.stdout, "ESRI:102007 EPSG:3338 EPSG:32161 EPSG:5070 EPSG:5070", result.stderr
        )


if __name__ == "__main__":
    unittest.main()
