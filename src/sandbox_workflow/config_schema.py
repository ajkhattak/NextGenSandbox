"""Schema and validation for the NextGenSandbox configuration file.

One set of pydantic models defines every key of ``sandbox_config.yaml``. They
drive :func:`validate_config` (used by ``sandbox validate`` and at the start of
every ``sandbox`` command) and :func:`json_schema`, which produces
``configs/sandbox_config.schema.json`` for editor completion.

The schema checks structure: known keys, types, and allowed values. Checks that
need other settings or files (date order, gage files, formulations) stay in
:class:`sandbox_workflow.context.SandboxContext`, which :func:`check_config`
runs after the schema passes.
"""

from __future__ import annotations

import datetime as _dt
import difflib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from sandbox_workflow import launcher_files

try:  # pydantic 2 ships the 1.x API as pydantic.v1
    from pydantic.v1 import BaseModel, Extra, Field, StrictBool, StrictInt, StrictStr
    from pydantic.v1 import ValidationError, conint, root_validator
except ImportError:  # pragma: no cover - pydantic 1.x
    from pydantic import BaseModel, Extra, Field, StrictBool, StrictInt, StrictStr
    from pydantic import ValidationError, conint, root_validator

SCHEMA_FILE = "sandbox_config.schema.json"
GAGE_PLACEHOLDERS = {"<gage_id>", "<variable>"}


# ---------------------------------------------------------------------------
# Value types
# ---------------------------------------------------------------------------
class _Choice(str):
    """A string from a fixed set, compared without regard to case."""

    choices: tuple[str, ...] = ()

    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, value):
        if not isinstance(value, str):
            raise TypeError(f"must be one of: {', '.join(cls.choices)}")
        if value.strip().lower() not in cls.choices:
            raise ValueError(f"must be one of: {', '.join(cls.choices)}")
        return value

    @classmethod
    def __modify_schema__(cls, schema):
        # Offer the lower-case names for completion, accept any case.
        pattern = "^(" + "|".join(
            "".join(f"[{c.lower()}{c.upper()}]" if c.isalpha() else re.escape(c) for c in option)
            for option in cls.choices
        ) + ")$"
        schema.update(type="string", anyOf=[{"enum": list(cls.choices)}, {"pattern": pattern}])


def choice(*options: str) -> type:
    return type("Choice", (_Choice,), {"choices": tuple(options)})


class _ExactChoice(_Choice):
    """A string from a fixed set, compared exactly (the runtime does not lower-case it)."""

    @classmethod
    def validate(cls, value):
        if not isinstance(value, str) or value not in cls.choices:
            raise ValueError(f"must be one of: {', '.join(cls.choices)}")
        return value

    @classmethod
    def __modify_schema__(cls, schema):
        schema.update(type="string", enum=list(cls.choices))


def exact_choice(*options: str) -> type:
    return type("ExactChoice", (_ExactChoice,), {"choices": tuple(options)})


class TimeValue(str):
    """A date or date-time such as "2016-10-01" or "2016-10-01 00:00:00"."""

    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, value):
        if isinstance(value, (_dt.date, _dt.datetime)):
            return value
        if not isinstance(value, str) or not value.strip():
            raise TypeError('must be a date or time such as "2016-10-01 00:00:00"')
        import pandas as pd

        try:
            parsed = pd.Timestamp(value)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f'is not a valid date or time: {value!r}; use for example "2016-10-01 00:00:00"'
            ) from error
        if pd.isna(parsed):
            raise ValueError(f"is not a valid date or time: {value!r}")
        return value

    @classmethod
    def __modify_schema__(cls, schema):
        schema.update(
            type="string",
            description='Date or time in UTC, for example "2016-10-01" or "2016-10-01 00:00:00".',
        )


class Duration(str):
    """A duration such as "12 months", or a number of hours."""

    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    @classmethod
    def validate(cls, value):
        from sandbox_workflow.time_windows import parse_duration

        if isinstance(value, bool):
            raise TypeError('must be a duration such as "12 months"')
        try:
            parse_duration(value, "value")
        except (TypeError, ValueError) as error:
            raise ValueError(
                str(error).replace("value ", "", 1).replace("value", "duration", 1)
            ) from error
        return value

    @classmethod
    def __modify_schema__(cls, schema):
        schema.update(
            anyOf=[{"type": "string"}, {"type": "number", "minimum": 0}],
            description='Duration such as "12 months", "1 year", or "0 hours", or a number of hours.',
        )


GageId = Union[StrictStr, StrictInt]
StepGages = Union[StrictStr, List[GageId]]
PositiveInt = conint(strict=True, gt=0)
NonNegativeInt = conint(strict=True, ge=0)


