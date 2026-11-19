"""
Wire contracts for the frontend streams.

Both are fire-and-forget: the publisher never blocks and never buffers, so
a frame that no subscriber reads in time is lost rather than queued. That
is the right trade for a live display, where a stale frame is worth less
than no frame.

    iq   (5557) published by the capture stage as every block arrives:
                a decimated view of the raw signal, for the I/Q and
                spectrum plots, plus the satellites currently above the
                horizon, for the skyplot.

    scan (5556) published by the acquisition loop as every scan
                completes, whether or not anything was acquired: an
                empty "sats" is the positive statement that the scan
                found nothing, which is what lets a consumer tell "no
                satellites" apart from "no scan".

The iq subscriber sets ZMQ_CONFLATE, so it always reads the newest frame
and never a backlog. This is not interchangeable with draining the queue:
once a subscriber's pipe is full, PUB drops the frames *arriving*, so a
plain FIFO queue retains the stale frames and discards the fresh ones.
Conflate is what makes "lose the old, keep the current" true.

ZMQ_CONFLATE does not support multipart messages, so an iq frame is one
frame: a length-prefixed JSON header followed by the two arrays.

The visible satellites arrive on the iq stream and not on the scan stream
because they are predicted from the almanac rather than measured: they are
known before anything has been acquired, and stay known while nothing is.
Carrying them on the scan stream would make the skyplot wait a whole scan
to move, and go blank whenever acquisition found nothing. The header's
"visible" is a list of {"prn", "az_deg", "el_deg"} -- the least a skyplot
needs, to one decimal, because this frame arrives ten times a second and
no plot resolves finer than a degree. An empty list means the receiver has
no sky to show; which of them are acquired is whatever the scan stream's
"sats" says, matched on "prn".
"""
import json

import numpy as np
import zmq

IQ_ENDPOINT = "tcp://*:5557"
IQ_CONNECT = "tcp://localhost:5557"

SCAN_ENDPOINT = "tcp://*:5556"
SCAN_CONNECT = "tcp://localhost:5556"

# Samples of each block forwarded for the I/Q plots. A block is ~100k
# samples, far more than a plot can resolve; this is about 1 ms of signal,
# enough to see the chip transitions.
IQ_PREVIEW_SAMPLES = 2048

# Queue depth of one on the iq stream: nothing should accumulate behind a
# slow reader, and the subscriber conflates anyway.
IQ_HWM = 1

# The scan stream keeps a short queue instead. Scan results are events in
# arrival order, not snapshots, so a burst must be buffered rather than
# conflated; at ~1 Hz and under 1 KB a queue this deep costs nothing, and
# a depth of one would retain the stale record and drop the fresh one.
SCAN_HWM = 100



def _subscriber(context, endpoint, hwm=None, conflate=False):
    socket = context.socket(zmq.SUB)
    # These options are only honoured if set before connect().
    if conflate:
        socket.setsockopt(zmq.CONFLATE, 1)
    else:
        socket.setsockopt(zmq.RCVHWM, hwm)
    socket.setsockopt(zmq.SUBSCRIBE, b"")
    socket.connect(endpoint)
    return socket


def iq_subscriber(context):
    return _subscriber(context, IQ_CONNECT, conflate=True)

def scan_subscriber(context):
    return _subscriber(context, SCAN_CONNECT, hwm=SCAN_HWM)


def recv_iq(socket, flags=0):
    """Receive one I/Q frame, reassembling the arrays."""
    buf = socket.recv(flags=flags)

    header_len = int.from_bytes(buf[:4], "little")
    frame = json.loads(buf[4:4 + header_len].decode("utf-8"))

    iq_end = 4 + header_len + frame["n_iq"] * 8

    # This module is a copy of the publisher's contract. If the two ever
    # drift, fail here rather than let frombuffer reinterpret misaligned
    # bytes into a plausible-looking waveform.
    if len(buf) < iq_end or (len(buf) - iq_end) % 4:
        raise ValueError(
            "iq frame does not match this reader's format: %d bytes, "
            "header %d, n_iq %d" % (len(buf), header_len, frame["n_iq"]))
    frame["iq"] = np.frombuffer(buf, dtype=np.complex64,
                                offset=4 + header_len, count=frame["n_iq"])
    frame["psd_db"] = np.frombuffer(buf, dtype=np.float32, offset=iq_end)

    return frame

def recv_scan(socket, flags=0):
    """Receive one scan record."""
    return socket.recv_json(flags=flags)


def drain_latest(socket, recv):
    """
    Newest frame available on the socket, or None if none arrived.

    For the iq socket ZMQ_CONFLATE already guarantees there is at most one
    frame queued; this is what the scan socket needs, where frames are
    queued in arrival order and only the last one is displayed.
    """
    frame = None
    while socket.poll(0):
        frame = recv(socket)
    return frame
