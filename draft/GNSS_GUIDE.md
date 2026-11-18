# GNSS L1 Guide — Nooelec NESDR SMArt v5 + Active Antenna + GNSS-SDR (Linux/pixi)

End-to-end log of what was actually done in this project: from "is the antenna alive?"
to tracking 4 real GPS satellites, plus how to run it live. All commands assume the
project root `/home/fernando/Proyectos/Signals` and `pixi 0.72.2`.

---

## 1. Hardware inventory (verified)

| Item | Detail |
|---|---|
| SDR | **Nooelec NESDR SMArt v5**, SN `13896070` (`lsusb` → `0bda:2838 Realtek RTL2838 DVB-T`; `rtl_biast` prints `Nooelec, NESDR SMArt v5`) |
| Tuner | Rafael Micro R820T (reported by driver on every run; `[R82XX] PLL not locked!` at 1575 MHz is normal/cosmetic) |
| Antenna | Active GPS L1 puck (needs 4.5 V bias-T) + passive reference runs |
| Host | Linux, Ubuntu `resolute`, system `rtl-sdr 2.0.2-2build1` + `librtlsdr-dev` installed via apt |

Key insight: the dongle, the bias-T switch, and the antenna LNA+SAW filter were each
proven separately before claiming "L1 works".

---

## 2. Environment: pixi (not plain pip)

`pip install -r requirements.txt` installs `numpy + matplotlib + pyrtlsdr`. On this
machine plain pip failed on the version matrix, so the project uses **pixi**.
`pixi.toml` (current, working):

```toml
[workspace]
name = "signals"
channels = ["conda-forge"]
platforms = ["linux-64"]

[dependencies]
python = ">=3.11,<3.14"
numpy = "*"
matplotlib = "*"
setuptools = "<81"

[pypi-dependencies]
pyrtlsdr = "==0.3.0"
```

