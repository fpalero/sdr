import sys
import threading
import time
from datetime import datetime

import numpy as np
import zmq
from rtlsdr import RtlSdr

from sdr.src.server.streams import iq_publisher, publish_iq

STOP = threading.Event()
CAPTURE_ERROR = []

def stream_rtlsdr(socket, sample):
    socket.send(sample.tobytes())

def capture_rtlsdr(freq, rate, gain, duration, bias_t, visible):
    # 1. Instanciar el dispositivo
    sdr = RtlSdr()

    context = zmq.Context()
    socket = context.socket(zmq.PUB)
    socket.bind("tcp://*:5555")

    # Published straight from here, as each block arrives, so that the
    # display rate is set by the capture and not by the acquisition loop.
    preview = iq_publisher(context)

    try:
        # 2. CONFIGURACIÓN BASE INMEDIATA (Previene Direct Sampling por defecto)
        sdr.sample_rate = rate
        sdr.center_freq = freq

        # Le damos un instante al hardware para enganchar el PLL en modo normal
        time.sleep(1.5)

        # 3. CONFIGURACIÓN DE GANANCIA
        if isinstance(gain, str) and gain.lower() == "auto":
            sdr.set_gain(0)
            try:
                sdr.set_agc_mode(True)
            except Exception:
                pass
        else:
            try:
                sdr.set_agc_mode(False)
            except Exception:
                pass
            sdr.set_gain(float(gain))

        # 4. CONFIGURACIÓN DE BIAS-T (Alimentación de antena activa)
        if bias_t:
            if hasattr(sdr, "set_bias_tee"):
                sdr.set_bias_tee(True)
                time.sleep(1.0)  # Espera para que el LNA se estabilice
            else:
                print("WARNING: this pyrtlsdr has no set_bias_tee(); "
                    "run `rtl_biast -b 1` manually instead.", file=sys.stderr)

        # 5. CÁCULO DE MUESTRAS Y BUCLE DE CAPTURA
        n = int(rate * duration)
        print(f"Capturing {n} samples ({duration}s @ {rate/1e6:.3f} MSps)...", flush=True)

        chunk = 256 * 1024  # ~0.125 s a 2.048 MSps
        parts = []
        remaining = n

        while True:
            take = min(chunk, remaining)
            parts.append(np.asarray(sdr.read_samples(take), dtype=np.complex64))
            remaining -= take

            if remaining <= 0:
                remaining = n
                block = np.concatenate(parts) if len(parts) > 1 else parts[0]
                stream_rtlsdr(socket, block)
                # Read once per block, not once per run: the tracker's
                # thread swaps the whole tuple under its own lock, so this
                # is a pointer read, and taking it here is what lets the
                # skyplot turn at the capture rate instead of the scan's.
                publish_iq(preview, block, t=datetime.now().timestamp(),
                           fs_hz=rate, f_center_hz=freq,
                           visible_sats=visible.snapshot())
                parts.clear()

            if STOP.is_set():
                break

    finally:
        try:
            if bias_t and hasattr(sdr, "set_bias_tee"):
                sdr.set_bias_tee(False)
        except Exception:
            pass
        socket.close(linger=0)
        preview.close(linger=0)
        context.term()
        sdr.close()

def start_capture_rtlsdr(freq, rate, gain, duration, bias_t, visible):
    """
    Run the endless capture in a background thread; report failures to the terminal.

    Takes the caller's VisibleSatellites rather than starting its own: the
    tracker's construction is two HTTP lookups, and a second instance would
    give the skyplot and the acquisition loop two skies that disagree.
    """
    STOP.clear() # Asegura que el evento esté limpio si se reinicia
    def run():
        try:
            capture_rtlsdr(freq, rate, gain, duration, bias_t, visible)
        except Exception as e:
            CAPTURE_ERROR.append(str(e))
            print(f"ERROR: capture failed: {e}", file=sys.stderr)
            print("Checks: antenna plugged? `lsusb` shows 0bda:2838? "
                "blacklist dvb_usb_rtl28xxu? try --gain auto.", file=sys.stderr)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread

def stop_capture_rtlsdr():
    STOP.set()
