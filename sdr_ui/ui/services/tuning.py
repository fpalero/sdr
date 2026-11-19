"""
Client for the receiver's control API.

The streams this dashboard reads are one-way, so changing an acquisition
parameter is not something that can be sent back up them: it needs an answer
("that value is out of range") and the streams have no way to give one. The
receiver serves a small HTTP endpoint for exactly this, and this module is
the whole of the dashboard's side of it.

urllib rather than requests or httpx: two short JSON calls to localhost do
not justify a dependency the UI environment does not already have.

Every call is blocking, with a short timeout, and is made from the session's
own event loop. That is fine at this size -- the receiver answers in
milliseconds and only a button press and a page load trigger a call -- but
it is the reason the timeout is short rather than generous: if the receiver
is not running, the dashboard has to say so promptly rather than hang on a
card that cannot load.
"""
import json
import os
import urllib.error
import urllib.request

# Where the receiver serves the control API. Overridable for the container,
# where the receiver is not on the dashboard's loopback; the default matches
# run.py's, so nothing has to be configured to run both locally.
ENDPOINT = os.environ.get("SDR_CONTROL_URL", "http://127.0.0.1:8765/tuning")

# Long enough for a local round trip, short enough that a receiver which is
# not running reads as "not running" rather than as a slow page.
TIMEOUT_S = 1.5


class TuningError(Exception):
    """
    A control request did not take effect.

    Carries the receiver's own message where there is one: it names the
    parameter and the range it broke, which is what the person who just
    moved the control needs to see.
    """


def _call(request):
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as e:
        # 422 carries the receiver's validation message as JSON "detail".
        # Shown as-is; anything else is reported by status, since an
        # unexpected body is not worth guessing at.
        try:
            detail = json.loads(e.read())["detail"]
        except Exception:
            detail = "HTTP %s" % e.code
        raise TuningError(str(detail)) from None
    except urllib.error.URLError as e:
        raise TuningError("receiver unreachable at %s (%s)"
                          % (ENDPOINT, e.reason)) from None
    except (TimeoutError, OSError) as e:
        raise TuningError("receiver did not answer at %s (%s)"
                          % (ENDPOINT, e)) from None


def fetch():
    """
    The parameters the receiver is acquiring with, and their ranges.

    Returns:
        state: dict with "values", "limits" and "doppler_bins".

    Raises:
        TuningError: if the receiver is not reachable.
    """
    return _call(urllib.request.Request(ENDPOINT, method="GET"))


def update(changes):
    """
    Change some of the acquisition parameters.

    Parameters:
        changes: dict of parameter name to new value. Partial: only the
            controls that moved need to be sent.

    Returns:
        state: the same shape fetch() returns, as it now stands.

    Raises:
        TuningError: if the receiver rejected the values or is unreachable.
            Either way nothing changed.
    """
    request = urllib.request.Request(
        ENDPOINT, method="POST",
        data=json.dumps(changes).encode(),
        headers={"Content-Type": "application/json"})

    return _call(request)
