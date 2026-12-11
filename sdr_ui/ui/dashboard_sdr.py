import time

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from shiny import reactive
from shiny.express import input, render, ui

from ui.services import receiver, tuning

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

# How often the sidebar's controls are compared against what the receiver has
# in force, and any difference sent. There is no Apply button: a change takes
# effect on the next scan, and this is the delay before it is asked for.
# Short enough to feel immediate, long enough that dragging a slider across
# its range is a few requests rather than one per position it passes through.
APPLY_PERIOD_S = 0.3

# What the sidebar offers for each parameter. Not the receiver's limits,
# which it reports itself and enforces either way: these are the settings
# worth trying. The Doppler bin sizes are multiples of 1000 Hz: the coarse
# search shifts the spectrum by whole FFT bins, 1/coherent time wide, and a
# multiple of 1 kHz is a whole number of them at every coherent time offered
# below (bins of 1000, 500, 250, 200 and 100 Hz). The fine search sweeps one
# coarse bin either side of the peak, so its step sets how many exact
# correlations each detected satellite costs, 2 * coarse / fine + 1: the fine
# steps start at 10 Hz, 201 of them for a 1 kHz coarse bin, and no finer
# since a coherent integration cannot resolve a Doppler much below that
# anyway; the false-alarm rates span the range over which a scan goes from
# reporting constant spurious detections to missing weak satellites.
#
# A value the receiver is already using is added to the list it belongs to,
# so a receiver started from an edited signus.cfg shows its own setting
# rather than silently snapping to the nearest offered one.
DOPPLER_STEP_CHOICES_HZ = (1000, 2000, 3000, 4000)
FINE_STEP_CHOICES_HZ = (10, 25, 50, 100, 250)
PFA_CHOICES = (1e-2, 1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8)

# Coherent integration times, in seconds, offered as whole numbers of the
# 1 ms C/A code period -- the only lengths that integrate coherently, since
# the replica is the code tiled to length. Stops at 10 ms: the navigation
# message can flip the carrier's sign every 20 ms and the receiver does not
# yet know where those boundaries fall, so a longer integration risks
# cancelling itself. Labelled in milliseconds, which is how they read.
COH_TIME_CHOICES_S = (0.001, 0.002, 0.004, 0.005, 0.010)

# Shown while the receiver is unreachable, so the controls still render with
# plausible positions instead of the page failing to load. Mirrors the
# ACQ_GPS_* and SKY_* values in signus.cfg; it is never sent anywhere, and
# the moment the receiver answers, its own values replace these.
TUNING_FALLBACK = {
    "COH-TIME-S": 0.001,
    "N-NONCOH": 10,
    "DOPPLER-MAX-HZ": 9000.0,
    "DOPPLER-STEP-HZ": 1000.0,
    "FINE-DOPPLER-STEP-HZ": 50.0,
    "PFA": 1e-3,
    "MIN-ELEVATION-DEG": 0.0,
}

iq_frame = reactive.value(None)
scan = reactive.value(None)
read_error = reactive.value(None)

# Ticks on its own, so ages keep counting up when the backend goes quiet:
# a dead publisher has to look different from an empty sky.
clock = reactive.value(time.time())

# Plain list, not a reactive value: the pump reads it and writes it, which
# would make it re-trigger itself.
_seen_seq = [-1]

# Shortest time between two redraws of the plots. The receiver publishes a
# frame every few tenths of a second, and each frame re-renders three PNG
# plots that the browser swaps in whole: unnoticeable on localhost, but over
# the network the swaps arrive as flicker. The plots show the newest frame
# at this pace; the frames in between are dropped, as the streams already do.
IQ_REFRESH_S = 1.0
_last_iq_at = [0.0]


