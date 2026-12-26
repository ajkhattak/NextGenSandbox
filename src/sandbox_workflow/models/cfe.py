import os
import sys
import yaml
import json
import pandas as pd
import numpy as np

from sandbox_workflow.models_registry import register_model
from sandbox_workflow.configuration import ConfigurationGenerator


def stop_if_spatial_parameters(template, basefile_path):
    """Stop config generation when a CFE basefile asks for spatial parameters.

    Spatial parameters (a ``spatial:`` section, for example ``[refkdt]``) are
    not ready yet: they need more work and testing before they can be used.
    """
    spatial = template.get("spatial")
    if spatial:
        names = ", ".join(str(name) for name in spatial) if isinstance(spatial, list) else str(spatial)
        sys.exit(
            "ERROR: CFE spatial parameters are not ready yet; they need more testing "
            "before they can be used.\n"
            f"  {basefile_path} has a 'spatial:' section ({names}).\n"
            "  Comment out or remove that section, then run sandbox --conf again."
        )


@register_model("CFE")
class CFEConfigurationGenerator(ConfigurationGenerator):
    def __init__(self, ctx, static_data, output_dir):
        super().__init__(static_data)
        self.ctx = ctx
        self.static_data = static_data
        self.output_dir = output_dir

        self.instances = self.ctx.get_model_instances("CFE")

            
    def _write_input_files(self, member_id, tag):

        for variant_cfg in self.instances:
            config_dir = self.instance_config_dir(variant_cfg)
            basefile = variant_cfg.basefile

            basefile_path = os.path.join(self.ctx.sandbox_dir, f"configs/basefiles/{basefile}")

            if not os.path.exists(basefile_path):
                raise FileNotFoundError(f"Missing CFE basefile: {basefile_path}")

            with open(basefile_path, "r") as f:
                self.cfe_template = yaml.safe_load(f) or {}

            stop_if_spatial_parameters(self.cfe_template, basefile_path)

            self.write_cfe_input_files(config_dir, basefile_path, member_id=member_id, tag=tag)

        

    def write_cfe_input_files(self, config_dir, basefile_path, member_id=1, tag="cfg"):

        if self.ctx.ensemble_enabled and "CFE" in self.ctx.ensemble_models:
            pass
        elif (member_id == 1):
            tag = "cfg"
        else:
            return
        
        cfe_dir = os.path.join(self.output_dir, config_dir)
        self.create_directory(cfe_dir, member_id)

        
        for catID in self.static_data.catids:

            cat_name = f"cat-{catID}"
            fname_cfe = f"cfe_{tag}_{cat_name}.txt"
            cfe_file = os.path.join(cfe_dir, fname_cfe)

            dynamic_values = self._build_dynamic_values(cat_name, member_id)
                
            cfe_params = []

            for key in self.cfe_template:
                value = self.cfe_template[key]

                if key in ["spatial"]:          # Skip, meta keys (not model params)
                    continue

                if key in ["sft_coupled", "ice_content_threshold"] and "SFT" not in self.ctx.formulation:
                    continue

                if key in ["N_nash_surface", "K_nash_surface", "nash_storage_surface"
                           ] and self.cfe_template["surface_runoff_scheme"] == "GIUH":
                    continue

                if key in ["giuh_ordinates"] and self.cfe_template["surface_runoff_scheme"] == "NASH_CASCADE":
                    continue
                
                if value is None:
                    if key not in dynamic_values:
                        raise ValueError(
                            f"CFE basefile has key '{key}' set to null "
                            f"but no dynamic value was computed."
                        )
                    value = dynamic_values[key]

                if isinstance(value, list):
                    value = ",".join(str(v) for v in value)

                cfe_params.append(f"{key}={value}")

            with open(cfe_file, "w") as f:
                f.write("\n".join(cfe_params) + "\n")
                

    def _build_dynamic_values(self, cat_name, member_id):

        gdf = self.static_data.gdf
        
        dynamic = {
            "soil_params.b": 1.1 if gdf["soil_b"][cat_name] == 1.0 else gdf["soil_b"][cat_name],

            "soil_params.satdk": gdf["soil_ksat"][cat_name],

            "soil_params.satpsi": gdf["soil_psisat"][cat_name],

            "soil_params.slop": gdf["soil_slope"][cat_name],

            "soil_params.smcmax": gdf["soil_porosity"][cat_name],

            "soil_params.wltsmc": gdf["soil_wilting_point"][cat_name],

            "refkdt": gdf["soil_refkdt"][cat_name],

            "max_gw_storage": gdf["gw_max_storage"][cat_name],

            "Cgw": gdf["gw_coeff"][cat_name],

            "expon": gdf["gw_expon"][cat_name],

        }

        surface_runoff_scheme = self.cfe_template["surface_runoff_scheme"]

        dynamic["surface_runoff_scheme"] = surface_runoff_scheme

        if surface_runoff_scheme in ["GIUH", 1]:
            
            giuh_cat = json.loads(gdf["giuh"][cat_name])
            giuh_cat = pd.DataFrame(giuh_cat, columns=["v", "frequency"])

            dynamic["giuh_ordinates"] = list(np.array(giuh_cat["frequency"]))

        elif surface_runoff_scheme in ["NASH_CASCADE", 2]:

            N = int(gdf["N_nash_surface"][cat_name])

            dynamic.update({
                "N_nash_surface": N,
                "K_nash_surface": gdf["K_nash_surface"][cat_name],
                "nash_storage_surface": [0.0] * N
            })

        # Surface partitioning logic
        if self.cfe_template["surface_water_partitioning_scheme"].lower() == "xinanjiang":
            soil_id = gdf["soil_type"][cat_name]

            dynamic.update({
                "surface_water_partitioning_scheme": "Xinanjiang",
                "a_Xinanjiang_inflection_point_parameter":
                self.static_data.soil_class_NWM["AXAJ"][soil_id],
                "b_Xinanjiang_shape_parameter":
                self.static_data.soil_class_NWM["BXAJ"][soil_id],
                "x_Xinanjiang_shape_parameter":
                self.static_data.soil_class_NWM["XXAJ"][soil_id],
                "urban_decimal_fraction":
                gdf["impervious"][cat_name],
            })
        #else:
        #    dynamic["surface_water_partitioning_scheme"] = "Schaake"


        # Spatial parameters override uniform values
        spatial_params = self.cfe_template.get("spatial", [])

        for param in spatial_params:
            dynamic[param], roughness_factor = self._apply_spatial_parameter(param, cat_name, member_id)
            dynamic["K_nash_surface"] = dynamic["K_nash_surface"] * roughness_factor

        # SFT logic
        if "SFT" in self.ctx.formulation:
            dynamic.update({
                "sft_coupled": True
            })

        return dynamic

    def _apply_spatial_parameter(self, param, cat_name, member_id):

        gdf = self.static_data.gdf
        
        if param == "refkdt":

            if "vegetation_fractions" not in gdf.columns:
                raise ValueError("vegetation_fractions missing for spatial refkdt")

            veg_type_nlcd = json.loads(gdf.loc[cat_name]['vegetation_fractions'])
            veg_type_nlcd = pd.DataFrame(veg_type_nlcd, columns=['v', 'frequency'])
            #veg_type = veg_type_nlcd['v'][member_id - 1]
            if len(veg_type_nlcd["frequency"]) == 1:
                veg_type      = veg_type_nlcd['v'][0]
            else:
                veg_type      = veg_type_nlcd['v'][member_id - 1]

            refkdt_file = os.path.join(self.ctx.sandbox_dir , "configs/calib", "cfe_refkdt.yaml")

            with open(refkdt_file, 'r') as file:
                refkdt_data = yaml.safe_load(file)

            classes = refkdt_data['refkdt']['classes']

            class_veg = next(
                (item for item in classes if item['usgs_id'] == veg_type),
                None
            )

            if class_veg is None:
                raise ValueError(f"No refkdt class found for vegetation {veg_type}")

            return class_veg["init"], class_veg["runoff_resistance_factor"]

        # -------------------------------------------------
        # Future spatial parameters go here
        # -------------------------------------------------

        else:
            raise ValueError(f"Spatial logic not implemented for parameter '{param}'")
        
