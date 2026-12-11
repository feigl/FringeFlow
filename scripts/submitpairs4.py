#!/usr/bin/env python3
"""Select, submit, watch, download, and extract HyP3 InSAR processing jobs.

Author: Kurt Feigl / Pipeline Automation
Version: 91 (2026)
"""

import argparse
from getpass import getpass
import os
import re
import sys
from pathlib import Path
from typing import Optional, Union

import asf_search as asf
from dateutil import parser
import hyp3_sdk as sdk
from hyp3_sdk import hyp3
import numpy as np
import requests
from osgeo import gdal
from requests.auth import HTTPBasicAuth

# Configure PROJ database paths for GDAL/PROJ library environment
PROJ_PATH = "/home/feigl/miniforge3/envs/fringeflow/share/proj"
if Path(PROJ_PATH).exists():
    os.environ["PROJ_DATA"] = PROJ_PATH
    os.environ["PROJ_LIB"] = PROJ_PATH
    gdal.SetConfigOption("PROJ_LIB", PROJ_PATH)

# Enable explicit GDAL C++ exception handling
gdal.UseExceptions()

# Set execution control flags (defaulting to True)
doDebug = True


def get_version() -> None:
    """Print ASF Search and HyP3 version information."""
    print(f"[INFO] ASF Search version: {asf.__version__}")


def load_pairs_csv(filepath: Union[str, Path]) -> np.ndarray:
    """Read a structured pairs CSV file into a NumPy structured array or string array."""
    filepath = Path(filepath).resolve()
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


