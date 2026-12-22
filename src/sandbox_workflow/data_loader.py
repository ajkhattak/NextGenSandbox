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
DERIVED_DIVIDE_ATTRIBUTES = ("twi", "width_dist", "giuh", "N_nash_surface", "K_nash_surface")
NEXTGENSANDBOX_HYDROFABRIC = "https://zenodo.org/records/25265509"


# Attributes that come with the hydrofabric (soil, groundwater, land cover, ...).
HYDROFABRIC_ATTRIBUTES = (
    "soil_b", "soil_dksat", "soil_psisat", "soil_smcmax", "soil_smcwlt",
    "gw_Zmax", "gw_Coeff", "gw_Expon", "slope_1km", "ISLTYP", "IVGTYP",
    "elevation_mean", "slope_mean", "aspect_mean", "impervious_mean",
)


def stop_if_attributes_missing(params, source, from_parquet=False):
    """Stop with an explanation when the source of the divide attributes lacks some."""
    if from_parquet:
        missing = [
            name for name in HYDROFABRIC_ATTRIBUTES + DERIVED_DIVIDE_ATTRIBUTES if name not in params
        ]
        if missing:
            sys.exit(
                f"ERROR: {source} (general.divide_attributes) has no columns for {', '.join(missing)}.\n"
                "  sandbox --conf needs the soil, groundwater, and land cover attributes of the hydrofabric\n"
                "  as well as the terrain attributes. sandbox terrain writes both only when the geopackage\n"
                "  it is given has a 'divide-attributes' layer; otherwise add those columns to the file."
            )
        return

    missing = [name for name in DERIVED_DIVIDE_ATTRIBUTES if name not in params]
    if not missing:
        return
    sys.exit(
        f"ERROR: {source} has no {', '.join(missing)} in its divide attributes.\n"
        "  Subset from the NextGenSandbox hydrofabric, which includes them:\n"
        f"    {NEXTGENSANDBOX_HYDROFABRIC}\n"
        "  or set subsetting.hydrofabric.compute_divide_attributes: true to compute them,\n"
        "  then run sandbox --subset again."
    )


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
        #ctx = self.ctx
        gdf_div = read_divides(self.gpkg_file).to_crs("EPSG:4326")

        # The same divides in the same order as gdf_div
        parquet_file = getattr(ctx, "divide_attributes", None)
        gdf_soil = read_divide_attributes(self.gpkg_file, gdf_div.index, parquet_file)

        layers = fiona.listlayers(self.gpkg_file)
        flowpath_layer = [layer for layer in layers if 'flowpath' in layer][0]

        if ctx.verbosity >= 3:
            print("Geopackage layers: ", layers, "\n")

        params = schema.get_schema_model_attributes(gdf_soil)
        stop_if_attributes_missing(params, parquet_file or self.gpkg_file, from_parquet=bool(parquet_file))

        gdf_soil['soil_b']           = gdf_soil[params['soil_b']].fillna(16)
        gdf_soil['soil_dksat']       = gdf_soil[params['soil_dksat']].fillna(0.00000338)
        gdf_soil['soil_psisat']      = gdf_soil[params['soil_psisat']].fillna(0.355)
        gdf_soil['soil_smcmax']      = gdf_soil[params['soil_smcmax']].fillna(0.439)
        gdf_soil['soil_smcwlt']      = gdf_soil[params['soil_smcwlt']].fillna(0.066)
        gdf_soil['gw_Zmax']          = gdf_soil[params['gw_Zmax']].fillna(0.01)
        gdf_soil['gw_Coeff']         = gdf_soil[params['gw_Coeff']].fillna(1.8e-05)
        gdf_soil['gw_Expon']         = gdf_soil[params['gw_Expon']].fillna(6.0)
        gdf_soil['slope_1km']        = gdf_soil[params['slope_1km']].fillna(1.0)
        gdf_soil['ISLTYP']           = gdf_soil[params['ISLTYP']].fillna(1).astype(int)
        gdf_soil['IVGTYP']           = gdf_soil[params['IVGTYP']].fillna(1).astype(int)
        gdf_soil['gw_Zmax']          = gdf_soil['gw_Zmax'] / 1000.0
        gdf_soil['gw_Coeff']         = gdf_soil['gw_Coeff'] * 3600 / (7.337700 * 1000 * 1000)
        gdf_soil['elevation_mean']   = gdf_soil[params['elevation_mean']].fillna(4) / 100. # convert cm to m
        gdf_soil['slope_mean']       = gdf_soil[params['slope_mean']].fillna(0.0)
        gdf_soil['aspect_mean']      = gdf_soil[params['aspect_mean']].fillna(0.0)
        gdf_soil['impervious_mean']  = gdf_soil[params['impervious_mean']].fillna(0.0) / 100. # convert percent to fraction
        gdf_soil['terrain_slope']    = gdf_soil[params['terrain_slope']].fillna(0.0)
        gdf_soil['divide_area']      = gdf_div["areasqkm"].fillna(1.0)
        gdf_soil['flowpath_length']  = divide_lengths(self.gpkg_file, gdf_div).fillna(1.0)
        
        if ctx.schema_type == 'dangermond':
            gdf_soil['elevation_mean'] = gdf_soil['elevation_mean'] / 100.0

        if 'refkdt' in gdf_soil:
            gdf_soil['soil_refkdt'] = gdf_soil[params['soil_refkdt']].fillna(3.0)
        else:
            gdf_soil['soil_refkdt'] = 3.0

        gdf = gpd.GeoDataFrame(data={'geometry': gdf_div['geometry'].values}, index=gdf_soil.index)
        gdf['soil_b']          = gdf_soil['soil_b'].copy()
        gdf['soil_satdk']      = gdf_soil['soil_dksat'].copy()
        gdf['soil_satpsi']     = gdf_soil['soil_psisat'].copy()
        gdf['soil_slop']       = gdf_soil['slope_1km'].copy()
        gdf['soil_smcmax']     = gdf_soil['soil_smcmax'].copy()
        gdf['soil_wltsmc']     = gdf_soil['soil_smcwlt'].copy()
        gdf['soil_refkdt']     = gdf_soil['soil_refkdt'].copy()
        gdf['max_gw_storage']  = gdf_soil['gw_Zmax'].copy()
        gdf['Cgw']             = gdf_soil['gw_Coeff'].copy()
        gdf['gw_expon']        = gdf_soil['gw_Expon'].copy()
        gdf['ISLTYP']          = gdf_soil['ISLTYP'].copy()
        gdf['IVGTYP']          = gdf_soil['IVGTYP'].copy()
        gdf['elevation_mean']  = gdf_soil['elevation_mean'].copy()
        gdf['slope_mean']      = gdf_soil['slope_mean'].copy()
        gdf['aspect_mean']     = gdf_soil['aspect_mean'].copy()
        gdf['impervious_mean'] = gdf_soil['impervious_mean'].copy()

        mask = gdf['soil_b'].gt(0.0)
        min_value = gdf['soil_b'][mask].min()
        mask = gdf['soil_b'].le(0.0)
        gdf.loc[mask, 'soil_b'] = min_value

        mask = gdf['elevation_mean'].le(0.0)
        gdf.loc[mask, 'elevation_mean'] = 1.0


        gdf['twi'] = gdf_soil[params['twi']]
        gdf['width_dist'] = gdf_soil[params['width_dist']]


        gdf['giuh'] = gdf_soil[params['giuh']]
        gdf['N_nash_surface'] = gdf_soil[params['N_nash_surface']]
        gdf['K_nash_surface'] = gdf_soil[params['K_nash_surface']]

        gdf['terrain_slope'] = gdf_soil[params['terrain_slope']]

        gdf['divide_area'] = gdf_soil['divide_area']
        gdf['flowpath_length'] = gdf_soil['flowpath_length']

        if "IVGTYP_nlcd" in params and params["IVGTYP_nlcd"] in gdf_soil.columns:
            gdf["IVGTYP_nlcd"] = gdf_soil[params["IVGTYP_nlcd"]]
         

        catids = [int(re.findall('[0-9]+', s)[0]) for s in gdf_div.index]

        return gdf, catids

    def save_ensemble_weights(self, ctx, file_format="csv"):

        if not ctx.ensemble_enabled:
            return
        if "IVGTYP_nlcd" not in self.gdf.columns:
            raise ValueError(
                "Enabled ensembles require the IVGTYP_nlcd divide attribute. "
                "Generate the hydrofabric with "
                "subsetting.vegetation.classification_method: fraction."
            )

        rows = []

        for catID in self.catids:
            cat_name = 'cat-' + str(catID)

            raw_vegetation = self.gdf.loc[cat_name]["IVGTYP_nlcd"]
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
