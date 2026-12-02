import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ui.services import tuning

STATE = {"values": {"PFA": 0.001}, "limits": {"PFA": [1e-9, 0.5]}, "doppler_bins": 145}


@pytest.fixture
def receiver(monkeypatch):
    """A local stand-in for the receiver's control API."""
    seen = []
    reply = {"status": 200, "body": STATE}

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            payload = reply["body"]
            body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
            self.send_response(reply["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(("GET", self.path, None))
            self.respond()

        def do_POST(self):
            length = int(self.headers["Content-Length"])
            seen.append(("POST", self.path, json.loads(self.rfile.read(length))))
            self.respond()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(tuning, "ENDPOINT", "http://127.0.0.1:%d/tuning" % server.server_port)
    yield seen, reply
    server.shutdown()
    server.server_close()


def test_fetch_returns_the_receiver_state(receiver):
    seen, _ = receiver

    assert tuning.fetch() == STATE
    assert seen == [("GET", "/tuning", None)]


def test_update_posts_only_the_changes(receiver):
    seen, _ = receiver

    assert tuning.update({"PFA": 1e-5}) == STATE
    assert seen == [("POST", "/tuning", {"PFA": 1e-5})]


def test_a_rejected_value_carries_the_receivers_message(receiver):
    _, reply = receiver
    reply.update(status=422, body={"detail": "PFA must be below 0.5"})

    with pytest.raises(tuning.TuningError, match="PFA must be below 0.5"):
        tuning.update({"PFA": 2})


def test_an_unreadable_error_body_is_reported_by_status(receiver):
    _, reply = receiver
    reply.update(status=500, body=b"<html>oops</html>")

    with pytest.raises(tuning.TuningError, match="HTTP 500"):
        tuning.fetch()


def test_an_unreachable_receiver_says_so(monkeypatch):
    monkeypatch.setattr(tuning, "ENDPOINT", "http://127.0.0.1:1/tuning")

    with pytest.raises(tuning.TuningError, match="unreachable"):
        tuning.fetch()
