#!/usr/bin/env python3
"""Select, submit, download, unzip, and process ASF HyP3 InSAR pairs.

Author: Kurt Feigl / Refactored Pipeline 
Version: 91+ (2026)
"""

import argparse
import csv
import datetime
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import asf_search as asf
import hyp3_sdk as sdk
import matplotlib.pyplot as plt
import numpy as np
import requests
from osgeo import gdal, osr
from pyproj import CRS, Proj
from requests.auth import HTTPBasicAuth

# Force GDAL to use project-specific PROJ database definitions
PROJ_PATH = "/home/feigl/miniforge3/envs/fringeflow/share/proj"
if Path(PROJ_PATH).exists():
    os.environ["PROJ_DATA"] = PROJ_PATH
    os.environ["PROJ_LIB"] = PROJ_PATH
    gdal.SetConfigOption("PROJ_LIB", PROJ_PATH)

# Enable GDAL exceptions
gdal.UseExceptions()


def get_version() -> None:
    """Print ASF Search and HyP3 version information."""
    print(f"[INFO] ASF Search version: {asf.__version__}")


def get_site_dims(sitecode5: str) -> Dict[str, float]:
    """Return bounding box and UTM limits from ~/siteinfo/site_dims.txt."""
    home = os.environ.get("HOME", "")
    fname = os.path.join(home, "siteinfo", "site_dims.txt")

    limits = {}
    try:
        with open(fname, "rt", encoding="utf-8") as fid:
            lines = fid.readlines()

        i = 0
        while i < len(lines):
            tline = lines[i].strip()
            if len(tline) == 6 and ":" in tline and tline[:5].lower() == sitecode5.lower():
                if i + 3 >= len(lines):
                    raise ValueError(f"Insufficient lines after site match in {fname}")

                latlon_line = lines[i + 1].strip().replace("-R", "").replace("/", ",")
                lon_min, lon_max, lat_min, lat_max = map(float, latlon_line.split(","))
                limits["lonMin"], limits["lonMax"] = lon_min, lon_max
                limits["latMin"], limits["latMax"] = lat_min, lat_max

                utm_line = lines[i + 2].strip().replace("-R", "").replace("/", ",")
                e_min, e_max, n_min, n_max = map(float, utm_line.split(","))
                limits["Emin"], limits["Emax"] = e_min, e_max
                limits["Nmin"], limits["Nmax"] = n_min, n_max

                limits["UTMzone"] = int(lines[i + 3].strip())
                break
            i += 1

        if not limits:
            raise ValueError(f"Site code '{sitecode5}' not found in {fname}")
        return limits

    except FileNotFoundError:
        print(f"[WARNING] Could not locate siteinfo file: {fname}")
        return {}


def get_remaining_credits_direct(
    session: Optional[requests.Session] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> int:
    """Checks remaining HyP3 credits directly from the user endpoint."""
    url = "https://hyp3-api.asf.alaska.edu/user"
    try:
        if session:
            response = session.get(url, timeout=30)
        elif username and password:
            response = requests.get(url, auth=HTTPBasicAuth(username, password), timeout=30)
        else:
            print("[ERROR] Credentials or active session required to check credits.")
            return -1

        response.raise_for_status()
        data = response.json()
        return int(data.get("remaining_credits", -1))
    except Exception as err:
        print(f"[WARNING] Could not check HyP3 credits: {err}")
        return -1


def load_pairs_csv(filepath: Union[str, Path]) -> np.ndarray:
    """Read a structured pairs CSV file into a NumPy structured array."""
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"Pairs file not found: {filepath}")

    with open(filepath, "r", encoding="utf-8") as f:
        first_line = f.readline().strip()

    if "," not in first_line:
        return np.loadtxt(filepath, dtype=str)

    headers = [h.strip() for h in first_line.split(",")]
    dtype_dict = {
        "date12": "U17",
        "date1": "U25",
        "date2": "U25",
        "DtDays": "f8",
        "DBperp": "f8",
        "sceneName1": "U60",
        "sceneName2": "U60",
        "sceneName0": "U60",
        "sceneName": "U60",
    }
    field_dtypes = [(col, dtype_dict.get(col, "U60")) for col in headers]

    return np.genfromtxt(
        filepath,
        delimiter=",",
        skip_header=1,
        dtype=np.dtype(field_dtypes),
        encoding="utf-8",
        autostrip=True,
    )


