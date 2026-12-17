"""Trained-model files that the LSTM and dHBV formulations need for sandbox --conf.

These machine-learning models read files that the workflow does not generate:
dHBV its trained weights and a table of divide attributes, LSTM a training run
and a table of divide attributes. The model basefiles say where they are
(configs/basefiles/config_dhbv.yaml and config_lstm.yaml).

Before --conf generates any file, ``prepare`` finds them, downloads dHBV's
default files into $SANDBOX_DATA_DIR the first time, and otherwise stops with
one message that names the missing file, the folders searched, and how to get
it. The model generators find the files the same way.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import datasets, network_check

DOCS = "docs/model_configuration.md"
DHBV_DEFAULT_MODEL_DIR = "dhbv_2_mts/model/dhbv_2_mts"
DHBV_ATTRIBUTES_NAME = "dhbv_attrs.parquet"


class TrainedModelError(RuntimeError):
    """A trained-model file is missing; the message says how to get it."""


@dataclass
class Lookup:
    """One basefile setting and the places Sandbox looks for it, in order."""

    setting: str              # for example "model_dir in configs/basefiles/config_dhbv.yaml"
    value: str
    candidates: list[Path]
    marker: str = ""          # a file the folder must contain; empty for a file

    def found(self, path: Path) -> bool:
        return (path / self.marker).is_file() if self.marker else path.is_file()

    @property
    def path(self) -> Path:
        """The first candidate that is in place, else the first candidate."""
        return next((c for c in self.candidates if self.found(c)), self.candidates[0])

    def missing_message(self, what: str, advice: str) -> str:
        looked = "\n".join(f"    {c}" for c in self.candidates)
        return (
            f"{what} not found.\n"
            f"  {self.setting} is: {self.value}\n"
            f"  Sandbox looked in:\n{looked}\n"
            f"  {advice}"
        )


def _describe(sandbox_dir, basefile_path: Path) -> str:
    try:
        return str(Path(basefile_path).relative_to(sandbox_dir))
    except ValueError:
        return str(basefile_path)


def _load(basefile_path: Path) -> dict:
    if not Path(basefile_path).is_file():
        raise TrainedModelError(f"Model basefile not found: {basefile_path}")
    with open(basefile_path) as file:
        return yaml.safe_load(file) or {}


def _relative_candidates(value, folders: list[Path]) -> list[Path]:
    path = Path(str(value)).expanduser()
    if path.is_absolute():
        return [path]
    return [folder / path for folder in folders]


def _same(path: Path, dataset: datasets.Dataset) -> bool:
    return path.resolve() == dataset.path().resolve()


def _download(dataset: datasets.Dataset, command: str, out) -> None:
    """Download a default file, or stop with advice when this computer is offline."""
    if os.environ.get(network_check.SKIP_ENV, "").strip() in {"", "0"}:
        problem = network_check.unreachable_reason(dataset.url)
        if problem:
            raise TrainedModelError(
                f"Sandbox downloads the {dataset.description} the first time, but this "
                f"computer cannot reach {dataset.url} ({problem}).\n"
                "  On HPC systems, compute nodes usually have no internet access: run\n"
                f"    {command}\n"
                "  on a login node, then run this command again."
            )
    try:
        datasets.ensure(dataset, out=out)
    except datasets.DownloadError as error:
        raise TrainedModelError(str(error)) from error


# ---------------------------------------------------------------------------
# dHBV
# ---------------------------------------------------------------------------
def dhbv_lookups(basefile_path: Path, sandbox_dir) -> tuple[Lookup, Lookup]:
    """Where dHBV's trained model and attributes file are looked for."""
    sandbox_dir = Path(sandbox_dir)
    data = _load(basefile_path)
    where = _describe(sandbox_dir, basefile_path)

    model_value = str(data.get("model_dir") or DHBV_DEFAULT_MODEL_DIR)
    model = Lookup(
        setting=f"model_dir in {where}",
        value=model_value,
        candidates=_relative_candidates(
            model_value,
            [
                datasets.data_dir() / "dhbv2",
                # where dHBV's own instructions install it, in the dhbv2 submodule
                sandbox_dir / "extern" / "dhbv2" / "ngen_resources" / "data",
            ],
        ),
        marker="config.yaml",
    )

    attributes_value = data.get("attributes_file")
    if attributes_value:
        attribute_candidates = _relative_candidates(
            attributes_value,
            [model.path, datasets.data_dir() / "dhbv2", datasets.data_dir(), sandbox_dir],
        )
    else:
        attribute_candidates = [model.path / DHBV_ATTRIBUTES_NAME]
    attributes = Lookup(
        setting=f"attributes_file in {where}",
        value=str(attributes_value) if attributes_value else f"not set, so <model_dir>/{DHBV_ATTRIBUTES_NAME}",
        candidates=attribute_candidates,
    )
    return model, attributes


