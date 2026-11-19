"""
The GPS satellites currently above the horizon.

The sky turns, so a list computed once at startup goes wrong within
minutes: acquisition keeps correlating against satellites that have set and
never looks for the ones that have risen. This keeps that list current by
re-propagating the orbits on a timer, and hands the acquisition loop a
snapshot it can read without having to know a thread writes it.

Only the propagation repeats. The TLEs stay valid for days and the receiver
does not move, so the almanac and the observer position are read once, at
construction: the position lookup alone is two HTTP calls to public
services, which at this rate would be a request flood, and would make the
receiver depend on the network staying up to keep acquiring.
"""
import logging
import threading
from pathlib import Path

from sdr.src.satdat.data import GPS_GP_DATA
from sdr.src.satdat.skyfield import (get_current_location_data, get_gnss_above,
                                     get_gnss_data)

logger = logging.getLogger(__name__)

# How often the visible set is recomputed. A satellite takes minutes to
# cross the horizon, so this is far finer than the sky needs; it is also
# pure arithmetic over ~30 orbits with no I/O, so matching the scan rate
# costs nothing and the set can never lag a scan.
REFRESH_PERIOD_S = 1.0


class VisibleSatellites:
    """
    The visible set, refreshed on a background thread.

    Readers call prns() or snapshot(); the refresh replaces the whole tuple
    under the lock rather than mutating it, so a reader always sees one
    complete refresh and never a set half-way through being rebuilt.
    """

    def __init__(self, gps_data, lat, lon, alt, min_elevation=0.0,
                 period_s=REFRESH_PERIOD_S):
        self._gps_data = gps_data
        self._observer = (lat, lon, alt)
        self._min_elevation = min_elevation
        self._period_s = period_s

        self._lock = threading.Lock()
        self._visible = ()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop,
                                        name="visible-satellites", daemon=True)

        # Once synchronously, so the first scan already has a real set to
        # work with and a broken almanac shows up at startup instead of as
        # an acquisition that quietly never finds anything.
        self._refresh()

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=self._period_s * 2)

    def prns(self):
        """The PRNs above the horizon as of the last refresh."""
        return tuple(sat["prn"] for sat in self.snapshot())

    def snapshot(self):
        """The visible satellites, each with its azimuth and altitude."""
        with self._lock:
            return self._visible

    def _loop(self):
        while not self._stop.wait(self._period_s):
            try:
                self._refresh()
            except Exception:
                # Keep the last good set rather than let the thread die: a
                # sky a few seconds old is still usable, no sky at all
                # stops acquisition outright.
                logger.exception("Refreshing the visible satellites failed; "
                                 "keeping the previous set.")

    def _refresh(self):
        lat, lon, alt = self._observer
        visible = get_gnss_above(self._gps_data, lat, lon, alt,
                                 min_elevation=self._min_elevation)

        # A satellite whose TLE name carries no PRN cannot be correlated
        # against, so it is dropped here instead of by every reader.
        visible = tuple(sat for sat in visible if sat["prn"] > 0)

        with self._lock:
            previous = {sat["prn"] for sat in self._visible}
            self._visible = visible

        current = {sat["prn"] for sat in visible}
        if current != previous:
            logger.info("Visible GPS PRNs %s (risen %s, set %s)",
                        sorted(current), sorted(current - previous),
                        sorted(previous - current))


def track_visible_satellites(gps_data_file: str, min_elevation: float = 0.0,
                             period_s: float = REFRESH_PERIOD_S) -> VisibleSatellites:
    """
    Read the almanac and the observer position, then start tracking.

    Parameters:
        gps_data_file: where the Celestrak almanac is cached.
        min_elevation: degrees above the horizon a satellite must be to
            count as visible.
        period_s: how often the visible set is recomputed.

    Returns:
        visible: a started VisibleSatellites. The caller owns it and must
            stop() it.
    """
    Path(gps_data_file).parent.mkdir(parents=True, exist_ok=True)

    gps_data = get_gnss_data(gps_url_almanac=GPS_GP_DATA, file_name=gps_data_file)
    lat, lon, alt = get_current_location_data()

    logger.info("Observer at lat %.4f, lon %.4f, alt %.0f m: tracking %d GPS "
                "satellites, refreshed every %.1f s",
                lat, lon, alt, len(gps_data), period_s)

    return VisibleSatellites(gps_data, lat, lon, alt,
                             min_elevation=min_elevation,
                             period_s=period_s).start()
