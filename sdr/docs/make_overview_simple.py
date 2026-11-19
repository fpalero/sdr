#!/usr/bin/env python3
"""Build signus_overview_simple.excalidraw: the overview, icons and titles only.

Same components and same icons as signus_overview, with the body copy dropped
and the boxes repacked so the whole picture reads at 1080p without zooming.
The layout is sized to land close to 16:9 so a fixed camera can frame all of it.
"""
import json
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent / "signus_overview_simple.excalidraw"

els = []
_sd = [41000]


def nx():
    _sd[0] += 1
    return _sd[0]


BASE = dict(fillStyle="solid", strokeStyle="solid", roughness=0, opacity=100, angle=0,
            isDeleted=False, groupIds=[], boundElements=None, link=None, locked=False)


def rct(i, x, y, w, h, st, bg, sw=2, round=True, dash="solid"):
    e = dict(type="rectangle", id=i, x=x, y=y, width=w, height=h, strokeColor=st,
             backgroundColor=bg, strokeWidth=sw, seed=nx(), version=1,
             versionNonce=nx(), **BASE)
    e["strokeStyle"] = dash
    e["roundness"] = {"type": 3} if round else None
    els.append(e)


def ell(i, x, y, w, h, st, bg, sw=2):
    els.append(dict(type="ellipse", id=i, x=x, y=y, width=w, height=h, strokeColor=st,
                    backgroundColor=bg, strokeWidth=sw, seed=nx(), version=1,
                    versionNonce=nx(), **BASE))


def ln(i, x, y, pts, st, sw=2, dash="solid"):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    e = dict(type="line", id=i, x=x, y=y, width=max(xs) - min(xs), height=max(ys) - min(ys),
             strokeColor=st, backgroundColor="transparent", strokeWidth=sw, points=pts,
             seed=nx(), version=1, versionNonce=nx(), **BASE)
    e["strokeStyle"] = dash
    els.append(e)


def txt(i, x, y, w, t, size, color, align="center"):
    els.append(dict(type="text", id=i, x=x, y=y, width=w,
                    height=int(len(t.split("\n")) * size * 1.25) + 1, text=t,
                    originalText=t, fontSize=size, fontFamily=3, textAlign=align,
                    verticalAlign="top", strokeColor=color, backgroundColor="transparent",
                    strokeWidth=1, containerId=None, lineHeight=1.25, seed=nx(),
                    version=1, versionNonce=nx(), **BASE))


def arr(i, x, y, pts, st, src=None, dst=None, sw=4, dash="solid"):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    e = dict(type="arrow", id=i, x=x, y=y, width=max(xs) - min(xs), height=max(ys) - min(ys),
             strokeColor=st, backgroundColor="transparent", strokeWidth=sw, points=pts,
             startBinding={"elementId": src, "focus": 0, "gap": 4} if src else None,
             endBinding={"elementId": dst, "focus": 0, "gap": 4} if dst else None,
             startArrowhead=None, endArrowhead="arrow", seed=nx(), version=1,
             versionNonce=nx(), **BASE)
    e["strokeStyle"] = dash
    els.append(e)


# ------------------------------------------------------------------ icons

def ico_satellite(p, cx, cy, s, c):
    rct(p + "1", cx - 18 * s, cy - 48 * s, 36 * s, 46 * s, c, "#ffffff", 2, False)
    rct(p + "2", cx - 62 * s, cy - 36 * s, 40 * s, 22 * s, c, "#ffffff", 2, False)
    rct(p + "3", cx + 22 * s, cy - 36 * s, 40 * s, 22 * s, c, "#ffffff", 2, False)
    ln(p + "4", cx - 22 * s, cy - 25 * s, [[0, 0], [4 * s, 0]], c)
    ln(p + "5", cx + 18 * s, cy - 25 * s, [[0, 0], [4 * s, 0]], c)
    ln(p + "6", cx, cy - 2 * s, [[0, 0], [0, 14 * s]], c)
    for k, wd in enumerate([36, 58, 80]):
        ln(p + "7%d" % k, cx - wd * s / 2, cy + (16 + k * 16) * s,
           [[0, 16 * s], [wd * s / 2, 0], [wd * s, 16 * s]], c, 3)


