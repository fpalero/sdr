import argparse
from datetime import datetime
import logging
from pathlib import Path
import threading
import time
from tqdm import tqdm
import zmq

from .services.capture.capture_signal import start_capture_rtlsdr, stop_capture_rtlsdr
from .services.signal_process.signal_process import start_processing_signal, stop_processing_signal

from .controllers.control import CONTROL_PORT, start_control_api
from .config.config import load_config
from .config.tuning import ReceiverTuning
from .logs.logger import auto_decorate_my_code_only, configure
from .services.process_sat.process import capture_block_samples, processing
from .services.satdat.visible import VisibleSatellites, track_visible_satellites
from .services.streams.streams import create_publisher, QueueType, create_subscriber
from sdr.src.services.satdat import visible

logger = logging.getLogger(__name__)

def _log_level(level: int):
    # Single point where logging is configured: logs.logger no longer touches the
    # root logger at import time, so this is the only handler in the process.
    configure(level=level)

def parse_args():
    
    def positive_int(value: str) -> int:
        try:
            ivalue = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"'{value}' is not a valid integer.")
            
        if ivalue < 1:
            raise argparse.ArgumentTypeError(f"{value} is invalid; timeout must be at least 1 second.")
        return ivalue

    parser = argparse.ArgumentParser(
                        prog='SDR',
                        description='The application acquiere the navigation packages from GPS satellites and decode them to get the position of the receiver.',
                        epilog='Text at the bottom of help')

    parser.add_argument('-c', '--config', type=str, required=True,
                        help='Path to the configuration file.')

    parser.add_argument('-v', '--verbose', action='store_true',
                        help='Enable verbose logging.')

    parser.add_argument('-t', '--timeout', type=positive_int, default=60,
                        help='The amount of time in seconds the application is allowed to run before it stops automatically. Default is 0 seconds, it means no timeout.')

    parser.add_argument('-o', '--output', type=str, default='iq_signal.bin',
                        help='By defualt save the file in iq_signal.bin')
    
    return parser.parse_args()

def _setup_log_level(isVerbose):    
    log_level = logging.DEBUG if isVerbose else logging.INFO
    _log_level(log_level)

STOP = threading.Event()

def main():

    args = parse_args()
    _setup_log_level(args.verbose)

    # Must run after the log level is set and after this module is fully imported,
    # so that run.py's own functions exist and can be wrapped.
    auto_decorate_my_code_only()
    params = load_config(args.config.strip())
    
    context = zmq.Context()
    subscriber = create_subscriber(context, QueueType.SIGNAL)
    try:
        thread = start_capture_rtlsdr(freq=params["CENTER-FREQ-HZ"], rate=params["CAPTURE-RATE-HZ"], gain="49.6", duration=params["CAPTURE-BLOCK-S"], bias_t=False)
        
        timeout = args.timeout  # seconds
        start_time = time.monotonic()
        
        path = path = Path(args.output).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        logger.debug(f"Created path => {path.parent}")
        
        with open(path, "wb") as iq_file, tqdm(
            total=timeout,
            desc="Capturing IQ",
            unit="s",
            disable=args.verbose) as pbar:
            
                while not STOP.is_set():
                    
                    if not subscriber.poll(500):
                        if not thread.is_alive():
                            raise RuntimeError("The TLR-SDR is not emitting")
                        
                        logger.debug("Waiting for a new signal block")
                        continue
                    
                    raw = subscriber.recv()
                    logger.debug("New signal block")
                    
                    iq_file.write(raw)
                    logger.debug("Write in file raw signal")
                    
                    elapsed = min(time.monotonic() - start_time, timeout)
                    pbar.n = round(elapsed, 1)  # set current progress
                    pbar.refresh()              # redraw the bar

                    if elapsed >= timeout:
                        logger.debug("Reach timeout")
                        STOP.set()
                    
    except KeyboardInterrupt:
        logger.info("Capture stopped by user.")
        STOP.set()
        
    finally:
        stop_capture_rtlsdr()
        subscriber.close()
        context.term()
        


if __name__ == "__main__":
    main()