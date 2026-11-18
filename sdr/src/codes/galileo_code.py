import os
import sys
import numpy as np
import scipy

from sdr.src.codes.resample import resample_code


# Galileo E1 primary code: 4092 chips at 1.023 MHz (period of 4 ms)
GAL_E1_CODE_CHIPS = 4092
GAL_E1_CHIP_RATE_HZ = 1.023e6

def compute_gal_e1_boc_code(memory_code):
    """
    Build the Galileo E1 code with the BOC(1,1) subcarrier from the primary
    memory code (Galileo OS SIS ICD, section 2.3).

    The BOC(1,1) subcarrier is a square wave of one period per chip: every
    chip is split into two half chips, +chip and -chip.

    Parameters:
        memory_code: array of 4092 primary code bits (0/1)

    Returns:
        boc_code: array of 8184 half chips (+1/-1), at 2.046 MHz
    """
    # Step 1: Bits to bipolar chips: 0 -> +1, 1 -> -1
    chips = 1 - 2 * np.array(memory_code, dtype=int)

    # Step 2: Two half chips per chip, with opposite signs
    boc_code = np.zeros(2 * len(chips))
    boc_code[0::2] = chips
    boc_code[1::2] = -chips

    return boc_code

def read_gal_codes(code_file_path):
    """
    Read the Galileo E1C primary codes (MATLAB file with a matrix "code",
    one row of 4092 bits per PRN).

    Parameters:
        code_file_path: path to the code file (INP/CODES/)

    Returns:
        gal_codes: array (n_prns, 4092) of code bits (0/1); row i is PRN i+1
    """
    if not os.path.isfile(code_file_path):
        sys.exit("ERROR: Galileo code file not found: %s" % code_file_path)

    return scipy.io.loadmat(code_file_path)["code"]

def get_local_code(code, n_samples, fs_hz, rep_fs_hz ):
    """
    Local code replica of one coherent integration.

    For Galileo E1, the BOC(1,1) code is zero-padded to twice the length:
    the 4 ms code period may contain a sign change (secondary code), so the
    replica is correlated with 8 ms of samples and only the first 4 ms of
    code delays are kept (no circular correlation across the change).

    Parameters:
        code: satellite pseudorange code (bipolar +1/-1)
        n_samples: samples of one coherent integration
        fs_hz: sampling frequency [Hz]
        rep_fs_hz: replica sampling frequency [Hz]
        
    Returns:
        local_code: local code replica (n_samples for GPS, 2 n_samples for
                    Galileo)
    """
    
    local_code = resample_code(code, n_samples, fs_hz, rep_fs_hz, 0)
    return np.concatenate([local_code, np.zeros(n_samples)])
    
    