def ico_antenna(p, cx, cy, s, c):
    for k, wd in enumerate([88, 62, 36]):
        ln(p + "1%d" % k, cx - wd * s / 2, cy - (64 - k * 18) * s,
           [[0, 18 * s], [wd * s / 2, 0], [wd * s, 18 * s]], c, 3)
    rct(p + "2", cx - 34 * s, cy, 68 * s, 24 * s, c, "#ffffff", 2, False)
    ln(p + "3", cx, cy + 24 * s, [[0, 0], [0, 40 * s]], c, 4)
    ln(p + "4", cx - 44 * s, cy + 64 * s, [[0, 0], [88 * s, 0]], c, 4)


def ico_receiver(p, cx, cy, s, c):
    rct(p + "1", cx - 80 * s, cy - 28 * s, 140 * s, 56 * s, c, "#ffffff", 2)
    rct(p + "2", cx + 60 * s, cy - 14 * s, 34 * s, 28 * s, c, "#ffffff", 2, False)
    ln(p + "3", cx + 94 * s, cy - 6 * s, [[0, 0], [10 * s, 0]], c)
    ln(p + "4", cx + 94 * s, cy + 6 * s, [[0, 0], [10 * s, 0]], c)
    rct(p + "5", cx - 96 * s, cy - 10 * s, 16 * s, 20 * s, c, "#ffffff", 2, False)
    ell(p + "6", cx - 64 * s, cy - 8 * s, 16 * s, 16 * s, c, c)
    ln(p + "7", cx - 40 * s, cy - 8 * s, [[0, 0], [70 * s, 0]], c, 2)
    ln(p + "8", cx - 40 * s, cy + 6 * s, [[0, 0], [46 * s, 0]], c, 2)


def ico_capture(p, cx, cy, s, c, inner):
    rct(p + "1", cx - 80 * s, cy - 55 * s, 160 * s, 110 * s, c, inner, 2)
    pts = [[round(6 * s + i * 148 * s / 24, 1),
            round((34 - 24 * math.sin(i * math.pi / 4)) * s, 1)] for i in range(25)]
    ln(p + "2", cx - 80 * s, cy - 35 * s, pts, c, 3)
    for k in range(1, 4):
        ln(p + "3%d" % k, cx - 80 * s + k * 40 * s, cy - 55 * s,
           [[0, 0], [0, 110 * s]], "#93c5fd", 2, "dashed")


def ico_queue(p, cx, cy, s, c):
    rct(p + "1", cx - 104 * s, cy - 36 * s, 220 * s, 72 * s, c, "#ffffff", 2)
    for k in range(3):
        rct(p + "2%d" % k, cx - 88 * s + k * 30 * s, cy - 12 * s, 24 * s, 24 * s,
            c, "#a7f3d0", 2, False)
    arr(p + "3", cx + 22 * s, cy, [[0, 0], [84 * s, 0]], c, None, None, 3)
    rct(p + "4", cx - 146 * s, cy - 12 * s, 24 * s, 24 * s, "#b91c1c", "#ffffff",
        2, False, "dashed")
    ln(p + "5", cx - 142 * s, cy - 8 * s, [[0, 0], [16 * s, 16 * s]], "#b91c1c", 3)
    ln(p + "6", cx - 142 * s, cy + 8 * s, [[0, 0], [16 * s, -16 * s]], "#b91c1c", 3)


def ico_engine(p, cx, cy, s, c):
    rct(p + "1", cx - 78 * s, cy - 58 * s, 156 * s, 116 * s, c, "#ffffff", 2, False)
    for k in range(1, 3):
        ln(p + "2%d" % k, cx - 78 * s + k * 52 * s, cy - 58 * s,
           [[0, 0], [0, 116 * s]], "#c4b5fd", 2)
        ln(p + "3%d" % k, cx - 78 * s, cy - 58 * s + k * 39 * s,
           [[0, 0], [156 * s, 0]], "#c4b5fd", 2)
    ell(p + "4", cx - 52 * s, cy - 46 * s, 78 * s, 78 * s, c, "transparent", 5)
    ln(p + "5", cx + 20 * s, cy + 26 * s, [[0, 0], [30 * s, 30 * s]], c, 6)


