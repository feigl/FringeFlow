# %% [markdown]
# ### Select pairs of epochs with ASF Search 
# version 91 2026/11/09 -
# Kurt Feigl 
#

from pathlib import Path
from dateutil.parser import parse as parse_date
import datetime
import asf_search as asf
#import pandas as pd
import hyp3_sdk as sdk
from pathlib import Path
from typing import List, Union
import requests
from requests.auth import HTTPBasicAuth

#from osgeo import gdal # Import "osgeo" could not be resolved
from osgeo import gdal, osr
#import gdal 
import numpy as np
import shapely 
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import os
import argparse
import re
from dateutil.parser import parse as parse_date
from datetime import datetime, timedelta
from numpy._core.fromnumeric import mean

import sys
import csv

from osgeo import gdal
from osgeo import osr
from pyproj import CRS, Proj, Transformer

from mintpy.utils import ptime, network, plot


# Point PROJ directly to your active Conda environment path
proj_path = "/home/feigl/miniforge3/envs/fringeflow/share/proj"
os.environ["PROJ_DATA"] = proj_path
os.environ["PROJ_LIB"] = proj_path  # For backward compatibility with older GDAL/PROJ builds

from osgeo import gdal

# Force GDAL to reload search paths
gdal.SetConfigOption("PROJ_LIB", proj_path)

# %%
def get_version():
    print(f"ASF version is {asf.__version__}")

# %%
def get_site_dims(sitecode5):
    # Return bounding box and UTM limits from site_dims.txt for given 5-character site code.
    # Equivalent to MATLAB function by Kurt Feigl (2021/10/18).

    home = os.environ.get('HOME')
    fname = os.path.join(home, 'siteinfo', 'site_dims.txt')

    LIMITS = {}
    try:
        with open(fname, 'rt') as fid:
            lines = fid.readlines()

        i = 0
        while i < len(lines):
            tline = lines[i].strip()
            if len(tline) == 6 and ':' in tline and tline[:5].lower() == sitecode5.lower():
                # Found matching site
                if i + 3 >= len(lines):
                    raise ValueError("Insufficient lines after match in file.")

                # Line 1: lat/lon
                latlon_line = lines[i+1].strip().replace('-R', '').replace('/', ',')
                lonMin, lonMax, latMin, latMax = map(float, latlon_line.split(','))
                LIMITS['lonMin'] = lonMin
                LIMITS['lonMax'] = lonMax
                LIMITS['latMin'] = latMin
                LIMITS['latMax'] = latMax

                # Line 2: UTM
                utm_line = lines[i+2].strip().replace('-R', '').replace('/', ',')
                Emin, Emax, Nmin, Nmax = map(float, utm_line.split(','))
                LIMITS['Emin'] = Emin
                LIMITS['Emax'] = Emax
                LIMITS['Nmin'] = Nmin
                LIMITS['Nmax'] = Nmax

                # Line 3: UTM zone
                utm_zone_line = lines[i+3].strip()
                LIMITS['UTMzone'] = int(utm_zone_line)
                break

            i += 1

        if not LIMITS:
            raise ValueError(f"Site code {sitecode5} not found in {fname}")

        return LIMITS

    except FileNotFoundError:
        raise FileNotFoundError(f"Could not open file named {fname}")