@reactive.effect
def _pump():
    reactive.invalidate_later(0.1)

    snapshot = receiver.latest()
    if snapshot["seq"] == _seen_seq[0]:
        return

    _seen_seq[0] = snapshot["seq"]
    read_error.set(snapshot["error"])

    now = time.monotonic()
    if snapshot["iq"] is not None and now - _last_iq_at[0] >= IQ_REFRESH_S:
        _last_iq_at[0] = now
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


def _initial_tuning():
    """
    What the receiver is acquiring with, read once as the page is built.

    A failure here is not an error page: the receiver being down is a normal
    state for a dashboard to be opened in, so the controls are built from
    TUNING_FALLBACK and the reason is shown under them.
    """
    try:
        return tuning.fetch(), None
    except tuning.TuningError as e:
        return ({"values": dict(TUNING_FALLBACK), "doppler_bins": None},
                str(e))


_tuning_initial, _tuning_initial_error = _initial_tuning()

tuning_state = reactive.value(_tuning_initial)
tuning_error = reactive.value(_tuning_initial_error)

# The last set of control positions that was sent to the receiver, or tried.
# A plain list rather than a reactive value, for the reason _seen_seq is one:
# the effect that applies the controls both reads it and writes it, and a
# reactive value there would re-trigger that effect endlessly.
_last_attempt = [None]

# When the dashboard last tried to reach a receiver it has never reached.
# Slower than the apply poll: every attempt is a blocking call, and one that
# is refused costs nothing but one to a host that is simply not there waits
# out the timeout on the session's own event loop.
RECONNECT_PERIOD_S = 2.0
_last_fetch = [0.0]


def _adopt(values):
    """
    Move the controls on to the values the receiver reports.

    Called when contact is made for the first time. The choices are rebuilt
    as well as the selection, because a receiver running an edited
    signus.cfg may be using a value that is not among the ones offered, and
    a selection that matches no option would leave the control blank.
    """
    ui.update_select("coh_time",
                     choices=_ms_choices(COH_TIME_CHOICES_S, values["COH-TIME-S"]),
                     selected="%g" % values["COH-TIME-S"])
    ui.update_select("doppler_step",
                     choices=_choices(DOPPLER_STEP_CHOICES_HZ, values["DOPPLER-STEP-HZ"]),
                     selected="%g" % values["DOPPLER-STEP-HZ"])
    ui.update_select("fine_step",
                     choices=_choices(FINE_STEP_CHOICES_HZ, values["FINE-DOPPLER-STEP-HZ"]),
                     selected="%g" % values["FINE-DOPPLER-STEP-HZ"])
    ui.update_select("pfa",
                     choices=_choices(PFA_CHOICES, values["PFA"]),
                     selected="%g" % values["PFA"])

    ui.update_slider("n_noncoh", value=values["N-NONCOH"])
    ui.update_slider("doppler_max", value=values["DOPPLER-MAX-HZ"])
    ui.update_slider("min_elevation", value=values["MIN-ELEVATION-DEG"])


# Held rather than displayed: ui.hold() keeps the output out of the page body
# so it can be put in the header instead, beside the title, while the
# renderer stays an ordinary reactive one. Built from tags rather than
# markdown because markdown would wrap it in a paragraph, whose margins
# push the header out of line with its own title.
with ui.hold() as _status_bar:

    # The receiver flags every frame it publishes while it is working from its
    # recording because the capture service has gone quiet: the plots then
    # show a replay, not the sky above the antenna.
    @render.ui
    def demo_status():
        frame = iq_frame()
        if frame is None or not frame.get("demo"):
            return None
        return ui.tags.span("DEMO MODE", " — no live signal, replaying a recording",
                            class_="badge text-bg-warning me-2")

    @render.ui
    def tuning_status():
        if tuning_error() is not None:
            return ui.tags.span(ui.tags.strong("Not applied"),
                                " — %s" % tuning_error(),
                                class_="text-danger")

        state = tuning_state()
        bins = state.get("doppler_bins")
        if bins is None:
            return ui.tags.span("Receiver not reached yet.")

        return ui.tags.span(
            "In force: ",
            ui.tags.strong("%.0f ms dwell" % (state["dwell_s"] * 1e3)), ", ",
            ui.tags.strong("%d Doppler bins" % bins), ", P_fa ",
            ui.tags.strong("%g" % state["values"]["PFA"]),
            " over the search space.")


