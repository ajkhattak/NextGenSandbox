############################################################################################
# Author  : Ahmad Jan Khattak
# Contact : ajkhattak@gmail.com
# Date    : May 22, 2026
############################################################################################

import os
import sys
import argparse
import re
import copy
import glob
import json
import subprocess
import pandas as pd
import geopandas as gpd
import numpy as np
import fiona
import yaml
import platform
import math
from pathlib import Path

try:
    from sandbox_workflow import schema
except:
    import schema

os_name = platform.system()



# Divide attributes computed during --subset (compute_divide_attributes: true),
# or already present in the NextGenSandbox hydrofabric.
DERIVED_DIVIDE_ATTRIBUTES = (
    "twi", "width_dist", "giuh", "N_nash_surface", "K_nash_surface", "terrain_slope", "terrain_aspect",
)
NEXTGENSANDBOX_HYDROFABRIC = "https://zenodo.org/records/25584824"


def describe(name, mapping):
    column = mapping[name].column
    return name if column == name else f"{name} (column {column})"


def fill_empty_values(table, names, mapping, source):
    """Return {name: values} with empty values replaced by the mapping's defaults; stop where it has none."""
    filled, errors = {}, []
    for name in names:
        empty = table[schema.find_column(table, mapping[name].column)].isna()
        filled[name] = schema.fill_empty(name, table, mapping)
        still_empty = filled[name].isna()
        if still_empty.any():
            errors.append(
                f"    {describe(name, mapping)}: {still_empty.sum()} of {len(table)} divides, "
                f"for example {still_empty.idxmax()}"
            )
        elif empty.any():
            print(
                f"NOTE: {describe(name, mapping)} is empty for {empty.sum()} of {len(table)} divides; "
                f"using the default, {mapping[name].default}."
            )
    if errors:
        sys.exit("\n".join([
            f"ERROR: {source} has empty values for divide attributes without a default:", *errors,
            "  Run sandbox --subset again, or fill these values in the file.",
        ]))
    return filled


def stop_if_attributes_missing(missing, mapping, models, source, from_parquet=False):
    """Stop with an explanation when the source of the divide attributes lacks some that the models need."""
    if not missing:
        return
    lines = [f"ERROR: {source} has no columns for these divide attributes:"]
    for name in missing:
        needed_by = ", ".join(model for model in models if model in schema.DIVIDE_ATTRIBUTES[name].models)
        lines.append(f"    {describe(name, mapping)}, needed by {needed_by}")
    if from_parquet:
        lines.append(
            "  sandbox --conf needs the soil, groundwater, and land cover attributes of the hydrofabric\n"
            "  as well as the terrain attributes. sandbox terrain writes both only when the geopackage\n"
            "  it is given has a 'divide-attributes' layer; otherwise add those columns to the file."
        )
    elif set(missing) <= set(DERIVED_DIVIDE_ATTRIBUTES):
        lines.append(
            "  Subset from the NextGenSandbox hydrofabric, which includes them:\n"
            f"    {NEXTGENSANDBOX_HYDROFABRIC}\n"
            "  or set subsetting.hydrofabric.compute_divide_attributes: true to compute them,\n"
            "  then run sandbox --subset again."
        )
    sys.exit("\n".join(lines))


def read_divide_attributes(gpkg_file, divide_ids, parquet_file=None):
    """Return the attributes of divide_ids, in that order, indexed by divide_id.

    They come from parquet_file (general.divide_attributes), which may cover a
    whole region, or else from the geopackage's own layer.
    """
    if parquet_file:
        attributes = pd.read_parquet(parquet_file, filters=[("divide_id", "in", list(divide_ids))])
    else:
        try:
            attributes = gpd.read_file(gpkg_file, layer='divide-attributes')
        except Exception:
            try:
                attributes = gpd.read_file(gpkg_file, layer='model_attributes')
            except Exception:
                sys.exit(
                    f"ERROR: {gpkg_file} has no 'divide-attributes' layer.\n"
                    "  Set general.divide_attributes to a parquet file with the attributes of its divides."
                )

    source = parquet_file or gpkg_file
    attributes = attributes.set_index("divide_id")
    repeated = attributes.index[attributes.index.duplicated()].unique()
    if len(repeated):
        sys.exit(f"ERROR: {source} has more than one row for {len(repeated)} divides, for example {repeated[0]}.")
    missing = [divide_id for divide_id in divide_ids if divide_id not in attributes.index]
    if missing:
        sys.exit(
            f"ERROR: {source} has no attributes for {len(missing)} of the {len(divide_ids)} divides in\n"
            f"  {gpkg_file}, for example {missing[0]}."
        )
    return attributes.loc[list(divide_ids)]