def critical_perp_baseline(sensor_name, inc_angle=30, print_msg=False):  # Calculate the critical Perpendicular Baseline for each satellite.
    # Calculate the critical Perpendicular Baseline for each satellite.

    # Parameters: sensor_name - str, SAR sensor name
    #             inc_angle   - float, LOS incidence angle in degrees
    # Returns:    bperp_crit  - float, critical perpendicular baseline in meters
    #                           typical values: LT1      : 26.6 km
    #                                           TSX      :  8.1 km
    #                                           ALOS     :  6.3 km
    #                                           JERS     :  5.7 km
    #                                           SEN1     : 14.8 km
    #                                           NISAR_L  : 15.6 km
    #                                           NISAR_S  :  3.9 km

    
    # updated from mintpy/utils/network.py on 2026/08/31 by Kurt Feigl using Genesis AI

    
    sensor_name = sensor_name.lower()
    
    # Standardize Sensor Keys
    if sensor_name in ['sen', 'sen1', 'sentinel1', 'sentinel-1', 'sentinel_1']:
        sensor_name = 'sen1'
    elif sensor_name in ['nisar', 'nisar_l', 'nisar-l']:
        sensor_name = 'nisar_l'
    elif sensor_name in ['nisar_s', 'nisar-s']:
        sensor_name = 'nisar_s'

    if sensor_name not in sensor.SENSOR_DICT.keys():
        raise ValueError(f'Un-recognized sensor_name: {sensor_name}')

    # Typical near range slant distances (in meters)
    near_range = {
        'lt1'    : 725702,
        'tsx'    : 634509,
        'alos'   : 842663,
        'jers'   : 688849,
        'sen1'   : 800000,   # Sentinel-1 (~800 km)
        'nisar_l': 750000,   # NISAR L-band (~750 km)
        'nisar_s': 750000,   # NISAR S-band (~750 km)
    }[sensor_name]

    wvl = SPEED_OF_LIGHT / sensor.SENSOR_DICT[sensor_name]['carrier_frequency']
    range_bandwidth = sensor.SENSOR_DICT[sensor_name]['chirp_bandwidth']

    # Calculate critical perpendicular baseline: B_crit = (λ * B_w * R_0 * tan(θ)) / c
    bperp_crit = wvl * (range_bandwidth / SPEED_OF_LIGHT) * near_range * np.tan(np.deg2rad(inc_angle))
    
    if print_msg:
        print(f'Critical perpendicular baseline ({sensor_name.upper()} at {inc_angle}°): {bperp_crit / 1000.0:.2f} km ({bperp_crit:.1f} m)')

    return bperp_crit

# %%
def filter_healthy_products(products_input):

    # Tests each product for CMR metadata consistency.
    # Returns only products that do not trigger the 'Expected X, got Y' error.

    # CMR (Common Metadata Repository) metadata refers to the standardized spatial, temporal, 
    # and descriptive information used by
    # NASA s Earth Observing System Data and Information System (EOSDIS) 
    # to index, discover, and manage Earth science datasets.

    products_selected = []
    broken_count = 0

    print(f"Validating {len(products_input)} products...")

    for p in products_input:
        try:
            # We filter for IW3 here to ensure geometric consistency 
            # while we are already looping through the data

            # Triggering .stack() forces asf_search to validate the CMR count
            p.stack()
            products_selected.append(p)
        except Exception:
            # If the CMR error occurs, we simply don't add it to products_selected
            broken_count += 1
            continue
            
    print(f"Validation Complete.")
    print(f"Selected: {len(products_selected)} | Excluded (Broken): {broken_count}")
    
    return products_selected

# --- Usage ---
# ProductsSelected = filter_healthy_products(ProductsKept)

# %%
def day_of_year(date):  # function to calculate the day of the year
    # print(f"date is {date}")
    # print(f'type of date is {type(date)}')
    if isinstance(date, datetime):
        doy = date - datetime(date.year, 1, 1, tzinfo=date.tzinfo) + timedelta(days=1)
    elif isinstance(date, str):
        date1 = parse_date(date)
        doy = date1 - datetime(date1.year, 1, 1, tzinfo=date1.tzinfo) + timedelta(days=1)
        
    return doy.days

# %%
def most_frequent_item(lst): # from chatGPT
    if not lst:
        return None  # handle empty list
    
    counts = {}
    max_count = 0
    most_frequent = None

    for item in lst:
        counts[item] = counts.get(item, 0) + 1
        if counts[item] > max_count:
            max_count = counts[item]
            most_frequent = item

    return most_frequent

