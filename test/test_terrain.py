import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sandbox_workflow import cli, terrain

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

    def command(self, dem="", rasters="", factor="1"):
        return [
            "Rscript", str(R_DIR / "terrain.R"), str(self.gpkg), str(dem), str(rasters),
            str(self.output), factor, str(ROOT),
        ]

    def test_geopackage_without_a_gage_id_runs(self):
        code, command = self.run_terrain("--aggregate-factor", "2")
        self.assertEqual(code, 0)
        self.assertEqual(command, self.command(dem=self.dem, factor="2"))

    def test_dem_address_is_passed_unchanged(self):
        _, command = self.run_terrain(dem="s3://bucket/dem.vrt")
        self.assertEqual(command, self.command(dem="s3://bucket/dem.vrt"))

    def test_failure_is_reported(self):
        code, _ = self.run_terrain(returncode=1)
        self.assertEqual(code, 1)

    def test_bad_arguments(self):
        self.assert_rejected("not a geopackage file", gpkg=self.folder / "missing.gpkg")
        self.assert_rejected("DEM file not found", dem=self.folder / "missing.tif")
        self.assert_rejected("must be 1 or more", "--aggregate-factor", "0")
        self.assert_rejected("there are no rasters to reuse", dem=None)
        self.assert_rejected("--rebuild needs --dem", "--rebuild", dem=None)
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
        self.assert_rejected("made with --aggregate-factor 1", "--aggregate-factor", "3")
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
