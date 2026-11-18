# GPS/GNSS receiver references — books and free pages

> Companion to `GNSS_ACQUISITION_STEPS.md`. That document covers **acquisition**
> (finding the PRN, Doppler and code phase, and estimating C/N₀ from a short
> snapshot). The material collected here is what you need for the stage *after*
> acquisition — the **tracker** (DLL / PLL / FLL), C/N₀ smoothing, navigation-message
> decoding and position — plus the theory behind both.
>
> Ordered by usefulness for someone implementing this themselves.

---

## 1. Books

| Book | What it gives you on the tracker | Level |
|---|---|---|
| **Borre, Akos, Bertelsen, Rinder, Jensen — _A Software-Defined GPS and Galileo Receiver: A Single-Frequency Approach_** (Birkhäuser, 2007) | The canonical "build one yourself" book: signal structure → acquisition → **tracking (FLL/PLL/DLL with real discriminators and loop filters)** → navigation message → PVT. Ships with MATLAB code (the widely circulated `SoftGNSS`), whose `tracking.m` is the single best thing to read: ~200 lines covering carrier wipe-off, E/P/L correlators, discriminators and loop filters. | implementation-first |
| **Tsui — _Fundamentals of Global Positioning System Receivers: A Software Approach_** (2nd ed., Wiley, 2005) | The most code-level of the classics: C snippets for acquisition, tracking loops, C/N₀, bit synchronisation, subframe decoding and parity. If you want to *write* a tracker rather than understand one, this is the closest thing to a recipe. | implementation-first |
| **Kaplan & Hegarty (eds.) — _Understanding GPS/GNSS: Principles and Applications_** (3rd ed., Artech, 2017) | The chapter on signal acquisition, tracking and data demodulation (Ward / Betz / Hegarty) is *the* reference for **loop design**: discriminator choices and gains, loop-filter order, noise bandwidth `Bn`, jitter vs. dynamic-stress trade-offs, FLL-assisted-PLL. | design |
| **Groves — _Principles of GNSS, Inertial, and Multisensor Integrated Navigation Systems_** (Artech) | Best treatment of **C/N₀ estimation** (narrowband–wideband power ratio), tracking-loop error budgets, and how measurement noise propagates into position. | design + analysis |
| **Misra & Enge — _Global Positioning System: Signals, Measurements, and Performance_** (2nd ed., Ganga-Jamuna) | Cleanest derivations of the correlation function, DLL/PLL behaviour and error sources. Pairs well with Kaplan & Hegarty. | theory |
| **Ziedan — _GNSS Receivers for Weak Signals_** (Artech, 2006) | Exactly the regime this project lives in: signals 15–20 dB *under* the noise. High-sensitivity acquisition, long coherent/non-coherent integration, squaring loss, assisted tracking. | advanced |
| **Teunissen & Montenbruck (eds.) — _Springer Handbook of Global Navigation Satellite Systems_** (2017) | Reference chapters on receiver architecture and signal processing. Use as an encyclopaedia, not a tutorial. | reference |
| **Gleason & Gebre-Egziabher — _GNSS Applications and Methods_** (Artech, 2009) | Includes software-receiver chapters with MATLAB; useful when you want the whole chain in one place. | applied |

**If you buy only one:** Borre et al. for implementation. **If you buy two:** add
Kaplan & Hegarty for the loop-design reasoning that Borre does not explain.

---

## 2. Free pages that are detailed enough to implement from

1. **Navipedia — "Tracking Loops"** (`gssc.esa.int/navipedia/index.php/Tracking_Loops`),
   plus the per-loop pages **Delay Lock Loop (DLL)**, **Phase Lock Loop (PLL)**,
   **Frequency Lock Loop (FLL)**. Each gives the block diagram, the discriminator
   formula, the loop-filter structure and the noise performance. That is the whole
   tracker skeleton, free, in about an hour of reading. **Start here.**
2. **GNSS-SDR tracking block documentation** (`gnss-sdr.org/docs/sp-blocks/tracking`).
   Unusually good: the algorithm is spelled out step by step — VE/E/P/L/VL
   correlators, the **extended arctangent (four-quadrant) PLL discriminator**, the
   **normalized Very-Early-Minus-Late-Power DLL discriminator**, and the loop filters
   together with their configuration keys. Those keys are the same ones already used
   in `../gnss-L1-live.conf`: `pll_bw_hz=30`, `dll_bw_hz=2`, `cn0_min=30`,
   `cn0_samples=20`.
