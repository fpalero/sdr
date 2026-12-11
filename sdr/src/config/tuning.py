"""
The receiver parameters the dashboard can change while it runs.

signus.cfg is read once, at startup, which makes every setting a decision
taken before the first sample arrived. These seven are the ones worth
revisiting with the sky on screen: how long the receiver integrates, how
wide and how finely it searches in Doppler, how strict detection is, and
which satellites it bothers to look for. Whether anything is found at all
depends on them, and the only way to tell a badly-sized search from an empty
sky is to change one and look again. Settings that change none of that stay
in the file.

So they live here rather than frozen into the params dict, behind the same
bargain VisibleSatellites already made with its own thread: a writer (the
control API) replaces the whole set under a lock, and the readers take a
snapshot without having to know a thread writes it.

Every consumer pulls, and each at its own rate. The acquisition loop takes a
snapshot once per scan, so a change landing mid-scan cannot produce a record
whose satellites were searched with different grids, integrated for
different lengths, or compared against different thresholds. The satellite
tracker reads its two on its own timer. Nothing is pushed, so there is one
copy of these values and no question of which is authoritative.

Validation lives here too, for the same reason: the API is a trust boundary,
and what makes a value acceptable is a fact about the signal processing, not
about HTTP. Several of the rules are not ranges but relations -- between the
integration length and the size of a captured block, between the code period
and the coherent integration time -- and a request that breaks one is
refused whole rather than applied in part.

Nothing here is written back to signus.cfg. The file stays the boot-time
default and a live change lasts as long as the process, which keeps the
configuration reproducible from the file alone and makes restarting the way
back to a known state after an experiment.
"""
import logging
import math
import threading
from dataclasses import dataclass
from types import MappingProxyType

from ..services.process_sat.acq.acq import compute_doppler_grid
from ..services.process_sat.codes.gps_code import GPS_CA_CHIP_RATE_HZ, GPS_CA_CODE_CHIPS

logger = logging.getLogger(__name__)

# Period of the GPS L1 C/A code: 1023 chips at 1.023 MHz, so exactly 1 ms.
# Derived rather than written down, so it cannot disagree with the code the
# replicas are actually built from.
CODE_PERIOD_S = GPS_CA_CODE_CHIPS / GPS_CA_CHIP_RATE_HZ

# Longest coherent integration offered. The navigation message runs at 50
# bps, so the carrier's sign can flip every 20 ms, and the receiver does not
# yet know where those boundaries are: an integration long enough to span one
# accumulates the second half against the first and cancels the correlation
# it was supposed to strengthen. Half a bit period is the usual limit for
# acquisition without bit synchronisation, and is where the gain from a
# longer coherent integration stops being reliable.
MAX_COH_TIME_S = 0.010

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
    # int for the parameters the DSP counts with rather than measures with:
    # N-NONCOH indexes a range() of sample blocks, and a float there is a
    # TypeError on the first scan rather than a slightly wrong dwell.
    cast: type = float
    # Zero is a meaningful elevation mask -- it is the whole sky above the
    # horizon, and the default -- but a zero integration time or bin size is
    # not a setting, it is a division by zero.
    low_inclusive: bool = False
    # PFA is a probability: 1 is not a false-alarm rate, it is "detect
    # everything". Every other parameter may sit on its upper bound.
    high_inclusive: bool = True

    def check(self, key, value):
        """The value, cast and in range, or ValueError naming the key."""
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError("%s: expected a number, got %r" % (key, value)) from None

        # NaN fails every comparison below, so it would pass a range check
        # written as "not (low < value)". Rejected explicitly instead.
        if not math.isfinite(value):
            raise ValueError("%s: expected a finite number, got %r" % (key, value))

        if self.cast is int:
            if value != int(value):
                raise ValueError("%s: expected a whole number, got %g"
                                 % (key, value))
            value = int(value)

        too_low = value < self.low if self.low_inclusive else value <= self.low
        too_high = value > self.high if self.high_inclusive else value >= self.high
        if too_low or too_high:
            raise ValueError(
                "%s: %g is outside %s%g, %g%s" % (
                    key, value,
                    "[" if self.low_inclusive else "(", self.low, self.high,
                    "]" if self.high_inclusive else ")"))

        return value


