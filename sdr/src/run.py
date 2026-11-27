import argparse
import contextlib
import json
import logging

import zmq

from .services.capture.capture_signal import start_capture_rtlsdr, stop_capture_rtlsdr
from .services.signal_process.signal_process import start_processing_signal, stop_processing_signal

from .controllers.control import CONTROL_PORT, start_control_api
from .config.config import load_config
from .config.tuning import ReceiverTuning
from .logs.logger import auto_decorate_my_code_only, configure
from .services.process_sat.process import capture_block_samples, processing
from .services.satdat.visible import VisibleSatellites, track_visible_satellites
from .services.streams.streams import create_publisher, QueueType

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

    parser.add_argument('--api-port', type=int, default=CONTROL_PORT,
                        help='Port of the control API, which the dashboard uses to change the acquisition and visibility parameters while the receiver runs. Default is %d.' % CONTROL_PORT)

    parser.add_argument('--api-host', type=str, default='127.0.0.1',
                        help='Interface the control API listens on. Defaults to the loopback: the API changes what the receiver does and has no authentication, so reaching it from another host has to be asked for.')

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


    # Seeded from the file just loaded, so a receiver nobody connects a
    # dashboard to acquires exactly as signus.cfg says. Sized against a
    # captured block, which is what bounds how long a scan can integrate.
    tuning = ReceiverTuning.from_params(
        params, block_samples=capture_block_samples(params))

    # Started here, alongside the tracker, for the same reason: both own a
    # thread that should live exactly as long as the run.
    start_control_api(tuning, port=args.api_port, host=args.api_host)

    # Started here rather than inside the acquisition loop so its thread has
    # the same lifetime as the run, and is stopped even if the loop raises.
    # Takes the store as well as the period: the elevation mask can change
    # while it runs, the refresh rate cannot.
    visible = track_visible_satellites(params["GPS-GP-DATA-OUT"], tuning,
                                    period_s=params["REFRESH-PERIOD-S"])
    try:
        _run(timeout=args.timeout, params=params, visible=visible, tuning=tuning)
    finally:
        visible.stop()


def _run(timeout: int, params: dict, visible: VisibleSatellites, tuning):
    """Drive the acquisition loop, reporting and publishing every scan."""
    context = zmq.Context()
    publisher = create_publisher(context, QueueType.SCAN)

    try:
        
        start_processing_signal(fs_hz=params["CAPTURE-RATE-HZ"], f_center_hz=params["CENTER-FREQ-HZ"], visible_sats=visible)
        
        start_capture_rtlsdr(freq=params["CENTER-FREQ-HZ"], rate=params["CAPTURE-RATE-HZ"], gain="49.6", duration=params["CAPTURE-BLOCK-S"], bias_t=False, visible=visible)
        
        # closing() so that the generator's teardown (stopping the capture,
        # releasing its sockets) still runs if this loop exits early.
        with contextlib.closing(processing(timeout=timeout, params=params, visible=visible, tuning=tuning)) as scans:
            for scan in scans:
                for sat in scan["sats"]:
                    logger.info(
                        "time %s ==> %s acquired: Doppler %8.1f Hz, code delay %10.4f chips, C/N0 %5.1f dB-Hz, peak/threshold %5.2f",
                        scan["time_utc"], sat["sat"], sat["doppler_hz"],
                        sat["code_delay_chips"], sat["cn0_dbhz"], sat["margin"])

                publisher.send_json(scan)
    finally:
        publisher.close(linger=0)
        stop_capture_rtlsdr()
        stop_processing_signal()
        context.term()


if __name__ == "__main__":
    main()