# The dwell, the bin count and the false-alarm rate describe the scan every
# plot below is showing, so they sit in the header with the title rather than
# in the sidebar with the controls that produce them. None of the three is
# any one control's value --- two are products of a pair, and the false-alarm
# rate is spread over the whole search space --- and they state what the
# receiver has in force, which is not the same as where the controls have
# been left: a refused value leaves the two disagreeing, and this says which
# one is real.
#
# window_title as well as title, because the title is now a tag and the
# browser tab needs the plain string.
ui.page_opts(
    title=ui.tags.div(
        "SDR — GPS L1 acquisition",
        ui.tags.div(_status_bar,
                    class_="ms-auto fs-6 fw-normal text-body-secondary"),
        class_="d-flex align-items-baseline flex-wrap column-gap-3 w-100",
    ),
    window_title="SDR — GPS L1 acquisition",
    fillable=False,
)


def _choices(offered, current):
    """The offered values plus whatever the receiver is actually using."""
    values = sorted({float(v) for v in offered} | {float(current)})

    # Keyed by the formatted number: Shiny hands back the key as a string,
    # and "%g" round-trips through float() exactly for every value here.
    return {"%g" % value: "%g" % value for value in values}


def _ms_choices(offered, current):
    """Seconds as keys, milliseconds as labels: 0.004 shows as '4 ms'."""
    values = sorted({float(v) for v in offered} | {float(current)})

    return {"%g" % value: "%g ms" % (value * 1e3) for value in values}


