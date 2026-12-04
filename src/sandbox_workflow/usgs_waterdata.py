"""USGS continuous (instantaneous) values from the USGS Water Data API.

Shared by ``utils/python/download_usgs_streamflow.py`` and the
``ngen_cal_plugins.usgs_observations_plugin`` ngen-cal plugin. It replaces the legacy NWIS
WaterServices instantaneous-values service, which USGS decommissions on
February 22, 2027.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd

SIGNUP_URL = "https://api.waterdata.usgs.gov/signup/"
API_KEY_SETUP = (
    "Each user needs their own free USGS API key:\n"
    f"  1. Register at {SIGNUP_URL}\n"
    "  2. Add this line to sandbox_settings.sh in the NextGenSandbox folder:\n"
    '       export API_USGS_PAT="your-key"\n'
    "  3. Run: source ./sandbox_activate.sh"
)


class USGSWaterDataService:
    """Client for USGS continuous (instantaneous) values from the Water Data API.

    Uses the modernized USGS Water Data API (api.waterdata.usgs.gov) through
    ``dataretrieval.waterdata.get_continuous``. It replaces the legacy
    WaterServices instantaneous-values service, which USGS decommissions on
    February 22, 2027.

    The API limits requests per IP address per hour. Set the environment
    variable ``API_USGS_PAT`` to a free key from
    https://api.waterdata.usgs.gov/signup/ for a higher limit.
    """

    # The API serves at most three years per request; one-year windows keep
    # each request well inside that limit.
    WINDOW = pd.DateOffset(years=1)
    PROPERTIES = (
        "monitoring_location_id",
        "time_series_id",
        "time",
        "value",
        "unit_of_measure",
    )
    CFS_UNITS = {"ft^3/s", "ft3/s", "cfs"}
    # Legacy NWIS no-data marker; never a valid streamflow.
    NO_DATA_VALUES = (-999999.0,)

    def __init__(self, fetch=None):
        self._fetch = fetch or self._fetch_continuous

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    @staticmethod
    def _fetch_continuous(**query) -> pd.DataFrame:
        from dataretrieval import waterdata

        dataframe, _metadata = waterdata.get_continuous(**query)
        return dataframe

    def get(
        self,
        *,
        sites: str,
        startDT: str,
        endDT: str,
        parameterCd: str = "00060",
    ) -> pd.DataFrame:
        start_time = self._parse_request_time(startDT, "startDT")
        end_time = self._parse_request_time(endDT, "endDT")
        if end_time < start_time:
            raise ValueError("USGS request endDT must not be before startDT")

        site = str(sites).strip()
        location = site if site.upper().startswith("USGS-") else f"USGS-{site}"
        frames = []
        for window_start, window_end in self._windows(start_time, end_time):
            frame = self._fetch(
                monitoring_location_id=location,
                parameter_code=parameterCd,
                time=(
                    f"{window_start:%Y-%m-%dT%H:%M:%SZ}/"
                    f"{window_end:%Y-%m-%dT%H:%M:%SZ}"
                ),
                properties=list(self.PROPERTIES),
            )
            if frame is not None and not frame.empty:
                frames.append(frame)
        return self._to_observations(frames, site)

    @classmethod
    def _windows(cls, start: pd.Timestamp, end: pd.Timestamp):
        """Split [start, end] into consecutive windows of at most one year."""
        window_start = start
        while True:
            window_end = min(window_start + cls.WINDOW, end)
            yield window_start, window_end
            if window_end >= end:
                return
            window_start = window_end

    @classmethod
    def _to_observations(cls, frames: list[pd.DataFrame], site: str) -> pd.DataFrame:
        columns = [
            "value_time",
            "value",
            "usgs_site_code",
            "measurement_unit",
            "series",
        ]
        if not frames:
            return pd.DataFrame(columns=columns)

        data = pd.concat(frames, ignore_index=True)
        missing = {"time", "value"} - set(data.columns)
        if missing:
            raise ValueError(
                "USGS continuous response for gage "
                f"{site} lacks column(s): {', '.join(sorted(missing))}"
            )
        if "time_series_id" not in data.columns:
            data["time_series_id"] = ""
        if "unit_of_measure" not in data.columns:
            data["unit_of_measure"] = ""

        units = {str(unit) for unit in data["unit_of_measure"].dropna().unique()}
        unexpected = units - cls.CFS_UNITS - {""}
        if unexpected:
            raise ValueError(
                f"USGS streamflow for gage {site} is in {', '.join(sorted(unexpected))}; "
                "expected ft^3/s"
            )

        # Adjacent windows share their boundary time; keep one row per series.
        data = data.drop_duplicates(subset=["time_series_id", "time"])
        series_ids = {series: index for index, series in enumerate(dict.fromkeys(data["time_series_id"]))}
        observations = pd.DataFrame(
            {
                "value_time": pd.to_datetime(data["time"], utc=True).dt.tz_localize(None),
                "value": pd.to_numeric(data["value"], errors="coerce"),
                "usgs_site_code": site,
                "measurement_unit": data["unit_of_measure"].fillna("").astype(str),
                "series": data["time_series_id"].map(series_ids),
            },
            columns=columns,
        )
        observations.loc[observations["value"].isin(cls.NO_DATA_VALUES), "value"] = np.nan
        return observations.sort_values("value_time", ignore_index=True)

    @staticmethod
    def _parse_request_time(value: str, name: str) -> pd.Timestamp:
        """Return a UTC timestamp for a request bound."""
        try:
            timestamp = pd.Timestamp(value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"USGS request {name} is not a valid timestamp: {value!r}") from error

        if pd.isna(timestamp):
            raise ValueError(f"USGS request {name} is not a valid timestamp: {value!r}")
        if timestamp.tzinfo is None:
            return timestamp.tz_localize("UTC")
        return timestamp.tz_convert("UTC")


def _error_chain(error: BaseException):
    seen = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def access_problem(error: BaseException) -> str | None:
    """Classify a USGS API failure as ``"rate_limited"``, ``"forbidden"`` or None."""
    for current in _error_chain(error):
        status = getattr(current, "status_code", None)
        text = str(current)
        if (
            type(current).__name__ in {"QuotaExhausted", "RateLimited"}
            or status == 429
            or text.startswith("429")
        ):
            return "rate_limited"
        if status in (401, 403) or text.startswith(("401", "403")):
            return "forbidden"
    return None


def is_rate_limited(error: BaseException) -> bool:
    """Return True when a dataretrieval error comes from the hourly request limit."""
    return access_problem(error) == "rate_limited"


def access_guidance(error: BaseException, api_key: str | None = None) -> str | None:
    """Explain a USGS API key or request-limit failure, or return None.

    ``api_key`` defaults to the ``API_USGS_PAT`` environment variable.
    """
    problem = access_problem(error)
    if problem is None:
        return None
    if api_key is None:
        api_key = os.environ.get("API_USGS_PAT", "")
    has_key = bool(api_key.strip())
    if problem == "rate_limited" and not has_key:
        return (
            "USGS refused the request: the hourly limit for requests without an "
            "API key was reached (no key is set in API_USGS_PAT).\n" + API_KEY_SETUP
        )
    if problem == "rate_limited":
        return (
            "USGS refused the request: the hourly limit for your API key "
            "(API_USGS_PAT, 1,000 requests per hour) was reached. Wait for the "
            "limit to reset, at most an hour."
        )
    if not has_key:
        return (
            "USGS denied the request, and no API key is set in API_USGS_PAT.\n"
            + API_KEY_SETUP
        )
    return (
        "USGS refused the API key in API_USGS_PAT: it may be mistyped, expired, "
        "or revoked. Check the value in sandbox_settings.sh, or register a new key "
        f"at {SIGNUP_URL}, then run: source ./sandbox_activate.sh"
    )
