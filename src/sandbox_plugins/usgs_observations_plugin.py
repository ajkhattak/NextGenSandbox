"""ngen-cal streamflow observations from the USGS Water Data API.

ngen-cal's built-in observation provider downloads USGS streamflow through
hydrotools and the legacy NWIS WaterServices, which USGS decommissions on
February 22, 2027. NextGenSandbox registers this plugin instead when a run has
no local observation files. It downloads the readings from the modernized USGS
Water Data API and averages them over the hour before each simulation step, in
m^3/s, as ``utils/python/download_usgs_streamflow.py`` does. The built-in
provider takes the single reading nearest each step instead.

When a gage reports discharge in more than one time series, the shared client
uses the series USGS marks as primary and never mixes measurements from
different series; if it cannot choose, the run stops with the list of series
and how to choose one (see "Gages With Several Discharge Series" in
docs/observations.md).

The API limits requests per IP address per hour. Set ``API_USGS_PAT`` to a free
key from https://api.waterdata.usgs.gov/signup/ for a higher limit. For many
gages, download observations once with
``utils/python/download_usgs_streamflow.py`` and configure them in the
``observations`` block instead.
"""

from __future__ import annotations

import typing

import pandas as pd
from ngen.cal import hookimpl

if typing.TYPE_CHECKING:
    from datetime import datetime

    from hypy.nexus import Nexus


class UsgsWaterDataObservations:
    CFS_TO_CMS = 0.028316847
    """ft**3/s to m**3/s"""

    def __init__(self, service_factory=None) -> None:
        self._service_factory = service_factory

    def _service(self):
        if self._service_factory is not None:
            return self._service_factory()
        from sandbox_workflow.usgs_waterdata import USGSWaterDataService

        return USGSWaterDataService()

    # Default priority: ahead of ngen-cal's built-in provider (trylast) and
    # behind local observation files (tryfirst).
    @hookimpl
    def ngen_cal_model_observations(
        self,
        nexus: Nexus,
        start_time: datetime,
        end_time: datetime,
        simulation_interval: pd.Timedelta,
    ) -> pd.Series | None:
        location = getattr(nexus, "_hydro_location", None)
        station_id = getattr(location, "station_id", None)
        if not station_id:
            # Not a USGS gage; let another provider answer.
            return None

        try:
            # The first step's average needs the readings of the interval before it.
            observations = self._service().get(
                sites=str(station_id),
                startDT=start_time - simulation_interval,
                endDT=end_time,
            )
        except Exception as error:
            from sandbox_workflow.usgs_waterdata import (
                SeriesSelectionError,
                access_guidance,
            )

            if isinstance(error, SeriesSelectionError):
                raise RuntimeError(
                    f"{error}\nTo choose one, download this gage's observations once, "
                    "naming the series, and configure the file in the observations block:\n"
                    "  python utils/python/download_usgs_streamflow.py "
                    f"--gages {station_id} --time-series-id <ID> \\\n"
                    f'    --start "{start_time}" --end "{end_time}" --output-dir <folder>\n'
                    'See "Gages With Several Discharge Series" in docs/observations.md.'
                ) from error

            message = (
                "failed to retrieve observations from the USGS Water Data API "
                f"for usgs gage: {station_id}"
            )
            guidance = access_guidance(error)
            if guidance is not None:
                message += (
                    f"\n{guidance}\nFor calibration across many gages, download "
                    "observations once with utils/python/download_usgs_streamflow.py "
                    "and configure them in the observations block."
                )
            raise RuntimeError(message) from error

        if observations.empty:
            raise RuntimeError(
                f"the USGS Water Data API returned no streamflow for usgs gage: {station_id} "
                f"between {start_time} and {end_time}"
            )

        from sandbox_workflow.usgs_waterdata import interval_average

        series = interval_average(observations, start_time, end_time, simulation_interval)
        series = series * self.CFS_TO_CMS
        return series.rename("obs_flow")