def read_divides(gpkg_file):
    """Return the divides to configure, indexed by divide_id, without landscape divides.

    Hydrofabric v4.0 marks inland sinks as 'landscape' (lnd-...). They have no
    flowpath yet, so they are left out until the hydrofabric is fixed.
    """
    divides = gpd.read_file(gpkg_file, layer='divides').set_index("divide_id")
    if "type" not in divides:
        return divides
    landscape = divides["type"] == "landscape"
    if landscape.any():
        print(
            f"WARNING: skipping {landscape.sum()} of {len(divides)} divides in {gpkg_file}: "
            "they are of type 'landscape' and have no flowpath."
        )
        divides = divides[~landscape]
    if divides.empty:
        sys.exit(f"ERROR: {gpkg_file} has only landscape divides, so there is nothing to configure.")
    return divides


def divide_lengths(gpkg_file, divides):
    """Return lengthkm of each divide: its own, or that of its flowpath (Hydrofabric v4.0)."""
    if "lengthkm" in divides:
        return divides["lengthkm"]
    flowpaths = gpd.read_file(gpkg_file, layer='flowpaths', ignore_geometry=True)
    lengths = flowpaths.dropna(subset=["divide_id"]).set_index("divide_id")["lengthkm"]
    return lengths.reindex(divides.index)