def extract_and_unzip(data_dir: Path) -> None:
    """Locate and extract all HyP3 .zip products in data_dir."""
    zip_files = list(data_dir.glob("*.zip"))
    print(f"[UNZIP] Found {len(zip_files)} zip archive(s) in {data_dir}")

    for zip_file in zip_files:
        extract_dir = zip_file.parent / zip_file.stem
        if zip_file.is_file() and not extract_dir.is_dir():
            print(f"  [EXTRACT] Unzipping {zip_file.name}...")
            try:
                sdk.util.extract_zipped_product(zip_file, delete=False)
            except Exception as err:
                print(f"  [ERROR] Failed to extract {zip_file.name}: {err}")


def main():
    parser = argparse.ArgumentParser(
        description="Select, submit, watch, and download ASF HyP3 InSAR processing jobs."
    )
    parser.add_argument("--site", dest="site", default="BRADY", help="5-character site code")
    parser.add_argument("--name", dest="project_name", default="mintpy91", help="Project run name")
    parser.add_argument("--aord", dest="aord", default="ASCENDING", help="ASCENDING or DESCENDING")
    parser.add_argument("--type", dest="burst_or_slc", default="SLC", choices=["SLC", "BURST"], help="Job product type")
    parser.add_argument("--looks", dest="looks", default="10x2", choices=["10x2", "20x4", "5x1"], help="InSAR multi-looking ratio")
    
    # Execution Flags
    parser.add_argument("--submit", action="store_true", help="Submit jobs to HyP3 API")
    parser.add_argument("--recover", action="store_true", help="Recover existing running/completed jobs by project name")
    parser.add_argument("--download", action="store_true", help="Download completed products")
    parser.add_argument("--unzip", action="store_true", help="Unzip downloaded product archives")
    parser.add_argument("--debug", action="store_true", help="Enable verbose debug mode")

    args = parser.parse_args()

    # Determine Base Paths
    if os.path.isdir("/Volumes/feigl/insar"):
        top_path = Path("/Volumes/feigl/insar")
    elif os.path.isdir("/data/insar"):
        top_path = Path("/data/insar")
    else:
        top_path = Path.home() / "insar"

    work_dir = top_path / args.site / "SDK" / args.aord / args.project_name
    data_dir = work_dir / "data"
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    os.chdir(work_dir)
    print(f"[INIT] Working Directory: {work_dir}")
    print(f"[INIT] Data Directory:    {data_dir}")

    get_version()

    # Authenticate HyP3
    hyp3 = sdk.HyP3()
    credits_rem = get_remaining_credits_direct(session=hyp3.session)
    print(f"[CREDITS] Available HyP3 Credits: {credits_rem}")

    # Load Pairs Table
    pairs_file = work_dir / "PAIRS_UNION.csv"
    if not pairs_file.exists():
        print(f"[ERROR] Required input file '{pairs_file}' does not exist.")
        sys.exit(1)

    pairs_to_submit = load_pairs_csv(pairs_file)
    print(f"[PAIRS] Loaded {len(pairs_to_submit)} pair(s) from {pairs_file.name}")

    jobs = sdk.Batch()

    # Mode 1: Submit New Jobs
    if args.submit:
        print(f"[SUBMIT] Preparing HyP3 {args.burst_or_slc} jobs (name: '{args.project_name}', looks: '{args.looks}')...")
        
        # Determine column names dynamically
        names = pairs_to_submit