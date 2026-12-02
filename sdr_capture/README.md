# sdr_capture

Reads the RTL-SDR and either publishes the signal to the receiver (`emit`) or
writes it to a file (`record`). It runs where the dongle is plugged in, e.g. the
Raspberry Pi.

## Install pixi

[pixi](https://pixi.sh) manages the Python environment; nothing is installed
into the system Python.

```bash
curl -fsSL https://pixi.sh/install.sh | sh
```

Open a new shell, or add it to the current one with
`export PATH="$HOME/.pixi/bin:$PATH"`, and check with `pixi --version`.

Supported platforms: `linux-64` and `linux-aarch64` (Raspberry Pi 4).

## Run

From this directory:

```bash
pixi install
pixi run capture emit                          # publish to the receiver on tcp://*:5555
pixi run capture record -o signal.bin -t 60    # write 60 s to a file
```

`pixi run capture --help` lists the options. See [USER_GUIDE.md](../USER_GUIDE.md) for the full guide.

If no RTL-SDR is plugged in, the capture reports it and exits with status 1. If the dongle is
unplugged while capturing, it waits and reconnects.