3. **The actual source** —
   `gnss-sdr/src/algorithms/tracking/gnuradio_blocks/dll_pll_veml_tracking.cc` on
   GitHub. Roughly the C++ counterpart of `tracking.m`, and the code path that is
   currently producing the C/N₀ values in `observables.dat`. Read it next to the docs
   page above: that pairing is the fastest way to see how the equations become code.
4. **ESA TM-23, _GNSS Data Processing_ — Vol. I (fundamentals) and Vol. II (exercises
   with software)** — free PDFs under `gssc.esa.int/navipedia/GNSS_Book/`. Vol. I
   covers observables, the navigation message and the navigation solution; Vol. II is
   a lab course built around `gLAB`. Not a tracker tutorial, but the free bridge from
   "I track a PRN" to "I have a position".
5. **"A Graphical Approach to GPS Software-Defined Receiver Implementation"**
   (Kassas, Ohio State) — a short paper that draws acquisition and tracking as block
   diagrams. Useful as a map before diving into code.

---

## 3. Reading order (mapped to code you would write)

| Step | Read | Effort | What it unlocks |
|---|---|---|---|
| 1. Architecture | Navipedia "Tracking Loops" + the DLL/PLL/FLL pages | ½ day | The concept: two coupled loops, one chasing code delay (DLL), one chasing carrier phase/frequency (PLL/FLL), both driven by correlators spaced around the prompt |
| 2. One working implementation, end to end | `SoftGNSS/tracking.m` **or** `dll_pll_veml_tracking.cc`, alongside `gnss-sdr.org/docs/sp-blocks/tracking` | 1–2 days | Follow a single 1 ms epoch through it: NCO update → wipe-off → E/P/L integration → discriminators → loop filters → next epoch |
| 3. Dimensioning | Ward/Betz chapter (or Groves) | 1 day | `Bn` vs. jitter vs. dynamics, damping ≈ 0.707, and why the numbers are what they are: `B_PLL` 15–25 Hz for a static receiver on a cheap TCXO (`30 Hz` is deliberately wide, for the RTL-SDR's drifting oscillator), `B_DLL` 1–2 Hz |
| 4. C/N₀ | Groves, or the `cn0_samples` / `cn0_smoother_alpha` path in GNSS-SDR | ½ day | The **narrowband–wideband power ratio** method: what turns the ±2 dB, 20 ms snapshot estimate of `GNSS_ACQUISITION_STEPS.md` §10 into the smooth value a tracker reports |
| 5. Bits and frames | Tsui, or Borre | 1 day | Bit synchronisation (histogram of 20 ms prompt accumulations), preamble `10001011`, Hamming(32,26) parity over subframes, ephemeris/almanac fields |
| 6. Position | ESA TM-23 Vol. I / II | optional | Pseudorange → least squares / Kalman → PVT (or just let GNSS-SDR's `GPS_L1_CA_PVT` do it) |

---

## 4. Practical notes for this project

- **You may not need to write a tracker at all.** GNSS-SDR already runs one
  (`GPS_L1_CA_DLL_PLL_Tracking`, 8 channels) and its C/N₀ is what lands in
  `observables.dat`. If the goal is "see the satellites and how strong they are",
  Path A in `GNSS_ACQUISITION_STEPS.md` is the whole answer. A tracker of your own is
  needed only if that information must live inside `l1_stream.py` — and it is a much
  larger job than the acquisition step.
- **Order matters more than the book.** Acquisition hands the tracker a code phase
  within ±½ chip and a Doppler within ±500 Hz; the tracker's job is to *close the
  loop* on those and keep them. Writing a PLL before acquisition is reliable is the
  classic dead end — which is why `GNSS_ACQUISITION_STEPS.md` stops at acquisition.
- **Chapter-level detail is deliberately omitted here.** Edition numbering drifts
  between printings; use the tables above to find the topic, then the book's own
  contents page to find the chapter. The exception is `tracking.m` and
  `dll_pll_veml_tracking.cc`, which are named files, not chapters.
- **Weak-signal work** (this project's whole problem) is Ziedan's book plus the
  integration-length and squaring-loss discussion — not the general receiver texts,
  which assume the signal is comfortably above the noise.
