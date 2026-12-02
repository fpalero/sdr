import threading
from types import SimpleNamespace

import pytest

from ui.services import receiver


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(receiver, "_started", False)
    monkeypatch.setattr(receiver, "_latest",
                        {"iq": None, "scan": None, "seq": 0, "error": None})


def test_latest_starts_empty():
    assert receiver.latest() == {"iq": None, "scan": None, "seq": 0, "error": None}


def test_latest_is_a_copy_so_a_session_cannot_alter_the_shared_state():
    snapshot = receiver.latest()
    snapshot["seq"] = 99

    assert receiver.latest()["seq"] == 0


def test_start_launches_the_reader_once(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, target, daemon):
            assert target is receiver._read_forever and daemon
        def start(self):
            started.append(1)

    monkeypatch.setattr(receiver, "threading", SimpleNamespace(Thread=FakeThread))

    receiver.start()
    receiver.start()

    assert started == [1]


def test_start_is_safe_to_call_from_many_sessions(monkeypatch):
    started = []
    fake = SimpleNamespace(Thread=lambda target, daemon: SimpleNamespace(
        start=lambda: started.append(1)))
    monkeypatch.setattr(receiver, "threading", fake)

    threads = [threading.Thread(target=receiver.start) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert started == [1]


class StopReading(Exception):
    pass


def run_reader(monkeypatch, polls, iq=None, scan=None, iq_error=None):
    """Run _read_forever against scripted polls; ends when the script does."""
    iq_sock, scan_sock = object(), object()
    script = iter(polls)

    class FakePoller:
        def register(self, sock, flag): pass
        def poll(self, timeout):
            try:
                return next(script)(iq_sock, scan_sock)
            except StopIteration:
                raise StopReading

    class FakeContext:
        pass

    monkeypatch.setattr(receiver.zmq, "Context", FakeContext)
    monkeypatch.setattr(receiver.zmq, "Poller", FakePoller)
    monkeypatch.setattr(receiver, "iq_subscriber", lambda ctx: iq_sock)
    monkeypatch.setattr(receiver, "scan_subscriber", lambda ctx: scan_sock)

    def fake_recv_iq(sock):
        if iq_error:
            raise iq_error
        return iq
    monkeypatch.setattr(receiver, "recv_iq", fake_recv_iq)
    monkeypatch.setattr(receiver, "recv_scan", lambda sock: scan)
    monkeypatch.setattr(receiver, "drain_latest", lambda sock, recv: recv(sock))

    with pytest.raises(StopReading):
        receiver._read_forever()


def test_reader_publishes_each_frame_and_bumps_seq(monkeypatch):
    run_reader(monkeypatch,
               [lambda i, s: {i: 1},
                lambda i, s: {s: 1},
                lambda i, s: {}],            # a timeout changes nothing
               iq={"iq": "frame"}, scan={"sats": []})

    state = receiver.latest()
    assert state["iq"] == {"iq": "frame"}
    assert state["scan"] == {"sats": []}
    assert state["seq"] == 2
    assert state["error"] is None


def test_reader_reports_a_bad_frame_and_keeps_going(monkeypatch):
    run_reader(monkeypatch, [lambda i, s: {i: 1}], iq_error=ValueError("bad frame"))

    state = receiver.latest()
    assert state["error"] == "bad frame"
    assert state["iq"] is None
    assert state["seq"] == 1
