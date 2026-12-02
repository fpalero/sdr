import sys
import threading
import time
from pathlib import Path

import numpy as np
import zmq
from rtlsdr import RtlSdr
import pyudev

from ..streams.streams import create_publisher, QueueType

# Resolved against this module, not the working directory, so the replay
# works wherever the process is started from.
SAMPLE_BIN = Path(__file__).resolve().parents[2] / "data" / "iq_signal_28_11_2026_1129.bin"
RTL_USB_IDS = {("0bda", "2838"), ("0bda", "2832")}
COMPLEX64_BYTES = 8
STOP = threading.Event()
READ_SAMPLES_FILES = threading.Event()
CAPTURE_ERROR = []
_THREAD = None

def get_samples_from_file(f, num_samples):
    """
    Reads samples from the recorded file, wrapping to the start at its end.

    Returns:
        np.ndarray: An array of complex samples read from the file.

    Raises:
        ValueError: if the file holds fewer than num_samples samples.
    """
    num_bytes = num_samples * COMPLEX64_BYTES
    data = f.read(num_bytes)
    if len(data) < num_bytes:
        f.seek(0)
        data = f.read(num_bytes)
    if len(data) < num_bytes:
        raise ValueError(f"{SAMPLE_BIN} holds fewer than {num_samples} samples")

    return np.frombuffer(data, dtype=np.complex64)

def get_samples(sdr, f, num_samples):
    """
    Reads a specified number of samples from the RTL-SDR device, or from the
    recorded file while READ_SAMPLES_FILES is set.

    Args:
        num_samples (int): The number of samples to read.

    Returns:
        np.ndarray: An array of complex samples.
    """
    if READ_SAMPLES_FILES.is_set():
        return get_samples_from_file(f, num_samples)

    return sdr.read_samples(num_samples)

def stream_rtlsdr(socket, sample):
    socket.send(sample.tobytes())

def is_rtl_sdr(device):
    """Whether a udev USB device is an RTL-SDR dongle (the kernel's PRODUCT is vendor/product/bcd in unpadded hex)."""
    ids = device.get("PRODUCT", "").split("/")
    return len(ids) >= 2 and (ids[0].zfill(4), ids[1].zfill(4)) in RTL_USB_IDS

def monitoring_rtl_usb():
    """
    Watches the USB bus for the RTL-SDR being unplugged or plugged back in.
    Unplugging switches the capture to the recorded file; plugging it back
    switches it to the device again.
    """
    context = pyudev.Context()
    monitor = pyudev.Monitor.from_netlink(context)
    monitor.filter_by(subsystem='usb', device_type='usb_device')

    def log_event(device):
        if not is_rtl_sdr(device):
            return

        if device.action == 'remove':
            print("RTL-SDR device disconnected. Replaying the recorded signal.", file=sys.stderr)
            READ_SAMPLES_FILES.set()

        elif device.action == 'add':
            print("RTL-SDR device connected.", file=sys.stderr)
            READ_SAMPLES_FILES.clear()

    observer = pyudev.MonitorObserver(monitor, log_event)
    observer.start()

    return observer  # Return the observer so it can be stopped later if needed

def get_sdr_device(freq, rate, gain, bias_t):
    """
    Initializes and returns an RTL-SDR device instance.

    Returns:
        RtlSdr: The configured device, or None (with READ_SAMPLES_FILES set)
        when it cannot be opened.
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

    # LibUSBError is an OSError: only the hardware being unavailable falls
    # back to the file, a bad gain or rate is a configuration error to report.
    except OSError as e:
        print(f"RTL-SDR unavailable ({e}). Replaying {SAMPLE_BIN.name}.", file=sys.stderr)
        READ_SAMPLES_FILES.set()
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

def capture_rtlsdr(freq, rate, gain, duration, bias_t):
    context = zmq.Context()
    publisher = create_publisher(context, QueueType.SIGNAL)
    observer = None
    sdr = None
    f = None

    try:
        # Monitor the USB bus in a separate thread
        observer = monitoring_rtl_usb()

        # 5. CÁCULO DE MUESTRAS Y BUCLE DE CAPTURA
        n = int(rate * duration)
        print(f"Capturing {n} samples ({duration}s @ {rate/1e6:.3f} MSps)...", flush=True)

        chunk = 256 * 1024  # ~0.125 s a 2.048 MSps
        parts = []
        remaining = n
        replay = None  # source of the block being assembled

        while not STOP.is_set():
            # 1. Instanciar el dispositivo (también al volver a conectarlo)
            if sdr is None and not READ_SAMPLES_FILES.is_set():
                sdr = get_sdr_device(freq, rate, gain, bias_t)

            # The handle of an unplugged device is dead: release it.
            if sdr is not None and READ_SAMPLES_FILES.is_set():
                close_sdr_device(sdr, bias_t)
                sdr = None

            # A block never mixes the device with the recording: the phase
            # jumps at the seam and would read as noise.
            if replay != READ_SAMPLES_FILES.is_set():
                replay = READ_SAMPLES_FILES.is_set()
                parts.clear()
                remaining = n

            if replay and f is None:
                f = open(SAMPLE_BIN, 'rb')

            take = min(chunk, remaining)

            try:
                raw_samples = get_samples(sdr, f, take)
            except OSError as e:
                # Unplugged mid-read, before the udev event arrived.
                print(f"RTL-SDR read failed ({e}). Replaying {SAMPLE_BIN.name}.", file=sys.stderr)
                READ_SAMPLES_FILES.set()
                continue

            parts.append(np.asarray(raw_samples, dtype=np.complex64))
            remaining -= take

            if remaining <= 0:
                remaining = n
                block = np.concatenate(parts) if len(parts) > 1 else parts[0]
                stream_rtlsdr(publisher, block)
                parts.clear()

            if replay:
                # The file reads at disk speed: pace it like the dongle.
                STOP.wait(take / rate)

    finally:
        if sdr is not None:
            close_sdr_device(sdr, bias_t)
        if f is not None:
            f.close()
        if observer is not None:
            observer.stop()
        publisher.close(linger=0)
        context.term()

def start_capture_rtlsdr(freq, rate, gain, duration, bias_t=False):
    """
    Run the endless capture in a background thread; report failures to the terminal.

    The capture reads the RTL-SDR, and replays the recorded file while the
    dongle is unplugged so that the stream downstream never stops.
    """
    global _THREAD
    STOP.clear()
    READ_SAMPLES_FILES.clear()  # Asegura que el evento esté limpio si se reinicia
    CAPTURE_ERROR.clear()
    def run():
        try:
            capture_rtlsdr(freq, rate, gain, duration, bias_t)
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
