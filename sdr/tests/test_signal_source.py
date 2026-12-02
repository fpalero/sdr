import threading
import time

import numpy as np
import pytest
import zmq

from sdr.src.services.signal_source import signal_source
from sdr.src.services.signal_source.signal_source import SignalSource

FS_HZ = 2048.0
BLOCK_S = 0.05
BLOCK = int(FS_HZ * BLOCK_S)


@pytest.fixture
def source(monkeypatch, tmp_path):
    # A recording of its own, distinguishable from the live blocks by value.
    recording = tmp_path / "rec.bin"
    np.full(BLOCK * 4, 1 + 1j, dtype=np.complex64).tofile(recording)
    monkeypatch.setattr(signal_source, "SAMPLE_BIN", recording)
    monkeypatch.setattr(signal_source, "STALL_S", 0.3)
    monkeypatch.setattr(signal_source, "POLL_MS", 20)

    context = zmq.Context()
    source = SignalSource(context, FS_HZ, BLOCK_S)
    publisher = context.socket(zmq.PUB)
    publisher.bind("tcp://*:5555")
    time.sleep(0.2)  # slow joiner: let the subscriber attach
    yield source, publisher
    source.close()
    publisher.close(linger=0)
    context.term()


def _live(publisher, stop):
    block = np.zeros(BLOCK, dtype=np.complex64).tobytes()
    while not stop.is_set():
        publisher.send(block)
        time.sleep(BLOCK_S)


def test_live_blocks_pass_through_without_demo(source):
    source, publisher = source
    stop = threading.Event()
    threading.Thread(target=_live, args=(publisher, stop), daemon=True).start()
    try:
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            block = source.next_block()
            if block is not None:
                assert block[0] == 0 and not source.demo
    finally:
        stop.set()


def test_silence_switches_to_the_recording_and_back(source):
    source, publisher = source

    # No live signal: after the stall the recording takes over.
    deadline = time.monotonic() + 2.0
    block = None
    while time.monotonic() < deadline and not source.demo:
        source.next_block()
    assert source.demo
    block = source.next_block()
    assert block.size == BLOCK and block[0] == 1 + 1j

    # The live signal returns: demo holds until it has lasted a stall period.
    stop = threading.Event()
    threading.Thread(target=_live, args=(publisher, stop), daemon=True).start()
    try:
        started = time.monotonic()
        while source.demo and time.monotonic() - started < 3.0:
            source.next_block()
        assert not source.demo
        assert time.monotonic() - started >= 0.3
    finally:
        stop.set()


def test_recorded_blocks_are_released_on_a_steady_cadence(source, monkeypatch):
    source, _ = source
    monkeypatch.setattr(signal_source, "DEMO_LEAD_S", 0.03)
    while not source.demo:
        source.next_block()

    released = []
    for work_s in [0.0, 0.02, 0.005, 0.02, 0.0, 0.015, 0.02, 0.0]:
        source.next_block()
        time.sleep(work_s)          # the stage's own work, which varies
        source.hold()
        released.append(time.monotonic())

    gaps = np.diff(released)
    assert gaps == pytest.approx(BLOCK_S, abs=0.01)


def test_hold_does_not_wait_for_a_live_block(source):
    source, publisher = source
    stop = threading.Event()
    thread = threading.Thread(target=_live, args=(publisher, stop))
    thread.start()
    try:
        assert source.next_block() is not None and not source.demo
        start = time.monotonic()
        source.hold()
        assert time.monotonic() - start < 0.01
    finally:
        stop.set()
        thread.join()