class Strict(BaseModel):
    class Config:
        extra = Extra.forbid
        anystr_strip_whitespace = False


# ---------------------------------------------------------------------------
# general
# ---------------------------------------------------------------------------
class GageFile(Strict):
    path: StrictStr = Field(..., description="CSV file listing gage IDs.")
    column: StrictStr = Field("gage_id", description="Column holding the gage IDs.")


class GageGpkg(Strict):
    dir: StrictStr = Field(..., description='Geopackage path template, for example "/path/*_<gage_id>_*.gpkg".')
    select: Optional[List[GageId]] = Field(None, description="Optional subset of gage IDs.")


class GeneralGages(Strict):
    option: choice("ids", "file", "gpkg") = Field(..., description="How gages are listed: ids, file, or gpkg.")
    ids: Optional[Union[GageId, List[GageId]]] = Field(None, description='Gage IDs; quote them, for example ["01308000"].')
    file: Optional[GageFile] = None
    gpkg: Optional[GageGpkg] = None

    @root_validator(skip_on_failure=True)
    def _option_block_present(cls, values):
        option = str(values.get("option", "")).lower()
        if values.get(option) is None:
            raise ValueError(f"option is {option}, so general.gages.{option} is required")
        return values


class General(Strict):
    input_dir: StrictStr = Field(
        ...,
        description=(
            "Folder for subset inputs (hydrofabric, forcing). A relative path is taken "
            "from this file's folder."
        ),
    )
    output_dir: StrictStr = Field(
        ...,
        description="Folder for model outputs. A relative path is taken from this file's folder.",
    )
    resource_layout: exact_choice("gage", "resource") = "gage"
    domain: exact_choice("conus", "hi", "ak", "prvi") = "conus"
    divide_attributes: Optional[StrictStr] = Field(
        None,
        description=(
            "Parquet file with the divide attributes that --conf reads, for one basin or a whole "
            "region. Leave it out to read the divide-attributes layer of each geopackage."
        ),
    )
    divide_attributes_mapping: Optional[StrictStr] = Field(
        None,
        description=(
            "YAML file with the column name, unit, and default of each divide attribute, when they "
            "differ from those of the v2.2 hydrofabric."
        ),
    )
    gages: GeneralGages


# ---------------------------------------------------------------------------
# subsetting
# ---------------------------------------------------------------------------
class Hydrofabric(Strict):
    version: Union[StrictStr, float, StrictInt] = Field("2.2", description='Hydrofabric version; quote it, for example "2.2".')
    gpkg_path: Optional[StrictStr] = Field(
        None,
        description="Hydrofabric geopackage to subset from. Leave it out to use the NextGenSandbox hydrofabric, which --subset downloads to $SANDBOX_DATA_DIR/hydrofabric.",
    )
    compute_divide_attributes: StrictBool = Field(
        False,
        description="Compute DEM-derived divide attributes during --subset. Leave false when the source geopackage already has them, as the NextGenSandbox hydrofabric does.",
    )


class Dem(Strict):
    input_file: Optional[StrictStr] = Field(None, description="Your own DEM file or VRT; omit to use Lynker Spatial's DEM (s3://lynker-spatial/gridded/3DEP/USGS_seamless_DEM_13.vrt).")
    output_dir: StrictStr = "dem"
    aggregate_factor: PositiveInt = 3


class Vegetation(Strict):
    enabled: StrictBool = False
    nlcd_path: Optional[Union[StrictStr, StrictBool]] = None
    classification_method: choice("fraction", "majority") = "majority"


class Subsetting(Strict):
    hydrofabric: Hydrofabric = Field(
        default_factory=Hydrofabric,
        description="Source hydrofabric; leave it out to subset from the NextGenSandbox hydrofabric 2.2.",
    )
    dem: Optional[Dem] = None
    vegetation: Optional[Vegetation] = None
    gages: Optional[StepGages] = Field(None, description="all, one gage ID, or a list of gage IDs.")


# ---------------------------------------------------------------------------
# forcings
# ---------------------------------------------------------------------------
class ForcingTime(Strict):
    start: TimeValue
    end: TimeValue


class Forcings(Strict):
    format: exact_choice(".nc", ".csv") = ".nc"
    use_corrected: StrictBool = True
    rechunk: StrictBool = True
    time: ForcingTime
    gages: Optional[StepGages] = None
    forcing_dir: Optional[StrictStr] = Field(None, description="External forcing path template; must match one file per gage.")


# ---------------------------------------------------------------------------
# observations
# ---------------------------------------------------------------------------
class Observation(Strict):
    layout: choice("point", "lumped", "distributed")
    path: StrictStr
    time_column: StrictStr
    value_column: Optional[StrictStr] = None
    id_column: Optional[StrictStr] = None
    units: StrictStr
    simulated: Optional[StrictStr] = Field(None, description="ngen output variable compared with these observations.")


