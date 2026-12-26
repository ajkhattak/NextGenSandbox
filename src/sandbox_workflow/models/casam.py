import os
import json
import shutil
import numpy as np
import pandas as pd
import yaml

from sandbox_workflow.models_registry import register_model
from sandbox_workflow.configuration import ConfigurationGenerator


@register_model("CASAM")
class CASAMConfigurationGenerator(ConfigurationGenerator):
    def __init__(self, ctx, static_data, output_dir):
        super().__init__(static_data)
        self.ctx = ctx
        self.static_data = static_data
        self.output_dir = output_dir

        self.instances = self.ctx.get_model_instances("CASAM")

        
    def _write_input_files(self, member_id, tag):

        for variant_cfg in self.instances:
            config_dir = self.instance_config_dir(variant_cfg)
            basefile = variant_cfg.basefile

            basefile_path = os.path.join(self.ctx.sandbox_dir, f"configs/basefiles/{basefile}")

            if not os.path.exists(basefile_path):
                raise FileNotFoundError(f"Missing CASAM basefile: {basefile_path}")

            with open(basefile_path, "r") as f:
                self.casam_template = yaml.safe_load(f) or {}

            self.write_casam_input_files(config_dir, basefile_path, member_id=member_id, tag=tag)
            
        

    def write_casam_input_files(self, config_dir, basefile_path, member_id=1, tag="cfg"):

        # ensemble logic
        if self.ctx.ensemble_enabled and "CASAM" in (self.ctx.ensemble_models or "").upper():
            pass
        elif member_id == 1:
            tag = "cfg"
        else:
            return

        casam_dir = os.path.join(self.output_dir, config_dir)
        self.create_directory(casam_dir)

        
        casam_params_file = os.path.join(
            self.ctx.ngen_dir,
            "extern/CASAM/CASAM/data/vG_params_stat_nom_ordered.dat"
        )

        # Copy the shared parameter file into the model configuration directory.
        casam_params_file = shutil.copy2(casam_params_file, casam_dir)

        # LGAR applies log_mode to the soil table as well as BMI parameters.
        # The bundled table stores physical alpha and Ksat values.
        if self.casam_template.get("log_mode", False):
            with open(casam_params_file, "r") as f:
                lines = f.readlines()
            for i in range(1, len(lines)):
                soil, theta_r, theta_e, alpha, n, ksat = lines[i].rsplit(maxsplit=5)
                lines[i] = (
                    f"{soil}\t{theta_r}\t{theta_e}\t"
                    f"{np.log10(float(alpha)):.16g}\t{n}\t"
                    f"{np.log10(float(ksat)):.16g}\n"
                )
            with open(casam_params_file, "w") as f:
                f.writelines(lines)

        
        for catID in self.static_data.catids:

            cat_name = "cat-" + str(catID)
            fname_casam = f"casam_{tag}_{cat_name}.txt"
            casam_file = os.path.join(casam_dir, fname_casam)

            dynamic_values = self._build_dynamic_values(cat_name, member_id, casam_params_file)

            casam_params = []
            
            for key in self.casam_template:
                value = self.casam_template[key]
                
                if value is None:
                    if key not in dynamic_values:
                        raise ValueError(
                            f"CASAM basefile has key '{key}' set to null "
                            f"but no dynamic value was computed."
                        )
                    value = dynamic_values[key]

                if isinstance(value, list):
                    value = ",".join(str(v) for v in value)

                if isinstance(value, bool):
                    value = str(value).lower()

                casam_params.append(f"{key}={value}")

            with open(casam_file, "w") as f:
                f.write("\n".join(casam_params) + "\n")


    def _build_dynamic_values(self, cat_name, member_id, casam_params_file):

        gdf = self.static_data.gdf
        
        giuh_cat = json.loads(self.static_data.gdf["giuh"][cat_name])
        giuh_cat = pd.DataFrame(giuh_cat, columns=["v", "frequency"])
        
        giuh_ordinates = ",".join(str(x) for x in np.array(giuh_cat["frequency"]))
        
        any_nans = np.any(np.isnan(giuh_cat["frequency"]))
        if any_nans:
            giuh_ordinates = "1.0"

        thickness = self.casam_template["layer_thickness"]
        num_layers = (
            len(thickness) if isinstance(thickness, list)
            else len(str(thickness).split(","))
        )
                    
        dynamic = {
            "soil_params_file" : casam_params_file,
            "layer_soil_type": [gdf["soil_type"][cat_name]] * num_layers,
            "giuh_ordinates": giuh_ordinates,
            "calib_params": self.ctx.task_type in [
                "calibration",
                "validation",
                "restart"
            ]
        }


        # SFT coupling
        if "SFT" in self.ctx.formulation:
            dynamic.update({
                "sft_coupled": True,
                "soil_z": self.casam_template["soil_z"]
            })

        return dynamic
