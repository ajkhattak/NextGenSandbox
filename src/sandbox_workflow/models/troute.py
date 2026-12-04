import os
import sys
import math
import yaml
import geopandas as gpd
import pandas as pd

from sandbox_workflow.models_registry import register_model
from sandbox_workflow.configuration import ConfigurationGenerator

@register_model("T-ROUTE")
class TRouteConfigurationGenerator(ConfigurationGenerator):
    def __init__(self, ctx, static_data, output_dir):
        super().__init__(static_data)
        self.ctx = ctx
        self.static_data = static_data
        self.output_dir = output_dir

    def _write_input_files(self, member_id, tag):
        self.write_troute_input_files()


    def write_troute_input_files(self):

        troute_basefile = os.path.join(self.ctx.sandbox_dir, "configs/basefiles/config_troute.yaml")
        troute_dir = str(self.static_data.config_dir)
        gpkg_name = os.path.basename(self.static_data.gpkg_file).split(".")[0]

        if not os.path.exists(troute_basefile):
            sys.exit(f"Sample routing yaml file does not exist, provided is {troute_basefile}")

        with open(troute_basefile, 'r') as file:
            d = yaml.safe_load(file)

        d['network_topology_parameters']['supernetwork_parameters']['geo_file_path'] = self.static_data.gpkg_file
        d['network_topology_parameters']['waterbody_parameters']['level_pool']['level_pool_waterbody_parameter_file_path'] = self.static_data.gpkg_file
        d['network_topology_parameters']['supernetwork_parameters']['title_string'] = gpkg_name

        dt = 300
        params = self.static_data.get_flowpath_attributes(gage_id=self.static_data.gpkg_file, full_schema=True)

        columns = {
            'key': params['key'],
            'downstream': params['downstream'],
            'mainstem': params['mainstem'],
            'dx': params['dx'],
            'n': params['n'],
            'ncc': params['ncc'],
            's0': params['s0'],
            'bw': params['bw'],
            'waterbody': params['waterbody'],
            'gages': params['gages'],
            'tw': params['tw'],
            'twcc': params['twcc'],
            'musk': params['musk'],
            'musx': params['musx'],
            'cs': params['cs'],
            'alt': params['alt']
        }

        d['network_topology_parameters']['supernetwork_parameters']['columns'] = columns

        start_time = pd.Timestamp(self.ctx.simulation_time['start_time'])
        end_time = pd.Timestamp(self.ctx.simulation_time['end_time'])
        diff_time = (end_time - start_time).total_seconds()

        d['compute_parameters']['restart_parameters']['start_datetime'] = start_time.strftime("%Y-%m-%d_%H:%M:%S")

        calibration_tasks = {'calibration', 'validation', 'restart'}
        forcing_parameters = d['compute_parameters']['forcing_parameters']
        forcing_parameters['max_loop_size'] = self._resolve_max_loop_size(
            forcing_parameters.get('max_loop_size', -1),
            diff_time,
        )
        if self.ctx.task_type in calibration_tasks:
            forcing_parameters['qlat_input_folder'] = "./"
        else:
            forcing_parameters['qlat_input_folder'] = os.path.join(
                self.output_dir,
                "outputs/div",
            )

        if getattr(self.ctx, "per_formulation_nexus_files", False):
            forcing_parameters['qlat_input_file'] = (
                "formulation_default_nexuses.nc"
            )
            # t-route reads this key unconditionally but ignores its value when
            # qlat_input_file is provided.
            forcing_parameters['qlat_file_pattern_filter'] = None
        else:
            forcing_parameters.pop('qlat_input_file', None)
            forcing_parameters['qlat_file_pattern_filter'] = "nex-*"

        forcing_parameters.pop('binary_nexus_file_folder', None)
        forcing_parameters['nts'] = int(diff_time / dt)

        d['compute_parameters']['cpu_pool'] = 1

        output_filename = (
            f"troute_output_{start_time.strftime('%Y%m%d%H%M')}.nc"
        )
        output_path = (
            output_filename
            if self.ctx.task_type in calibration_tasks
            else os.path.join(
                self.output_dir,
                "outputs/troute",
                output_filename,
            )
        )

        subset_output_file = os.path.join(troute_dir, "subset_output.yaml")
        network = gpd.read_file(
            self.static_data.gpkg_file,
            layer="network",
        )
        terminal_nexus_id = self._terminal_nexus_id(
            network,
            self.static_data.gage_id,
            self.static_data.gpkg_file,
            flowpath_attributes_loader=lambda: gpd.read_file(
                self.static_data.gpkg_file,
                layer="flowpath-attributes",
            ),
        )
        output_subset = {
            "nexuses": [
                self._numeric_feature_id(
                    terminal_nexus_id,
                    feature_type="nexus",
                    gpkg_file=self.static_data.gpkg_file,
                )
            ],
            "feature_ids": self._terminal_flowpath_ids(
                network,
                terminal_nexus_id,
                key_column=columns["key"],
                downstream_column=columns["downstream"],
                gpkg_file=self.static_data.gpkg_file,
            )
        }
        with open(subset_output_file, 'w') as file:
            yaml.dump(
                output_subset,
                file,
                default_flow_style=False,
                sort_keys=False,
            )

        netcdf_output = (
            d.get("output_parameters", {}).get("netcdf_output", {}) or {}
        )
        netcdf_output.update(
            {
                "output_path": output_path,
                "output_interval": 3600,
                "subset_file": subset_output_file,
            }
        )
        netcdf_output.setdefault(
            "variables",
            {
                "stream": ["streamflow", "velocity", "depth"],
                "reservoir": ["inflow", "outflow", "water_sfc_elev"],
            },
        )
        d['output_parameters'] = {"netcdf_output": netcdf_output}

        with open(os.path.join(troute_dir, "troute_config.yaml"), 'w') as file:
            yaml.dump(d, file, default_flow_style=False, sort_keys=False)

    @staticmethod
    def _resolve_max_loop_size(configured_value, simulation_seconds):
        if (
            isinstance(configured_value, bool)
            or not isinstance(configured_value, int)
            or configured_value == 0
            or configured_value < -1
        ):
            raise ValueError(
                "t-route max_loop_size must be -1 or a positive integer "
                "number of hours"
            )

        if configured_value == -1:
            return max(1, math.ceil(simulation_seconds / 3600))

        return configured_value

    @staticmethod
    def _terminal_flowpath_ids(
        network,
        terminal_nexus_id,
        *,
        key_column,
        downstream_column,
        gpkg_file,
    ):
        required = {key_column, downstream_column}
        missing = required.difference(network.columns)
        if missing:
            raise ValueError(
                f"Cannot mask routing output for terminal nexus "
                f"'{terminal_nexus_id}' in {gpkg_file}: network is missing "
                f"column(s) {', '.join(sorted(missing))}."
            )

        downstream = network[downstream_column].astype("string").str.strip()
        matches = (
            network.loc[downstream == str(terminal_nexus_id), key_column]
            .dropna()
            .astype(str)
            .drop_duplicates()
        )
        if matches.empty:
            raise ValueError(
                f"No contributing flowpaths found for terminal nexus "
                f"'{terminal_nexus_id}' in {gpkg_file}."
            )

        flowpath_ids = []
        for value in matches:
            flowpath_ids.append(
                TRouteConfigurationGenerator._numeric_feature_id(
                    value,
                    feature_type=(
                        f"flowpath for terminal nexus '{terminal_nexus_id}'"
                    ),
                    gpkg_file=gpkg_file,
                )
            )
        return flowpath_ids

    @staticmethod
    def _numeric_feature_id(value, *, feature_type, gpkg_file):
        identifier = str(value).rsplit("-", 1)[-1]
        try:
            return int(identifier)
        except ValueError as error:
            raise ValueError(
                f"Invalid {feature_type} ID '{value}' in {gpkg_file}."
            ) from error

    @staticmethod
    def _terminal_nexus_id(
        network,
        gage_id,
        gpkg_file,
        flowpath_attributes=None,
        flowpath_attributes_loader=None,
    ):
        required = {"hl_uri", "toid"}
        missing = required.difference(network.columns)
        if missing:
            raise ValueError(
                f"Cannot determine the terminal nexus for gage '{gage_id}' in "
                f"{gpkg_file}: network is missing column(s) "
                f"{', '.join(sorted(missing))}."
            )

        gage_id = str(gage_id).strip()
        hydro_locations = (
            network["hl_uri"]
            .astype("string")
            .str.strip()
            .str.rsplit("/", n=1)
            .str[-1]
        )
        matches = (
            network.loc[hydro_locations == f"gages-{gage_id}", "toid"]
            .dropna()
            .astype(str)
            .drop_duplicates()
        )

        if len(matches) == 1:
            return matches.iloc[0]
        if len(matches) > 1:
            raise ValueError(
                f"Multiple terminal nexuses found for gage '{gage_id}' "
                f"in the network layer of {gpkg_file}: "
                f"{', '.join(matches)}."
            )

        if (
            flowpath_attributes is None
            and flowpath_attributes_loader is not None
        ):
            flowpath_attributes = flowpath_attributes_loader()

        if flowpath_attributes is None:
            raise ValueError(
                f"No terminal nexus found for gage '{gage_id}' in the "
                f"network layer of {gpkg_file}."
            )

        fallback_required = {"gage", "gage_nex_id"}
        fallback_missing = fallback_required.difference(
            flowpath_attributes.columns
        )
        if fallback_missing:
            raise ValueError(
                f"Cannot determine the terminal nexus for gage '{gage_id}' in "
                f"{gpkg_file}: flowpath-attributes is missing column(s) "
                f"{', '.join(sorted(fallback_missing))}."
            )

        gages = flowpath_attributes["gage"].astype("string").str.strip()
        fallback_matches = (
            flowpath_attributes.loc[gages == gage_id, "gage_nex_id"]
            .dropna()
            .astype(str)
            .drop_duplicates()
        )

        if fallback_matches.empty:
            available = sorted(set(gages.dropna()))
            preview = ", ".join(available[:10]) or "none"
            raise ValueError(
                f"No terminal nexus found for gage '{gage_id}' in "
                f"{gpkg_file}. The network has no matching hydrolocation; "
                f"available fallback gage values in flowpath-attributes "
                f"include: {preview}."
            )
        if len(fallback_matches) > 1:
            raise ValueError(
                f"Multiple terminal nexuses found for gage '{gage_id}' in "
                f"flowpath-attributes of {gpkg_file}: "
                f"{', '.join(fallback_matches)}."
            )
        return fallback_matches.iloc[0]
