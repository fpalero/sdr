# TODO — improving satellite detection

Review date: 2026-11-11. Scope: `src/` (capture → acquisition → reporting).

## Diagnosis first: the current output is noise, not satellites

`sources/output/salida.log` contains dozens of "acquisitions" with:

- `C/N0` always in 34.8–35.4 dB-Hz (a 0.6 dB spread over the whole run),
- `peak/threshold` always in 1.00–1.12 (every detection sits *on* the threshold),
- the same PRN reappearing with physically impossible state changes —
  G14 at +3935 Hz, then −2210 Hz, then −2250 Hz; G28 at +4145, then −3925 Hz.

A real satellite drifts ≲1 Hz/s and its code delay evolves smoothly. These are
threshold crossings of thermal noise. The recurring ~35 dB-Hz figure is not the
satellites' C/N0 — it is the sensitivity floor of a 20 ms dwell, i.e. the weakest
thing the receiver can distinguish from noise.

Conclusion: fix trust (P0) before chasing sensitivity (P1). An improvement is
only measurable once a detection means something.

---

## P0 — make a detection trustworthy

- [ ] **Fix the false-alarm rate.** `PFA = 1e-2` in `src/main.py:38`, while the
      comment above it describes 1e-7. At ~1 scan/s × 32 PRNs this yields a false
      alarm every few seconds — exactly the observed rate. Set `PFA` to 1e-5…1e-7
      per scan and re-measure.
- [ ] **Remove the magic fudge factor.** `threshold = threshold_base * 1.15`
      (`src/acq/acq.py:333`) hides a modelling error instead of fixing it; it
      makes the stated PFA meaningless. Delete it once the noise estimate (P1) is
      sound.
- [ ] **Account for the dongle's clock error — likely the reason nothing real is
      ever found.** The search covers ±10 kHz (`src/main.py:31`), but at L1 one
      ppm of TCXO error is 1575 Hz. Good RTL-SDR units are ±1 ppm; cheap ones run
      10–50 ppm. Beyond ~6 ppm *every satellite falls outside the Doppler grid*,
      no matter how sensitive the detector is.
      - [ ] One-off calibration: wide search (±100 kHz) on a single PRN, or
            measure a known strong carrier, to estimate the ppm offset.
      - [ ] Persist the ppm value and correct **both** `center_freq` and the
            replica chip rate — the sampling clock is off by the same ppm, so the
            code rate scales too.
- [ ] **Require cross-dwell confirmation (M-of-N).** Accept a PRN only if it
      appears in ≥3 of 5 consecutive dwells with Doppler consistent within one
      bin and a code delay that evolves smoothly. This alone would have rejected
      every line in `salida.log`, and because it suppresses false alarms it also
      *buys* sensitivity: a lower per-dwell threshold becomes affordable.
- [ ] **Add the peak / second-peak metric.** Ratio of the highest peak to the
      highest peak outside ±1 chip; detect at ~1.5–2.5. It needs no noise-floor
      estimate at all, so it stays valid exactly where the chi-square threshold
      is most fragile. Report it next to `peak/threshold`.
- [ ] **Use the data you already capture.** Capture publishes 1 s blocks
      (2,048,000 samples) and acquisition consumes `20 × 2048 = 40,960` —
      2% of it (`src/main.py:61-62`). The other 98% is discarded.

## P1 — sensitivity (the actual "detect better")

- [ ] **Lengthen the dwell.** 1 ms coherent × 20 non-coherent = 20 ms, hence the
      ~35 dB-Hz floor. Indoor/window GPS arrives at 25–35 dB-Hz, so you are
      floor-limited. Target 10 ms coherent × 10–100 non-coherent (0.1–1 s):
      roughly **10–17 dB** of gain, the single largest available win.
- [ ] **Handle nav-data bit transitions.** Coherent integration beyond 20 ms is
      destroyed by data bit sign flips. Either cap coherent time at 10 ms, or use
      differentially-coherent accumulation (`sum of conj(C_k)·C_{k+1}`, ~1.5–2 dB
      better than non-coherent squaring), or search the bit-sign hypotheses.
- [ ] **Match the Doppler step to the coherent time.** 500 Hz is right for 1 ms,
      but a 10 ms coherent integration needs ~50 Hz. A half-bin offset costs up
      to 3.9 dB; `step = 2/(3·T_coh)` caps the scalloping loss near 1 dB.
