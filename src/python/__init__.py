"""Compatibility alias for code written before the package rename.

The Python package ``src.python`` was renamed to ``sandbox_workflow``, and the
R scripts moved from ``src/R`` to ``src/sandbox_subset``. This stub keeps old
imports such as ``from src.python.runner import Runner`` working for one
release and warns about each use. It will be removed in the next release.

Update imports by replacing ``src.python`` with ``sandbox_workflow``, for
example ``from sandbox_workflow.runner import Runner``.
"""

import importlib
import importlib.abc
import importlib.util
import sys
import warnings
from pathlib import Path

_OLD_PREFIX = __name__  # "src.python"
_NEW_PACKAGE = "sandbox_workflow"

warnings.warn(
    f"'{_OLD_PREFIX}' was renamed to '{_NEW_PACKAGE}'. Replace '{_OLD_PREFIX}' with "
    f"'{_NEW_PACKAGE}' in your imports; this alias will be removed in the next release. "
    "If you see this from the sandbox or sandbox-launcher command, rebuild the "
    "environment once with: ./bootstrap.sh --sandbox",
    FutureWarning,
    stacklevel=2,
)

# An environment built before the rename has the repository folder on its
# import path but not src/. Add src/ so the renamed package can be found.
if importlib.util.find_spec(_NEW_PACKAGE) is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class _AliasLoader(importlib.abc.Loader):
    """Return the already-imported module under the new name."""

    def __init__(self, target):
        self._target = target
        self._real_spec = None

    def create_module(self, spec):
        module = importlib.import_module(self._target)
        self._real_spec = module.__spec__
        return module

    def exec_module(self, module):
        # The import system replaces __spec__ with the alias spec; restore it
        # so the real module keeps its own identity.
        module.__spec__ = self._real_spec


class _AliasFinder(importlib.abc.MetaPathFinder):
    """Resolve src.python.<name> to sandbox_workflow.<name>."""

    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith(_OLD_PREFIX + "."):
            return None
        new_name = _NEW_PACKAGE + fullname[len(_OLD_PREFIX):]
        real_spec = importlib.util.find_spec(new_name)
        if real_spec is None:
            return None
        return importlib.util.spec_from_loader(
            fullname,
            _AliasLoader(new_name),
            is_package=real_spec.submodule_search_locations is not None,
        )


if not any(isinstance(finder, _AliasFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())

# Fail here, with a clear error, if the renamed package cannot be imported.
importlib.import_module(_NEW_PACKAGE)
