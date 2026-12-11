#!/usr/bin/env python3

########################################################################
# acq.py:
# This is the Acquisition (ACQ) Module of SIGNUS tool: search of the
# GPS L1 C/A and Galileo E1 signals in the raw samples
#
#  Project:        SIGNUS
#  File:           acq.py
#
#   Author: GNSS Academy
#   Copyright GNSS Academy
#
# Purpose:
#   For every PRN, the module builds the search space (ambiguity
#   function): the correlation power between the incoming samples and a
#   local replica of the code and the carrier, for every Doppler bin and
#   every code delay. The code delays are searched in parallel with an
#   FFT correlation. The signal is detected when the peak of the search
#   space exceeds a threshold set for a probability of false alarm, and
#   the peak gives the Doppler frequency and the code delay that
#   initialize the tracking.
#
# This module only computes: the samples are read and the results
# written by acq_out.py.
########################################################################

import numpy as np
import scipy.fft
from scipy.special import gammainccinv

from ..codes.resample import resample_code


def compute_doppler_grid(max_offset_hz, step_hz):
    """
    Doppler bins of a search, centred on zero.

    Parameters:
        max_offset_hz: maximum Doppler offset [Hz]
        step_hz: Doppler bin size [Hz]

    Returns:
        doppler_grid_hz: array of Doppler offsets [Hz], from -max to +max
    """
    n_bins_per_side = int(round(max_offset_hz / step_hz))

    return np.arange(-n_bins_per_side, n_bins_per_side + 1) * step_hz


def build_search_space(samples, local_code, carrier_freqs_hz, fs_hz):
    """
    Compute the search space (ambiguity function) of one coherent
    integration: correlation power for every carrier frequency bin and
    every code delay, with a parallel code-phase search (FFT correlation).

    Parameters:
        samples: incoming samples of the coherent integration
        local_code: local code replica (same length as samples)
        carrier_freqs_hz: carrier frequencies of the bins [Hz] (intermediate frequency + Doppler)
        fs_hz: sampling frequency [Hz]

    Returns:
        search_space: array (n_bins, n_samples) of correlation power values; the column is the code delay [samples]
    """
    # Step 1: Spectrum of the local code, conjugated: the product of the
    #         spectra is then a correlation (not a convolution)
    local_prn_spectrum = np.conj(np.fft.fft(local_code))
    # Step 2: Sampling instants [s]
    k_samples = np.arange(len(samples))
    t_samples = k_samples/fs_hz
    # Step 3: Correlation for every carrier frequency bin
    search_space = np.zeros((len(carrier_freqs_hz), len(samples)))

    for i, f in enumerate(carrier_freqs_hz):
    # Step 3a: Carrier wipe-off: mix the samples with the local carrier
        sample_without_carrier = samples * np.exp(-1j * 2 * np.pi * f * t_samples)
    # Step 3b: Correlation with the local code for all the code delays
    #          at once: IFFT of the product of the spectra
        cross_correlation = np.fft.ifft(np.fft.fft(sample_without_carrier) * local_prn_spectrum)
        search_space[i, :] = np.abs(cross_correlation)**2
    # Step 4: Correlation power
    return search_space


def select_threshold_chi_square(n_noncoh, pfa_bin):
    """
    Normalized detection threshold of a search space bin for a probability
    of false alarm.

    Without signal, the power of a bin divided by the noise variance of
    the correlation (per I/Q component) is a chi-square variable with
    2 n_noncoh degrees of freedom. Its probability of exceeding a
    threshold Th (upper tail) is the regularized upper incomplete gamma
    function Q(n_noncoh, Th / 2) (scipy.special.gammaincc). The threshold
    is the solution of Q(n_noncoh, Th / 2) = pfa_bin.

    The solution is computed directly and robustly with the inverse
    regularized upper incomplete gamma function (scipy.special.gammainccinv):
    x = gammainccinv(n_noncoh, pfa_bin) solves Q(n_noncoh, x) = pfa_bin,
    so the normalized threshold is Th = 2 x.

    Parameters:
        n_noncoh: number of non-coherent integrations
        pfa_bin: probability of false alarm of one bin

    Returns:
        threshold: normalized threshold (to be multiplied by the noise variance)
    """
    # Direct, robust solution via the inverse regularized upper incomplete
    # gamma: x = gammainccinv(n_noncoh, pfa_bin) solves Q(n_noncoh, x) = pfa_bin,
    # so the normalized threshold is Th = 2 x.
    return 2.0 * gammainccinv(n_noncoh, pfa_bin)