- [ ] **Compensate code Doppler for long dwells.** The code rate shifts by
      `chip_rate · f_d / f_L1` ≈ 3.2 chips/s at 5 kHz Doppler. Harmless over
      20 ms (0.065 chips), fatal over 1 s (3 chips of smearing — the peak
      vanishes). Resample the replica, or advance the delay index, per Doppler
      bin per block. This is a prerequisite for dwells >100 ms.
- [ ] **Recover the half-sample loss.** At 2.048 MSps there are ~2 samples/chip,
      so worst-case misalignment is 0.25 chip → up to 2.5 dB. Fix with 2×
      zero-padding of the correlation FFT (interpolated correlation) or ≥4
      samples/chip. Cheap 1–2 dB.
- [ ] **Replace the noise-variance estimator.** `estimate_noise_variance`
      correlates against a random code generated at `REPLICA-RATE-HZ = 2.048 MHz`
      (`src/main.py:45`) rather than the true 1.023 MHz chip rate, so the
      reference correlation's statistics don't match the PRN correlation it is
      meant to calibrate; worse, `sample_per_chip` collapses to 1
      (`src/acq/acq.py:197`), so all 2048 delays are counted as independent.
      Estimate in situ instead: trimmed mean or **median** of the actual search
      space with ±2 chips around the peak excluded — robust to both interference
      and a present signal.
- [ ] **Revisit the Bonferroni correction.** `pfa_bin = 1-(1-PFA)^(1/size)`
      (`src/acq/acq.py:328`) treats every cell as independent, but delays are
      oversampled 2× and Doppler bins overlap. The effective count is closer to
      `n_chips × n_doppler`, so the present threshold is needlessly conservative
      — it costs real sensitivity.
- [ ] **Interpolate the peak.** Parabolic fit in delay and Doppler for sub-bin
      accuracy; currently code delay is quantised to 0.5 chip. Needed for a clean
      handoff to tracking.
- [ ] **Tune the front-end gain instead of hardcoding it.** Gain is fixed at
      40 dB (`src/main.py:50`). Add an ADC diagnostic — mean |I|,|Q|, clipping
      percentage, histogram occupancy — and set gain so noise RMS lands near 25%
      of full scale without clipping. On an 8-bit ADC, over- or under-driving
      costs several dB.
- [ ] **Verify the bias-T actually powers the LNA.** Log band power before and
      after enabling it; a working active antenna raises the noise floor by
      several dB. Without this check, a dead antenna is indistinguishable from a
      DSP bug.
- [ ] **Kill narrowband interference.** Notch the FFT bins exceeding N× the
      median of the spectrum. Indoors, PC/USB3/SMPS birdies dominate, and the
      single `samples - samples.mean()` (`src/main.py:90`) only removes the DC
      bin. (Note: a band-limiting FIR is *not* useful at 2.048 MSps — Nyquist is
      already 1.024 MHz, so there is no out-of-band energy left to remove. That
      only becomes relevant if you raise the sample rate.)
- [ ] **Consider 2.4 MSps.** The GPS main lobe is 2.046 MHz wide, and the
      RTL-SDR's analog + decimation response rolls off before Nyquist at
      2.048 MSps, clipping the lobe edges. 2.4 MSps recovers ~0.5–1 dB and is a
      well-tested rate; the cost is a non-integer 2.35 samples/chip (which
      `resample_code` already handles).
- [ ] **Antenna and siting — larger than everything above combined.** An active
      patch antenna with a ground plane at a window or outdoors is worth 10–20 dB
      over an indoor whip. Document it as an operating requirement and log a PSD
      snapshot per run.

## P2 — performance (what makes long dwells feasible in real time)

- [ ] **Invert the FFT loops.** `build_search_space` FFTs the samples once per
      Doppler bin, inside a loop over 32 PRNs × N blocks — the same sample FFTs
      recomputed 32 times. Restructure: per block, per Doppler bin, wipe off the
      carrier and FFT **once**, then multiply by the 32 precomputed conjugate
      code spectra. ~30× speedup, which is what pays for P1's longer dwells.
- [ ] **Apply Doppler as a spectral shift.** When the Doppler step is a multiple
      of `fs/N`, carrier wipe-off is a circular shift of the spectrum — FFT the
      block once and shift, eliminating the per-bin FFT entirely.
- [ ] **Micro-optimise the inner loop.** `scipy.fft` with `workers=-1`,
      `complex64`/`float32` end to end, and `real²+imag²` instead of
      `np.abs(x)**2` (which allocates twice). Consider pyfftw or cupy for 1 s
      dwells.