# # Example
# data = ["apple", "banana", "apple", "orange", "banana", "apple"]
# print(most_frequent_item(data))  # Output: "apple"


def find_zip_files(directory): # function to list zip files after downloading
    # Compile the regex pattern to match .zip files
    pattern = re.compile(r'.*\.zip$')

    # List all files in the directory
    all_files = os.listdir(directory)

    # Filter and return files that match the pattern
    zip_files = [f for f in all_files if pattern.match(f)]
    return zip_files



def load_pairs_csv(filepath):
    # Read a structured pairs CSV file into a structured NumPy array or a 1D array of strings.
    # Handles both full metadata tables (header row + typed columns) and simple
    # single-column pair lists.
    with open(filepath, "r", encoding="utf-8") as f:
        first_line = f.readline().strip()

    # Case 1: Simple 1D pair list (no comma header)
    if "," not in first_line:
        return np.loadtxt(filepath, dtype=str)

    # Case 2: Full structured array table with header
    headers = [h.strip() for h in first_line.split(",")]

    # Map column headers to appropriate NumPy field dtypes
    dtype_dict = {
        "date12": "U17",
        "date1": "U25",
        "date2": "U25",
        "DtDays": "f8",
        "DBperp": "f8",
        "sceneName0": "U50",
        "sceneName": "U50",
    }

    # Fallback to string ('U50') for unrecognized column names
    field_dtypes = [(col, dtype_dict.get(col, "U50")) for col in headers]

    return np.genfromtxt(
        filepath,
        delimiter=",",
        skip_header=1,
        dtype=np.dtype(field_dtypes),
        encoding="utf-8",
        autostrip=True,
    )


def get_remaining_credits_direct(
    username: str = None, password: str = None, session: requests.Session = None
) -> int:
    # Checks remaining HyP3 credits directly from https://hyp3-api.asf.alaska.edu/user.

    # Args:
    #     username: NASA Earthdata username (required if session not provided).
    #     password: NASA Earthdata password (required if session not provided).
    #     session: Pre-authenticated requests.Session object (optional).

    # Returns:
    #     int: Remaining credit count (>= 0), or -1 if the request/auth failed.
    # 
    url = "https://hyp3-api.asf.alaska.edu/user"

    try:
        # Use existing session or make an authenticated GET request
        if session:
            response = session.get(url, timeout=100)
        elif username and password:
            response = requests.get(
                url, auth=HTTPBasicAuth(username, password), timeout=10
            )
        else:
            print("Error: Credentials or an active session must be provided.")
            return -1

        # Check HTTP status
        response.raise_for_status()

        # Parse JSON payload
        data = response.json()
        credits_remaining = data.get("remaining_credits", None)

        if credits_remaining is None:
            print(
                "Warning: 'remaining_credits' key not found in API response."
            )
            return -1

        return int(credits_remaining)

    except requests.exceptions.HTTPError as e:
        status_code = getattr(e.response, "status_code", None)
        if status_code in [401, 403]:
            print(f"Auth Error ({status_code}): Invalid Earthdata credentials.")
        else:
            print(f"HTTP Error querying HyP3 user endpoint: {e}")
        return -1
    except Exception as e:
        print(f"Unexpected error checking credits: {e}")
        return -1


# set up directories
if os.path.isdir('/Volumes/feigl/insar'):
    topPath='/Volumes/feigl/insar'
elif os.path.isdir('/data/insar'):
    topPath='/data/insar'

# working directory
work_dir = Path(topPath) / site / 'SDK' / aord / project_name
work_dir.mkdir(parents=True, exist_ok=True)
print(f"Changing working directory to {work_dir}")  
os.chdir(work_dir)

data_dir = Path(work_dir) / 'data'
data_dir.mkdir(parents=True, exist_ok=True)
print(f"Data directory is {data_dir}")

get_version()