class SandboxData:

    def __init__(self, ctx, gage_id, gpkg_file, output_dir, config_dir=None):

        #self.ctx = ctx
        self.gage_id = str(gage_id)
        self.gpkg_file = gpkg_file
        self.output_dir = Path(output_dir)
        self.config_dir = (
            Path(config_dir)
            if config_dir is not None
            else self.output_dir / "configs"
        )
                         
        self.soil_params_NWM_dir = os.path.join(ctx.ngen_dir,
                                                "extern/noah-owp-modular/noah-owp-modular/parameters")

        self.gdf, self.catids = self.read_gpkg_file(ctx)

        self.soil_class_NWM, self.vegetation_height = self.get_soil_class_NWM()

        self.save_ensemble_weights(ctx)
        
    def get_soil_class_NWM(self):
        nom_soil_file = os.path.join(self.soil_params_NWM_dir, "SOILPARM.TBL")
        header = ['index', 'BB', 'DRYSMC', 'F11', 'MAXSMC', 'REFSMC', 'SATPSI', 'SATDK', 'SATDW',
                  'WLTSMC', 'QTZ', 'BVIC', 'AXAJ', 'BXAJ', 'XXAJ', 'BDVIC', 'BBVIC', 'GDVIC', 'ISLTYP']
        df = pd.read_table(nom_soil_file, delimiter=',', index_col=0, skiprows=3, nrows=19, names=header)

        nom_veg_file = os.path.join(self.soil_params_NWM_dir, "MPTABLE.TBL")
        with open(nom_veg_file, 'r') as f:
            lines = f.readlines()

        # Extract HVT values
        for line in lines:
            if line.strip().startswith("HVT"):
                hvt_line = line.split('=')[1]   # Remove 'HVT =' or 'HVT   ='
                hvt_values = [float(x.strip().rstrip(',')) for x in hvt_line.strip().split(',') if x.strip()]
                HVT = {i: val for i, val in enumerate(hvt_values, start=1)}
                break

        return df, HVT

    def read_gpkg_file(self, ctx):
        """Return the attributes that the models read, by the names in schema.py, and the catchment numbers."""
        gdf_div = read_divides(self.gpkg_file).to_crs("EPSG:4326")

        if ctx.verbosity >= 3:
            print("Geopackage layers: ", fiona.listlayers(self.gpkg_file), "\n")

        gdf = gpd.GeoDataFrame(data={'geometry': gdf_div['geometry'].values}, index=gdf_div.index)
        gdf['divide_area']     = gdf_div["areasqkm"].fillna(1.0)
        gdf['flowpath_length'] = divide_lengths(self.gpkg_file, gdf_div).fillna(1.0)

        # LSTM and dHBV read their attributes from their own files
        names = schema.attributes_for(ctx.formulation_models, ensemble=ctx.ensemble_enabled)
        if names:
            # The same divides in the same order as gdf_div
            parquet_file = ctx.divide_attributes
            table = read_divide_attributes(self.gpkg_file, gdf_div.index, parquet_file)
            mapping = schema.read_mapping(Path(ctx.sandbox_dir) / schema.HYDROFABRIC_MAPPING)
            found, missing = schema.find_columns(table, names, mapping)
            stop_if_attributes_missing(
                missing, mapping, ctx.formulation_models, parquet_file or self.gpkg_file,
                from_parquet=bool(parquet_file),
            )
            for name, values in fill_empty_values(table, found, mapping, parquet_file or self.gpkg_file).items():
                gdf[name] = schema.convert(name, values)

        gdf['soil_refkdt'] = 3.0

        if 'soil_b' in gdf:
            mask = gdf['soil_b'].gt(0.0)
            gdf.loc[~mask, 'soil_b'] = gdf['soil_b'][mask].min()

        if 'elevation' in gdf:
            if ctx.schema_type == 'dangermond':
                gdf['elevation'] = gdf['elevation'] / 100.0
            gdf.loc[gdf['elevation'].le(0.0), 'elevation'] = 1.0

        catids = [int(re.findall('[0-9]+', s)[0]) for s in gdf_div.index]

        return gdf, catids

    def save_ensemble_weights(self, ctx, file_format="csv"):

        if not ctx.ensemble_enabled:
            return
        if "vegetation_fractions" not in self.gdf.columns:
            raise ValueError(
                "Enabled ensembles require the IVGTYP_nlcd divide attribute. "
                "Generate the hydrofabric with "
                "subsetting.vegetation.classification_method: fraction."
            )

        rows = []

        for catID in self.catids:
            cat_name = 'cat-' + str(catID)

            raw_vegetation = self.gdf.loc[cat_name]["vegetation_fractions"]
            try:
                veg_type_nlcd = json.loads(raw_vegetation)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError(
                    f"{cat_name}: IVGTYP_nlcd must contain valid vegetation "
                    "fraction JSON"
                ) from exc
            df = pd.DataFrame(veg_type_nlcd, columns=['v', 'frequency'])
            frequencies = df['frequency'].tolist()

            if len(frequencies) not in {1, ctx.ensemble_size}:
                raise ValueError(
                    f"{cat_name}: expected either 1 or {ctx.ensemble_size} "
                    "vegetation fractions for the configured ensemble, "
                    f"found {len(frequencies)}"
                )
            if any(frequency < 0 for frequency in frequencies):
                raise ValueError(
                    f"{cat_name}: ensemble weights cannot be negative"
                )
            if not np.isclose(sum(frequencies), 1.0, atol=1e-3):
                raise ValueError(
                    f"{cat_name}: ensemble weights must sum to 1, "
                    f"found {sum(frequencies)}"
                )

            frequencies.extend(
                [0.0] * (ctx.ensemble_size - len(frequencies))
            )

            rows.append([cat_name] + frequencies)

        columns = [
            "divide_id",
            *(f"weight_{i+1}" for i in range(ctx.ensemble_size)),
        ]
       
        out_df = pd.DataFrame(rows, columns=columns)

        # Save file
        self.config_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.config_dir / "ensemble_weights"

        if file_format == "csv":
            out_df.to_csv(out_path.with_suffix(".csv"), index=False)
        elif file_format == "parquet":
            out_df.to_parquet(out_path.with_suffix(".parquet"), index=False)
        else:
            raise ValueError("file_format must be one of ['csv', 'parquet']")

    def get_flowpath_attributes(self,
                                full_schema=False,
                                gage_id=False):

        layers = fiona.listlayers(self.gpkg_file)
        flowpath_layer = [layer for layer in layers if 'flowpath' in layer and not 'flowpaths' in layer][0]
        gdf_fp_attr = gpd.read_file(self.gpkg_file, layer=flowpath_layer)
        params = schema.get_schema_flowpath_attributes(gdf_fp_attr, for_gage_id=gage_id)

        if full_schema:
            return params
        elif gage_id:
            gage_id = params['gages']
            waterbody_id = params['key']
            gdf_fp_cols = gdf_fp_attr[[waterbody_id, gage_id]]
            basin_gage = gdf_fp_cols[gdf_fp_cols[gage_id].notna()]
            basin_gage_id = basin_gage[waterbody_id].tolist()
            return basin_gage_id
