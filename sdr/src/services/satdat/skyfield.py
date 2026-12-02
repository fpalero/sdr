import re

from skyfield.api import load, wgs84, EarthSatellite
from skyfield.iokit import parse_tle_file
import geocoder
import requests
import logging

logger = logging.getLogger(__name__)

# Both lookups run at startup, before anything is acquired: a service that
# never answers has to fail the start rather than hang it.
LOOKUP_TIMEOUT_S = 10

def get_gnss_data(gps_url_almanac: str, max_days: int = 7, file_name: str = "gps_data.txt")  -> list[EarthSatellite]:
    """
    Fetch GNSS satellite data using the Skyfield library.

    Returns:
        gps_data: A list of dictionaries containing GNSS satellite information.
    """
    
    gps_data = {}
    try:
        logger.info(f"Fetching GNSS data from {gps_url_almanac} if necessary.")
        # Asked of the cached file, not the URL: the loader looks a name up
        # on disk, and the URL is never one, so the almanac was downloaded
        # again on every start.
        if not load.exists(file_name) or load.days_old(file_name) > max_days:
            logger.info(f"GNSS data is older than {max_days} days or does not exist. Downloading new data.")
            load.download(gps_url_almanac, file_name)
        
        logger.info(f"Loading GNSS data from {file_name}.")
        gps_data = read_gnss_file(file_name)
        
        logger.debug(f"Successfully fetched GNSS data from {gps_data}.")

    except FileNotFoundError as e:
        logger.error(f"GNSS almanac file not found: {e}")
        raise Exception(f"GNSS almanac file not found: {e}")
    except Exception as e:
        logger.error(f"Unexpected error fetching GNSS data: {e}")
        raise
    
    return gps_data

def read_gnss_file(file_name: str) -> list[EarthSatellite]:
    """The satellites of a TLE file, as it is on disk."""
    with load.open(file_name) as f:
        return list(parse_tle_file(f, load.timescale()))

def get_gnss_above(gps_data: list[EarthSatellite], observer_lat: float, observer_lon: float, observer_alt: float, min_elevation: float = 0.0, at=None) -> list[dict]:
    """
    Get GNSS satellites above a certain elevation from the observer's location.

    Args:
        gps_data: A list of dictionaries containing GNSS satellite information.
        observer_lat: Latitude of the observer in degrees.
        observer_lon: Longitude of the observer in degrees.
        observer_alt: Altitude of the observer in meters.
        min_elevation: Minimum elevation angle in degrees to consider a satellite "above".
        at: skyfield Time to compute the sky for. Defaults to the present.

    Returns:
        above_satellites: A list of dictionaries containing GNSS satellites above the specified elevation.
    """

    ts = load.timescale()
    when = ts.now() if at is None else at
    observer = wgs84.latlon(latitude_degrees=observer_lat, longitude_degrees=observer_lon, elevation_m=observer_alt)
    
    above_satellites = []
    
    
    logger.debug(f"Calculating satellites above the observer at lat: {observer_lat}, lon: {observer_lon}, alt: {observer_alt} with min elevation: {min_elevation}.")
    for sat in gps_data:
        # Compute the satellite's position relative to the observer
        difference = sat - observer
        topocentric = difference.at(when)
        alt, az, distance = topocentric.altaz()
        logger.debug(f"❓ - Satellite {sat.name} - Altitude: {alt.degrees}, Azimuth: {az.degrees}, Distance: {distance.km} km.")
        if alt.degrees > min_elevation:
            logger.debug(f"👀 - Satellite {sat.name} is above the minimum elevation of {min_elevation} degrees.")
            above_satellites.append({
                'name': sat.name,
                'prn': extract_prn(sat),
                'altitude': alt.degrees,
                'azimuth': az.degrees,
                'distance': distance.km
            })
    
    return above_satellites

def extract_prn(sat):
    prn_match = re.search(r"PRN (\d+)", sat.name)
    prn = prn_match.group(1) if prn_match else None
    return int(prn) if prn and prn.isdigit() else -1

def get_current_location_data():
    # 1. Automatically detect current Latitude and Longitude via IP address
    # (Uses the free, no-token IPInfo database wrapper)
    g = geocoder.ip('me', timeout=LOOKUP_TIMEOUT_S)
    
    if not g.ok:
        logger.error("Unable to get current location data.")
        raise Exception("Unable to get current location data.")
    
    lat, lon = g.latlng
    # 2. Query an open elevation API to determine the exact altitude in meters
    # (Based on global SRTM terrain datasets)
    url = f"https://open-elevation.com/api/v1/lookup?locations={lat},{lon}"
    response = requests.get(url, timeout=LOOKUP_TIMEOUT_S)
    
    if response.status_code == 200:
        data = response.json()
        altitude = data['results'][0]['elevation']
    else:
        logger.error("Unable to get current elevation data.")
        raise Exception("Unable to get current elevation data.")

    return lat, lon, altitude