def ico_globe(p, cx, cy, s, c):
    ell(p + "1", cx - 54 * s, cy - 54 * s, 108 * s, 108 * s, c, "#ffffff", 3)
    ell(p + "2", cx - 22 * s, cy - 54 * s, 44 * s, 108 * s, c, "transparent", 2)
    ln(p + "3", cx - 54 * s, cy, [[0, 0], [108 * s, 0]], c, 2)
    ln(p + "4", cx - 48 * s, cy - 28 * s, [[0, 0], [96 * s, 0]], c, 2)
    ln(p + "5", cx - 48 * s, cy + 28 * s, [[0, 0], [96 * s, 0]], c, 2)


def ico_dashboard(p, cx, cy, s, c):
    w, h = 380 * s, 250 * s
    rct(p + "1", cx - w / 2, cy - h / 2, w, h, c, "#f8fafc", 2)
    ln(p + "2", cx - w / 2, cy - h / 2 + 34 * s, [[0, 0], [w, 0]], c, 2)
    for k in range(3):
        ell(p + "3%d" % k, cx - w / 2 + (14 + k * 20) * s, cy - h / 2 + 10 * s,
            13 * s, 13 * s, c, "#dbeafe", 1)
    ell(p + "4", cx - w / 2 + 24 * s, cy - h / 2 + 54 * s, 128 * s, 128 * s,
        "#1e3a5f", "#dbeafe", 2)
    ln(p + "5", cx - w / 2 + 24 * s, cy - h / 2 + 118 * s, [[0, 0], [128 * s, 0]], "#1e3a5f", 1)
    ln(p + "6", cx - w / 2 + 88 * s, cy - h / 2 + 54 * s, [[0, 0], [0, 128 * s]], "#1e3a5f", 1)
    for n, (dx, dy) in enumerate([(62, 86), (108, 108), (74, 148), (116, 142)]):
        ell(p + "7%d" % n, cx - w / 2 + dx * s, cy - h / 2 + dy * s, 12 * s, 12 * s,
            "#047857", "#047857", 1)
    for k, bh in enumerate([40, 68, 26, 54, 76]):
        rct(p + "8%d" % k, cx - w / 2 + (190 + k * 30) * s,
            cy - h / 2 + (186 - bh) * s, 20 * s, bh * s, "#047857", "#a7f3d0", 1, False)
    pts = [[round(i * 160 * s / 32, 1), round((18 - 16 * math.sin(i * math.pi / 4)) * s, 1)]
           for i in range(33)]
    ln(p + "9", cx - w / 2 + 190 * s, cy - h / 2 + 206 * s, pts, "#1e3a5f", 2)


# ------------------------------------------------------------------ layout

RF, HW, CAP = "#c2410c", "#1e3a5f", "#1e3a5f"
Q, ENG, DASH, AL = "#047857", "#6d28d9", "#1e40af", "#b45309"

BW, BH = 460, 440
R1, R2, R3 = 300, 880, 1460
C1, C2, C3, C4 = 140, 700, 1260, 1820
CR = 2420                      # the right-hand column
CD = 2980                      # the dashboard

txt("title", 140, 56, 2600,
    "How the SIGNUS receiver works, end to end", 64, "#1e40af", "left")

