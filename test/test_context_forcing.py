import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from sandbox_workflow.context import SandboxContext


class TestContextForcing(unittest.TestCase):
    def _context_with_forcing_config(self, **forcing_options):
        ctx = object.__new__(SandboxContext)
        ctx.input_dir = Path("/tmp/resources")
        ctx.resource_layout = "gage"
        ctx.sandbox_config = {
            "general": {"domain": "conus"},
            "forcings": {
                "time": {
                    "start": "2016-10-01",
                    "end": "2020-09-30 23:00:00",
                },
                **forcing_options,
            }
        }
        ctx.load_forcing_config()
        return ctx

    def _context_for_netcdf_file(self, forcing_file, gpkg_count):
        ctx = object.__new__(SandboxContext)
        ctx.forcing_dir = str(forcing_file)
        ctx.gpkg_dirs = [Path(f"/tmp/gage_{i}") for i in range(gpkg_count)]
        ctx.sandbox_dir = Path.cwd()
        ctx.rechunk_forcing = False
        ctx.use_corrected_forcing = False
        return ctx

    def _context_for_pattern(self, forcing_dir):
        ctx = object.__new__(SandboxContext)
        ctx.forcing_dir = str(forcing_dir)
        ctx.gpkg_dirs = [Path("/tmp/gage_50147800.gpkg")]
        ctx.sandbox_dir = Path.cwd()
        ctx.rechunk_forcing = False
        ctx.use_corrected_forcing = False
        ctx.forcing_format = ".nc"
        ctx.forcing_dir_is_configured = True
        ctx.forcing_year_dir = "2016_to_2021"
        return ctx

    def test_single_netcdf_file_allowed_for_one_gage(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_file = Path(tmp) / "gage_50147800.nc"
            forcing_file.touch()

            ctx = self._context_for_netcdf_file(forcing_file, gpkg_count=1)

            self.assertEqual(ctx._resolve_single_netcdf_forcing_file(), forcing_file)

    def test_use_corrected_defaults_true(self):
        ctx = self._context_with_forcing_config()

        self.assertTrue(ctx.use_corrected_forcing)
        self.assertEqual(ctx.domain, "conus")

    def test_use_corrected_accepts_false(self):
        ctx = self._context_with_forcing_config(use_corrected=False)

        self.assertFalse(ctx.use_corrected_forcing)

    def test_rejects_simulation_outside_actual_forcing_time_range(self):
        ctx = SimpleNamespace(
            forcing_format=".nc",
            simulation_tasks=("calibration",),
            task_type="calibration",
            simulation_time={
                "start_time": "2013-10-01 00:00:00",
                "end_time": "2016-09-30 23:00:00",
            },
            gage_ids=["02299950"],
            forcing_files=[Path("forcing_02299950.nc")],
        )
        ctx.required_simulation_windows = (
            SandboxContext.required_simulation_windows.__get__(ctx)
        )

        with patch(
            "sandbox_workflow.context.netcdf_forcing_time_bounds",
            return_value=(
                pd.Timestamp("2015-01-01 00:00:00"),
                pd.Timestamp("2022-12-31 23:00:00"),
            ),
        ), self.assertRaisesRegex(
            ValueError,
            "does not cover the calibration simulation window",
        ):
            SandboxContext.validate_forcing_time_coverage(ctx)

    def test_single_netcdf_file_rejected_for_multiple_gages(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_file = Path(tmp) / "forcing.nc"
            forcing_file.touch()

            ctx = self._context_for_netcdf_file(forcing_file, gpkg_count=2)

            with self.assertRaisesRegex(ValueError, "does not contain <gage_id>"):
                ctx._resolve_single_netcdf_forcing_file()

    def test_single_netcdf_directory_rejected_for_multiple_gages(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp) / "forcing"
            forcing_dir.mkdir()
            (forcing_dir / "forcing.nc").touch()

            ctx = self._context_for_netcdf_file(forcing_dir, gpkg_count=2)

            with self.assertRaisesRegex(ValueError, "does not contain <gage_id>"):
                ctx._resolve_single_netcdf_forcing_file()

    def test_direct_csv_directory_allowed_for_one_gage(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp) / "forcing"
            forcing_dir.mkdir()

            ctx = self._context_for_pattern(forcing_dir)
            ctx.forcing_format = ".csv"

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [forcing_dir])

    def test_direct_csv_directory_rejected_for_multiple_gages(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp) / "forcing"
            forcing_dir.mkdir()

            ctx = self._context_for_pattern(forcing_dir)
            ctx.forcing_format = ".csv"
            ctx.gpkg_dirs.append(Path("/tmp/gage_03366500.gpkg"))

            with self.assertRaisesRegex(ValueError, "does not contain <gage_id>"):
                ctx.prepare_forcing_files()

    def test_pattern_netcdf_directory_per_gage_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp) / "forcing_custom" / "50147800"
            forcing_dir.mkdir(parents=True)
            forcing_file = forcing_dir / "forcing.nc"
            forcing_file.touch()

            ctx = self._context_for_pattern(
                Path(tmp) / "forcing_custom" / "<gage_id>"
            )

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(forcing_file)])

    def test_pattern_netcdf_file_per_gage_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_file = Path(tmp) / "forcing_custom" / "50147800.nc"
            forcing_file.parent.mkdir()
            forcing_file.touch()

            ctx = self._context_for_pattern(
                Path(tmp) / "forcing_custom" / "<gage_id>.nc"
            )

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(forcing_file)])

    def test_flat_custom_netcdf_pattern_resolves_each_gage(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp) / "external forcing"
            forcing_dir.mkdir()
            first = forcing_dir / "aorc-gage_50147800-hourly.nc"
            second = forcing_dir / "aorc-gage_03366500-hourly.nc"
            first.touch()
            second.touch()

            ctx = self._context_for_pattern(
                forcing_dir / "*<gage_id>*.nc"
            )
            second_gpkg = Path("/tmp/gage_03366500.gpkg")
            ctx.gpkg_dirs.append(second_gpkg)

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(first), str(second)])

    def test_rechunk_enabled_prioritizes_current_rechunked_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp)
            base = forcing_dir / "gage_50147800_corrected.nc"
            rechunked = forcing_dir / "gage_50147800_corrected_rechunked.nc"
            base.touch()
            rechunked.touch()
            os.utime(base, (100, 100))
            os.utime(rechunked, (200, 200))

            ctx = self._context_for_pattern(
                forcing_dir / "gage_<gage_id>_corrected.nc"
            )
            ctx.use_corrected_forcing = True
            ctx.rechunk_forcing = True

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(rechunked)])

    def test_rechunk_enabled_reuses_sibling_matched_by_broad_custom_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_dir = Path(tmp)
            base = forcing_dir / "gage_50147800_corrected.nc"
            rechunked = forcing_dir / "gage_50147800_corrected_rechunked.nc"
            base.touch()
            rechunked.touch()
            os.utime(base, (100, 100))
            os.utime(rechunked, (200, 200))

            ctx = self._context_for_pattern(
                forcing_dir / "*<gage_id>*.nc"
            )
            ctx.rechunk_forcing = True

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(rechunked)])

    def test_rechunk_enabled_requires_prepared_file_during_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "gage_50147800_corrected.nc"
            base.touch()

            ctx = self._context_for_pattern(
                Path(tmp) / "*<gage_id>*.nc"
            )
            ctx.rechunk_forcing = True

            with self.assertRaisesRegex(FileNotFoundError, "sandbox --forc"):
                ctx.prepare_forcing_files()

    def test_pattern_netcdf_file_requires_nc_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            forcing_file = Path(tmp) / "forcing_custom" / "50147800.txt"
            forcing_file.parent.mkdir()
            forcing_file.touch()

            ctx = self._context_for_pattern(
                Path(tmp) / "forcing_custom" / "<gage_id>.txt"
            )

            with self.assertRaisesRegex(ValueError, "requires a .nc file"):
                ctx.prepare_forcing_files()

    def test_gage_layout_selection_uses_directory_name_not_gpkg_substring(self):
        with tempfile.TemporaryDirectory() as tmp:
            for dirname in ("10234500", "x10234500-orig"):
                hydrofabric = Path(tmp) / dirname / "hydrofabric"
                hydrofabric.mkdir(parents=True)
                (hydrofabric / "gage_10234500.gpkg").touch()

            ctx = object.__new__(SandboxContext)
            ctx.input_dir = tmp
            ctx.resource_layout = "gage"
            ctx.gage_ids = ["10234500"]

            ctx.load_gpkg_dirs()

            self.assertEqual(ctx.gpkg_dirs, [Path(tmp) / "10234500"])

    def test_gage_layout_selection_preserves_requested_gage_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            for gage_id in ("03366500", "02299950"):
                hydrofabric = Path(tmp) / gage_id / "hydrofabric"
                hydrofabric.mkdir(parents=True)
                (hydrofabric / f"gage_{gage_id}.gpkg").touch()

            ctx = object.__new__(SandboxContext)
            ctx.input_dir = tmp
            ctx.resource_layout = "gage"
            ctx.gage_ids = ["02299950", "03366500"]

            ctx.load_gpkg_dirs()

            self.assertEqual(
                ctx.gpkg_dirs,
                [
                    Path(tmp) / "02299950",
                    Path(tmp) / "03366500",
                ],
            )

    def test_custom_gpkg_template_is_used_by_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "external"
            directory.mkdir()
            first = directory / "hydrofabric_v2_01308000_final.gpkg"
            second = directory / "hydrofabric_v2_03366500_final.gpkg"
            first.touch()
            second.touch()

            ctx = object.__new__(SandboxContext)
            ctx.sandbox_config = {
                "general": {
                    "gages": {
                        "option": "gpkg",
                        "gpkg": {
                            "dir": str(
                                directory
                                / "hydrofabric_v2_<gage_id>_*.gpkg"
                            ),
                        },
                    },
                }
            }
            ctx.gage_ids = ["03366500", "01308000"]

            ctx.load_gpkg_dirs()

            self.assertEqual(ctx.gpkg_dirs, [second, first])
            self.assertEqual(ctx._resource_gage_id(second), "03366500")

    def test_custom_gpkg_id_renders_forcing_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            gpkg = directory / "hydrofabric_v2_50147800_final.gpkg"
            forcing = directory / "aorc_50147800.nc"
            gpkg.touch()
            forcing.touch()

            ctx = self._context_for_pattern(
                directory / "aorc_<gage_id>.nc"
            )
            ctx.gpkg_dirs = [gpkg]
            ctx._gpkg_gage_ids = {gpkg: "50147800"}

            ctx.prepare_forcing_files()

            self.assertEqual(ctx.forcing_files, [str(forcing)])


if __name__ == "__main__":
    unittest.main()
