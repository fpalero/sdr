#!/usr/bin/env python3
"""Build a HyperFrames project that animates one of the SIGNUS diagrams.

A pulse travels the diagram left to right and lights each block as it arrives.
The geometry is read straight out of the .excalidraw file, so the highlight
overlays and the pulse paths sit exactly on the rendered artwork.

Semantics asked for:
  * a block lights only once every incoming pulse has arrived (join);
    pulses that get there early park at its edge and wait, visibly
  * branches that leave a block concurrently depart at the same instant (fork)
  * each concurrent branch carries its own colour

Usage:  build_anim.py <spec-name> <project-dir>
"""
import json
import math
import sys
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent
FPS = 30

# ---------------------------------------------------------------- geometry


def load(name):
    d = json.loads((DOCS / ("%s.excalidraw" % name)).read_text())
    return {e["id"]: e for e in d["elements"] if not e.get("isDeleted")}, d["elements"]


def bbox(elements):
    xs, ys = [], []
    for e in elements:
        if e["type"] in ("line", "arrow"):
            px = [p[0] for p in e["points"]]
            py = [p[1] for p in e["points"]]
            xs += [e["x"] + min(px), e["x"] + max(px)]
            ys += [e["y"] + min(py), e["y"] + max(py)]
        else:
            xs += [e["x"], e["x"] + e["width"]]
            ys += [e["y"], e["y"] + e["height"]]
    return min(xs), min(ys), max(xs), max(ys)


class World:
    """Excalidraw coordinates -> background-image coordinates."""

    def __init__(self, elements, pad=10):
        self.x0, self.y0, x1, y1 = bbox(elements)
        self.pad = pad
        self.w = (x1 - self.x0) + 2 * pad
        self.h = (y1 - self.y0) + 2 * pad

    def pt(self, x, y):
        return (x - self.x0 + self.pad, y - self.y0 + self.pad)

    def rect(self, e):
        x, y = self.pt(e["x"], e["y"])
        return (x, y, e["width"], e["height"])

    def path(self, e):
        return [self.pt(e["x"] + p[0], e["y"] + p[1]) for p in e["points"]]