Why these pins (all hit real errors — don't "upgrade" blindly):

1. `pyrtlsdr == 0.3.0` (not latest `0.5.x`): latest pyrtlsdr calls
   `librtlsdr.rtlsdr_set_dithering`, which Ubuntu's `librtlsdr.so.0` (2.0.1/2.0.2)
   does **not** export → `undefined symbol: rtlsdr_set_dithering`. 0.3.0 matches the
   system library.
2. `setuptools < 81` + `python < 3.14`: pyrtlsdr 0.3.0 does `import pkg_resources`.
   Newer setuptools (≥81) removed `pkg_resources` → `ModuleNotFoundError`. The pin
   keeps the deprecated shim alive (you'll see its warning — harmless).
3. `python < 3.14`: conda-forge's `setuptools<81` build resolves cleanly on 3.13;
   on 3.15 the solver still installs but `pkg_resources` is missing.

Setup / verify:

```bash
cd /home/fernando/Proyectos/Signals
pixi install
pixi run python -c "import rtlsdr; print('pyrtlsdr OK')"
# also needs the system driver (once):
sudo apt install -y rtl-sdr librtlsdr-dev
```

Convenience tasks in `pixi.toml`:

```bash
pixi run --task noise-ref   # 5 s, gain 40, no bias-T  → noise_ref.bin
pixi run --task record      # 10 s, gain 40, no bias-T → l1_test.bin
pixi run --task active      # 10 s, gain 40, +bias-T    → l1_active.bin
```

---

## 3. The test app: `l1_recorder.py`

Minimal smoke-test recorder (tunes **1575.42 MHz**, records IQ, prints power, saves
a PSD plot). No decoding — answers only "is there RF?".

```bash
pixi run python l1_recorder.py --duration 5 --gain 40 --out noise_ref.bin
pixi run python l1_recorder.py --duration 10 --gain 40 --out l1_test.bin
# ACTIVE antenna only (feeds 4.5 V into the coax!):
pixi run python l1_recorder.py --duration 10 --gain 40 --bias-t --out l1_active.bin
```

Outputs per run: `<out>` (raw **complex64**, 8 bytes/sample → 10 s @ 2.048 MSps ≈
164 MB) + `<out>.png` (PSD, span ±1.024 MHz) + console `RMS=… (… dBFS) | peak=…`.

Two crash fixes baked in (both caused a **segfault** on the original single-read
version with `--bias-t` + 10 s):

- **Chunked USB reads**: `read_samples()` in 256 KiB blocks instead of one 20 M-sample
  call (librtlsdr overflows/segfaults on giant single reads).
- **PSD on first 1 M samples only**: full 20 M-point `matplotlib.psd` OOMs/crashes.

Bias-T handling: `set_bias_tee(True)` → 1 s settle → capture → `set_bias_tee(False)`
in `finally`. A stale ON state after the segfault was once cleared manually with
`rtl_biast -d 0 -b 0` (bias is OFF now — safe default).

---

## 4. Gain (what `--gain 40` means)

Gain = dongle's pre-ADC amplification, in dB. Too low → signal buried (`RMS ~ 0`);
too high (max 49.6 on the R820T) → noise amplified into distortion. `40` is the
working point for weak L1 here; `auto` (AGC) is allowed but **never use it when
comparing** runs — compare only at identical fixed gain, or the delta is meaningless.

---

## 5. Bias-T on the Nooelec SMArt v5 (software-switchable, default OFF)

"Dongle" = the Nooelec USB stick itself. Its bias-T (4.5 V up the coax to power the
active puck) is OFF by default and **software-switchable** — no jumper needed.

Compatibility was proven 3 ways on this machine (not from docs alone):

```bash
# 1. Driver exposes the API:
nm -D /usr/lib/x86_64-linux-gnu/librtlsdr.so.0 | grep -i bias
# → rtlsdr_set_bias_tee / rtlsdr_set_bias_tee_gpio

# 2. Python wraps it:
pixi run python -c "from rtlsdr import librtlsdr; print('rtlsdr_set_bias_tee' in dir(librtlsdr))"
# → True  (also: hasattr(RtlSdr, 'set_bias_tee') is True)

# 3. The dongle itself acknowledges ON then OFF:
rtl_biast -d 0 -b 1; echo "exit=$?"   # → Nooelec, NESDR SMArt v5, SN: 13896070, exit 0
rtl_biast -d 0 -b 0; echo "exit=$?"   # → exit 0, left OFF (safe)
```

> ⚠️ `--bias-t` ONLY with an **active** antenna connected. Never into a passive
> whip, a short, or nothing — it puts 4.5 V on the center pin.

---

## 6. How to read a result (RMS + spectrum)

GPS L1 is **spread-spectrum ~20 dB below noise** — there is never a big spike to
"see". Success criteria:

- **Numbers**: `with_ant dBFS − no_ant dBFS ≥ +3 dB` at identical gain/duration.
  +6 dB ≈ RMS × 2. Our indoor pair was `-43.1` vs `-43.7` (gap −0.6 dB) = no signal,
  correctly diagnosed as "indoors, no sky".
- **Shapes** (`*.png`, first 1 M samples): no antenna = ragged floor (−48…−38 dB/Hz,
  junk everywhere); powered active antenna = **flat clean floor (~−47 dB/Hz)** —
  the puck's SAW filter removes out-of-band junk so total noise *drops*. Lower noise
  with bias-T = LNA powered = working.
- Ignore the tall spike at exactly **0 offset** in every plot: RTL-SDR DC offset,
  always there.
- A small hump near **+0.3 MHz** in `with_ant.bin.png` is real RF through the
  filter, but not GPS itself (GPS would be a flat ~2 MHz lift, invisible without
  despreading).

Reference numbers from this project:

| File | Condition | RMS (dBFS) |
|---|---|---|
| `noise_ref.bin` | indoor, no antenna | −42.4 |
| `no_ant.bin` (Oct 31) | indoor | −43.1 |
| `with_ant.bin` (Oct 31) | indoor + bias-T | −43.7 (gap −0.6 dB → no L1 indoors, as expected) |
| `l1_long.bin` | 60 s, outdoors + bias-T | tracked 4 sats (see §8) |

---

## 7. Visualizing `.bin` files on Linux

- **Already have a picture**: `xdg-open <file>.bin.png` (or `eog`).
- **Numbers without GUI**:
  ```bash
  ls -lh *.bin
  pixi run python -c "import numpy as np; s=np.fromfile('l1_long.bin',dtype=np.complex64); print(len(s), float((abs(s**2).mean())**0.5))"
  # l1_long.bin: 122880000 samples (59.9 s), ~983 MB — correct for 60 s complex64 @ 2.048 MSps
  ```
- **Interactive IQ viewer**: `sudo apt install -y inspectrum`, then
  `inspectrum -r 2048000 l1_long.bin`. If it shows flat/garbage: close, reopen via
  `File → Open`, and set **Sample Format = Complex Float 32**, **Rate = 2048000**;
  then right-drag to zoom amplitude. (Default 8-bit import misreads our float32 file.)
- Never `cat`/`hexdump` a 1 GB float file to the terminal.

---

## 8. GNSS-SDR v0.0.20 on files (4 satellites tracked ✅)

`gnss-sdr` (apt `0.0.20-2`) despreads the recording: from hiss to
"satellite PRN X tracked". It is **version-picky** — every error below was hit and
fixed; keep this order if you touch the config:

1. `* The section label has not been found … add the [GNSS-SDR] label` →
   first line must be `[GNSS-SDR]` (not `[DEFAULT]`).
2. `* forgotten … GNSS-SDR.internal_fs_sps … must define SignalSource/Observables/PVT` →
   v0.0.20 uses **flat keys**, not `[SignalSource]` sections:
   `SignalSource.implementation=…`, `Acquisition_1C.…`, `Channels_1C.count=8`, etc.
3. `pm_remez: band edges must be in [0,1]` → InputFilter bands are **normalized**:
   `band1 0.0–0.45`, `band2 0.55–1.0` (not MHz).
4. `DataTypeAdapter … I_Q_Switched_Front_End_Adapter is not available` →
   use `DataTypeAdapter.implementation=Pass_Through` on this version.

Working flow (`gnss-L1-file.conf`, flat style, `internal_fs_sps=2048000`,
`File_Signal_Source` → `gr_complex` → conditioner → `Freq_Xlating_Fir_Filter` →
`Direct_Resampler` → 8× `GPS_L1_CA` acquisition/tracking/telemetry →
`Hybrid_Observables` → `GPS_L1_CA_PVT`):

```bash
# 60 s, outdoors, active antenna + bias-T (~1 GB):
pixi run python l1_recorder.py --duration 60 --gain 40 --bias-t --out l1_long.bin
gnss-sdr --config_file=gnss-L1-file.conf
```

Result (Oct 31): `Processing file ./l1_long.bin, 122880000 samples (983040000 bytes),
59.9 s` → **`Tracking … PRN 16 (IIR), PRN 24 (IIF), PRN 30 (IIF), PRN 10 (IIF)`**,
receiver time to `1 min 0 s`. Full chain proven: dongle ✅ bias-T ✅ antenna ✅
L1 ✅ satellites ✅. No PVT fix in 60 s is normal (needs minutes of ephemeris);
record 5–10 min for a fix and look for `./pv*.nmea`.

---

## 9. Going live (`gnss-L1-live.conf` — created, ready to try)

Live = one continuous stream from the Nooelec (not 10 s file chunks — those
re-acquire from zero every restart and never reach PVT).

File: `gnss-L1-live.conf` (flat v0.0.20 style, `Osmosdr_Signal_Source`,
`rtl=0`, `1575420000 Hz`, `2048000 Hz`, gain 40 — same DSP blocks as the proven
file config). v0.0.20's Osmosdr source has **no bias-tee flag**, so power is
handled outside GNSS-SDR:

```bash
cd /home/fernando/Proyectos/Signals
rtl_biast -d 0 -b 1                     # power ON — active antenna MUST be connected!
gnss-sdr --config_file=gnss-L1-live.conf   # live: Acquired → Tracking → (minutes) PVT
# Ctrl-C to stop, then always:
rtl_biast -d 0 -b 0                   # power OFF (safety)
```

Outputs: console `Tracking ... PRN` in real time (instead of a 2 s file replay);
a fix (after minutes of lock) lands in `./pv_live*.nmea`. Close all other SDR
readers first (only one program can hold the dongle).

If startup errors `Osmosdr ... not available`, this Ubuntu build lacks
`gr-osmosdr` → fall back to the proven file flow (§8) or a FIFO experiment.
First-try checklist: short USB cable, no hub, laptop on power, fixed gain 40,
outdoors with sky view.

---

## 10. File map

| File | Purpose |
|---|---|
| `l1_recorder.py` | L1 smoke-test recorder (chunked reads, `--bias-t`, PSD plot) |
| `pixi.toml` (+ `pixi.lock`) | Reproducible env (pinned `pyrtlsdr==0.3.0`, `setuptools<81`) |
| `requirements.txt` | pip fallback mirror (pixi is canonical here) |
| `gnss-L1-file.conf` | Working v0.0.20 **file** config (flat style) |
| `*.bin` / `*.bin.png` | Captures + spectra (`noise_ref`, `no_ant`, `with_ant`, `l1_long` = 60 s) |
| `README.md` | Short quick-start |
| `GNSS_GUIDE.md` (this file) | Full detail |

## 11. One-line verdict

Nooelec SMArt v5 + active L1 antenna + bias-T on Linux/pixi captures clean L1 and
tracks GPS PRNs 10/16/24/30 via GNSS-SDR — antenna declared **working**.
