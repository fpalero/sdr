import argparse
import logging
import sys
import time
from pathlib import Path

import zmq
from tqdm import tqdm

from .services.capture.capture_signal import CAPTURE_ERROR, start_capture_rtlsdr, stop_capture_rtlsdr

logger = logging.getLogger(__name__)

# The contract with the receiver: its SIGNAL subscriber connects to this port.
# Queue depth of one, nothing should accumulate behind a slow reader.
SIGNAL_ENDPOINT = "tcp://*:5555"
SIGNAL_HWM = 1

def positive_int(value: str) -> int:
    try:
        ivalue = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not a valid integer.")

    if ivalue < 1:
        raise argparse.ArgumentTypeError(f"{value} is invalid; timeout must be at least 1 second.")
    return ivalue

def parse_args():
    parser = argparse.ArgumentParser(
                        prog='sdr_capture',
                        description='Reads the RTL-SDR (or replays a recording while it is unplugged) and either emits the signal to the receiver or records it to a file.')

    # Defaults are the receiver's: GPS L1 at 2.048 MSps, which is what lets
    # a 1 ms code period span exactly 2048 samples. Changing the rate or the
    # block length here means changing the receiver's configuration too.
    parser.add_argument('--freq', type=float, default=1575.42e6,
                        help='Centre frequency in Hz. Default is the GPS L1 carrier.')
    parser.add_argument('--rate', type=float, default=2.048e6,
                        help='Sample rate in Hz.')
    parser.add_argument('--block-s', type=float, default=0.25,
                        help='Seconds of signal in each block.')
    parser.add_argument('--gain', type=str, default='49.6',
                        help="Tuner gain in dB, or 'auto'.")
    parser.add_argument('--bias-t', action='store_true',
                        help='Power the antenna LNA through the bias tee.')
    parser.add_argument('-v', '--verbose', action='store_true',
                        help='Enable verbose logging.')

    modes = parser.add_subparsers(dest='mode', required=True)

    emit = modes.add_parser('emit', help='Publish the signal to the receiver until stopped.')
    emit.set_defaults(run=emit_signal)

    record = modes.add_parser('record', help='Write the signal to a file and stop.')
    record.add_argument('-t', '--timeout', type=positive_int, default=60,
                        help='Seconds of signal to record. Default is 60.')
    record.add_argument('-o', '--output', type=str, default='iq_signal.bin',
                        help='File to write. Default is iq_signal.bin.')
    record.set_defaults(run=record_signal)

    return parser.parse_args()

def capture(args, sink):
    """Run the capture until it ends, fails or is interrupted."""
    thread = start_capture_rtlsdr(freq=args.freq, rate=args.rate, gain=args.gain, duration=args.block_s, sink=sink, bias_t=args.bias_t)

    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        logger.info("Capture stopped by user.")
    finally:
        stop_capture_rtlsdr()

    if CAPTURE_ERROR:
        sys.exit(1)

def emit_signal(args):
    context = zmq.Context()
    publisher = context.socket(zmq.PUB)
    publisher.setsockopt(zmq.SNDHWM, SIGNAL_HWM)
    publisher.setsockopt(zmq.LINGER, 0)
    publisher.bind(SIGNAL_ENDPOINT)

    try:
        capture(args, sink=lambda block: publisher.send(block.tobytes()))
    finally:
        publisher.close(linger=0)
        context.term()

def record_signal(args):
    path = Path(args.output).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    logger.debug(f"Created path => {path.parent}")

    start_time = time.monotonic()

    with open(path, "wb") as iq_file, tqdm(
        total=args.timeout,
        desc="Capturing IQ",
        unit="s",
        disable=args.verbose) as pbar:

        def write_block(block):
            iq_file.write(block.tobytes())
            logger.debug("Write in file raw signal")

            elapsed = min(time.monotonic() - start_time, args.timeout)
            pbar.n = round(elapsed, 1)  # set current progress
            pbar.refresh()              # redraw the bar

            if elapsed >= args.timeout:
                logger.debug("Reach timeout")
                stop_capture_rtlsdr()

        capture(args, sink=write_block)

def main():
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.run(args)

if __name__ == "__main__":
    main()