with ui.sidebar(width=330, open="desktop"):
    _values = _tuning_initial["values"]

    # Collapsed to begin with. The seven controls do not fit a laptop sidebar
    # at once, and most of the time none of them is what the page is being
    # opened for: the plots are. Closed, the four group names are a short
    # index of what can be changed, and the one group being chased --
    # integration for a weak signal, the search for one at an unexpected
    # Doppler -- is one click away. What is in force is in the header either
    # way, so nothing has to be unfolded to read the receiver's state.
    with ui.accordion(id="tuning_sections", open=False, multiple=True):

        with ui.accordion_panel("Integration"):
            # Every control carries a tooltip rather than a longer label:
            # what each of these does to a scan takes a sentence to say, and
            # a sentence per control would leave no room for the controls.
            with ui.tooltip(placement="right"):
                ui.input_select("coh_time", "Coherent integration",
                                choices=_ms_choices(COH_TIME_CHOICES_S,
                                                    _values["COH-TIME-S"]),
                                selected="%g" % _values["COH-TIME-S"])
                ("How long the signal is added up with its phase kept. This "
                 "is where the processing gain comes from — doubling it buys "
                 "about 3 dB — but the navigation data can flip the carrier's "
                 "sign every 20 ms, so beyond 10 ms an integration starts "
                 "cancelling itself. Must be a whole number of 1 ms code "
                 "periods.")

            with ui.tooltip(placement="right"):
                ui.input_slider("n_noncoh", "Non-coherent sums",
                                min=1, max=100, step=1,
                                value=_values["N-NONCOH"])
                ("How many coherent blocks have their magnitudes added. "
                 "Survives the unknown data bits, so it extends the dwell "
                 "past the 10 ms limit, but only buys about 5·log₁₀(N) "
                 "because the noise is squared along with the signal. Dwell "
                 "cannot exceed one captured block.")

        with ui.accordion_panel("Doppler search"):
            with ui.tooltip(placement="right"):
                ui.input_slider("doppler_max", "Search range ± [Hz]",
                                min=1000, max=25000, step=500,
                                value=_values["DOPPLER-MAX-HZ"])
                ("How far either side of L1 the receiver looks. Real Doppler "
                 "reaches about ±5 kHz; the dongle's crystal adds roughly "
                 "1.6 kHz per ppm of drift on top. Narrowing it costs nothing "
                 "if the true offset is inside, and lowers the detection "
                 "threshold slightly.")

            with ui.tooltip(placement="right"):
                ui.input_select("doppler_step", "Bin size [Hz]",
                                choices=_choices(DOPPLER_STEP_CHOICES_HZ,
                                                 _values["DOPPLER-STEP-HZ"]),
                                selected="%g" % _values["DOPPLER-STEP-HZ"])
                ("How finely the search range is divided. Multiples of "
                 "1000 Hz only: the search shifts the spectrum by whole FFT "
                 "bins, which a multiple of 1 kHz is at every coherent time. "
                 "A signal halfway between two bins arrives up to 3.9 dB "
                 "weaker, so a wide bin can miss a weak satellite. Cannot "
                 "be wider than the search range itself.")

            with ui.tooltip(placement="right"):
                ui.input_select("fine_step", "Fine bin size [Hz]",
                                choices=_choices(FINE_STEP_CHOICES_HZ,
                                                 _values["FINE-DOPPLER-STEP-HZ"]),
                                selected="%g" % _values["FINE-DOPPLER-STEP-HZ"])
                ("Resolution of the second pass, run only where something was "
                 "found: one coarse bin either side of the peak, at this "
                 "step. Sets how precisely the reported Doppler is known, "
                 "and costs one exact correlation per step for every "
                 "satellite found: 10 Hz over a 1 kHz bin is 201 of them "
                 "and several times the scan time of 50 Hz. Cannot be "
                 "coarser than the bin it refines.")

        with ui.accordion_panel("Detection"):
            with ui.tooltip(placement="right"):
                ui.input_select("pfa", "False alarm probability",
                                choices=_choices(PFA_CHOICES, _values["PFA"]),
                                selected="%g" % _values["PFA"])
                ("The chance a scan calls noise a satellite. Spread over the "
                 "whole search space, so widening the search raises the "
                 "threshold each bin must clear. Loosen it to find weak "
                 "signals at the cost of spurious detections; tighten it for "
                 "certainty.")

        with ui.accordion_panel("Sky"):
            with ui.tooltip(placement="right"):
                ui.input_slider("min_elevation", "Elevation mask [°]",
                                min=0, max=45, step=1,
                                value=_values["MIN-ELEVATION-DEG"])
                ("How high a satellite must be before the receiver looks for "
                 "it. 0° is the whole sky above the horizon. Raising it drops "
                 "the satellites whose signal travels furthest through the "
                 "atmosphere, and shortens every scan by searching for fewer.")