# ---------------------------------------------------------------------------
# calibration
# ---------------------------------------------------------------------------
class Optimizer(Strict):
    algorithm: choice("dds", "pso") = "dds"
    iterations: PositiveInt = 300
    random_seed: StrictInt = 444
    settings_file: Optional[StrictStr] = None


class Objective(Strict):
    function: Union[StrictStr, Dict[StrictStr, Union[float, StrictInt]]] = Field(
        "kge", description="kge, nse, nnse, a custom import path, or a mapping of metric weights."
    )


class Calibration(Strict):
    optimizer: Optional[Optimizer] = None
    objective: Optional[Objective] = None


# ---------------------------------------------------------------------------
# formulations
# ---------------------------------------------------------------------------
class ModelInstance(Strict):
    name: StrictStr
    basefile: Optional[StrictStr] = None
    repo_name: Optional[StrictStr] = None
    calib_params_block: Optional[StrictStr] = None
    calib_params_file: Optional[StrictStr] = None
    library_file: Optional[StrictStr] = None
    ngen_cal_model_name: Optional[StrictStr] = None


class Ensemble(Strict):
    enabled: StrictBool = False
    members: Optional[PositiveInt] = None
    calib_params_groups: Optional[Dict[StrictStr, choice("local", "global")]] = None


class Formulation(Strict):
    models: StrictStr = Field(..., description='Models in order, for example "PET, CFE, T-ROUTE".')
    verbosity: NonNegativeInt = 0
    model_instances: Optional[Dict[StrictStr, List[ModelInstance]]] = None
    ensemble: Optional[Ensemble] = None


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------
class YearSelection(Strict):
    years: List[StrictInt]
    year_type: choice("water_year", "calendar_year") = "calendar_year"


class Period(Strict):
    start: TimeValue
    spinup: Duration
    evaluation: Optional[Duration] = None
    end: Optional[TimeValue] = None


class CalibrationPeriod(Period):
    evaluation: Optional[Union[YearSelection, Duration]] = None


class ValidationPeriod(Strict):
    name: Optional[StrictStr] = None
    source: choice("manual", "file") = "manual"
    start: Optional[TimeValue] = None
    end: Optional[TimeValue] = None
    spinup: Optional[Duration] = None
    evaluation: Optional[Duration] = None
    file: Optional[StrictStr] = None
    year_type: Optional[choice("water_year", "calendar_year")] = None
    year_column: Optional[StrictStr] = None
    task_column: Optional[StrictStr] = None
    select: Optional[Union[StrictStr, StrictInt]] = None


class SimulationTime(Strict):
    control: Optional[Period] = None
    calibration: Optional[CalibrationPeriod] = None
    validations: Optional[List[ValidationPeriod]] = None


class TimeWindow(Strict):
    start_time: TimeValue
    end_time: TimeValue


class LegacyValidationPeriod(Strict):
    name: Optional[StrictStr] = None
    simulation_time: TimeWindow
    evaluation_time: TimeWindow


class DivideVariable(Strict):
    units: StrictStr


class CalibrationOutputs(Strict):
    retention: choice("best", "all") = "best"


class Metadata(Strict):
    enabled: StrictBool = False
    file: StrictStr = "simulation_metadata.yml"
    index_dir: Optional[StrictStr] = None


class Outputs(Strict):
    per_formulation_nexus_files: StrictBool = False
    local_routing_output: StrictBool = False
    divide_variables: Optional[Dict[StrictStr, DivideVariable]] = None
    calibration: Optional[CalibrationOutputs] = None
    metadata: Optional[Metadata] = None
    metrics: Optional[Dict[StrictStr, Any]] = Field(None, description="Settings passed to the streamflow metrics plugin.")


class Partitioning(Strict):
    mode: choice("serial", "parallel") = "serial"
    max_nexus_per_proc: PositiveInt = 20
    max_procs: PositiveInt = 1


class Simulation(Strict):
    tasks: Union[StrictStr, List[StrictStr]] = Field(
        ..., description="control, calibration, validation, restart, or [calibration, validation]."
    )
    gages: Optional[StepGages] = None
    label: Optional[StrictStr] = None
    scenario: Optional[StrictStr] = Field(None, description="Written by Sandbox Launcher for calibration scenarios.")
    time: Optional[SimulationTime] = None
    restart_dir: Optional[StrictStr] = None
    outputs: Optional[Outputs] = None
    partitioning: Optional[Partitioning] = None
    # Older flat time keys, still read when simulation.time is absent.
    simulation_time: Optional[TimeWindow] = None
    calibration_time: Optional[TimeWindow] = None
    calib_eval_time: Optional[TimeWindow] = None
    validation_time: Optional[TimeWindow] = None
    valid_eval_time: Optional[TimeWindow] = None
    validation_periods: Optional[List[LegacyValidationPeriod]] = None


