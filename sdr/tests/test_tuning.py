"""
The live acquisition tuning: the store, its validation, and the API over it.

The end-to-end tests run a real uvicorn server on a real port and talk to it
with the dashboard's own client module, rather than through FastAPI's
TestClient. The thing being proven is that a value POSTed from the browser
reaches the object the acquisition loop reads, on a different thread, so the
thread and the socket are the parts worth exercising, not just the handler.
"""
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

# The receiver is imported as the `sdr` package, whose root is the directory
# above it; the dashboard's client is imported as `ui.services.tuning`.
_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "sdr_ui"))

from sdr.src.config.tuning import (MAX_DOPPLER_BINS, ReceiverTuning,
                                   coherent_samples, doppler_bins, dwell_s)
from sdr.src.controllers.control import start_control_api

FS_HZ = 2.048e6

# One published capture block: 0.25 s at 2.048 MSps, which is the ceiling on
# how long a single scan can integrate.
BLOCK_SAMPLES = int(FS_HZ * 0.25)

BOOT = {
    "COH-TIME-S": 0.001,
    "N-NONCOH": 10,
    "DOPPLER-MAX-HZ": 9000.0,
    "DOPPLER-STEP-HZ": 1000.0,
    "FINE-DOPPLER-STEP-HZ": 10.0,
    "PFA": 1e-3,
    "MIN-ELEVATION-DEG": 0.0,
}


@pytest.fixture
def store():
    return ReceiverTuning(dict(BOOT), fs_hz=FS_HZ, block_samples=BLOCK_SAMPLES)


# ---------------------------------------------------------------- the store

def test_starts_from_the_configuration_file():
    """A receiver with no dashboard attached acquires as signus.cfg says."""
    params = dict(BOOT, **{"RAW-FS-HZ": FS_HZ})

    store = ReceiverTuning.from_params(params, block_samples=BLOCK_SAMPLES)

    assert dict(store.snapshot()) == BOOT


def test_the_real_configuration_file_is_a_valid_starting_point():
    """
    signus.cfg has to satisfy every rule the API enforces. If it does not,
    the receiver cannot start at all, so this is checked against the file
    that ships rather than against a dict written to pass.
    """
    from sdr.src.config.config import load_config
    from sdr.src.services.process_sat.process import capture_block_samples

    params = load_config(str(_REPO / "sdr" / "sources" / "config" / "signus.cfg"))
    store = ReceiverTuning.from_params(
        params, block_samples=capture_block_samples(params))

    assert store.snapshot()["COH-TIME-S"] > 0


def test_counts_stay_integers():
    """
    N-NONCOH indexes a range() of sample blocks. A float there is a
    TypeError on the first scan, so JSON's 10.0 has to come back as 10.
    """
    store = ReceiverTuning(dict(BOOT, **{"N-NONCOH": 10.0}),
                           fs_hz=FS_HZ, block_samples=BLOCK_SAMPLES)

    assert isinstance(store.snapshot()["N-NONCOH"], int)
    assert isinstance(store.update({"N-NONCOH": 4.0})["N-NONCOH"], int)

    with pytest.raises(ValueError, match="whole number"):
        store.update({"N-NONCOH": 4.5})


def test_applies_a_partial_change(store):
    store.update({"PFA": 1e-5})

    assert store.snapshot()["PFA"] == 1e-5
    # The keys that were not mentioned are untouched.
    assert store.snapshot()["DOPPLER-MAX-HZ"] == BOOT["DOPPLER-MAX-HZ"]


def test_snapshot_is_not_writable_by_a_reader(store):
    """
    The DSP merges a snapshot into its params dict; it must not be able to
    edit the store by doing so.
    """
    with pytest.raises(TypeError):
        store.snapshot()["PFA"] = 0.5


def test_a_snapshot_already_taken_does_not_change_under_an_update(store):
    """
    The invariant the per-scan read depends on: a scan that has taken its
    snapshot searches every PRN the same way, even if a request lands while
    it is still running.
    """
    held = store.snapshot()

    store.update({"DOPPLER-MAX-HZ": 4000.0})

    assert held["DOPPLER-MAX-HZ"] == BOOT["DOPPLER-MAX-HZ"]
    assert store.snapshot()["DOPPLER-MAX-HZ"] == 4000.0