# %%
# Use your [NASA Earthdata login](https://urs.earthdata.nasa.gov/) 
# to connect to [ASF HyP3](https://hyp3-docs.asf.alaska.edu/).
#hyp3 = sdk.HyP3(prompt=True)
#hyp3 = sdk.HyP3(prompt=False)
#hyp3 =  sdk.HyP3.get_authenticated_session('feigl@wisc.edu')
hyp3 = sdk.HyP3()
#nCredits0 = get_remaining_credits(hyp3)
nCredits0 = get_remaining_credits_direct(session=hyp3.session)
print(f'Number of credits before starting jobs is {nCredits0}')


# %%




if doDebug:
    print("Debug mode is ON. Continuing bravely onward.")
else:
    print("Debug mode is OFF. Continuing bravely onward.")  
    #sys.exit(f"Debug mode is off. Exiting here.")


pairsToSubmit = load_pairs_csv(work_dir / "PAIRS_UNION.csv")

# limit the number of pairs to submit for testing purposes
#pairsToSubmit = pairsToSubmit[0:5]
#pairsToSubmit = pairsToSubmit[6:15]
#pairsToSubmit = pairsToSubmit[16:18]
print(f"number of pairs to submit {len(pairsToSubmit)}")




# %%
## Prepare and submit each batch job on SDK
# #help(sdk.Batch)

hyp3 = sdk.HyP3()
# following fails with "AttributeError: 'HyP3' object has no attribute 'check_credits'"
# nCredits0 = hyp3.check_credits()
# print(f'nCredits0 = {nCredits0}')



# %%


# %%
costs=hyp3.costs()
print(f"costs is of type {type(costs)}")
print(f"{costs}")
for cost in costs:
    print(f"{cost}")
    #     for p in cost:
    #         print(p,end="\n")
    #     print()
# The number of looks drives the resolution and pixel spacing of the output products. 
# Selecting 10x2 looks will yield larger products with 80 m resolution and pixel spacing of 40 m. 
# Selecting 20x4 looks reduces the resolution to 160 m and reduces the size of the products (roughly 1/4 the size of 10x2 look products), with a pixel spacing of 80 m. 
# The default is 20x4 looks.
# 
# Modifying looks does not change the cost!



# %%
jobName=project_name
print(f'Preparing insar burst jobs with name {project_name}')
#looks='20x4'
looks='10x2'
jobs = sdk.Batch()
nJobs=0
nJobsSubmitted=0
# use filtered version
#print(f"number of pairs {len(pairs_df)}")
#for Epoch0, Epoch1 in Pairs:
for sName1, sName2 in zip(pairsToSubmit['sceneName1'], pairsToSubmit['sceneName2']):
    print(f"{sName1},{sName2}")
    nJobs=nJobs+1
    #jobName="%s_job%02d" % (project_name, nJobs)
    # new in hyp3_sdk v7.4.0 API Reference
    #https://hyp3-docs.asf.alaska.edu/using/sdk_api/#hyp3_sdk.HyP3.prepare_insar_isce_multi_burst_job
    print(f"{nJobs:5d} : {sName1} to {sName2}")
    if burstORslc == 'BURST':
        #job=hyp3.prepare_insar_isce_burst_job(sName1, sName2, name=jobName, apply_water_mask=True,looks=looks)

        if doSubmit == True:
            #print(f'type of job variable {type(job)}')
            #print(f'job is {job}')
           
            jobs+=hyp3.submit_insar_isce_burst_job(sName1, sName2, name=jobName, apply_water_mask=True,looks=looks)
            nJobsSubmitted=nJobsSubmitted+1
        else:
            print(f"submit is False. Not submitting this job.")

    elif burstORslc == 'MULTIBURST':     
            #     prepare_insar_isce_multi_burst_job(reference, secondary, name=None, apply_water_mask=False, looks='20x4') classmethod ¶
            # Prepare an InSAR ISCE multi burst job.

            # Parameters:

            # Name	Type	Description	Default
            # reference	list[str]	A list of reference granules (scenes) to use	required
            # secondary	list[str]	A list of secondary granules (scenes) to use	required
            # name	str | None	A name for the job	None
            # apply_water_mask	bool	Sets pixels over coastal waters and large inland waterbodies as invalid for phase unwrapping	False
            # looks	Literal['20x4', '10x2', '5x1']	Number of looks to take in range and azimuth
        # job=prepare_insar_isce_multi_burst_job(sName1, sName2,
        #     name=jobName, 
        #     looks=looks)
        costFor1Job=1
    elif burstORslc == 'SLC':
        job=hyp3.prepare_insar_job(sName1, sName2,
                                name=jobName, 
                                looks=looks, 
                                include_look_vectors=True, 
                                include_inc_map=True, 
                                include_dem=True, 
                                include_wrapped_phase=True, 
                                apply_water_mask=False,
                                include_displacement_maps=True, 
                                phase_filter_parameter=0.6) 
        costFor1Job=15
    else:
        assert False # throw error
    
    


