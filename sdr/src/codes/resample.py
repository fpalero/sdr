import numpy as np

def resample_code(code, n_samples, fs_hz, chip_rate_hz, code_phase_chips):
    """
    Sample a periodic code at the receiver sampling frequency.

    Parameters:
        code: array of code chips (+1/-1), one value per chip
        n_samples: number of samples of the resampled code
        fs_hz: sampling frequency [Hz]
        chip_rate_hz: chip rate of the code [Hz]
        code_phase_chips: code phase of the first sample [chips]

    Returns:
        resampled_code: array of n_samples values (+1/-1)
    """
    code = np.asarray(code)
    n_code = len(code)

    # Step 1: Sampling instants of the output samples [s]
    k = np.arange(n_samples)
    t = k / fs_hz

    # Step 2: Code phase of every sample [chips]
    phase_chips = code_phase_chips + chip_rate_hz * t

    # Step 3: Index of the chip of every sample, wrapped modulo the code length
    chip_idx = np.floor(phase_chips).astype(np.int64) % n_code

    # Step 4: Value of the chip of every sample
    resampled_code = code[chip_idx]

    return resampled_code