@pytest.mark.parametrize("changes, expected", [
    ({"PFA": 0.0}, "PFA"),
    ({"PFA": 1.0}, "PFA"),
    ({"PFA": -1e-3}, "PFA"),
    ({"PFA": float("nan")}, "PFA"),
    ({"DOPPLER-MAX-HZ": 0.0}, "DOPPLER-MAX-HZ"),
    ({"DOPPLER-MAX-HZ": 1e9}, "DOPPLER-MAX-HZ"),
    ({"DOPPLER-STEP-HZ": 0.0}, "DOPPLER-STEP-HZ"),
    ({"PFA": "banana"}, "PFA"),
    ({"RAW-FS-HZ": 4.096e6}, "unknown"),
    ({"DOPPLER-STEP-HZ": 20000.0}, "wider than the search"),
    ({"FINE-DOPPLER-STEP-HZ": 2000.0}, "coarser than the bin"),
    # The coarse search shifts the spectrum by whole FFT bins: at 1 ms a bin is
    # 1000 Hz, so half of it is not a step.
    ({"DOPPLER-STEP-HZ": 500.0, "FINE-DOPPLER-STEP-HZ": 10.0}, "FFT bin"),
    # Integration: not a whole code period, longer than half a data bit,
    # and zero.
    ({"COH-TIME-S": 0.0015}, "code period"),
    ({"COH-TIME-S": 0.020}, "COH-TIME-S"),
    ({"COH-TIME-S": 0.0}, "COH-TIME-S"),
    ({"N-NONCOH": 0}, "N-NONCOH"),
    ({"N-NONCOH": -1}, "N-NONCOH"),
    # The sky: 90 degrees is zenith, and the refresh period is fixed for the
    # run rather than tunable, so asking for it is asking for a parameter
    # this endpoint does not have.
    ({"MIN-ELEVATION-DEG": 90.0}, "MIN-ELEVATION-DEG"),
    ({"MIN-ELEVATION-DEG": -1.0}, "MIN-ELEVATION-DEG"),
    ({"REFRESH-PERIOD-S": 2.0}, "unknown"),
])
def test_rejects_and_keeps_the_previous_values(store, changes, expected):
    with pytest.raises(ValueError, match=expected):
        store.update(changes)

    assert dict(store.snapshot()) == BOOT


def test_a_step_that_was_valid_is_refused_when_the_integration_time_changes(store):
    """
    500 Hz is two FFT bins at 2 ms and half a bin at 1 ms, so whether the step
    is acceptable depends on the integration time, and a request that only
    moves the integration time can invalidate a step it never mentioned. If it
    got through, the next scan would raise inside the acquisition thread.
    """
    store.update({"COH-TIME-S": 0.002, "DOPPLER-STEP-HZ": 500.0})
    held = dict(store.snapshot())

    with pytest.raises(ValueError, match="FFT bin"):
        store.update({"COH-TIME-S": 0.001})

    assert dict(store.snapshot()) == held


def test_rejects_a_search_space_too_large_to_scan(store):
    """
    A step of 1 Hz over ±9 kHz is 18001 correlations per PRN per block: the
    receiver would stop publishing scans rather than report it was busy.

    The fine step has to come down with the coarse one, or the rule that it
    cannot be the coarser of the two refuses the request first and the bin
    cap is never reached.
    """
    with pytest.raises(ValueError, match="Doppler bins"):
        store.update({"DOPPLER-STEP-HZ": 1.0, "FINE-DOPPLER-STEP-HZ": 1.0})

    assert doppler_bins(store.snapshot()) <= MAX_DOPPLER_BINS


