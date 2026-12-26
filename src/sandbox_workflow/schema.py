"""The divide attributes Sandbox uses: their names, units, and the models that need them.

The code uses only the names below. A mapping file, such as
configs/divide_attributes/hydrofabric_2.2.yaml, says which column of a
geopackage or parquet file holds each one.
"""
import json
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Real

import pandas as pd
import yaml

# The columns of the v2.2 hydrofabric, relative to the Sandbox folder.
HYDROFABRIC_MAPPING = "configs/divide_attributes/hydrofabric_2.2.yaml"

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
    unit: str  # in the file; for a class number, its classification
    models: tuple  # that read it
    default: float | None = None  # for an empty value, in the file's unit
    convert: Callable | None = None  # from the file to what the models read
    optional: bool = False


DIVIDE_ATTRIBUTES = {
    # Soil
    "soil_b": DivideAttribute("dimensionless", ("CFE", "SFT", "SMP"), 16),
    "soil_ksat": DivideAttribute("m/s", ("CFE",), 0.00000338),
    "soil_psisat": DivideAttribute("m", ("CFE", "SFT", "SMP"), 0.355),
    "soil_porosity": DivideAttribute("m3/m3", ("CFE", "SFT", "SMP"), 0.439),
    "soil_wilting_point": DivideAttribute("m3/m3", ("CFE",), 0.066),
    # CFE's slop: 0 (no flow) to 1, how freely the bottom of the soil drains.
    # It is not the slope of the terrain.
    "soil_slope": DivideAttribute("dimensionless", ("CFE",), 1.0),
    "soil_type": DivideAttribute("STAS", ("CFE", "CASAM", "NOM", "SFT", "SMP"), 1, _to_integer),
    # Vegetation and land surface
    "vegetation_type": DivideAttribute("USGS", ("NOM", "PET"), 1, _to_integer),
    # Used instead of vegetation_type when present. JSON, [{"v": type, "frequency": fraction}]:
    # one type with fraction 1, or the main types, largest first, with fractions that sum to 1.
    # Without tiles the models use the first.
    "vegetation_fractions": DivideAttribute("USGS", ("NOM", "PET"), convert=_to_fractions, optional=True),
    "impervious": DivideAttribute("percent", ("CFE",), 0.0, lambda percent: percent / 100.0),
    "elevation": DivideAttribute("cm", ("PET", "SNOW17"), 4, lambda cm: cm / 100.0),
    # Groundwater
    "gw_max_storage": DivideAttribute("mm", ("CFE",), 0.01, lambda mm: mm / 1000.0),
    "gw_coeff": DivideAttribute("m3/s", ("CFE",), 1.8e-05, lambda m3s: m3s * 3600 / MEDIAN_DIVIDE_AREA_M2),
    "gw_expon": DivideAttribute("dimensionless", ("CFE",), 6.0),
    # Terrain, computed by Sandbox. giuh, twi, and width_dist are JSON like vegetation_fractions.
    "terrain_slope": DivideAttribute("degrees", ("NOM",), 0.0),
    "terrain_aspect": DivideAttribute("degrees", ("NOM",), 0.0),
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


def read_mapping(path):
    """Return {attribute name: column} from a mapping file."""
    with open(path) as file:
        return {name: column for name, (column, _unit) in yaml.safe_load(file)["columns"].items()}


def find_columns(table, names, mapping):
    """Return {name: column in the table}, and the missing names that are not optional.

    R writes "=" in a column name as ".", so stag=1 and stag.1 are the same column.
    """
    columns = {column.replace("=", "."): column for column in table.columns}
    found = {name: columns[mapping[name]] for name in names if mapping[name] in columns}
    missing = [name for name in names if name not in found and not DIVIDE_ATTRIBUTES[name].optional]
    return found, missing


def model_values(name, values):
    """Return an attribute as the models read it: empty values filled, unit converted."""
    attribute = DIVIDE_ATTRIBUTES[name]
    if attribute.default is not None:
        values = values.fillna(attribute.default)
    return attribute.convert(values) if attribute.convert else values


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
