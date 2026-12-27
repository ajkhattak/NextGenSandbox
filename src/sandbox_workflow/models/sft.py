import os
import sys
import pandas as pd
import yaml

from sandbox_workflow.models_registry import register_model
from sandbox_workflow.configuration import ConfigurationGenerator


@register_model("SFT")
class SFTConfigurationGenerator(ConfigurationGenerator):
    def __init__(self, ctx, static_data, output_dir):
        super().__init__(static_data)
        self.ctx = ctx
        self.static_data = static_data
        self.output_dir = output_dir

    def _write_input_files(self, member_id, tag):
        self.write_sft_input_files(member_id=member_id, tag=tag)

    def ice_fraction_scheme(self):
        """Return SFT's ice fraction scheme: the coupled CFE's surface water
        partitioning scheme (Schaake or Xinanjiang), or Schaake without CFE."""
        for instance in self.ctx.get_model_instances("CFE"):
            basefile_path = os.path.join(self.ctx.sandbox_dir, f"configs/basefiles/{instance.basefile}")
            with open(basefile_path, "r") as f:
                scheme = (yaml.safe_load(f) or {}).get("surface_water_partitioning_scheme", "Schaake")
            if str(scheme).lower() not in ("schaake", "xinanjiang"):
                sys.exit(f"surface_water_partitioning_scheme in {basefile_path} should be Schaake or Xinanjiang")
            return "Xinanjiang" if str(scheme).lower() == "xinanjiang" else "Schaake"
        return "Schaake"

    def write_sft_input_files(self, member_id=1, tag="cfg"):

        # ensemble logic
        if self.ctx.ensemble_enabled and "SFT" in (self.ctx.ensemble_models or "").upper():
            pass
        elif member_id == 1:
            tag = "cfg"
        else:
            return

        sft_dir = os.path.join(self.static_data.config_dir, "sft")
        self.create_directory(sft_dir)

        ice_fraction_scheme = self.ice_fraction_scheme()

        ncells = 4  # 19
        soil_z = "0.1,0.15,0.18,0.23,0.29,0.36,0.44,0.55,0.69,0.86,1.07,1.34,1.66,2.07,2.58,3.22,4.01,5.0,6.0"
        soil_z = "0.1,0.5,1.0,2.0"
        delimiter = ","
        nsteps_yr = 365 * 24

        for catID in self.static_data.catids:
            cat_name = "cat-" + str(catID)

            MAAT = [str(285.0)] * ncells
            MAAT = delimiter.join(MAAT)

            soil_id = self.static_data.gdf["soil_type"][cat_name]

            sft_params = [
                "verbosity=none",
                "soil_moisture_bmi=1",
                "end_time=1.0[d]",
                "dt=1.0[h]",
                f'soil_params.smcmax={self.static_data.gdf["soil_porosity"][cat_name]}[m/m]',
                f'soil_params.b={self.static_data.gdf["soil_b"][cat_name]}[]',
                f'soil_params.satpsi={self.static_data.gdf["soil_psisat"][cat_name]}[m]',
                f'soil_params.quartz={self.static_data.soil_class_NWM["QTZ"][soil_id]}[]',
                f'ice_fraction_scheme={ice_fraction_scheme}',
                f'soil_z={soil_z}[m]',
                f'soil_temperature={MAAT}[K]'
            ]

            fname_sft = f"sft_{tag}_{cat_name}.txt"
            sft_file = os.path.join(sft_dir, fname_sft)

            with open(sft_file, "w") as f:
                f.writelines("\n".join(sft_params))
