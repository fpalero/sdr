import sys
import threading
import time

import numpy as np
from rtlsdr import RtlSdr

# Seconds between attempts to open the dongle while it is unplugged.
RETRY_S = 2.0

STOP = threading.Event()
CAPTURE_ERROR = []
_THREAD = None

def get_sdr_device(freq, rate, gain, bias_t):
    """
    Initializes and returns an RTL-SDR device instance.

    Returns:
        RtlSdr: The configured device, or None when it cannot be opened.
    """
    sdr = None
    try:
        sdr = RtlSdr()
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

        return sdr

    # LibUSBError is an OSError: only the hardware being unavailable is
    # retried, a bad gain or rate is a configuration error to report.
    except OSError as e:
        print(f"RTL-SDR unavailable ({e}). Retrying every {RETRY_S:g} s.", file=sys.stderr)
        if sdr is not None:
            close_sdr_device(sdr, bias_t)
        return None

def close_sdr_device(sdr, bias_t):
    # Both can fail on a device that was already unplugged.
    try:
        if bias_t and hasattr(sdr, "set_bias_tee"):
            sdr.set_bias_tee(False)
    except Exception:
        pass
    try:
        sdr.close()
    except Exception:
        pass

def capture_rtlsdr(freq, rate, gain, duration, bias_t, sink):
    sdr = None

    try:
        # 5. CÁCULO DE MUESTRAS Y BUCLE DE CAPTURA
        n = int(rate * duration)
        print(f"Capturing {n} samples ({duration}s @ {rate/1e6:.3f} MSps)...", flush=True)

        chunk = 256 * 1024  # ~0.125 s a 2.048 MSps
        parts = []
        remaining = n

        while not STOP.is_set():
            # 1. Instanciar el dispositivo (también al volver a conectarlo)
            if sdr is None:
                sdr = get_sdr_device(freq, rate, gain, bias_t)
                if sdr is None:
                    STOP.wait(RETRY_S)
                    continue
                print("RTL-SDR connected.", file=sys.stderr)

            take = min(chunk, remaining)

            try:
                raw_samples = sdr.read_samples(take)
            except OSError as e:
                # Unplugged mid-read. The block in progress is dropped: it
                # would join samples from before and after the gap.
                print(f"RTL-SDR read failed ({e}). Retrying every {RETRY_S:g} s.", file=sys.stderr)
                close_sdr_device(sdr, bias_t)
                sdr = None
                parts.clear()
                remaining = n
                continue

            parts.append(np.asarray(raw_samples, dtype=np.complex64))
            remaining -= take

            if remaining <= 0:
                remaining = n
                block = np.concatenate(parts) if len(parts) > 1 else parts[0]
                sink(block)
                parts.clear()

    finally:
        if sdr is not None:
            close_sdr_device(sdr, bias_t)

def start_capture_rtlsdr(freq, rate, gain, duration, sink, bias_t=False):
    """
    Run the endless capture in a background thread; report failures to the terminal.

    Every block of rate * duration samples goes to sink(block), which runs on
    the capture thread: what happens to a block (publish it, write it to a
    file) is the caller's, not the capture's.
    """
    global _THREAD
    STOP.clear()
    CAPTURE_ERROR.clear()
    def run():
        try:
            capture_rtlsdr(freq, rate, gain, duration, bias_t, sink)
        except Exception as e:
            CAPTURE_ERROR.append(str(e))
            print(f"ERROR: capture failed: {e}", file=sys.stderr)
            print("Checks: antenna plugged? `lsusb` shows 0bda:2838? "
                "blacklist dvb_usb_rtl28xxu? try --gain auto.", file=sys.stderr)

    _THREAD = threading.Thread(target=run, daemon=True)
    _THREAD.start()
    return _THREAD

def stop_capture_rtlsdr():
    STOP.set()
    if _THREAD is not None and _THREAD is not threading.current_thread():
        _THREAD.join(timeout=5)
