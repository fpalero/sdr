# User guide

Two programs work together:

- **`sdr_capture`** runs where the RTL-SDR dongle is plugged in (e.g. the
  Raspberry Pi). It reads the signal and publishes it, or records it to a file.
- **`sdr`** (the receiver, SIGNUS) takes the signal, searches for GPS and
  Galileo satellites and serves the results. It is configured with `signus.cfg`.

Each has its own pixi environment; nothing is installed into the system Python.

## 1. Install pixi

```bash
curl -fsSL https://pixi.sh/install.sh | sh
```

Open a new shell, or run `export PATH="$HOME/.pixi/bin:$PATH"`, then check
`pixi --version`. Supported platforms: `linux-64` and `linux-aarch64`
(Raspberry Pi 4). Then, in each project directory (`sdr_capture/`, `sdr/`):

```bash
pixi install
```

## 2. Run the capture (`sdr_capture`)

From `sdr_capture/`:

```bash
pixi run capture emit                          # publish the signal to the receiver
pixi run capture record -o signal.bin -t 60    # write 60 s of signal to a file
```

| Mode | What it does |
|---|---|
| `emit` | Publishes blocks of signal on `tcp://*:5555` until you press Ctrl+C. The receiver subscribes to that port. |
| `record` | Writes the signal to a file and stops after `-t` seconds. |

The signal is complex64 samples (I/Q), written back to back.

### Arguments

Global options go **before** the mode: `pixi run capture --gain auto emit`.

| Argument | Default | Meaning |
|---|---|---|
| `--freq` | `1575.42e6` | Centre frequency in Hz (GPS L1). |
| `--rate` | `2.048e6` | Sample rate in Hz. |
| `--block-s` | `0.25` | Seconds of signal in each block. |
| `--gain` | `49.6` | Tuner gain in dB, or `auto`. |
| `--bias-t` | off | Power the antenna's LNA through the bias tee. |
| `-v`, `--verbose` | off | Verbose logging (also hides the progress bar in `record`). |

Options of `record` only (after the mode):

| Argument | Default | Meaning |
|---|---|---|
| `-t`, `--timeout` | `60` | Seconds of signal to record (at least 1). |
| `-o`, `--output` | `iq_signal.bin` | File to write. Missing folders are created. |

The defaults match the receiver: 2.048 MSps makes a 1 ms GPS code period span
exactly 2048 samples. If you change `--rate` or `--block-s`, change the
receiver's configuration to match (see `RAW_FS_HZ` below).

The capture has no configuration file; everything above is a command-line argument.

### When the dongle is not there

- **Not plugged in at start:** the capture prints
  `ERROR: capture failed: RTL-SDR not found (...)` plus a checklist (antenna
  plugged? `lsusb` shows `0bda:2838`? `dvb_usb_rtl28xxu` blacklisted? try
  `--gain auto`) and **exits with status 1**. In `record` mode it leaves an
  empty output file behind.
- **Unplugged while capturing:** the block being read is dropped, the capture
  prints `RTL-SDR unavailable (...). Retrying every 2 s.` and **reconnects by
  itself** when the dongle comes back. It does not exit.

The difference is deliberate. A dongle that was never there is a setup error
worth reporting. One that disappears mid-run is expected, and the receiver
copes with it (next section), so the capture waits for it instead of needing a
supervisor to restart it.

### What the receiver does while the signal is down

The receiver watches the stream on port 5555. If no block arrives for 2 s it
switches to a recorded signal ("demo" mode) and keeps working at the same
cadence. After the live signal has arrived without a break for 2 s it switches
back. So an unplugged dongle makes the receiver replay the recording, not stop.

## 3. Run the receiver (`sdr`)

From `sdr/`:

```bash
pixi run main -c sources/config/signus.cfg
```

| Argument | Default | Meaning |
|---|---|---|
| `-c`, `--config` | required | Path to the configuration file. |
| `-v`, `--verbose` | off | Verbose logging. |
| `-t`, `--timeout` | `0` | Seconds the receiver may run before stopping by itself (`0`: no limit). |
| `--api-port` | `8765` | Port of the control API the dashboard uses to change acquisition and visibility parameters while it runs. |
| `--api-host` | `127.0.0.1` | Interface the control API listens on. Keep the loopback unless you need remote access: the API changes what the receiver does and has no authentication. |

