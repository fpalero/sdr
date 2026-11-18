"""Minimal L1 antenna smoke-test: record IQ at 1575.42 MHz and prove signal vs noise.

Usage:
  pip install -r requirements.txt
  python3 l1_recorder.py --duration 10 --gain 40 --out l1_capture.bin
  python3 l1_recorder.py --duration 10 --gain 40 --bias-t --out l1_active.bin  # active antenna only!

Output:
  - IQ file (complex64 raw, <out>)
  - PSD plot (<out>.png)
  - RMS / dBFS power printed to stdout (compare with/without antenna)
"""
import argparse
from collections import deque
import sys
import threading
import time

import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation

BUFFER = deque()
STOP = threading.Event()
CAPTURE_ERROR = []

def create_figure(rate):
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 8))

    # Gráfico 1: Tiempo (I/Q)
    (line_i,) = ax1.plot([], [], "b-", alpha=0.6, label="In-Phase (I)")
    (line_q,) = ax1.plot([], [], "r-", alpha=0.6, label="Quadrature (Q)")
    ax1.set_xlim(0, 1000)  # Mostramos solo las primeras 1000 muestras en el tiempo para no saturar
    ax1.set_ylim(-0.05, 0.05)
    ax1.set_title("Señal en el Dominio del Tiempo (I/Q)")
    ax1.legend(loc="upper right")
    ax1.grid(True)

    # Gráfico 2: Frecuencia (FFT)
    (line_fft,) = ax2.plot([], [], "purple", linewidth=1)
    ax2.set_title("Power Spectral Density (PSD)")
    ax2.set_xlabel("Frecuencia (MHz)")
    ax2.set_ylabel("PSD (dB/Hz)")
    ax2.set_ylim(-200, -50)
    ax2.grid(True)

    plt.tight_layout()
    
    return fig, {
        "line_i": line_i,
        "line_q": line_q,
        "line_fft": line_fft,
        "ax1": ax1,
        "ax2": ax2,  # Guardamos el eje para poder modificar los límites X en vivo
    }

def capture_rtlsdr(freq, rate, gain, duration, bias_t):
    from rtlsdr import RtlSdr
    global BUFFER
    sdr = RtlSdr()
    
    try:
        sdr.sample_rate = rate
        sdr.center_freq = freq
        # gain: "auto" -> AGC, else manual dB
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
        if bias_t:
            # pyrtlsdr >= 0.3 exposes set_bias_tee
            if hasattr(sdr, "set_bias_tee"):
                sdr.set_bias_tee(True)
                time.sleep(1.0)  # let LNA settle
            else:
                print("WARNING: this pyrtlsdr has no set_bias_tee(); "
                    "run `rtl_biast -b 1` manually instead.", file=sys.stderr)
        n = int(rate * duration)
        print(f"Capturing {n} samples ({duration}s @ {rate/1e6:.3f} MSps)...", flush=True)
        # Chunked read: one giant read_samples() segfaults librtlsdr on long captures
        chunk = 256 * 1024  # ~0.125 s at 2.048 MSps
        parts = []
        remaining = n
        while True:
            take = min(chunk, remaining)
            parts.append(np.asarray(sdr.read_samples(take), dtype=np.complex64))
            remaining -= take
            
            if remaining <= 0:
                remaining = n
                BUFFER.extend(np.concatenate(parts) if len(parts) > 1 else parts[0])
                parts.clear()

            if STOP.is_set():
                break
            
    finally:
        try:
            if bias_t and hasattr(sdr, "set_bias_tee"):
                sdr.set_bias_tee(False)
        except Exception:
            pass
        sdr.close()


def _capture_worker(freq, rate, gain, duration, bias_t):
    """Run the endless capture off the GUI thread; report failures to the terminal."""
    try:
        capture_rtlsdr(freq, rate, gain, duration, bias_t)
    except Exception as e:
        CAPTURE_ERROR.append(str(e))
        print(f"ERROR: capture failed: {e}", file=sys.stderr)
        print("Checks: antenna plugged? `lsusb` shows 0bda:2838? "
            "blacklist dvb_usb_rtl28xxu? try --gain auto.", file=sys.stderr)


