import logging
import os

import sys
from pathlib import Path
from sdr.src.satdat.skyfield import get_gnss_data, get_gnss_above, get_current_location_data
from sdr.src.satdat.data import GPS_GP_DATA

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
        
        # PRNs reducidos para iterar rápido; restaurar range(1, 33) para un barrido completo
        params["GPS"] =  list(range(1, 32))
        params["GPS-GP-DATA-OUT"] = "./sources/celestrack/gps_data.txt"
        params["CAPTURE-RATE-HZ"] = 2.048e6
        params["RAW-FS-HZ"] = config["RAW_FS_HZ"]
        params["COH-TIME-S"] = config["ACQ_GPS_COH_TIME_S"]
        params["N-NONCOH"] = config["ACQ_GPS_N_NONCOH"]                 # Dwell de 100 ms: ~+3.5 dB sobre 20 (5*log10(N))
    
        # OPTIMIZACIÓN DOPPLER (Evita buscar frecuencias físicamente imposibles en estático)
        params["DOPPLER-MAX-HZ"] = config["ACQ_GPS_DOPPLER_MAX_HZ"] #float(8000)        # ±5 kHz de Doppler real + margen por deriva de reloj (~1.6 kHz a 1 ppm)
        params["DOPPLER-STEP-HZ"] = config["ACQ_GPS_DOPPLER_STEP_HZ"] #float(500)        # Half-bin search (docs §8)
        params["FINE-DOPPLER-STEP-HZ"] = config["ACQ_GPS_FINE_DOPPLER_STEP_HZ"] #float(50)
    
        params["PFA"] = config["ACQ_GPS_PFA"] #float(1e-6)
    
        params["CODE-CHIPS"] = GPS_CA_CODE_CHIPS
        params["CHIP-RATE-HZ"] = GPS_CA_CHIP_RATE_HZ
    
        # Debe ser la tasa de muestreo, no la de chip, para que el código aleatorio de
        # estimate_noise_variance tenga la misma longitud que el bloque de muestras.
        params["REPLICA-RATE-HZ"] = config["RAW_FS_HZ"]
        params["FIF-HZ"] = config["RAW_FIF_HZ"]
        
        params["GPS-PRN"] = _find_local_satellites(params["GPS-GP-DATA-OUT"])
        return params
    except FileNotFoundError as e:
        logger.error(f"Configuration file not found: {e}")
        sys.exit(1)
    except ValueError as e:
        logger.error(f"Error reading configuration file: {e}")
        sys.exit(1)
    
def _find_local_satellites(gps_data_file: str) -> list[int]:
    
    #Create the directory if it doesn't exist
    filepath = Path(gps_data_file)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    
    gps_data = get_gnss_data(gps_url_almanac=GPS_GP_DATA, file_name=gps_data_file)
    lat, lon, alt = get_current_location_data()
    above_satellites = get_gnss_above(gps_data, lat, lon, alt, min_elevation=0.0)
    return [sat['prn'] for sat in above_satellites]