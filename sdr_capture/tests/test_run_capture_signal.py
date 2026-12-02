import sys

import numpy as np
import pytest
import zmq

from sdr_capture.src import run_capture_signal as run
from sdr_capture.src.services.capture import capture_signal as cs


def parse(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["sdr_capture", *argv])
    return run.parse_args()


def test_defaults_match_the_receiver(monkeypatch):
    args = parse(monkeypatch, "emit")

    assert args.freq == 1575.42e6
    assert args.rate == 2.048e6
    assert args.block_s == 0.25
    assert args.gain == "49.6"
    assert args.bias_t is False
    assert args.run is run.emit_signal


def test_record_options(monkeypatch):
    args = parse(monkeypatch, "--gain", "auto", "--bias-t", "record", "-o", "x.bin", "-t", "5")

    assert (args.gain, args.bias_t) == ("auto", True)
    assert (args.output, args.timeout) == ("x.bin", 5)
    assert args.run is run.record_signal


def test_a_mode_is_required(monkeypatch):
    with pytest.raises(SystemExit):
        parse(monkeypatch)


@pytest.mark.parametrize("value", ["0", "-3", "x", "1.5"])
def test_timeout_must_be_a_positive_integer(monkeypatch, value):
    with pytest.raises(SystemExit):
        parse(monkeypatch, "record", "-t", value)


def fake_capture(blocks, error=None):
    """A start_capture_rtlsdr that feeds the sink in the caller's thread."""
    def start(freq, rate, gain, duration, sink, bias_t=False):
        class Done:
            def is_alive(self): return False
            def join(self, timeout=None): pass
        for block in blocks:
            sink(block)
        if error:
            cs.CAPTURE_ERROR.append(error)
        return Done()
    return start


@pytest.fixture(autouse=True)
def clean_error():
    cs.CAPTURE_ERROR.clear()
    yield
    cs.CAPTURE_ERROR.clear()


def test_record_writes_the_blocks_to_the_file(monkeypatch, tmp_path):
    blocks = [np.arange(4, dtype=np.complex64), np.arange(4, 8, dtype=np.complex64)]
    monkeypatch.setattr(run, "start_capture_rtlsdr", fake_capture(blocks))
    monkeypatch.setattr(run, "stop_capture_rtlsdr", lambda: None)
    out = tmp_path / "deep" / "dir" / "signal.bin"

    run.record_signal(parse(monkeypatch, "record", "-o", str(out), "-t", "60"))

    assert np.array_equal(np.fromfile(out, dtype=np.complex64), np.concatenate(blocks))


def test_record_stops_the_capture_after_the_timeout(monkeypatch, tmp_path):
    stopped = []
    clock = iter([0.0, 10.0, 10.0, 10.0])      # the first block already past -t 1
    monkeypatch.setattr(run.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(run, "start_capture_rtlsdr", fake_capture([np.zeros(2, np.complex64)]))
    monkeypatch.setattr(run, "stop_capture_rtlsdr", lambda: stopped.append(1))

    run.record_signal(parse(monkeypatch, "record", "-o", str(tmp_path / "s.bin"), "-t", "1"))

    assert stopped      # once by the timeout, once on the way out


def test_capture_exits_with_status_1_when_it_failed(monkeypatch):
    monkeypatch.setattr(run, "start_capture_rtlsdr", fake_capture([], error="RTL-SDR not found"))
    monkeypatch.setattr(run, "stop_capture_rtlsdr", lambda: None)

    with pytest.raises(SystemExit) as exit_info:
        run.capture(parse(monkeypatch, "emit"), sink=lambda b: None)

    assert exit_info.value.code == 1


def test_capture_returns_normally_on_success(monkeypatch):
    monkeypatch.setattr(run, "start_capture_rtlsdr", fake_capture([]))
    monkeypatch.setattr(run, "stop_capture_rtlsdr", lambda: None)

    run.capture(parse(monkeypatch, "emit"), sink=lambda b: None)


def test_emit_publishes_the_blocks_on_the_signal_port(monkeypatch):
    block = np.arange(8, dtype=np.complex64)
    context = zmq.Context.instance()
    subscriber = context.socket(zmq.SUB)
    subscriber.setsockopt(zmq.SUBSCRIBE, b"")
    subscriber.connect("tcp://localhost:5555")

    def publish_until_received(freq, rate, gain, duration, sink, bias_t=False):
        class Done:
            def is_alive(self): return False
            def join(self, timeout=None): pass
        for _ in range(50):                 # slow joiner: repeat until attached
            sink(block)
            if subscriber.poll(50):
                break
        return Done()

    monkeypatch.setattr(run, "start_capture_rtlsdr", publish_until_received)
    monkeypatch.setattr(run, "stop_capture_rtlsdr", lambda: None)

    run.emit_signal(parse(monkeypatch, "emit"))

    received = np.frombuffer(subscriber.recv(), dtype=np.complex64)
    subscriber.close(linger=0)
    assert np.array_equal(received, block)
