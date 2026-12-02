import json
import time

import numpy as np
import pytest
import zmq

from ui.services import streams


def iq_frame(iq, psd, **header):
    """One iq frame as the receiver publishes it."""
    body = json.dumps({"n_iq": len(iq), **header}).encode()
    return (len(body).to_bytes(4, "little") + body
            + np.asarray(iq, np.complex64).tobytes()
            + np.asarray(psd, np.float32).tobytes())


class FakeSocket:
    def __init__(self, buf):
        self.buf = buf

    def recv(self, flags=0):
        return self.buf


def test_recv_iq_reassembles_the_arrays():
    iq = np.array([1 + 2j, 3 - 1j], dtype=np.complex64)
    psd = np.array([-90.0, -80.5, -70.25], dtype=np.float32)

    frame = streams.recv_iq(FakeSocket(iq_frame(iq, psd, visible=[{"prn": 5}])))

    assert np.array_equal(frame["iq"], iq)
    assert np.array_equal(frame["psd_db"], psd)
    assert frame["visible"] == [{"prn": 5}]


def test_recv_iq_accepts_an_empty_spectrum():
    frame = streams.recv_iq(FakeSocket(iq_frame([1j], [])))

    assert len(frame["iq"]) == 1 and len(frame["psd_db"]) == 0


@pytest.mark.parametrize("cut", [1, 3])
def test_recv_iq_rejects_a_frame_that_does_not_match_the_format(cut):
    buf = iq_frame([1j, 2j], [1.0, 2.0])

    with pytest.raises(ValueError, match="does not match"):
        streams.recv_iq(FakeSocket(buf[:-cut]))


def test_drain_latest_returns_none_when_nothing_arrived():
    class Empty:
        def poll(self, timeout):
            return 0

    assert streams.drain_latest(Empty(), lambda s: 1 / 0) is None


def test_drain_latest_keeps_only_the_newest_frame():
    class Queue:
        def __init__(self, items):
            self.items = list(items)

        def poll(self, timeout):
            return len(self.items)

    queue = Queue(["old", "newer", "newest"])

    assert streams.drain_latest(queue, lambda s: s.items.pop(0)) == "newest"


@pytest.fixture
def pub_sub():
    context = zmq.Context()
    pub = context.socket(zmq.PUB)
    pub.bind("tcp://127.0.0.1:0")
    endpoint = pub.getsockopt(zmq.LAST_ENDPOINT).decode()
    yield context, pub, endpoint
    context.destroy(linger=0)


def publish_until_polled(pub, sub, send):
    for _ in range(100):                        # slow joiner
        send()
        if sub.poll(50):
            return
    raise AssertionError("nothing arrived")


def test_scan_subscriber_reads_a_published_record(pub_sub, monkeypatch):
    context, pub, endpoint = pub_sub
    monkeypatch.setattr(streams, "SCAN_CONNECT", endpoint)
    sub = streams.scan_subscriber(context)

    publish_until_polled(pub, sub, lambda: pub.send_json({"sats": []}))

    assert streams.recv_scan(sub) == {"sats": []}
    sub.close(linger=0)


def test_iq_subscriber_conflates_to_the_newest_frame(pub_sub, monkeypatch):
    context, pub, endpoint = pub_sub
    monkeypatch.setattr(streams, "IQ_CONNECT", endpoint)
    sub = streams.iq_subscriber(context)
    publish_until_polled(pub, sub, lambda: pub.send(iq_frame([1j], [1.0], n=0)))
    streams.recv_iq(sub)
    time.sleep(0.2)             # let any repeat of the first frame arrive
    while sub.poll(0):
        streams.recv_iq(sub)

    for n in range(1, 6):
        pub.send(iq_frame([1j], [1.0], n=n))
    time.sleep(0.2)             # let the burst reach the subscriber

    assert streams.recv_iq(sub)["n"] == 5
    assert sub.poll(100) == 0
    sub.close(linger=0)
