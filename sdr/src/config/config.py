import logging
import os

import sys

logger = logging.getLogger(__name__)

def read_config(cfg_file):
    """
    Read the SIGNUS configuration file.

    Format rules:
        - One parameter per line: KEY VALUE [VALUE ...]
        - '#' starts a comment (whole line or end of line); empty lines are
        ignored.

    Values are kept as text: each module converts them explicitly to the
    type it needs, e.g. float(conf["RAW_FS_HZ"]).

    Parameters:
        cfg_file: path to the configuration file

    Returns:
        conf: dict {KEY: value}. The value is a string, or a list of
            strings when the parameter has several values.
    """
    
    if not os.path.isfile(cfg_file):
        logger.error(f"Configuration file '{cfg_file}' not found.")
        raise FileNotFoundError(f"Configuration file '{cfg_file}' not found.")
    
    conf = {}
    
    try:
        with open(cfg_file, 'r') as f:
            for line in f:
                line = line.split('#')[0].strip()  # Remove comments and whitespace
                if line == '':
                    continue
                
                fields = line.split()
                
                if len(fields) < 2:
                    logger.error(f"Invalid configuration line: '{line}'")
                    raise ValueError(f"Invalid configuration line: '{line}'")
                
                
                key = fields[0]
                values = fields[1:]
                if len(values) == 1:
                    conf[key] = values[0]
                else:
                    conf[key] = values
    except FileNotFoundError:
        logger.error(f"Configuration file '{cfg_file}' not found.")
        raise
    
    return conf

def load_config(config_path):
    """Load the configuration from the specified file."""
    
    try:
        config = read_config(config_path)
        
        # GPS L1 carrier.
        CENTER_FREQ_HZ = 1575.42e6
    
        # Seconds of signal in each block the capture stage publishes. A scan
        # integrates over one block, so this is the ceiling on the dwell: named
        # rather than left inline because the tuning store has to know it to refuse a
        # dwell that would not fit, and a receiver that accepted one would go quiet
        # instead of reporting the problem.
        CAPTURE_BLOCK_S = 0.25
        
        #CAPTURE_RATE_HZ = 2.048e6
        # No hay resampling: la tasa de proceso es la de captura. A 2.048 MSps caben
        # exactamente 2048 muestras en cada periodo de código de 1 ms, lo que mantiene
        # alineada la correlación circular por FFT.
        #RAW_FS_HZ = 2.048e6
        
        # The CAPTURE-RATE-HZ is the sampling rate of the SDR device, which is set to 2.048 MHz for this application. 
        # The RAW-FS-HZ is also set to the same value, indicating that there is no resampling being done. 
        # The ACQ_GPS_COH_TIME_S is set to 0.001 seconds, which is the coherent integration time for GPS signals. 
        # The GPS_CA_CHIP_RATE_HZ is set to 1.023 MHz, which is the chip rate for the GPS C/A code. 
        # The GPS_CA_CODE_CHIPS is set to 1023, which is the number of chips in the GPS C/A code. 
        # The FIF_HZ is set to 0, which indicates that there is no intermediate frequency being used.
    
        GPS_CA_CHIP_RATE_HZ = 1.023e6
        GPS_CA_CODE_CHIPS = 1023
    
        params = {}
        
        params["CENTER-FREQ-HZ"] = CENTER_FREQ_HZ
        params["CAPTURE-BLOCK-S"] = CAPTURE_BLOCK_S
        # PRNs reducidos para iterar rápido; restaurar range(1, 33) para un barrido completo
        params["GPS"] =  list(range(1, 32))
        params["GPS-GP-DATA-OUT"] = "./sources/celestrack/gps_data.txt"
        # read_config keeps every value as text, so the conversion happens
        # here: params is what the DSP consumes, and acq does arithmetic
        # straight on these entries. Left as strings, "10" * 2048 silently
        # builds a 4096-character string instead of a sample count, and the
        # receiver dies on the first block it captures.
        params["CAPTURE-RATE-HZ"] = float(config["RAW_FS_HZ"])
        params["RAW-FS-HZ"] = float(config["RAW_FS_HZ"])
        
        params["COH-TIME-S"] = float(config["ACQ_GPS_COH_TIME_S"])
        params["N-NONCOH"] = int(config["ACQ_GPS_N_NONCOH"])             # Dwell de 100 ms: ~+3.5 dB sobre 20 (5*log10(N))

        # OPTIMIZACIÓN DOPPLER (Evita buscar frecuencias físicamente imposibles en estático)
        params["DOPPLER-MAX-HZ"] = float(config["ACQ_GPS_DOPPLER_MAX_HZ"]) #float(8000)        # ±5 kHz de Doppler real + margen por deriva de reloj (~1.6 kHz a 1 ppm)
        params["DOPPLER-STEP-HZ"] = float(config["ACQ_GPS_DOPPLER_STEP_HZ"]) #float(500)        # Half-bin search (docs §8)
        params["FINE-DOPPLER-STEP-HZ"] = float(config["ACQ_GPS_FINE_DOPPLER_STEP_HZ"]) #float(50)

        params["PFA"] = float(config["ACQ_GPS_PFA"]) #float(1e-6)

        params["CODE-CHIPS"] = GPS_CA_CODE_CHIPS
        params["CHIP-RATE-HZ"] = GPS_CA_CHIP_RATE_HZ

        # Debe ser la tasa de muestreo, no la de chip, para que el código aleatorio de
        # estimate_noise_variance tenga la misma longitud que el bloque de muestras.
        params["REPLICA-RATE-HZ"] = float(config["RAW_FS_HZ"])
        params["FIF-HZ"] = float(config["RAW_FIF_HZ"])

        # Which satellites to look for: not the set itself, which changes
        # while the receiver runs and is tracked from GPS-GP-DATA-OUT (see
        # satdat.visible), but the rules that decide it.
        #
        # Defaulted rather than required, so a signus.cfg written before the
        # SKY section existed still boots, with the behaviour it had then:
        # the whole sky above the horizon, recomputed every second.
        params["MIN-ELEVATION-DEG"] = float(config.get("SKY_MIN_ELEVATION_DEG", 0.0))
        params["REFRESH-PERIOD-S"] = float(config.get("SKY_REFRESH_PERIOD_S", 1.0))

        return params
    except FileNotFoundError as e:
        logger.error(f"Configuration file not found: {e}")
        sys.exit(1)
    except KeyError as e:
        logger.error(f"Configuration file is missing the parameter {e}")
        sys.exit(1)
    except ValueError as e:
        logger.error(f"Error reading configuration file: {e}")
        sys.exit(1)