def estimate_noise_variance(samples, carrier_freq_hz, fs_hz, replica_rate_hz):
    """
    Estimate the noise variance of the correlation (per I/Q component), to
    scale the normalized detection threshold to the noise floor of the
    data.

    The samples are correlated with a random code that is not present in
    the signal: the result is only noise.

    Parameters:
        samples: incoming samples of one coherent integration
        carrier_freq_hz: carrier frequency of the correlation [Hz]
        fs_hz: sampling frequency [Hz]
        replica_rate_hz: chip rate of the random code [Hz]

    Returns:
        noise_variance: noise variance of the correlation per I/Q component
    """
    # Step 1: Random bipolar code (+1/-1), with a fixed seed so that every
    #         call uses the same code (a generator seeded with 0, local so the
    #         process-wide numpy generator is left alone)
    n_chips = np.round(len(samples)*replica_rate_hz/fs_hz)
    chips = np.random.default_rng(0).integers(0, 2, size=int(n_chips))
    code = 1 - 2 * chips

    # Step 2: Random code sampled at the sampling frequency
    random_code = resample_code(code, len(samples), fs_hz, replica_rate_hz, 0)

    # Step 3: Correlation power at a single carrier frequency, for all the
    #         code delays
    carrier_freq_hz_array = np.atleast_1d(carrier_freq_hz)

    power = build_search_space(samples, random_code, carrier_freq_hz_array, fs_hz)[0]

    # Step 4: Keep one code delay per chip: correlation values closer than
    #         one chip are not independent
    sample_per_chip = int(np.round(fs_hz/replica_rate_hz))
    independent_power = power[0::sample_per_chip]

    # Step 5: The mean power of a complex noise is twice the variance of
    #         each component

    return np.mean(independent_power)/2 # noise variance


def accumulate_search_space_exact(samples, local_code, carrier_freqs_hz, params, fs_hz, n_delays):
    """
    Search space of the non-coherent integration: sum of the search spaces
    of N-NONCOH consecutive coherent integrations. Any carrier frequency is
    searched exactly, at the cost of one FFT per Doppler bin and block.

    Parameters:
        samples: incoming samples (at least N-NONCOH blocks of the length of the local code)
        local_code: local code replica
        carrier_freqs_hz: carrier frequencies of the bins [Hz]
        params: acquisition parameters of the constellation
        fs_hz: sampling frequency [Hz]
        n_delays: number of code delays kept [samples]

    Returns:
        search_space: array (n_bins, n_delays) of accumulated power
        last_block: samples of the last coherent integration (n_delays)
    """
    block_len = len(local_code)

    # Step 1: Spectrum of the local code, conjugated (see build_search_space).
    #         The same for every block and every bin: computed once
    local_prn_spectrum = np.conj(scipy.fft.fft(local_code))
    # Step 2: Local carrier of every bin at once, at its exact frequency (no
    #         rounding to an FFT bin): row i is the carrier of carrier_freqs_hz[i].
    #         The same for every block: computed once
    t_samples = np.arange(block_len)/fs_hz
    carrier_matrix = np.exp(-1j * 2 * np.pi * carrier_freqs_hz[:, None] * t_samples[None, :])

    search_space = np.zeros((len(carrier_freqs_hz), n_delays))
    for i_block in range(params["N-NONCOH"]):
        block = samples[i_block * block_len:(i_block + 1) * block_len]
        # Step 3: Carrier wipe-off, correlation and power for all the bins in
        #         one call each: the FFTs run along the time axis, and over
        #         all the cores
        mixed = block[None, :] * carrier_matrix
        cross_correlation = scipy.fft.ifft(scipy.fft.fft(mixed, axis=1, workers=-1) * local_prn_spectrum[None, :],
                                           axis=1, workers=-1)
        search_space += np.abs(cross_correlation[:, :n_delays])**2

    return search_space, block[:n_delays]


