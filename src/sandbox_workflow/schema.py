"""The divide attributes Sandbox uses: their names, units, and the models that need them.

The code uses only the names below. A mapping file, such as
configs/divide_attributes/hydrofabric_2.2.yaml, says which column of a
geopackage or parquet file holds each one, and what to use where it is empty.
"""
import difflib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Real
from pathlib import Path

import pandas as pd
import yaml

# The columns of the v2.2 hydrofabric, relative to the Sandbox folder.
HYDROFABRIC_MAPPING = "configs/divide_attributes/hydrofabric_2.2.yaml"

# Divide attributes computed during --subset (compute_divide_attributes: true),
# or already present in the NextGenSandbox hydrofabric.
DERIVED_DIVIDE_ATTRIBUTES = (
    "twi", "width_dist", "giuh", "N_nash_surface", "K_nash_surface", "terrain_slope", "terrain_aspect",
)
NEXTGENSANDBOX_HYDROFABRIC = "https://zenodo.org/records/25584824"

# JSON, [{"v": value, "frequency": fraction}], so a number cannot be their default.
DISTRIBUTIONS = ("giuh", "twi", "width_dist")

# NWM groundwater coefficients are in m3/s (0.005 everywhere). They become m/h
# with the median divide area of CONUS, 7.3377 km2: many divides are far from
# the ideal 3 to 10 km2, so the median is used instead of each divide's area.
MEDIAN_DIVIDE_AREA_M2 = 7.337700 * 1000 * 1000


def _to_integer(values):
    return values.astype(int)


def _to_fractions(values):
    """Write a divide's only vegetation type, a number, as one type with a fraction of 1."""
    def convert(value):
        if isinstance(value, Real) and not pd.isna(value):
            return json.dumps([{"v": int(value), "frequency": 1.0}])
        return value

    return values.astype(object).map(convert)


@dataclass(frozen=True)
class DivideAttribute:
    unit: str  # in the file
    models: tuple  # that read it
    convert: Callable | None = None  # from the file to what the models read
    optional: bool = False


DIVIDE_ATTRIBUTES = {
    # Soil
    "soil_b": DivideAttribute("dimensionless", ("CFE", "SFT", "SMP")),
    "soil_ksat": DivideAttribute("m/s", ("CFE",)),
    "soil_psisat": DivideAttribute("m", ("CFE", "SFT", "SMP")),
    "soil_porosity": DivideAttribute("m3/m3", ("CFE", "SFT", "SMP")),
    "soil_wilting_point": DivideAttribute("m3/m3", ("CFE",)),
    # CFE's slop: 0 (no flow) to 1, how freely the bottom of the soil drains.
    # It is not the slope of the terrain.
    "soil_slope": DivideAttribute("dimensionless", ("CFE",)),
    # STAS class number
    "soil_type": DivideAttribute("dimensionless", ("CFE", "CASAM", "NOM", "SFT", "SMP"), _to_integer),
    # Vegetation and land surface
    # USGS class number
    "vegetation_type": DivideAttribute("dimensionless", ("NOM", "PET"), _to_integer),
    # Used instead of vegetation_type when present. JSON, [{"v": type, "frequency": fraction}]:
    # one type with fraction 1, or the main types, largest first, with fractions that sum to 1.
    # Without tiles the models use the first.
    "vegetation_fractions": DivideAttribute("dimensionless", ("NOM", "PET"), convert=_to_fractions, optional=True),
    "impervious": DivideAttribute("percent", ("CFE",), lambda percent: percent / 100.0),
    "elevation": DivideAttribute("cm", ("PET", "SNOW17"), lambda cm: cm / 100.0),
    # Groundwater
    "gw_max_storage": DivideAttribute("mm", ("CFE",), lambda mm: mm / 1000.0),
    "gw_coeff": DivideAttribute("m3/s", ("CFE",), lambda m3s: m3s * 3600 / MEDIAN_DIVIDE_AREA_M2),
    "gw_expon": DivideAttribute("dimensionless", ("CFE",)),
    # Terrain, computed by Sandbox
    "terrain_slope": DivideAttribute("degrees", ("NOM",)),
    "terrain_aspect": DivideAttribute("degrees", ("NOM",)),
    "giuh": DivideAttribute("min", ("CFE", "CASAM")),
    "twi": DivideAttribute("dimensionless", ("TOPMODEL",)),
    "width_dist": DivideAttribute("m", ("TOPMODEL",)),
    "N_nash_surface": DivideAttribute("dimensionless", ("CFE",)),
    "K_nash_surface": DivideAttribute("1/h", ("CFE",)),
}