- [ ] **Parallelise across PRNs** with a process pool.
- [ ] **Fix the ZMQ transport.** PUB/SUB silently drops blocks when the
      subscriber lags — and with 32 PRNs per scan it does. Set an explicit HWM
      and `zmq.CONFLATE` so you knowingly process the freshest block, and log the
      drop count instead of losing data invisibly.
- [ ] **Timestamp published blocks.** Attach a monotonic sample counter to each
      block in `capture_signal.py`; consecutive dwells currently cannot be
      related, which M-of-N confirmation (P0) requires.

## P3 — correctness, testability, hygiene

- [ ] **Build a synthetic signal generator.** Highest-leverage engineering item
      in this list: synthesise samples with known PRN, Doppler, code phase and
      C/N0 plus AWGN, then assert acquisition recovers them. It gives you a
      Pd-vs-C/N0 sensitivity curve, lets you tune thresholds without hardware,
      and instantly separates a DSP bug from an RF-chain problem — the ambiguity
      that makes the current log so hard to interpret.
- [ ] **Unit-test the Gold codes.** PRN1's first 10 chips are `1100100000`;
      autocorrelation peak 1023 with off-peak values in {−65, −1, 63};
      cross-correlation ≤65; near-zero code balance. If the codes were wrong,
      nothing downstream could work *and the symptom would look exactly like the
      present log* — so verify this early and cheaply.
- [ ] **Delete or fix `src/acq/acq_signals.py`.** It is broken dead code:
      `get_local_code(prn, 1023, 1.023e6, 1.023e6)` passes the PRN integer where
      the code array belongs, and the result is discarded.
- [ ] **De-duplicate `resample_code`,** defined in both `src/acq/acq.py:47` and
      `src/codes/resample.py`. Keep one.
- [ ] **Stop mutating global RNG state.** `estimate_noise_variance` calls
      `np.random.seed(0)`; use `np.random.default_rng(0)`.
- [ ] **Externalise configuration.** `params` is a module-level dict of magic
      numbers whose comments contradict their values (PFA). Move to a dataclass
      or TOML with CLI overrides, and log the resolved config with every run so
      results are reproducible.
- [ ] **Persist results.** `sources/output/` holds only N2YO JSON and a terminal
      log. Write per-dwell JSON/CSV (PRN, Doppler, delay, C/N0, peak/threshold,
      peak/second-peak, timestamp) so runs can be compared and regressions seen.
- [ ] **Use the ground truth you already collect.** `satellites_*.json` holds the
      visible-satellite list but is never read. Two distinct uses:
      - [ ] *Validation*: a detection of a non-visible PRN is a false alarm.
      - [ ] *Aiding*: predict each visible satellite's Doppler (gnss-lib-py is
            already a dependency, or skyfield + almanac at the logged
            52.5559°N / 13.5055°E) and search ±500 Hz around it. A ~20× smaller
            search space permits a far lower per-cell PFA at the same detection
            rate — sensitivity and trust at once.
      - [ ] Note: N2YO reports NORAD IDs and NAVSTAR names, so a NORAD→PRN
            mapping is required.
- [ ] **Clean up unused imports / dead parameters:** `math`, `scipy.special as
      sp`, `gamma` in `acq.py`; `threading`, `time` in `main.py`; `FIF_HZ` is
      hardwired to 0.
- [ ] **Write a README** with the operating procedure (antenna, gain, bias-T,
      calibration, how to read the output).

---

## Suggested order

1. P0 Gold-code test + synthetic generator (P3, first two items) — until the DSP
   is verified against known input, every other measurement is uninterpretable.
2. P0 clock-offset calibration — the most likely single cause of zero real
   acquisitions.
3. P0 PFA + in-situ noise estimate + peak/second-peak + M-of-N — makes
   detections mean something.
4. P2 FFT restructuring — buys the compute budget for step 5.
5. P1 longer dwell + matched Doppler step + code-Doppler compensation — the
   10–17 dB.
6. P1 front-end (gain, bias-T check, interference) and antenna siting.
7. P3 persistence, config, almanac aiding.

## Rough expected gains

| Change | Gain |
|---|---|
| Antenna + siting (active patch, sky view) | 10–20 dB |
| Dwell 20 ms → 0.1–1 s | 10–17 dB |
| Correct clock-offset calibration | pass/fail, not dB |
| ADC gain properly set | up to several dB |
| Doppler step matched to coherent time | up to 3.9 dB |
| Half-sample / zero-padding | 1–2.5 dB |
| Differentially-coherent vs non-coherent | 1.5–2 dB |
| Full main lobe at 2.4 MSps | 0.5–1 dB |
| Interference notching (indoors) | situational, often large |
