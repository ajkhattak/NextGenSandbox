"""Paths in a Sandbox configuration, taken from the configuration file's folder.

A path in the configuration may be absolute or relative. ``~`` is expanded,
and a relative path is taken from the folder of the configuration file, not
from the folder ``sandbox`` is run in, because the workflow changes folders
while it runs. Sandbox and Sandbox Launcher read every configuration this way.

The keys resolved here are the paths users write (``PATH_KEYS``). Keys whose
relative paths have a base of their own keep it: model ``basefile``,
``calib_params_file`` and ``library_file`` (Sandbox's model files),
``simulation.outputs.metadata.file`` and ``index_dir`` (the output folder),
and ``subsetting.dem.output_dir`` (each gage's input folder).
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Iterator

# Each key as a path through the configuration. "*" is every value of a
# mapping, "[]" every item of a list. "real" keys become real paths
# (symbolic links resolved), as the project folders always have.
PATH_KEYS: tuple[tuple[tuple[str, ...], bool], ...] = (
    (("general", "input_dir"), True),
    (("general", "output_dir"), True),
    (("general", "divide_attributes"), False),
    (("general", "divide_attributes_mapping"), False),
    (("general", "gages", "file", "path"), False),
    (("general", "gages", "gpkg", "dir"), False),
    (("subsetting", "hydrofabric", "gpkg_path"), False),
    (("subsetting", "dem", "input_file"), False),
    (("subsetting", "vegetation", "nlcd_path"), False),
    (("forcings", "forcing_dir"), False),
    (("observations", "*", "path"), False),
    (("calibration", "optimizer", "settings_file"), False),
    (("simulation", "restart_dir"), False),
    (("simulation", "time", "validations", "[]", "file"), False),
)


def resolve_path(base_dir: Path, value: str | Path) -> Path:
    """Expand ``~`` and take a relative path from ``base_dir``."""
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return Path(base_dir) / path


def _left_as_written(text: str) -> bool:
    # Left for the configuration check to report or for the step to read:
    # empty values, unreplaced placeholders such as "<path_to_input_directory>",
    # environment variables (not expanded), and URLs or GDAL paths such as
    # s3://... and /vsicurl/....
    return not text or text.startswith("<") or "$" in text or "://" in text


def _parents(node: Any, keys: tuple[str, ...], where: str = "") -> Iterator[tuple[dict, str, str]]:
    """Yield (mapping, key, dotted name) for each place ``keys`` names in ``node``."""
    if len(keys) == 1:
        if isinstance(node, dict) and keys[0] in node:
            yield node, keys[0], f"{where}.{keys[0]}" if where else keys[0]
        return
    first, rest = keys[0], keys[1:]
    if first == "*":
        children = [(child, f"{where}.{name}") for name, child in node.items()] if isinstance(node, dict) else []
    elif first == "[]":
        children = [(child, f"{where}[{index}]") for index, child in enumerate(node)] if isinstance(node, list) else []
    else:
        children = [(node.get(first), f"{where}.{first}" if where else first)] if isinstance(node, dict) else []
    for child, name in children:
        yield from _parents(child, rest, name)


def existing_folder(text: str) -> Path | None:
    """The folder of a path, which may name files by pattern (<gage_id>, *)."""
    path = Path(text)
    for index, part in enumerate(path.parts):
        if any(character in part for character in "<*?["):
            path = Path(*path.parts[:index])
            break
    if path.is_file():
        path = path.parent
    return path if path != Path(path.anchor) and path.is_dir() else None


def named_folders(config: Any) -> list[Path]:
    """Return the existing folders of the full paths in ``config``, in order."""
    found = []
    if not isinstance(config, dict):
        return found
    for keys, _ in PATH_KEYS:
        for mapping, key, _ in _parents(config, keys):
            value = mapping[key]
            if not isinstance(value, (str, Path)):
                continue
            text = str(value).strip()
            if _left_as_written(text) or not Path(text).is_absolute():
                continue
            folder = existing_folder(text)
            if folder is not None and folder not in found:
                found.append(folder)
    return found


def relative_paths(config: Any) -> list[str]:
    """Return the dotted keys whose paths are relative or start with ``~``."""
    found = []
    if not isinstance(config, dict):
        return found
    for keys, _ in PATH_KEYS:
        for mapping, key, name in _parents(config, keys):
            value = mapping[key]
            if not isinstance(value, (str, Path)):
                continue
            text = str(value).strip()
            if _left_as_written(text) or Path(text).is_absolute():
                continue
            found.append(name)
    return found


def resolve_config_paths(config: Any, config_dir: Path) -> Any:
    """Return a copy of ``config`` with its paths taken from ``config_dir``.

    Anything that is not a mapping is returned unchanged; wrong types and
    missing values are left for the configuration check to report.
    """
    if not isinstance(config, dict):
        return config
    config = copy.deepcopy(config)
    config_dir = Path(config_dir)
    for keys, real in PATH_KEYS:
        for mapping, key, _ in _parents(config, keys):
            value = mapping[key]
            if not isinstance(value, (str, Path)):
                continue
            text = str(value).strip()
            if _left_as_written(text):
                continue
            path = resolve_path(config_dir, text)
            mapping[key] = str(path.resolve() if real else path)
    return config
