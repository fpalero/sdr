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

# The skyplot is square, so the polar axes reads as a compass instead of an
# ellipse. Only a fallback: Shiny overrides the figure size with the card's
# measured size, so this is what gets used outside the app (tests, scripts).
RADAR_FIGSIZE = (3.2, 3.2)

# How tall the radar card is. The one dial for "make the radar bigger": the
# plot fills the card, and a polar axes is round, so height is what grows the
# circle — extra width only adds margin either side of it.
RADAR_CARD_HEIGHT = "560px"

# The acquisition card is given a height instead of taking one from its
# contents, and the table inside it fills that height rather than growing
# with the number of rows.
#
# Every scan changes how many satellites are listed, and the summary line
# above the table changes height as it re-renders. Left to size itself, the
# card grew and shrank once a second; each time the document got shorter the
# browser clamped the scroll position to the new bottom and did not restore
# it when the document grew back, so anyone reading the table was walked
# steadily back up towards the top of the page.
#
# Room for about 13 rows, more than can be overhead at once, so the inner
# scrollbar is a fallback rather than the normal case.
ACQ_CARD_HEIGHT = "560px"
SAT_TABLE_HEIGHT = "100%"

# Height of the plot outputs, in px, stated rather than left to autosize.
# render.plot's default measures the container, but the container is sized
# by the image it holds, so each frame's image seeded the next frame's
# height and the plots crept up and down. Matches FIGSIZE's 3.2 in at the
# default 100 dpi, so the margins tuned below still land where intended.
PLOT_HEIGHT_PX = 320

ui.page_opts(title="SDR — GPS L1 acquisition", fillable=False)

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
    reactive.invalidate_later(1.5)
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


with ui.layout_columns():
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