# ---------------------------------------------------------------------------
# whole file
# ---------------------------------------------------------------------------
class SandboxConfig(Strict):
    """NextGenSandbox configuration (sandbox_config.yaml)."""

    general: General
    subsetting: Optional[Subsetting] = None
    forcings: Forcings
    observations: Optional[Dict[StrictStr, Observation]] = None
    calibration: Optional[Calibration] = None
    formulations: Dict[StrictStr, Formulation] = Field(..., description="Exactly one named formulation.")
    simulation: Simulation


# Keys the code rejected or renamed earlier, with what to use instead.
RETIRED_KEYS = {
    ("formulation",): "is no longer supported; use a named formulations block instead",
    ("sandbox_launcher",): "is no longer supported; use simulation.outputs.metadata instead",
    ("simulation", "ensemble"): "is not supported; move the block to formulations.<name>.ensemble",
    ("simulation", "per_formulation_nexus_files"): "is not supported; use simulation.outputs.per_formulation_nexus_files",
    ("simulation", "task_type"): "is no longer supported; use simulation.tasks",
    ("simulation", "time", "timestep"): "is not supported; Sandbox assumes hourly ngen model timesteps",
    ("observations", "objective"): "is no longer supported; move it to calibration.objective.function",
    ("forcings", "time", "start_time"): "was renamed; use forcings.time.start",
    ("forcings", "time", "end_time"): "was renamed; use forcings.time.end",
    ("forcings", "select"): "is no longer supported; use forcings.gages",
    ("general", "layout"): "is no longer supported; use general.resource_layout",
    ("general", "gages", "gpkg", "pattern"): (
        "is no longer supported; put the filename pattern in general.gages.gpkg.dir "
        "and use <gage_id> for the gage ID, for example /path/to/*_<gage_id>_*.gpkg"
    ),
    ("simulation", "gage_ids_input"): "is no longer supported; use simulation.gages",
}
LAUNCHER_ONLY = "is a Sandbox Launcher setting; run a file that uses it with sandbox-launcher, not sandbox"
LEGACY_TIME_KEYS = (
    "simulation_time",
    "calibration_time",
    "calib_eval_time",
    "validation_time",
    "valid_eval_time",
    "validation_periods",
)
SUPPORTED_TASKS = {
    ("control",),
    ("calibration",),
    ("validation",),
    ("restart",),
    ("calibration", "validation"),
}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
@dataclass
class Issue:
    level: str  # "error", "warning", or "note" (shown by sandbox validate only)
    path: str
    message: str
    line: Optional[int] = None

    def format(self) -> str:
        where = f"line {self.line}: " if self.line else ""
        label = {"error": "ERROR  ", "warning": "WARNING", "note": "NOTE   "}[self.level]
        key = f"{self.path}: " if self.path else ""
        message = self.message.replace("\n", "\n" + " " * 12)
        return f"  {label} {where}{key}{message}"