def test_the_whole_sky_above_the_horizon_is_a_valid_mask(store):
    """
    Zero degrees is the default and a meaningful setting, unlike a zero
    integration time, so the elevation mask alone has an inclusive floor.
    """
    assert store.update({"MIN-ELEVATION-DEG": 0.0})["MIN-ELEVATION-DEG"] == 0.0


def test_rejects_a_dwell_longer_than_a_captured_block(store):
    """
    The failure this guard exists for: a scan integrates over one published
    block, so a dwell that does not fit makes every scan find the block
    short and skip. The receiver would go quiet while still looking as
    though it were running, which is the worst way for this to fail.
    """
    # 10 ms coherent x 100 blocks is 1 s of signal; a block holds 0.25 s.
    with pytest.raises(ValueError, match="more than the .* a captured block"):
        store.update({"COH-TIME-S": 0.010, "N-NONCOH": 100})

    assert dict(store.snapshot()) == BOOT

    # The message says what would fit, and that bound is honoured.
    longest = BLOCK_SAMPLES // coherent_samples({"COH-TIME-S": 0.010}, FS_HZ)
    applied = store.update({"COH-TIME-S": 0.010, "N-NONCOH": longest})
    assert dwell_s(applied) == pytest.approx(0.25)


def test_the_dwell_cap_depends_on_both_halves_of_it(store):
    """
    Neither value is wrong on its own: 10 ms is a legal integration time and
    100 is a legal count. Only together do they exceed the block, which is
    why the rule is checked on the merged set and not on the request.
    """
    store.update({"N-NONCOH": 100})
    assert store.snapshot()["N-NONCOH"] == 100

    # Now the integration time alone, unchanged from legal, breaks it.
    with pytest.raises(ValueError, match="captured block"):
        store.update({"COH-TIME-S": 0.010})

    assert store.snapshot()["N-NONCOH"] == 100
    assert store.snapshot()["COH-TIME-S"] == BOOT["COH-TIME-S"]