def accumulate_search_space_roll_batch(samples, local_code, carrier_freqs_hz, params, fs_hz, n_delays):
    """
    Same search space as accumulate_search_space_exact, for carriers that are
    a whole number of FFT bins: removing a carrier of k bins is then a
    circular shift of the spectrum by k, so the block is transformed once and
    every Doppler bin takes its shifted copy, instead of one FFT per bin.

    A bin of the FFT of a coherent integration is fs/len(local_code) = 1/T_coh
    wide (1 kHz for 1 ms). A carrier between two bins cannot be shifted to,
    and rounding it would search the wrong frequency, so it is refused.

    Parameters:
        samples: incoming samples (at least N-NONCOH blocks of the length of the local code)
        local_code: local code replica
        carrier_freqs_hz: carrier frequencies of the bins [Hz]; every one a multiple of the FFT bin
        params: acquisition parameters of the constellation
        fs_hz: sampling frequency [Hz]
        n_delays: number of code delays kept [samples]

    Returns:
        search_space: array (n_bins, n_delays) of accumulated power
        last_block: samples of the last coherent integration (n_delays)

    Raises:
        ValueError: a carrier frequency is not a multiple of the FFT bin
    """
    block_len = len(local_code)

    # Step 1: Shift of every bin, in FFT bins
    fft_bin_hz = fs_hz / block_len
    shifts = carrier_freqs_hz / fft_bin_hz
    shift_bins = np.rint(shifts).astype(int)
    off_bin = ~np.isclose(shifts, shift_bins, rtol=0, atol=1e-6)
    if off_bin.any():
        raise ValueError("carriers of %s Hz are not multiples of the %g Hz FFT bin (fs/block length): "
                         "the Doppler step and the intermediate frequency have to be"
                         % (carrier_freqs_hz[off_bin][:3], fft_bin_hz))

    # Step 2: Spectrum of the local code, conjugated (see build_search_space)
    local_prn_spectrum = np.conj(scipy.fft.fft(local_code))
    # Step 3: Mixing with exp(-j 2 pi k n/N) moves bin m + k of the block
    #         spectrum to bin m, so row i of the shifted spectra reads the
    #         block spectrum at (m + k_i) mod N. One index matrix for every
    #         block: computed once
    roll_indices = (np.arange(block_len)[None, :] + shift_bins[:, None]) % block_len

    search_space = np.zeros((len(carrier_freqs_hz), n_delays))
    for i_block in range(params["N-NONCOH"]):
        block = samples[i_block * block_len:(i_block + 1) * block_len]
        # Step 4: One FFT of the block, every shifted copy at once, then
        #         correlation and power for all the bins in one call
        shifted_ffts = scipy.fft.fft(block)[roll_indices]
        cross_correlation = scipy.fft.ifft(shifted_ffts * local_prn_spectrum[None, :], axis=1, workers=-1)
        search_space += np.abs(cross_correlation[:, :n_delays])**2

    return search_space, block[:n_delays]


# The algorithm of each Doppler search, all with the signature above. The
# coarse search spans the whole Doppler range at the step of the configuration,
# which is a whole number of FFT bins, so it shifts the spectrum. The fine
# search sweeps a coarse bin in steps of a few Hz, which no shift of the
# spectrum can reach, so it removes the carrier exactly.
ACCUMULATE_SPACE = {
    "COARSE": accumulate_search_space_roll_batch,
    "FINE": accumulate_search_space_exact,
}


def compute_peak_estimates(search_space, doppler_grid_hz, params, fs_hz):
    """
    Doppler frequency and code delay of the peak of a search space.

    Parameters:
        search_space: array (n_bins, n_delays) of correlation power
        doppler_grid_hz: Doppler of the bins [Hz]
        params: acquisition parameters of the constellation
        fs_hz: sampling frequency [Hz]

    Returns:
        peak: dict with
              POWER: correlation power of the peak
              DOPPLER-BIN: Doppler bin of the peak
              DELAY-INDEX: code delay of the peak [samples]
              DOPPLER-HZ: Doppler frequency [Hz]
              CODE-DELAY-CHIPS: code phase of the first sample [chips]
    """
    peak = {}
    peak["DOPPLER-BIN"], peak["DELAY-INDEX"] = np.unravel_index(np.argmax(search_space), search_space.shape)
    peak["POWER"] = search_space[peak["DOPPLER-BIN"], peak["DELAY-INDEX"]]
    peak["DOPPLER-HZ"] = doppler_grid_hz[peak["DOPPLER-BIN"]]

    # The code period starts at sample DELAY-INDEX: the first sample is
    # DELAY-INDEX samples before the start of the code, so its code phase
    # is CODE-CHIPS minus those samples in chips
    peak["CODE-DELAY-CHIPS"] = (params["CODE-CHIPS"] - peak["DELAY-INDEX"] * params["CHIP-RATE-HZ"] / fs_hz) % params["CODE-CHIPS"]

    return peak


def compute_cn0(peak_power, noise_variance, n_noncoh, coh_time_s):
    """
    Carrier-to-noise density ratio of a detected signal from the peak of
    its search space.

    Every coherent integration adds the signal power |A|^2 and the noise
    power 2 sigma^2 to the peak, so |A|^2 = peak / N - 2 sigma^2. The
    signal-to-noise ratio after the coherent integration is
    |A|^2 / (2 sigma^2), and C/N0 = SNR / T_coh.

    Parameters:
        peak_power: correlation power of the peak (accumulated over the
                    non-coherent integrations)
        noise_variance: noise variance of the correlation per I/Q component
        n_noncoh: number of non-coherent integrations
        coh_time_s: coherent integration time [s]

    Returns:
        cn0_dbhz: carrier-to-noise density ratio [dB-Hz]
    """
    signal_power = peak_power / n_noncoh - 2 * noise_variance
    if signal_power <= 0 or noise_variance <= 0:
        return float("-inf")
    snr = signal_power / (2 * noise_variance)
    if snr <= 0:
        return float("-inf")

    return 10 * np.log10(snr / coh_time_s)


