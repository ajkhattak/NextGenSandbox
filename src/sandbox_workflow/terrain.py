"""`sandbox terrain`: terrain rasters and divide attributes for a whole geopackage."""

import argparse
import subprocess
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sandbox terrain",
        description=(
            "Generate terrain rasters (TWI, GIUH travel time, flowpath length, slope, "
            "aspect) from a DEM for the area of a geopackage, and summarize them for "
            "each divide in a parquet file. Works on any geopackage with divides and "
            "flowpaths; it needs no gage ID and no configuration file, and does not "
            "change the geopackage."
        ),
    )
    parser.add_argument("gpkg", type=Path, metavar="GPKG", help="geopackage with 'divides' and 'flowpaths' layers")
    parser.add_argument(
        "--dem", required=True, metavar="FILE",
        help="DEM in meters that covers the geopackage: a file or VRT, or an s3:// or https:// address",
    )
    parser.add_argument(
        "--output", required=True, type=Path, metavar="DIR",
        help="folder for dem/<geopackage name>/ and <geopackage name>_divide_attributes.parquet",
    )
    parser.add_argument(
        "--aggregate-factor", type=int, default=1, metavar="N",
        help="coarsen the DEM by N first (default: 1, its own resolution)",
    )
    parser.add_argument(
        "--replace-existing", action="store_true",
        help="replace this geopackage's results in DIR, including its dem folder",
    )
    return parser


def main(argv, sandbox_dir, find_rscript) -> int:
    """Check the arguments and run the R step. find_rscript() prepares its environment."""
    parser = build_parser()
    args = parser.parse_args(argv)

    gpkg = args.gpkg.expanduser().resolve()
    if gpkg.suffix.lower() != ".gpkg" or not gpkg.is_file():
        parser.error(f"not a geopackage file: {args.gpkg}")
    if args.aggregate_factor < 1:
        parser.error("--aggregate-factor must be 1 or more")

    dem = args.dem
    if "://" not in dem and not dem.startswith("/vsi"):
        dem_file = Path(dem).expanduser().resolve()
        if not dem_file.is_file():
            parser.error(f"DEM file not found: {args.dem}")
        dem = str(dem_file)

    output = args.output.expanduser().resolve()
    results = [output / "dem" / gpkg.stem, output / f"{gpkg.stem}_divide_attributes.parquet"]
    existing = [str(path) for path in results if path.exists()]
    if existing and not args.replace_existing:
        parser.error(
            f"results already exist: {', '.join(existing)}. "
            "Use another --output folder, or --replace-existing to replace them"
        )

    rscript = find_rscript()
    output.mkdir(parents=True, exist_ok=True)
    finished = subprocess.run(
        [
            str(rscript),
            str(Path(sandbox_dir) / "src/sandbox_subset/terrain.R"),
            str(gpkg),
            dem,
            str(output),
            str(args.aggregate_factor),
            str(sandbox_dir),
        ]
    )
    if finished.returncode != 0:
        print("sandbox terrain failed. See the error above.", file=sys.stderr)
        return 1
    return 0
