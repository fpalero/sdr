"""
The acquisition parameters the dashboard can change while the receiver runs.

signus.cfg is read once, at startup, which makes every acquisition setting a
decision taken before the first sample arrives. Four of them are worth
revisiting once the sky is on screen: the extent and the two resolutions of
the Doppler search, and the false-alarm rate. Whether a satellite is found
at all depends on them, and the only way to tell a badly-sized search space
from a genuinely empty sky is to change one and look again.

So they live here rather than frozen into the params dict, behind the same
bargain VisibleSatellites makes: a writer on another thread (the control
API) replaces the whole set under a lock, and the acquisition loop reads a
snapshot without having to know a thread writes it. The loop takes that
snapshot once per scan, so a change landing mid-scan cannot produce a record
whose satellites were searched with different grids or compared against
different thresholds -- the same rule that makes visible.prns() read once per
scan rather than once per PRN.

Nothing here is written back to signus.cfg. The file stays the boot-time
default and a live change lasts as long as the process, which keeps the
receiver's configuration reproducible from the file alone and makes
restarting the way back to a known state after an experiment.
"""
import logging
import math
import threading
from dataclasses import dataclass
from types import MappingProxyType

from sdr.src.acq.acq import compute_doppler_grid

logger = logging.getLogger(__name__)

# Widest Doppler search offered. Real GPS Doppler at L1 reaches about
# ±5 kHz; the dongle's TCXO adds its own offset, ~1.6 kHz per ppm of drift.
# This is generous headroom over both, and exists mainly so a typo cannot
# ask for a search space that takes minutes per scan.
DOPPLER_MAX_LIMIT_HZ = 25_000.0

# Ceiling on the coarse search space. Every Doppler bin costs one FFT
# correlation per non-coherent block per PRN, so bins are the price of a
# scan: max=25 kHz with step=1 Hz is 50001 of them, and the receiver would
# stop publishing scans altogether rather than report that it was busy.
# A cap turns that into a rejected request. 2001 bins is ±25 kHz at 25 Hz,
# finer than acquisition needs on any setting worth using.
MAX_DOPPLER_BINS = 2001


@dataclass(frozen=True)
class _Bounds:
    """What a tunable parameter is called in signus.cfg, and its range."""

    cfg_key: str
    low: float
    high: float
    units: str = ""
    # PFA is a probability: 1 is not a false-alarm rate, it is "detect
    # everything". Every other parameter may sit on its upper bound.
    high_inclusive: bool = True

    def check(self, key, value):
        """The value as a float, or ValueError naming the key and the range."""
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError("%s: expected a number, got %r" % (key, value)) from None

        # NaN fails every comparison below, so it would pass a range check
        # written as "not (low < value)". Rejected explicitly instead.
        if not math.isfinite(value):
            raise ValueError("%s: expected a finite number, got %r" % (key, value))

        if value <= self.low or (value > self.high if self.high_inclusive
                                 else value >= self.high):
            raise ValueError(
                "%s: %g is outside %s%g, %g%s" % (
                    key, value, "(", self.low, self.high,
                    "]" if self.high_inclusive else ")"))

        return value


# The parameters that can be changed at run time, and nothing else. The keys
# are the params-dict keys the DSP already uses, so a snapshot can be merged
# straight into params; cfg_key is where each one's boot value comes from.
#
# Coherent integration time and the non-coherent count are deliberately
# absent: process.processing() sizes its sample blocks and its code-replica
# cache from them once, before the loop, so changing them live would need
# that loop restructured rather than a value swapped.
TUNABLE = {
    "DOPPLER-MAX-HZ": _Bounds("ACQ_GPS_DOPPLER_MAX_HZ", 0.0,
                              DOPPLER_MAX_LIMIT_HZ, units="Hz"),
    "DOPPLER-STEP-HZ": _Bounds("ACQ_GPS_DOPPLER_STEP_HZ", 0.0,
                               DOPPLER_MAX_LIMIT_HZ, units="Hz"),
    "FINE-DOPPLER-STEP-HZ": _Bounds("ACQ_GPS_FINE_DOPPLER_STEP_HZ", 0.0,
                                    DOPPLER_MAX_LIMIT_HZ, units="Hz"),
    "PFA": _Bounds("ACQ_GPS_PFA", 0.0, 1.0, high_inclusive=False),
}


def doppler_bins(values):
    """
    How many Doppler bins a coarse search with these values would have.

    Computed with the grid the search itself builds, rather than by
    repeating its arithmetic here, so the number quoted to the dashboard and
    the number of correlations actually performed cannot drift apart.
    """
    return int(compute_doppler_grid(values["DOPPLER-MAX-HZ"],
                                    values["DOPPLER-STEP-HZ"]).size)


