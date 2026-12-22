"""`sandbox terrain`: terrain rasters and divide attributes for a whole geopackage."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

# Rasters needed to compute the divide attributes without the DEM. Keep in step
# with SUMMARIZED_RASTERS in src/sandbox_subset/terrain.R.
RASTERS = ("slope.tif", "aspect.tif", "twi.tif", "downslope_fp_length.tif", "giuh_minute.tif")
# What the rasters in a folder were made from.
RECORD = "rasters.json"


class TerrainError(Exception):
    """The command cannot run as asked."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sandbox terrain",
        description=(
            "Generate terrain rasters (TWI, GIUH travel time, flowpath length, slope, "
            "aspect) from a DEM for the area of a geopackage, and summarize them for "
            "each divide in a parquet file. Works on any geopackage with divides and "
            "flowpaths; it needs no gage ID and no configuration file, and does not "
            "change the geopackage. Rasters from an earlier run are reused."
        ),
    )
    parser.add_argument("gpkg", type=Path, metavar="GPKG", help="geopackage with 'divides' and 'flowpaths' layers")
    parser.add_argument(
        "--dem", metavar="FILE",
        help=(
            "DEM in meters that covers the geopackage: a file or VRT, or an s3:// or https:// "
            "address. Not needed when rasters are reused"
        ),
    )
    parser.add_argument(
        "--output", required=True, type=Path, metavar="DIR",
        help="folder for dem/<geopackage name>/ and <geopackage name>_divide_attributes.parquet",
    )
    parser.add_argument(
        "--rasters", type=Path, metavar="DIR",
        help=(
            "reuse the rasters in this folder, instead of dem/<geopackage name>/ in the "
            "output folder; they are not changed"
        ),
    )
    parser.add_argument(
        "--rebuild", action="store_true",
        help="generate the rasters again from --dem, replacing dem/<geopackage name>/ in the output folder",
    )
    parser.add_argument(
        "--aggregate-factor", type=int, metavar="N",
        help="coarsen the DEM by N first (default: 1, its own resolution)",
    )
    return parser


def resolve_dem(dem: str) -> str:
    if "://" in dem or dem.startswith("/vsi"):
        return dem
    path = Path(dem).expanduser().resolve()
    if not path.is_file():
        raise TerrainError(f"DEM file not found: {dem}")
    return str(path)


def file_state(path) -> dict:
    """The path, and for a local file its size and time, to notice a changed file."""
    state = {"path": str(path)}
    if Path(path).is_file():
        stat = Path(path).stat()
        state.update(size=stat.st_size, modified=int(stat.st_mtime))
    return state


def check_reuse(folder: Path, gpkg: Path, dem, aggregate_factor) -> None:
    """Stop when the rasters in folder are incomplete or are not the ones asked for."""
    missing = [name for name in RASTERS if not (folder / name).is_file()]
    if missing:
        raise TerrainError(f"{folder} has no {', '.join(missing)}, so its rasters cannot be reused")

    try:
        record = json.loads((folder / RECORD).read_text())
        made_from, made_factor, made_for = record["dem"], record["aggregate_factor"], record["gpkg"]
    except FileNotFoundError:
        print(f"NOTE: {folder} has no {RECORD}, so the DEM its rasters were made from is not known.")
        return
    except (ValueError, KeyError, TypeError) as error:
        raise TerrainError(f"cannot read {folder / RECORD}: {error!r}") from error

    if dem is not None and file_state(dem) != made_from:
        raise TerrainError(
            f"the rasters in {folder} were made from another DEM, or it has changed since: "
            f"{made_from['path']}. Add --rebuild to generate them from {dem}, or leave out --dem to reuse them"
        )
    if aggregate_factor is not None and aggregate_factor != made_factor:
        raise TerrainError(
            f"the rasters in {folder} were made with --aggregate-factor {made_factor}. Add --rebuild to "
            f"generate them with {aggregate_factor}, or leave out --aggregate-factor to reuse them"
        )
    if file_state(gpkg) != made_for:
        print(
            "NOTE: the geopackage is not the same file as when these rasters were made. GIUH depends on "
            "its flowpaths: if they changed, use --rebuild."
        )


def main(argv, sandbox_dir, find_rscript) -> int:
    """Check the arguments and run the R step. find_rscript() prepares its environment."""
    parser = build_parser()
    args = parser.parse_args(argv)

    gpkg = args.gpkg.expanduser().resolve()
    if gpkg.suffix.lower() != ".gpkg" or not gpkg.is_file():
        parser.error(f"not a geopackage file: {args.gpkg}")
    if args.aggregate_factor is not None and args.aggregate_factor < 1:
        parser.error("--aggregate-factor must be 1 or more")
    if args.rasters and args.rebuild:
        parser.error("use either --rasters, to reuse rasters, or --rebuild, to generate them again")
    if args.rebuild and args.dem is None:
        parser.error("--rebuild needs --dem")

    output = args.output.expanduser().resolve()
    own_rasters = output / "dem" / gpkg.stem
    rasters = args.rasters.expanduser().resolve() if args.rasters else own_rasters
    reuse = bool(args.rasters) or (own_rasters.exists() and not args.rebuild)
    try:
        dem = resolve_dem(args.dem) if args.dem is not None else None
        if reuse:
            check_reuse(rasters, gpkg, dem, args.aggregate_factor)
        elif dem is None:
            raise TerrainError(f"there are no rasters to reuse in {own_rasters}: give --dem to generate them")
    except TerrainError as error:
        parser.error(str(error))

    factor = args.aggregate_factor or 1
    # Before the run, so that a file changed meanwhile is noticed the next time.
    record = None if reuse else {"dem": file_state(dem), "aggregate_factor": factor, "gpkg": file_state(gpkg)}

    rscript = find_rscript()
    output.mkdir(parents=True, exist_ok=True)
    finished = subprocess.run(
        [
            str(rscript),
            str(Path(sandbox_dir) / "src/sandbox_subset/terrain.R"),
            str(gpkg),
            "" if reuse else dem,
            str(rasters) if reuse else "",
            str(output),
            str(factor),
            str(sandbox_dir),
        ]
    )
    if finished.returncode != 0:
        print("sandbox terrain failed. See the error above.", file=sys.stderr)
        return 1
    if record is not None:
        (own_rasters / RECORD).write_text(json.dumps(record, indent=2) + "\n")
    return 0
