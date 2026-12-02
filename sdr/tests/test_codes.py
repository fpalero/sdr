import numpy as np
import pytest

from sdr.src.services.process_sat.codes.gps_code import (
    GPS_CA_CODE_CHIPS, compute_gps_ca_code, get_local_code)
from sdr.src.services.process_sat.codes.resample import resample_code


@pytest.mark.parametrize("prn", [1, 15, 32])
def test_ca_code_is_1023_bipolar_chips(prn):
    code = compute_gps_ca_code(prn)

    assert len(code) == GPS_CA_CODE_CHIPS
    assert set(np.unique(code)) <= {-1.0, 1.0}


def test_ca_code_prn1_starts_with_octal_1440():
    # IS-GPS-200 Table 3-Ia: the first 10 chips of PRN 1 are 1100100000,
    # and a logic 1 is -1 in bipolar.
    bits = (compute_gps_ca_code(1)[:10] < 0).astype(int)

    assert "".join(map(str, bits)) == "1100100000"


def test_ca_code_autocorrelation_is_a_gold_code():
    code = compute_gps_ca_code(7)

    corr = np.array([np.dot(code, np.roll(code, k)) for k in range(len(code))])

    assert corr[0] == 1023
    # A Gold code of length 1023 only takes these three off-peak values.
    assert set(corr[1:]) <= {-1, 63, -65}


def test_ca_codes_of_different_prns_are_nearly_orthogonal():
    a, b = compute_gps_ca_code(3), compute_gps_ca_code(4)

    corr = np.array([np.dot(a, np.roll(b, k)) for k in range(len(a))])

    assert np.abs(corr).max() <= 65


def test_resample_at_the_chip_rate_returns_the_code():
    code = np.array([1, -1, -1, 1])

    out = resample_code(code, 4, fs_hz=4.0, chip_rate_hz=4.0, code_phase_chips=0)

    assert list(out) == list(code)


def test_resample_repeats_each_chip_when_oversampling():
    code = np.array([1, -1])

    out = resample_code(code, 4, fs_hz=4.0, chip_rate_hz=2.0, code_phase_chips=0)

    assert list(out) == [1, 1, -1, -1]


def test_resample_wraps_around_the_code_period():
    code = np.array([1, -1, 1])

    out = resample_code(code, 6, fs_hz=3.0, chip_rate_hz=3.0, code_phase_chips=0)

    assert list(out) == [1, -1, 1, 1, -1, 1]


def test_resample_starts_at_the_code_phase():
    code = np.array([1, 2, 3, 4])

    out = resample_code(code, 2, fs_hz=1.0, chip_rate_hz=1.0, code_phase_chips=2)

    assert list(out) == [3, 4]


def test_local_code_has_one_integration_of_samples():
    code = compute_gps_ca_code(1)

    local = get_local_code(code, 2048, 2.048e6, 1.023e6)

    assert len(local) == 2048
    assert local[0] == code[0]
