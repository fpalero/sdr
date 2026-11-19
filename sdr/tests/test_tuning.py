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

from sdr.src.config.tuning import (MAX_DOPPLER_BINS, AcquisitionTuning,
                                   doppler_bins)
from sdr.src.server.control import start_control_api

BOOT = {
    "DOPPLER-MAX-HZ": 9000.0,
    "DOPPLER-STEP-HZ": 125.0,
    "FINE-DOPPLER-STEP-HZ": 10.0,
    "PFA": 1e-3,
}


@pytest.fixture
def store():
    return AcquisitionTuning(dict(BOOT))


# ---------------------------------------------------------------- the store

def test_starts_from_the_configuration_file():
    """A receiver with no dashboard attached acquires as signus.cfg says."""
    params = dict(BOOT, **{"RAW-FS-HZ": 2.048e6, "N-NONCOH": 10})

    assert dict(AcquisitionTuning.from_params(params).snapshot()) == BOOT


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
    ({"COH-TIME-S": 0.004}, "unknown"),
    ({"DOPPLER-STEP-HZ": 20000.0}, "wider than the search"),
    ({"FINE-DOPPLER-STEP-HZ": 500.0}, "coarser than the bin"),
])
def test_rejects_and_keeps_the_previous_values(store, changes, expected):
    with pytest.raises(ValueError, match=expected):
        store.update(changes)

    assert dict(store.snapshot()) == BOOT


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

    store = AcquisitionTuning(dict(BOOT))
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

    state = client.update({"DOPPLER-MAX-HZ": 6000.0, "DOPPLER-STEP-HZ": 250.0})

    assert store.snapshot()["DOPPLER-MAX-HZ"] == 6000.0
    assert store.snapshot()["DOPPLER-STEP-HZ"] == 250.0
    # And the reply states the consequence, not just the request.
    assert state["doppler_bins"] == doppler_bins(store.snapshot())
    assert state["doppler_bins"] == 49


def test_post_of_a_bad_value_is_refused_with_the_reason(api):
    client, store = api

    with pytest.raises(client.TuningError, match="PFA"):
        client.update({"PFA": 2.0})

    assert dict(store.snapshot()) == BOOT


def test_post_of_an_unknown_parameter_is_refused(api):
    """
    Coherent integration time is not tunable in this pass; asking for it has
    to fail loudly rather than appear to work and change nothing.
    """
    client, store = api

    with pytest.raises(client.TuningError, match="unknown parameter"):
        client.update({"COH-TIME-S": 0.004})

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

    from sdr.src.acq.acq import acquire_prn
    from sdr.src.codes.gps_code import compute_gps_ca_code, get_local_code

    client, store = api

    fs_hz = 2.048e6
    fixed = {
        "COH-TIME-S": 0.001,
        "N-NONCOH": 1,
        "CODE-CHIPS": 1023,
        "CHIP-RATE-HZ": 1.023e6,
        "REPLICA-RATE-HZ": fs_hz,
        "RAW-FS-HZ": fs_hz,
        "FIF-HZ": 0.0,
    }

    n_samples = int(round(fixed["COH-TIME-S"] * fs_hz))
    local_code = get_local_code(compute_gps_ca_code(1), n_samples, fs_hz,
                               fixed["CHIP-RATE-HZ"])

    rng = np.random.default_rng(0)
    samples = (rng.standard_normal(n_samples)
               + 1j * rng.standard_normal(n_samples)).astype(np.complex64)

    def acquire():
        # Exactly what process.processing() does once per scan.
        scan_params = {**fixed, **store.snapshot()}
        return acquire_prn(samples, local_code, scan_params, fs_hz,
                           scan_params["FIF-HZ"])

    before = acquire()
    assert before["DOPPLER-GRID-HZ"].size == doppler_bins(BOOT) == 145

    client.update({"DOPPLER-MAX-HZ": 3000.0, "DOPPLER-STEP-HZ": 500.0})

    after = acquire()
    # ±3000 Hz in steps of 500 is 13 bins, and the search really is that size.
    assert after["DOPPLER-GRID-HZ"].size == 13
    assert after["DOPPLER-GRID-HZ"].max() == 3000.0

    # A smaller search space spreads the false-alarm budget over fewer bins,
    # so each one clears a lower threshold. This is the coupling the sidebar
    # reports, measured rather than asserted from the formula.
    assert after["THRESHOLD"] < before["THRESHOLD"]


def test_an_unreachable_receiver_is_reported_not_raised_raw():
    from ui.services import tuning as client

    endpoint = client.ENDPOINT
    client.ENDPOINT = "http://127.0.0.1:1/tuning"
    try:
        with pytest.raises(client.TuningError, match="unreachable"):
            client.fetch()
    finally:
        client.ENDPOINT = endpoint
