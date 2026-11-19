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
import time
from pathlib import Path

from sdr.src.satdat.data import GPS_GP_DATA
from sdr.src.satdat.skyfield import (get_current_location_data, get_gnss_above,
                                     get_gnss_data)

logger = logging.getLogger(__name__)

# How long the thread sleeps between looking at the clock. The refresh period
# itself is tunable while the receiver runs, so the wait cannot simply be
# that period: shortening it from a minute to a second would otherwise take
# a minute to come into effect. Waking this often instead costs one timer
# per quarter second and bounds how long a change takes to apply, which is
# also why the period cannot be set finer than this.
WAIT_SLICE_S = 0.25


class VisibleSatellites:
    """
    The visible set, refreshed on a background thread.

    Readers call prns() or snapshot(); the refresh replaces the whole tuple
    under the lock rather than mutating it, so a reader always sees one
    complete refresh and never a set half-way through being rebuilt.
    """

    def __init__(self, gps_data, lat, lon, alt, tuning):
        self._gps_data = gps_data
        self._observer = (lat, lon, alt)

        # The elevation mask and the refresh period are read from here on
        # every refresh rather than copied once, so the dashboard can change
        # them while the receiver runs. Pulled, like the acquisition loop
        # pulls its own parameters: there is one copy of these values and the
        # thread that owns the sky reads it at the rate that suits the sky.
        self._tuning = tuning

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
            # The thread never waits longer than a slice, so it notices the
            # stop within one whatever the refresh period is set to.
            self._thread.join(timeout=WAIT_SLICE_S * 4)

    def prns(self):
        """The PRNs above the horizon as of the last refresh."""
        return tuple(sat["prn"] for sat in self.snapshot())

    def snapshot(self):
        """The visible satellites, each with its azimuth and altitude."""
        with self._lock:
            return self._visible

    def _loop(self):
        # __init__ has already refreshed once, so the clock starts from now.
        last = time.monotonic()

        while not self._stop.wait(WAIT_SLICE_S):
            # Read every slice rather than once: a period shortened from a
            # minute to a second has to take effect within a second, not
            # after the minute already being waited out.
            period_s = self._tuning.snapshot()["REFRESH-PERIOD-S"]
            if time.monotonic() - last < period_s:
                continue

            last = time.monotonic()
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
        min_elevation = self._tuning.snapshot()["MIN-ELEVATION-DEG"]
        visible = get_gnss_above(self._gps_data, lat, lon, alt,
                                 min_elevation=min_elevation)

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


def track_visible_satellites(gps_data_file: str, tuning) -> VisibleSatellites:
    """
    Read the almanac and the observer position, then start tracking.

    Parameters:
        gps_data_file: where the Celestrak almanac is cached.
        tuning: the config.tuning.ReceiverTuning holding the elevation mask
            and the refresh period. Taken rather than the two values, so
            that changing them on the dashboard reaches the running tracker.

    Returns:
        visible: a started VisibleSatellites. The caller owns it and must
            stop() it.
    """
    Path(gps_data_file).parent.mkdir(parents=True, exist_ok=True)

    gps_data = get_gnss_data(gps_url_almanac=GPS_GP_DATA, file_name=gps_data_file)
    lat, lon, alt = get_current_location_data()

    values = tuning.snapshot()
    logger.info("Observer at lat %.4f, lon %.4f, alt %.0f m: tracking %d GPS "
                "satellites above %.1f deg, refreshed every %.1f s",
                lat, lon, alt, len(gps_data), values["MIN-ELEVATION-DEG"],
                values["REFRESH-PERIOD-S"])

    return VisibleSatellites(gps_data, lat, lon, alt, tuning).start()
