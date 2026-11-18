# TODO_IMPROVES.md — the four changes to make, in order

Minimal, high-value changes to stop reporting false positives and to detect
more satellites. Apply them **one at a time** and watch the log in between:
each one teaches you something only visible in isolation.

The broader roadmap lives in `TODO.md`. This file is only the short path.

---

## Why there are false positives: the arithmetic

`params["PFA"] = 1e-2` (`src/main.py:38`) is the false-alarm probability **per
PRN, per dwell**. With 32 PRNs searched about once per second:

```
32 PRNs × 0.01 = 0.32 false alarms per scan ≈ 1 every 3 seconds
```

Count the timestamps in `sources/output/salida.log` — 22:26:20, :21, :34, :35,
:35, :37, :40, :41, :46, :48 — about 0.3 per second. **The observed false-alarm
rate matches the configured PFA almost exactly.** The detector is not broken; it
is doing precisely what it was told. That is also why every false line shows
`peak/threshold` between 1.00 and 1.12: those are the tail of the noise
distribution, which by definition lands just above the threshold.

Note: the noise-variance estimator is *not* the problem. Correlating against a
white ±1 sequence instead of a 2-sample-per-chip replica yields the same
`E[|corr|²] = 2Nσ²`, because all that matters is `|c[n]| = 1`. Don't spend time
there.

### How to tell a satellite from a noise peak in your own log

| | Real satellite | Noise peak |
|---|---|---|
| Doppler across scans | stable, drifts <1 Hz/s | jumps randomly over the grid |
| `peak/threshold` | 1.5, 3, 10 — clearly over | 1.0–1.15, always at the edge |
| C/N0 | spread of values, 30–45 dB-Hz | all identical (the noise floor) |

In `salida.log`, G14 appears at +3935, then −2210, then −2250 Hz, and the
Dopplers of all detections are spread roughly uniformly across ±10 kHz. A
uniform spread over the search grid is the signature of noise; real satellites
give a handful of discrete, repeating values.

---

## Change 1 — Fix the false-alarm probability

Two edits. The single biggest win, and the only one that should be done first.

```python
# src/main.py:38
params["PFA"] = float(1e-6)        # 32 PRNs × 1e-6 ≈ 1 false alarm per 9 hours
```

```python
# src/acq/acq.py:333 — delete the fudge factor
threshold = threshold_base
```

The `* 1.15` is a band-aid over the wrong PFA: it makes the stated PFA a lie and
costs sensitivity. With PFA set correctly it is not needed.

- [ ] Apply Change 1 **alone**, and confirm the log goes quiet apart from
      genuine satellites, before touching anything else.

---

## Change 2 — The peak / second-peak test

The standard GNSS acquisition metric, and the best thing to learn here: **it
needs no noise estimate at all.** A real code correlation is one isolated
triangular peak about one chip wide; noise is a field of peaks of similar
height. So compare the peak against its competition instead of against a
modelled noise floor — which makes this the one test that stays trustworthy when
interference or a mis-set gain moves that floor.

```python
# src/acq/acq.py
def compute_peak_ratio(search_space, delay_index, params, fs_hz):
    """Peak divided by the highest correlation more than one chip away."""
    n_delays = search_space.shape[1]
    exclusion = int(round(fs_hz / params["CHIP-RATE-HZ"]))   # one chip, in samples

    keep = np.ones(n_delays, dtype=bool)
    excluded = np.arange(delay_index - exclusion, delay_index + exclusion + 1)
    keep[excluded % n_delays] = False                        # the code is periodic

    return search_space[:, delay_index].max() / search_space[:, keep].max()
```

In `acquire_prn`, replace the single test with both:

```python
acq["PEAK-RATIO"] = compute_peak_ratio(search_space, peak["DELAY-INDEX"], params, fs_hz)
acq["DETECTED"] = peak["POWER"] > threshold and acq["PEAK-RATIO"] >= 2.0
```

- [ ] Apply Change 2.
- [ ] Print `PEAK-RATIO` next to `peak/threshold` and watch it for a while.
      Real satellites sit at 2–5, noise peaks at 1.1–1.4. That number will teach
      you more about your receiver than any other.

---

## Change 3 — Require agreement across two consecutive scans

No satellite moves 6 kHz in two seconds, which is what the log claims. Minimal
version, in `main()`:

```python
scan = 0
last_hit = {}            # prn -> (scan, doppler)
```

```python
# inside the while loop, right after recv
scan += 1
```

```python
# where you currently do `if acq["DETECTED"]:`
if acq["DETECTED"]:
    prev = last_hit.get(prn)
    last_hit[prn] = (scan, acq["DOPPLER-HZ"])
    if prev is None or prev[0] != scan - 1 or abs(acq["DOPPLER-HZ"] - prev[1]) > 200:
        continue         # a candidate, not yet a satellite
    # ... existing print
```

Requiring the previous hit to come from the *immediately* preceding scan is what
makes this work: otherwise two unrelated false alarms hours apart could pair up.

The deeper lesson: once false alarms are suppressed by agreement, a **lower**
threshold becomes affordable. Confirmation buys sensitivity, not just
cleanliness.

- [ ] Apply Change 3 (2-of-2).
- [ ] Later: upgrade to a sliding 3-of-5 window, which tolerates a missed scan.

---

## Change 4 — More integration

One character, roughly 2 dB. The capture delivers 1 s (2,048,000 samples) and
the acquisition uses 40,960 of it.

```python
# src/main.py:28
params["N-NONCOH"] = int(50)     # 50 ms dwell instead of 20 ms
```

Understand the two limits before cranking it further:

- Non-coherent integration gains only **~5·log10(N)** dB, not 10·log10(N) — the
  squaring of the noise costs half the gain. 20→50 is ~2 dB; 20→500 is only ~7 dB.
- The hard ceiling is **code Doppler**. The code rate scales by `f_d / f_L1`, so
  at 10 kHz Doppler the delay drifts `1.023e6 × 10000 / 1.5754e9 = 6.5 chips/s`.
  Over 100 ms that is 0.65 chips: the peak smears across delay bins and
  sensitivity gets *worse*. Beyond ~100 ms each block's correlation must be
  shifted back before summing.

- [ ] Apply Change 4.
- [ ] Then study **coherent** integration, which is the real lever: 1 ms → 10 ms
      is a straight +10 dB. The price, and why it is not free: the Doppler bin
      width is `1/T_coh`, so you need 10× more bins *and* a 10× longer FFT
      (~100× the compute), and the 20 ms navigation data bits will flip sign
      inside a 10 ms window about half the time. That trade-off is the heart of
      acquisition design.

---

## Explicitly not now

- The independent-cell over-correction at `src/acq/acq.py:328`: it treats 83,968
  cells as independent when only ~21,000 are. Costs a little sensitivity, not
  correctness.
- Everything under P2 (performance) and P3 (tooling) in `TODO.md`.
- A band-limiting FIR: pointless at 2.048 MSps, since Nyquist is already
  1.024 MHz and there is no out-of-band energy left to remove.
