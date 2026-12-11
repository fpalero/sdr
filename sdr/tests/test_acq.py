import numpy as np

from sdr.src.services.process_sat.acq.acq import accumulate_search_space, build_search_space


def test_accumulate_search_space_matches_the_per_bin_search():
    # build_search_space mixes, correlates and takes the power one bin at a
    # time; accumulate_search_space does the same for all the bins at once,
    # so the two must agree, including for a Doppler that falls between FFT bins.
    rng = np.random.default_rng(0)
    fs_hz, block_len, n_blocks, n_delays = 2.048e6, 2048, 3, 2000
    samples = rng.normal(size=n_blocks * block_len) + 1j * rng.normal(size=n_blocks * block_len)
    local_code = rng.choice([-1.0, 1.0], size=block_len)
    carrier_freqs_hz = np.array([-9000.0, -125.0, 0.0, 37.5, 9000.0])

    expected = sum(build_search_space(samples[i * block_len:(i + 1) * block_len], local_code,
                                      carrier_freqs_hz, fs_hz)[:, :n_delays]
                   for i in range(n_blocks))
    search_space, last_block = accumulate_search_space(samples, local_code, carrier_freqs_hz,
                                                       {"N-NONCOH": n_blocks}, fs_hz, n_delays)

    np.testing.assert_allclose(search_space, expected, rtol=1e-9)
    np.testing.assert_array_equal(last_block, samples[(n_blocks - 1) * block_len:][:n_delays])