@reactive.effect
def _apply_tuning():
    # Driven by its own timer rather than by the controls changing. A slider
    # reports every position it passes through while it is being dragged, and
    # each one would be a separate blocking request to the receiver; reading
    # where the controls have got to a few times a second collapses a drag
    # into the value it came to rest on.
    reactive.invalidate_later(APPLY_PERIOD_S)

    # Isolated for the same reason: taking a reactive dependency on the
    # controls here would make this run on every intermediate position too,
    # which is exactly what the timer is here to avoid.
    with reactive.isolate():
        requested = {
            "COH-TIME-S": float(input.coh_time()),
            "N-NONCOH": int(input.n_noncoh()),
            "DOPPLER-MAX-HZ": float(input.doppler_max()),
            "DOPPLER-STEP-HZ": float(input.doppler_step()),
            "FINE-DOPPLER-STEP-HZ": float(input.fine_step()),
            "PFA": float(input.pfa()),
            "MIN-ELEVATION-DEG": float(input.min_elevation()),
        }
        state = tuning_state()

    # Never reached the receiver, so the controls were built from
    # TUNING_FALLBACK and there is nothing real to compare them against: the
    # page was opened before the receiver was up, or against one too old to
    # serve this endpoint. Keep trying, more slowly than the poll itself,
    # and take the receiver's values as the truth the moment it answers --
    # pushing the placeholders at it instead would be the dashboard
    # overwriting a running receiver with values nobody chose.
    if state.get("doppler_bins") is None:
        if time.monotonic() - _last_fetch[0] < RECONNECT_PERIOD_S:
            return
        _last_fetch[0] = time.monotonic()

        try:
            state = tuning.fetch()
        except tuning.TuningError as e:
            # Left on screen rather than cleared: until the receiver answers,
            # this is the only thing the header has to say, and the reason is
            # what makes it actionable.
            tuning_error.set(str(e))
            return

        tuning_state.set(state)
        tuning_error.set(None)
        _adopt(state["values"])

        # The controls still hold the placeholders for one more round trip,
        # so record those as attempted: without it the next tick would see
        # them differ from what was just fetched and send them straight back.
        _last_attempt[0] = dict(requested)
        return

    # Nothing has moved since the last attempt. Checked before the difference
    # below, because a request the receiver refused leaves the controls
    # disagreeing with what is in force for as long as it is on screen:
    # without this the same rejection would be sent, and logged, several
    # times a second.
    if requested == _last_attempt[0]:
        return
    _last_attempt[0] = dict(requested)

    # Only what moved. The receiver takes a partial set, and sending just the
    # difference means its reply reports on the change that was asked for
    # rather than restating the seven controls that were left alone.
    changes = {key: value for key, value in requested.items()
               if value != state["values"].get(key)}

    if not changes:
        tuning_error.set(None)
        return

    try:
        tuning_state.set(tuning.update(changes))
        tuning_error.set(None)
    except tuning.TuningError as e:
        # The receiver rejected it or never saw it; either way nothing
        # changed there, so the sidebar keeps showing the values still in
        # force and says why the new ones are not among them. The control is
        # left where it was put rather than snapped back, so what was asked
        # for stays visible next to the reason it was refused.
        tuning_error.set(str(e))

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
            # The elevation mask, as the band of sky it removes.
            #
            # Drawn from the value in force at the receiver rather than from
            # the slider: satellites below the mask are filtered out by the
            # tracker before they ever reach the iq stream, so the band marks
            # a region that is empty by construction. A band drawn from an
            # unapplied slider would instead sit over satellites that are
            # still being searched, and claim they were excluded when they
            # were not.
            mask_deg = tuning_state()["values"]["MIN-ELEVATION-DEG"]

            # The radial axis runs from the zenith at the centre to the
            # horizon at the rim, so the excluded sky is the outer annulus:
            # elevation 0 out at the edge, inwards to the mask.
            rings = [0, 30, 60]
            if mask_deg > 0:
                theta = np.linspace(0, 2 * np.pi, 181)

                ax.fill_between(theta, 0, mask_deg, color='#d62728',
                                alpha=0.12, linewidth=0, zorder=0)
                # The boundary drawn as well as the fill: at a small mask the
                # band is a sliver, and the line is what remains legible.
                ax.plot(theta, np.full_like(theta, mask_deg), color='#d62728',
                        linewidth=1.0, linestyle='--', alpha=0.7, zorder=1)
                ax.annotate("mask %g°" % mask_deg,
                            xy=(np.pi, mask_deg / 2),
                            ha='center', va='center',
                            fontsize=8, color='#d62728', zorder=2)

                # Labelled like the other rings, so the boundary can be read
                # off the axis rather than only inferred from the shading.
                rings = sorted(set(rings) | {mask_deg})

            ax.set_yticks(rings)
            ax.set_yticklabels(['%g°' % ring for ring in rings],
                               fontsize=9, color='gray')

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