def test_concurrent_updates_all_land_and_none_corrupt(store):
    """
    Several writers and a reader at once. Every update must leave a set that
    satisfies the cross-field rules, and no read may see one that does not.
    """
    stop = threading.Event()
    seen = []
    failures = []

    def read():
        while not stop.is_set():
            values = store.snapshot()
            # Cross-field invariants hold on every snapshot ever observed.
            if not (values["FINE-DOPPLER-STEP-HZ"] <= values["DOPPLER-STEP-HZ"]
                    <= values["DOPPLER-MAX-HZ"]):
                failures.append(dict(values))
            seen.append(values["PFA"])

    def write(pfa):
        for _ in range(50):
            try:
                store.update({"PFA": pfa})
            except ValueError as e:
                failures.append(str(e))

    reader = threading.Thread(target=read)
    reader.start()

    writers = [threading.Thread(target=write, args=(pfa,))
               for pfa in (1e-4, 1e-5, 1e-6, 1e-7)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()

    stop.set()
    reader.join()

    assert failures == []
    assert store.snapshot()["PFA"] in (1e-4, 1e-5, 1e-6, 1e-7)


# ------------------------------------------------------- the API over it

def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def _served():
    """
    One control API for the whole module, over one store.

    Module-scoped because a server per test cannot have the port back in
    time: uvicorn's shutdown is asynchronous, so the next test binds while
    the last one is still listening. The store is reset between tests
    instead, by the api fixture.
    """
    from ui.services import tuning as client

    store = ReceiverTuning(dict(BOOT), fs_hz=FS_HZ, block_samples=BLOCK_SAMPLES)
    port = _free_port()
    server = start_control_api(store, port=port, host="127.0.0.1")

    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        pytest.fail("control API did not start on port %d" % port)

    client.ENDPOINT = "http://127.0.0.1:%d/tuning" % port
    try:
        yield client, store
    finally:
        server.should_exit = True


@pytest.fixture
def api(_served):
    """The served API, with the parameters back at their boot values."""
    client, store = _served
    store.update(dict(BOOT))

    return client, store


def test_get_reports_what_the_receiver_is_using(api):
    client, _ = api

    state = client.fetch()

    assert state["values"] == BOOT
    assert state["doppler_bins"] == doppler_bins(BOOT)
    assert state["limits"]["PFA"]["cfg_key"] == "ACQ_GPS_PFA"


def test_post_reaches_the_store_the_dsp_reads(api):
    """
    The whole point: a value sent over HTTP is what the acquisition loop's
    next snapshot returns.
    """
    client, store = api

    state = client.update({"DOPPLER-MAX-HZ": 6000.0, "DOPPLER-STEP-HZ": 2000.0})

    assert store.snapshot()["DOPPLER-MAX-HZ"] == 6000.0
    assert store.snapshot()["DOPPLER-STEP-HZ"] == 2000.0
    # And the reply states the consequence, not just the request.
    assert state["doppler_bins"] == doppler_bins(store.snapshot())
    assert state["doppler_bins"] == 7


def test_post_of_a_bad_value_is_refused_with_the_reason(api):
    client, store = api

    with pytest.raises(client.TuningError, match="PFA"):
        client.update({"PFA": 2.0})

    assert dict(store.snapshot()) == BOOT


def test_post_of_an_unknown_parameter_is_refused(api):
    """
    The sampling rate is fixed for a run -- the capture stage is already
    running at it -- so asking for it over this endpoint has to fail loudly
    rather than appear to work and change nothing.
    """
    client, store = api

    with pytest.raises(client.TuningError, match="unknown parameter"):
        client.update({"RAW-FS-HZ": 4.096e6})

    assert dict(store.snapshot()) == BOOT


def test_a_posted_change_reaches_the_correlator(api):
    """
    End to end, past the store: the expression process.processing() uses to
    build each scan's parameters, driving a real acquisition.

    What is being proven is that a value sent over HTTP changes the search
    the DSP actually performs, not merely the dict it was written into. The
    samples are noise -- nothing should be detected, and nothing needs to be
    for the size of the search space and the threshold to be observable.
    """
    import numpy as np

    from sdr.src.services.process_sat.acq.acq import acquire_prn
    from sdr.src.services.process_sat.codes.gps_code import compute_gps_ca_code, get_local_code

    client, store = api

    fixed = {
        "CODE-CHIPS": 1023,
        "CHIP-RATE-HZ": 1.023e6,
        "REPLICA-RATE-HZ": FS_HZ,
        "RAW-FS-HZ": FS_HZ,
        "FIF-HZ": 0.0,
    }

    n_samples = coherent_samples(BOOT, FS_HZ)
    local_code = get_local_code(compute_gps_ca_code(1), n_samples, FS_HZ,
                               fixed["CHIP-RATE-HZ"])

    rng = np.random.default_rng(0)
    samples = (rng.standard_normal(BOOT["N-NONCOH"] * n_samples)
               + 1j * rng.standard_normal(BOOT["N-NONCOH"] * n_samples)
               ).astype(np.complex64)

    def acquire():
        # Exactly what process.processing() does once per scan.
        scan_params = {**fixed, **store.snapshot()}
        return acquire_prn(samples, local_code, scan_params, FS_HZ,
                           scan_params["FIF-HZ"])

    before = acquire()
    assert before["DOPPLER-GRID-HZ"].size == doppler_bins(BOOT) == 19

    client.update({"DOPPLER-MAX-HZ": 3000.0})

    after = acquire()
    # ±3000 Hz in steps of 1000 is 7 bins, and the search really is that size.
    assert after["DOPPLER-GRID-HZ"].size == 7
    assert after["DOPPLER-GRID-HZ"].max() == 3000.0

    # A smaller search space spreads the false-alarm budget over fewer bins,
    # so each one clears a lower threshold. This is the coupling the sidebar
    # reports, measured rather than asserted from the formula.
    assert after["THRESHOLD"] < before["THRESHOLD"]


def test_a_posted_integration_time_resizes_the_blocks_and_the_replica(api):
    """
    The part of this that needed the acquisition loop restructured: the
    coherent integration time decides how many samples a correlation spans,
    which was computed once before the loop and is now derived per scan. A
    replica built for the old length is the wrong length for the new one, so
    the proof is that both move together and the correlation still runs.
    """
    import numpy as np

    from sdr.src.services.process_sat.acq.acq import acquire_prn
    from sdr.src.services.process_sat.codes.gps_code import compute_gps_ca_code, get_local_code

    client, store = api

    fixed = {
        "CODE-CHIPS": 1023,
        "CHIP-RATE-HZ": 1.023e6,
        "REPLICA-RATE-HZ": FS_HZ,
        "RAW-FS-HZ": FS_HZ,
        "FIF-HZ": 0.0,
    }

    rng = np.random.default_rng(0)
    code = compute_gps_ca_code(1)

    def acquire():
        # The geometry process.processing() now derives once per scan.
        scan_params = {**fixed, **store.snapshot()}
        n_samples = coherent_samples(scan_params, FS_HZ)
        n_needed = scan_params["N-NONCOH"] * n_samples

        samples = (rng.standard_normal(n_needed)
                   + 1j * rng.standard_normal(n_needed)).astype(np.complex64)
        local_code = get_local_code(code, n_samples, FS_HZ,
                                    fixed["CHIP-RATE-HZ"])

        acq = acquire_prn(samples, local_code, scan_params, FS_HZ,
                          scan_params["FIF-HZ"])

        return n_samples, n_needed, acq

    # 1 ms at 2.048 MSps is 2048 samples; 10 blocks of it is 20480.
    n_samples, n_needed, acq = acquire()
    assert (n_samples, n_needed) == (2048, 20480)
    # One code delay per sample of a coherent integration.
    assert acq["SEARCH-SPACE"].shape[1] == 2048

    client.update({"COH-TIME-S": 0.004, "N-NONCOH": 5})

    n_samples, n_needed, acq = acquire()
    assert (n_samples, n_needed) == (8192, 40960)
    assert acq["SEARCH-SPACE"].shape[1] == 8192

    # Four code periods of coherent integration, five of them summed: 20 ms
    # of dwell where there were 10.
    assert store.state()["dwell_s"] == pytest.approx(0.020)


# ------------------------------------------------- the satellite tracker

@pytest.fixture
def tracked(store, monkeypatch):
    """
    A VisibleSatellites over a stubbed sky.

    get_gnss_above is replaced rather than fed real TLEs: what is under test
    is that the tracker reads its parameters from the store on every
    refresh, and the orbital propagation is beside the point.
    """
    from sdr.src.services.satdat import visible as visible_module

    masks = []

    def fake_get_gnss_above(gps_data, lat, lon, alt, min_elevation=0.0, at=None):
        masks.append(min_elevation)
        # One satellite, visible only when the mask is below 30 degrees.
        return [{"prn": 1, "az_deg": 0.0, "el_deg": 30.0}] if min_elevation < 30 else []

    monkeypatch.setattr(visible_module, "get_gnss_above", fake_get_gnss_above)

    tracker = visible_module.VisibleSatellites(gps_data=[], lat=0.0, lon=0.0,
                                               alt=0.0, tuning=store,
                                               period_s=0.25)
    try:
        yield tracker, store, masks
    finally:
        tracker.stop()


def test_the_tracker_reads_the_elevation_mask_on_every_refresh(tracked):
    """
    Raising the mask has to change which satellites the next refresh keeps,
    without the tracker being restarted.
    """
    tracker, store, masks = tracked

    # Construction refreshes once, with the boot mask.
    assert masks == [0.0]
    assert tracker.prns() == (1,)

    store.update({"MIN-ELEVATION-DEG": 35.0})
    tracker._refresh()

    assert masks[-1] == 35.0
    assert tracker.prns() == ()


def test_an_unreachable_receiver_is_reported_not_raised_raw():
    from ui.services import tuning as client

    endpoint = client.ENDPOINT
    client.ENDPOINT = "http://127.0.0.1:1/tuning"
    try:
        with pytest.raises(client.TuningError, match="unreachable"):
            client.fetch()
    finally:
        client.ENDPOINT = endpoint
