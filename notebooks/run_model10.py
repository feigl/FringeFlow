# ---
# jupyter:
#   jupytext:
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#       jupytext_version: 1.19.7
#   kernelspec:
#     display_name: fringeflow
#     language: python
#     name: python3
# ---

# %%
import copy
import os
import socket
from datetime import datetime

import h5py
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter, MaxNLocator
from mintpy.utils import readfile, writefile


# %%
# ==============================================================================
# Helper Functions: Dates, Geometry, Grid, and 3D-to-Phase Projection
# ==============================================================================
def get_date12_list(fnameStack):
    """Extract YYYYMMDD_YYYYMMDD pair strings from a MintPy stack HDF5 file."""
    with h5py.File(fnameStack, "r") as h5f:
        if "date" in h5f:
            raw_dates = h5f["date"][:]
        elif "date12" in h5f:
            raw_dates = h5f["date12"][:]
        else:
            raise KeyError("Neither 'date' nor 'date12' dataset found in stack file.")

    date12_list = []
    if raw_dates.ndim == 2 and raw_dates.shape[1] == 2:
        for row in raw_dates:
            d1 = row[0].decode("utf-8") if isinstance(row[0], bytes) else str(row[0])
            d2 = row[1].decode("utf-8") if isinstance(row[1], bytes) else str(row[1])
            date12_list.append(f"{d1}_{d2}")
    else:
        for item in raw_dates:
            s = item.decode("utf-8") if isinstance(item, bytes) else str(item)
            date12_list.append(s)

        if len(date12_list) > 0 and "_" not in date12_list[0]:
            single_dates = date12_list
            date12_list = [
                f"{single_dates[i]}_{single_dates[i + 1]}"
                for i in range(len(single_dates) - 1)
            ]
    return date12_list


def calc_los_unit_vector(inc_deg, az_deg):
    """Compute ground-to-satellite LOS unit vector (ve, vn, vu) from MintPy
    incidenceAngle (deg from vertical) and azimuthAngle (deg CCW from East).
    Positive dot product u . los indicates motion toward the satellite (range decrease).
    """
    inc = np.deg2rad(inc_deg)
    az = np.deg2rad(az_deg)
    ve = -np.sin(inc) * np.cos(az)
    vn = np.sin(inc) * np.sin(az)
    vu = np.cos(inc)
    return ve, vn, vu


def _get_grid_and_los(meta, fnameGeom, length, width):
    """Build UTM coordinate grids (X, Y) and ground-to-satellite LOS unit vectors."""
    x = float(meta["X_FIRST"]) + np.arange(width) * float(meta["X_STEP"])
    y = float(meta["Y_FIRST"]) + np.arange(length) * float(meta["Y_STEP"])
    X, Y = np.meshgrid(x, y)

    inc = readfile.read(fnameGeom, datasetName="incidenceAngle")[0]
    az = readfile.read(fnameGeom, datasetName="azimuthAngle")[0]
    ve, vn, vu = calc_los_unit_vector(inc, az)
    return X, Y, (ve, vn, vu)


def _project_3d_to_phase(
    uE_val, uN_val, uU_val, valid_mask, los_vec, dt_years, phase_scale, is_rate, writeDict
):
    """Scatter valid 3D vector components into 2D arrays, project to LOS, and scale to phase."""
    ve, vn, vu = los_vec
    grid_shape = valid_mask.shape
    numIfgs = len(dt_years)

    los_2d = np.full(grid_shape, np.nan, dtype=np.float64)
    los_2d[valid_mask] = (
        uE_val * ve[valid_mask]
        + uN_val * vn[valid_mask]
        + uU_val * vu[valid_mask]
    )

    # Store 3D modeled components in output HDF5 for inspection
    for comp_name, comp_val in [("modelEast", uE_val), ("modelNorth", uN_val), ("modelUp", uU_val)]:
        comp_2d = np.full(grid_shape, np.nan, dtype=np.float32)
        comp_2d[valid_mask] = comp_val
        writeDict[comp_name] = comp_2d

    # Scale by dt_years if rate-based (default True), or