with ui.layout_columns(col_widths={"sm": 12, "md": 12, "lg": [6, 6, 6, 6]}):
    
    with ui.card(full_screen=True, height=RADAR_CARD_HEIGHT):
        ui.card_header("Satellites Radar")

        @render.plot()
        def radar():
            frame = iq_frame()

            # From the iq stream, so the sky turns at the capture rate
            # and does not wait on acquisition. The grid is drawn even
            # with no frame yet: an empty compass reads as "no
            # satellites", a missing plot reads as a broken dashboard.
            visible = frame["visible"] if frame is not None else ()

            record = scan()
            # Joined on prn rather than zipped: the two streams tick at
            # different rates, so the nth visible satellite and the nth
            # acquired one are unrelated.
            acquired = ({sat["prn"] for sat in record["sats"]}
                        if record is not None else set())

            # 2. Crear la figura polar
            fig = Figure(figsize=RADAR_FIGSIZE)
            ax = fig.add_subplot(projection='polar')

            # Configurar el Norte (0°) arriba y el giro en sentido horario
            ax.set_theta_zero_location('N')
            ax.set_theta_direction(-1)

            # 3. Invertir el eje radial: 90° (cenit) en el centro, 0° (horizonte) en el borde
            ax.set_ylim(90, 0)
            # No ring at 90°: the zenith is the centre point, and a label
            # on it only collides with whatever satellite is overhead.
            ax.set_yticks([0, 30, 60])
            ax.set_yticklabels(['0°', '30°', '60°'], fontsize=9, color='gray')

            # Etiquetas de puntos cardinales
            ax.set_xticks(np.radians([0, 45, 90, 135, 180, 225, 270, 315]))
            ax.set_xticklabels(['N', 'NE', 'E', 'SE', 'S', 'SO', 'O', 'NO'], fontweight='bold')

            # 4. Dibujar los satélites y sus etiquetas
            for sat in visible:
                az = np.radians(sat["az_deg"])
                el = sat["el_deg"]

                # Filled where the receiver actually acquired the
                # satellite, hollow where the almanac only says it is up
                # there. The difference is the useful one: a sky full of
                # hollow rings is an antenna problem, not an empty sky.
                is_acquired = sat["prn"] in acquired
                colour = '#d62728' if is_acquired else 'gray'

                ax.scatter(az, el, s=100, linewidths=1.2,
                            facecolor=colour if is_acquired else 'none',
                            edgecolor=colour,
                            zorder=5 if is_acquired else 4)
                ax.annotate(
                    # The PRN, not the TLE name: it is what the scan
                    # records and what a reader matches against.
                    "G%02d" % sat["prn"],
                    xy=(az, el),
                    xytext=(5, 5),
                    textcoords='offset points',
                    fontsize=9,
                    fontweight='bold',
                    color=colour,
                )

            return fig

    with ui.card(full_screen=True, height=RADAR_CARD_HEIGHT):
        ui.card_header("Acquisition")

        @render.data_frame
        def sat_table():
            record = scan()
            sats = [] if record is None else record["sats"]

            columns = ["sat", "prn", "doppler_hz", "code_delay_chips", "cn0_dbhz", "margin"]
            frame = pd.DataFrame(sats, columns=columns)

            # Fills the card rather than sizing itself to the row count: see
            # ACQ_CARD_HEIGHT for why the page cannot be allowed to resize here.
            return render.DataGrid(frame.round({"doppler_hz": 1, "code_delay_chips": 4,
                                                "cn0_dbhz": 1, "margin": 2}),
                                height=SAT_TABLE_HEIGHT)
    
    with ui.card(full_screen=True, height=RADAR_CARD_HEIGHT):    
        with ui.card(full_screen=True):
            ui.card_header("IQ Signal")

            @render.plot()
            def iq_plot():
                frame = iq_frame()
                if frame is None:
                    return None

                iq = frame["iq"]
                t_ms = np.arange(frame["n_iq"]) / frame["fs_hz"] * 1e3

                def _plot_signal(ax, data, title, xlabel, ylabel, color):
                    limit = 0.5
                    ax.plot(t_ms, data, lw=0.7, color=color)
                    ax.set_xlim(0.0, t_ms[-1])
                    ax.set_ylim(-limit, limit)
                    ax.set_yticks([-limit, 0, limit])
                    ax.set_title(title, fontsize=10)
                    ax.set_xlabel(xlabel, fontsize=9)
                    ax.set_ylabel(ylabel, fontsize=9)

                fig = Figure(figsize=FIGSIZE)
                # Lock exact margins and vertical gap (hspace) so title/xlabel don't collide
                fig.subplots_adjust(left=0.14, right=0.96, top=0.90, bottom=0.14, hspace=0.55)

                ax_i = fig.add_subplot(2, 1, 1)
                _plot_signal(ax_i, iq.real, "In-Phase Signal", "time [ms]", "amplitude", "blue")

                ax_q = fig.add_subplot(2, 1, 2)
                _plot_signal(ax_q, iq.imag, "Quadrature Signal", "time [ms]", "amplitude", "red")

                return fig

    with ui.card(full_screen=True):
        ui.card_header("Power spectral density")

        @render.plot()
        def psd_plot():
            frame = iq_frame()
            if frame is None:
                return None

            psd_db = frame["psd_db"]
            offset_khz = (frame["psd_f_start_hz"]
                        + frame["psd_f_step_hz"] * np.arange(len(psd_db))) / 1e3

            # Lock fixed dB range (adjust -120 to 0 to match your SDR's noise floor/peak)
            # so tick label widths (-100 vs -80) never jump and resize the neighbor card.
            low, high = -100.0, -70.0

            fig = Figure(figsize=FIGSIZE)
            fig.subplots_adjust(left=0.14, right=0.96, top=0.92, bottom=0.16)

            ax = fig.subplots()
            ax.plot(offset_khz, psd_db, lw=0.8)
            ax.set_xlim(offset_khz[0], offset_khz[-1])
            ax.set_ylim(low, high)
            # ax.set_yticks([-120, -90, -60, -30, 0])
            ax.set_xlabel("offset from %.2f MHz [kHz]" % (frame["f_center_hz"] / 1e6), fontsize=9)
            ax.set_ylabel("PSD [dB]", fontsize=9)
            return fig

        


# @render.ui
# def alert():
#     if read_error() is not None:
#         return ui.markdown("**Stream error:** %s" % read_error())

#     age = _age(iq_frame())
#     if age is None:
#         return ui.markdown("Waiting for the capture stage on `tcp://localhost:5557`.")
#     if age > STALE_AFTER_S:
#         return ui.markdown("**No signal for %.1f s** — capture may have stopped." % age)
#     return None