def validate(values):
    """
    Check a complete set of tunable values.

    Parameters:
        values: dict of every key in TUNABLE

    Returns:
        checked: dict of the same keys, as floats

    Raises:
        ValueError: naming the offending key and what was wrong with it.
    """
    unknown = set(values) - set(TUNABLE)
    if unknown:
        raise ValueError("unknown parameter(s): %s. Tunable: %s"
                         % (", ".join(sorted(unknown)), ", ".join(sorted(TUNABLE))))

    missing = set(TUNABLE) - set(values)
    if missing:
        raise ValueError("missing parameter(s): %s" % ", ".join(sorted(missing)))

    checked = {key: TUNABLE[key].check(key, values[key]) for key in TUNABLE}

    # Cross-field rules, checked on the merged set rather than on whatever
    # arrived: a request that only moves DOPPLER-STEP-HZ can still invalidate
    # it against a DOPPLER-MAX-HZ it never mentioned.
    #
    # A step wider than the search is not a smaller search, it is a broken
    # one: compute_doppler_grid rounds max/step to zero bins per side and
    # silently searches 0 Hz only.
    if checked["DOPPLER-STEP-HZ"] > checked["DOPPLER-MAX-HZ"]:
        raise ValueError(
            "DOPPLER-STEP-HZ: %g Hz is wider than the search it divides "
            "(DOPPLER-MAX-HZ %g Hz)"
            % (checked["DOPPLER-STEP-HZ"], checked["DOPPLER-MAX-HZ"]))

    # The fine search sweeps one coarse bin either side of the coarse peak,
    # so a fine step coarser than the coarse step refines nothing.
    if checked["FINE-DOPPLER-STEP-HZ"] > checked["DOPPLER-STEP-HZ"]:
        raise ValueError(
            "FINE-DOPPLER-STEP-HZ: %g Hz is coarser than the bin it refines "
            "(DOPPLER-STEP-HZ %g Hz)"
            % (checked["FINE-DOPPLER-STEP-HZ"], checked["DOPPLER-STEP-HZ"]))

    bins = doppler_bins(checked)
    if bins > MAX_DOPPLER_BINS:
        raise ValueError(
            "DOPPLER-MAX-HZ %g Hz in steps of %g Hz is %d Doppler bins, over "
            "the %d the receiver will search in one scan"
            % (checked["DOPPLER-MAX-HZ"], checked["DOPPLER-STEP-HZ"], bins,
               MAX_DOPPLER_BINS))

    return checked


def limits():
    """The tunable parameters and their ranges, for a client building controls."""
    return {
        key: {
            "cfg_key": bounds.cfg_key,
            "low": bounds.low,
            "high": bounds.high,
            "high_inclusive": bounds.high_inclusive,
            "units": bounds.units,
        }
        for key, bounds in TUNABLE.items()
    }


class AcquisitionTuning:
    """
    The tunable acquisition parameters, readable while another thread writes.

    update() validates and replaces the whole mapping under the lock rather
    than assigning into it, so a reader always sees one complete set of
    values and never a half-applied request -- the grid and the threshold a
    scan used always belong together.
    """

    def __init__(self, values):
        self._lock = threading.Lock()
        self._values = MappingProxyType(validate(values))

    @classmethod
    def from_params(cls, params):
        """
        Seed from the params dict load_config() built from signus.cfg.

        The file is the boot-time default, so a receiver started with no
        dashboard attached behaves exactly as it did before this existed.
        """
        return cls({key: params[key] for key in TUNABLE})

    def snapshot(self):
        """
        The current values, as one coherent set.

        Read once per scan, not once per PRN: every satellite in a scan
        record has to have been searched the same way.
        """
        with self._lock:
            return self._values

    def update(self, changes):
        """
        Apply a partial set of new values.

        Parameters:
            changes: dict of some or all of TUNABLE's keys. Keys left out
                keep their current value, so a dashboard can send only the
                control that moved.

        Returns:
            values: the full set now in force.

        Raises:
            ValueError: if any key is unknown or any value out of range. The
                stored set is left untouched -- a rejected request changes
                nothing rather than applying the half of it that parsed.
        """
        unknown = set(changes) - set(TUNABLE)
        if unknown:
            raise ValueError("unknown parameter(s): %s. Tunable: %s"
                             % (", ".join(sorted(unknown)),
                                ", ".join(sorted(TUNABLE))))

        with self._lock:
            previous = self._values
            # Validated inside the lock: two requests arriving together must
            # not both merge onto the same old values and lose one of the
            # changes, and the cross-field rules only hold if the set they
            # are checked against is the set that gets stored.
            merged = MappingProxyType(validate({**previous, **changes}))
            self._values = merged

        moved = {key: value for key, value in merged.items()
                 if value != previous[key]}
        if moved:
            logger.info("Acquisition tuning changed: %s (%d Doppler bins)",
                        ", ".join("%s %g -> %g" % (key, previous[key], value)
                                  for key, value in sorted(moved.items())),
                        doppler_bins(merged))

        return merged
