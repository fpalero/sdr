"""
The control surface: HTTP for changing acquisition parameters mid-run.

The two existing streams are fire-and-forget PUB/SUB, which is right for
carrying frames to a display and wrong for taking a command: a publisher
that never blocks and never buffers cannot tell the sender whether its
request was understood, and a bad value has to come back as an error rather
than be silently dropped. So this is a request/response channel, and the
only one in the receiver that points inwards.

It runs on a daemon thread inside the receiver process rather than as a
service of its own, because what it edits is an object in that process. A
separate service would have to ship each change over another socket and
would raise the question of which copy of the parameters is authoritative;
here there is only one, and AcquisitionTuning already makes it safe to write
from this thread while the acquisition loop reads it.

Bound to the loopback interface by default. The endpoint changes what the
receiver does and has no authentication, so it is not something to expose on
a network by accident; --api-host is there for the container, where the
dashboard is on the other side of a bridge, and is a deliberate act.
"""
import logging
import threading

from fastapi import FastAPI, HTTPException
from pydantic import RootModel

from sdr.src.config.tuning import doppler_bins, limits

logger = logging.getLogger(__name__)

# Default port of the control API. Clear of the stream sockets (5556 scan,
# 5557 iq) and of the 5555 the capture stage publishes blocks on.
CONTROL_PORT = 8765


class TuningRequest(RootModel):
    """
    A partial set of acquisition parameters: {"PFA": 1e-5}.

    A bare mapping rather than a model with a field per parameter, because
    which keys are tunable is AcquisitionTuning's to state --- a second list
    of them here would be a second thing to keep in step with signus.cfg.
    Validation of names and ranges therefore happens in the store, and this
    only has to get the request as far as it.
    """

    root: dict[str, float]


def _state(tuning):
    """What the receiver is acquiring with, and what it will accept."""
    values = tuning.snapshot()

    return {
        "values": dict(values),
        "limits": limits(),
        # The four values alone do not say what they cost or how strict they
        # are. Reported so a dashboard can show the consequence of a setting
        # next to the setting, instead of leaving it to be inferred.
        "doppler_bins": doppler_bins(values),
    }


def create_app(tuning):
    """
    The control API over one AcquisitionTuning.

    Takes the store rather than reaching for a global, so a test can drive a
    throwaway one.
    """
    app = FastAPI(title="SIGNUS receiver control", version="1.0")

    @app.get("/tuning")
    def read_tuning():
        return _state(tuning)

    @app.post("/tuning")
    def write_tuning(request: TuningRequest):
        try:
            tuning.update(request.root)
        except ValueError as e:
            # 422, not 400: the request was well-formed JSON that asked for
            # something the receiver cannot acquire with. The message names
            # the offending parameter, and is meant to be shown to whoever
            # moved the control.
            raise HTTPException(status_code=422, detail=str(e)) from None

        return _state(tuning)

    return app


def start_control_api(tuning, port=CONTROL_PORT, host="127.0.0.1"):
    """
    Serve the control API on a background thread.

    Parameters:
        tuning: the AcquisitionTuning the acquisition loop reads.
        port, host: where to listen. The default host keeps it off the
            network.

    Returns:
        server: the uvicorn server. Set should_exit to stop it; the thread is
            a daemon, so a receiver that exits does not wait for it either
            way.
    """
    # Imported here rather than at module scope: uvicorn pulls in its own
    # event loop machinery, and the receiver should not pay for that just to
    # import the module that defines the wire format.
    import uvicorn

    config = uvicorn.Config(create_app(tuning), host=host, port=port,
                            log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True, name="control-api")
    thread.start()

    logger.info("Control API on http://%s:%d/tuning", host, port)

    return server