def plen(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


# ---------------------------------------------------------------- schedule


def schedule(spec, W, els):
    """Resolve every stop's fire time, honouring forks and joins."""
    stops, edges = spec["stops"], spec["edges"]

    geom = {}
    for sid, s in stops.items():
        if "rect" in s:
            x, y = W.pt(s["rect"][0], s["rect"][1])
            geom[sid] = (x, y, s["rect"][2], s["rect"][3])
        else:
            geom[sid] = W.rect(els[s.get("el", sid)])

    for e in edges:
        if "pts" in e:
            e["path"] = [W.pt(*p) for p in e["pts"]]
        else:
            e["path"] = W.path(els[e["el"]])
        e["len"] = plen(e["path"])
        e["travel"] = min(max(e["len"] / spec.get("speed", 1500.0),
                              spec.get("hop_min", 0.34)), spec.get("hop_max", 1.15))

    incoming = {sid: [] for sid in stops}
    outgoing = {sid: [] for sid in stops}
    for e in edges:
        incoming[e["to"]].append(e)
        outgoing[e["from"]].append(e)

    fire = {sid: s["t0"] for sid, s in stops.items() if "t0" in s}
    dwell = spec.get("dwell", 0.24)

    # Relax until every stop has a time: a stop fires when its last pulse lands.
    for _ in range(len(stops) + 2):
        for sid in stops:
            if sid in fire or not incoming[sid]:
                continue
            if all(e["from"] in fire for e in incoming[sid]):
                arrivals = []
                for e in incoming[sid]:
                    d = fire[e["from"]] + stops[e["from"]].get("dwell", dwell)
                    e["depart"] = d
                    arrivals.append(d + e["travel"])
                fire[sid] = max(arrivals) + stops[sid].get("delay", 0.0)
    missing = [s for s in stops if s not in fire]
    if missing:
        raise SystemExit("unreachable stops: %s" % missing)

    for e in edges:
        e.setdefault("depart", fire[e["from"]] + stops[e["from"]].get("dwell", dwell))
        e["arrive"] = e["depart"] + e["travel"]
        e["join"] = fire[e["to"]]          # when the wait ends
    return geom, fire


# ---------------------------------------------------------------- emit


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build(spec_name, outdir):
    spec = SPECS[spec_name]
    els, order = load(spec["diagram"])
    W = World(order)
    geom, fire = schedule(spec, W, els)
    edges = spec["edges"]

    lead = spec.get("lead_in", 1.1)
    for k in fire:
        fire[k] += lead
    for e in edges:
        e["depart"] += lead
        e["arrive"] += lead
        e["join"] += lead

    end = max(fire.values()) + spec.get("tail", 2.6)
    total = round(math.ceil(end * FPS) / FPS, 3)

    # ---- camera keys: each frames a set of stops, resolved from real geometry
    keys = []
    for k in spec["camera"]:
        ref, off = k["at"]
        t = (lead if ref == "start" else fire[ref]) + off
        if k.get("world"):
            # frame the entire page, so the heading and every box stay in shot
            pad = k.get("pad", 40)
            s_ = min(1920.0 / (W.w + 2 * pad), 1080.0 / (W.h + 2 * pad))
            keys.append({"t": max(t, 0.0), "cx": W.w / 2, "cy": W.h / 2,
                         "s": s_, "dur": k.get("dur", 1.3)})
            continue
        xs0 = [geom[i][0] for i in k["ids"]]
        ys0 = [geom[i][1] for i in k["ids"]]
        xs1 = [geom[i][0] + geom[i][2] for i in k["ids"]]
        ys1 = [geom[i][1] + geom[i][3] for i in k["ids"]]
        pad = k.get("pad", 150)
        x0, y0, x1, y1 = min(xs0) - pad, min(ys0) - pad, max(xs1) + pad, max(ys1) + pad
        s = min(1920.0 / (x1 - x0), 1080.0 / (y1 - y0), k.get("max_scale", 1.0))
        keys.append({"t": max(t, 0.0), "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2,
                     "s": s, "dur": k.get("dur", 1.3)})
    keys.sort(key=lambda k: k["t"])

    def cam_xy(k):
        return (960.0 - k["cx"] * k["s"], 540.0 - k["cy"] * k["s"])

    # ---- markup
    hl, pulses, labels = [], [], []
    for sid, s in spec["stops"].items():
        x, y, w, h = geom[sid]
        g = s.get("grow", 10)
        hl.append(
            '      <div class="hl" id="hl-%s" style="left:%.1fpx;top:%.1fpx;'
            'width:%.1fpx;height:%.1fpx;--c:%s"></div>'
            % (sid, x - g, y - g, w + 2 * g, h + 2 * g, s.get("color", "#2563eb")))
    for i, e in enumerate(edges):
        pulses.append('      <div class="pulse" id="pu-%d" style="--c:%s"></div>'
                      % (i, e.get("color", "#2563eb")))

    for lb in spec.get("labels", []):
        labels.append(
            '    <div class="cap" id="cap-%s"><b>%s</b><span>%s</span></div>'
            % (lb["id"], esc(lb["title"]), esc(lb["sub"])))

    # ---- timeline
    js = []
    seen = set()

    def ft(sel, frm, to, pos):
        """A fromTo, with immediateRender off on every repeat of a selector.

        GSAP applies fromTo from-values when the tween is authored, not when it
        plays, so without this the last-authored tween defines the element's
        resting state and every block renders lit at t=0.
        """
        extra = "" if sel not in seen else ", immediateRender: false"
        seen.add(sel)
        return 'tl.fromTo(%s, { %s }, { %s%s }, %.3f);' % (sel, frm, to, extra, pos)

    js.append('const tl = gsap.timeline({ paused: true });')
    k0 = keys[0]
    x0, y0 = cam_xy(k0)
    js.append('gsap.set("#cam", { x: %.2f, y: %.2f, scale: %.5f });' % (x0, y0, k0["s"]))
    # A baseline per element, not per class: these are the resting values every
    # fromTo below departs from, so a seek to any frame lands the same way.
    for sid in spec["stops"]:
        js.append('gsap.set("#hl-%s", { opacity: 0, scale: 1.06, '
                  'transformOrigin: "50%% 50%%" });' % sid)
    for i, e in enumerate(edges):
        js.append('gsap.set("#pu-%d", { opacity: 0, scale: 1, x: %.1f, y: %.1f, '
                  'transformOrigin: "50%% 50%%" });'
                  % (i, e["path"][0][0], e["path"][0][1]))
    if labels:
        js.append('gsap.set(".cap", { opacity: 0, y: 26 });')

    prev = k0
    for i, k in enumerate(keys[1:]):
        px, py = cam_xy(prev)
        nx, ny = cam_xy(k)
        # never run into the next move, or the two tweens fight over #cam
        nxt = keys[i + 2]["t"] if i + 2 < len(keys) else total
        dur = max(min(k["dur"], nxt - k["t"] - 0.05), 0.25)
        js.append(ft('"#cam"',
            'x: %.2f, y: %.2f, scale: %.5f' % (px, py, prev["s"]),
            'x: %.2f, y: %.2f, scale: %.5f, duration: %.3f, ease: "power2.inOut"'
            % (nx, ny, k["s"], dur), k["t"]))
        prev = k

    for sid, s in spec["stops"].items():
        t = fire[sid]
        sel = '"#hl-%s"' % sid
        js.append(ft(sel, 'opacity: 0, scale: 1.06',
                     'opacity: 1, scale: 1, duration: 0.26, ease: "power3.out"', t))
        js.append(ft(sel, 'opacity: 1',
                     'opacity: 0.30, duration: 0.7, ease: "power1.inOut"', t + 0.85))

    for i, e in enumerate(edges):
        p = e["path"]
        sel = '"#pu-%d"' % i
        js.append(ft(sel, 'opacity: 0, x: %.1f, y: %.1f' % (p[0][0], p[0][1]),
                     'opacity: 1, duration: 0.14, ease: "none"', e["depart"]))
        # one tween per straight run, so the dot tracks the drawn polyline
        seg = [math.dist(p[j], p[j + 1]) for j in range(len(p) - 1)]
        tot = sum(seg) or 1.0
        # Pre-round the segment boundaries and take durations as their
        # differences, so the emitted numbers never drift into an overlap.
        bounds, acc = [round(e["depart"], 3)], e["depart"]
        for s in seg:
            acc += e["travel"] * s / tot
            bounds.append(round(acc, 3))
        for j in range(len(p) - 1):
            dur = round(bounds[j + 1] - bounds[j], 3)
            if dur < 0.002:
                continue
            js.append(ft(sel, 'x: %.1f, y: %.1f' % (p[j][0], p[j][1]),
                         'x: %.1f, y: %.1f, duration: %.3f, ease: "none"'
                         % (p[j + 1][0], p[j + 1][1], dur), bounds[j]))
        waitfor = e["join"] - e["arrive"] - 0.06   # land back at rest before the fade
        if waitfor > 0.1:
            # parked at the join, breathing, until the block's last input lands.
            # An even number of half-cycles, sized to fill the wait exactly, so
            # it ends at scale 1 and never overlaps the fade-out.
            cycles = max(2 * round(waitfor / 1.04), 2)
            js.append(ft(sel, 'scale: 1',
                         'scale: 1.8, duration: %.3f, ease: "sine.inOut", '
                         'yoyo: true, repeat: %d' % (waitfor / cycles, cycles - 1),
                         e["arrive"]))
        js.append(ft(sel, 'opacity: 1, scale: 1',
                     'opacity: 0, scale: 2.6, duration: 0.3, ease: "power2.out"',
                     e["join"]))

    for lb in spec.get("labels", []):
        t = fire[lb["after"]] + lb.get("off", 0.0)
        js.append('tl.fromTo("#cap-%s", { opacity: 0, y: 26 }, '
                  '{ opacity: 1, y: 0, duration: 0.42, ease: "power3.out" }, %.3f);' % (lb["id"], t))
        js.append('tl.fromTo("#cap-%s", { opacity: 1 }, '
                  '{ opacity: 0, duration: 0.4, ease: "power1.in" }, %.3f);'
                  % (lb["id"], t + lb.get("hold", 2.4)))

    js.append('window.__timelines["diagram"] = tl;')
    js.append('tl.seek(0);')

    pu = spec.get("pulse_px", 40)
    scene = SCENE % {
        "w": W.w, "h": W.h, "img": spec["diagram"],
        "pu": pu, "puh": pu / 2.0,
        "hl": "\n".join(hl), "pulses": "\n".join(pulses),
        "labels": "\n".join(labels),
        "js": "\n    ".join(js),
    }
    root = ROOT % {"total": total, "title": esc(spec["title"])}

    out = Path(outdir)
    (out / "compositions").mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "compositions" / "diagram.html").write_text(scene)
    (out / "index.html").write_text(root)
    print("%s: %.2fs, %d stops, %d edges, world %.0fx%.0f"
          % (spec_name, total, len(spec["stops"]), len(edges), W.w, W.h))
    return total


