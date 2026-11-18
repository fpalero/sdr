# How to see the satellites (PRNs) and their C/N₀ — implementation steps

> **Scope:** this document is the *plan*, not the implementation. It describes what to
> build, in what order, with which parameters, and how to prove each step works.
> Nothing here is code to paste; the algorithm descriptions are meant to be implemented
> once the steps are understood and verified.

---

## 0. Why the current plot can never show them

`l1_stream.py` draws a PSD of the raw IQ. GPS L1 C/A is **spread spectrum**:

| Quantity | Value |
|---|---|
| L1 C/A main lobe (null-to-null) | 2.046 MHz |
| Received power with a good antenna | ≈ −128 dBm |
| Thermal noise in a 2.048 MHz band (kTB, 290 K) | ≈ −111 dBm |
| Signal vs noise in that band | **≈ −17 dB** |

A signal 15–20 dB *under* the noise is, mathematically, a flat line in a PSD. The only
thing above the floor in the current capture is the receiver's own DC/LO-leakage spike at
the centre frequency (+24 dB, an artifact). No amount of gain, FFT size or averaging will
make a PRN appear in that plot.

**The information exists only after despreading**: correlate the samples with each
satellite's 1023-chip replica code, over a grid of code phases and Doppler shifts. The
peak of that correlation is the satellite; its height above the noise gives C/N₀.

There are two ways to get this, and they are not either/or — do A first, it is already
installed and costs zero code.

---

## 1. Decide which path, and in which order

| | Path A — gnss-sdr | Path B — own correlator |
|---|---|---|
| Effort | none (installed, configs in repo) | one new module + tests |
| Gives | per-PRN C/N₀, Doppler, pseudoranges, PVT | per-PRN C/N₀ estimate, Doppler, code phase |
| Runs | separately from `l1_stream.py` (one program owns the dongle) | can be integrated into the live plot |
| Use it to | **prove there is sky view**, and calibrate Path B | show a bar chart in your own tool |

**Order:** Path A steps 2–4 → Path B steps 5–14. Path B's absolute C/N₀ is only
trustworthy once it agrees with Path A on the same recording (step 12).

---

## 2. Path A — step 1: make a recording with sky view

Indoors there is nothing to acquire; this is the single most common reason for
"no satellites". The existing indoor captures (`with_ant.bin`, `no_ant.bin`) acquire
zero channels — verified: 4.9 s of `with_ant.bin` processed in 0.45 s, no channel
started.

1. Go outdoors (or at least a window with a wide open sky view; ideally a rooftop).
2. Active antenna connected, bias-T **on** — the LNA is unpowered otherwise.
3. Fixed gain 40 dB (not `auto`: AGC in a noise-only band wanders).
4. Record **at least 60 s**. Acquisition needs ~1 ms of signal; *tracking* and
   navigation need minutes because the ephemeris is a 30 s repeat and a fix needs four
   satellites. A 5 s file can acquire but will never produce a reliable fix.
5. Keep the dongle's rate at **2.048 MSps** — 2 samples/chip, and the same rate the
   existing GNSS-SDR configs expect.
6. Do not move the antenna during the recording (code phase and Doppler must stay put).

Sanity check before running GNSS-SDR: the file should have a healthy noise floor
(RMS ≈ 0.006, no ADC saturation) and be complex64. `with_ant.bin`/`no_ant.bin` already
satisfy that — they are just from indoors.

---

## 3. Path A — step 2: run GNSS-SDR on the file

