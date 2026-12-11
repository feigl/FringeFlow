import argparse
import os
from pathlib import Path
import sys
from typing import List, Optional, Tuple, Union

import matplotlib.pyplot as plt
import numpy as np
from osgeo import gdal, osr

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

# Default geocoded HyP3 product suffixes required by MintPy
DEFAULTKeys = (
    "water_mask.tif",
    "corr.tif",
    "unw_phase.tif",
    "dem.tif",
    "lv_theta.tif",
    "lv_phi.tif",
    "wrapped_phase.tif",
    "conncomp.tif",
)


def get_site_dims(sitecode5: str) -> dict:
    """
    Return bounding box and UTM limits from site_dims.txt for given 5-character site code.
    Equivalent to MATLAB function by Kurt Feigl (2021/10/18).
    """
    home = os.environ.get("HOME")
    fname = os.path.join(home, "siteinfo", "site_dims.txt")

    LIMITS = {}
    try:
        with open(fname, "rt") as fid:
            lines = fid.readlines()

        i = 0
        while i < len(lines):
            tline = lines[i].strip()
            if len(tline) == 6 and ":" in tline and tline[:5].lower() == sitecode5.lower():
                if i + 3 >= len(lines):
                    raise ValueError("Insufficient lines after match in file.")

                # Line 1: lat/lon
                latlon_line = lines[i + 1].strip().replace("-R", "").replace("/", ",")
                lonMin, lonMax, latMin, latMax = map(float, latlon_line.split(","))
                LIMITS["lonMin"] = lonMin
                LIMITS["lonMax"] = lonMax
                LIMITS["latMin"] = latMin
                LIMITS["latMax"] = latMax

                # Line 2: UTM
                utm_line = lines[i + 2].strip().replace("-R", "").replace("/", ",")
                Emin, Emax, Nmin, Nmax = map(float, utm_line.split(","))
                LIMITS["Emin"] = Emin
                LIMITS["Emax"] = Emax
                LIMITS["Nmin"] = Nmin
                LIMITS["Nmax"] = Nmax

                # Line 3: UTM zone
                utm_zone_line = lines[i + 3].strip()
                LIMITS["UTMzone"] = int(utm_zone_line)
                break

            i += 1

        if not LIMITS:
            raise ValueError(f"Site code {sitecode5} not found in {fname}")

        return LIMITS

    except FileNotFoundError:
        raise FileNotFoundError(f"Could not open file named {fname}")


def extractSpatialMetadata(
    tifFile: str,
) -> Tuple[str, str, str, str, int, int, float, float, Tuple[float, float, float, float]]:
    """Extract spatial reference metadata, SRS/EPSG code, units, and axis labels from dataset."""
    ds = gdal.Open(tifFile)
    if ds is None:
        raise FileNotFoundError(f"GDAL could not open file: {tifFile}")

    try:
        projWkt = ds.GetProjection()
        srs = osr.SpatialReference()

        epsgStr = "Unprojected / Local"
        unitName = "units"
        isProjected = False

        if projWkt and srs.ImportFromWkt(proj