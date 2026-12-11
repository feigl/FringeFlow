# %% [markdown]
# ### Select and create InSAR interferograms with ASF Search 
# version 90 2026/11/03 -
# Kurt Feigl 
# 

# %%
"""  

+ cut pairs to area of interest, not overlapIntersect
+ do not omit seasons
+ short time spans only

+ 2025/05/21 make small test case to dododoDebug pyaps
+ 2025/06/06 use UTM zones consistently
    + 2025/06/09 try to generalize
    + 2025/08/31 clean up
    + 2025/12/09 try for LGTDK
    + 2025/12/29 Longer time interval for LGTDK DESCENDING
    + 2026/01/29 SANEM DESCENDING 
    + 2026/01/29 v.3 try to avoid missing metadata from CMR
    + 2026/02/26 first attempt on Necedah National Wildlife Refuge (NNWR1)  
    + 2025/06/06 use UTM zones consistently
    + 2025/06/09 try to generalize
    + 2025/08/31 clean up
    + 2025/12/09 try for LGTDK
    + 2025/12/29 Longer time interval for LGTDK DESCENDING 
    + 2026/02/04 try for Maule, handle southern hemisphere
    + 2026/02/26 try again on SANEM
    * 2026/08/18 finish with SANEM
    * 2026/08/18 test case for SANEM using CSV files
    * 2026/08/18 try on Utah Data Center 
    * 2026/08/19 try on Mesa AZ data center
    * 2026/08/20 LGTDK 
    * 2026/08/29 LGDK deal with issue related to subsets
        RuntimeError: Not enough reliable pixels (minimum of 100). Try the following:
        1) Check the reference pixel and make sure it's not in areas with unwrapping errors
        2) Check the network and make sure it's fully connected without subsets
    * 2026/08/30 SANEM test case 
    * 2026/08/31 incorporate mintpy/network utilities
    * 2026/10/02 continue with SANEM test case - is ASF login issue resolved? yes
    * 2026/10/03 adapted to DIXVA - Dixie Valley, NV, USA
    * 2026/10/04 TODO use routines in /home/feigl/MintPy/src/mintpy/utils/network.py
    * 2026/10/16 fix warping 
    * 2026/10/17 fix warping, use NumPy arrays instead of Pandas DataFrames, vectorize code, and remove unnecessary loops

    generate lists for pairs, including dates, Bperp values, and Doppler centroid values

    def read_baseline_file(baselineFile, exDateList=[]):
    Read bl_list.txt without dates listed in exDateList
    # Date  Bperp    dop0/PRF  dop1/PRF   dop2/PRF      PRF    slcDir
    070106     0.0   0.03      0.0000000  0.00000000000 2155.2 /scratch/KyushuT422F650AlosA/SLC/070106/
    070709  2631.9   0.07      0.0000000  0.00000000000 2155.2 /scratch/KyushuT422F650AlosA/SLC/070709/
    070824  2787.3   0.07      0.0000000  0.00000000000 2155.2 /scratch/KyushuT422F650AlosA/SLC/070824/
  

    date_list, pbase_list, dop_list = read_baseline_file(baseline_file)[0:3]

    Gemini says:
        Why ASF/HyP3 Does Not Surface Doppler MetadataSentinel-1 
        TOPS Steering (Zero-Doppler Geometry):Sentinel-1 IW/EW 
        SLCs are acquired using TOPSAR (Terrain Observation with Progressive Scans), 
        where the beam is steered electronically along-track. 
        Sentinel-1 operational processing maintains the Doppler centroid within a very narrow, 
        strict band (typically within +/- 100 Hz). Negligible Doppler Baselines for InSAR:
        Because Sentinel-1's attitude control is so precise, the relative Doppler centroid difference between interferometric pairs (the Doppler baseline) is almost always near zero and rarely acts as a decorrelation bottleneck—unlike older missions (ERS-1/2 or ENVISAT). Consequently, 
        ASF/HyP3 metadata filters focus on perpendicular baseline Bperp and temporal baseline Dt
    ** Thus set dop0/PRF, dop1/PRF, dop2/PRF to 0.0 in bl_list.txt for Sentinel-1 data.

    
    simulate_coherence(date12_list, baseline_file='bl_list.txt', sensor_name='Env', inc_angle=22.8,
                       decor_time=200.0, coh_resid=0.2, display=False)
                       Output:
                               cohs       - 2D np.array in size of (ifgram_num, pixel_num)
                           Example:
                               date12_list = pnet.get_date12_list('ifgram_list.txt')
                               cohs = simulate_coherences(date12_list, 'bl_list.txt', sensor_name='Tsx')

    


""" 

# %%


# # create an environment with current versions of ASF, HYP3, and MINTPY
# mamba create -n fringeflow -y
# mamba activate fringeflow

# mamba install -c conda-forge asf_search hyp3_sdk

# # install MintPy from source ("editable" mode)
# python -m pip install -e /home/feigl/MintPy

# mamba install pandas ipympl ipython ipykernel -y

# %%
# /data/insar/SANEM/SDK/DESCENDING/mintpy78
# hyp3v78.ipynb

#mamba activate hyp3
# mamba install jupytext -y

# jupytext --to py hyp3v78.ipynb
# nohup mamba run python hyp3v78.py > output.log 2>&1 &

# %%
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
    """
    Return bounding box and UTM limits from site_dims.txt for given 5-character site code.
    Equivalent to MATLAB function by Kurt Feigl (2021/10/18).
    """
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




# %%
def critical_perp_baseline(sensor_name, inc_angle=30, print_msg=False):  # Calculate the critical Perpendicular Baseline for each satellite.
    """Calculate the critical Perpendicular Baseline for each satellite.

    Parameters: sensor_name - str, SAR sensor name
                inc_angle   - float, LOS incidence angle in degrees
    Returns:    bperp_crit  - float, critical perpendicular baseline in meters
                              typical values: LT1      : 26.6 km
                                              TSX      :  8.1 km
                                              ALOS     :  6.3 km
                                              JERS     :  5.7 km
                                              SEN1     : 14.8 km
                                              NISAR_L  : 15.6 km
                                              NISAR_S  :  3.9 km

    
    # updated from mintpy/utils/network.py on 2026/08/31 by Kurt Feigl using Genesis AI
    """
    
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
    """
    Tests each product for CMR metadata consistency.
    Returns only products that do not trigger the 'Expected X, got Y' error.

    CMR (Common Metadata Repository) metadata refers to the standardized spatial, temporal, 
    and descriptive information used by
    NASA’s Earth Observing System Data and Information System (EOSDIS) 
    to index, discover, and manage Earth science datasets.
    """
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


# %%
def get_epsg(file_path): # function to return EPSG code from European Petroleum Survey Group registry
        dataset = gdal.Open(file_path)
        wkt_crs = dataset.GetProjection()
        print(f"{wkt_crs}")


        # Some GeoTIFF WKT strings contain an EPSG authority tag like:
        # AUTHORITY["EPSG","9122"]
        match = re.search(r'AUTHORITY\["EPSG","(\d+)"\]', wkt_crs)

        if match:
                epsg = int(match.group(1))
        else:
                srs = osr.SpatialReference()
                srs.ImportFromWkt(wkt_crs)
                epsg = srs.GetAuthorityCode(None)

                # Optional: Parse it into a spatial reference object
                srs = osr.SpatialReference()
                srs.ImportFromWkt(wkt_crs)

                #wkt = dataset.GetProjection()

                # Try getting the EPSG code
                epsg = srs.GetAuthorityCode(None)

        print(f"epsg: {epsg} wkt_crs {wkt_crs} {file_path}")
               
        return epsg



