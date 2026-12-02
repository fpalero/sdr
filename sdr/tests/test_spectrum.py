import numpy as np

from sdr.src.services.process_sat.acq.spectrum import compute_psd

FS_HZ = 2.048e6


def tone(freq_hz, n=8192):
    t = np.arange(n) / FS_HZ
    return np.exp(2j * np.pi * freq_hz * t).astype(np.complex64)


def test_frequency_axis_is_ascending_and_centred():
    f_start, f_step, psd_db = compute_psd(tone(0), FS_HZ, nfft=512)

    assert len(psd_db) == 512
    assert f_step == FS_HZ / 512
    assert f_start == -FS_HZ / 2


def test_psd_peaks_at_the_tone_frequency():
    f_start, f_step, psd_db = compute_psd(tone(250e3), FS_HZ, nfft=512)

    peak_hz = f_start + np.argmax(psd_db) * f_step

    assert abs(peak_hz - 250e3) <= f_step


def test_negative_frequencies_come_first():
    f_start, f_step, psd_db = compute_psd(tone(-250e3), FS_HZ, nfft=512)

    assert f_start + np.argmax(psd_db) * f_step < 0


def test_empty_bins_are_floored_not_minus_infinity():
    _, _, psd_db = compute_psd(np.zeros(1024, dtype=np.complex64), FS_HZ)

    assert np.isfinite(psd_db).all()
    assert psd_db.dtype == np.float32


def test_segment_is_shortened_for_a_short_block():
    _, _, psd_db = compute_psd(tone(0, n=100), FS_HZ, nfft=512)

    assert len(psd_db) == 100
