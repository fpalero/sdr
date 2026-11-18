# L1 antenna smoke test (Nooelec NESDR SMArt v5, 1575.42 MHz)

Minimal app: records L1 IQ, prints RF power, saves a spectrum plot. Answers
"is the antenna alive?" — no decoding.

> 📖 **Full detail (hardware, bias-T proof, spectra, GNSS-SDR, live plan): [`GNSS_GUIDE.md`](GNSS_GUIDE.md).**
> Result so far: **antenna working** — 60 s outdoor file tracked GPS PRN 10/16/24/30.

## 1. Install (once)

```bash
pixi install
sudo apt install -y rtl-sdr librtlsdr-dev gnss-sdr inspectrum
```

## 2. Antenna test (same gain for both!)

```bash
# noise reference (no antenna):
pixi run python l1_recorder.py --duration 5 --gain 40 --out no_ant.bin
# active L1 antenna + sky view (powers the LNA, auto-OFF after):
pixi run python l1_recorder.py --duration 5 --gain 40 --bias-t --out with_ant.bin
xdg-open with_ant.bin.png
```

GPS is below noise — expect no spike. Working = cleaner/flatter spectrum with
bias-T (SAW filter active) and/or a few dB rise outdoors. Identical indoors = normal.

## 3. Satellites (needs sky + 60 s)

```bash
pixi run python l1_recorder.py --duration 60 --gain 40 --bias-t --out l1_long.bin
gnss-sdr --config_file=gnss-L1-file.conf   # → "Tracking ... PRN …"
```

Live (same DSP, direct from dongle — detail in `GNSS_GUIDE.md` §9):

```bash
rtl_biast -d 0 -b 1                            # active antenna must be on!
gnss-sdr --config_file=gnss-L1-live.conf
rtl_biast -d 0 -b 0                            # always power OFF after
```

## 4. Safety

- `--bias-t` = 4.5 V on the coax. ONLY with an **active** antenna.
- 10 s @ 2.048 MSps ≈ 164 MB (complex64). 60 s ≈ 1 GB — normal.
- `inspectrum -r 2048000 <file>`: import as **Complex Float 32** or it shows garbage.
