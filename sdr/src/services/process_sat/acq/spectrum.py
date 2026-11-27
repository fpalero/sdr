import numpy as np
from scipy.signal import welch

# Samples per Welch segment. Over a full acquisition block (N-NONCOH *
# n_samples) this averages enough segments to give a smooth curve.
PSD_NFFT = 512


def compute_psd(samples, fs_hz, nfft=PSD_NFFT):
    """
    Power spectral density of a block of complex baseband samples, as a
    display-ready curve.

    The frequency axis is uniform, so it is described by its first bin and
    its step instead of being sent bin by bin.

    Parameters:
        samples: complex baseband samples
        fs_hz: sampling frequency [Hz]
        nfft: samples per Welch segment

    Returns:
        f_start_hz: frequency of the first bin, relative to the carrier [Hz]
        f_step_hz: spacing between bins [Hz]
        psd_db: power spectral density per bin [dB], float32
    """
    nperseg = min(int(nfft), len(samples))

    # detrend=False keeps the DC bin: the LO-leakage spike at the centre
    # frequency is worth seeing on a spectrum plot. (scipy accepts False
    # here; its type stub only declares str.)
    freqs_hz, psd = welch(samples, fs=fs_hz, nperseg=nperseg,
                          return_onesided=False,
                          detrend=False)  # pyright: ignore[reportArgumentType]

    # welch returns the negative frequencies after the positive ones: shift
    # them into ascending order so the curve can be plotted as-is.
    freqs_hz = np.fft.fftshift(freqs_hz)
    psd = np.fft.fftshift(psd)

    # Floor the PSD before the log so that empty bins cannot produce -inf.
    psd_db = 10.0 * np.log10(np.maximum(psd, np.finfo(np.float64).tiny))

    f_step_hz = float(freqs_hz[1] - freqs_hz[0]) if len(freqs_hz) > 1 else 0.0

    return float(freqs_hz[0]), f_step_hz, psd_db.astype(np.float32)
