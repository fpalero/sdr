# SIGNUS SDR receiver.
#
# The project is a pixi workspace, so the image is the locked pixi
# environment and nothing else: every native dependency the receiver needs
# (librtlsdr, libusb, volk) comes from the lock file, not from the base
# image. The container therefore needs no SDR packages from the host, only
# access to the USB device itself.
#
# The package is imported as `sdr.src.*`, so the repo root has to sit under
# a directory that is on sys.path as the parent. /app/sdr satisfies that:
# pixi.toml's activation sets PYTHONPATH=$PIXI_PROJECT_ROOT/.. == /app.
FROM ghcr.io/prefix-dev/pixi:0.72.2-noble

WORKDIR /app/sdr

# Resolve the environment from the lock file alone, before the sources are
# copied, so that editing code does not re-solve or re-download it.
COPY pixi.toml pixi.lock ./
RUN pixi install --locked && rm -rf ~/.cache/rattler

# pyrtlsdr loads librtlsdr through ctypes, which searches the loader path
# and not the pixi prefix. Without this it finds no librtlsdr in a clean
# image (the host only works because Debian ships one in /usr/lib).
ENV LD_LIBRARY_PATH=/app/sdr/.pixi/envs/default/lib

COPY . .

# 5555 raw samples, 5556 scan results, 5557 I/Q + spectrum preview.
EXPOSE 5555 5556 5557

# Runs as root: claiming the RTL-SDR on /dev/bus/usb needs write access to
# the device node, which a plain unprivileged user does not have.
ENTRYPOINT ["pixi", "run", "--locked", "python3", "-u", "-m", "sdr.src.run"]
CMD ["-c", "sources/config/signus.cfg"]