NODES = [
    ("n1", C1, R1, BW, BH, RF, "#fed7aa", "GPS\nSATELLITES"),
    ("n2", C2, R1, BW, BH, HW, "#93c5fd", "ANTENNA"),
    ("n3", C3, R1, BW, BH, HW, "#60a5fa", "SDR\nRECEIVER"),
    ("n4", C4, R1, BW, BH, CAP, "#3b82f6", "CAPTURE"),
    ("q2", CR, R1, BW, BH, Q, "#a7f3d0", "LIVE SIGNAL\nQUEUE"),
    ("q1", C4, R2, BW, BH, Q, "#a7f3d0", "RAW SAMPLE\nQUEUE"),
    ("n5", CR, R2, BW, BH, ENG, "#ddd6fe", "ACQUISITION\nENGINE"),
    ("q3", CR, R3, BW, BH, Q, "#a7f3d0", "RESULTS\nQUEUE"),
    ("alm", C1, R3, BW, BH, AL, "#fef3c7", "SATELLITE\nALMANAC"),
]
for i, x, y, w, h, st, bg, title in NODES:
    rct(i, x, y, w, h, st, bg, 3)
    lines = title.split("\n")
    ty = y + 264 + (33 if len(lines) == 1 else 0)
    txt(i + "_t", x + 18, ty, w - 36, title, 52,
        "#ffffff" if i == "n4" else st)

# the dashboard spans every row on the right
rct("n6", CD, R1, 520, R3 + BH - R1, DASH, "#ffffff", 4)
txt("n6_t", CD + 20, R1 + 950, 480, "LIVE\nDASHBOARD", 52, DASH)

ico_satellite("i1", C1 + BW / 2, R1 + 140, 1.55, RF)
ico_antenna("i2", C2 + BW / 2, R1 + 130, 1.45, HW)
ico_receiver("i3", C3 + BW / 2, R1 + 140, 1.9, HW)
ico_capture("i4", C4 + BW / 2, R1 + 140, 1.6, "#ffffff", "#1e40af")
ico_queue("iq2", CR + BW / 2, R1 + 140, 1.6, Q)
ico_queue("iq1", C4 + BW / 2, R2 + 140, 1.6, Q)
ico_engine("i5", CR + BW / 2, R2 + 140, 1.6, ENG)
ico_queue("iq3", CR + BW / 2, R3 + 140, 1.6, Q)
ico_globe("ialm", C1 + BW / 2, R3 + 140, 1.6, AL)
ico_dashboard("i6", CD + 260, R1 + 660, 1.6, DASH)

# ------------------------------------------------------------------ arrows

arr("f12", C1 + BW, R1 + 220, [[0, 0], [C2 - C1 - BW, 0]], RF, "n1", "n2")
arr("f23", C2 + BW, R1 + 220, [[0, 0], [C3 - C2 - BW, 0]], HW, "n2", "n3")
arr("f34", C3 + BW, R1 + 220, [[0, 0], [C4 - C3 - BW, 0]], HW, "n3", "n4")
# the fork: both leave capture together
arr("f4q2", C4 + BW, R1 + 220, [[0, 0], [CR - C4 - BW, 0]], Q, "n4", "q2")
arr("f4q1", C4 + BW / 2, R1 + BH, [[0, 0], [0, R2 - R1 - BH]], Q, "n4", "q1")
arr("fq1n5", C4 + BW, R2 + 220, [[0, 0], [CR - C4 - BW, 0]], Q, "q1", "n5")
# the almanac sets off at the same moment and waits at the engine
arr("alm_a", C1 + BW, R3 + 220,
    [[0, 0], [1740, 0], [1740, -580], [1800, -580]], AL, "alm", "n5", 4, "dashed")
arr("fn5q3", CR + BW / 2, R2 + BH, [[0, 0], [0, R3 - R2 - BH]], Q, "n5", "q3")
# the dashboard waits for both feeds
arr("fq2n6", CR + BW, R1 + 220, [[0, 0], [CD - CR - BW, 0]], Q, "q2", "n6")
arr("fq3n6", CR + BW, R3 + 220, [[0, 0], [CD - CR - BW, 0]], Q, "q3", "n6")

json.dump({"type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
           "elements": els,
           "appState": {"viewBackgroundColor": "#ffffff", "gridSize": 20}, "files": {}},
          open(OUT, "w"), indent=1)

xs = [e["x"] for e in els] + [e["x"] + e.get("width", 0) for e in els]
ys = [e["y"] for e in els] + [e["y"] + e.get("height", 0) for e in els]
w, h = max(xs) - min(xs), max(ys) - min(ys)
print("%s: %d elements, bbox %.0fx%.0f, aspect %.2f (16:9 = 1.78)"
      % (OUT.name, len(els), w, h, w / h))
