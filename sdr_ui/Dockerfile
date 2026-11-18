# SIGNUS SDR dashboard (Shiny Express).
#
# Same shape as the receiver's image: the locked pixi environment is the
# image, so nothing is installed from the base distro.
#
# The app imports `ui.services.*`, which only resolves with the project
# root on sys.path. `shiny run` puts the *app file's* directory there
# (/app/sdr_ui/ui), not the root, so PYTHONPATH states it explicitly.
FROM ghcr.io/prefix-dev/pixi:0.72.2-noble

WORKDIR /app/sdr_ui

# Solved from the lock file before the sources are copied, so editing the
# dashboard does not re-solve the environment.
COPY pixi.toml pixi.lock ./
RUN pixi install --locked && rm -rf ~/.cache/rattler

ENV PYTHONPATH=/app/sdr_ui \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/matplotlib

COPY . .

EXPOSE 8000

# The dashboard subscribes to the receiver on localhost:5556/5557 (the wire
# contract in ui/services/streams.py), so it has to share the receiver's
# network: host networking, or the receiver's namespace. That puts it on
# the host's port space too, where 8000 may already be taken, hence PORT.
ENV PORT=8000

# 0.0.0.0 because the port is reached from outside the container. exec so
# that shiny, not the shell, is PID 1 and receives the stop signal.
ENTRYPOINT ["sh", "-c", \
            "exec pixi run --locked shiny run --host 0.0.0.0 --port \"$PORT\" ui/dashboard_sdr.py"]