def acquire_prn(samples, local_code, params, fs_hz, fif_hz, noise_variance=None):
    """
    Acquisition of one PRN: coarse search, detection and, if the signal is
    detected, fine Doppler search around the coarse Doppler.

    Parameters:
        samples: incoming samples
        local_code: local code replica (compute_local_code())
        params: acquisition parameters of the constellation
        fs_hz: sampling frequency [Hz]
        fif_hz: intermediate frequency [Hz]

    Returns:
        acq: dict with
             DETECTED: True if the peak exceeds the threshold
             PEAK: correlation power of the peak of the coarse search
             THRESHOLD: detection threshold
             DOPPLER-HZ: Doppler frequency [Hz] (fine search)
             CODE-DELAY-CHIPS: code phase of the first sample [chips] (fine search)
             CN0-DBHZ: carrier-to-noise density ratio [dB-Hz] (fine search)
             SEARCH-SPACE: coarse search space (n_bins, n_delays)
             DOPPLER-GRID-HZ: Doppler of the coarse bins [Hz]
             DOPPLER-BIN, DELAY-INDEX: peak of the coarse search space
    """
    n_delays = int(round(params["COH-TIME-S"] * fs_hz))

    # Step 1: Coarse search over the Doppler bins of the search space
    doppler_grid_hz = compute_doppler_grid(params["DOPPLER-MAX-HZ"], params["DOPPLER-STEP-HZ"])
    search_space, last_block = ACCUMULATE_SPACE["COARSE"](samples, local_code, fif_hz + doppler_grid_hz,
                                                          params, fs_hz, n_delays)
    peak = compute_peak_estimates(search_space, doppler_grid_hz, params, fs_hz)

    # Step 2: Detection threshold: probability of false alarm of one bin
    # (the PFA applies to the whole search space), normalized threshold
    # and noise variance of the correlation
    pfa_bin = 1 - (1 - params["PFA"]) ** (1 / search_space.size)
    if noise_variance is None:
        noise_variance = estimate_noise_variance(last_block, fif_hz, fs_hz, params["REPLICA-RATE-HZ"])
    threshold = select_threshold_chi_square(params["N-NONCOH"], pfa_bin) * noise_variance

    acq = {}
    acq["PEAK-RATIO"] = compute_peak_ratio(search_space, peak["DELAY-INDEX"], params, fs_hz)
    acq["DETECTED"] = peak["POWER"] > threshold and acq["PEAK-RATIO"] >= 2
    acq["PEAK"] = peak["POWER"]
    acq["THRESHOLD"] = threshold
    acq["SEARCH-SPACE"] = search_space
    acq["DOPPLER-GRID-HZ"] = doppler_grid_hz
    acq["DOPPLER-BIN"] = peak["DOPPLER-BIN"]
    acq["DELAY-INDEX"] = peak["DELAY-INDEX"]
    acq["DOPPLER-HZ"] = peak["DOPPLER-HZ"]
    acq["CODE-DELAY-CHIPS"] = peak["CODE-DELAY-CHIPS"]

    # Step 3: Fine search: Doppler bins of FINE-DOPPLER-STEP-HZ within one
    # coarse bin around the coarse Doppler, and C/N0 of its peak
    if acq["DETECTED"]:
        fine_grid_hz = peak["DOPPLER-HZ"] + compute_doppler_grid(params["DOPPLER-STEP-HZ"],
                                                                 params["FINE-DOPPLER-STEP-HZ"])
        fine_search_space, last_block = ACCUMULATE_SPACE["FINE"](samples, local_code, fif_hz + fine_grid_hz,
                                                                 params, fs_hz, n_delays)
        fine_peak = compute_peak_estimates(fine_search_space, fine_grid_hz, params, fs_hz)
        acq["DOPPLER-HZ"] = fine_peak["DOPPLER-HZ"]
        acq["CODE-DELAY-CHIPS"] = fine_peak["CODE-DELAY-CHIPS"]
        acq["CN0-DBHZ"] = compute_cn0(fine_peak["POWER"], noise_variance, params["N-NONCOH"], params["COH-TIME-S"])

    return acq

def compute_peak_ratio(search_space, delay_index, params, fs_hz):
    """Peak divided by the highest correlation more than one chip away."""
    n_delays = search_space.shape[1]
    exclusion = int(round(fs_hz / params["CHIP-RATE-HZ"]))   # one chip, in samples

    keep = np.ones(n_delays, dtype=bool)
    excluded = np.arange(delay_index - exclusion, delay_index + exclusion + 1)
    keep[excluded % n_delays] = False                        # the code is periodic

    return search_space[:, delay_index].max() / search_space[:, keep].max()

