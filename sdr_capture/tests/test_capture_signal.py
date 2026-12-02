import threading

import numpy as np
import pytest

from sdr_capture.src.services.capture import capture_signal as cs

RATE = 1000.0
DURATION = 0.5          # blocks of 500 samples
BLOCK = int(RATE * DURATION)


class FakeSdr:
    """Stands in for RtlSdr: records the settings, serves a ramp of samples."""

    instances = []
    open_error = None       # raised by the next constructor calls, if set
    read_errors = []        # one popped per read_samples call, if any

    def __init__(self):
        if FakeSdr.open_error is not None:
            raise FakeSdr.open_error
        FakeSdr.instances.append(self)
        self.closed = False
        self.gain = None
        self.agc = None
        self.bias = None
        self.reads = 0

    def set_gain(self, gain):
        self.gain = gain

    def set_agc_mode(self, on):
        self.agc = on

    def set_bias_tee(self, on):
        self.bias = on

    def read_samples(self, n):
        self.reads += 1
        if FakeSdr.read_errors:
            raise FakeSdr.read_errors.pop(0)
        return np.ones(n, dtype=np.complex64)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_sdr(monkeypatch):
    FakeSdr.instances = []
    FakeSdr.open_error = None
    FakeSdr.read_errors = []
    monkeypatch.setattr(cs, "RtlSdr", FakeSdr)
    monkeypatch.setattr(cs, "RETRY_S", 0.01)
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)
    cs.STOP.clear()
    cs.CAPTURE_ERROR.clear()
    yield FakeSdr
    cs.STOP.set()


def usb_error(message="Could not open SDR"):
    return OSError(message)


# --- get_sdr_device -------------------------------------------------------

def test_device_is_configured_with_the_numeric_gain():
    sdr = cs.get_sdr_device(1575.42e6, 2.048e6, "49.6", bias_t=False)

    assert sdr.sample_rate == 2.048e6
    assert sdr.center_freq == 1575.42e6
    assert sdr.gain == 49.6
    assert sdr.agc is False


def test_auto_gain_turns_the_agc_on():
    sdr = cs.get_sdr_device(1e9, RATE, "auto", bias_t=False)

    assert sdr.gain == 0
    assert sdr.agc is True


def test_bias_tee_is_enabled_on_request():
    assert cs.get_sdr_device(1e9, RATE, "10", bias_t=True).bias is True
    assert cs.get_sdr_device(1e9, RATE, "10", bias_t=False).bias is None


def test_missing_dongle_raises_oserror(fake_sdr):
    fake_sdr.open_error = usb_error()

    with pytest.raises(OSError):
        cs.get_sdr_device(1e9, RATE, "10", bias_t=False)


def test_bad_gain_is_not_an_oserror():
    # A configuration error must not be mistaken for a missing dongle.
    with pytest.raises(ValueError):
        cs.get_sdr_device(1e9, RATE, "loud", bias_t=False)


def test_device_is_closed_when_configuring_it_fails(fake_sdr, monkeypatch):
    def broken_gain(self, gain):
        raise usb_error("lost")
    monkeypatch.setattr(FakeSdr, "set_gain", broken_gain)

    with pytest.raises(OSError):
        cs.get_sdr_device(1e9, RATE, "10", bias_t=False)

    assert fake_sdr.instances[0].closed


def test_close_switches_the_bias_tee_off_and_survives_errors():
    sdr = FakeSdr()
    sdr.bias = True
    cs.close_sdr_device(sdr, bias_t=True)
    assert sdr.bias is False and sdr.closed

    def explode(*a):
        raise usb_error()
    sdr.set_bias_tee = sdr.close = explode
    cs.close_sdr_device(sdr, bias_t=True)       # must not raise


# --- capture_rtlsdr -------------------------------------------------------

def test_capture_without_a_dongle_fails_at_once(fake_sdr):
    fake_sdr.open_error = usb_error()

    with pytest.raises(RuntimeError, match="RTL-SDR not found"):
        cs.capture_rtlsdr(1e9, RATE, "10", DURATION, False, sink=lambda b: None)


def test_capture_delivers_whole_blocks_to_the_sink():
    blocks = []

    def sink(block):
        blocks.append(block)
        if len(blocks) == 3:
            cs.STOP.set()

    cs.capture_rtlsdr(1e9, RATE, "10", DURATION, False, sink)

    assert [len(b) for b in blocks] == [BLOCK] * 3
    assert blocks[0].dtype == np.complex64
    assert cs.STOP.is_set()
    assert FakeSdr.instances[0].closed


def test_a_block_is_assembled_from_chunks_of_at_most_256k(monkeypatch):
    # 2 * 256k samples per block: two reads, one block.
    blocks = []
    rate = 512 * 1024

    def sink(block):
        blocks.append(block)
        cs.STOP.set()

    cs.capture_rtlsdr(1e9, rate, "10", 1.0, False, sink)

    assert len(blocks) == 1 and len(blocks[0]) == rate
    assert FakeSdr.instances[0].reads == 2


def test_unplug_mid_capture_is_waited_out(fake_sdr):
    fake_sdr.read_errors = [usb_error("unplugged")]
    blocks = []

    def sink(block):
        blocks.append(block)
        cs.STOP.set()

    cs.capture_rtlsdr(1e9, RATE, "10", DURATION, False, sink)

    # The first device failed and was closed, a second one delivered the block.
    assert len(fake_sdr.instances) == 2
    assert fake_sdr.instances[0].closed
    assert len(blocks) == 1 and len(blocks[0]) == BLOCK


def test_dongle_gone_after_connecting_is_retried_until_it_returns(fake_sdr):
    fake_sdr.read_errors = [usb_error("unplugged")]
    real_init = FakeSdr.__init__
    opens = {"n": 0}

    def flaky_init(self):
        opens["n"] += 1
        if opens["n"] in (2, 3):        # still unplugged on two retries
            raise usb_error()
        real_init(self)
    FakeSdr.__init__ = flaky_init
    blocks = []

    def sink(block):
        blocks.append(block)
        cs.STOP.set()

    try:
        cs.capture_rtlsdr(1e9, RATE, "10", DURATION, False, sink)
    finally:
        FakeSdr.__init__ = real_init

    assert opens["n"] == 4 and len(blocks) == 1


# --- start_capture_rtlsdr / stop ------------------------------------------

def test_start_reports_a_failure_in_capture_error(fake_sdr, capsys):
    fake_sdr.open_error = usb_error()

    thread = cs.start_capture_rtlsdr(1e9, RATE, "10", DURATION, lambda b: None)
    thread.join(5)

    assert not thread.is_alive()
    assert len(cs.CAPTURE_ERROR) == 1 and "RTL-SDR not found" in cs.CAPTURE_ERROR[0]
    assert "antenna plugged" in capsys.readouterr().err


def test_start_clears_the_previous_error_and_stop_ends_the_thread():
    cs.CAPTURE_ERROR.append("old")
    got_block = threading.Event()

    thread = cs.start_capture_rtlsdr(1e9, RATE, "10", DURATION, lambda b: got_block.set())

    assert got_block.wait(5)
    assert cs.CAPTURE_ERROR == []
    cs.stop_capture_rtlsdr()
    assert not thread.is_alive()