Typical use: start `emit` on the machine with the dongle, then the receiver on
the machine that processes the signal. The receiver subscribes to
`tcp://localhost:5555`, so they must share a host or the port must be forwarded.

## 4. Configuration file (`signus.cfg`)

One `NAME  value` pair per line; lines starting with `#` are comments. The
file shipped with the project is `sdr/sources/config/signus.cfg`, which
documents each parameter in place. Flags are `0` (off) or `1` (on).

### Raw samples

| Parameter | Default | Meaning |
|---|---|---|
| `RAW_FILE` | `Gps+Gal+BeiIQ10M8bit0IF09Mar20.bin` | Raw sample file (binary) in `INP/RAW/`. |
| `RAW_DATE` | `2020-03-09` | Date of the data collection (`YYYY-MM-DD`); tags the output files. |
| `RAW_FS_HZ` | `2.048e6` | Sampling frequency in Hz. Must equal the capture's `--rate`. |
| `RAW_FIF_HZ` | `0` | Intermediate frequency in Hz. |
| `RAW_IS_16_BITS` | `0` | Sample size: `0` 8-bit, `1` 16-bit signed integers. |
| `RAW_IS_COMPLEX` | `1` | Sample type: `0` real, `1` complex interleaved I/Q. |

### Signal preview

| Parameter | Default | Meaning |
|---|---|---|
| `PREVIEW_DURATION_S` | `0.01` | Seconds of samples in the preview figures. |
| `PREVIEW_PSD_NFFT` | `512` | Samples per segment of the power spectral density (Welch method). |
| `PREVIEW_WRITE_PLOTS` | `0` | Write the figures to `OUT/PREVIEW/figures/`. |

### Satellite visibility

| Parameter | Default | Meaning |
|---|---|---|
| `SKY_MIN_ELEVATION_DEG` | `0` | Minimum elevation (deg) for a satellite to be searched. `0` is the whole sky above the horizon; raising it drops low satellites and shortens every scan. |
| `SKY_REFRESH_PERIOD_S` | `1.0` | How often the visible set is recomputed (s). Fixed for the run; the dashboard cannot change it. |

### Acquisition

The GPS (`ACQ_GPS_*`) and Galileo (`ACQ_GAL_*`) parameters have the same meaning.

| Parameter | GPS default | Galileo default | Meaning |
|---|---|---|---|
| `ACQ_<SYS>_ENABLED` | `1` | `1` | Acquire this system (GPS L1 C/A, Galileo E1). |
| `ACQ_GAL_CODE_FILE` | — | `gal_code_e1c.mat` | Galileo E1C primary codes file in `INP/CODES/`. |
| `ACQ_<SYS>_COH_TIME_S` | `0.001` | `0.004` | Coherent integration time (s): a multiple of the code period (GPS 1 ms, Galileo 4 ms). |
| `ACQ_<SYS>_N_NONCOH` | `10` | `10` | Number of non-coherent integrations. |
| `ACQ_<SYS>_DOPPLER_MAX_HZ` | `9000` | `9000` | Search Doppler bins from −max to +max (Hz). |
| `ACQ_<SYS>_DOPPLER_STEP_HZ` | `1000` | `125` | Doppler bin size of the coarse search (Hz). For GPS, a multiple of `1 / ACQ_GPS_COH_TIME_S` (1000 Hz for 1 ms), because the coarse search shifts the spectrum by whole FFT bins. |
| `ACQ_<SYS>_FINE_DOPPLER_STEP_HZ` | `50` | `10` | Doppler bin size of the fine search around the detected Doppler (Hz). It sweeps one coarse bin either side, so 2 × coarse step / this + 1 correlations per satellite found. |
| `ACQ_<SYS>_PFA` | `0.001` | `0.001` | Probability of false alarm of the search of one PRN. |
| `ACQ_WRITE_PLOTS` | `0` | | Write the acquisition figures to `OUT/ACQ/figures/` (both systems). |

## 5. Run the tests

Each project has its own unit tests, run from its directory:

```bash
cd sdr && pixi run test            # receiver
cd sdr_capture && pixi run test    # capture (the RTL-SDR is faked, no dongle needed)
cd sdr_ui && pixi run test         # dashboard services
```
