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

from ..signal_source.signal_source import SAMPLE_BIN
from .data import GPS_GP_DATA
from .demo_sky import DemoSky
from .skyfield import (get_current_location_data, get_gnss_above,
                       get_gnss_data)

logger = logging.getLogger(__name__)

# How often the visible set is recomputed, when signus.cfg does not say. A
# satellite takes minutes to cross the horizon, so this is far finer than the
# sky needs; it is also pure arithmetic over ~30 orbits with no I/O, so
# matching the scan rate costs nothing and the set can never lag a scan.
REFRESH_PERIOD_S = 1.0


class VisibleSatellites:
    """
    The visible set, refreshed on a background thread.

    Readers call prns() or snapshot(); the refresh replaces the whole tuple
    under the lock rather than mutating it, so a reader always sees one
    complete refresh and never a set half-way through being rebuilt.
    """

    def __init__(self, gps_data, lat, lon, alt, tuning, period_s=REFRESH_PERIOD_S,
                demo_sky=None):
        self._gps_data = gps_data
        self._demo_sky = demo_sky
        # When the replay began, or None while the signal is live.
        self._demo_since = None
        self._observer = (lat, lon, alt)
        self._period_s = period_s

        # The elevation mask is read from here on every refresh rather than
        # copied once, so the dashboard can change it while the receiver
        # runs. Pulled, like the acquisition loop pulls its own parameters:
        # there is one copy of it and the thread that owns the sky reads it
        # at the rate that suits the sky. The period itself is not tunable,
        # so it stays an ordinary argument.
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
            self._thread.join(timeout=self._period_s * 2)

    def set_demo(self, demo):
        """
        Say whether the signal is the replayed recording. While it is, the
        sky is the one the recording was made under, starting over each time
        the replay does; otherwise it is the sky of the present.
        """
        if self._demo_sky is None:
            return
        with self._lock:
            if demo and self._demo_since is None:
                self._demo_since = time.monotonic()
            elif not demo:
                self._demo_since = None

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
        min_elevation = self._tuning.snapshot()["MIN-ELEVATION-DEG"]

        with self._lock:
            demo_since = self._demo_since
        if demo_since is None:
            gps_data, at = self._gps_data, None
        else:
            gps_data = self._demo_sky.gps_data
            at = self._demo_sky.time_at(time.monotonic() - demo_since)

        visible = get_gnss_above(gps_data, lat, lon, alt,
                                min_elevation=min_elevation, at=at)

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


def track_visible_satellites(gps_data_file: str, tuning, fs_hz: float,
                            period_s: float = REFRESH_PERIOD_S) -> VisibleSatellites:
    """
    Read the almanac and the observer position, then start tracking.

    Parameters:
        gps_data_file: where the Celestrak almanac is cached.
        tuning: the config.tuning.ReceiverTuning holding the elevation mask.
            Taken rather than the value, so that changing the mask on the
            dashboard reaches the running tracker.
        fs_hz: sampling frequency of the recording the receiver replays,
            which sets how long the replay (and so its sky) lasts.
        period_s: how often the visible set is recomputed. Fixed for the
            run, from signus.cfg.

    Returns:
        visible: a started VisibleSatellites. The caller owns it and must
            stop() it.
    """
    Path(gps_data_file).parent.mkdir(parents=True, exist_ok=True)

    gps_data = get_gnss_data(gps_url_almanac=GPS_GP_DATA, file_name=gps_data_file)
    lat, lon, alt = get_current_location_data()

    logger.info("Observer at lat %.4f, lon %.4f, alt %.0f m: tracking %d GPS "
                "satellites above %.1f deg, refreshed every %.1f s",
                lat, lon, alt, len(gps_data),
                tuning.snapshot()["MIN-ELEVATION-DEG"], period_s)

    return VisibleSatellites(gps_data, lat, lon, alt, tuning, period_s=period_s,
                            demo_sky=DemoSky.for_recording(SAMPLE_BIN, fs_hz)).start()