# %%
def plot_lola(dateStr0,dateStr1,AOIlola,lonCenter,latCenter,work_dir): # function to plot coordinates in longitude, latitude
    # Plot the rectangle
    #plt.figure()
    fig, ax = plt.subplots()
    plt.plot([en[0] for en in AOIlola], [EN[1] for EN in AOIlola], marker='o', linestyle='-')
    plt.plot(lonCenter,latCenter,marker='*',color='magenta',markersize=24)
    #plt.fill([EN[0] for EN in AOIlola], [EN[1] for EN in AOIlola], alpha=0.2, color='blue')
    fig.suptitle(f"{work_dir}")
    plt.title(f"{dateStr0} to {dateStr1}")
    plt.xlabel("Longitude",fontsize=9)
    plt.ylabel("Latitude",fontsize=9)
    plt.grid(True)
    # Format tick labels to show 3 decimal places
    ax.xaxis.set_major_formatter(ticker.FormatStrFormatter('%.2f'))
    ax.yaxis.set_major_formatter(ticker.FormatStrFormatter('%.2f'))
    plt.xticks(fontsize=9)
    plt.yticks(fontsize=9)

    mean_lat = np.radians(np.mean([lola[1] for lola in AOIlola]))
    aspect_ratio = 1 / np.cos(mean_lat)

    ax.set_aspect(aspect_ratio)
    fig.savefig('search1lola.png',dpi=600)
    # Display the plot
    #fig.show()
    plt.show(block=False)
    
    return

# %%
def clip_hyp3_products_to_common_overlap(data_dir: Union[str, Path], overlap: List[float]) -> None:
    """Clip all GeoTIFF files to their common overlap
    
    Args:
        data_dir:
            directory containing the GeoTIFF files to clip
        overlap:
            a list of the upper-left x, upper-left y, lower-right-x, and lower-tight y
            corner coordinates of the common overlap
    Returns: None
    """

    # 2025/06/11 add two more files
    files_for_mintpy = ['_water_mask.tif',
                        '_corr.tif',
                        '_conncomp.tif',
                        '_unw_phase.tif',
                        '_dem.tif',
                        '_lv_theta.tif',
                        '_lv_phi.tif'
                        '_los_rdr', 
                        '_wrapped_phase.tif']

    for extension in files_for_mintpy:

        for file in data_dir.rglob(f'*{extension}'):

            dst_file = file.parent / f'{file.stem}_clipped{file.suffix}'

            gdal.Translate(destName=str(dst_file), srcDS=str(file), projWin=overlap)

# %%
def find_zip_files(directory): # function to list zip files after downloading
    # Compile the regex pattern to match .zip files
    pattern = re.compile(r'.*\.zip$')

    # List all files in the directory
    all_files = os.listdir(directory)

    # Filter and return files that match the pattern
    zip_files = [f for f in all_files if pattern.match(f)]
    return zip_files



# %%
def plot_utm(dateStr0,dateStr1,AOIlola,UTMzone,work_dir,lonCenter,latCenter):   # function to map area of interest - not need

    # Create a projection object for UTM zone (you need to specify the zone)
    #UTMprojectionFunction = Proj(proj="utm", zone=11, ellps="WGS84", south=False)
    if UTMzone < 0:
        southFlag=True
    else:
        southFlag=False 
    UTMprojectionFunction = Proj(proj="utm", zone=abs(UTMzone), ellps="WGS84", south=southFlag)
    print(f"{UTMprojectionFunction}")

    # Convert to CRS and get EPSG code
    crsAOI = CRS.from_proj4(UTMprojectionFunction.srs)
    epsgAOI = crsAOI.to_epsg()
    print(f"for AOI: EPSG code: {epsgAOI} CRS code {crsAOI} ")


    # Project the lat/lon coordinates into UTM
    AOIutm = [UTMprojectionFunction(lon, lat) for lon, lat in AOIlola]
    ENcenter = UTMprojectionFunction(lonCenter, latCenter)

    # define the bounding box
    # larger SANEM
    #epsgAOI=32611 # UTM Zone 11 
    #bBoxAOI = [291074.4825013202, 4480500.202558111, 298595.532410652, 4469090.405787393] 
    # widen eastward to include GPS station GARL
    # Eref =     300196.97
    # Nref =    4476704.85

    #bBoxAOI = [291.E3, 4480.E3, 301.E3, 4470.E3] 
    ulx = np.floor(min([corner[0] for corner in AOIutm]))
    uly = np.ceil(max([corner[1] for corner in AOIutm]))
    lrx = np.ceil(max([corner[0] for corner in AOIutm]))
    lry = np.floor(min([corner[1] for corner in AOIutm]))
    bBoxAOI=[ulx, uly, lrx, lry]

    print(f"bBoxAOI is {bBoxAOI}")

    # Plot the UTM rectangle
    #plt.figure()
    fig, ax = plt.subplots()
    plt.plot([EN[0]/1000. for EN in AOIutm], [EN[1]/1000. for EN in AOIutm], marker='o', linestyle='-',label='AOI')
    plt.fill([EN[0]/1000. for EN in AOIutm], [EN[1]/1000. for EN in AOIutm], alpha=0.2, color='blue')
    print(f"Ecenter {ENcenter[0]/1000.} [km]")
    print(f"Ncenter {ENcenter[1]/1000.} [km]")
    plt.plot(ENcenter[0]/1000., ENcenter[1]/1000, marker='*', color='magenta',linestyle=None)
    plt.suptitle(f"{work_dir} \n {dateStr0} to {dateStr1}", fontsize=9)
    plt.title(f"EPSG code: {epsgAOI} \n CRS code {crsAOI}", fontsize=9)
    plt.xlabel("UTM Easting [km]")
    plt.ylabel("UTM Northing [km]")
    # Format tick labels to show 0 decimal places
    ax.xaxis.set_major_formatter(ticker.FormatStrFormatter('%.0f'))
    ax.yaxis.set_major_formatter(ticker.FormatStrFormatter('%.0f'))
    plt.grid(False)
    ax.set_aspect('equal', 'box')
    # Place legend outside to the upper right
    ax.legend(loc='upper left', bbox_to_anchor=(1.05, 1), borderaxespad=0.)
    plt.tight_layout()  # Adjust layout to prevent clipping

    # save the plot, then show it
    plt.savefig('search1utm.png',dpi=600)
    plt.show(block=False)
    
    return [AOIutm,bBoxAOI,epsgAOI,UTMprojectionFunction]

# %%
def make_pair_array(date12List,epochs_arr):
    """Compute pair attributes and return a structured array with date12, date0, date1, DtDays, DBperp, sceneName"""
    

    dtype = [
        ("date12", "U17"),
        ("date1", "U25"),
        ("date2", "U25"),
        ("DtDays", "f4"),
        ("DBperp", "f4"),
        ("sceneName1", "U255"),
        ("sceneName2", "U255"),
    ]

    pair_records = []
    for pair in date12List:
        pair_str = pair.decode("utf-8") if isinstance(pair, bytes) else str(pair)
        d0_str, d1_str = pair_str.split("_")

        i1 = np.flatnonzero(epochs_arr["YYYYMMDD"] == d0_str)[0]
        i2 = np.flatnonzero(epochs_arr["YYYYMMDD"] == d1_str)[0]

        t1 = datetime.fromisoformat(epochs_arr['startTime [ISO]'][i1])
        t2 = datetime.fromisoformat(epochs_arr['startTime [ISO]'][i2])

        DtDays = float((t2 - t1).days)
        DBperp = float(epochs_arr['Bperp [m]'][i2] - epochs_arr['Bperp [m]'][i1])

        pair_records.append((pair_str, d0_str, d1_str, DtDays, DBperp, epochs_arr['sceneName'][i1], epochs_arr['sceneName'][i2]))

    return np.array(pair_records, dtype=dtype)

