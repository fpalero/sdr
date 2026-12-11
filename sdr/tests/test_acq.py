import numpy as np
import pytest

from sdr.src.services.process_sat.acq.acq import (
    ACCUMULATE_SPACE, accumulate_search_space_exact, accumulate_search_space_roll_batch, build_search_space)

FS_HZ, BLOCK_LEN, N_BLOCKS, N_DELAYS = 2.048e6, 2048, 3, 2000


def _signal(seed=0):
    rng = np.random.default_rng(seed)
    samples = rng.normal(size=N_BLOCKS * BLOCK_LEN) + 1j * rng.normal(size=N_BLOCKS * BLOCK_LEN)
    return samples, rng.choice([-1.0, 1.0], size=BLOCK_LEN)


def _per_bin_search(samples, local_code, carrier_freqs_hz):
    return sum(build_search_space(samples[i * BLOCK_LEN:(i + 1) * BLOCK_LEN], local_code,
                                  carrier_freqs_hz, FS_HZ)[:, :N_DELAYS]
               for i in range(N_BLOCKS))


def test_exact_search_matches_the_per_bin_search():
    # build_search_space mixes, correlates and takes the power one bin at a
    # time; the exact search does the same for all the bins at once, so the
    # two must agree, including for a Doppler that falls between FFT bins.
    samples, local_code = _signal()
    carrier_freqs_hz = np.array([-9000.0, -125.0, 0.0, 37.5, 9000.0])

    search_space, last_block = accumulate_search_space_exact(samples, local_code, carrier_freqs_hz,
                                                             {"N-NONCOH": N_BLOCKS}, FS_HZ, N_DELAYS)

    np.testing.assert_allclose(search_space, _per_bin_search(samples, local_code, carrier_freqs_hz), rtol=1e-9)
    np.testing.assert_array_equal(last_block, samples[(N_BLOCKS - 1) * BLOCK_LEN:][:N_DELAYS])


def test_roll_batch_search_matches_the_per_bin_search_on_whole_fft_bins():
    # A carrier of k FFT bins (1 kHz each here) is a shift of the spectrum by k,
    # in the direction that removes it: negative and positive Dopplers alike.
    samples, local_code = _signal(1)
    carrier_freqs_hz = np.array([-9000.0, -3000.0, -1000.0, 0.0, 1000.0, 4000.0, 9000.0])

    search_space, last_block = accumulate_search_space_roll_batch(samples, local_code, carrier_freqs_hz,
                                                                  {"N-NONCOH": N_BLOCKS}, FS_HZ, N_DELAYS)

    np.testing.assert_allclose(search_space, _per_bin_search(samples, local_code, carrier_freqs_hz), rtol=1e-9)
    np.testing.assert_array_equal(last_block, samples[(N_BLOCKS - 1) * BLOCK_LEN:][:N_DELAYS])


def test_roll_batch_refuses_a_carrier_between_two_fft_bins():
    samples, local_code = _signal()

    with pytest.raises(ValueError, match="FFT bin"):
        accumulate_search_space_roll_batch(samples, local_code, np.array([0.0, 125.0]),
                                           {"N-NONCOH": N_BLOCKS}, FS_HZ, N_DELAYS)


def test_the_coarse_search_rolls_and_the_fine_search_is_exact():
    assert ACCUMULATE_SPACE == {"COARSE": accumulate_search_space_roll_batch,
                                "FINE": accumulate_search_space_exact}
