from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from skyfield.api import load

from sdr.src.services.satdat import visible as visible_module
from sdr.src.services.satdat.demo_sky import DemoSky, recorded_at
from sdr.src.services.satdat.skyfield import get_gnss_above
from sdr.src.services.satdat.visible import VisibleSatellites
from sdr.src.services.signal_source.signal_source import SAMPLE_BIN

FS_HZ = 2.048e6
# Madrid, an arbitrary fixed observer.
LAT, LON, ALT = 40.4, -3.7, 650.0


class Tuning:
    def snapshot(self):
        return {"MIN-ELEVATION-DEG": 0.0}


def test_the_recording_date_is_read_from_its_name():
    started = recorded_at(Path("iq_signal_28_11_2026_1129.bin"))

    assert started.utcoffset() == timedelta(hours=1)
    assert started.astimezone(timezone.utc) == datetime(2026, 11, 28, 10, 29, tzinfo=timezone.utc)


def test_a_name_without_a_date_is_rejected():
    with pytest.raises(ValueError):
        recorded_at(Path("capture.bin"))


@pytest.fixture(scope="module")
def sky():
    sky = DemoSky.for_recording(SAMPLE_BIN, FS_HZ)
    assert sky is not None, "the shipped recording has no almanac beside it"
    return sky


def test_the_shipped_recording_has_its_almanac(sky):
    assert len(sky.gps_data) >= 24
    assert sky.duration_s == pytest.approx(54.0)


def test_the_replay_clock_starts_at_the_recording_and_loops(sky):
    start = sky.time_at(0).utc_datetime()

    assert start == datetime(2026, 11, 28, 10, 29, tzinfo=timezone.utc)
    assert sky.time_at(10).utc_datetime() - start == timedelta(seconds=10)
    assert sky.time_at(sky.duration_s + 10).utc_datetime() == sky.time_at(10).utc_datetime()


def test_a_recording_without_an_almanac_has_no_sky(tmp_path):
    recording = tmp_path / "iq_signal_01_01_2026_1200.bin"
    recording.write_bytes(b"\0" * 80)

    assert DemoSky.for_recording(recording, FS_HZ) is None


def test_the_sky_can_be_computed_for_a_given_time(sky):
    then = get_gnss_above(sky.gps_data, LAT, LON, ALT, at=sky.time_at(0))
    later = get_gnss_above(sky.gps_data, LAT, LON, ALT,
                           at=load.timescale().utc(2026, 11, 28, 16, 29))

    assert [s["azimuth"] for s in then] != [s["azimuth"] for s in later]


def test_the_tracker_shows_the_recorded_sky_while_replaying(sky, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(visible_module.time, "monotonic", lambda: clock["now"])
    tracker = VisibleSatellites(sky.gps_data, LAT, LON, ALT, Tuning(), demo_sky=sky)
    expected = lambda elapsed: {
        s["prn"] for s in get_gnss_above(sky.gps_data, LAT, LON, ALT, at=sky.time_at(elapsed))}

    tracker.set_demo(True)
    tracker._refresh()
    assert set(tracker.prns()) == expected(0)

    clock["now"] += 20
    tracker._refresh()
    assert set(tracker.prns()) == expected(20)


def test_the_tracker_returns_to_the_present_when_the_signal_is_live(sky):
    tracker = VisibleSatellites(sky.gps_data, LAT, LON, ALT, Tuning(), demo_sky=sky)
    now = {s["prn"] for s in get_gnss_above(sky.gps_data, LAT, LON, ALT)}

    tracker.set_demo(True)
    tracker.set_demo(False)
    tracker._refresh()

    assert set(tracker.prns()) == now


def test_set_demo_is_a_no_op_without_a_recorded_sky():
    tracker = VisibleSatellites([], LAT, LON, ALT, Tuning())

    tracker.set_demo(True)
    tracker._refresh()

    assert tracker.prns() == ()
