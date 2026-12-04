"""``sandbox init``: write a starter configuration file.

The starter file is ``configs/sandbox_config.yaml`` with its comments kept and
the values the user supplies filled in. It begins with a line that points
editors (VS Code with the YAML extension, and other YAML language servers) to
``configs/sandbox_config.schema.json`` for completion and checking.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from .config_schema import SCHEMA_FILE, full_path, load_and_validate
from .formulations_registry import (
    get_supported_formulations,
    is_registered_formulation,
    with_default_routing,
)

SANDBOX_DIR = Path(__file__).resolve().parents[2]
TEMPLATE = SANDBOX_DIR / "configs" / "sandbox_config.yaml"
SCHEMA_PATH = SANDBOX_DIR / "configs" / SCHEMA_FILE
MODELINE = re.compile(r"^# yaml-language-server: \$schema=.*\n", re.MULTILINE)


def schema_modeline(output: Path) -> str:
    """Return the editor schema line for the file being written.

    Files inside the repository point to the schema by a relative path, so
    the repository can move; files elsewhere use the absolute path.
    """
    folder = output.resolve().parent
    try:
        folder.relative_to(SANDBOX_DIR)
        target = Path(os.path.relpath(SCHEMA_PATH, folder)).as_posix()
    except ValueError:
        target = SCHEMA_PATH.as_posix()
    return f"# yaml-language-server: $schema={target}\n"


def formulation_name(models: str) -> str:
    parts = [part.strip().lower().replace("-", "_") for part in models.split(",")]
    return "_".join(part for part in parts if part and part != "t_route")


def _replace(text: str, pattern: str, replacement: str, what: str) -> str:
    new_text, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError(f"the starter template has no {what} line to fill in")
    return new_text


def _quoted(value: str) -> str:
    return json.dumps(value)


def render_starter_config(
    output: Path,
    *,
    gages=None,
    models=None,
    name=None,
    input_dir=None,
    output_dir=None,
) -> str:
    text = MODELINE.sub("", TEMPLATE.read_text())
    text = schema_modeline(output) + text

    # The workflow needs full paths, so ~, $VARIABLES, and relative paths are
    # expanded here, relative to the current folder.
    if input_dir:
        text = _replace(text, r"^  input_dir: .*$", f"  input_dir: {_quoted(full_path(str(input_dir)))}", "general.input_dir")
    if output_dir:
        text = _replace(text, r"^  output_dir: .*$", f"  output_dir: {_quoted(full_path(str(output_dir)))}", "general.output_dir")
    if gages:
        ids = ", ".join(_quoted(str(gage)) for gage in gages)
        text = _replace(text, r"^    ids: \[.*\]$", f"    ids: [{ids}]", "general.gages.ids")

    if models:
        canonical = models.upper().replace(" ", "")
        if not is_registered_formulation(canonical):
            supported = "\n".join(f"  - {item}" for item in get_supported_formulations())
            raise ValueError(f"unsupported formulation: {models}\nSupported formulations:\n{supported}")
        listed = ", ".join(with_default_routing(canonical).split(","))
        label = name or formulation_name(listed)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", label):
            raise ValueError(f"formulation name {label!r} may contain only letters, digits, '_', '-', and '.'")
        template_name = re.search(r"^formulations:\n  ([^\s:]+):$", text, re.MULTILINE)
        if template_name is None:
            raise RuntimeError("the starter template has no formulations block to fill in")
        old = template_name.group(1)
        text = _replace(text, rf"^  {re.escape(old)}:$", f"  {label}:", "formulations.<name>")
        text = _replace(text, r'^    models: ".*"$', f"    models: {_quoted(listed)}", "formulations.<name>.models")
        text = _replace(text, rf"^  label: {re.escape(old)}$", f"  label: {label}", "simulation.label")
    elif name:
        raise ValueError("--name needs --formulation")
    return text


def run_init(argv) -> int:
    parser = argparse.ArgumentParser(
        prog="sandbox init",
        description=(
            "Write a starter NextGenSandbox configuration file from "
            "configs/sandbox_config.yaml, with the values you give filled in. "
            "Edit the remaining <...> placeholders, then check it with "
            "sandbox validate."
        ),
    )
    parser.add_argument("-o", "--output", default="sandbox_config.yaml", metavar="FILE",
                        help="file to write (default: sandbox_config.yaml in this folder)")
    parser.add_argument("--gage", dest="gages", nargs="+", metavar="ID", help="one or more USGS gage IDs")
    parser.add_argument("--formulation", metavar="MODELS",
                        help='models in order, for example "NOM, CFE, T-ROUTE" (see sandbox --formulations)')
    parser.add_argument("--name", help="name for the formulation (default: from the models, for example nom_cfe)")
    parser.add_argument("--input-dir", metavar="DIR",
                        help="general.input_dir; written as a full path (~ and relative paths are expanded)")
    parser.add_argument("--output-dir", metavar="DIR",
                        help="general.output_dir; written as a full path (~ and relative paths are expanded)")
    parser.add_argument("--force", action="store_true", help="replace FILE if it already exists")
    args = parser.parse_args(argv)

    output = Path(args.output)
    if output.exists() and not args.force:
        parser.error(f"{output} already exists; choose another file or add --force")
    try:
        text = render_starter_config(
            output,
            gages=args.gages,
            models=args.formulation,
            name=args.name,
            input_dir=args.input_dir,
            output_dir=args.output_dir,
        )
    except ValueError as error:
        parser.error(str(error))

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    print(f"Wrote {output}")
    for key, value in (("input_dir", args.input_dir), ("output_dir", args.output_dir)):
        if value and full_path(value) != value:
            print(f"  general.{key}: {value} -> {full_path(value)}")
    _, report = load_and_validate(output)
    if report.issues:
        print(report.format())
    print(f"Next: replace any <...> placeholders, then run: sandbox validate -i {output}")
    return 0
