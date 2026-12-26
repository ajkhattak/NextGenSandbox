"""`sandbox terrain`: terrain rasters and divide attributes for a whole geopackage."""

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import terrain_config, terrain_gpkg

# Rasters needed to compute the divide attributes without the DEM. Keep in step
# with SUMMARIZED_RASTERS in src/sandbox_subset/terrain.R.
RASTERS = ("slope.tif", "aspect.tif", "twi.tif", "downslope_fp_length.tif", "giuh_minute.tif")
# What the rasters in a folder were made from.
RECORD = "rasters.json"
COMBINED = "combined_divide_attributes.parquet"


class TerrainError(Exception):
    """The command cannot run as asked."""


@dataclass
class Job:
    """One geopackage: the arguments of its R step, and what to record afterwards."""

    gpkg: Path
    output: Path
    dem: str | None
    rasters: Path | None  # existing rasters to reuse
    factor: int
    record: dict | None  # what new rasters are made from
    nlcd: Path | None = None  # compute the vegetation type from this raster

    def command(self, rscript, sandbox_dir) -> list:
        return [
            str(rscript),
            str(Path(sandbox_dir) / "src/sandbox_subset/terrain.R"),
            str(self.gpkg),
            "" if self.rasters else self.dem,
            str(self.rasters or ""),
            str(self.output),
            str(self.factor),
            str(self.nlcd or ""),
            str(sandbox_dir),
        ]


def parquet_file(output: Path, gpkg: Path) -> Path:
    return output / f"{gpkg.stem}_divide_attributes.parquet"


def is_done(file: Path, nlcd) -> bool:
    """Whether the parquet file exists, with the vegetation type from nlcd if that is given."""
    if not file.is_file():
        return False
    if nlcd is None:
        return True
    import pyarrow.parquet as pq

    return (pq.read_schema(file).metadata or {}).get(b"sandbox_nlcd") == str(nlcd).encode()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sandbox terrain",
        usage=(
            "sandbox terrain GPKG --output DIR [--dem FILE] [--rasters DIR | --rebuild] [--nlcd FILE] "
            "[--aggregate-factor N]\n"
            "       sandbox terrain -i FILE [--rebuild | --resume]"
        ),
        description=(
            "Generate terrain rasters (TWI, GIUH travel time, flowpath length, slope, "
            "aspect) from a DEM for the area of a geopackage, and summarize them for "
            "each divide in a parquet file. Works on any geopackage with divides and "
            "flowpaths; it needs no gage ID, and does not change the geopackage. "
            "Rasters from an earlier run are reused. For several geopackages, use a "
            "configuration file (see configs/terrain_config.yaml)."
        ),
    )
    parser.add_argument(
        "gpkg", type=Path, nargs="?", metavar="GPKG", help="geopackage with 'divides' and 'flowpaths' layers"
    )
    parser.add_argument(
        "-i", dest="config", type=Path, metavar="FILE",
        help="terrain configuration file, instead of GPKG and the options for it",
    )
    parser.add_argument(
        "--output", type=Path, metavar="DIR",
        help="folder for dem/<geopackage name>/ and <geopackage name>_divide_attributes.parquet",
    )
    parser.add_argument(
        "--dem", metavar="FILE",
        help=(
            "DEM in meters that covers the geopackage: a file or VRT, or an s3:// or https:// "
            "address. Not needed when rasters are reused"
        ),
    )
    parser.add_argument(
        "--rasters", type=Path, metavar="DIR",
        help=(
            "reuse the rasters in this folder, instead of dem/<geopackage name>/ in the "
            "output folder; they are not changed"
        ),
    )
    parser.add_argument(
        "--nlcd", type=Path, metavar="FILE",
        help="NLCD land cover raster: also compute the vegetation type, IVGTYP_nlcd",
    )
    parser.add_argument(
        "--aggregate-factor", type=int, metavar="N",
        help="coarsen the DEM by N first (default: 1, its own resolution)",
    )
    parser.add_argument(
        "--rebuild", action="store_true",
        help="generate the rasters again from the DEM, replacing dem/<geopackage name>/ in the output folder",
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="with -i, skip geopackages that already have a parquet file in the output folder",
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
            f"{made_from['path']}. Add --rebuild to generate them from {dem}, or leave out the DEM to reuse them"
        )
    if aggregate_factor is not None and aggregate_factor != made_factor:
        raise TerrainError(
            f"the rasters in {folder} were made with aggregate factor {made_factor}. Add --rebuild to "
            f"generate them with {aggregate_factor}, or leave out the factor to reuse them"
        )
    if file_state(gpkg) != made_for:
        print(
            "NOTE: the geopackage is not the same file as when these rasters were made. GIUH depends on "
            "its flowpaths: if they changed, use --rebuild."
        )


