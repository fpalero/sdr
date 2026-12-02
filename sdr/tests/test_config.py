import pytest

from sdr.src.config.config import load_config, read_config

SHIPPED_CFG = "sources/config/signus.cfg"

REQUIRED = """\
RAW_FS_HZ 2.048e6
RAW_FIF_HZ 0
ACQ_GPS_COH_TIME_S 0.001
ACQ_GPS_N_NONCOH 10
ACQ_GPS_DOPPLER_MAX_HZ 9000
ACQ_GPS_DOPPLER_STEP_HZ 125
ACQ_GPS_FINE_DOPPLER_STEP_HZ 10
ACQ_GPS_PFA 0.001
"""


def write(tmp_path, text):
    path = tmp_path / "test.cfg"
    path.write_text(text)
    return str(path)


def test_read_config_skips_comments_and_blank_lines(tmp_path):
    path = write(tmp_path, "# header\n\nA 1  # trailing comment\n   \nB x\n")

    assert read_config(path) == {"A": "1", "B": "x"}


def test_read_config_keeps_several_values_as_a_list(tmp_path):
    assert read_config(write(tmp_path, "LIST 1 2 3\n")) == {"LIST": ["1", "2", "3"]}


def test_read_config_rejects_a_key_without_value(tmp_path):
    with pytest.raises(ValueError):
        read_config(write(tmp_path, "ALONE\n"))


def test_read_config_rejects_a_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_config(str(tmp_path / "nope.cfg"))


def test_load_config_converts_the_values_to_numbers(tmp_path):
    params = load_config(write(tmp_path, REQUIRED))

    assert params["RAW-FS-HZ"] == 2.048e6
    assert params["CAPTURE-RATE-HZ"] == params["REPLICA-RATE-HZ"] == 2.048e6
    assert params["N-NONCOH"] == 10 and isinstance(params["N-NONCOH"], int)
    assert params["DOPPLER-STEP-HZ"] == 125.0
    assert params["PFA"] == 0.001


def test_load_config_defaults_the_sky_section(tmp_path):
    params = load_config(write(tmp_path, REQUIRED))

    assert params["MIN-ELEVATION-DEG"] == 0.0
    assert params["REFRESH-PERIOD-S"] == 1.0


def test_load_config_reads_the_sky_section(tmp_path):
    cfg = REQUIRED + "SKY_MIN_ELEVATION_DEG 15\nSKY_REFRESH_PERIOD_S 5\n"

    params = load_config(write(tmp_path, cfg))

    assert params["MIN-ELEVATION-DEG"] == 15.0
    assert params["REFRESH-PERIOD-S"] == 5.0


@pytest.mark.parametrize("broken", [
    REQUIRED.replace("ACQ_GPS_PFA 0.001\n", ""),          # missing parameter
    REQUIRED.replace("ACQ_GPS_PFA 0.001", "ACQ_GPS_PFA high"),  # not a number
])
def test_load_config_exits_on_a_bad_file(tmp_path, broken):
    with pytest.raises(SystemExit):
        load_config(write(tmp_path, broken))


def test_load_config_exits_on_a_missing_file(tmp_path):
    with pytest.raises(SystemExit):
        load_config(str(tmp_path / "nope.cfg"))


def test_the_shipped_configuration_loads():
    from pathlib import Path
    cfg = Path(__file__).resolve().parents[1] / SHIPPED_CFG

    params = load_config(str(cfg))

    assert params["RAW-FS-HZ"] == 2.048e6
