############################################################################################
# Author  : Ahmad Jan Khattak
# Contact : ajkhattak@gmail.com
# Date    : May 22, 2026
############################################################################################


from dataclasses import dataclass, field
from pathlib import Path

import os
import sys
import yaml
import pandas as pd
import glob

from sandbox_workflow import helper, launcher_files, schema
from sandbox_workflow.calibration_config import load_calibration_settings
from sandbox_workflow.forcing_files import (
    netcdf_forcing_time_bounds,
    resolve_netcdf_forcing_pattern,
    select_prepared_forcing_file,
    select_netcdf_forcing_file,
)
from sandbox_workflow.formulations_registry import (
    get_supported_formulations,
    is_registered_formulation,
    with_default_routing,
)
from sandbox_workflow.gages import (
    load_general_gages,
    load_gpkg_resources,
    resolve_step_gages,
)
from sandbox_workflow.model_instances import build_model_instances
from sandbox_workflow.observations import ObservationLoader
from sandbox_workflow.resource_paths import (
    HYDROFABRIC_DIR,
    forcing_dir_for_resource,
    has_gage_placeholder,
    has_gpkg_file,
    render_gage_path,
    resource_hydrofabric_dir,
    resource_id,
)
from sandbox_workflow.time_windows import (
    normalize_forcing_time_config,
    normalize_simulation_time_config,
    normalize_simulation_tasks,
)


# Machine-learning models: they have no calibration parameters, so formulations
# that include them always run as control runs.
ML_MODELS = ("LSTM", "DHBV")


def ml_models_in(formulation: str) -> list:
    """Return the ML models in a formulation such as "LSTM,T-ROUTE"."""
    models = formulation.upper().replace(" ", "").split(",")
    return [model for model in ML_MODELS if model in models]


