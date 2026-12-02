import time
from pathlib import Path

import numpy as np

from ..streams.streams import create_subscriber, QueueType

# Resolved against this module, not the working directory, so the replay
# works wherever the process is started from.
SAMPLE_BIN = Path(__file__).resolve().parents[2] / "data" / "iq_signal_28_11_2026_1129.bin"
COMPLEX64_BYTES = 8

# Seconds without a block before the recording takes over, and seconds of
# blocks arriving without a break before the live signal takes it back. The
# same figure both ways, so a receiver that flickers does not flap.
STALL_S = 2.0

# How long a call waits for a live block while nothing is arriving.
POLL_MS = 500

# How far ahead of its time a recorded block is handed out. The stage that
# receives it computes its view of the block, then calls hold() to wait out
# what is left, so the time that work takes does not move when the result
# is published. Must exceed that work; a longer lead only costs latency.
DEMO_LEAD_S = 0.1


class SignalSource:
    """
    The blocks of signal a stage works on: the live stream from the capture
    service, or the recording while that stream is down ("demo").

    Each stage owns one, with its own subscriber and file handle, so they
    follow the same rule at the same time without sharing state across threads.
    """

    def __init__(self, context, fs_hz, block_s):
        self._subscriber = create_subscriber(context, QueueType.SIGNAL)
        self._block_samples = int(fs_hz * block_s)
        self._block_s = block_s
        self._file = None

        self.demo = False
        # Start of the current unbroken run of live blocks, and the last one.
        self._live_since = None
        self._last_live = time.monotonic()
        self._next_demo_at = 0.0
        self._due_at = None

    def next_block(self):
        """
        The next block, or None when a live call timed out without one.

        In demo mode this returns a recorded block every block length, so a
        stage downstream sees the cadence of the real thing: DEMO_LEAD_S
        before the block is due, and hold() waits for the rest.
        """
        self._due_at = None
        live = self._poll_live()
        now = time.monotonic()

        if live is not None:
            if now - self._last_live > STALL_S or self._live_since is None:
                self._live_since = now
            self._last_live = now

            if self.demo and now - self._live_since >= STALL_S:
                self.demo = False
            if not self.demo:
                return live

        elif not self.demo and now - self._last_live > STALL_S:
            self.demo = True
            self._live_since = None
            self._next_demo_at = now

        if not self.demo:
            return None

        # The file reads at disk speed: pace it like the dongle.
        time.sleep(max(0.0, self._next_demo_at - DEMO_LEAD_S - time.monotonic()))
        self._due_at = max(self._next_demo_at, time.monotonic())
        self._next_demo_at = self._due_at + self._block_s
        return self._read_file_block()

    def hold(self):
        """
        Wait until the block just returned is due. A live block is due when
        it arrives, so this is then a no-op.
        """
        if self._due_at is not None:
            time.sleep(max(0.0, self._due_at - time.monotonic()))

    def close(self):
        self._subscriber.close(linger=0)
        if self._file is not None:
            self._file.close()

    def _poll_live(self):
        # Demo mode only peeks: it already has a block to hand out, it just
        # needs to know whether the stream is back.
        if not self._subscriber.poll(0 if self.demo else POLL_MS):
            return None
        return np.frombuffer(self._subscriber.recv(), dtype=np.complex64)

    def _read_file_block(self):
        """One block from the recording, wrapping to its start at the end."""
        if self._file is None:
            self._file = open(SAMPLE_BIN, "rb")

        num_bytes = self._block_samples * COMPLEX64_BYTES
        data = self._file.read(num_bytes)
        if len(data) < num_bytes:
            self._file.seek(0)
            data = self._file.read(num_bytes)
        if len(data) < num_bytes:
            raise ValueError(f"{SAMPLE_BIN} holds fewer than {self._block_samples} samples")

        return np.frombuffer(data, dtype=np.complex64)
