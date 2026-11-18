from sdr.src.acq.acq import acquire_prn
from sdr.src.codes.gps_code import get_local_code


GPS = list(range(1, 33))
GAL = list(range(1, 37))

def acq_gps(samples, params, raw):
    """Acquire GPS signals from the samples."""
    for prn in GPS:
        local_code = get_local_code(prn, 1023, 1.023e6, 1.023e6)
        
        acquire_prn(samples, local_code, params, raw["FS-HZ"], raw["FIF-HZ"])