def get_remaining_credits_direct(
    session: Optional[requests.Session] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> int:
    """Check remaining HyP3 credits directly from the user endpoint."""
    url = "https://hyp3-api.asf.alaska.edu/user"
    try:
        if session:
            response = session.get(url, timeout=30)
        elif username and password:
            response = requests.get(
                url, auth=HTTPBasicAuth(username, password), timeout=30
            )
        else:
            print("[ERROR] Credentials or an active session must be provided.")
            return -1

        response.raise_for_status()
        data = response.json()
        return int(data.get("remaining_credits", -1))
    except Exception as err:
        print(f"[WARNING] Could not check HyP3 credits: {err}")
        return -1


def extract_and_unzip(data_dir: Path) -> None:
    """Locate and extract all HyP3 .zip products inside data_dir."""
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
        description="Submit, watch, download, and extract HyP3 InSAR pairs."
    )
    parser.add_argument( "--csv", dest="csv_file", default="PAIRS_UNION.csv", help="Path or filename of the input pairs CSV file (default: PAIRS_UNION.csv).", )
    parser.add_argument( "--skip-duplicates", dest="skip_duplicates", default=True, help="Do not submit a job to compute a pair for which a zip file already exists (default: True).", )
    parser.add_argument( "--submit","-s", dest="submit", default=False, help="Submit jobs to compute pairs (default: False).", )
    parser.add_argument( "--download","-d", dest="download", default=True, help="Download already computed pairs (default: True).", )
    parser.add_argument( "--unzip","-u", dest="unzip", default=True, help="Unzip downloaded pairs (default: True).", )
    parser.add_argument( "--watch","-w", dest="watch", default=True, help="Enable watch mode (default: True).", )
    parser.add_argument( "--debug","-b", dest="debug", default=True, help="Enable debug mode (default: True).", )
        
    args = parser.parse_args()
    doSkipDuplicates = args.skip_duplicates
    doSubmit = args.submit
    if doSubmit: doWatch = True
    doUnzip = args.unzip
    doDownload = args.download
    doWatch = args.watch
    doDebug = args.debug

 
    # Use current working directory by default
    work_dir = Path.cwd().resolve()
    data_dir = work_dir / "data"

    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    print(f"[INIT] Working Directory: {work_dir}")
    print(f"[INIT] Data Directory:    {data_dir}")

    if doDebug:
        print("[DEBUG] Debug mode is ON. Proceeding with execution pipeline.")

    get_version()

    # Authenticate HyP3 API session
    hyp3 = sdk.HyP3()
    credits_rem = get_remaining_credits_direct(session=hyp3.session)
    print(f"[CREDITS] Available HyP3 Credits: {credits_rem}")

    # Load input pairs CSV file
    csv_path = Path(args.csv_file)
    pairs_file = csv_path if csv_path.is_absolute() else work_dir / csv_path

    if not pairs_file.exists():
        print(f"[ERROR] Required input pairs CSV file '{pairs_file}' does not exist.")
        sys.exit(1)

    pairs = load_pairs_csv(pairs_file)
    nPairs = len(pairs)
    print(f"[PAIRS] Loaded {nPairs} pair(s) from {pairs_file.name}")

    if doSkipDuplicates:
        # Filter out pairs whose ZIP archives already exist in data_dir
        filtered_rows = []
        for row in pairs:
            # Look for existing zip matching date string pattern (e.g., *20260802_20261013*.zip)
            matching_zips = list(data_dir.glob(f"*{row['date12']}*.zip"))
            if matching_zips:
                print(
                    f"[WARNING] Not submitting pair {row['date12']} because archive already exists: {matching_zips[0].name}"
                )
                continue
            filtered_rows.append(row)

        if filtered_rows:
            pairsToSubmit = np.array(filtered_rows, dtype=pairs.dtype)
        else:
            pairsToSubmit = np.empty(0, dtype=pairs.dtype)
    else:
        pairsToSubmit = pairs

    jobs = sdk.Batch()
    project_name = work_dir.name

    # Step 1: Prepare and Submit Jobs
    if doSubmit:
        print(f"[SUBMIT] Submitting SLC jobs to HyP3 API (Project: '{project_name}')...")

        names = pairsToSubmit.dtype.names
        col1 = "sceneName1" if "sceneName1" in names else "sceneName0"
        col2 = "sceneName2" if "sceneName2" in names else "sceneName"

        for idx, row in enumerate(pairsToSubmit, start=1):
            s_name1 = str(row[col1])
            s_name2 = str(row[col2])
            #job_name = f"{project_name}_{idx:03d}" # Unique job name based on project and index
            job_name = f"{project_name}"
            looks = "10x2"

            print(f"  Job {idx:03d} of {len(pairsToSubmit):d}: {s_name1} and {s_name2}")

            jobs += hyp3.submit_insar_isce_burst_job(s_name1, s_name2, name=job_name, apply_water_mask=True, looks=looks ) 
        
        if len(jobs) == 0:
            print(f"[SUBMIT] No jobs were submitted.")
        else:
            print(f"[SUBMIT] Successfully submitted {len(jobs)} job(s).")

    
    # Step 3: Monitor & Download
    if doWatch:
        print("[WATCH] Monitoring HyP3 jobs running ...")
        #hyp3 = sdk.HyP3()
        jobs = hyp3.find_jobs(name=project_name)
        hyp3.watch(jobs)

    # if doDownload:
    #     print(f"[DOWNLOAD] Downloading product archives to {data_dir}...")
    #     hyp3 = sdk.HyP3()
    #     for i in range(1, nPairs + 1):
    #         job_name = f"{project_name}_{i:03d}"
    #         print(f"[DOWNLOAD] Looking for job {job_name}")
    #         batch = hyp3.find_jobs(name=job_name)
    #         print(f"[DOWNLOAD] downloading zip file for job {job_name}")
    #         batch.download_files(location=data_dir, create=True)
    
    # if doDownload:
    #     print(f"[DOWNLOAD] Downloading product archives to {data_dir}...")
    #     data_dir.mkdir(parents=True, exist_ok=True)
    #     hyp3 = sdk.HyP3()

    #     for i in range(1, nPairs + 1):
    #         job_name = f"{project_name}_{i:03d}"
    #         print(f"[DOWNLOAD] Looking for job {job_name}")
    #         batch = hyp3.find_jobs(name=job_name)

    #         jobs_to_download = sdk.Batch()
    #         for job in batch:
    #             if not job.succeeded():
    #                 print(f"[DOWNLOAD] Skipping {job_name} ({job.job_id}): status is {job.status_code}")
    #                 continue

    #             filename = job.files[0]["filename"]
    #             zip_path = data_dir / filename
    #             unzipped_dir = data_dir / Path(filename).stem

    #             if (zip_path.is_file() and zip_path.stat().st_size > 0) or unzipped_dir.is_dir():
    #                 print(f"[DOWNLOAD] Already exists, skipping: {filename}")
    #             else:
    #                 jobs_to_download += job

    #         if len(jobs_to_download) > 0:
    #             print(f"[DOWNLOAD] Downloading {len(jobs_to_download)} file(s) for job {job_name}")
    #             jobs_to_download.download_files(location=data_dir, create=True)

    # if doDownload:
    #     print(f"[DOWNLOAD] Querying HyP3 jobs for prefix '{project_name}_'...")
    #     data_dir.mkdir(parents=True, exist_ok=True)
    #     #hyp3 = sdk.HyP3()

    #     # Single API call instead of nPairs separate queries
    #     # Optional: pass start=datetime(2026, 11, 1, tzinfo=timezone.utc) to make it even faster
    #     all_jobs = hyp3.find_jobs()

    #     jobs_to_download = sdk.Batch()
    #     for job in all_jobs:
    #         if not (job.name and job.name.startswith(f"{project_name}_")):
    #             continue

    #         if not job.succeeded():
    #             print(f"[DOWNLOAD] Skipping {job.name} ({job.job_id}): status is {job.status_code}")
    #             continue

    #         filename = job.files[0]["filename"]
    #         zip_path = data_dir / filename
    #         unzipped_dir = data_dir / Path(filename).stem

    #         if (zip_path.is_file() and zip_path.stat().st_size > 0) or unzipped_dir.is_dir():
    #             print(f"[DOWNLOAD] Already exists, skipping: {filename}")
    #         else:
    #             jobs_to_download += job

    #     if len(jobs_to_download) > 0:
    #         print(f"[DOWNLOAD] Downloading {len(jobs_to_download)} missing file(s) to {data_dir}...")
    #         jobs_to_download.download_files(location=data_dir, create=True)
    #     else:
    #         print("[DOWNLOAD] All succeeded products already exist locally.")

    if doDownload:
        print(f"[DOWNLOAD] downloading zip files for jobs {project_name}")
        jobs.download_files(location=data_dir, create=True)

    # Step 4: Extract Archives
    if doUnzip:
        extract_and_unzip(data_dir)

    print("[SUCCESS] Pipeline processing completed successfully.")


if __name__ == "__main__":
    main()