# The parameters that can be changed at run time, and nothing else. The keys
# are the params-dict keys the DSP already uses, so a snapshot can be merged
# straight into params; cfg_key is where each one's boot value comes from.
TUNABLE = {
    # How long the receiver integrates. Coherently first, which is where the
    # processing gain comes from, then by adding the magnitudes of several
    # coherent blocks, which survives the unknown data bits at the cost of
    # squaring the noise with the signal.
    "COH-TIME-S": _Bounds("ACQ_GPS_COH_TIME_S", 0.0, MAX_COH_TIME_S, units="s"),
    "N-NONCOH": _Bounds("ACQ_GPS_N_NONCOH", 0, 1000, cast=int),

    # Where it looks in Doppler, and how finely.
    "DOPPLER-MAX-HZ": _Bounds("ACQ_GPS_DOPPLER_MAX_HZ", 0.0,
                              DOPPLER_MAX_LIMIT_HZ, units="Hz"),
    "DOPPLER-STEP-HZ": _Bounds("ACQ_GPS_DOPPLER_STEP_HZ", 0.0,
                               DOPPLER_MAX_LIMIT_HZ, units="Hz"),
    "FINE-DOPPLER-STEP-HZ": _Bounds("ACQ_GPS_FINE_DOPPLER_STEP_HZ", 0.0,
                                    DOPPLER_MAX_LIMIT_HZ, units="Hz"),

    # How sure it has to be before it calls something a satellite.
    "PFA": _Bounds("ACQ_GPS_PFA", 0.0, 1.0, high_inclusive=False),

    # Which satellites it looks for. Read by the tracker thread rather than
    # the acquisition loop; 90 degrees is zenith, so a mask may approach it
    # but never reach it.
    #
    # How often the tracker reconsiders is not here: SKY_REFRESH_PERIOD_S is
    # read from signus.cfg and fixed for the run. It changes how current the
    # sky is, not which satellites are searched or how, so there is nothing
    # to see by moving it, and leaving it out keeps the tracker's timer a
    # constant rather than something that can change under a running wait.
    "MIN-ELEVATION-DEG": _Bounds("SKY_MIN_ELEVATION_DEG", 0.0, 90.0,
                                 units="deg", low_inclusive=True,
                                 high_inclusive=False),
}


def coherent_samples(values, fs_hz):
    """Samples in one coherent integration."""
    return int(round(values["COH-TIME-S"] * fs_hz))


def dwell_s(values):
    """
    Total time integrated per scan.

    The number that decides whether a weak satellite is found: coherent
    integration buys signal-to-noise proportionally, the non-coherent sum
    roughly as 5*log10(N) on top.
    """
    return values["N-NONCOH"] * values["COH-TIME-S"]


def doppler_bins(values):
    """
    How many Doppler bins a coarse search with these values would have.

    Computed with the grid the search itself builds, rather than by
    repeating its arithmetic here, so the number quoted to the dashboard and
    the number of correlations actually performed cannot drift apart.
    """
    return int(compute_doppler_grid(values["DOPPLER-MAX-HZ"],
                                    values["DOPPLER-STEP-HZ"]).size)


