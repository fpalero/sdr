"""
Single reader for the SDR streams, shared by every browser session.

A Shiny Express app file runs once per session, so sockets created there
would be created again on every page load and never closed. This module is
imported once per process instead, and start() is idempotent.

One background thread owns the sockets and nothing else touches them: ZMQ
sockets are not thread-safe, and several sessions reading one SUB socket
would take frames from each other. Sessions read snapshots through
latest(), so their reactive values are only ever set from their own event
loop.
"""
import threading

import zmq

from ui.services.streams import (drain_latest, iq_subscriber, recv_iq,
                                recv_scan, scan_subscriber)

_lock = threading.Lock()

# seq increments whenever either stream delivers something, so a session
# can tell "nothing new since last tick" from "the same values again" and
# skip a re-render.
_latest = {"iq": None, "scan": None, "seq": 0, "error": None}

_started = False


def _read_forever():
    # Created in this thread, since the sockets are only used here.
    context = zmq.Context()
    iq_sub = iq_subscriber(context)
    scan_sub = scan_subscriber(context)

    poller = zmq.Poller()
    poller.register(iq_sub, zmq.POLLIN)
    poller.register(scan_sub, zmq.POLLIN)

    while True:
        events = dict(poller.poll(timeout=200))

        iq = scan = error = None
        try:
            if iq_sub in events:
                iq = recv_iq(iq_sub)
            if scan_sub in events:
                # Scan records are queued in arrival order; only the most
                # recent one is displayed.
                scan = drain_latest(scan_sub, recv_scan)
        except Exception as exc:
            error = str(exc)

        if iq is None and scan is None and error is None:
            continue

        with _lock:
            if iq is not None:
                _latest["iq"] = iq
            if scan is not None:
                _latest["scan"] = scan
            _latest["error"] = error
            _latest["seq"] += 1


def start():
    """Start the reader once, however many sessions call this."""
    global _started

    with _lock:
        if _started:
            return
        _started = True

    threading.Thread(target=_read_forever, daemon=True).start()


def latest():
    """Snapshot of the most recent frame from each stream."""
    with _lock:
        return dict(_latest)