@dataclass
class ValidationReport:
    path: Optional[Path]
    issues: List[Issue] = field(default_factory=list)

    @property
    def errors(self) -> List[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> List[Issue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def notes(self) -> List[Issue]:
        return [issue for issue in self.issues if issue.level == "note"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def format(self, include_notes: bool = True) -> str:
        name = str(self.path) if self.path else "configuration"
        shown = [issue for issue in self.issues if include_notes or issue.level != "note"]
        errors, warnings = len(self.errors), len(self.warnings)
        if not shown:
            return f"Checked {name}: no problems found."
        heading = (
            f"Checked {name}: {errors} error{'s' if errors != 1 else ''}, "
            f"{warnings} warning{'s' if warnings != 1 else ''}"
        )
        if include_notes and self.notes:
            heading += f", {len(self.notes)} note{'s' if len(self.notes) != 1 else ''}"
        rank = {"error": 0, "warning": 1, "note": 2}
        ordered = sorted(shown, key=lambda issue: (rank[issue.level], issue.line or 0, issue.path))
        return "\n".join([heading, *(issue.format() for issue in ordered)])


def _dotted(loc) -> str:
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text


def _line_index(text: str) -> Dict[tuple, int]:
    """Map each key path in a YAML document to its 1-based line number."""
    lines: Dict[tuple, int] = {}
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return lines

    def walk(node, path):
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                child = path + (key_node.value,)
                lines[child] = key_node.start_mark.line + 1
                walk(value_node, child)
        elif isinstance(node, yaml.SequenceNode):
            for index, item in enumerate(node.value):
                child = path + (index,)
                lines[child] = item.start_mark.line + 1
                walk(item, child)

    if root is not None:
        walk(root, ())
    return lines


def _line_for(lines: Dict[tuple, int], loc: tuple) -> Optional[int]:
    loc = tuple(loc)
    while loc:
        if loc in lines:
            return lines[loc]
        loc = loc[:-1]
    return None


def _get(config, loc):
    current = config
    for part in loc:
        try:
            current = current[part]
        except (KeyError, IndexError, TypeError):
            return None
    return current


def _model_for(loc: tuple):
    """Return the pydantic model that owns the mapping at ``loc``."""
    model = SandboxConfig
    skip_name = False  # the next part is a user-chosen name in a mapping
    for part in loc:
        if isinstance(part, int):
            continue
        if skip_name:
            skip_name = False
            continue
        if model is None:
            return None
        field_ = model.__fields__.get(part)
        if field_ is None:
            return None
        skip_name = _is_mapping(field_.outer_type_)
        model = _first_model(field_.outer_type_)
    return model


def _is_mapping(annotation) -> bool:
    origin = getattr(annotation, "__origin__", None)
    if origin in (dict, Dict):
        return True
    return any(_is_mapping(argument) for argument in getattr(annotation, "__args__", ()) or ())


def _first_model(annotation):
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    for argument in getattr(annotation, "__args__", ()) or ():
        found = _first_model(argument)
        if found is not None:
            return found
    return None


def _unknown_key_message(loc: tuple, value=None) -> str:
    if loc == ("launcher",) or (len(loc) == 3 and loc[0] == "formulations" and loc[2] == "selection"):
        return LAUNCHER_ONLY
    message = _unknown_key_base(loc)
    if isinstance(value, dict):
        message += " " if message.endswith("?") else ". "
        message += (
            "To keep an unused block, comment it out or start its name with '_', "
            f"for example _{loc[-1]}"
        )
    return message


def _unknown_key_base(loc: tuple) -> str:
    key = loc[-1]
    owner = _model_for(loc[:-1])
    known = list(owner.__fields__) if owner is not None else []
    section = _dotted(loc[:-1]) or "the top level"
    message = f"unknown key in {section}"
    suggestion = difflib.get_close_matches(str(key), known, n=1, cutoff=0.6)
    if suggestion:
        message += f". Did you mean '{suggestion[0]}'?"
    elif known:
        message += f". Allowed keys: {', '.join(known)}"
    return message


def _describe(value) -> str:
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, dict):
        return "a mapping"
    if isinstance(value, list):
        if len(value) <= 6 and all(isinstance(item, (str, int, float)) for item in value):
            return "[" + ", ".join(str(item) for item in value) + "]"
        return "a list"
    return repr(value)


def _friendly(error: dict, raw) -> str:
    kind = error["type"]
    loc = tuple(error["loc"])
    value = _get(raw, loc)
    message = error["msg"]
    if kind == "value_error.missing":
        return "is required"
    if kind == "type_error.none.not_allowed":
        return "must not be empty"
    if kind == "value_error.strictbool" or kind.startswith("type_error.bool"):
        return f"must be true or false (got {_describe(value)})"
    if kind in ("type_error.integer", "value_error.strictint") or kind.startswith("type_error.int"):
        return f"must be a whole number (got {_describe(value)})"
    if kind.startswith("value_error.number.not_gt"):
        return f"must be greater than {error.get('ctx', {}).get('limit_value')} (got {_describe(value)})"
    if kind.startswith("value_error.number.not_ge"):
        return f"must be at least {error.get('ctx', {}).get('limit_value')} (got {_describe(value)})"
    if kind == "type_error.str":
        return f"must be text (got {_describe(value)}); put it in quotes"
    if kind == "type_error.dict":
        return f"must be a mapping of keys (got {_describe(value)})"
    if kind == "type_error.list":
        return f"must be a list (got {_describe(value)})"
    if message.startswith(("must ", "is ", "option is")):
        return f"{message} (got {_describe(value)})" if message.startswith("must be one of") else message
    return message


def _collapse_union_errors(errors: List[dict]) -> List[dict]:
    """Keep one error per location for values allowed in several forms."""
    by_loc: Dict[tuple, List[dict]] = {}
    order: List[tuple] = []
    for error in errors:
        loc = tuple(error["loc"])
        # pydantic reports each Union branch at loc + (type name,); fold them.
        trimmed = tuple(
            part for part in loc if not (isinstance(part, str) and part[:1].isupper())
        )
        error = dict(error, loc=trimmed)
        if trimmed not in by_loc:
            by_loc[trimmed] = []
            order.append(trimmed)
        by_loc[trimmed].append(error)

    collapsed = []
    for loc in order:
        group = by_loc[loc]
        extra = [error for error in group if error["type"] == "value_error.extra"]
        if extra:
            collapsed.append(extra[0])
            continue
        specific = [
            error for error in group
            if not error["type"].startswith(("type_error.str", "type_error.dict", "type_error.list"))
        ]
        collapsed.append((specific or group)[0])
    # A key with a deeper problem does not also need "wrong type" errors.
    deepest = []
    for error in collapsed:
        loc = tuple(error["loc"])
        if any(
            tuple(other["loc"])[: len(loc)] == loc and len(other["loc"]) > len(loc)
            for other in collapsed
        ) and error["type"].startswith("type_error"):
            continue
        deepest.append(error)
    return deepest


def _walk_strings(value, path=()):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_strings(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_strings(item, path + (index,))
    elif isinstance(value, str):
        yield path, value


PLACEHOLDER = re.compile(r"<[^<>]*>")
PROJECT_PATHS = (("general", "input_dir"), ("general", "output_dir"))


def full_path(value: str, base=None) -> str:
    """Return ``value`` as a full path.

    ``~`` and environment variables such as ``$HOME`` are expanded, and a
    relative path is joined to ``base`` (default: the current folder).
    """
    expanded = os.path.expanduser(os.path.expandvars(value.strip()))
    if not os.path.isabs(expanded):
        expanded = os.path.join(str(base) if base is not None else os.getcwd(), expanded)
    return os.path.normpath(expanded)


def _path_checks(raw: dict, add, config_dir: Optional[Path]) -> None:
    # Relative paths and ~ have already been taken from the file's folder
    # (config_paths). Environment variables are not expanded, so a path with
    # one is an error rather than a folder named "$HOME".
    for loc in PROJECT_PATHS:
        value = _get(raw, loc)
        if not isinstance(value, str) or PLACEHOLDER.search(value):
            continue  # wrong types and placeholders are reported elsewhere
        text = value.strip()
        if not text:
            add("error", loc, "is empty; write the path of the folder")
            continue
        if "$" in text:
            add(
                "error",
                loc,
                "Sandbox does not expand environment variables such as $HOME in this "
                f"setting; write the path instead, for example {full_path(text, config_dir)}",
            )
            continue
        if config_dir is not None and loc == ("general", "input_dir") and not Path(text).is_dir():
            add(
                "note",
                loc,
                f"{text} does not exist on this computer yet. sandbox --subset creates it; "
                "if you expected existing inputs there, check the path",
            )


def _content_checks(raw: dict, add) -> None:
    # Unreplaced template placeholders such as "<path_to_input_directory>".
    # Every step needs the general section; other sections matter only to
    # the step that uses them.
    for path, text in _walk_strings(raw):
        leftovers = [
            token for token in PLACEHOLDER.findall(text)
            if token not in GAGE_PLACEHOLDERS
        ]
        if not leftovers:
            continue
        if path[:1] == ("general",):
            add("error", path, f"replace the placeholder {leftovers[0]} with a real value")
        else:
            add(
                "warning",
                path,
                f"still contains the placeholder {leftovers[0]}; replace it before "
                "running the step that uses it",
            )

    # Gage IDs written as numbers.
    gage_lists = [
        ("general", "gages", "ids"),
        ("general", "gages", "gpkg", "select"),
        ("subsetting", "gages"),
        ("forcings", "gages"),
        ("simulation", "gages"),
    ]
    for loc in gage_lists:
        value = _get(raw, loc)
        items = value if isinstance(value, list) else [value]
        for index, item in enumerate(items):
            if isinstance(item, bool) or not isinstance(item, int):
                continue
            item_loc = loc + (index,) if isinstance(value, list) else loc
            if len(str(item)) < 8:
                add(
                    "error",
                    item_loc,
                    f"gage ID {item} is a number with fewer than 8 digits. YAML reads "
                    'unquoted IDs such as 01234567 as octal numbers; quote every gage ID, '
                    'for example "01234567"',
                )
            else:
                add("warning", item_loc, f'gage ID {item} is a number; quote it, for example "{item}"')

    version = _get(raw, ("subsetting", "hydrofabric", "version"))
    if isinstance(version, (int, float)) and not isinstance(version, bool):
        add("warning", ("subsetting", "hydrofabric", "version"), f'quote the version, for example "{version}"')

    formulations = raw.get("formulations")
    if isinstance(formulations, dict) and len(formulations) > 1:
        add(
            "error",
            ("formulations",),
            "sandbox runs exactly one named formulation; use sandbox-launcher for several",
        )

    simulation = raw.get("simulation")
    if isinstance(simulation, dict):
        tasks = simulation.get("tasks")
        names = [tasks] if isinstance(tasks, str) else tasks
        if isinstance(names, list) and all(isinstance(task, str) for task in names):
            normalized = tuple(task.strip().lower() for task in names)
            if normalized not in SUPPORTED_TASKS:
                add(
                    "error",
                    ("simulation", "tasks"),
                    "must be one of: control, calibration, validation, restart, "
                    f"or [calibration, validation] (got {_describe(tasks)})",
                )
        legacy = [key for key in LEGACY_TIME_KEYS if key in simulation]
        if legacy and "time" not in simulation:
            add(
                "warning",
                ("simulation", legacy[0]),
                "uses the older flat time keys; move them to simulation.time "
                "(see configs/sandbox_config_reference.yaml)",
            )
        elif legacy:
            add(
                "warning",
                ("simulation", legacy[0]),
                "is ignored because simulation.time is set; remove it",
            )

    objective = _get(raw, ("calibration", "objective", "function"))
    if isinstance(objective, str) and objective.strip().startswith("ngen_cal_plugins."):
        renamed = "sandbox_plugins." + objective.strip()[len("ngen_cal_plugins."):]
        add(
            "warning",
            ("calibration", "objective", "function"),
            f"the plugins were renamed: use '{renamed}'; the old name will stop "
            "working in the next release",
        )

    general_gages = _get(raw, ("general", "gages"))
    if isinstance(general_gages, dict):
        option = str(general_gages.get("option", "")).lower()
        for other in ("ids", "file", "gpkg"):
            if other != option and general_gages.get(other) is not None:
                add(
                    "note",
                    ("general", "gages", other),
                    f"is ignored because general.gages.option is {option or 'not set'}",
                )


def validate_config(
    config: dict,
    *,
    text: Optional[str] = None,
    path=None,
    allow_missing: bool = False,
    check_paths: bool = True,
) -> ValidationReport:
    """Check a loaded configuration and return every problem found.

    ``allow_missing`` skips "is required" errors, for callers such as Sandbox
    Launcher that check required settings themselves. Relative paths are
    taken from the folder of ``path`` (the current folder without it), as
    ``sandbox`` reads them. ``check_paths`` checks ``general.input_dir`` and
    ``general.output_dir`` (empty, or with an environment variable); when
    ``path`` is also given, a missing ``general.input_dir`` is reported as a
    note.
    """
    report = ValidationReport(Path(path) if path else None)
    lines = _line_index(text) if text else {}

    def add(level, loc, message):
        loc = tuple(loc)
        report.issues.append(Issue(level, _dotted(loc), message, _line_for(lines, loc)))

    if not isinstance(config, dict):
        add("error", (), "the file must contain a YAML mapping with sections such as general and simulation")
        return report

    # Check the configuration as sandbox reads it: relative paths taken from the
    # file's folder, and a Sandbox Launcher file as the launcher reads it.
    config_dir = Path(path).resolve().parent if path else Path.cwd()
    is_launcher = launcher_files.is_launcher_config(config)
    config = launcher_files.as_sandbox_config(config, config_dir)
    if is_launcher:
        add(
            "note",
            ("launcher",),
            "sandbox ignores this block and each formulation's selection, and takes "
            f"relative paths from {config_dir}; sandbox-launcher uses them",
        )

    raw = json.loads(json.dumps(config, default=str))  # plain copy, dates as text
    for loc, message in RETIRED_KEYS.items():
        parent = _get(raw, loc[:-1]) if len(loc) > 1 else raw
        if isinstance(parent, dict) and loc[-1] in parent:
            add("error", loc, message)
            del parent[loc[-1]]

    try:
        SandboxConfig.parse_obj(_without_parked(_with_dates(config, raw)))
    except ValidationError as error:
        items = _collapse_union_errors(error.errors())
        # "spinnup: did you mean spinup?" already explains a missing spinup.
        suggested = set()
        for item in items:
            loc = tuple(item["loc"])
            if item["type"] == "value_error.extra":
                owner = _model_for(loc[:-1])
                known = list(owner.__fields__) if owner is not None else []
                for match in difflib.get_close_matches(str(loc[-1]), known, n=1, cutoff=0.6):
                    suggested.add(loc[:-1] + (match,))
        for item in items:
            loc = tuple(part for part in item["loc"] if part != "__root__")
            if item["type"] == "value_error.extra":
                add("error", loc, _unknown_key_message(loc, _get(raw, loc)))
            elif item["type"] == "value_error.missing" and (allow_missing or loc in suggested):
                continue
            else:
                add("error", loc, _friendly(item, raw))

    if check_paths:
        _path_checks(raw, add, Path(path).resolve().parent if path else None)
    _content_checks(raw, add)
    return report


def _without_parked(value, top=True, under_formulations=False):
    """Drop keys starting with "_", which users keep as parked, unused blocks.

    Formulation names are kept: the runtime counts every formulation.
    """
    if isinstance(value, dict):
        return {
            key: _without_parked(item, False, key == "formulations" and top)
            for key, item in value.items()
            if under_formulations or not (isinstance(key, str) and key.startswith("_"))
        }
    if isinstance(value, list):
        return [_without_parked(item, False) for item in value]
    return value


def _with_dates(original, plain):
    """Return ``plain`` with YAML dates and times restored from ``original``."""
    if isinstance(plain, dict) and isinstance(original, dict):
        return {key: _with_dates(original.get(key), value) for key, value in plain.items()}
    if isinstance(plain, list) and isinstance(original, list) and len(original) == len(plain):
        return [_with_dates(o, p) for o, p in zip(original, plain)]
    if isinstance(original, (_dt.date, _dt.datetime)):
        return original
    return plain


def load_and_validate(path) -> tuple[Optional[dict], ValidationReport]:
    """Read a configuration file and check it against the schema."""
    path = Path(path)
    report = ValidationReport(path)
    try:
        text = path.read_text()
    except OSError as error:
        report.issues.append(Issue("error", "", f"cannot read the file: {error}"))
        return None, report
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = mark.line + 1 if mark else None
        problem = getattr(error, "problem", None) or str(error)
        report.issues.append(Issue("error", "", f"invalid YAML: {problem}", line))
        return None, report
    return config, validate_config(config, text=text, path=path)


def check_config(path, sandbox_dir) -> ValidationReport:
    """Check the schema, then run the workflow's own configuration checks.

    The workflow checks cover settings that depend on each other or on small
    files, such as dates, gage lists, calibration settings, and the formulation.
    They stop at the first problem, so they run only when the schema passes.
    """
    import os

    config, report = load_and_validate(path)
    if config is None or not report.ok:
        return report

    from sandbox_workflow.context import SandboxContext

    previous_ngen_dir = os.environ.get("NGEN_DIR")
    os.environ.setdefault("NGEN_DIR", str(Path(sandbox_dir) / "extern" / "ngen"))
    try:
        context = SandboxContext(sandbox_dir=Path(sandbox_dir), sandbox_config_path=str(path))
        context.load_config()
        context.validate_formulation()
        context.check_divide_attributes()
    except Exception as error:  # report the workflow's own message
        report.issues.append(Issue("error", "", str(error).strip()))
    finally:
        if previous_ngen_dir is None:
            os.environ.pop("NGEN_DIR", None)
    return report


def check_launcher_sandbox_config(sandbox_cfg: dict, formulations, *, text=None, path=None) -> ValidationReport:
    """Check the Sandbox sections of a Sandbox Launcher configuration.

    Each launcher formulation, without its launcher-only ``selection``, is
    checked together with the shared sections, so a typo stops the launcher
    before any job starts. Project folders are not checked here: the launcher
    resolves them against its configuration file's folder and checks them
    itself.
    """
    report = ValidationReport(Path(path) if path else None)
    specs = formulations if isinstance(formulations, dict) and formulations else {}
    candidates = []
    for name, spec in specs.items():
        if isinstance(spec, dict):
            spec = {key: value for key, value in spec.items() if key != "selection"}
        candidates.append({**sandbox_cfg, "formulations": {name: spec}})
    if not candidates:
        candidates.append(dict(sandbox_cfg))
    seen = set()
    for candidate in candidates:
        for issue in validate_config(candidate, text=text, allow_missing=True, check_paths=False).issues:
            key = (issue.level, issue.path, issue.message)
            if key not in seen:
                seen.add(key)
                report.issues.append(issue)
    return report


def json_schema() -> dict:
    """Return the JSON Schema for sandbox_config.yaml (for editors)."""
    schema = SandboxConfig.schema()
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$id": "https://github.com/ajkhattak/NextGenSandbox/configs/" + SCHEMA_FILE,
        "title": "NextGenSandbox configuration",
        "description": (
            "Schema for sandbox_config.yaml. Generated from "
            "src/sandbox_workflow/config_schema.py; do not edit by hand."
        ),
        **{key: value for key, value in schema.items() if key not in {"title", "description"}},
    }


def write_json_schema(path) -> Path:
    path = Path(path)
    path.write_text(json.dumps(json_schema(), indent=2) + "\n")
    return path
