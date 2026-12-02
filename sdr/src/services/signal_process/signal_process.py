from datetime import datetime

from ..satdat.visible import VisibleSatellites

from ..process_sat.acq.spectrum import compute_psd
from ..signal_source.signal_source import SignalSource
from ..streams.streams import create_publisher, QueueType
import numpy as np
import json
import zmq
import sys
import threading

STOP = threading.Event()
PROCESSING_ERROR = []

# Samples of each block forwarded for the I/Q plots. A block is ~100k
# samples, far more than a plot can resolve; this is about 1 ms of signal,
# enough to see the chip transitions.
IQ_PREVIEW_SAMPLES = 2048

def _process_signal(fs_hz, f_center_hz, block_s, visible_sats: VisibleSatellites):
    """
    Send the plottable view of one captured block.

    Derives the view here rather than at the call site so that one place
    owns what a preview is: a slice for the time plots, a PSD computed
    over the whole block (where there are enough Welch segments to average
    into a smooth curve), the RMS level of the front end, and where the
    satellites are in the sky.

    Parameters:
        visible_sats: a satdat.visible.VisibleSatellites snapshot. Trimmed
            to the three fields a skyplot draws from, here rather than at
            the call site, so the wire shape has one owner.
    """
    
    context = zmq.Context()
    source = SignalSource(context, fs_hz, block_s)
    publisher = create_publisher(context, QueueType.IQ)

    try:
        _publish_blocks(source, publisher, fs_hz, f_center_hz, visible_sats)
    finally:
        source.close()
        publisher.close(linger=0)
        context.term()


def _publish_blocks(source, publisher, fs_hz, f_center_hz, visible_sats):
    while not STOP.is_set():

        block = source.next_block()
        if block is None:
            continue

        # The satellites follow the signal: those of the day it was recorded
        # while it is a replay, those overhead otherwise.
        visible_sats.set_demo(source.demo)

        f_start_hz, f_step_hz, psd_db = compute_psd(block, fs_hz)

        iq = np.ascontiguousarray(block[:IQ_PREVIEW_SAMPLES], dtype=np.complex64)
        psd_db = np.ascontiguousarray(psd_db, dtype=np.float32)

        # Published when the block is due, not when this work happens to end.
        source.hold()

        header = json.dumps({
            "t": datetime.now().timestamp(),
            "fs_hz": float(fs_hz),
            "f_center_hz": float(f_center_hz),
            "n_block": int(block.size),
            # The recording stands in for the capture service: tells the
            # dashboard the plots are not a live signal.
            "demo": source.demo,
            "n_iq": int(iq.size),
            "rms": float(np.abs(block).std()),
            "psd_f_start_hz": f_start_hz,
            "psd_f_step_hz": f_step_hz,
            # The tracker calls the elevation angle "altitude", which on the
            # wire would read as a height above the ground; renamed here so a
            # consumer cannot plot metres as degrees. Rounded because a tenth
            # of a degree is already finer than the plot, and the untruncated
            # floats are most of this frame's header.
            "visible": [{"prn": int(sat["prn"]),
                        "az_deg": round(float(sat["azimuth"]), 1),
                        "el_deg": round(float(sat["altitude"]), 1)}
                        for sat in visible_sats.snapshot()],
        }).encode("utf-8")

        message = b"".join([
            len(header).to_bytes(4, "little"),
            header,
            iq.tobytes(),
            psd_db.tobytes(),
        ])
        
        publisher.send(message)
    
    
def start_processing_signal(fs_hz, f_center_hz, block_s, visible_sats: VisibleSatellites):
    """
        Run the endless processing in a background thread; report failures to the terminal.
    
        Takes the caller's VisibleSatellites rather than starting its own: the
        tracker's construction is two HTTP lookups, and a second instance would
        give the skyplot and the acquisition loop two skies that disagree.
    """
    
    STOP.clear()
    PROCESSING_ERROR.clear()
    def run():
        try:
            _process_signal(fs_hz, f_center_hz, block_s, visible_sats)
        except Exception as e:
            PROCESSING_ERROR.append(str(e))
            print(f"ERROR: signal processing failed: {e}", file=sys.stderr)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread

def stop_processing_signal():
    STOP.set()