# %%
if doSubmit == True:
    #print(f'submitted nJobs is {nJobs}')
    print(f'nJobsSubmitted is {nJobsSubmitted}')
    print(f'len(jobs) is{len(jobs)}')
    #costEstimate=nJobs*costFor1Job # TODO use cost value from table, type of job and possibly number of looks
    #print(f'costEstimate is {costEstimate}')
else:
    print(f"doSubmit is False.")
    if doRecover == False:
        print(f"doRecover is False. Stopping here.")
        raise Exception


# %%
hyp3 = sdk.HyP3()
print(f"jobs = {jobs}")
jobs = hyp3.watch(jobs)
# nCredits1 = hyp3.check_credits()
# print(f'nCredits1 = {nCredits1}')
# nCreditsUsed=nCredits1-nCredits0
# print(f'nCreditsUsed = {nCreditsUsed}')
# #print(f'costEstimate is {costEstimate}')

# %% [markdown]
#

# %%
if doDownload:
    zipPath=jobs.download_files(location=data_dir, create=True)

# %%
if doUnzip == True:
    print(f"doUnzip is True. data_dir is {data_dir}")

    insar_products = data_dir.glob('*.zip')

    # clean up this mess:
    #   mv `find data -type d -name S1*` data.bad

    for insar_product in insar_products:  
        zip_file = Path(insar_product)

        # Generate target folder name: /path/to/data
        extract_dir = zip_file.parent / zip_file.stem

        # "If the zip path exists, but the unzipped folder is NOT a directory yet"
        if zip_file.is_file() and not extract_dir.is_dir():
            print(f"Extracting {zip_file} to {extract_dir}")
            # Trigger unzip step here
            sdk.util.extract_zipped_product(zip_file, delete=False) 



def main():   # command line arguments here
    parser = argparse.ArgumentParser(description="Script with debug/--no-debug switch.")
    parser.add_argument("--site", dest="site",     default="BRADY", help="name of site as 5-character upper-case word")
    parser.add_argument("--name", dest="project_name", default="mintpy60", help="label for solution")
    parser.add_argument("--aord", dest="aord",     default="ASCENDING", help="flight direction ASCENDING or DESCENDING")
    parser.add_argument("--t0",   dest="dateStr0", default="2020-01-01", help="start date in format YYYY-MM-DD")
    parser.add_argument("--t1",   dest="dateStr1", default="2020-12-31", help="end   date in format YYYY-MM-DD")
 
    debug_group = parser.add_mutually_exclusive_group()
    debug_group.add_argument('--debug', dest='debug', action='store_true', help="Enable debug mode")
    debug_group.add_argument('--no-debug', dest='debug', action='store_false', help="Disable debug mode")
    parser.set_defaults(debug=False)  # Default is --no-debug

    args = parser.parse_args()

    if args.debug:
        print(f"Debug is on")
    else:
        print("Debug mode is OFF")
        
    return

doDebug=True
doSubmit=False
doRecover = False
doDownload = False
doUnzip = False
doWarp = False  
doPlots = False

