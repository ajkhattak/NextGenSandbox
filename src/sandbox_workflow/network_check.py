"""Check that the data sources of ``--subset`` and ``--forc`` can be reached.

Both steps download data. On HPC systems, compute nodes usually have no
internet access, and without this check every gage would fail on its own,
with an error from deep inside the download code. The check runs once, before
the step starts, and names each source that cannot be reached.

Any HTTP response, even an error status, means the source can be reached; only
a failed connection or a timeout counts as unreachable. Proxy settings in the
environment (``HTTPS_PROXY``) are used. Set ``SANDBOX_SKIP_NETWORK_CHECK=1`` to
skip the check.
"""

from __future__ import annotations

import concurrent.futures
import glob
import os
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from . import datasets

SKIP_ENV = "SANDBOX_SKIP_NETWORK_CHECK"
TIMEOUT_SECONDS = 10

LYNKER_SPATIAL = "https://lynker-spatial.s3.amazonaws.com/"
USGS_WATER_DATA = "https://api.waterdata.usgs.gov/"


def remote_url(location) -> str | None:
    """Return an HTTPS URL to probe for an s3:// or http(s):// location, else None."""
    text = str(location or "").strip()
    if text.startswith("s3://"):
        bucket = text[len("s3://"):].split("/", 1)[0]
        return f"https://{bucket}.s3.amazonaws.com/" if bucket else None
    if text.startswith("/vsis3/"):
        bucket = text[len("/vsis3/"):].split("/", 1)[0]
        return f"https://{bucket}.s3.amazonaws.com/" if bucket else None
    if text.startswith(("https://", "http://")):
        return text
    return None


def _is_true(value) -> bool:
    return value is True or str(value).strip().lower() in {"true", "yes", "1"}


def _forcing_reuses_existing_netcdf(forcings: dict) -> bool:
    # Mirrors Forcing.load_config: a NetCDF file or pattern in
    # forcings.forcing_dir is prepared locally, not downloaded.
    forcing_dir = forcings.get("forcing_dir")
    if not forcing_dir:
        return False
    return Path(str(forcing_dir)).suffix.lower() == ".nc" or glob.has_magic(str(forcing_dir))


def data_sources(config: dict, step: str, sandbox_dir) -> list[tuple[str, str]]:
    """Return (url, what it is used for) for each remote source the step reads."""
    sources: list[tuple[str, str]] = []

    if step == "forc":
        forcings = config.get("forcings") or {}
        if not _forcing_reuses_existing_netcdf(forcings):
            basefile = Path(sandbox_dir) / "configs" / "basefiles" / "config_aorc.yaml"
            aorc_source = (yaml.safe_load(basefile.read_text()) or {}).get("aorc_source")
            url = remote_url(aorc_source)
            if url:
                sources.append((url, f"AORC forcing data ({aorc_source})"))

    elif step == "subset":
        subsetting = config.get("subsetting") or {}
        hydrofabric = subsetting.get("hydrofabric") or {}
        url = remote_url(hydrofabric.get("gpkg_path"))
        if url:
            sources.append((url, "the hydrofabric (subsetting.hydrofabric.gpkg_path)"))
        if datasets.hydrofabric_needs_download(config):
            sources.append(
                (
                    datasets.HYDROFABRIC.url,
                    f"the {datasets.HYDROFABRIC.description}, downloaded once to "
                    f"{datasets.HYDROFABRIC.path().parent}",
                )
            )
        if _is_true(hydrofabric.get("compute_divide_attributes")):
            sources.append(
                (
                    LYNKER_SPATIAL,
                    "divide attributes: DEM, TWI, and model attributes "
                    "(subsetting.hydrofabric.compute_divide_attributes: true)",
                )
            )
            dem_url = remote_url((subsetting.get("dem") or {}).get("input_file"))
            if dem_url:
                sources.append((dem_url, "the DEM (subsetting.dem.input_file)"))
        if not (config.get("general") or {}).get("domain"):
            sources.append(
                (USGS_WATER_DATA, "the USGS lookup of each gage's domain (general.domain is not set)")
            )

    unique: dict[str, str] = {}
    for url, purpose in sources:
        unique.setdefault(url, purpose)
    return list(unique.items())


def unreachable_reason(url: str, timeout: float = TIMEOUT_SECONDS) -> str | None:
    """Return why ``url`` cannot be reached, or None when it answers."""
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            return None
    except urllib.error.HTTPError:
        return None  # the server answered
    except urllib.error.URLError as error:
        return str(error.reason)
    except (OSError, ValueError) as error:  # timeouts, refused connections
        return str(error) or type(error).__name__


def check_data_sources(config: dict, step: str, sandbox_dir) -> str | None:
    """Return an error message when a source the step needs cannot be reached."""
    if os.environ.get(SKIP_ENV, "").strip() not in {"", "0"}:
        return None
    sources = data_sources(config, step, sandbox_dir)
    if not sources:
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(sources)) as executor:
        reasons = list(executor.map(lambda source: unreachable_reason(source[0]), sources))

    failed = [
        f"  - {purpose}: {url} ({reason})"
        for (url, purpose), reason in zip(sources, reasons)
        if reason is not None
    ]
    if not failed:
        return None
    return "\n".join(
        [
            f"ERROR: sandbox --{step} downloads data, but this computer cannot reach:",
            *failed,
            "HPC compute nodes usually have no internet access. Run this step on an",
            "interactive or login node. If this computer reaches the data another way",
            f"that this check does not use, set {SKIP_ENV}=1 to skip the check.",
        ]
    )