def validate(values, fs_hz, block_samples):
    """
    Check a complete set of tunable values against the fixed configuration.

    Parameters:
        values: dict of every key in TUNABLE
        fs_hz: sampling rate, which turns an integration time into a number
            of samples
        block_samples: samples in one block published by the capture stage,
            which is all a scan has to integrate over

    Returns:
        checked: dict of the same keys, cast to the type the DSP expects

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

    # The code repeats every millisecond and the replica is built by tiling
    # it, so an integration that ends part-way through a period correlates
    # the block against a replica that does not line up with it, and the
    # circular correlation wraps the tail onto the head. Only whole code
    # periods integrate coherently.
    periods = checked["COH-TIME-S"] / CODE_PERIOD_S
    if abs(periods - round(periods)) > 1e-6:
        raise ValueError(
            "COH-TIME-S: %g s is %.3f code periods; it has to be a whole "
            "number of the %g ms C/A code period"
            % (checked["COH-TIME-S"], periods, CODE_PERIOD_S * 1e3))

    # The replica is an integer number of samples, and the FFT correlation
    # needs the block and the replica to be the same length. At a sampling
    # rate that does not divide evenly into the integration time there is no
    # such length.
    exact_samples = checked["COH-TIME-S"] * fs_hz
    if abs(exact_samples - round(exact_samples)) > 1e-6:
        raise ValueError(
            "COH-TIME-S: %g s at %g Hz is %.3f samples, not a whole number"
            % (checked["COH-TIME-S"], fs_hz, exact_samples))

    # The coarse search removes each carrier by shifting the spectrum of the
    # block, which moves it by whole FFT bins, and a bin of a coherent
    # integration is 1/COH-TIME-S wide. A step that is not a whole number of
    # bins would search the wrong frequencies instead of failing, and it is
    # the integration time that decides which steps are whole: 500 Hz is two
    # bins at 2 ms and half a bin at 1 ms, so it is checked on the merged set.
    fft_bin_hz = 1.0 / checked["COH-TIME-S"]
    bins_per_step = checked["DOPPLER-STEP-HZ"] / fft_bin_hz
    if abs(bins_per_step - round(bins_per_step)) > 1e-6:
        raise ValueError(
            "DOPPLER-STEP-HZ: %g Hz is not a multiple of the %g Hz FFT bin "
            "(1 / COH-TIME-S): the coarse search shifts the spectrum by "
            "whole bins. Use %g Hz or a multiple of it."
            % (checked["DOPPLER-STEP-HZ"], fft_bin_hz, fft_bin_hz))

    # The decisive one. A scan integrates over a single captured block, so
    # asking for a longer dwell than the block holds does not slow the
    # receiver down -- it stops it: every scan finds the block short, warns,
    # and skips, so the receiver goes quiet while looking like it is running.
    n_samples = coherent_samples(checked, fs_hz)
    n_needed = checked["N-NONCOH"] * n_samples
    if n_needed > block_samples:
        raise ValueError(
            "N-NONCOH %d x COH-TIME-S %g s is %d samples, more than the %d a "
            "captured block holds (%.3f s at %g Hz). The longest dwell this "
            "block allows is %.0f ms."
            % (checked["N-NONCOH"], checked["COH-TIME-S"], n_needed,
               block_samples, block_samples / fs_hz, fs_hz,
               (block_samples // n_samples) * checked["COH-TIME-S"] * 1e3))

    return checked


def limits(fs_hz, block_samples):
    """The tunable parameters and their ranges, for a client building controls."""
    return {
        key: {
            "cfg_key": bounds.cfg_key,
            "low": bounds.low,
            "high": bounds.high,
            "low_inclusive": bounds.low_inclusive,
            "high_inclusive": bounds.high_inclusive,
            "integer": bounds.cast is int,
            "units": bounds.units,
        }
        for key, bounds in TUNABLE.items()
    }


class ReceiverTuning:
    """
    The tunable parameters, readable while another thread writes.

    update() validates and replaces the whole mapping under the lock rather
    than assigning into it, so a reader always sees one complete set of
    values and never a half-applied request -- the grid, the dwell and the
    threshold a scan used always belong together.

    Holds the fixed configuration the relations are checked against (the
    sampling rate and the size of a captured block) because a value is not
    acceptable on its own: 10 ms of coherent integration is fine at one
    sampling rate and not a whole number of samples at another.
    """

    def __init__(self, values, fs_hz, block_samples):
        self._fs_hz = float(fs_hz)
        self._block_samples = int(block_samples)
        self._lock = threading.Lock()
        self._values = MappingProxyType(
            validate(values, self._fs_hz, self._block_samples))

    @classmethod
    def from_params(cls, params, block_samples):
        """
        Seed from the params dict load_config() built from signus.cfg.

        The file is the boot-time default, so a receiver started with no
        dashboard attached behaves exactly as it did before this existed.
        """
        return cls({key: params[key] for key in TUNABLE},
                   fs_hz=params["RAW-FS-HZ"], block_samples=block_samples)

    def snapshot(self):
        """
        The current values, as one coherent set.

        Read once per scan by the acquisition loop, not once per PRN: every
        satellite in a scan record has to have been searched the same way.
        """
        with self._lock:
            return self._values

    def state(self):
        """
        The values, their limits, and what they add up to.

        The numbers a client needs to show the consequence of a setting next
        to the setting: four parameters and a false-alarm rate do not say how
        long a scan integrates or how many correlations it costs.
        """
        values = self.snapshot()

        return {
            "values": dict(values),
            "limits": limits(self._fs_hz, self._block_samples),
            "doppler_bins": doppler_bins(values),
            "dwell_s": dwell_s(values),
            "block_samples": self._block_samples,
            "fs_hz": self._fs_hz,
        }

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
            ValueError: if any key is unknown, any value out of range, or the
                result breaks one of the relations between them. The stored
                set is left untouched -- a rejected request changes nothing
                rather than applying the half of it that parsed.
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
            merged = MappingProxyType(validate({**previous, **changes},
                                               self._fs_hz,
                                               self._block_samples))
            self._values = merged

        moved = {key: value for key, value in merged.items()
                 if value != previous[key]}
        if moved:
            logger.info("Receiver tuning changed: %s (dwell %.0f ms, %d "
                        "Doppler bins)",
                        ", ".join("%s %g -> %g" % (key, previous[key], value)
                                  for key, value in sorted(moved.items())),
                        dwell_s(merged) * 1e3, doppler_bins(merged))

        return merged
