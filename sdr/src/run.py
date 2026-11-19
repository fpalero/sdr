import argparse
import contextlib
import json
import logging

import zmq

from sdr.src.config.config import load_config
from sdr.src.logs.logger import auto_decorate_my_code_only, configure
from sdr.src.process import processing
from sdr.src.satdat.visible import track_visible_satellites
from sdr.src.server.streams import publish_scan, scan_publisher

logger = logging.getLogger(__name__)

def _log_level(level: int):
    # Single point where logging is configured: logs.logger no longer touches the
    # root logger at import time, so this is the only handler in the process.
    configure(level=level)

def parse_args():
    parser = argparse.ArgumentParser(
                        prog='SDR',
                        description='The application acquiere the navigation packages from GPS satellites and decode them to get the position of the receiver.',
                        epilog='Text at the bottom of help')

    parser.add_argument('-c', '--config', type=str, required=True,
                        help='Path to the configuration file.')

    parser.add_argument('-v', '--verbose', action='store_true',
                        help='Enable verbose logging.')

    parser.add_argument('-t', '--timeout', type=int, default=0,
                        help='The amount of time in seconds the application is allowed to run before it stops automatically. Default is 0 seconds, it means no timeout.')
    
    return parser.parse_args()

def _setup_log_level(isVerbose):    
    log_level = logging.DEBUG if isVerbose else logging.INFO
    _log_level(log_level)

def main():

    args = parse_args()
    _setup_log_level(args.verbose)

    # Must run after the log level is set and after this module is fully imported,
    # so that run.py's own functions exist and can be wrapped.
    auto_decorate_my_code_only()
    params = load_config(args.config.strip())
    
    logger.debug(f"Verbose logging enabled.")
    logger.debug(f"Configuration loaded from '{args.config}':")
    logger.debug(json.dumps(params, indent=4))
    logger.debug(f"Timeout set to {args.timeout} seconds.")
        
    if args.timeout <= 0:
        logger.debug("No timeout set. The application will run indefinitely until manually stopped.")


    # Started here rather than inside the acquisition loop so its thread has
    # the same lifetime as the run, and is stopped even if the loop raises.
    visible = track_visible_satellites(params["GPS-GP-DATA-OUT"])
    try:
        _run(timeout=args.timeout, params=params, visible=visible)
    finally:
        visible.stop()


def _run(timeout: int, params: dict, visible):
    """Drive the acquisition loop, reporting and publishing every scan."""
    context = zmq.Context()
    socket = scan_publisher(context)

    try:
        # closing() so that the generator's teardown (stopping the capture,
        # releasing its sockets) still runs if this loop exits early.
        with contextlib.closing(processing(timeout=timeout, params=params, visible=visible)) as scans:
            for scan in scans:
                for sat in scan["sats"]:
                    logger.info(
                        "time %s ==> %s acquired: Doppler %8.1f Hz, code delay %10.4f chips, C/N0 %5.1f dB-Hz, peak/threshold %5.2f",
                        scan["time_utc"], sat["sat"], sat["doppler_hz"],
                        sat["code_delay_chips"], sat["cn0_dbhz"], sat["margin"])

                publish_scan(socket, scan)
    finally:
        socket.close(linger=0)
        context.term()


if __name__ == "__main__":
    main()