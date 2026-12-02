from datetime import datetime
from importlib.resources import files
import sys

import numpy as np
import pytz
import zmq

from .acq.acq import acquire_prn, estimate_noise_variance
from .codes.gps_code import compute_gps_ca_code, get_local_code
from ..signal_process.signal_process import PROCESSING_ERROR
from ..streams.streams import create_subscriber, QueueType



def capture_block_samples(params):
    """Samples in one published block: all a single scan has to work with."""
    return int(params["CAPTURE-RATE-HZ"] * params["CAPTURE-BLOCK-S"])


def processing(timeout: int, params: dict, visible, tuning):
    """
    Acquire GPS satellites from the captured stream, yielding one scan
    record per processed block.

    The plottable views of the signal are published by the capture stage,
    at the rate blocks arrive; this only reports acquisition results.

    Parameters:
        visible: a satdat.visible.VisibleSatellites. Read once per scan, so
            each scan searches the sky as it is at that moment rather than
            as it was when the receiver started, and handed to the capture
            stage, which publishes the same sky on the iq stream for the
            skyplot to draw.
        tuning: a config.tuning.ReceiverTuning. Also read once per scan, and
            for the same reason: the dashboard rewrites it underneath, and
            every satellite in a record has to have been integrated for the
            same length, searched over the same Doppler grid and compared
            against the same threshold. The integration length is among the
            parameters it owns, so the block geometry is derived per scan
            rather than fixed for the run.

    Yields:
        scan: dict with the scan timestamp and the satellites acquired
                ("sats", empty when the scan detected nothing).
    """

    # Read from the package, not the working directory, so the banner is
    # there wherever the installed command is run from. Read before the
    # socket exists, so a failure here leaves nothing to clean up.
    print(files(__package__).joinpath("assets/intro.txt").read_text(), end="")

    context = zmq.Context()
    subscriber = create_subscriber(context, QueueType.SIGNAL)

    fs_hz = float(params["RAW-FS-HZ"])
    chip_rate_hz = float(params["CHIP-RATE-HZ"])

    # The replica for a PRN, built the first time that satellite rises and
    # kept afterwards. A cache rather than a table fixed up front, because
    # the set of PRNs to search changes while the receiver runs.
    #
    # A replica is only valid for the integration length it was built for,
    # and that length is now tunable, so the cache records which one it
    # holds and is emptied when that changes. Emptied rather than keyed by
    # length: a replica of the wrong length is never wanted again, and
    # keeping one per length tried would grow the cache every time the
    # dashboard was touched.
    local_codes = {}
    cached_n_samples = None

    def local_code_for(prn, n_samples):
        nonlocal cached_n_samples

        if cached_n_samples != n_samples:
            local_codes.clear()
            cached_n_samples = n_samples

        if prn not in local_codes:
            code = compute_gps_ca_code(prn)
            local_codes[prn] = get_local_code(code, n_samples, fs_hz, chip_rate_hz)
        return local_codes[prn]

    try:
        end_time = datetime.now().timestamp() + timeout if timeout > 0 else float('inf')
        
        while True:
            # Checked on every pass, not after a scan: with the signal stage
            # dead no block ever arrives, and a timeout or a failure that
            # waited for one would never be seen. The stage has already
            # printed what went wrong; this is what stops the run. The
            # capture is a separate service now: if it stops, no block
            # arrives and only the timeout ends the run.
            failures = PROCESSING_ERROR
            if failures:
                raise RuntimeError("signal stage failed: %s" % "; ".join(failures))

            if datetime.now().timestamp() > end_time:
                print("INFO: timeout reached, stopping acquisition.", file=sys.stderr)
                break

            if not subscriber.poll(500):
                continue

            raw = subscriber.recv()
            samples = np.frombuffer(raw, dtype=np.complex64)

            # Read once per scan, and the one place the tunable parameters
            # enter the DSP: the control API rewrites them from its own
            # thread, so they are merged over the fixed configuration once
            # here and everything below sees a single, settled set. A change
            # that lands mid-scan takes effect on the next one.
            scan_params = {**params, **tuning.snapshot()}

            # Derived per scan rather than once, because the integration
            # length is one of the parameters that can change: the samples a
            # coherent integration spans, how many of those are summed
            # non-coherently, and the block the two together need. The store
            # refuses a combination that needs more than a captured block
            # holds, so the warning below is about a short capture, not about
            # a dwell that was set too long.
            n_samples = int(round(scan_params["COH-TIME-S"] * fs_hz))
            n_blocks = scan_params["N-NONCOH"]
            n_needed = n_blocks * n_samples

            if samples.size < n_needed:
                print("WARNING: received %d samples, acquisition needs %d"% (samples.size, n_needed), file=sys.stderr)
                continue

            samples = samples[:n_needed]

            # Remove DC/LO-leakage spike at the centre frequency before
            # correlation: subtract the mean of the block.
            samples = samples - samples.mean()

            # Estimate the noise variance once per scan (reused for all PRNs).
            last_block = samples[(n_blocks - 1) * n_samples:n_blocks * n_samples]
            noise_variance = estimate_noise_variance(last_block, params["FIF-HZ"], params["RAW-FS-HZ"], params["REPLICA-RATE-HZ"])

            # Read once per scan, not once per PRN: the tracker thread
            # rewrites it underneath, and every satellite in a record has
            # to come from the same sky.
            prns = visible.prns()

            sats = []
            for prn in prns:
                local_code = local_code_for(prn, n_samples)

                acq = acquire_prn(samples, local_code, scan_params, params["RAW-FS-HZ"], params["FIF-HZ"], noise_variance=noise_variance)

                if acq["DETECTED"]:
                    sats.append({
                        "sat": "%s%02d" % ('G', prn),
                        "prn": prn,
                        "doppler_hz": float(acq["DOPPLER-HZ"]),
                        "code_delay_chips": float(acq["CODE-DELAY-CHIPS"]),
                        "cn0_dbhz": float(acq["CN0-DBHZ"]),
                        "margin": float(acq["PEAK"] / acq["THRESHOLD"]),
                    })

            ts = datetime.now().timestamp()
            yield {
                "t": ts,
                "time_utc": datetime.fromtimestamp(ts, tz=pytz.UTC).isoformat(),
                "fs_hz": float(params["RAW-FS-HZ"]),
                "f_center_hz": params["CENTER-FREQ-HZ"],
                "noise_var": float(noise_variance),
                "sats": sats,
            }

    except KeyboardInterrupt:
        print("Stopping capture...", file=sys.stderr)
    finally:
        subscriber.close(linger=0)
        context.term()