def stream(_, freq, rate, refresh, plot_elements):
    """Update the graphic the SDR input."""
    global BUFFER
    
    try:
        line_i = plot_elements["line_i"]
        line_q = plot_elements["line_q"]
        line_fft = plot_elements["line_fft"]
        ax1 = plot_elements["ax1"]
        ax2 = plot_elements["ax2"]
        
        N = int(rate * refresh)
        
        if len(BUFFER) < N:
            if CAPTURE_ERROR:
                # The reader died: say so on the plot instead of waiting forever.
                ax1.set_title(f"Capture stopped: {CAPTURE_ERROR[-1]}")
                return line_i, line_q, line_fft
            print(
                f"Esperando datos... Búfer actual: {len(BUFFER)} / Necesarios: {N}"
            )
            return line_i, line_q, line_fft
        
        samples_list = [BUFFER.popleft() for _ in range(N)]
        
        samples = np.asarray(samples_list, dtype=np.complex64)
        
        num_vis = min(1000, len(samples))
        line_i.set_data(np.arange(num_vis), samples[:num_vis].real)
        line_q.set_data(np.arange(num_vis), samples[:num_vis].imag)
        
        # PSD: |X|^2 / (N * rate) -> power per Hz, in dB
        fft_output = np.fft.fftshift(np.fft.fft(samples))
        PSD = np.abs(fft_output)**2/(N*rate)
        PSD_shift = 10.0*np.log10(PSD + 1e-20)

        # X axis in MHz, absolute (bin width = rate / N)
        f = (np.fft.fftshift(np.fft.fftfreq(len(fft_output), d=1 / rate)) + freq) / 1e6

        line_fft.set_data(f, PSD_shift)
        ax2.set_xlim(f[0], f[-1])
        
        
        
        
    except Exception as e:
        print(f"Error on the update: {e}")
        
    
    return line_i, line_q, line_fft
        

def main():
    ap = argparse.ArgumentParser(description="L1 (GPS 1575.42 MHz) antenna smoke test for RTL-SDR")
    ap.add_argument("--freq", type=float, default=1575.42e6)
    ap.add_argument("--rate", type=float, default=2.048e6)
    ap.add_argument("--gain", default="40", help='"auto" or dB, e.g. 40')
    ap.add_argument("--duration", type=float, default=32)
    ap.add_argument("--bias-t", action="store_true",
                    help="Enable 4.5V bias-T. ONLY with active antenna!")
    a = ap.parse_args()
    if a.bias_t:
        print("Bias-T ON (4.5V). Make sure an ACTIVE antenna is connected!", flush=True)
    try:
        refresh = a.duration/1000
        fig,plot_elements=create_figure(a.rate)
        capture = threading.Thread(
            target=_capture_worker,
            args=(a.freq, a.rate, a.gain, refresh, a.bias_t),
            daemon=True,
            name="rtlsdr-capture",
        )
        capture.start()
        ani = animation.FuncAnimation(
            fig,
            stream,
            fargs=(a.freq, a.rate, refresh, plot_elements),
            interval=refresh*1000,
            blit=False,
            cache_frame_data=False
        )
        
        try:
            plt.show()
        except KeyboardInterrupt:
            print("\nInterrupted by user.", file=sys.stderr)
        finally:
            # Stop the reader, then let it run its own finally: bias-T off + sdr.close().
            STOP.set()
            capture.join(timeout=5.0)
            if capture.is_alive():
                print("WARNING: capture thread did not stop; device may stay open.", file=sys.stderr)
            else:
                print("Capture stopped, SDR closed.", flush=True)
    except ImportError:
        print("ERROR: pyrtlsdr not installed. Run: pip install -r requirements.txt", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"ERROR: capture failed: {e}", file=sys.stderr)
        print("Checks: antenna plugged? `lsusb` shows 0bda:2838? "
            "blacklist dvb_usb_rtl28xxu? try --gain auto.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
