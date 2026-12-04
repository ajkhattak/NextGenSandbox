"""USGS continuous (instantaneous) values from the USGS Water Data API.

Shared by ``utils/python/download_usgs_streamflow.py`` and the
``ngen_cal_plugins.usgs_observations_plugin`` ngen-cal plugin. It replaces the legacy NWIS
WaterServices instantaneous-values service, which USGS decommissions on
February 22, 2027.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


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


def is_rate_limited(error: BaseException) -> bool:
    """Return True when a dataretrieval error comes from the hourly request limit."""
    seen = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if type(current).__name__ in {"QuotaExhausted", "RateLimited"} or "429" in str(current):
            return True
        current = current.__cause__ or current.__context__
    return False
