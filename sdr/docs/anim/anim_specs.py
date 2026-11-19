"""Pulse graphs for the two SIGNUS diagram animations.

A stop names a block in the .excalidraw file (its geometry is read from there;
`rect` overrides it in Excalidraw coordinates). An edge names a drawn arrow, or
carries its own `pts` where the hand-off has no arrow on the page.

`t0` makes a stop a source. Everything else fires when its last incoming pulse
lands, so a block with several inputs is a join and branches leaving one block
depart together.
"""

# one colour per concurrent branch
RF = "#ea580c"      # the radio chain
CFG = "#475569"     # configuration
CTL = "#4f46e5"     # process start-up / control
RAW = "#2563eb"     # raw samples
IQ = "#059669"      # the live signal stream
SKY = "#d97706"     # the satellite tracker
FE = "#0d9488"      # the dashboard reader


def _stops(spec):
    return {k: (v if isinstance(v, dict) else {"color": v}) for k, v in spec.items()}


# --------------------------------------------------------------- overview

OVERVIEW = {
    "diagram": "signus_overview",
    "title": "SIGNUS — how the receiver works",
    "speed": 520.0,
    "dwell": 1.55,
    "hop_min": 1.25,
    "hop_max": 2.3,
    "lead_in": 1.4,
    "tail": 4.6,
    "stops": _stops({
        "n1": {"color": RF, "t0": 0.0},
        "n2": RF,
        "n3": RF,
        "n4": RF,
        "alm": {"color": SKY, "t0": 0.0},
        "q2": IQ,
        "q1": RAW,
        "n5": RAW,
        "q3": RAW,
        "n6": {"color": "#1e40af", "grow": 14},
    }),
    "edges": [
        {"el": "f12", "from": "n1", "to": "n2", "color": RF},
        {"el": "f23", "from": "n2", "to": "n3", "color": RF},
        {"el": "f34", "from": "n3", "to": "n4", "color": RF},
        # fork: both streams leave capture at the same instant
        {"el": "f4q2", "from": "n4", "to": "q2", "color": IQ},
        {"el": "f4q1", "from": "n4", "to": "q1", "color": RAW},
        {"el": "fq1n5", "from": "q1", "to": "n5", "color": RAW},
        # the almanac sets off at t=0 and waits at the engine for the samples
        {"el": "alm_a", "from": "alm", "to": "n5", "color": SKY},
        {"el": "fn5q3", "from": "n5", "to": "q3", "color": RAW},
        # the dashboard waits for both feeds
        {"el": "fq2n6", "from": "q2", "to": "n6", "color": IQ},
        {"el": "fq3n6", "from": "q3", "to": "n6", "color": RAW},
    ],
    "camera": [
        {"at": ("start", -1.2), "ids": ["n1", "n6", "alm"], "pad": 70, "dur": 1.2},
        {"at": ("n1", -0.45), "ids": ["n1", "n2"], "pad": 110, "dur": 1.0},
        {"at": ("n2", -0.3), "ids": ["n2", "n3"], "pad": 110},
        {"at": ("n3", -0.3), "ids": ["n3", "n4"], "pad": 110},
        {"at": ("n4", -0.35), "ids": ["n4", "q2", "q1"], "pad": 90, "dur": 1.1},
        {"at": ("n5", -0.75), "ids": ["q1", "n5", "alm"], "pad": 80, "dur": 1.2},
        {"at": ("q3", -0.35), "ids": ["n5", "q3"], "pad": 110},
        {"at": ("n6", -0.8), "ids": ["q2", "q3", "n6"], "pad": 80, "dur": 1.2},
        {"at": ("n6", 1.2), "ids": ["n6"], "pad": 70, "dur": 1.1},
        {"at": ("n6", 2.4), "ids": ["n1", "n6", "alm"], "pad": 70, "dur": 1.4},
    ],
}

# --------------------------------------------------------------- flow

_HERO = [912, 988, 1064, 1140, 1216, 1292]
_hero_stops = {"hs%d" % (i + 1): {"color": RAW, "rect": (1108, y - 23, 528, 46), "grow": 2}
               for i, y in enumerate(_HERO)}
_hero_edges = [{"from": "c_hero", "to": "hs1", "color": RAW,
                "pts": [(1124, 884), (1124, 912)]}]
_hero_edges += [{"from": "hs%d" % i, "to": "hs%d" % (i + 1), "color": RAW,
                 "pts": [(1124, _HERO[i - 1]), (1124, _HERO[i])]} for i in range(1, 6)]

