"""Shut down pyarrow's S3 support before Python exits.

pyarrow 11 (pinned in the Sandbox environment) starts its bundled AWS S3
client whenever ``pyarrow.fs`` is imported, which pandas does for every
parquet read or write, and never shuts it down. The client is then destroyed
after Python has finished, where it can read freed memory and crash the
process with a segmentation fault (exit code 139) after the work has
succeeded. pyarrow 12 and later register this shutdown themselves.
"""

from __future__ import annotations

import atexit
import sys

_registered = False


def shut_down_pyarrow_s3() -> None:
    """Shut down pyarrow's S3 client if pyarrow 11 or older started it."""
    fs = sys.modules.get("pyarrow.fs")
    if fs is None or hasattr(fs, "ensure_s3_initialized"):
        # pyarrow was never loaded, or it is 12+ and shuts S3 down itself.
        return
    finalize_s3 = getattr(fs, "finalize_s3", None)
    if finalize_s3 is None:
        # This pyarrow was built without S3 support.
        return
    try:
        finalize_s3()
    except Exception:
        pass


def register_pyarrow_s3_shutdown() -> None:
    """Run shut_down_pyarrow_s3 when Python exits (registered only once)."""
    global _registered
    if not _registered:
        atexit.register(shut_down_pyarrow_s3)
        _registered = True