def prepare(gpkg: Path, output: Path, dem, rasters, factor, rebuild: bool, nlcd=None) -> Job:
    """Check one geopackage's settings, and decide whether its rasters are reused."""
    own_rasters = output / "dem" / gpkg.stem
    reuse = rasters or (own_rasters if own_rasters.exists() and not rebuild else None)
    dem = resolve_dem(dem) if dem is not None else None
    if reuse:
        check_reuse(reuse, gpkg, dem, factor)
    elif dem is None and rebuild:
        raise TerrainError("--rebuild needs a DEM to generate the rasters from")
    elif dem is None:
        raise TerrainError(f"there are no rasters to reuse in {own_rasters}, so a DEM is needed to generate them")

    factor = factor or 1
    # Before the run, so that a file changed meanwhile is noticed the next time.
    record = None if reuse else {"dem": file_state(dem), "aggregate_factor": factor, "gpkg": file_state(gpkg)}
    return Job(gpkg, output, dem, reuse, factor, record, nlcd)


def run_job(job: Job, rscript, sandbox_dir) -> bool:
    job.output.mkdir(parents=True, exist_ok=True)
    if subprocess.run(job.command(rscript, sandbox_dir)).returncode != 0:
        return False
    if job.record is not None:
        (job.output / "dem" / job.gpkg.stem / RECORD).write_text(json.dumps(job.record, indent=2) + "\n")
    return True