FLOW = {
    "diagram": "signus_flow",
    "title": "SIGNUS — the code path, antenna to dashboard",
    "speed": 900.0,
    "dwell": 0.42,
    "hop_min": 0.46,
    "hop_max": 1.3,
    "lead_in": 1.4,
    "tail": 4.2,
    "stops": _stops(dict({
        # the radio chain
        "a_sky": {"color": RF, "t0": 0.0},
        "a_ant": RF,
        "a_dongle": RF,
        # configuration, read once at start-up
        "a_cfg": {"color": CFG, "t0": 0.0},
        # the process
        "b1": {"color": CTL, "t0": 0.0},
        "b2": CTL, "b3": CTL, "b4": CTL, "b5": CTL, "b6": CTL,
        "b7": RAW, "b8": IQ,
        # the sky tracker, on its own thread
        "tb1": {"color": SKY, "t0": 9.6},
        "tb2": SKY, "tb3": SKY, "tb4": SKY, "tb5": SKY, "tb6": SKY,
        # the acquisition loop
        "c1": CTL,
        "c2": RAW, "c3": RAW, "c4": RAW, "c5": RAW, "c6": RAW,
        "c_hero": {"color": "#1e40af", "grow": 6},
        # the wire
        "d1": IQ, "d2": IQ,
        # the dashboard
        "e1": {"color": FE, "t0": 20.6},
        "e2": FE, "e3": FE, "e4": FE, "e5": FE, "e6": FE, "e7": FE,
        "ui": {"color": "#1e40af", "grow": 6},
    }, **_hero_stops)),
    "edges": [
        {"el": "a_arr1", "from": "a_sky", "to": "a_ant", "color": RF},
        {"el": "a_arr2", "from": "a_ant", "to": "a_dongle", "color": RF},
        # the USB hand-off: real, but not drawn as an arrow on the page
        {"from": "a_dongle", "to": "b6", "color": RF,
         "pts": [(500, 650), (556, 650), (556, 750), (580, 750)]},
        {"el": "a_cfg_to_b2", "from": "a_cfg", "to": "b2", "color": CFG},
        {"el": "b_a12", "from": "b1", "to": "b2", "color": CTL},
        {"el": "b_a23", "from": "b2", "to": "b3", "color": CTL},
        {"el": "b_a34", "from": "b3", "to": "b4", "color": CTL},
        {"el": "b_a45", "from": "b4", "to": "b5", "color": CTL},
        {"el": "b_a56", "from": "b5", "to": "b6", "color": CTL},
        {"el": "b_a67", "from": "b6", "to": "b7", "color": RAW},
        {"el": "b_a68", "from": "b7", "to": "b8", "color": IQ},
        # _run() drives the generator: a call, not an arrow on the page
        {"from": "b3", "to": "c1", "color": CTL,
         "pts": [(1000, 462), (1032, 462), (1032, 270), (1080, 270)]},
        {"el": "bus_5555", "from": "b7", "to": "c2", "color": RAW},
        {"el": "bus_5557", "from": "b8", "to": "d1", "color": IQ},
        # the tracker forks, then feeds two different consumers
        {"el": "tb_a12", "from": "tb1", "to": "tb2", "color": SKY},
        {"el": "tb_a23", "from": "tb2", "to": "tb3", "color": SKY},
        {"el": "tb_a34", "from": "tb1", "to": "tb4", "color": SKY},
        {"el": "tb_a45", "from": "tb4", "to": "tb5", "color": SKY},
        {"el": "tb_a56", "from": "tb5", "to": "tb6", "color": SKY},
        {"el": "sky_to_iq", "from": "tb6", "to": "b8", "color": SKY},
        {"el": "sky_to_acq", "from": "tb6", "to": "c5", "color": SKY},
        {"el": "c_a12", "from": "c1", "to": "c2", "color": CTL},
        {"el": "c_a23", "from": "c2", "to": "c3", "color": RAW},
        {"el": "c_a34", "from": "c3", "to": "c4", "color": RAW},
        {"el": "c_a45", "from": "c4", "to": "c5", "color": RAW},
        {"el": "c_a56", "from": "c5", "to": "c6", "color": RAW},
        {"el": "c_a6hero", "from": "c6", "to": "c_hero", "color": RAW},
    ] + _hero_edges + [
        # out of the loop and onto the scan stream
        {"from": "hs6", "to": "d2", "color": IQ,
         "pts": [(1124, 1292), (1124, 1342), (1690, 1342), (1690, 595), (1720, 595)]},
        {"el": "d1_to_e", "from": "d1", "to": "e2", "color": IQ},
        {"el": "d2_to_e", "from": "d2", "to": "e2", "color": IQ},
        {"el": "e_a1", "from": "e1", "to": "e2", "color": FE},
        {"el": "e_a2", "from": "e2", "to": "e3", "color": FE},
        {"el": "e_a3", "from": "e3", "to": "e4", "color": FE},
        {"el": "e_a4", "from": "e4", "to": "e5", "color": FE},
        {"el": "e_a5", "from": "e5", "to": "e6", "color": FE},
        {"el": "e_a6", "from": "e6", "to": "e7", "color": FE},
        {"el": "e7_to_ui", "from": "e7", "to": "ui", "color": FE},
    ],
    "camera": [
        {"at": ("start", -1.2), "ids": ["a_sky", "ui", "tb1"], "pad": 50, "dur": 1.2},
        {"at": ("a_sky", -0.5), "ids": ["a_sky", "a_cfg", "b1", "b8"], "pad": 60, "dur": 1.1},
        {"at": ("tb1", -0.5), "ids": ["tb1", "tb6", "b8"], "pad": 70, "dur": 1.2},
        {"at": ("c2", -0.5), "ids": ["c1", "c6"], "pad": 80, "dur": 1.2},
        {"at": ("c_hero", -0.4), "ids": ["c_hero"], "pad": 50, "dur": 1.0},
        {"at": ("d2", -0.7), "ids": ["c_hero", "d2"], "pad": 70, "dur": 1.2},
        {"at": ("e2", -0.8), "ids": ["d1", "d2", "e1", "e2"], "pad": 70, "dur": 1.2},
        {"at": ("e5", -0.4), "ids": ["e2", "e7"], "pad": 80, "dur": 1.1},
        {"at": ("ui", -0.6), "ids": ["ui"], "pad": 50, "dur": 1.1},
        {"at": ("ui", 1.4), "ids": ["a_sky", "ui", "tb1"], "pad": 50, "dur": 1.5},
    ],
}

# ----------------------------------------------- overview, icons + titles only

SIMPLE = dict(OVERVIEW,
              diagram="signus_overview_simple",
              title="SIGNUS \u2014 how the receiver works (icons only)",
              pulse_px=64,
              camera=[{"at": ("start", -1.4), "world": True, "pad": 36}])

SPECS = {"overview": OVERVIEW, "flow": FLOW, "simple": SIMPLE}