SCENE = """<template>
  <style>
    #root { position: absolute; inset: 0; background: #ffffff; overflow: hidden; }
    #cam { position: absolute; left: 0; top: 0; width: %(w).1fpx; height: %(h).1fpx;
           transform-origin: 0 0; will-change: transform; }
    #bg { position: absolute; left: 0; top: 0; width: %(w).1fpx; height: %(h).1fpx;
          image-rendering: auto; }
    /* Outer glow only: an inset shadow hazes the method name inside the block. */
    .hl { position: absolute; border-radius: 16px; pointer-events: none;
          border: 5px solid var(--c);
          box-shadow: 0 0 30px 8px var(--c); }
    .pulse { position: absolute; left: 0; top: 0; width: %(pu).0fpx; height: %(pu).0fpx;
             margin: -%(puh).1fpx 0 0 -%(puh).1fpx; border-radius: 50%%; pointer-events: none;
             background: radial-gradient(circle, #ffffff 0%%, var(--c) 42%%,
                         rgba(255,255,255,0) 72%%);
             box-shadow: 0 0 30px 10px var(--c); }
    .cap { position: absolute; left: 96px; bottom: 74px; max-width: 1180px;
           font-family: "IBM Plex Mono", monospace; color: #0f172a; }
    .cap b { display: block; font-size: 44px; font-weight: 700; letter-spacing: -0.01em; }
    .cap span { display: block; margin-top: 10px; font-size: 26px; color: #475569; }
  </style>
  <div id="root" data-composition-id="diagram" data-width="1920" data-height="1080"
       data-layout-allow-overflow data-layout-allow-overlap>
    <div id="cam">
      <img id="bg" src="assets/%(img)s.png" alt="" />
%(hl)s
%(pulses)s
    </div>
%(labels)s
  </div>
  <script>
    %(js)s
  </script>
</template>
"""

ROOT = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1920, height=1080" />
    <title>%(title)s</title>
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { width: 1920px; height: 1080px; overflow: hidden; background: #ffffff; }
      #root { width: 100%%; height: 100%%; position: relative; }
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="%(total)s"
         data-width="1920" data-height="1080">
      <div id="diagram" data-composition-id="diagram"
           data-composition-src="compositions/diagram.html"
           data-start="0" data-duration="%(total)s" data-track-index="0"
           data-track-kind="graphics" data-width="1920" data-height="1080"></div>
    </div>
    <script>
      window.__timelines["main"] = gsap.timeline({ paused: true });
    </script>
  </body>
</html>
"""

from anim_specs import SPECS  # noqa: E402

if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