def combine_parquet(files: list, combined: Path) -> int:
    """Write the rows of all files to one, and return their number."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    ids = pa.concat_arrays(
        [chunk for file in files for chunk in pq.read_table(file, columns=["divide_id"])["divide_id"].chunks]
    )
    counts = pc.value_counts(ids)
    repeated = counts.filter(pc.greater(counts.field("counts"), 1))
    if len(repeated):
        raise TerrainError(
            f"{len(repeated)} divide IDs are in more than one geopackage, for example "
            f"{repeated.field('values')[0]}, so their attributes cannot be combined"
        )

    schema = pq.read_schema(files[0]).remove_metadata()
    for file in files[1:]:
        names = pq.read_schema(file).names
        if set(names) != set(schema.names):
            different = ", ".join(sorted(set(names) ^ set(schema.names)))
            raise TerrainError(f"{file.name} and {files[0].name} have different columns: {different}")

    partial = combined.with_name(combined.name + ".partial")
    try:
        with pq.ParquetWriter(partial, schema) as writer:
            for file in files:
                writer.write_table(pq.read_table(file).select(schema.names).cast(schema))
        partial.rename(combined)
    except pa.ArrowInvalid as error:
        raise TerrainError(f"cannot combine the parquet files: {error}") from error
    finally:
        partial.unlink(missing_ok=True)
    return len(ids)


def run_config(parser, args, sandbox_dir, find_rscript) -> int:
    """Run every geopackage of a configuration file."""
    if args.gpkg or args.output or args.dem or args.rasters or args.nlcd or args.aggregate_factor is not None:
        parser.error("with -i, set the geopackages and their settings in the configuration file")
    if args.rebuild and args.resume:
        parser.error("use either --rebuild or --resume")
    try:
        config = terrain_config.load(args.config.expanduser())
    except terrain_config.TerrainConfigError as error:
        print(f"ERROR in {args.config}:\n{error}", file=sys.stderr)
        return 1
    if args.rebuild and config.rasters:
        parser.error("--rebuild generates new rasters: remove terrain.rasters from the configuration file first")

    combined = config.output / COMBINED
    if config.combined_parquet and any(parquet_file(config.output, gpkg) == combined for gpkg in config.gpkgs):
        parser.error(f"rename the geopackage whose results have the name of the combined file, {COMBINED}")

    # Check every geopackage before the first long run.
    jobs, problems = [], []
    for gpkg in config.gpkgs:
        if args.resume and is_done(parquet_file(config.output, gpkg), config.nlcd):
            print(f"{gpkg.name}: already done, skipped")
            continue
        try:
            jobs.append(prepare(
                gpkg, config.output, config.dem, config.rasters.get(gpkg), config.aggregate_factor, args.rebuild,
                config.nlcd,
            ))
        except TerrainError as error:
            problems.append(f"{gpkg.name}: {error}")
    if config.output_gpkg:
        try:
            terrain_gpkg.check_before_run(config.gpkgs, config.base_gpkg, config.output_gpkg)
        except terrain_gpkg.TerrainGpkgError as error:
            problems.append(str(error))
    if problems:
        print("ERROR: nothing was run.\n" + "\n".join(problems), file=sys.stderr)
        return 1

    failed = []
    if jobs:
        rscript = find_rscript()
        for number, job in enumerate(jobs, 1):
            print(f"\n[{number}/{len(jobs)}] {job.gpkg}", flush=True)
            if not run_job(job, rscript, sandbox_dir):
                failed.append(job.gpkg)
                print(f"FAILED: {job.gpkg.name}. See the error above.", file=sys.stderr, flush=True)
    if failed:
        print(
            f"\n{len(failed)} of {len(jobs)} geopackages failed: {', '.join(gpkg.name for gpkg in failed)}",
            file=sys.stderr,
        )
        if config.combined_parquet:
            print(f"{COMBINED} was not written, since it would be incomplete.", file=sys.stderr)
        if config.output_gpkg:
            print(f"{config.output_gpkg.name} was not written, since it would be incomplete.", file=sys.stderr)
        return 1

    print(f"\nAll {len(config.gpkgs)} geopackages are done: {config.output}")
    files = [parquet_file(config.output, gpkg) for gpkg in config.gpkgs]
    if config.combined_parquet:
        try:
            rows = combine_parquet(files, combined)
        except TerrainError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(f"Combined attributes of {rows} divides: {combined}")
    if config.output_gpkg:
        print(f"Writing {config.output_gpkg} ...", flush=True)
        try:
            rows = terrain_gpkg.write_gpkg(files, config.base_gpkg, config.output_gpkg, config.nlcd is not None)
        except terrain_gpkg.TerrainGpkgError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print(f"Geopackage with the attributes of {rows} divides: {config.output_gpkg}")
    return 0


def run_one(parser, args, sandbox_dir, find_rscript) -> int:
    """Run the geopackage given on the command line."""
    if args.gpkg is None:
        parser.error("give a geopackage, or a configuration file with -i")
    if args.output is None:
        parser.error("give a folder for the results with --output")
    if args.resume:
        parser.error("--resume needs a configuration file (-i)")
    gpkg = args.gpkg.expanduser().resolve()
    if gpkg.suffix.lower() != ".gpkg" or not gpkg.is_file():
        parser.error(f"not a geopackage file: {args.gpkg}")
    if args.aggregate_factor is not None and args.aggregate_factor < 1:
        parser.error("--aggregate-factor must be 1 or more")
    if args.nlcd and not args.nlcd.expanduser().is_file():
        parser.error(f"NLCD file not found: {args.nlcd}")
    if args.rasters and args.rebuild:
        parser.error("use either --rasters, to reuse rasters, or --rebuild, to generate them again")

    try:
        job = prepare(
            gpkg,
            args.output.expanduser().resolve(),
            args.dem,
            args.rasters.expanduser().resolve() if args.rasters else None,
            args.aggregate_factor,
            args.rebuild,
            args.nlcd.expanduser().resolve() if args.nlcd else None,
        )
    except TerrainError as error:
        parser.error(str(error))
    if not run_job(job, find_rscript(), sandbox_dir):
        print("sandbox terrain failed. See the error above.", file=sys.stderr)
        return 1
    return 0


def main(argv, sandbox_dir, find_rscript) -> int:
    """Check the arguments and run the R step. find_rscript() prepares its environment."""
    parser = build_parser()
    args = parser.parse_args(argv)
    run = run_config if args.config else run_one
    return run(parser, args, sandbox_dir, find_rscript)