# %%
def save_pairs_csv(pairs_struct_array, csv_path):
    """Save the structured pair array to a CSV file."""
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    with open(csv_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(pairs_struct_array.dtype.names)
        for row in pairs_struct_array:
            writer.writerow(list(row))

    print(f"Saved pair table to: {csv_path}")

# %%
def load_pairs_csv(filepath):
    """Read a structured pairs CSV file into a structured NumPy array or a 1D array of strings.

    Handles both full metadata tables (header row + typed columns) and simple
    single-column pair lists.
    """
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

# %%
def get_common_overlap_union(fileList: List[Union[str, Path]]) -> List[float]:
    """Get the common overlap of  a list of GeoTIFF files

    Arg:
        fileList: a list of GeoTIFF files

    Returns:
         [ulx, uly, lrx, lry], the upper-left x, upper-left y, lower-right x, and lower-right y
         corner coordinates of the common overlap
         
         from https://github.com/ASFHyP3/hyp3-docs/blob/main/docs/tutorials/hyp3_isce2_burst_stack_for_ts_analysis.ipynb
         
         # updated 2025/05/17
    """

    gdal.UseExceptions()

    #print(f"fileList is {fileList}")
    
    # for dem in fileList[0]:
    #     info = gdal.Info(str(dem), format='json') 
    #     #print(f"dem is {dem} info is {info}")
    #     #'coordinateSystem': {'wkt': 'PROJCRS["WGS 84 / UTM zone 10N",\n
    #     print(f" {info['coordinateSystem']['wkt']}")
    #     #print(f" {info['coordinateSystem']['wkt']['PROJCRS']}")

    corners = [gdal.Info(str(dem), format='json')['cornerCoordinates'] for dem in fileList]
    
    ulx = min(corner['upperLeft'][0] for corner in corners)
    uly = max(corner['upperLeft'][1] for corner in corners)
    lrx = max(corner['lowerRight'][0] for corner in corners)
    lry = min(corner['lowerRight'][1] for corner in corners)
    
    
    print(f"{[ulx, uly, lrx, lry]}")
    
         
    return [ulx, uly, lrx, lry]


# %%
def get_remaining_credits_direct(
    username: str = None, password: str = None, session: requests.Session = None
) -> int:
    """Checks remaining HyP3 credits directly from https://hyp3-api.asf.alaska.edu/user.

    Args:
        username: NASA Earthdata username (required if session not provided).
        password: NASA Earthdata password (required if session not provided).
        session: Pre-authenticated requests.Session object (optional).

    Returns:
        int: Remaining credit count (>= 0), or -1 if the request/auth failed.
    """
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

# %%
# Main logic here
#
# ## set main controlling parameters here
# works
# project_name = 'mintpy63'
# site = 'BRADY'
# aord = asf.FLIGHT_DIRECTION.DESCENDING

# 20251210 works because it picks only one subswath
# project_name = 'mintpy68'
# site = 'LGTDK'
# aord = asf.FLIGHT_DIRECTION.DESCENDING
# dateStr0='2024-03-01'
# dateStr1='2025-11-30'



# # 20260129 fails because of CMR error
# project_name = 'mintpy69'
# site = 'SANEM'
# aord = asf.FLIGHT_DIRECTION.DESCENDING

# 20260207
# project_name = 'mintpy72'
# site = 'MAULE'
# aord = asf.FLIGHT_DIRECTION.DESCENDING

# # # 20260626
# project_name = 'mintpy79'
# site = 'SANEM'
# burstORslc = 'BURST'
# dateStr0='2026-01-01'
# dateStr1='2026-07-30'

# # # 20260626
# project_name = 'mintpy80'
# site = 'UTGDC'  # Utah Data Center (UTGDC)
# burstORslc = 'BURST'
# dateStr0='2025-01-01'
# dateStr1='2026-07-30'
# aord = asf.FLIGHT_DIRECTION.DESCENDING

# project_name = 'mintpy82'
# site = 'MESAZ'  # Mesa AZ Data Center (MESAZ)
# burstORslc = 'BURST'
# dateStr0='2025-01-01'
# dateStr1='2026-07-30'
# aord = asf.FLIGHT_DIRECTION.ASCENDING


# project_name = 'mintpy83'
# site = 'LGTDK'  # Lightning Dock
# burstORslc = 'BURST'
# dateStr0='2022-01-01'
# dateStr1='2026-07-30'
# aord = asf.FLIGHT_DIRECTION.ASCENDING

# # 20260830 test case
# project_name = 'mintpy84'
# site = 'SANEM'
# burstORslc = 'BURST'
# dateStr0='2026-01-01'
# dateStr1='2026-07-30'
# aord = asf.FLIGHT_DIRECTION.DESCENDING


# 
# project_name = 'mintpy86'
# site = 'DIXVA'
# burstORslc = 'BURST'
# dateStr0='2018-01-01'
# dateStr1='2024-12-31'
# aord = asf.FLIGHT_DIRECTION.ASCENDING

project_name = 'mintpy92'
site = 'MAULE'
burstORslc = 'BURST'
dateStr0='2024-01-01'
dateStr1='2025-08-01'
aord = asf.FLIGHT_DIRECTION.DESCENDING

# 
# 
# all dates 
doy1=1
doy2=365
season = [doy1,doy2]  # ignored in search for epochs, retained in search for pairs

doDebug=True
doSubmit=True
doRecover = True
doDownload = True   
doUnzip = True  
doWarp = True
doPlots = True


# time span in days
minDt, maxDt = 200, 400      # days
# max perpendicular baseline in meters
maxBperp = 10 # meters

## exclude January and February
#doy1 = day_of_year(parse_date('2023-03-01'))
#doy2 = day_of_year(parse_date('2023-12-31'))
# take Summer only
# doy1 = day_of_year(parse_date('2023-06-01'))
# doy2 = day_of_year(parse_date('2023-08-31'))
season = [doy1,doy2]
# print(f"season is {season}")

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




# %%
# get site dimensions
LIMITS=get_site_dims(site)
print(f"{LIMITS}")
print(f"{LIMITS['lonMin']:12.8f}")
print(f"{LIMITS['UTMzone']}") 
UTMzone=LIMITS['UTMzone']
lonMin=LIMITS['lonMin'] 
lonMax=LIMITS['lonMax'] 
latMin=LIMITS['latMin'] 
latMax=LIMITS['latMax']
if site == 'DCAMP':
    # The DAC is expanded to encompass GVR (78 km2) 
    # -118.3591409949927,38.81917034951293,0 -118.2245378112751,38.82065893511532,0 -118.2251891413302,38.88085324203438,0 -118.3605156707135,38.87935480699949,0 -118.3591409949927,38.81917034951293,0 
    # corner	lon	lat	ground
    # SW	-118.35914099	38.81917035	0
    # B	    -118.22453781	38.82065894	0
    # NE	-118.22518914	38.88085324	0
    # D	    -118.36051567	38.87935481	0
    # mean	-118.29234590	38.85000933	0
    latMin=38.81917035
    latMax=38.88085324
    lonMin=-118.36051567
    lonMax=-118.22453781
    UTMzone=11 # 11 S verified by Google Earth
elif site == 'SANEM':
    # original AOI
    #  grep -A3 sanem ~/siteinfo/site_dims.txt  
    # sanem:
    # -R-119.46/-119.375/40.348/40.449
    # -R291074.48226/298595.53221/4469090.38971/4480500.18609
    # 11
    # latMin=40.348
    # latMax=40.449
    # lonMin=-119.46
    # lonMax=-119.375 
    
    # larger AOI from /Users/feigl/siteinfo/sanem/AOIforSANEM2025.kml  
    # -119.5086551479411,40.3051742449493,0
    # -119.3250213982107,40.30569311996287,0
    # -119.3270788642407,40.50172708513533,0
    # -119.5083119649335,40.5004502253031,0
    # -119.5086551479411,40.3051742449493,0
    latMin=40.30517424494930
    latMax=40.50172708513533
    lonMin=-119.5086551479411
    lonMax=-119.3250213982107
    UTMzone=11      # 2025/06/05  verified by Google Earth
elif site == 'DIXVA':
    # Dixie Valley
    latMin = 39.966639 - 0.11
    latMax = 39.966639 + 0.11
    lonMin = -117.855696 - 0.11
    lonMax = -117.855696 + 0.11
    UTMzone=11      # 2026/10/02  verified by Google Earth
elif site == 'MCGIN':
    UTMzone=11 # 11 S verified by Google Earth
    assert False
elif site == 'BRADY':
    LIMITS=get_site_dims(site)
    UTMzone=LIMITS['UTMzone']
    lonMin=LIMITS['lonMin'] 
    lonMax=LIMITS['lonMax'] 
    latMin=LIMITS['latMin'] 
    latMax=LIMITS['latMax']
    # # expand by 10 km - fails
    # lonMin=LIMITS['lonMin'] - 10/111.
    # lonMax=LIMITS['lonMax'] + 10/111.
    # latMin=LIMITS['latMin'] - 10/111.
    # latMax=LIMITS['latMax'] + 10/111.
    #print(f"{LIMITS['lonMin']:12.8f}")

elif site == 'MAULE':
    # -R-70.65669/-70.43079/-36.17219/-35.97105
    # -R351000/371000/5996000/6018000
    # -19
    #UTMzone=LIMITS['UTMzone']
    UTMzone= -19 #'19S'
    LIMITS=get_site_dims(site)
elif site == 'NNWR1': ### Necedah National Wildlife Refuge (NNWR1) 
    LIMITS=get_site_dims(site)  
    # Jillian Lukez <lukez@wisc.edu>Sent: Monday, February 23, 2026 11:14 AMnnwr1
    #Here are the coordinates for a box that is approximately 20 x 20 km. 
    #NW: 44°14'56.97"N 90°18'49.46"W
    #NE: 44°14'56.97"N 90°04'40.72"W
    #SW: 44°04'10.56"N 90°18'49.46"W
    #SE: 44°04'10.56"N 90°04'40.72"W

    # NW: 44°14'56.97"N 90°18'49.46"W
    # NE: 44°14'56.97"N 90°04'40.72"W
    # SW: 44°04'10.56"N 90°18'49.46"W
    # SE: 44°04'10.56"N 90°04'40.72"W
    latMin=  44.05
    latMax=  44.25
    lonMin= -90.30
    lonMax= -90.06
    UTMzone = 15 # '15T'
    dateStr0='2024-09-01T00:00:00Z'
    dateStr1='2025-12-31T23:59:59Z'
elif site == 'UTGDC': # Utah Data Center (UTGDC)
    latC=40.4283
    lonC=-111.9325
    latMin=latC-0.1
    latMax=latC+0.1
    lonMin=lonC-0.1 
    lonMax=lonC+0.1
    UTMzone=12 # '12T'
elif site == 'MESAZ': # Mesa AZ Data Center (MESAZ)
    latC=33.3481	
    lonC=-111.636
    latMin=latC-0.1
    latMax=latC+0.1
    lonMin=lonC-0.1 
    lonMax=lonC+0.1
    UTMzone=12 # '12S'
elif site == 'LGTDK':
    # Lightning Dock, NM
    latMin=31.93034729129026
    latMax=32.33641576216494
    lonMin=-109.2262443811419
    lonMax=-108.4330090487547 
    UTMzone=12     # zone 12S 2025/08/27  verified by Google Earth    
else:
    raise Exception(f"unknown site {site}")
  
print(f"UTMzone is {UTMzone}")   
lonCenter=(lonMin + lonMax)/2
latCenter=(latMin + latMax)/2
# format is intersectsWith='POINT(-119.543 37.925)'
centerAOIWKT=f'POINT({lonCenter} {latCenter})'
print(f"centerAOIWKT is {centerAOIWKT}")

# Define the four corners
AOIlola = [
    [lonMin, latMin],  # Bottom-left corner
    [lonMax, latMin],  # Bottom-right corner
    [lonMax, latMax],  # Top-right corner
    [lonMin, latMax],  # Top-left corner
    [lonMin, latMin]   # Close the loop by returning to bottom-left
]

# make plots
plot_lola(dateStr0,dateStr1,AOIlola,lonCenter,latCenter,work_dir)
AOIutm,bBoxAOI,epsgAOI,UTMprojectionFunction = plot_utm(dateStr0,dateStr1,AOIlola,UTMzone,work_dir,lonCenter,latCenter)


if doDebug:
    print("Debug mode is ON. Continuing bravely onward.")
else:
    print("Debug mode is OFF. Continuing bravely onward.")  
    #sys.exit(f"Debug mode is off. Exiting here.")

# %%
print(f"timeout is now {asf.constants.INTERNAL.CMR_TIMEOUT} seconds")
asf.constants.INTERNAL.CMR_TIMEOUT=120
print(f"timeout is now {asf.constants.INTERNAL.CMR_TIMEOUT}: seconds")

if burstORslc == 'BURST':
    processingLevel=asf.PRODUCT_TYPE.BURST
# elif burstORslc == 'MULTIBURST':
#     processingLevel=asf.PRODUCT_TYPE.BURST
elif burstORslc == 'SLC':
    processingLevel=asf.PRODUCT_TYPE.SLC
else:
    assert False # throw an error
    
# ProductsFound = asf.geo_search(
#         platform=asf.PLATFORM.SENTINEL1,
#         intersectsWith=centerAOIWKT,
#         start=dateStr0,
#         end  =dateStr1,        
#         processingLevel=processingLevel,
#         polarization=asf.POLARIZATION.VV, 
#         beamMode=asf.BEAMMODE.IW,
#         flightDirection=aord
#         )
    
# 2026/02/26 learned the hard way that key words have changed
ProductsFound  = asf.search(
    dataset='SLC-BURST',
    intersectsWith=centerAOIWKT,
    beamMode=asf.BEAMMODE.IW,
    polarization='VV',
    start=dateStr0,
    end=dateStr1,
    flightDirection=aord
)

nProducts=len(ProductsFound)
print(f'nProducts = {nProducts}')
if nProducts <= 0:
    print(f"ERROR: no products found")
    raise Exception

# %%
## Map coordinates in longitude and latitude
#print(f'{AOIlola}')
#print(f'{coordinates}')
plt.figure()
plt.plot([point[0] for point in AOIlola], [point[1] for point in AOIlola], marker='o', linestyle='-')
plt.fill([point[0] for point in AOIlola], [point[1] for point in AOIlola], alpha=0.2, color='blue')
plt.plot(lonCenter,latCenter,marker='*',color='magenta',markersize=12)

# plot the coordinates for each scene
# TODO add legend
for product in ProductsFound: 
    coordsLOLA=product.geometry['coordinates']   
    plt.plot([point[0] for point in coordsLOLA[0]], [point[1] for point in coordsLOLA[0]], marker='+', linestyle='-', label=product.properties['fileName'])
    #plt.legend(
    #     loc='upper left',
    #     bbox_to_anchor=(1.05, 1),
    #     borderaxespad=0.0,
    #     fontsize=7ls
    # )
    plt.tight_layout()


plt.suptitle(f"{work_dir}")
plt.title(f"{dateStr0} to {dateStr1}")
plt.xlabel("Longitude")
plt.ylabel("Latitude")
# Format tick labels to show 3 decimal places
#plt.gca().xaxis.set_major_formatter(ticker.FormatStrFormatter('%.3f'))
#plt.gca().yaxis.set_major_formatter(ticker.FormatStrFormatter('%.3f'))
plt.grid(False)
# save the plot, then show it
plt.savefig('map_lola.png',dpi=600)
plt.show()

# %%
# map coverage in UTM and filter based on intersection 
# Project the lat/lon coordinates into UTM
AOIutm = [UTMprojectionFunction(lon, lat) for lon, lat in AOIlola]
Ecenter, Ncenter =  UTMprojectionFunction(lonCenter, latCenter)

# make polygon
AOIpolygon = shapely.Polygon(AOIutm)
AOIarea = AOIpolygon.area
print(f"AOI has area of {AOIarea/1.E6:.0f} [km^2]")


fig, ax = plt.subplots()
plt.plot([point[0]/1000 for point in AOIutm], [point[1]/1000 for point in AOIutm], marker='o', linestyle='-')
plt.fill([point[0]/1000 for point in AOIutm], [point[1]/1000 for point in AOIutm], alpha=0.2, color='blue',label='AOI')
plt.plot(Ecenter/1000,Ncenter/1000,marker='*',color='magenta',markersize=12,label='AOI center')

nKeep=0
nSkip=0

ProductsKept = empty_object = type(ProductsFound)()
for product in ProductsFound:           
    #print(f"{product.properties['sceneName']}")  
    coordsLOLA=product.geometry['coordinates']
    coordsUTM=[UTMprojectionFunction(lola[0],lola[1]) for lola in coordsLOLA[0]]
    polygon1 = shapely.Polygon(coordsUTM)
    
    # find intersection and its area
    overlap=shapely.intersection(polygon1,AOIpolygon)
    area1=overlap.area
    print(f"{product.properties['sceneName']} overlaps AOI with area of {area1/1.E6:.0f} [km^2]")
    
    # keep if burst covers more than half of AOI
    if area1/AOIarea >= 0.4:
        nKeep=nKeep+1
        ProductsKept.append(product)
    else:
        nSkip=nSkip+1
        
    # plot the coordinates for this scene
    plt.plot([point[0]/1000 for point in coordsUTM], [point[1]/1000 for point in coordsUTM], marker='+', linestyle='-')
    ax.set_aspect('equal', 'box')

# #plt.title(f"{granule.properties['sceneName']}")
plt.suptitle(f"{work_dir}")
plt.title(f"{dateStr0} to {dateStr1} nKeep = {nKeep} nSkip = {nSkip}")
plt.xlabel("UTM Easting [km]")
plt.ylabel("UTM Northing [km]")
plt.grid(True)
plt.savefig('search_utm2.png')
# Display the plot
plt.show()

print(f"Number of products found is {len(ProductsFound)}")
print(f"Number of products kept  is {len(ProductsKept)}")
print(f"nKeep  is                   {nKeep}")


# %%
print(f'asf.constants.INTERNAL.CMR_TIMEOUT is {asf.constants.INTERNAL.CMR_TIMEOUT} seconds')
asf.constants.INTERNAL.CMR_TIMEOUT=120
print(f'asf.constants.INTERNAL.CMR_TIMEOUT is {asf.constants.INTERNAL.CMR_TIMEOUT} seconds')

# make a stack of epochs
print(f"number of products is {len(ProductsKept)}")
# This will make a stack of ALL possible pairs that use last epoch as reference
EpochsAll = asf.baseline_search.stack_from_product(ProductsKept[-1])
# print(f"{StackAll.Properties.values}")

#ProductsCleaned= filter_healthy_products(ProductsKept)
                                                            
nStackAll = len(EpochsAll)
print(f"nStackAll is {nStackAll}")


# trim list of epochs
#t0 = parse_date(dateStr0)# + ' 00:00:00Z')
t0 = parse_date(dateStr0 + 'T00:00:00Z')
print(f"t0 is {t0}")
t1 = parse_date(dateStr1 + 'T23:59:59Z')
print(f"t1 is {t1}")

EpochsSub=empty_object=type(EpochsAll)()
for Epoch0 in EpochsAll:
    #print(f"baseline is {baseline}")
    #print(f"startTime is {Epoch0.properties['startTime']}")
    #print(f"stopTime  is {Epoch0.properties['stopTime']}")
    if ((parse_date(Epoch0.properties['startTime']) >= t0) 
        and (parse_date(Epoch0.properties['stopTime']) <= t1) 
        and Epoch0.properties['perpendicularBaseline'] != None):
        EpochsSub.append(Epoch0)
    
nStackSub=len(EpochsSub)
print(f"nStackSub is {nStackSub}")




# %%
def plot_graph_pairs(pairs_arr, epochs_arr, title='pairs_graph', work_dir=".", savePDF=False):
    """Plot the baseline graph network and return (fig, ax) with a summary subtitle."""
    
    """Plot the baseline graph network and return (fig, ax)."""
    fig, ax = plt.subplots(figsize=(10, 6))


    # Call plot_network directly via the imported plot module
    plot.plot_network(
        ax=ax,
        date12List=pairs_arr["date12"].tolist(),
        dateList=epochs_arr["YYYYMMDD"].tolist(),
        pbaseList=epochs_arr["Bperp [m]"].tolist(),
        p_dict={},
        date12List_drop=[],
        print_msg=True,
    )

    title=f"{title} {len(epochs_arr['YYYYMMDD'].tolist())} pairs from {min(epochs_arr['YYYYMMDD'].tolist())} to {max(epochs_arr['YYYYMMDD'].tolist())}"
    ax.set_title(title)

    if savePDF:
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        file_name = f"{title.replace(' ', '_')}.pdf"
        out_pdf_path = work_dir / file_name
        fig.savefig(out_pdf_path, dpi=600, bbox_inches="tight", format="pdf")
        print(f"Saved network plot to: {out_pdf_path}")

    plt.show();

    return fig, ax

# %%
# # make nicely formatted table of epochs using structured NumPy array and save to CSV and text file

# 1. Collect structured records using a NumPy structured dtype



dtype = [
    ("YYYYMMDD", "U8"),
    ("Dt [days]", "i8"),
    ("Bperp [m]", "f8"),
    ("startTime [ISO]", "U30"),
    ("sceneName", "U60"),
    ("fullBurstID", "U30"),
]

epochs = []
for Epoch0 in EpochsSub:
    #print(f"{Epoch0.properties}")
    # Convert ISO 8601 strings to YYYYMMDD string format, stripping time zone information
    yyyymmdd = parse_date(Epoch0.properties["startTime"]).strftime("%Y%m%d").split("+")[0]


    epochs.append(
        (   yyyymmdd,
            Epoch0.properties["temporalBaseline"],
            Epoch0.properties["perpendicularBaseline"],
            Epoch0.properties["startTime"],   
            Epoch0.properties["sceneName"],
            Epoch0.properties["burst"]["fullBurstID"],
        )
    )

# Convert to structured NumPy array
epochs_arr = np.array(epochs, dtype=dtype)

# Unpack 1D structured array shape cleanly
nEpochs = len(epochs_arr)
nEpochColumns = len(epochs_arr.dtype.names)

print(f"epochs_arr shape: {nEpochs} rows by {nEpochColumns} columns")

# Build the 
#epochBperps = np.array([float(Epoch.properties.get('perpendicularBaseline', 0.0)) for Epoch in EpochsSub], dtype=float)

if len(EpochsSub ) == nEpochs:
    print(f"Number of epochs: {nEpochs}")
    print(f"from {min(epochs_arr['YYYYMMDD'])} to {max(epochs_arr['YYYYMMDD'])} ISO {min(epochs_arr['startTime [ISO]'])} to {max(epochs_arr['startTime [ISO]'])}")
    print(f"Bperp ranging from {min(epochs_arr['Bperp [m]'])} m to {max(epochs_arr['Bperp [m]'])} m")
    
else:
    raise ValueError(f"Number of epochs {len(epochs_arr)} and perpendicular baselines {len(epochBperps)} do not match")


# 2. Save to CSV and TXT 
csv_path = work_dir / "epochs.csv"
txt_path = work_dir / "epochs.txt"
np.savetxt(
    csv_path,
    epochs_arr,
    fmt="%s,%d,%.1f,%s,%s,%s",
    header="YYYYMMDD,Dt [days],Bperp [m],StartTime [ISO],sceneName,fullBurstID",
    comments="",
)
print(f"Wrote {len(epochs_arr)} epochs to {csv_path}")

# 3. Write nicely formatted text table using custom string formatters
header_str = (
    f"{'YYYYMMDD':<8}  {'Dt [days]':>6}  {'Bperp [m]':>10}  "
    f"{'sceneName':<45}  {'fullBurstID':<10}\n"
)

with open(txt_path, "w") as f:
    f.write(header_str)
    for row in epochs_arr:
        f.write(
            f"{row['YYYYMMDD']:<8}  "
            f"{row['Dt [days]']:6d}  "
            f"{row['Bperp [m]']:>10.1f}  "
            f"{row['sceneName']:<45}  "
            f"{row['fullBurstID']:<10}\n"
        )

print(f"Wrote {len(epochs_arr)} epochs to {txt_path}")


# %%
dates12ALL2 = network.select_pairs_all(date_list=epochs_arr['YYYYMMDD'].tolist(), date_format='YYYYMMDD')

for epoch in epochs_arr:
    #print(f"{epoch}")

    for field_name in epoch.dtype.names:
        print(f"{field_name}: {epoch[field_name]}")
# for date12 in dates12ALL2:
#     print(f"{date12}")
pairsALL2 = make_pair_array(dates12ALL2, epochs_arr)

save_pairs_csv(pairsALL2, work_dir / "PAIRS_ALL2.csv")

    
fig, ax =plot_graph_pairs(pairs_arr=pairsALL2, epochs_arr=epochs_arr, title=f"PAIRS_ALL2", work_dir=work_dir, savePDF=True)

# %%
#Find pairs in minimum spanning tree (MST) 

dates12MST = network.select_pairs_mst(date_list=epochs_arr['YYYYMMDD'].tolist(), pbase_list=epochs_arr['Bperp [m]'], date_format='YYYYMMDD')
if doDebug:
    for pair in dates12MST:
        print(f"{pair}")

pairsMST = make_pair_array(dates12MST, epochs_arr)

save_pairs_csv(pairsMST, work_dir / "PAIRS_MST.csv")

fig, ax =plot_graph_pairs(pairs_arr=pairsMST, epochs_arr=epochs_arr, title=f"PAIRS_MST", work_dir=work_dir, savePDF=True)

# %%


# %%
# filter pairs based on criteria

if doDebug:
    print(f"Filtering pairs with minDt={minDt}, maxDt={maxDt}, maxBperp={maxBperp}")
    print(f"Number of pairs before filtering: {len(pairsALL2)}")

    for pair in pairsALL2:
        for field_name in pair.dtype.names:
            print(f"{field_name}: {pair[field_name]}")
        print(f"{pair['date12']} {pair['date1']} {pair['date2']} {pair['DBperp']:10.1f}m {pair['DtDays']:5.0f}days : {pair['sceneName1']}, {pair['sceneName2']}")

pairsFiltered = pairsALL2[(pairsALL2['DtDays'] <= maxDt) & (pairsALL2["DtDays"] > minDt) & (np.abs(pairsALL2["DBperp"]) < maxBperp)]
if doDebug:
    for pair in pairsFiltered:
        print(f"{pair['date12']} {pair['date1']} {pair['date2']} {pair['DBperp']:10.1f}m {pair['DtDays']:5.0f}days : {pair['sceneName1']}, {pair['sceneName2']}")

print(f"number of pairs nPairsFiltered = {len(pairsFiltered)}")
print(f"{min(pairsFiltered['DtDays'])} <= dt <= {max(pairsFiltered['DtDays'])} days")
print(f"{min(pairsFiltered['DBperp'])} <= dBperp <= {max(pairsFiltered['DBperp'])} m")
save_pairs_csv(pairsFiltered, work_dir / "PAIRS_FILTERED.csv")

plot_graph_pairs(pairs_arr=pairsFiltered, epochs_arr=epochs_arr, title=f"PAIRS_FILTERED", work_dir=work_dir, savePDF=True)

# %%
#  form union of filtered and MST pairs using numpy arrays rather than pandas
pairsUnion = np.unique(np.concatenate([pairsFiltered, pairsMST]))

save_pairs_csv(pairsUnion, work_dir / "PAIRS_UNION.csv")

plot_graph_pairs(pairs_arr=pairsUnion, epochs_arr=epochs_arr, title=f"PAIRS_UNION", work_dir=work_dir, savePDF=True)

# %%






# %%
# # Filter structured array where absolute perpendicular baseline is less than maxBperp
# pairsFiltered = pairsALL2[np.abs(pairsALL2["DBperp"]) < maxBperp]

# pairsFiltered = pairsFiltered[pairsFiltered["DtDays"] <= maxDt]

# pairsFiltered = pairsFiltered[pairsFiltered["DtDays"] > minDt]

# save_pairs_csv(pairsFiltered, work_dir / "pairsFiltered.csv")

# fig, ax =plot_graph(dateList=epochDatesYYYYMMDD, pbaseList=epochBperps, date12List=pairsFiltered['date12'], 
#                     title=f"Pairs filtered with Bperp < {maxBperp} and DtDays in [{minDt}, {maxDt}]", 
#                     work_dir=work_dir, savePDF=True)



# %%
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









# %%
# from https://github.com/ASFHyP3/hyp3-docs/blob/main/docs/tutorials/hyp3_isce2_burst_stack_for_ts_analysis.ipynb
def get_common_overlap_intersect(fileList: List[Union[str, Path]]) -> List[float]:
    """Get the common overlap of  a list of GeoTIFF files

    Arg:
        fileList: a list of GeoTIFF files

    Returns:
         [ulx, uly, lrx, lry], the upper-left x, upper-left y, lower-right x, and lower-right y
         corner coordinates of the common overlap
    """
    gdal.UseExceptions()
    corners = [gdal.Info(str(dem), format='json')['cornerCoordinates'] for dem in fileList]

    ulx = max(corner['upperLeft'][0] for corner in corners)
    uly = min(corner['upperLeft'][1] for corner in corners)
    lrx = min(corner['lowerRight'][0] for corner in corners)
    lry = max(corner['lowerRight'][1] for corner in corners)
    return [ulx, uly, lrx, lry]

# %%
def get_epsg_gdal(geotiff_path: str) -> int | None:
    """Extract EPSG code from a GeoTIFF using GDAL."""
    ds = gdal.Open(geotiff_path)
    if ds is None:
        raise FileNotFoundError(f"Could not open file: {geotiff_path}")

    # Retrieve WKT Projection string
    prj_wkt = ds.GetProjection()
    if not prj_wkt:
        return None

    # Parse WKT using SpatialReference
    srs = osr.SpatialReference()
    srs.ImportFromWkt(prj_wkt)

    # Auto-identify EPSG code from authority metadata
    srs.AutoIdentifyEPSG()
    epsg_code = srs.GetAuthorityCode(None)

    return int(epsg_code) if epsg_code else None




# %%
# Example usage:
epsg = get_epsg_gdal("/data/insar/SANEM/SDK/DESCENDING/mintpy84/data/S1_088899_IW1_20260126_20260303_VV_INT40_4B74/S1_088899_IW1_20260126_20260303_VV_INT40_4B74_dem.tif")
print(f"EPSG Code: {epsg}")  # e.g., 32611

# %%
def get_epsg_pyproj(geotiff_path: str) -> int | None:
    ds = gdal.Open(geotiff_path)
    if ds is None:
        raise FileNotFoundError(f"Could not open file: {geotiff_path}")

    prj_wkt = ds.GetProjection()
    if not prj_wkt:
        return None

    # Parse WKT using pyproj to find the closest matching EPSG
    crs = CRS.from_wkt(prj_wkt)
    return crs.to_epsg()


# Usage
epsg = get_epsg_pyproj(
    "/data/insar/SANEM/SDK/DESCENDING/mintpy84/data/S1_088899_IW1_20260126_20260303_VV_INT40_4B74/S1_088899_IW1_20260126_20260303_VV_INT40_4B74_dem.tif"
)
print(f"EPSG Code: {epsg}")

# %%
import os
from pathlib import Path
from typing import Any, Union
from osgeo import gdal

# Enable explicit GDAL Python exceptions
gdal.UseExceptions()


def warp_hyp3_products_to_common_overlap(
    data_dir: Union[str, Path], overlap: Any, epsgAOI: Union[int, str]
) -> None:
    """Warp geocoded HyP3 GeoTIFF rasters to common spatial extent and target SRS.

    Accepts `overlap` as either a Shapely Polygon or a list/tuple of bounding
    coordinates.
    """
    data_dir = Path(data_dir).resolve()
    NODATA_VALUE = 0

    # Extract bounding box from Shapely Polygon or List/Tuple
    if hasattr(overlap, "bounds"):
        # Shapely object .bounds returns (minx, miny, maxx, maxy)
        xmin, ymin, xmax, ymax = map(float, overlap.bounds)
    elif isinstance(overlap, (list, tuple)) and len(overlap) == 4:
        x_coords = [float(overlap[0]), float(overlap[2])]
        y_coords = [float(overlap[1]), float(overlap[3])]
        xmin, xmax = min(x_coords), max(x_coords)
        ymin, ymax = min(y_coords), max(y_coords)
    else:
        raise TypeError(
            f"Unsupported type for 'overlap': {type(overlap)}. Expected Shapely Polygon or 4-element list/tuple."
        )

    if xmin == xmax or ymin == ymax:
        raise ValueError(
            f"Invalid bounding box area: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
        )

    # GDAL outputBounds parameter order: (minX, minY, maxX, maxY)
    output_bounds = (xmin, ymin, xmax, ymax)

    epsg_clean = str(epsgAOI).replace("EPSG:", "").strip()
    target_srs = f"EPSG:{epsg_clean}"

    # Target geocoded HyP3 product suffixes required by MintPy
    target_keys = (
        "_water_mask.tif",
        "_corr.tif",
        "_unw_phase.tif",
        "_dem.tif",
        "_lv_theta.tif",
        "_lv_phi.tif",
        "_wrapped_phase.tif",
        "_conncomp.tif",
    )

    matched_files = []

    # Traverse subdirectories explicitly bypassing top-level .zip files
    for entry in data_dir.iterdir():
        if not entry.is_dir():
            continue

        for root, _, files in os.walk(entry):
            for filename in files:
                # Ignore radar-geometry files (_rdr) and prior warp/clip deliverables
                if (
                    "_rdr" in filename
                    or "_warped" in filename
                    or "_clipped" in filename
                ):
                    continue

                if filename.endswith(target_keys):
                    matched_files.append(Path(root) / filename)

    if not matched_files:
        print(f"[WARNING] No un-warped HyP3 rasters found in {data_dir}")
        return

    print(
        f"Computed outputBounds (minX, minY, maxX, maxY): {output_bounds}"
    )
    print(
        f"Warping {len(matched_files)} GeoTIFF rasters to target SRS {target_srs}..."
    )

    warped_count = 0
    for file_path in matched_files:
        dst_file = (
            file_path.parent / f"{file_path.stem}_warped{file_path.suffix}"
        )

        try:
            res = gdal.Warp(
                str(dst_file),
                str(file_path),
                dstSRS=target_srs,
                outputBounds=output_bounds,
                srcNodata=NODATA_VALUE,
                dstNodata=NODATA_VALUE,
                resampleAlg="bilinear",
            )
            # Flush write buffer to disk
            res = None
            warped_count += 1
            print(f"  [SUCCESS] {file_path.name} -> {dst_file.name}")
        except Exception as e:
            print(f"  [ERROR] Failed to warp {file_path.name}: {e}")

    print(
        f"\nExecution complete. Successfully generated {warped_count} warped GeoTIFF files."
    )

# %%
if doWarp == True:
    gdal.UseExceptions()
    print(f'data_dir is {data_dir}')
    fileList = data_dir.glob('*/*_dem.tif')

    epsgTIFs=[]
    for filePath in fileList:
        #epsgTIF = get_epsg(filePath)
        epsgTIF = get_epsg_pyproj(filePath)
        print(f"EPSG code is {epsgTIF} for TIF file {filePath}")
        epsgTIFs.append(epsgTIF)

    print(f"{epsgTIFs}")

    epsgTIF1=np.unique(epsgTIFs)
    print(f"{epsgTIF1}")

    print(f"in EPSG {epsgAOI}  bBoxAOI is     {bBoxAOI}")
    fileList = data_dir.glob('*/*_dem.tif')
    bBoxUnion = get_common_overlap_union(fileList)
    print(f"in EPSG {epsgTIF1} bBoxUnion is     {bBoxUnion}")
    fileList = data_dir.glob('*/*_dem.tif')
    bBoxIntersect = get_common_overlap_intersect(fileList)
    print(f"in EPSG {epsgTIF1} bBoxIntersect is {bBoxIntersect}")

    if len(epsgTIF1) == 1 and (epsgTIF1[0] == epsgAOI):
        epsgTIF1=int(epsgTIF1[0]) # convert list to integer
        print(f"epsgTIF1 is {epsgTIF1}")  
        # print(f"EPSG codes in TIF files {epsgTIF1} matches EPSG code in AOI {epsgAOI}. Starting to clip TIF files to Union...")
        # clip_hyp3_products_to_common_overlap(data_dir, bBoxUnion)
        # take everything
        # print(f"EPSG codes in TIF files {epsgTIF1} matches EPSG code in AOI {epsgAOI}. Starting to clip TIF files to Intersection...")
        # clip_hyp3_products_to_common_overlap(data_dir, bBoxIntersect)
        # leads to error downstream ::
        # ValueError: could not broadcast input array from shape (367,287) into shape (1004,2647)
        print(f"EPSG codes in TIF files {epsgTIF1} matches EPSG code in AOI {epsgAOI}. Starting to clip TIF files...")
        clip_hyp3_products_to_common_overlap(data_dir, bBoxAOI)

    else:
        print(f"ERROR TIF files do not all have the same EPSG codes. {len(epsgTIF1)}")
        for file1, epsg1 in zip(fileList, epsgTIFs):
            print(f"file {file1} has EPSG code {epsg1}")
            
        
        print(f"EPSG codes in TIF files {epsgTIF1} does NOT match EPSG code in AOI {epsgAOI}. Starting to warp TIF files slowly.... ")
        warp_hyp3_products_to_common_overlap(data_dir, bBoxAOI, epsgAOI)
        
        #sys.exit(f"Exiting here.")  
        #raise Exception

    
    print(f"Done with TIF files.")

# %%
if doPlots == True:

    # --- 1. Data Collection Phase ---

    tif_files = data_dir.glob('*/*unw_phase_warped.tif')
    if not tif_files:
        raise FileNotFoundError(
            f"No warped unwrapped-phase files found in {data_dir}"
        )

    arrays = []
    valid_values = []
    nan_files = []

    for tif_file in tif_files:
        tif_path = Path(tif_file)
        if not tif_path.exists():
            print(f"Skipping missing file: {tif_path}")
            continue

        dataset = gdal.Open(str(tif_path))
        if dataset is None:
            print(f"Skipping unreadable file: {tif_path}")
            continue

        try:
            data_arr = np.asarray(dataset.ReadAsArray()).squeeze()
            gt = dataset.GetGeoTransform()

            if data_arr.ndim != 2 or gt is None:
                print(f"Skipping invalid dataset structure: {tif_path}")
                continue

            arrays.append((tif_path, data_arr, gt))

            # Check for invalid/zero/NaN pixels for secondary plotting
            invalid_mask = np.isnan(data_arr) | (data_arr == 0)
            if np.any(invalid_mask):
                nan_files.append(tif_path)

            # Collect valid non-zero/finite pixel values for global color scaling
            valid = data_arr[np.isfinite(data_arr) & (data_arr != 0)]
            if valid.size > 0:
                valid_values.append(valid)
        finally:
            # Properly close GDAL dataset reference
            dataset = None

    # Ensure we have data to plot
    if not arrays:
        raise ValueError("No valid GeoTIFF datasets could be loaded.")

    if not valid_values:
        raise ValueError("All pixels across all images are zero or NaN.")

    # --- 2. Plot 1: Unwrapped Phase Maps ---
    vmin = min(vals.min() for vals in valid_values)
    vmax = max(vals.max() for vals in valid_values)

    cmap = plt.get_cmap("jet").copy()
    cmap.set_bad("gray")

    ncols = 4
    nrows = int(np.ceil(len(arrays) / ncols))
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(4 * ncols, 4 * nrows), squeeze=False
    )
    axes = axes.ravel()

    image = None
    for ax, (tif_file, data_arr, gt) in zip(axes, arrays):
        invalid = np.isnan(data_arr) | (data_arr == 0)
        masked_array = np.ma.masked_where(invalid, data_arr)

        rows, cols = data_arr.shape
        xmin = gt[0]
        xmax = gt[0] + cols * gt[1]
        ymax = gt[3]
        ymin = gt[3] + rows * gt[5]

        image = ax.imshow(
            masked_array,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            extent=[xmin / 1000, xmax / 1000, ymin / 1000, ymax / 1000],
            origin="upper",
            interpolation="none",
        )

        ax.set_title(tif_file.parent.name, fontsize=8)
        ax.set_xlabel("UTM Easting [km]")
        ax.set_ylabel("UTM Northing [km]")
        ax.set_aspect("equal", adjustable="box")
        ax.grid(True, linewidth=0.3)

        print(f"{tif_file.name}: {invalid.sum():,} zero or NaN pixels")

    # Turn off empty subplots
    for ax in axes[len(arrays) :]:
        ax.axis("off")

    if image is not None:
        fig.colorbar(image, ax=axes[: len(arrays)], label="Unwrapped phase")

    fig.suptitle(f"Unwrapped-phase pixels\n{work_dir}", fontsize=14)
    fig.tight_layout()
    fig.savefig(Path(work_dir) / "unwrapped_phase_utm_km.png", dpi=300)
    plt.show()

    # --- 3. Plot 2: Zero or NaN Pixel Locations ---
    if nan_files:
        ncols = 4
        nrows = int(np.ceil(len(nan_files) / ncols))

        fig, axes = plt.subplots(
            nrows, ncols, figsize=(4 * ncols, 4 * nrows), squeeze=False
        )
        axes = axes.ravel()

        for ax, tif_file in zip(axes, nan_files):
            ds = gdal.Open(str(tif_file))
            if ds is None:
                continue

            try:
                arr = ds.ReadAsArray()
                gt = ds.GetGeoTransform()

                mask = np.isnan(arr) | (arr == 0)
                rows, cols = np.where(mask)

                # Convert pixel coordinates to georeferenced coordinates
                x = gt[0] + (cols + 0.5) * gt[1] + (rows + 0.5) * gt[2]
                y = gt[3] + (cols + 0.5) * gt[4] + (rows + 0.5) * gt[5]

                ax.plot(x / 1000, y / 1000, ".", color="red", markersize=1)

                ax.set_title(tif_file.parent.name, fontsize=8)
                ax.set_xlabel("UTM Easting [km]")
                ax.set_ylabel("UTM Northing [km]")
                ax.set_aspect("equal", adjustable="box")
                ax.grid(True, linewidth=0.3)

                print(f"{tif_file.name}: {len(rows):,} zero or NaN pixels")
            finally:
                ds = None

        for ax in axes[len(nan_files) :]:
            ax.axis("off")

        fig.suptitle(f"Zero or NaN pixels\n{work_dir}", fontsize=14)
        fig.tight_layout()
        fig.savefig(Path(work_dir) / "zero_nan_pixels_utm_km.png", dpi=300)
        plt.show()
    else:
        print("No zero or NaN pixels found across any image.")

