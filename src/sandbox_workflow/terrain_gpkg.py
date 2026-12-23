"""Write the attributes that `sandbox terrain` computed to a copy of a geopackage."""

import shutil
import sqlite3
from pathlib import Path

TABLE = "divide-attributes"
# The columns ComputeDivideAttributes() in src/sandbox_subset/driver.R computes.
TERRAIN_COLUMNS = {
    "giuh": "TEXT",
    "twi": "TEXT",
    "width_dist": "TEXT",
    "N_nash_surface": "REAL",
    "K_nash_surface": "REAL",
    "terrain_slope": "REAL",
    "terrain_aspect": "REAL",
}
VEGETATION_COLUMN = "IVGTYP_nlcd"


class TerrainGpkgError(Exception):
    """The attributes cannot be written to the geopackage."""


def open_readonly(gpkg: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{gpkg.resolve().as_uri()}?mode=ro", uri=True)


def table_columns(connection) -> set:
    return {row[1] for row in connection.execute(f'PRAGMA table_info("{TABLE}")')}


def divide_ids(gpkg: Path, table: str) -> list:
    try:
        connection = open_readonly(gpkg)
        try:
            return [row[0] for row in connection.execute(f'SELECT divide_id FROM "{table}"')]
        finally:
            connection.close()
    except sqlite3.Error as error:
        raise TerrainGpkgError(f"cannot read the divide IDs in the '{table}' layer of {gpkg}: {error}") from error


def check_same_divides(computed: list, base: list, base_gpkg: Path) -> None:
    """Stop unless both have the same divides, once each."""
    for ids, label in ((computed, "the geopackages in terrain.gpkgs"), (base, f"'{TABLE}' of {base_gpkg}")):
        if len(set(ids)) != len(ids):
            raise TerrainGpkgError(f"some divide IDs are more than once in {label}")
    missing, extra = set(base) - set(computed), set(computed) - set(base)
    if missing or extra:
        examples = ", ".join(sorted(missing or extra)[:3])
        raise TerrainGpkgError(
            f"{base_gpkg} must have the same divides as the geopackages in terrain.gpkgs: {len(missing)} are only "
            f"in it, and {len(extra)} are only in those, for example {examples}"
        )


def check_before_run(gpkgs: list, base_gpkg: Path, output_gpkg: Path) -> None:
    """Find problems before the long run, not after it."""
    if output_gpkg.exists():
        raise TerrainGpkgError(f"terrain.output_gpkg already exists: {output_gpkg}. Give another name, or remove it")
    computed = [divide_id for gpkg in gpkgs for divide_id in divide_ids(gpkg, "divides")]
    check_same_divides(computed, divide_ids(base_gpkg, TABLE), base_gpkg)


def update_attributes(connection, files: list, columns: dict, base_gpkg: Path) -> int:
    import pyarrow.parquet as pq

    rowids = {divide_id: rowid for rowid, divide_id in connection.execute(f'SELECT rowid, divide_id FROM "{TABLE}"')}
    computed = [i for file in files for i in pq.read_table(file, columns=["divide_id"])["divide_id"].to_pylist()]
    check_same_divides(computed, list(rowids), base_gpkg)

    present = table_columns(connection)
    assignments = ", ".join(f'"{name}" = ?' for name in columns)
    with connection:  # one transaction: everything or nothing
        for name, kind in columns.items():
            if name not in present:
                connection.execute(f'ALTER TABLE "{TABLE}" ADD COLUMN "{name}" {kind}')
        for file in files:
            table = pq.read_table(file, columns=["divide_id", *columns])
            rows = [rowids[divide_id] for divide_id in table["divide_id"].to_pylist()]
            values = [table[name].to_pylist() for name in columns]
            connection.executemany(f'UPDATE "{TABLE}" SET {assignments} WHERE rowid = ?', zip(*values, rows))
        connection.execute(
            "UPDATE gpkg_contents SET last_change = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE table_name = ?",
            (TABLE,),
        )
    return len(computed)


def write_gpkg(files: list, base_gpkg: Path, output_gpkg: Path, vegetation: bool) -> int:
    """Copy base_gpkg to output_gpkg with the computed columns of the parquet files.

    Rows are matched by divide_id. Everything else stays as in base_gpkg. Returns the
    number of divides.
    """
    columns = {**TERRAIN_COLUMNS, **({VEGETATION_COLUMN: "TEXT"} if vegetation else {})}
    output_gpkg.parent.mkdir(parents=True, exist_ok=True)
    partial = output_gpkg.with_name(output_gpkg.name + ".partial")
    try:
        shutil.copyfile(base_gpkg, partial)
        connection = sqlite3.connect(partial)
        try:
            count = update_attributes(connection, files, columns, base_gpkg)
            problem = connection.execute("PRAGMA quick_check").fetchone()[0]
            if problem != "ok":
                raise TerrainGpkgError(f"the new geopackage is damaged: {problem}")
            if not vegetation and VEGETATION_COLUMN in table_columns(connection):
                print(f"NOTE: {VEGETATION_COLUMN} is as in {base_gpkg}. To compute it too, set terrain.nlcd.")
        finally:
            connection.close()
        partial.rename(output_gpkg)
    except (sqlite3.Error, OSError) as error:
        raise TerrainGpkgError(f"cannot write {output_gpkg}: {error}") from error
    finally:
        partial.unlink(missing_ok=True)
    return count
