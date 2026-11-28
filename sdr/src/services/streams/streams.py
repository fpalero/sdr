"""
Wire contracts for the frontend streams.

Both are fire-and-forget: the publisher never blocks and never buffers, so
a frame that no subscriber reads in time is lost rather than queued. That
is the right trade for a live display, where a stale frame is worth less
than no frame.

    signal (5555)   published by the capture stage as every block arrives:
                    a decimated view of the raw signal, for the I/Q.

    iq     (5557)   published by the capture stage as every block arrives:
                    a  decimated view of the raw signal, for the I/Q and
                    spectrum plots, plus the satellites currently above the
                    horizon, for the skyplot.

    scan   (5556)   published by the acquisition loop as every scan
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

The visible satellites ride on the iq stream and not on the scan stream
because they are predicted from the almanac rather than measured: they are
known before anything has been acquired, and stay known while nothing is.
Carrying them on the scan stream would make the skyplot wait a whole scan
to move, and go blank whenever acquisition found nothing. The header's
"visible" is a list of {"prn", "az_deg", "el_deg"} -- the least a skyplot
needs, to one decimal, because this frame goes out ten times a second and
no plot resolves finer than a degree. An empty list means the receiver has
no sky to show; the acquired subset is whatever the scan stream's "sats"
says, matched on "prn".
"""

import json
from pydantic.dataclasses import dataclass
import numpy as np
import zmq
from enum import Enum

@dataclass
class Publisher:
    endpoint: str
    hwn: int | None
    
@dataclass
class Subscriber:
    connect: str
    conflate: bool
    hwn: int | None

class QueueType(str, Enum):
    SIGNAL = "SIGNAL"
    IQ = "IQ"
    SCAN = "SCAN"

# HWM: Queue depth of one on the iq stream: nothing should accumulate behind a
# slow reader, and the subscriber conflates anyway.
PUBLISHERS = {
    QueueType.SIGNAL : Publisher("tcp://*:5555", 1),
    QueueType.IQ : Publisher("tcp://*:5557", 1),
    QueueType.SCAN : Publisher("tcp://*:5556", 100)
}

SUBSCRIBERS = {
    QueueType.SIGNAL : Subscriber("tcp://localhost:5555", True, None),
    QueueType.IQ : Subscriber("tcp://localhost:5557", True, None),
    QueueType.SCAN : Subscriber("tcp://localhost:5556", False, 100)
}


def _publisher(context, endpoint, hwm):
    socket = context.socket(zmq.PUB)
    socket.setsockopt(zmq.SNDHWM, hwm)
    socket.setsockopt(zmq.LINGER, 0)
    socket.bind(endpoint)
    return socket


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

def create_publisher(context, type: QueueType):
    publisher_config = PUBLISHERS[type]
    return _publisher(context, publisher_config.endpoint, publisher_config.hwn)

def create_subscriber(context, type: QueueType):
    subscriber_config = SUBSCRIBERS[type]
    return _subscriber(context, subscriber_config.connect, subscriber_config.hwn, subscriber_config.conflate)