@dataclass
class SandboxContext:

    sandbox_dir: Path
    sandbox_config_path: str

    mode: str = "conf"

    # Optional runtime inputs
    dryrun: bool = False

    # Internal state
    sandbox_config: dict = field(default_factory=dict)
    model_registry: dict = field(default_factory=dict)

    def __post_init__(self):
        self.colors = helper.colors()
        self.sandbox_dir = Path(self.sandbox_dir)

    def initialize(self):
        self.load_config()
        self.validate_formulation()
        self.check_divide_attributes()
        self.load_gpkg_dirs()
        self.validate_observations()
        self.build_instances()
        self.prepare_model_instances()
        self.prepare_forcing_files()
        self.validate_forcing_time_coverage()
        self.resolve_output_dirs()

    def resolve_output_dirs(self):
        self.output_dirs = [
            self.output_dir / self.output_dir_name(gage_id)
            for gage_id in self.gage_ids
        ]

    def output_dir_name(self, gage_id):
        name = Path(gage_id).name
        if self.simulation_label:
            return f"{name}_{self.simulation_label}"
        return name

    def load_divide_attributes_config(self):
        """The parquet file that --conf reads divide attributes from, if one is set."""
        path = self.sandbox_config["general"].get("divide_attributes")
        self.divide_attributes = Path(path) if path else None
        mapping = self.sandbox_config["general"].get("divide_attributes_mapping")
        self.divide_attributes_mapping = Path(mapping) if mapping else None
        # --run uses the generated configuration files, so it does not need it.
        if self.divide_attributes is None or self.mode == "run":
            return
        if self.divide_attributes.suffix.lower() != ".parquet":
            raise ValueError(f"general.divide_attributes must be a .parquet file: {path}")
        if not self.divide_attributes.is_file():
            raise FileNotFoundError(f"general.divide_attributes does not exist: {path}")

    def check_divide_attributes(self):
        """Check the mapping, and the columns of the parquet file, before --conf reads any basin."""
        if self.mode == "run":
            return
        models, ensemble = self.formulation_models, self.ensemble_enabled
        mapping = schema.load_mapping(self.sandbox_dir, self.divide_attributes_mapping, models, ensemble)
        names = schema.attributes_for(models, ensemble)
        if names and self.divide_attributes is not None:
            from sandbox_workflow.data_loader import parquet_columns

            columns = parquet_columns(self.divide_attributes)
            schema.check_id_column(columns, mapping.divide_id, self.divide_attributes)
            schema.check_columns(columns, names, mapping, models, self.divide_attributes, from_parquet=True)

    def load_config(self):

        with open(self.sandbox_config_path, "r") as file:
            self.sandbox_config = yaml.safe_load(file)
        # Relative paths are taken from the file's folder; a Sandbox Launcher file
        # with one formulation runs as the launcher reads it.
        self.sandbox_config = launcher_files.as_sandbox_config(
            self.sandbox_config,
            Path(self.sandbox_config_path).resolve().parent,
        )

        self.input_dir = self.sandbox_config["general"].get("input_dir")

        self.project_output_dir = Path(
            self.sandbox_config["general"].get("output_dir")
        )
        self.output_dir = self.project_output_dir

        self.resource_layout = self.sandbox_config["general"].get(
            "resource_layout",
            "gage",
        )
        if self.resource_layout not in {"gage", "resource"}:
            raise ValueError("general.resource_layout must be one of: gage, resource")

        self.load_divide_attributes_config()
        self.project_gages = load_general_gages(self.sandbox_config)

        self.load_formulation_config()

        self.load_forcing_config()

        self.load_simulation_config()
        self.apply_output_layout()

        self.load_observations_config()

        self.load_calibration_config()


    def load_formulation_config(self):
        if "formulation" in self.sandbox_config:
            raise ValueError(
                "formulation is no longer supported; use a named formulations "
                "block instead"
            )

        formulations = self.sandbox_config.get("formulations")
        if not isinstance(formulations, dict) or not formulations:
            raise ValueError("formulations must be a non-empty mapping")
        if len(formulations) != 1:
            raise ValueError(
                "sandbox supports exactly one named formulation. Use "
                "sandbox-launcher for multi-formulation campaigns."
            )

        self.formulation_name, dformul = next(iter(formulations.items()))
        if not isinstance(dformul, dict):
            raise TypeError(
                f"formulations.{self.formulation_name} must be a mapping"
            )
        models = dformul.get("models")
        if not isinstance(models, str) or not models.strip():
            raise ValueError(
                f"formulations.{self.formulation_name}.models must be provided"
            )

        self.ngen_dir = Path(os.environ.get("NGEN_DIR"))

        self.formulation = (
            models
            .upper()
            .replace(" ", "")
        )

        self.load_ensemble_config(dformul)

        self.model_instances = dformul.get("model_instances", {})

        self.verbosity = dformul.get("verbosity", 0)

    def apply_output_layout(self):
        formulation_dir = helper.formulation_dir_name(self.formulation_name)
        if not formulation_dir:
            raise ValueError(
                f"formulations.{self.formulation_name} does not produce a "
                "usable output directory name"
            )
        self.output_dir = self.project_output_dir / formulation_dir
        if self.simulation_scenario:
            self.output_dir /= self.simulation_scenario

    def load_forcing_config(self):
        # Forcing block
        dforcing = self.sandbox_config["forcings"]

        self.forcing_time = normalize_forcing_time_config(dforcing["time"])

        self.forcing_format = dforcing.get("format", ".nc")

        forcing_start_yr = pd.Timestamp(self.forcing_time["start_time"]).year

        forcing_end_yr = pd.Timestamp(self.forcing_time["end_time"]).year + 1
        self.forcing_year_dir = f"{forcing_start_yr}_to_{forcing_end_yr}"

        forcing_dir = str(
            forcing_dir_for_resource(
                self.input_dir,
                "<gage_id>",
                forcing_start_yr,
                forcing_end_yr,
                self.resource_layout,
            )
        )

        self.forcing_dir_is_configured = "forcing_dir" in dforcing
        self.forcing_dir = dforcing.get("forcing_dir", forcing_dir)

        self.domain = self.sandbox_config["general"].get("domain", "conus")

        self.use_corrected_forcing = dforcing.get("use_corrected", True)

        self.is_netcdf_forcing = (self.forcing_format != ".csv")

        self.rechunk_forcing = dforcing.get("rechunk", True)

    def load_observations_config(self):
        observations = self.sandbox_config.get("observations", {}) or {}

        if not isinstance(observations, dict):
            raise TypeError("observations must be a mapping of observation names")
        if "objective" in observations:
            raise ValueError(
                "observations.objective is no longer supported. Move it to "
                "calibration.objective.function."
            )

        self.observations = observations

    def load_calibration_config(self):
        calibration_tasks = {"calibration", "restart", "validation"}
        if not set(self.simulation_tasks).intersection(calibration_tasks):
            self.calibration_algorithm = None
            self.calibration_iterations = 0
            self.calibration_random_seed = None
            self.calibration_objective = None
            self.calibration_objective_metrics = {}
            self.optimizer_settings = {}
            self.optimizer_settings_file = None
            return

        if "calibration" not in self.sandbox_config:
            raise ValueError(
                "A top-level calibration block is required for "
                f"simulation.tasks: {list(self.simulation_tasks)}"
            )

        settings = load_calibration_settings(
            self.sandbox_config,
            self.sandbox_config_path,
            self.sandbox_dir,
        )
        self.calibration_algorithm = settings.algorithm
        self.calibration_iterations = settings.iterations
        self.calibration_random_seed = settings.random_seed
        self.calibration_objective = settings.objective
        self.calibration_objective_metrics = settings.objective_metrics
        if (
            getattr(self, "calib_eval_selection", None)
            and not self.calibration_objective.startswith(
                "sandbox_plugins.objectives."
            )
        ):
            raise ValueError(
                "Selected-year calibration evaluation requires a bundled "
                "Sandbox objective (kge, nse, nnse, or a weighted metric "
                "mapping); custom objective import paths are not supported"
            )
        self.optimizer_settings = settings.optimizer_settings
        self.optimizer_settings_file = settings.optimizer_settings_file

    @staticmethod
    def validate_time_window(name, window):
        if not isinstance(window, dict):
            raise ValueError(f"{name} missing or invalid.")

        missing = [
            key for key in ("start_time", "end_time")
            if key not in window
        ]
        if missing:
            raise ValueError(
                f"{name} missing required field(s): {', '.join(missing)}"
            )

        try:
            start_time = pd.Timestamp(window["start_time"])
            end_time = pd.Timestamp(window["end_time"])
        except Exception as exc:
            raise ValueError(
                f"{name} has invalid start_time/end_time values."
            ) from exc

        if pd.isna(start_time) or pd.isna(end_time):
            raise ValueError(f"{name} has invalid start_time/end_time values.")

        if start_time > end_time:
            raise ValueError(
                f"{name}.start_time must be less than or equal to "
                f"{name}.end_time ({window['start_time']} > "
                f"{window['end_time']})."
            )

        return start_time, end_time

    @classmethod
    def validate_time_subset(
        cls,
        parent_name,
        parent_window,
        child_name,
        child_window,
    ):
        parent_start, parent_end = cls.validate_time_window(
            parent_name,
            parent_window,
        )
        child_start, child_end = cls.validate_time_window(
            child_name,
            child_window,
        )

        if child_start < parent_start or child_end > parent_end:
            raise ValueError(
                f"{child_name} must be within {parent_name}. "
                f"{child_name}: {child_start} to {child_end}; "
                f"{parent_name}: {parent_start} to {parent_end}."
            )

    def validate_observations(self):
        missing_outputs = {
            config["simulated"]
            for config in self.observations.values()
            if isinstance(config, dict)
            and config.get("simulated")
            and config["simulated"] not in self.divide_output_variables
        }
        if missing_outputs:
            raise ValueError(
                "Observation simulated variables must also be listed in "
                "simulation.outputs.divide_variables: "
                f"{', '.join(sorted(missing_outputs))}"
            )

        loader = ObservationLoader(
            observations=self.observations,
            config_dir=Path(self.sandbox_config_path).resolve().parent,
        )
        self.observation_files = loader.validate(self.gage_ids)
        self.observation_units = loader.units


    def load_simulation_config(self):
        # Simulation block
        dsim = self.sandbox_config["simulation"]

        if "ensemble" in dsim:
            raise ValueError(
                "simulation.ensemble is not supported. Move the block to "
                "formulations.<name>.ensemble."
            )
        if "per_formulation_nexus_files" in dsim:
            raise ValueError(
                "simulation.per_formulation_nexus_files is not supported; "
                "use simulation.outputs.per_formulation_nexus_files"
            )

        self.simulation_tasks = normalize_simulation_tasks(dsim)
        self.task_type = self.simulation_tasks[0]

        ml_models = ml_models_in(self.formulation)
        if ml_models and self.simulation_tasks != ("control",):
            print(
                f"INFO: {' and '.join(ml_models)} formulation -- ML models are not "
                "calibrated; setting simulation.tasks to control"
            )
            self.simulation_tasks = ("control",)
            self.task_type = "control"

        self.gage_ids = resolve_step_gages(
            project_gages=self.project_gages,
            step_value=dsim.get("gages"),
            field_name="simulation.gages",
        )

        simulation_label = dsim.get("label")
        if simulation_label is not None and not isinstance(simulation_label, str):
            raise TypeError("simulation.label must be a string")
        self.simulation_label = (
            simulation_label.strip()
            if simulation_label and simulation_label.strip()
            else None
        )

        simulation_scenario = dsim.get("scenario")
        if simulation_scenario is not None and not isinstance(
            simulation_scenario, str
        ):
            raise TypeError("simulation.scenario must be a string")
        self.simulation_scenario = None
        if simulation_scenario and simulation_scenario.strip():
            self.simulation_scenario = helper.formulation_dir_name(
                simulation_scenario
            )
            if not self.simulation_scenario:
                raise ValueError(
                    "simulation.scenario does not produce a usable output "
                    "directory name"
                )

        outputs = dsim.get("outputs", {}) or {}
        if not isinstance(outputs, dict):
            raise TypeError("simulation.outputs must be a mapping")

        per_formulation_nexus_files = outputs.get(
            "per_formulation_nexus_files",
            False,
        )
        if type(per_formulation_nexus_files) is not bool:
            raise TypeError(
                "simulation.outputs.per_formulation_nexus_files must be true or false"
            )
        self.per_formulation_nexus_files = per_formulation_nexus_files

        self.local_routing_output = outputs.get("local_routing_output", False)
        if type(self.local_routing_output) is not bool:
            raise TypeError("simulation.outputs.local_routing_output must be true or false")

        calibration_outputs = outputs.get("calibration", {}) or {}
        if not isinstance(calibration_outputs, dict):
            raise TypeError("simulation.outputs.calibration must be a mapping")

        self.calibration_output_retention = str(
            calibration_outputs.get("retention", "best")
        ).lower()
        if self.calibration_output_retention not in {"best", "all"}:
            raise ValueError(
                "simulation.outputs.calibration.retention must be one of: "
                "best, all"
            )

        self.streamflow_metric_settings = outputs.get("metrics", {}) or {}
        if not isinstance(self.streamflow_metric_settings, dict):
            raise TypeError("simulation.outputs.metrics must be a mapping")

        self.divide_output_variables = outputs.get("divide_variables", {}) or {}
        if not isinstance(self.divide_output_variables, dict) or not all(
            isinstance(variable, str)
            and variable.strip()
            and isinstance(settings, dict)
            and isinstance(settings.get("units"), str)
            and settings["units"].strip()
            for variable, settings in self.divide_output_variables.items()
        ):
            raise ValueError(
                "simulation.outputs.divide_variables must be a mapping of "
                "output variable names to settings containing non-empty units"
            )

        if "sandbox_launcher" in self.sandbox_config:
            raise ValueError(
                "sandbox_launcher is no longer supported. Use "
                "simulation.outputs.metadata instead."
            )

        metadata_outputs = outputs.get("metadata", {}) or {}
        if not isinstance(metadata_outputs, dict):
            raise TypeError("simulation.outputs.metadata must be a mapping")

        self.metadata_enabled = bool(metadata_outputs.get("enabled", False))
        self.metadata_index_dir = metadata_outputs.get("index_dir")
        self.metadata_file = metadata_outputs.get("file", "simulation_metadata.yml")

        if self.metadata_enabled:
            if not isinstance(self.metadata_file, str) or not self.metadata_file.strip():
                raise ValueError(
                    "simulation.outputs.metadata.file must be a non-empty string"
                )
            if self.metadata_index_dir is not None and (
                not isinstance(self.metadata_index_dir, str)
                or not self.metadata_index_dir.strip()
            ):
                raise ValueError(
                    "simulation.outputs.metadata.index_dir must be a non-empty string "
                    "when provided"
                )

        if "time" in dsim:
            config_dir = None
            if getattr(self, "sandbox_config_path", None):
                config_dir = Path(self.sandbox_config_path).resolve().parent
            normalize_simulation_time_config(
                dsim,
                self.simulation_tasks,
                config_dir=config_dir,
            )

        if self.task_type in ["calibration", "restart"]:

            if "calib_eval_time" not in dsim or not isinstance(dsim["calib_eval_time"], dict):
                raise ValueError("calib_eval_time missing or invalid.")

            self.validate_time_subset(
                "calibration_time",
                dsim.get("calibration_time"),
                "calib_eval_time",
                dsim["calib_eval_time"],
            )

            self.simulation_time = dsim["calibration_time"]
            self.calib_eval_time  = dsim["calib_eval_time"]
            self.calib_eval_selection = dsim.get("calib_eval_selection")

            if "validation" in self.simulation_tasks:
                self.load_validation_periods(dsim)

        elif self.task_type == "validation":
            self.load_validation_periods(dsim)
            self.simulation_time = self.validation_time

        elif self.task_type == "control":

            self.validate_time_window(
                "simulation.tasks CONTROL: simulation_time",
                dsim.get("simulation_time"),
            )

            self.simulation_time = dsim["simulation_time"]

        else:
            raise ValueError("Invalid internal simulation task mode")



        self.restart_dir = "./"
        if self.task_type == 'restart':
            self.restart_dir = dsim.get('restart_dir')
            if self.restart_dir is None:
                raise ValueError(
                    "simulation.tasks is restart, but restart_dir is missing. "
                    "Provide a valid restart directory."
                )
            if not self.restart_dir:
                raise FileNotFoundError(f"restart_dir does not exist, provided {self.restart_dir}.")

    def load_validation_periods(self, dsim):
        validation_periods = dsim.get("validation_periods")
        if validation_periods is None:
            if "valid_eval_time" not in dsim or not isinstance(dsim["valid_eval_time"], dict):
                raise ValueError("valid_eval_time missing or invalid.")
            self.validate_time_subset(
                "validation_time",
                dsim.get("validation_time"),
                "valid_eval_time",
                dsim["valid_eval_time"],
            )
            validation_periods = [
                {
                    "name": "validation",
                    "simulation_time": dsim.get("validation_time"),
                    "evaluation_time": dsim["valid_eval_time"],
                }
            ]

        if not isinstance(validation_periods, list) or not validation_periods:
            raise ValueError("validation_periods must be a non-empty list")

        for index, period in enumerate(validation_periods):
            if not isinstance(period, dict):
                raise ValueError(f"validation_periods[{index}] must be a mapping")
            if "simulation_time" not in period or "evaluation_time" not in period:
                raise ValueError(
                    f"validation_periods[{index}] must include simulation_time "
                    "and evaluation_time"
                )
            self.validate_time_subset(
                f"validation_periods[{index}].simulation_time",
                period["simulation_time"],
                f"validation_periods[{index}].evaluation_time",
                period["evaluation_time"],
            )

        self.validation_periods = validation_periods
        first_validation = validation_periods[0]
        self.validation_time = first_validation["simulation_time"]
        self.valid_eval_time = first_validation["evaluation_time"]

    @staticmethod
    def parse_formulation_models(formulation):
        return [
            model.strip()
            for model in formulation.split(",")
            if model.strip()
        ]

    def load_ensemble_config(self, formulation_config):
        formulation_path = f"formulations.{self.formulation_name}"
        ensemble = formulation_config.get("ensemble", {}) or {}
        if not isinstance(ensemble, dict):
            raise TypeError(f"{formulation_path}.ensemble must be a mapping")

        unknown_fields = set(ensemble) - {
            "enabled",
            "members",
            "calib_params_groups",
        }
        if unknown_fields:
            raise ValueError(
                f"Unknown {formulation_path}.ensemble field(s): "
                f"{', '.join(sorted(unknown_fields))}"
            )

        enabled = ensemble.get("enabled", False)
        if not isinstance(enabled, bool):
            raise TypeError(
                f"{formulation_path}.ensemble.enabled must be true or false"
            )

        formulation_models = [
            model
            for model in self.parse_formulation_models(self.formulation)
            if model != "T-ROUTE"
        ]

        groups = ensemble.get("calib_params_groups", {}) or {}
        if not isinstance(groups, dict):
            raise TypeError(
                f"{formulation_path}.ensemble.calib_params_groups must be a mapping"
            )

        normalized_groups = {}
        for model, scope in groups.items():
            model_name = str(model).strip().upper()
            if model_name not in formulation_models:
                raise ValueError(
                    f"{formulation_path}.ensemble.calib_params_groups contains "
                    f"model '{model}', which is not in {formulation_path}.models"
                )
            scope_name = str(scope).strip().lower()
            if scope_name not in {"local", "global"}:
                raise ValueError(
                    f"{formulation_path}.ensemble.calib_params_groups values must be "
                    f"local or global; provided {model}: {scope}"
                )
            normalized_groups[model_name] = scope_name

        self.ensemble_enabled = enabled
        self.ensemble_calib_params_groups = normalized_groups

        if not enabled:
            self.ensemble_models = ""
            self.ensemble_size = 1
            return

        members = ensemble.get("members")
        if isinstance(members, bool) or not isinstance(members, int) or members < 1:
            raise ValueError(
                f"{formulation_path}.ensemble.members must be a positive integer when "
                "the ensemble is enabled"
            )

        if not formulation_models:
            raise ValueError(
                "An enabled ensemble requires at least one non-routing model"
            )

        self.ensemble_models = ",".join(formulation_models)
        self.ensemble_size = members

    def validate_formulation(self):
        if not is_registered_formulation(self.formulation):
            supported = "\n".join(
                f"  - {formulation}"
                for formulation in get_supported_formulations()
            )

            message = (
                f"\nUnsupported formulation: {self.formulation}\n"
                f"Supported formulations:\n{supported}\n"
                "[INFO]: Formulations that omit T-ROUTE are allowed, however, all other formulation components must be specified exactly as supported."
            )

            if any(
                model in self.parse_formulation_models(self.formulation)
                for model in ["CFE-S", "CFE-X"]
            ):
                message += (
                    "\n[INFO]: Use CFE as the formulation component. "
                    "To use CFE-X, set formulations.<name>.model_instances.CFE "
                    "in the configuration file."
                )

            raise ValueError(message)

        self.formulation = with_default_routing(self.formulation)
        self.formulation_models = self.parse_formulation_models(self.formulation)

    def build_instances(self):

        self.model_registry = build_model_instances(
            formulation=self.formulation,
            model_instances=self.model_instances
        )

    def get_model_instances(self, model_name):
        """
        Return all configured instances for a model.

        Example:
        get_model_instances("CFE")
        """

        return self.model_registry.get(model_name.upper(), [])

    def get_model_instance_names(self, model_name):
        return [
            instance.name
            for instance in self.get_model_instances(model_name)
        ]

    def prepare_model_instances(self):

        if not hasattr(self, "model_registry"):
            return

        for model_name, instances in self.model_registry.items():

            if model_name == "T-ROUTE":
                helper.ensure_troute_available(self.ngen_dir)
                continue

            for instance in instances:

                instance.config_dir = f"configs/{instance.name}" # full path is added in the model plugins

                if model_name in ML_MODELS:
                    continue

                # Resolve shared library path or search directory
                if getattr(instance, "library_file", None):
                    library_root = Path(instance.library_file)
                else:
                    library_root = Path(self.ngen_dir) / "extern" / instance.repo_name / instance.repo_name

                if model_name in ["SLOTH", "TOPMODEL"]:
                     library_root = Path(self.ngen_dir) / "extern" / instance.repo_name

                if not library_root.exists():
                    raise FileNotFoundError(
                        f"library path for {model_name} missing: {library_root}"
                    )


                # Search recursively for shared libraries
                pattern = "lib*.so" if sys.platform.startswith("linux") else "lib*.dylib"
                if library_root.is_file():
                    matches = [library_root]
                else:
                    matches = list(library_root.rglob(pattern))

                if not matches:
                    raise FileNotFoundError(f"shared library for {model_name} missing under {library_root}")


                # Prefer shortest / unversioned library
                matches = sorted(matches, key=lambda x: len(x.name))

                # Handle special cases
                if instance.repo_name in ['noah-owp-modular',"snow17"]:
                    if instance.repo_name == "noah-owp-modular":
                        preferred = [m for m in matches if "surfacebmi" in m.name]
                        if preferred:
                            matches = preferred
                    if instance.repo_name == "snow17":
                        preferred = [m for m in matches if "snow17" in m.name]
                        if preferred:
                            matches = preferred

                instance.library_file = str(matches[0])


    def load_gpkg_dirs(self):
        gages_config = (
            getattr(self, "sandbox_config", {}).get("general", {}).get("gages", {})
        )
        if str(gages_config.get("option", "")).lower() == "gpkg":
            resources = load_gpkg_resources(
                self.sandbox_config,
                selected_gages=self.gage_ids,
            )
            self.gpkg_dirs = list(resources.values())
            self._gpkg_gage_ids = {
                Path(resource): gage_id
                for gage_id, resource in resources.items()
            }
            return

        self._gpkg_gage_ids = {}
        if self.resource_layout == "resource":
            self.gpkg_dirs = sorted(resource_hydrofabric_dir(self.input_dir).glob("*.gpkg"))
        else:
            # Get all subdirectories inside input_dir
            all_dirs = glob.glob(os.path.join(self.input_dir, '*/'), recursive=True)

            # Filter directories that have a hydrofabric/geopackage resource.
            self.gpkg_dirs = [
                Path(g) for g in all_dirs
                if has_gpkg_file(g)
            ]

        gage_ids = self.gage_ids or []  # Default to empty list [] if None

        # If it's a single string, convert to list
        if isinstance(gage_ids, str):
            gage_ids = [gage_ids]
        elif not isinstance(gage_ids, list):
            raise TypeError(f"gage_ids must be a string, list, or None, but got {type(self.gage_ids).__name__}")


        if gage_ids:
            resources_by_gage = {}
            duplicate_gages = set()
            expected_gages = set(gage_ids)

            for resource in self.gpkg_dirs:
                gage_id = self._resource_gage_id(resource)
                if gage_id not in expected_gages:
                    continue
                if gage_id in resources_by_gage:
                    duplicate_gages.add(gage_id)
                resources_by_gage[gage_id] = resource

            if duplicate_gages:
                raise ValueError(
                    "Multiple geopackage resources found for gage(s): "
                    f"{', '.join(sorted(duplicate_gages))}"
                )

            missing_gages = [
                gage_id for gage_id in gage_ids
                if gage_id not in resources_by_gage
            ]
            if missing_gages:
                raise FileNotFoundError(self._missing_gpkg_message(missing_gages))

            self.gpkg_dirs = [resources_by_gage[gage_id] for gage_id in gage_ids]

        if not self.gpkg_dirs:
            raise FileNotFoundError(self._missing_gpkg_message(gage_ids))

    def _resource_gage_id(self, resource):
        configured_id = getattr(self, "_gpkg_gage_ids", {}).get(Path(resource))
        if configured_id:
            return configured_id
        if getattr(self, "resource_layout", "gage") == "resource":
            return resource_id(resource)
        return resource_id(Path(resource))

    def _missing_gpkg_message(self, gage_ids):
        input_dir = Path(self.input_dir)
        gage_text = ", ".join(gage_ids) if gage_ids else "all configured gages"

        if self.resource_layout == "resource":
            expected = input_dir / HYDROFABRIC_DIR
            message = (
                f"Geopackage file(s) missing for gage(s) {gage_text}. "
                f"With general.resource_layout: resource, expected files under "
                f"{expected}/, for example {expected / 'gage_<gage_id>.gpkg'}."
            )
            alternate = [
                input_dir / gid / HYDROFABRIC_DIR / f"gage_{gid}.gpkg"
                for gid in gage_ids
            ]
            if any(path.exists() for path in alternate):
                message += (
                    " Matching geopackages were found in the gage-layout "
                    "location. Set general.resource_layout: gage or move the "
                    "geopackages to the resource-layout hydrofabric directory."
                )
            return message

        examples = [
            input_dir / "<gage_id>" / HYDROFABRIC_DIR / "gage_<gage_id>.gpkg",
            input_dir / "<gage_id>" / "data" / "gage_<gage_id>.gpkg",
        ]
        message = (
            f"Geopackage file(s) missing for gage(s) {gage_text}. "
            f"With general.resource_layout: gage, expected files under "
            f"{examples[0]} or {examples[1]}."
        )
        resource_dir = resource_hydrofabric_dir(input_dir)
        if any((resource_dir / f"gage_{gid}.gpkg").exists() for gid in gage_ids):
            message += (
                " Matching geopackages were found in the resource-layout "
                "location. Set general.resource_layout: resource or move the "
                "geopackages under per-gage directories."
            )
        return message


    def prepare_forcing_files(self):
        self.forcing_files = []

        if self.forcing_format == ".nc":
            if has_gage_placeholder(self.forcing_dir):
                for g in self.gpkg_dirs:
                    forcing_path = render_gage_path(
                        self.forcing_dir,
                        self._resource_gage_id(g),
                    )
                    forcing_file = self._resolve_netcdf_forcing_file(g, forcing_path)

                    self.forcing_files.append(str(forcing_file))
            else:
                forcing_file = self._resolve_single_netcdf_forcing_file()
                self.forcing_files.append(str(forcing_file))
        else:
            if has_gage_placeholder(self.forcing_dir):
                for g in self.gpkg_dirs:
                    fdir = render_gage_path(
                        self.forcing_dir,
                        self._resource_gage_id(g),
                    )
                    fdir = self._resolve_forcing_dir(g, fdir)

                    self._validate_csv_forcing_dir(fdir)
                    self.forcing_files.append(fdir)
            else:
                self._require_single_gage_forcing_path()
                fdir = self._resolve_forcing_dir(
                    self.gpkg_dirs[0],
                    Path(self.forcing_dir),
                )
                self._validate_csv_forcing_dir(fdir)
                self.forcing_files.append(fdir)

        self._validate_forcing_resource_count()

    def _require_single_gage_forcing_path(self):
        if len(self.gpkg_dirs) != 1:
            raise ValueError(
                "forcings.forcing_dir does not contain <gage_id>, but "
                f"{len(self.gpkg_dirs)} gages are configured. A forcing path "
                "without <gage_id> is only supported for one-gage runs. For "
                "multiple gages, use a path containing <gage_id> or use the "
                "default layout-derived forcing paths."
            )

    @staticmethod
    def _validate_csv_forcing_dir(forcing_dir):
        if not forcing_dir.exists():
            raise ValueError(f"Forcing directory '{forcing_dir}' does not exist.")
        if not forcing_dir.is_dir():
            raise ValueError(
                "Forcing format is .csv, so forcings.forcing_dir must point "
                f"to a directory, not a file: {forcing_dir}"
            )

    def _validate_forcing_resource_count(self):
        expected = len(self.gpkg_dirs)
        resolved = len(self.forcing_files)
        if resolved != expected:
            raise ValueError(
                "Forcing resource resolution failed: expected exactly one "
                f"forcing resource for each of {expected} gages, but resolved "
                f"{resolved}. For multi-gage runs, ensure "
                "forcings.forcing_dir contains <gage_id>."
            )

    def required_simulation_windows(self):
        windows = []
        if set(self.simulation_tasks).intersection(
            {"calibration", "restart", "control"}
        ):
            windows.append((self.task_type, self.simulation_time))
        if "validation" in self.simulation_tasks:
            windows.extend(
                (
                    period.get("name", "validation"),
                    period["simulation_time"],
                )
                for period in self.validation_periods
            )
        return windows

    def validate_forcing_time_coverage(self):
        if self.forcing_format != ".nc":
            return

        windows = self.required_simulation_windows()
        for gage_id, forcing_file in zip(
            self.gage_ids,
            self.forcing_files,
            strict=True,
        ):
            available_start, available_end = netcdf_forcing_time_bounds(
                forcing_file
            )
            for window_name, simulation_time in windows:
                required_start = pd.Timestamp(simulation_time["start_time"])
                required_end = pd.Timestamp(simulation_time["end_time"])
                if (
                    required_start < available_start
                    or required_end > available_end
                ):
                    raise ValueError(
                        f"Forcing data for gage {gage_id} does not cover the "
                        f"{window_name} simulation window. Required: "
                        f"{required_start} through {required_end}. Available in "
                        f"{forcing_file}: {available_start} through "
                        f"{available_end}. Adjust simulation.time or provide a "
                        "forcing file with complete coverage."
                    )

    def _resolve_forcing_dir(self, basin_dir, forcing_dir):
        forcing_dir = Path(forcing_dir)
        if forcing_dir.exists() or self.forcing_dir_is_configured:
            return forcing_dir

        legacy_dir = Path(basin_dir) / "data" / "forcing" / self.forcing_year_dir
        if legacy_dir.exists():
            return legacy_dir
        return forcing_dir

    def _resolve_netcdf_forcing_file(self, resource, forcing_path):
        forcing_path = self._resolve_forcing_dir(resource, forcing_path)
        forcing_path = resolve_netcdf_forcing_pattern(
            forcing_path,
            rechunk_enabled=self.rechunk_forcing,
        )

        if not forcing_path.exists():
            raise ValueError(
                f"Forcing directory or file '{forcing_path}' does not exist."
            )

        if forcing_path.is_dir():
            forcing_file = select_netcdf_forcing_file(
                forcing_path,
                use_corrected=self.use_corrected_forcing,
            )
        else:
            if forcing_path.suffix != ".nc":
                raise ValueError(
                    "forcings.forcing_dir resolved to a file, but NetCDF forcing "
                    f"requires a .nc file: {forcing_path}"
                )
            forcing_file = forcing_path

        return select_prepared_forcing_file(
            forcing_file,
            rechunk_enabled=self.rechunk_forcing,
        )

    def _resolve_single_netcdf_forcing_file(self):
        self._require_single_gage_forcing_path()
        forcing_path = resolve_netcdf_forcing_pattern(
            self.forcing_dir,
            rechunk_enabled=self.rechunk_forcing,
        )

        if not forcing_path.exists():
            raise ValueError(f"Forcing directory or file {forcing_path} does not exist.")

        if forcing_path.is_dir():
            forcing_file = select_netcdf_forcing_file(
                forcing_path,
                use_corrected=self.use_corrected_forcing,
            )
        else:
            if forcing_path.suffix != ".nc":
                raise ValueError(
                    "forcings.forcing_dir points to a file, but NetCDF forcing "
                    f"requires a .nc file: {forcing_path}"
                )
            forcing_file = forcing_path

        return select_prepared_forcing_file(
            forcing_file,
            rechunk_enabled=self.rechunk_forcing,
        )
