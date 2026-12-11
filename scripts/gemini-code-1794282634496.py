#!/usr/bin/env python3
"""Select, submit, watch, download, and extract HyP3 InSAR processing jobs.

Author: Kurt Feigl / Pipeline Automation
Version: 91 (2026)
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Optional, Union

import asf_search as asf
import hyp3_sdk as sdk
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
    parser.add_argument(
        "--csv",
        dest="csv_file",
        default="PAIRS_UNION.csv",
        help="Path or filename of the input pairs CSV file (default: PAIRS_UNION.csv).",
    )

    args = parser.parse_args()

    # Set execution control flags (defaulting to True)
    doDebug = True
    doSubmit = True
    doRecover = True
    doDownload = True
    doUnzip = True
    doWarp = True
    doPlots = True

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

    pairs_to_submit = load_pairs_csv(pairs_file)
    print(f"[PAIRS] Loaded {len(pairs_to_submit)} pair(s) from {pairs_file.name}")

    jobs = sdk.Batch()
    project_name = work_dir.name

    # Step 1: Prepare and Submit Jobs
    if doSubmit:
        print(f"[SUBMIT] Submitting SLC jobs to HyP3 API (Project: '{project_name}')...")

        names = pairs_to_submit.dtype.names
        col1 = "sceneName1" if "sceneName1" in names else "sceneName0"
        col2 = "sceneName2" if "sceneName2" in names else "sceneName"

        prepared_jobs = []
        for idx, row in enumerate(pairs_to_submit, start=1):
            s_name1 = str(row[col1])
            s_name2 = str(row[col2])
            print(f"  Job {idx:03d}/{len(pairs_to_submit):03d}: {s_name1} -> {s_name2}")

            job = hyp3.prepare_insar_job(
                reference_scene=s_name1,
                secondary_scene=s_name2,
                name=project_name,
                looks="10x2",
                include_look_vectors=True,
                include_inc_map=True,
                include_dem=True,
                include_wrapped_phase=True,
                apply_water_mask=False,
                include_displacement_maps=True,
                phase_filter_parameter=0.6,
            )
            prepared_jobs.append(job)

        # Batch submit prepared jobs
        if prepared_jobs:
            submitted_batch = hyp3.submit_prepared_jobs(prepared_jobs)
            jobs += submitted_batch
            print(f"[SUBMIT] Successfully submitted {len(jobs)} job(s).")

    # Step 2: Recover active/completed jobs if submission was skipped or empty
    if len(jobs) == 0 and doRecover:
        print(f"[RECOVER] Searching HyP3 API for active jobs named '{project_name}'...")
        jobs = hyp3.find_jobs(name=project_name)
        print(f"[RECOVER] Retrieved {len(jobs)} existing job(s).")

    # Step 3: Monitor & Download
    if len(jobs) > 0:
        print("[WATCH] Monitoring HyP3 job execution...")
        jobs = hyp3.watch(jobs)

        if doDownload:
            print(f"[DOWNLOAD] Downloading product archives to {data_dir}...")
            jobs.download_files(location=data_dir, create=True)

    # Step 4: Extract Archives
    if doUnzip:
        extract_and_unzip(data_dir)

    print("[SUCCESS] Pipeline processing completed successfully.")


if __name__ == "__main__":
    main()