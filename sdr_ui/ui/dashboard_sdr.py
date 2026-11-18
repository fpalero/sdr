import time

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from shiny import reactive
from shiny.express import render, ui

from ui.services import receiver

receiver.start()

# Beyond this a panel is showing signal that no longer describes what the
# receiver is doing, so it is labelled stale rather than silently old.
STALE_AFTER_S = 1.5

# Fixed so the plots keep one size as frames arrive. Figures are built
# directly rather than through pyplot, which would accumulate one global
# figure per render.
FIGSIZE = (6.0, 3.2)

ui.page_opts(title="SDR — GPS L1 acquisition", fillable=True)

iq_frame = reactive.value(None)
scan = reactive.value(None)
read_error = reactive.value(None)

# Ticks on its own, so ages keep counting up when the backend goes quiet:
# a dead publisher has to look different from an empty sky.
clock = reactive.value(time.time())

# Plain list, not a reactive value: the pump reads it and writes it, which
# would make it re-trigger itself.
_seen_seq = [-1]


@reactive.effect
def _pump():
    reactive.invalidate_later(0.1)

    snapshot = receiver.latest()
    if snapshot["seq"] == _seen_seq[0]:
        return

    _seen_seq[0] = snapshot["seq"]
    read_error.set(snapshot["error"])

    if snapshot["iq"] is not None:
        iq_frame.set(snapshot["iq"])
    if snapshot["scan"] is not None:
        scan.set(snapshot["scan"])


@reactive.effect
def _clock():
    reactive.invalidate_later(0.5)
    clock.set(time.time())


def _age(record):
    """Seconds since a record was produced, or None if none has arrived."""
    if record is None:
        return None
    return max(0.0, clock() - record["t"])


def _nice_limit(value):
    """
    Round an axis limit up to a 1/2/5 step.

    Autoscaling to the exact data range moves the ticks on every frame,
    which changes the width of the tick labels and so resizes the axes.
    Quantising means the axes only change when the level really does.
    """
    value = max(float(value), 1e-9)
    exponent = np.floor(np.log10(value))
    base = value / 10 ** exponent

    for step in (1.0, 2.0, 5.0, 10.0):
        if base <= step:
            return step * 10 ** exponent


def _age_label(age):
    if age is None:
        return "waiting"
    if age > STALE_AFTER_S:
        return "stale %.1f s" % age
    return "%.0f ms" % (age * 1e3)


with ui.layout_columns(fill=False):
    with ui.value_box():
        "Front-end level (RMS)"

        @render.text
        def rms():
            frame = iq_frame()
            return "—" if frame is None else "%.3f" % frame["rms"]

    with ui.value_box():
        "Signal age"

        @render.text
        def iq_age():
            return _age_label(_age(iq_frame()))

    with ui.value_box():
        "Satellites acquired"

        @render.text
        def sat_count():
            record = scan()
            if record is None:
                return "—"
            return str(len(record["sats"]))

    with ui.value_box():
        "Last scan"

        @render.text
        def scan_age():
            return _age_label(_age(scan()))


@render.ui
def alert():
    if read_error() is not None:
        return ui.markdown("**Stream error:** %s" % read_error())

    age = _age(iq_frame())
    if age is None:
        return ui.markdown("Waiting for the capture stage on `tcp://localhost:5557`.")
    if age > STALE_AFTER_S:
        return ui.markdown("**No signal for %.1f s** — capture may have stopped." % age)
    return None


with ui.layout_columns():
    with ui.card(full_screen=True):
        ui.card_header("In-phase and quadrature")

        @render.plot
        def iq_plot():
            frame = iq_frame()
            if frame is None:
                return None

            iq = frame["iq"]
            t_ms = np.arange(frame["n_iq"]) / frame["fs_hz"] * 1e3
            limit = _nice_limit(np.abs(iq).max())

            fig = Figure(figsize=FIGSIZE, layout="constrained")
            ax = fig.subplots()
            ax.plot(t_ms, iq.real, lw=0.7, label="I")
            ax.plot(t_ms, iq.imag, lw=0.7, label="Q")
            ax.set_xlim(0.0, t_ms[-1])
            ax.set_ylim(-limit, limit)
            ax.set_xlabel("time [ms]")
            ax.set_ylabel("amplitude")
            ax.legend(loc="upper right")
            return fig

    with ui.card(full_screen=True):
        ui.card_header("Power spectral density")

        @render.plot
        def psd_plot():
            frame = iq_frame()
            if frame is None:
                return None

            psd_db = frame["psd_db"]
            offset_khz = (frame["psd_f_start_hz"]
                          + frame["psd_f_step_hz"] * np.arange(len(psd_db))) / 1e3

            # Decade-aligned, for the same reason the I/Q limits are
            # quantised: the axes must not resize on every frame.
            low = np.floor(psd_db.min() / 10.0) * 10.0
            high = np.ceil(psd_db.max() / 10.0) * 10.0

            fig = Figure(figsize=FIGSIZE, layout="constrained")
            ax = fig.subplots()
            ax.plot(offset_khz, psd_db, lw=0.8)
            ax.set_xlim(offset_khz[0], offset_khz[-1])
            ax.set_ylim(low, high)
            ax.set_xlabel("offset from %.2f MHz [kHz]" % (frame["f_center_hz"] / 1e6))
            ax.set_ylabel("PSD [dB]")
            return fig


with ui.card(full_screen=True):
    ui.card_header("Acquisition")

    @render.text
    def scan_summary():
        record = scan()
        if record is None:
            return "No scan has completed yet."
        if not record["sats"]:
            # An empty list is the publisher stating that the scan ran and
            # found nothing, which is not the same as no scan arriving.
            return "Scan at %s completed: no satellites acquired." % record["time_utc"]
        return "Scan at %s acquired %d satellite(s)." % (record["time_utc"],
                                                         len(record["sats"]))

    @render.data_frame
    def sat_table():
        record = scan()
        sats = [] if record is None else record["sats"]

        columns = ["sat", "prn", "doppler_hz", "code_delay_chips", "cn0_dbhz", "margin"]
        frame = pd.DataFrame(sats, columns=columns)

        return render.DataGrid(frame.round({"doppler_hz": 1, "code_delay_chips": 4,
                                            "cn0_dbhz": 1, "margin": 2}))