def attributes_for(models, ensemble=False):
    """Return the names of the attributes that the models read. Ensembles weight tiles by vegetation."""
    return [
        name
        for name, attribute in DIVIDE_ATTRIBUTES.items()
        if set(attribute.models) & set(models) or (ensemble and name == "vegetation_fractions")
    ]


class MappingError(ValueError):
    """The mapping, or the file it describes, does not give the attributes the models need."""


@dataclass(frozen=True)
class MappedColumn:
    column: str
    unit: str
    default: float | str | None = None  # for an empty value: a number, or another attribute's name


@dataclass(frozen=True)
class AttributeMapping:
    path: Path
    divide_id: str  # the column with the divide IDs
    columns: dict  # {attribute name: MappedColumn}
    own: bool  # the user's, not the one for the v2.2 hydrofabric


def _needed_by(name, models):
    needed_by = [model for model in models if model in DIVIDE_ATTRIBUTES[name].models]
    return "needed by " + (", ".join(needed_by) or "the ensemble")


def _is_number(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _is_attribute(default, unit, columns):
    """True for the name of an attribute with this unit whose own default is not another attribute."""
    entry = columns.get(default) if isinstance(default, str) and default in DIVIDE_ATTRIBUTES else None
    if not isinstance(entry, list) or DIVIDE_ATTRIBUTES[default].unit != unit:
        return False
    return len(entry) < 3 or not isinstance(entry[2], str)


def _entry_problems(name, entry, columns):
    """Return what is wrong with one attribute's entry in a mapping file."""
    if name not in DIVIDE_ATTRIBUTES:
        similar = difflib.get_close_matches(str(name), DIVIDE_ATTRIBUTES, n=1)
        return ["is not an attribute that Sandbox uses" + (f"; did you mean {similar[0]}?" if similar else "")]
    needed = DIVIDE_ATTRIBUTES[name].unit
    if not isinstance(entry, list) or not 1 <= len(entry) <= 3 or not isinstance(entry[0], str) or not entry[0]:
        return [f"must be [column, unit] or [column, unit, default], with the unit {needed}"]
    unit = entry[1] if len(entry) > 1 else None
    default = entry[2] if len(entry) > 2 else None
    problems = []
    if unit is None:
        problems.append(f"has no unit; Sandbox needs {needed}")
    elif unit != needed:
        problems.append(f"column {entry[0]} is in {unit}, but Sandbox needs {needed}")
    if default is not None and name in DISTRIBUTIONS:
        problems.append("cannot have a default")
    elif default is not None and not _is_number(default) and not _is_attribute(default, needed, columns):
        problems.append(
            f"the default, {default!r}, must be a number, such as 1.0e-5, or the name of an attribute "
            "in this file with the same unit whose own default is a number"
        )
    return problems


def read_mapping(path, models=(), ensemble=False, own=True):
    """Read a mapping file, and check that it gives the attributes that the models need in the right units.

    Raises MappingError with every problem found.
    """
    try:
        content = yaml.safe_load(Path(path).read_text())
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise MappingError(f"cannot read the divide attribute mapping {path}: {error}") from error
    columns = content.get("columns") if isinstance(content, dict) else None
    if not isinstance(columns, dict):
        raise MappingError(f"{path} must have a 'columns' section, with name: [column, unit, default] for each attribute")

    problems = [
        f"{key}: is not a setting of this file; it has only divide_id and columns"
        for key in content if key not in ("divide_id", "columns")
    ]
    divide_id = content.get("divide_id", "divide_id")
    if not isinstance(divide_id, str) or not divide_id:
        problems.append("divide_id: must be the name of the column with the divide IDs")
    for name, entry in columns.items():
        problems += [f"{name}: {problem}" for problem in _entry_problems(name, entry, columns)]
    for name in attributes_for(models, ensemble):
        if name not in columns and (ensemble or not DIVIDE_ATTRIBUTES[name].optional):
            problems.append(f"{name}: is missing, {_needed_by(name, models)}")
    if problems:
        lines = [f"the divide attribute mapping {path} has these problems:", *(f"    {line}" for line in problems)]
        if any("but Sandbox needs" in problem for problem in problems):
            lines.append(
                "  Sandbox does not convert units yet. Convert the values in your file to the unit it needs,\n"
                "  then write that unit in the mapping."
            )
        raise MappingError("\n".join(lines))
    return AttributeMapping(
        Path(path), divide_id, {name: MappedColumn(*entry) for name, entry in columns.items()}, own
    )


def load_mapping(sandbox_dir, path, models, ensemble=False):
    """Return the user's mapping (general.divide_attributes_mapping), or the one for the v2.2 hydrofabric."""
    return read_mapping(path or Path(sandbox_dir) / HYDROFABRIC_MAPPING, models, ensemble, own=path is not None)


def find_column(table_columns, column):
    """Return a file's name for a column, or None.

    R writes "=" in a column name as ".", so stag=1 and stag.1 are the same column.
    """
    wanted = column.replace("=", ".")
    return next((name for name in table_columns if name.replace("=", ".") == wanted), None)


def find_columns(table_columns, names, mapping):
    """Return the attributes whose columns are in the file, and the ones that are missing.

    The v2.2 mapping lists every attribute, so an optional one may not be in
    the file. A user's own mapping lists what the file has.
    """
    names = [name for name in names if name in mapping.columns]
    found = [name for name in names if find_column(table_columns, mapping.columns[name].column) is not None]
    missing = [
        name for name in names
        if name not in found and (mapping.own or not DIVIDE_ATTRIBUTES[name].optional)
    ]
    return found, missing


def describe(name, mapping):
    column = mapping.columns[name].column
    return name if column == name else f"{name} (column {column})"


def check_id_column(table_columns, id_column, source):
    if id_column not in table_columns:
        raise MappingError(f"{source} has no column {id_column} with the divide IDs.")


def check_columns(table_columns, names, mapping, models, source, from_parquet=False):
    """Return the attributes that the file has. Raises MappingError when it lacks some that the models need."""
    found, missing = find_columns(table_columns, names, mapping)
    if not missing:
        return found
    lines = [f"{source} has no columns for these divide attributes:"]
    for name in missing:
        line = f"    {describe(name, mapping)}, {_needed_by(name, models)}"
        similar = difflib.get_close_matches(mapping.columns[name].column, table_columns, n=1, cutoff=0.8)
        lines.append(line + (f"; the file has {similar[0]}" if similar and mapping.own else ""))
    if mapping.own:
        lines.append(f"  Correct the column names in {mapping.path}, or add the columns to the file.")
    elif from_parquet:
        lines.append(
            "  sandbox --conf needs the soil, groundwater, and land cover attributes of the hydrofabric\n"
            "  as well as the terrain attributes. sandbox terrain writes both only when the geopackage\n"
            "  it is given has a 'divide-attributes' layer; otherwise add those columns to the file.\n"
            "  If the file has them under other names, set general.divide_attributes_mapping."
        )
    elif set(missing) <= set(DERIVED_DIVIDE_ATTRIBUTES):
        lines.append(
            "  Subset from the NextGenSandbox hydrofabric, which includes them:\n"
            f"    {NEXTGENSANDBOX_HYDROFABRIC}\n"
            "  or set subsetting.hydrofabric.compute_divide_attributes: true to compute them,\n"
            "  then run sandbox --subset again."
        )
    raise MappingError("\n".join(lines))


def fill_empty(name, table, mapping):
    """Return an attribute's column with its empty values filled, where the mapping has a default."""
    mapped = mapping.columns[name]
    values = table[find_column(table.columns, mapped.column)]
    default = mapped.default
    if isinstance(default, str):
        in_table = find_column(table.columns, mapping.columns[default].column) is not None
        default = fill_empty(default, table, mapping) if in_table else None
    if default is None or not values.isna().any():
        return values
    return values.astype(object).where(values.notna(), default).infer_objects()


def convert(name, values):
    """Return an attribute as the models read it."""
    function = DIVIDE_ATTRIBUTES[name].convert
    return function(values) if function else values


def get_schema_flowpath_attributes(gdf_flowpath, for_gage_id = False):
    schema = gdf_flowpath.dtypes

    df = {}

    # key, downstream, and mainstem should come from flowlines column names, and not from flowpaths-attributes
    df['mainstem'] = 'mainstem'
    df['key'] = "id"
    df['downstream'] = "toid"
    df['alt'] = "alt"    # should come from flowpaths-attributes

    for d in schema.index:

        if (for_gage_id):
            if 'id' == d or 'link' == d:
                df['key'] = d

        #if 'id' == d or 'link' == d:
        #    df['key'] = d

        #if 'to' == d:
        #    df['downstream'] = d

        if 'length_m' == d or 'Length_m' == d:
            df['dx'] = d

        if 'n' == d :
            df['n'] = d

        if 'nCC' == d:
            df['ncc'] = d

        if 'So' == d:
            df['s0'] = d

        if 'BtmWdth' == d:
            df['bw'] = d

        if 'rl_NHDWaterbodyComID' == d or 'WaterbodyID' == d:
            df['waterbody'] = d 

        if 'rl_gages' == d or 'gage' == d:
            df['gages'] = d

        if 'TopWdth' == d:
            df['tw'] = d

        if 'TopWdthCC' == d:
            df['twcc'] = d

        if 'alt' == d:
            df['alt'] = d

        if 'MusK' == d:
            df['musk'] = d

        if 'MusX' == d:
            df['musx'] = d

        if 'ChSlp' == d:
            df['cs'] = d

    return df
