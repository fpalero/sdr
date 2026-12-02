"""
The sky the recording was made under.

While the receiver replays its recording, the satellites above the horizon
have to be those of the day it was recorded, not of today: the signal holds
the ones that were up then, and today's almanac propagated to today would
look for a different set. So the replay carries its own almanac, a copy of
the one in use when the recording was made, and its own clock, which starts
at the moment of the recording and runs through it as the replay does.

Both are named after the recording: iq_signal_DD_MM_YYYY_HHMM.bin is
recorded at that date and time, and iq_signal_DD_MM_YYYY_HHMM.tle is the
almanac. A newer almanac, downloaded later, would put the satellites where
they are today and no longer where the recording found them.
"""
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skyfield.api import load

from .skyfield import read_gnss_file

logger = logging.getLogger(__name__)

COMPLEX64_BYTES = 8

# The file name carries local time, and the recording was made at UTC+1 (CET).
# A fixed offset rather than a time zone name, which would need the zone
# database installed wherever the receiver runs.
RECORDING_UTC_OFFSET = timedelta(hours=1)

_NAME = re.compile(r"(\d{2})_(\d{2})_(\d{4})_(\d{2})(\d{2})")


def recorded_at(recording: Path) -> datetime:
    """When a recording was made, from the date and time in its name."""
    match = _NAME.search(recording.stem)
    if match is None:
        raise ValueError(f"{recording.name} has no DD_MM_YYYY_HHMM date in its name")

    day, month, year, hour, minute = map(int, match.groups())
    return datetime(year, month, day, hour, minute,
                    tzinfo=timezone(RECORDING_UTC_OFFSET))


@dataclass(frozen=True)
class DemoSky:
    """The almanac of a recording and the moment it starts at."""
    gps_data: list
    started_at: datetime
    duration_s: float

    @classmethod
    def for_recording(cls, recording: Path, fs_hz: float):
        """
        The sky of a recording, or None when it cannot be known (no almanac
        beside it, or no date in its name): the replay then shows the sky of
        the present, as it did before this existed.
        """
        almanac = recording.with_suffix(".tle")
        try:
            return cls(gps_data=read_gnss_file(str(almanac)),
                       started_at=recorded_at(recording),
                       duration_s=recording.stat().st_size / COMPLEX64_BYTES / fs_hz)
        except (OSError, ValueError) as e:
            logger.warning("No sky for the replayed recording (%s): "
                           "its satellites will be those of today.", e)
            return None

    def time_at(self, elapsed_s: float):
        """The skyfield Time, `elapsed_s` into the replay, which loops."""
        offset = timedelta(seconds=elapsed_s % self.duration_s)
        return load.timescale().from_datetime(self.started_at + offset)
