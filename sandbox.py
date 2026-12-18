"""Compatibility shim for environments built before the package rename.

The ``sandbox`` command now lives in ``src/sandbox_workflow/cli.py``. An
environment built before the rename still runs this file for ``sandbox``.
Rebuild it once with ``./bootstrap.sh --sandbox``. This shim will be removed in
the next release.
"""

import sys
from pathlib import Path

print(
    "NOTE: This environment was built before the Sandbox package was renamed to "
    "sandbox_workflow. Rebuild it once with: ./bootstrap.sh --sandbox",
    file=sys.stderr,
)

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from sandbox_workflow.cli import main  # noqa: E402,F401

if __name__ == "__main__":
    main()
