"""The configuration file of `sandbox terrain` (configs/terrain_config.yaml).

It is separate from sandbox_config.yaml: generating terrain attributes is a
one-time step for whoever prepares a hydrofabric, not part of the workflow.
"""

import difflib
import glob
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config_paths import resolve_path

KEYS = (
    "gpkgs", "dem", "rasters", "nlcd", "output_dir", "aggregate_factor", "combined_parquet", "base_gpkg", "output_gpkg",
)


class TerrainConfigError(Exception):
    """The configuration file has problems, one per line."""


@dataclass
class TerrainConfig:
    gpkgs: list
    output: Path
    dem: str | None = None
    # The folder of each geopackage's existing rasters; empty to use the output folder.
    rasters: dict = field(default_factory=dict)
    aggregate_factor: int | None = None
    combined_parquet: bool = False
    nlcd: Path | None = None
    # Write a copy of base_gpkg with the computed attributes to output_gpkg.
    base_gpkg: Path | None = None
    output_gpkg: Path | None = None


def is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def find_gpkgs(patterns, base: Path, problems: list) -> list:
    found = []
    for pattern in patterns:
        path = resolve_path(base, pattern)
        if glob.has_magic(str(path)):
            matches = [Path(match) for match in sorted(glob.glob(str(path))) if match.lower().endswith(".gpkg")]
            if not matches:
                problems.append(f"terrain.gpkgs: no geopackages match {path}")
            found += matches
        elif path.suffix.lower() != ".gpkg" or not path.is_file():
            problems.append(f"terrain.gpkgs: not a geopackage file: {path}")
        else:
            found.append(path)
    # The same file may match twice; two files with one name would share results.
    found = list(dict.fromkeys(path.resolve() for path in found))
    for name in sorted({path.stem for path in found}):
        same = [str(path) for path in found if path.stem == name]
        if len(same) > 1:
            problems.append(
                f"terrain.gpkgs: results are named after the geopackage, so these need different names: {', '.join(same)}"
            )
    return found


def find_rasters(rasters: str, patterns, gpkgs, base: Path, problems: list) -> dict:
    """The raster folder of each geopackage: `*` stands for what `*` matches in gpkgs."""
    folder = str(resolve_path(base, rasters))
    if "*" not in folder:
        if len(gpkgs) > 1:
            problems.append(
                "terrain.rasters: one folder cannot serve several geopackages; use * for the part that differs"
            )
        return {gpkg: Path(folder).resolve() for gpkg in gpkgs}

    name = Path(patterns[0]).name
    if len(patterns) != 1 or name.count("*") != 1 or str(patterns[0]).count("*") != 1 or folder.count("*") != 1:
        problems.append(
            "terrain.rasters: to use *, give gpkgs as one pattern with one * in the filename, and use one * here"
        )
        return {}
    before, after = name.split("*")
    matched = re.compile(re.escape(before) + "(.*)" + re.escape(after))
    folders = {}
    for gpkg in gpkgs:
        match = matched.fullmatch(gpkg.name)
        if match is None:  # a link to a file with another name
            problems.append(f"terrain.rasters: cannot tell the raster folder of {gpkg}")
            continue
        folders[gpkg] = Path(folder.replace("*", match.group(1))).resolve()
    return folders


def load(path: Path) -> TerrainConfig:
    """Read and check the file. Relative paths are taken from its folder."""
    try:
        config = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise TerrainConfigError(f"cannot read {path}: {error}") from error
    if not isinstance(config, dict) or not isinstance(config.get("terrain"), dict):
        raise TerrainConfigError(f"{path} has no terrain section; see configs/terrain_config.yaml")

    terrain = config["terrain"]
    problems = [f"{key}: unknown section; this file has only terrain" for key in config if key != "terrain"]
    for key in terrain:
        if key not in KEYS:
            close = difflib.get_close_matches(str(key), KEYS, n=1)
            hint = f"did you mean {close[0]}?" if close else f"known settings: {', '.join(KEYS)}"
            problems.append(f"terrain.{key}: unknown setting; {hint}")

    base = path.resolve().parent
    patterns = terrain.get("gpkgs")
    patterns = [patterns] if isinstance(patterns, str) else patterns
    if not isinstance(patterns, list) or not patterns or not all(is_text(item) for item in patterns):
        problems.append("terrain.gpkgs: give a geopackage, a pattern such as /path/to/*.gpkg, or a list of them")
        patterns = []
    if not is_text(terrain.get("output_dir")):
        problems.append("terrain.output_dir: give the folder for the results")
    for key in ("dem", "rasters", "nlcd", "base_gpkg", "output_gpkg"):
        if terrain.get(key) is not None and not is_text(terrain[key]):
            problems.append(f"terrain.{key}: must be a path, or left out")
    factor = terrain.get("aggregate_factor")
    if factor is not None and (type(factor) is not int or factor < 1):
        problems.append("terrain.aggregate_factor: must be a whole number, 1 or more")
    combined = terrain.get("combined_parquet", False)
    if type(combined) is not bool:
        problems.append("terrain.combined_parquet: must be true or false")

    files = {
        key: resolve_path(base, terrain[key]).resolve()
        for key in ("nlcd", "base_gpkg", "output_gpkg")
        if is_text(terrain.get(key))
    }
    for key in ("nlcd", "base_gpkg"):
        if key in files and not files[key].is_file():
            problems.append(f"terrain.{key}: file not found: {files[key]}")
    if ("base_gpkg" in files) != ("output_gpkg" in files):
        problems.append("terrain.base_gpkg, terrain.output_gpkg: give both, or neither")
    if "output_gpkg" in files and files["output_gpkg"].suffix.lower() != ".gpkg":
        problems.append("terrain.output_gpkg: must end in .gpkg")

    gpkgs = find_gpkgs(patterns, base, problems)
    rasters = {}
    if gpkgs and is_text(terrain.get("rasters")):
        rasters = find_rasters(terrain["rasters"], patterns, gpkgs, base, problems)
    if problems:
        raise TerrainConfigError("\n".join(problems))

    dem = terrain.get("dem")
    if dem is not None and "://" not in dem and not dem.startswith("/vsi"):
        dem = str(resolve_path(base, dem))
    return TerrainConfig(
        gpkgs=gpkgs,
        output=resolve_path(base, terrain["output_dir"]).resolve(),
        dem=dem,
        rasters=rasters,
        aggregate_factor=factor,
        combined_parquet=combined,
        **files,
    )