1. Copy `gnss-L1-file.conf`, point `SignalSource.filename` at the new recording
   (absolute path is safer — a relative path resolves against the *current* directory,
   not the file's directory).
2. Set `Observables.dump=true` — this is what writes the per-satellite numbers.
3. Keep `Acquisition_1C.doppler_max=5000` and `doppler_step=500`: with 1 ms coherent
   integration, the Doppler bin is 1 kHz wide, so a 500 Hz step is the correct
   half-bin search. A larger step loses up to ~4 dB at the bin edges.
4. Keep `Channels_1C.count=8`. Each channel is one satellite; 8 is enough for a fix and
   keeps CPU sane on this machine.
5. Run it from the directory where you want the output files to land.

The config format is version-picky (this is GNSS-SDR 0.0.20): first line `[GNSS-SDR]`,
**flat keys** (`SignalSource.implementation=…`, not `[SignalSource]` sections), filter
bands normalised to 0–1, `DataTypeAdapter.implementation=Pass_Through`. Both repo configs
already satisfy all of this — reuse them rather than writing a new one from scratch.

---

## 4. Path A — step 3: read the output, and set expectations

Two output routes, pick either:

| Route | What you get | How it is enabled |
|---|---|---|
| `observables.dat` | text table, one row per satellite per epoch; **column 9 is `cn0_db_hz`** (then `carrier_doppler_hz`, `carrier_phase_rads`, `code_phase_samples`, …) | `Observables.dump=true` |
| Monitoring JSON over UDP | the same values, live, as JSON datagrams | `Monitor.enable_monitor=true`, `TrackingMonitor.enable_monitor=true`, `Monitor.udp_port=…` |

The console also prints a per-satellite line containing `with CN0=` when a channel
starts tracking; the definitive source is the two above.

**Expected numbers (what "working" looks like):**

| Situation | C/N₀ |
|---|---|
| Sky view, decent antenna | 35–48 dB-Hz |
| High elevation, clear horizon | 45–50 dB-Hz |
| Low elevation / obstructed | 30–35 dB-Hz |
| Below `Tracking_1C.cn0_min=30` | channel dropped |
| Anything visible indoors through a wall | typically nothing at all |

A 60 s outdoor recording from this setup previously tracked **PRN 10, 16, 24, 30**
(see `../GNSS_GUIDE.md` §8). If a new outdoor recording produces zero satellites, suspect
in this order: bias-T not actually on, antenna not connected to the LNA input, gain too
low, wrong centre frequency (1575.42 MHz is GPS L1; 1575.42 is not the Iridium band),
recording made indoors.

No PVT fix within 60 s is normal — that is not a failure of acquisition.

---

## 5. Path B — step 1: fix the sampling contract

Everything downstream assumes three things. Write them down before coding:

1. **Sample rate** 2.048 MSps → 2048 samples per 1 ms code period, and **exactly**
   `fs / 1.023e6 ≈ 2.00195` samples per chip.
2. **One block = one code period = 2048 samples.** The C/A code repeats exactly every
   1 ms, so a block of 2048 samples contains exactly one full code period regardless of
   where the epoch starts. This is what makes FFT-based circular correlation valid.
3. **Non-coherent averaging over K blocks.** K blocks of 1 ms each; the total dwell is
   `K` ms. More blocks = better sensitivity (≈ +3 dB per doubling, i.e. per doubling of
   K in the noise-limited regime, minus squaring loss).

If the rate is not exactly 2.048 MSps (the R820T snaps to what its 28.8 MHz crystal can
divide), read the **actual** rate back from the device and use *that* for the replica
sampling and the FFT axis. A 0.1 % rate error is ~1 chip of drift over 1 s of dwell:
harmless for a 20 ms scan, fatal for long coherent integration.

---

## 6. Path B — step 2: generate the 32 C/A codes

Each PRN has its own 1023-chip sequence, generated (not stored) from two 10-stage LFSRs:

- **G1**: feedback = stage 3 XOR stage 10.
- **G2**: feedback = stage 2 XOR stage 3 XOR stage 6 XOR stage 8 XOR stage 9 XOR stage 10.
- Both start from **all ones**; the output is stage 10 of each register, chip by chip,
  for 1023 cycles. The sequence then repeats — the period really is exactly 1023 chips.
- **PRN code = G1 ⊕ G2 delayed by d chips**, mapped to ±1. The delay `d` is per PRN:

| PRN | d | PRN | d | PRN | d | PRN | d |
|---|---|---|---|---|---|---|---|
| 1 | 5 | 9 | 141 | 17 | 469 | 25 | 513 |
| 2 | 6 | 10 | 251 | 18 | 470 | 26 | 514 |
| 3 | 7 | 11 | 252 | 19 | 471 | 27 | 515 |
| 4 | 8 | 12 | 254 | 20 | 472 | 28 | 516 |
| 5 | 17 | 13 | 255 | 21 | 473 | 29 | 859 |
| 6 | 18 | 14 | 256 | 22 | 474 | 30 | 860 |
| 7 | 139 | 15 | 257 | 23 | 509 | 31 | 861 |
| 8 | 140 | 16 | 258 | 24 | 512 | 32 | 862 |

**Validate the generator before trusting anything else** — three independent checks,
none of which needs the other code paths:

1. **PRN 1's first 10 chips must be `1 1 0 0 1 0 0 0 0 0`** (IS-GPS-200). This catches
   inverted polarity and swapped register stages.
2. **Autocorrelation**: peak 1023 at zero shift; every other shift must be one of
   **{−1, +63, −65}**. Nothing else may appear. This property is unique to valid C/A
   codes, so it catches a wrong tap set.
3. **Cross-correlation**: over all 496 PRN pairs and all shifts, the maximum absolute
   value must be **≤ 65**. A wrong delay value produces pairs above 100 and shows up
   immediately.

Do not skip these: a generator that is wrong in the same way as the detector's replica
still "detects" synthetic signals, so testing against your own replica proves nothing.

---

## 7. Path B — step 3: build the sampled replica

The replica must be sampled at the receiver's rate, not left as 1023 chips:

1. Take the 1023-chip ±1 sequence.
2. For each of the 2048 sample indices in a block, the chip index is the integer part of
   `sample_index × 1.023e6 / fs`, taken modulo 1023.
3. The result is 2048 samples of ±1 — the code as the receiver would have sampled it.

Why not resample to exactly 2 samples/chip (2046 samples)? Because then the block would
be 2046 samples while a code period at 2.048 MSps is 2048, and the correlation would
drift by 2 samples per block. The one-block-equals-one-period property matters more than
the 0.1 % chip-rate mismatch, which costs about 0.1 dB.

---

## 8. Path B — step 4: Doppler search

1. Search **±5 kHz** around 1575.42 MHz. A static receiver sees at most ±5 kHz from
   satellite motion (up to ~±800 Hz from the satellite's line-of-sight velocity plus
   ~±4 kHz of receiver oscillator error; a cold, cheap TCXO can be off by several ppm,
   and 5 ppm at L1 is 7.9 kHz — if nothing is ever detected, widen to ±10 kHz once).
2. Step **500 Hz**: the coherent integration is 1 ms, so the correlation response is a
   sinc of width 1 kHz. Half-bin stepping keeps the worst-case loss at ~4 dB. Using the
   full 1 kHz step costs up to 4 dB at the edges; using 250 Hz doubles the compute for
   ≤1 dB.
3. Number of bins: 2 × 5000 / 500 + 1 = **21** bins.

---

## 9. Path B — step 5: the correlator

Parallel code-phase search via FFT, per Doppler bin:

1. Precompute the FFT of the signal **per block** (2048-point). This is independent of
   PRN and Doppler, so it is computed once and reused 32 × 21 times.
2. For each Doppler bin, multiply the (real, ±1) replica by a complex exponential of that
   frequency over one block, then FFT it. Mixing the replica is equivalent to mixing the
   signal, and it lets the replica spectrum be reused across all K blocks.
3. Correlation for all 2048 code phases at once = inverse FFT of
   `signal_spectrum × conjugate(replica_spectrum)`. The magnitude squared of that is the
   correlation power; its index is the code phase.
4. Average the power over the K blocks (non-coherent). Averaging *power*, never
   amplitude: the carrier phase is unknown and drifts, so amplitude averaging cancels.
5. **Keep the result as a 2-D grid: Doppler × code phase** (21 × 2048 cells).

**The single most important pitfall here:** do not sum the grid over Doppler bins before
picking the peak. If you collapse Doppler first, the signal — which exists in exactly one
Doppler bin — is divided by the number of bins, and the C/N₀ estimate is low by
`10·log10(21) ≈ 13 dB`. Peak-pick the **global maximum of the 2-D grid**, and use the
**mean of the whole 2-D grid** as the noise reference. (This exact mistake, in a scratch
build, produced a constant ≈ −10 dB bias on known synthetic signals.)

---

## 10. Path B — step 6: the detection metric and C/N₀

1. `Γ = max(grid) / mean(grid)` — peak power divided by the average power of one cell.
2. The mean of the grid is the noise power per cell (the signal occupies 1 cell of
   ~43 000, so it does not move the mean).
3. For a matched filter with coherent integration time `T`, the output SNR is
   `C/N₀ × T`. Therefore `Γ ≈ 1 + C/N₀ × T`, and the estimate is:

   **C/N₀ [dB-Hz] = 10 · log₁₀( (Γ − 1) / T )**, with `T` in seconds.

   The `− 1` is not cosmetic: at 45 dB-Hz and T = 1 ms, `Γ ≈ 32.6`. Dropping the `−1`
   gives 45.1 dB-Hz (fine here) but at 30 dB-Hz, `Γ ≈ 2` and dropping it reports
   33 dB-Hz — a 3 dB lie in exactly the region where you are deciding "is this real?".

4. Agreement with Path A **must** land within ±2 dB. If a constant offset remains,
   calibrate it against GNSS-SDR's tracked C/N₀ on the same recording and record the
   correction as a named constant with a comment saying where it came from. Never leave
   an unexplained offset in the formula.

---

## 11. Path B — step 7: choose the threshold from statistics, not vibes

The peak of a pure-noise grid is not small. For M cells and K averaged blocks, the
noise-only peak sits at roughly `Γ_noise − 1 ≈ ln(M)/K`, i.e. it reports a C/N₀ of:

| K (blocks, ms of dwell) | cells searched | noise-only "C/N₀" | usable threshold |
|---|---|---|---|
| 1 | 43 008 | **≈ 40 dB-Hz** | none — every PRN looks detected |
| 10 | 43 008 | ≈ 30 dB-Hz | 36 dB-Hz |
| **20** | 43 008 | **≈ 27 dB-Hz** | **33 dB-Hz** (≈6 dB margin) |
| 100 | 43 008 | ≈ 20 dB-Hz | 26 dB-Hz |

Consequences for the design:

1. **K = 20 blocks (20 ms) is the minimum honest default.** With one 1 ms block, noise
   alone produces ~40 dB-Hz peaks and the detector is useless.
2. **33 dB-Hz** is a sensible detection threshold at K = 20, and it coincides with
   `Tracking_1C.cn0_min=30` used by GNSS-SDR (which additionally verifies lock).
3. If you want a truly statistical threshold instead of a fixed dB value, compute the
   false-alarm probability directly from the exponential/gamma tail of the averaged
   periodogram: `Pfa = 1 − (1 − exp(−Γ_crit))^M` per block, and pick `Γ_crit` for
   `Pfa = 1e-3`. Do this only after the fixed threshold agrees with Path A.

Also report the **code phase** and **Doppler** of the peak, not just C/N₀: a real
satellite's Doppler is consistent across scans (it drifts at ≤1 Hz/s) and its code phase
advances by ~1 ms per ms. Noise peaks jump randomly. Continuity across scans is free
extra validation.

---

## 12. Path B — step 8: verification matrix (do these in this order)

| # | Test | Expected | If it fails |
|---|---|---|---|
| 1 | PRN 1 first 10 chips | `1100100000` | wrong register stage order / polarity |
| 2 | Autocorrelation off-peaks | only {−1, 63, −65} | wrong taps |
| 3 | Max cross-correlation | ≤ 65 | wrong G2 delay table |
| 4 | Pure noise, 32 PRNs, K=20 | **nothing** ≥ 33 dB-Hz; best ≈ 27 dB-Hz | threshold too low / peak-picking collapsed over Doppler |
| 5 | Synthetic signal, PRN 5, +1500 Hz, known C/N₀ 30/35/40/45/50 | estimate within ±2 dB; Doppler +1500 Hz; correct code phase | normalisation or the `−1` term; Doppler sign convention |
| 6 | Same, with `--rate` 3.072e6 | still correct | replica sampling assumes 2 samples/chip |
| 7 | `no_ant.bin` (5 s, indoor, no antenna) | nothing | detector is producing false positives |
| 8 | `with_ant.bin` (indoor) | nothing (verified: GNSS-SDR acquired 0 channels) | same |
| 9 | Outdoor 60 s recording, Path A vs Path B | same PRNs, C/N₀ within ±2 dB | calibration (step 10.4) |

Tests 4–8 need no sky view, so the detector can be fully validated on a desk. Only test 9
requires going outside, and it is the one that proves the chain end to end.

---

## 13. Path B — step 9: only then integrate into the live view

Constraints that shape the integration, all measurable today:

1. **One program owns the dongle.** GNSS-SDR and `l1_stream.py` cannot run at the same
   time. Decide: either the streaming view or GNSS-SDR, never both.
2. **Acquisition needs ≥20 ms of contiguous samples**, but the live reader already keeps
   a rolling buffer — reuse it instead of opening a second reader.
3. **Cost per full scan** (32 PRN × 21 Doppler × 20 blocks): precompute K signal FFTs,
   precompute 32 × 21 replica FFTs, then 13 440 inverse FFTs of 2048 points. In numpy
   that is sub-second; it is *not* something to do inside a 1 fps GUI callback on top of
   the existing 500 ms redraw. Run it every N frames (for example once every 2–5 s), or
   in the capture thread, and publish the result to the plot as a finished array.
4. **Do not touch the PSD/time-domain subplots.** A third subplot (C/N₀ per PRN, bars,
   threshold line) is additive; the existing two keep working exactly as they do now.
5. **Snapshot semantics**: acquisition is a *point-in-time* measurement over the last
   20 ms, not a smoothed track. Values will jump ±2–3 dB between scans; that is normal
   and is why a threshold with margin, and a repeat-before-you-believe-it rule, matter.
6. If the rate is not exactly 2.048 MSps, the block length must be computed from the
   **actual** rate and must divide the code period exactly; otherwise the "one block =
   one code period" contract of step 5 breaks and sensitivity collapses silently.

---

## 14. What "done" looks like

- [ ] Path A reproduces ≥1 tracked satellite outdoors, with C/N₀ in `observables.dat`.
- [ ] Path B passes tests 1–8 of the verification matrix with no sky view.
- [ ] Path B agrees with Path A within ±2 dB on the same outdoor recording (test 9).
- [ ] The live view shows a bar per PRN, with a threshold line, refreshed every few
      seconds, and the existing PSD/time subplots unchanged.
- [ ] A noise-only run shows nothing above threshold — the detector's most important
      property is what it *doesn't* report.

---

## 15. Related reading (PySDR)

PySDR (https://pysdr.org) is a good companion for the DSP background. Only these
chapters map onto this document; read them in the order that matches the work you are
doing, not front to back.

| Chapter | Take from it | Use it for |
|---|---|---|
| **2. Frequency Domain** | PSD, FFT bin width, why averaging changes what you see | §0 (why the flat line is expected), and reading the existing PSD subplot |
| **3. IQ Sampling** | Nyquist on I/Q = `rate` = bandwidth; the `freq ± rate/2` window | §5 (sampling contract), step 2 of Path A (2.048 MSps) |
| **24. Detection using Correlation** | correlation gain over noise, and how to set a detection threshold from statistics instead of a guess | §9 (correlator) and §11 (threshold: cell count vs. noise-only peak) |
| **17. Synchronization** | Mueller & Muller symbol sync, Costas loop, phase/frequency error detectors | only *after* acquisition: the tracking stage this document stops short of |

**Not relevant:** ch. 18 "End-to-End Example with RDS". It decodes the Radio Data
System subcarrier inside FM broadcast (57 kHz, BPSK 1187.5 sym/s, differential coding,
104-bit groups with CRC). It shares only the generic lesson "a signal needs the right
processing to be readable" — there are no PRN codes, no Doppler search and no C/N₀
estimation in it, and its signal is *visible* in the FM-demodulated PSD, which is the
opposite of our SNR regime (§0).

**What PySDR will not give you** for this task: the IS-GPS-200 PRN code generator and
G2 delay table (§6), the FFT-based parallel code-phase search (§9), the `Γ − 1`
C/N₀ formula and its squaring/normalisation subtleties (§10), and the noise-only peak
level that fixes the minimum dwell and the threshold (§11). Those are GNSS-specific and
are the reason this document exists.
