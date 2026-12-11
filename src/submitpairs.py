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
import time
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

def str2bool(v):
    if isinstance(v, bool):
        return v
    if v.lower() in ("yes", "true", "t", "y", "1"):
        return True
    if v.lower() in ("no", "false", "f", "n", "0"):
        return False
    raise argparse.ArgumentTypeError("Boolean value expected (True/False).")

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
    #parser.add_argument( "--skip-duplicates", dest="skip_duplicates", default=True, help="Do not submit a job to compute a pair for which a zip file already exists (default: True).", )
    #parser.add_argument( "--submit","-s", dest="submit", default=False, help="Submit jobs to compute pairs (default: False).", )
    #parser.add_argument( "--download","-d", dest="download", default=True, help="Download already computed pairs (default: True).", )
    # parser.add_argument( "--unzip","-u", dest="unzip", default=True, help="Unzip downloaded pairs (default: True).", )
    # parser.add_argument( "--watch","-w", dest="watch", default=True, help="Enable watch mode (default: True).", )
    # parser.add_argument( "--debug","-b", dest="debug", default=True, help="Enable debug mode (default: True).", )
    # parser.add_argument("--watch",    type=str2bool, default=True, help="Monitor jobs until completion (True/False)")
    # parser.add_argument("--download", type=str2bool, default=True, help="Download completed jobs (True/False)")
    # parser.add_argument("--unzip",    type=str2bool, default=True, help="Unzip downloaded archives (True/False)")
    parser.add_argument("--submit", action=argparse.BooleanOptionalAction, default=False, help="Submit jobs to compute pairs.")
    parser.add_argument("--skip-duplicates", action=argparse.BooleanOptionalAction, default=True, help="Do not submit a job to compute a pair for which a zip file already exists.")
    parser.add_argument("--watch", action=argparse.BooleanOptionalAction, default=True, help="Monitor jobs until completion.")
    parser.add_argument("--debug", action=argparse.BooleanOptionalAction, default=True, help="Enable debug mode.")
    parser.add_argument("--download", action=argparse.BooleanOptionalAction, default=True, help="Download completed jobs.")
    parser.add_argument("--unzip", action=argparse.BooleanOptionalAction, default=True, help="Unzip downloaded products.")
        
    args = parser.parse_args()
    doSkipDuplicates = args.skip_duplicates
    doSubmit = args.submit
    #if doSubmit: doWatch = True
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
    # handle expired certificate
    token = os.environ.get("EDL_TOKEN")
    hyp3 = sdk.HyP3(token=token) if token else sdk.HyP3()
    
    #hyp3 = sdk.HyP3()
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

    # if doSkipDuplicates:
    #     # Filter out pairs whose ZIP archives already exist in data_dir
    #     filtered_rows = []
    #     for row in pairs:
    #         # Look for existing zip matching date string pattern (e.g., *20260802_20261013*.zip)
    #         matching_zips = list(data_dir.glob(f"*{row['date12']}*.zip"))
    #         if matching_zips:
    #             print(
    #                 f"[WARNING] Not submitting pair {row['date12']} because archive already exists: {matching_zips[0].name}"
    #             )
    #             continue
    #         filtered_rows.append(row)

    #     if filtered_rows:
    #         pairsToSubmit = np.array(filtered_rows, dtype=pairs.dtype)
    #     else:
    #         pairsToSubmit = np.empty(0, dtype=pairs.dtype)
    # else:
    #     pairsToSubmit = pairs

    if doSkipDuplicates:
            # Filter out pairs whose ZIP archives or extracted directories already exist in data_dir
            filtered_rows = []
            for row in pairs:
                pair_str = row["date12"]
                # Look for existing zip matching date string pattern (e.g., *20260802_20261013*.zip)
                matching_zips = list(data_dir.glob(f"*{pair_str}*.zip"))
                if matching_zips:
                    print(
                        f"[WARNING] Not submitting pair {pair_str} because archive already exists: {matching_zips[0].name}"
                    )
                    continue

                # Look for existing directory containing the pair date string
                matching_dirs = [p for p in data_dir.glob(f"*{pair_str}*") if p.is_dir()]
                if matching_dirs:
                    print(
                        f"[WARNING] Not submitting pair {pair_str} because directory already exists: {matching_dirs[0].name}"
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

    # # Step 1: Prepare and Submit Jobs
    # if doSubmit:
    #     print(f"[SUBMIT] Submitting SLC jobs to HyP3 API (Project: '{project_name}')...")

    #     names = pairsToSubmit.dtype.names
    #     col1 = "sceneName1" if "sceneName1" in names else "sceneName0"
    #     col2 = "sceneName2" if "sceneName2" in names else "sceneName"

    #     for idx, row in enumerate(pairsToSubmit, start=1):
    #         s_name1 = str(row[col1])
    #         s_name2 = str(row[col2])
    #         #job_name = f"{project_name}_{idx:03d}" # Unique job name based on project and index
    #         job_name = f"{project_name}"
    #         looks = "10x2"

    #         print(f"  Job {idx:03d} of {len(pairsToSubmit):d}: {s_name1} and {s_name2}")

    #         jobs += hyp3.submit_insar_isce_burst_job(s_name1, s_name2, name=job_name, apply_water_mask=True, looks=looks ) 
        
    #     if len(jobs) == 0:
    #         print(f"[SUBMIT] No jobs were submitted.")
    #     else:
    #         print(f"[SUBMIT] Successfully submitted {len(jobs)} job(s).")

# Step 1: Prepare and Submit Jobs as a Batch
    if doSubmit:
        print(f"[SUBMIT] Preparing {len(pairsToSubmit)} SLC jobs for HyP3 API (Project: '{project_name}')...")

        names = pairsToSubmit.dtype.names
        col1 = "sceneName1" if "sceneName1" in names else "sceneName0"
        col2 = "sceneName2" if "sceneName2" in names else "sceneName"

        job_name = f"{project_name}"
        looks = "10x2"
        prepared_jobs = []

        for idx, row in enumerate(pairsToSubmit, start=1):
            s_name1 = str(row[col1])
            s_name2 = str(row[col2])

            print(f"  Preparing {idx:03d} of {len(pairsToSubmit):d}: {s_name1} and {s_name2}")

            prepared_jobs.append(
                hyp3.prepare_insar_isce_burst_job(
                    s_name1,
                    s_name2,
                    name=job_name,
                    apply_water_mask=True,
                    looks=looks,
                )
            )

        if len(prepared_jobs) == 0:
            print("[SUBMIT] No jobs were prepared or submitted.")
        else:
            print(f"[SUBMIT] Submitting batch of {len(prepared_jobs)} job(s) under job_name='{job_name}'...")
            #jobs += hyp3.submit_prepared_jobs(prepared_jobs)
            #print(f"[SUBMIT] Successfully submitted {len(jobs)} job(s).")
            batch_size = 100  # HyP3 API hard limit is 200 jobs per POST /jobs request
            print(f"[SUBMIT] Submitting {len(prepared_jobs)} job(s) in chunks of {batch_size} under job_name='{job_name}'...")
            for start in range(0, len(prepared_jobs), batch_size):
                chunk = prepared_jobs[start : start + batch_size]
                print(f"  Submitting jobs {start + 1} to {start + len(chunk)} of {len(prepared_jobs)}...")
                jobs += hyp3.submit_prepared_jobs(chunk)
            print(f"[SUBMIT] Successfully submitted {len(jobs)} job(s).")
    
    # Step 2: Monitor & Download
    # if doWatch:
    #     print("[WATCH] Monitoring HyP3 jobs running ...")
    #     #hyp3 = sdk.HyP3()
    #     jobs = hyp3.find_jobs(name=project_name)
    #     while len(jobs) <= nPairs:
    #         print(f"[WATCH] Found {len(jobs)} of {nPairs} expected job(s); checking again in 60 seconds.")
    #         time.sleep(60)
    #         jobs = hyp3.find_jobs(name=project_name)
    #     hyp3.watch(jobs)


    # # Step 4: Download Completed Jobs
    # if doDownload:
    #     print(f"[DOWNLOAD] downloading zip files for jobs {project_name}")
    #     jobs.download_files(location=data_dir, create=True)

    if doWatch:
        print(f"[WATCH] Monitoring HyP3 jobs running for '{project_name}'...")
        jobs = hyp3.find_jobs(name=project_name)
        while len(jobs) < nPairs:
            print(f"[WATCH] Found {len(jobs)} of {nPairs} expected job(s); checking again in 60 seconds.")
            time.sleep(60)
            jobs = hyp3.find_jobs(name=project_name)
        jobs = hyp3.watch(jobs)

    # Step 4: Filter and Download Completed Jobs
    if doDownload:
        print(f"[DOWNLOAD] Finding and downloading completed zip files for '{project_name}'...")
        jobs = hyp3.find_jobs(name=project_name)
        succeeded_jobs = jobs.filter_jobs(succeeded=True, running=False, failed=False)
        if len(succeeded_jobs) == 0:
            print(f"[DOWNLOAD] No completed jobs found for '{project_name}'.")
        else:
            print(f"[DOWNLOAD] Downloading {len(succeeded_jobs)} completed job(s) to {data_dir}...")
            succeeded_jobs.download_files(location=data_dir, create=True)

    # Step 4: Extract Archives
    if doUnzip:
        extract_and_unzip(data_dir)

    print("[SUCCESS] Pipeline processing completed successfully.")


if __name__ == "__main__":
    main()