def dhbv_files(basefile_path: Path, sandbox_dir, *, download: bool = False, out=sys.stdout) -> tuple[Path, Path]:
    """Return dHBV's trained-model folder and attributes file.

    With ``download``, the default files are downloaded into $SANDBOX_DATA_DIR
    when they are missing. A file that is still missing stops with advice.
    """
    model, attributes = dhbv_lookups(basefile_path, sandbox_dir)
    if download:
        for lookup, dataset in ((model, datasets.DHBV_MODEL), (attributes, datasets.DHBV_ATTRIBUTES)):
            if _same(lookup.path, dataset) and not dataset.present():
                _download(dataset, "sandbox download dhbv", out)
        model, attributes = dhbv_lookups(basefile_path, sandbox_dir)

    if not model.found(model.path):
        raise TrainedModelError(
            model.missing_message(
                "dHBV trained model (a folder with config.yaml)",
                f"To use the dHBV 2.0 MTS model that Sandbox downloads, set model_dir: "
                f"{DHBV_DEFAULT_MODEL_DIR}.\n"
                "  Otherwise, set model_dir to the folder of your trained model. "
                f'See "Running dHBV" in {DOCS}.',
            )
        )
    if not attributes.found(attributes.path):
        raise TrainedModelError(
            attributes.missing_message(
                "dHBV attributes file",
                f"Run `sandbox download dhbv` to download {DHBV_ATTRIBUTES_NAME} with the trained model "
                f"into {datasets.DHBV_ATTRIBUTES.path().parent},\n"
                "  which Sandbox uses first, or set attributes_file to the full path of your file. "
                f'See "Running dHBV" in {DOCS}.',
            )
        )
    return model.path, attributes.path


# ---------------------------------------------------------------------------
# LSTM
# ---------------------------------------------------------------------------
def lstm_folders(sandbox_dir) -> list[Path]:
    """Folders a relative train_cfg_file or attributes_file is looked for in, in order."""
    sandbox_dir = Path(sandbox_dir)
    return [datasets.data_dir() / "lstm", sandbox_dir / "extern" / "lstm", sandbox_dir]


def lstm_path(value, sandbox_dir) -> Path:
    """Find an LSTM training config or attributes file named in the LSTM basefile."""
    candidates = _relative_candidates(value, lstm_folders(sandbox_dir))
    return next((c for c in candidates if c.is_file()), candidates[0])


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def check_lstm(basefile_path: Path, sandbox_dir) -> None:
    """Stop with advice when a training config or attributes file is missing."""
    data = _load(basefile_path)
    where = _describe(sandbox_dir, basefile_path)
    for value in _as_list(data.get("train_cfg_file")):
        lookup = Lookup(f"train_cfg_file in {where}", str(value), _relative_candidates(value, lstm_folders(sandbox_dir)))
        if not lookup.found(lookup.path):
            raise TrainedModelError(
                lookup.missing_message(
                    "LSTM training configuration",
                    "The trained LSTM that comes with NextGenSandbox is in "
                    "extern/lstm/trained_neuralhydrology_models/.\n"
                    "  If that folder is empty, run: git submodule update --init extern/lstm\n"
                    f'  See "Running LSTM" in {DOCS}.',
                )
            )
    for value in _as_list(data.get("attributes_file")):
        lookup = Lookup(f"attributes_file in {where}", str(value), _relative_candidates(value, lstm_folders(sandbox_dir)))
        if not lookup.found(lookup.path):
            raise TrainedModelError(
                lookup.missing_message(
                    "LSTM attributes file",
                    f"Put the file in {datasets.data_dir() / 'lstm'}, or set attributes_file to its full path.\n"
                    f'  See "Running LSTM" in {DOCS}.',
                )
            )


# ---------------------------------------------------------------------------
# Before sandbox --conf
# ---------------------------------------------------------------------------
def basefile_path(sandbox_dir, basefile: str) -> Path:
    return Path(sandbox_dir) / "configs" / "basefiles" / basefile


def prepare(model_registry: dict, sandbox_dir, *, out=sys.stdout) -> None:
    """Make sure the trained-model files of the formulation's ML models are in place."""
    for instance in model_registry.get("DHBV", []):
        dhbv_files(basefile_path(sandbox_dir, instance.basefile), sandbox_dir, download=True, out=out)
    for instance in model_registry.get("LSTM", []):
        check_lstm(basefile_path(sandbox_dir, instance.basefile), sandbox_dir)