# %%
mintpy_config = work_dir / 'mintpy_config.txt'
mintpy_config.write_text(
f"""
mintpy.load.processor        = hyp3
##---------interferogram datasets:
mintpy.load.unwFile          = {data_dir}/*/*_unw_phase_clipped.tif
mintpy.load.corFile          = {data_dir}/*/*_corr_clipped.tif
mintpy.load.connCompFile     = {data_dir}/*/*_conncomp_clipped.tif
##---------geometry datasets:
mintpy.load.demFile          = {data_dir}/*/*_dem_clipped.tif
mintpy.load.incAngleFile     = {data_dir}/*/*_lv_theta_clipped.tif
mintpy.load.azAngleFile      = {data_dir}/*/*_lv_phi_clipped.tif
mintpy.load.waterMaskFile    = {data_dir}/*/*_water_mask_clipped.tif
mintpy.troposphericDelay.method = no
##---------misc:
mintpy.plot = no
mintpy.network.coherenceBased = no
""")


# %%
#!smallbaselineApp.py --dir {work_dir} {mintpy_config}
# !mamba run -n mintpy smallbaselineApp.py --dir {work_dir} {mintpy_config}
# %matplotlib widget
# from mintpy.cli import view, tsview
# view.main([f'{work_dir}/velocity.h5'])
# tsview.main([f'{work_dir}/timeseries.h5'])

# rm -rf inputs pic *.h5
# mamba run -n mintpy smallbaselineApp.py ${runname}.cfg > ${runname}.out 2> ${runname}.err &

# ValueError: Invalid NaN value found in the following kept pairs for Bperp or coherence! 
#         They likely have issues, check them and maybe exclude them in your network.
#         ['20220910_20221016']
# ls data -d | grep 20220910 | grep 20221016
# ls: -d: No such file or directory
# S1_135553_IW2_20220910_20221016_VV_INT40_6D3B
# S1_135553_IW2_20220910_20221016_VV_INT40_6D3B.zip
# (base) brady:mintpy61 feigl$ mkdir data_bad
# (base) brady:mintpy61 feigl$ mv data/S1_135553_IW2_20220910_20221016_VV_INT40_6D3B data_bad


# %%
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


