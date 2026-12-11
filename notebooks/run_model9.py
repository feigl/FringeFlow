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

from datetime import datetime
from matplotlib.ticker import FuncFormatter, MaxNLocator
from mintpy.objects import ifgramStack
#from mintpy.utils import readfile, writefile, utils as ut
from mintpy.utils import readfile, writefile, utils

#from mintpy.utils import readfile, writefile, utils0 as ut
from mintpy.utils.time_func import get_design_matrix4time_func
from scipy.stats import norm
import copy
import h5py
import matplotlib.pyplot as plt
import numpy as np
import os
import socket



try:
    from mintpy.utils.time_func import prep_model
except ImportError:
    prep_model = None


# %%
def calc_los_unit_vector(inc_deg, az_deg):
    inc = np.deg2rad(inc_deg)
    az = np.deg2rad(az_deg)
    return np.sin(inc) * np.cos(az), np.sin(inc) * np.sin(az), np.cos(inc)


# %%
def okada85_surface(
    x_obs,
    y_obs,
    x0,
    y0,
    depth,
    length,
    width,
    strike_deg,
    dip_deg,
    strike_slip=0.0,
    dip_slip=0.0,
    opening=0.0,
    poisson=0.25,
):
    """
    Compute 3D surface displacement (uE, uN, uU) from a finite rectangular
    dislocation in an elastic half-space using Okada (1985, BSSA, Vol. 75,
    No. 4, pp. 1135-1154).

    Parameters
    ----------
    x_obs, y_obs : array_like
        Observation point coordinates in meters (e.g., UTM Easting, Northing).
    x0, y0 : float
        Coordinates of the fault patch center in meters (UTM Easting, Northing).
    depth : float
        Depth to the center of the fault patch in meters (positive downward).
    length : float
        Along-strike length of the rectangular fault patch in meters (L).
    width : float
        Down-dip width of the rectangular fault patch in meters (W).
    strike_deg : float
        Fault strike angle in degrees clockwise from North (0 to 360).
        Hanging wall is to the right when looking along strike.
    dip_deg : float
        Fault dip angle in degrees from horizontal (0 to 90).
    strike_slip : float, optional
        Strike-slip component U1 in meters (positive = left-lateral).
    dip_slip : float, optional
        Dip-slip component U2 in meters (positive = reverse / thrust).
    opening : float, optional
        Tensile opening component U3 in meters (positive = opening).
    poisson : float, optional
        Poisson's ratio (default 0.25, i.e., lambda = mu).

    Returns
    -------
    uE, uN, uU : ndarray
        Surface displacement components in meters (East, North, Up) matching
        the shape of x_obs and y_obs.
    """
    x_obs = np.asarray(x_obs, dtype=np.float64)
    y_obs = np.asarray(y_obs, dtype=np.float64)

    strike = np.deg2rad(strike_deg)
    dip = np.deg2rad(dip_deg)

    # Elastic constant factor (1 - 2 * nu) = mu / (lambda + mu)
    alp = 1.0 - 2.0 * poisson

    sin_dip = np.sin(dip)
    cos_dip = np.cos(dip)
    sin_str = np.sin(strike)
    cos_str = np.cos(strike)

    # Check for vertical fault singularity (cos(dip) -> 0)
    is_vertical = np.abs(cos_dip) < 1e-12

    # Rotate observation coordinates relative to fault center into fault-aligned frame:
    # x_f: along strike; y_f: updip horizontal (perpendicular to strike, left of strike)
    dx = x_obs - x0
    dy = y_obs - y0
    x_f = dx * sin_str + dy * cos_str
    y_f = -dx * cos_str + dy * sin_str

    # Convert center-referenced coordinates to Okada's lower-edge-referenced frame
    # In Okada (1985), c is depth to bottom edge, x in [-L/2, L/2], p = y*cos(dip) + d*sin(dip)
    half_L = 0.5 * length
    half_W = 0.5 * width
    d_bottom = depth + half_W * sin_dip
    y_shifted = y_f + half_W * cos_dip

    p = y_shifted * cos_dip + d_bottom * sin_dip
    q = y_shifted * sin_dip - d_bottom * cos_dip

    def _chinnery_eval(xi, eta):
        """Evaluate Okada (1985) kernel functions f1, f2, f3 at (xi, eta)."""
        R = np.sqrt(xi**2 + eta**2 + q**2)
        R = np.maximum(R, 1e-12)

        y_tilde = eta * cos_dip + q * sin_dip
        d_tilde = eta * sin_dip - q * cos_dip

        # Avoid log(0) singularities along fault edges
        R_plus_xi = np.maximum(R + xi, 1e-12)
        R_plus_eta = np.maximum(R + eta, 1e-12)
        R_plus_d = np.maximum(R + d_tilde, 1e-12)

        ln_R_eta = np.log(R_plus_eta)
        ln_R_xi = np.log(R_plus_xi)

        # Compute I1..I5 (Eqs. 28-30 in Okada 1985)
        if is_vertical:
            I5 = -alp * xi * sin_dip / R_plus_d
            I4 = -alp * q / R_plus_d
            I3 = 0.5 * alp * (eta / R_plus_d + y_tilde * q / (R_plus_d**2) - ln_R_eta)
            I2 = alp * (-ln_R_eta) - I3
            I1 = -0.5 * alp * xi * q / (R_plus_d**2)
        else:
            tan_dip = sin_dip / cos_dip
            X = np.sqrt(xi**2 + q**2)
            # Handle xi == 0 cleanly in atan2
            I5 = (
                alp
                * (2.0 / cos_dip)
                * np.arctan2(
                    eta * (X + q * cos_dip) + X * (R + X) * sin_dip,
                    xi * (R + X) * cos_dip,
                )
            )
            I5 = np.where(np.abs(xi) < 1e-12, 0.0, I5)
            I4 = (alp / cos_dip) * (ln_R_d - sin_dip * ln_R_eta)
            I3 = alp * (y_tilde / (cos_dip * R_plus_d) - ln_R_eta) + tan_dip * I4
            I2 = alp * (-ln_R_eta) - I3
            I1 = alp * (-xi / (cos_dip * R_plus_d)) - tan_dip * I5

        # Common terms
        atan_term = np.arctan2(xi * eta, q * R)
        atan_term = np.where(np.abs(q) < 1e-12, 0.0, atan_term)
        R_R_eta = R * R_plus_eta
        R_R_xi = R * R_plus_xi

        ux = np.zeros_like(R)
        uy = np.zeros_like(R)
        uz = np.zeros_like(R)

        # 1. Strike-slip contribution (Eq. 25)
        if strike_slip != 0.0:
            ux += -strike_slip / (2.0 * np.pi) * (
                xi * q / R_R_eta + atan_term + I1 * sin_dip
            )
            uy += -strike_slip / (2.0 * np.pi) * (
                y_tilde * q / R_R_eta + q * cos_dip / R_plus_eta + I2 * sin_dip
            )
            uz += -strike_slip / (2.0 * np.pi) * (
                d_tilde * q / R_R_eta + q * sin_dip / R_plus_eta + I4 * sin_dip
            )

        # 2. Dip-slip contribution (Eq. 26)
        if dip_slip != 0.0:
            ux += -dip_slip / (2.0 * np.pi) * (
                q / R - I3 * sin_dip * cos_dip
            )
            uy += -dip_slip / (2.0 * np.pi) * (
                y_tilde * q / R_R_xi + cos_dip * atan_term - I1 * sin_dip * cos_dip
            )
            uz += -dip_slip / (2.0 * np.pi) * (
                d_tilde * q / R_R_xi + sin_dip * atan_term - I5 * sin_dip * cos_dip
            )

        # 3. Tensile opening contribution (Eq. 27)
        if opening != 0.0:
            ux += opening / (2.0 * np.pi) * (
                q**2 / R_R_eta - I3 * (sin_dip**2)
            )
            uy += opening / (2.0 * np.pi) * (
                -d_tilde * q / R_R_xi
                - sin_dip * (xi * q / R_R_eta - atan_term)
                - I1 * (sin_dip**2)
            )
            uz += opening / (2.0 * np.pi) * (
                y_tilde * q / R_R_xi
                + cos_dip * (xi * q / R_R_eta - atan_term)
                - I5 * (sin_dip**2)
            )

        return ux, uy, uz

    # Chinnery's notation: f(xi, eta)|| = f(x + L/2, p) - f(x + L/2, p - W)
    #                                    - f(x - L/2, p) + f(x - L/2, p - W)
    ux1, uy1, uz1 = _chinnery_eval(x_f + half_L, p)
    ux2, uy2, uz2 = _chinnery_eval(x_f + half_L, p - width)
    ux3, uy3, uz3 = _chinnery_eval(x_f - half_L, p)
    ux4, uy4, uz4 = _chinnery_eval(x_f - half_L, p - width)

    ux_f = ux1 - ux2 - ux3 + ux4
    uy_f = uy1 - uy2 - uy3 + uy4
    uz_f = uz1 - uz2 - uz3 + uz4

    # Rotate displacements from fault-aligned frame back to geographic (East, North, Up)
    uE = ux_f * sin_str - uy_f * cos_str
    uN = ux_f * cos_str + uy_f * sin_str
    uU = uz_f

    return uE, uN, uU


# %%
# def createModelStackHdf5(
#     fnameStackObs,
#     fnameGeom,
#     fnameModParams,
#     fnameModStack,
#     datasetDict=None,
#     metadataDict=None,
# ):
#     """Create a new HDF5 stack containing synthetic modeled unwrapped phase
#     for a 1st-order linear model (velocity + intercept) using pure NumPy and h5py.
#     """
#     # 1. Read baseline metadata and datasets from reference stack
#     meta = readfile.read_attribute(fnameStackObs)
#     if metadataDict:
#         meta.update(metadataDict)

#     writeDict = {}
#     obsDsNames = readfile.get_dataset_list(fnameStackObs)
#     for ds_name in obsDsNames:
#         data_arr, _ = readfile.read(fnameStackObs, datasetName=ds_name)
#         writeDict[ds_name] = data_arr

#     # Inject explicit user datasets if provided
#     if datasetDict:
#         for dsName, dsData in datasetDict.items():
#             writeDict[dsName] = np.asarray(dsData, dtype=np.float32)

#     # 2. Extract date pairs directly from HDF5 file (handles shape=(N, 2))
#     with h5py.File(fnameStackObs, "r") as h5f:
#         if "date" in h5f:
#             raw_dates = h5f["date"][:]
#         elif "date12" in h5f:
#             raw_dates = h5f["date12"][:]
#         else:
#             raise KeyError("Neither 'date' nor 'date12' dataset found in stack file.")

#     date12List = []
#     # If array is 2D with shape (N, 2)
#     if raw_dates.ndim == 2 and raw_dates.shape[1] == 2:
#         for row in raw_dates:
#             d1 = row[0].decode("utf-8") if isinstance(row[0], bytes) else str(row[0])
#             d2 = row[1].decode("utf-8") if isinstance(row[1], bytes) else str(row[1])
#             date12List.append(f"{d1}_{d2}")
#     else:
#         # If array is 1D
#         for item in raw_dates:
#             s = item.decode("utf-8") if isinstance(item, bytes) else str(item)
#             date12List.append(s)

#         # Convert 1D single dates to consecutive pairs if no '_' exists
#         if len(date12List) > 0 and "_" not in date12List[0]:
#             single_dates = date12List
#             date12List = [
#                 f"{single_dates[i]}_{single_dates[i+1]}"
#                 for i in range(len(single_dates) - 1)
#             ]

#     # 3. Read model parameter datasets ('velocity' and optional 'intercept')
#     modelDsNames = readfile.get_dataset_list(fnameModParams)

#     velocity, _ = readfile.read(fnameModParams, datasetName="velocity")
#     writeDict["velocity"] = velocity

#     if "intercept" in modelDsNames:
#         intercept, _ = readfile.read(fnameModParams, datasetName="intercept")
#         writeDict["intercept"] = intercept

#     # 4. Calculate temporal baseline dt (years) for each pair
#     numIfgs = len(date12List)
#     dt_years = np.zeros(numIfgs, dtype=np.float32)

#     for i, d12 in enumerate(date12List):
#         d1_str, d2_str = d12.split("_")
#         t1 = datetime.strptime(d1_str, "%Y%m%d")
#         t2 = datetime.strptime(d2_str, "%Y%m%d")
#         dt_years[i] = (t2 - t1).days / 365.25

#     # 5. Calculate modeled phase stack: phase = velocity * dt * (-4 * pi / wavelength)
#     wavelength = float(meta.get("WAVELENGTH", 0.0554658))
#     phase_scale = -4.0 * np.pi / wavelength

#     clean_velocity = np.nan_to_num(velocity, nan=0.0)
#     modeledPhase = (
#         dt_years[:, np.newaxis, np.newaxis]
#         * clean_velocity[np.newaxis, :, :]
#         * phase_scale
#     )

#     # 6. Apply pixel mask ONLY where velocity itself is NaN
#     vel_mask = np.isnan(velocity)
#     modeledPhase[:, vel_mask] = np.nan

#     # Standardize output dataset name
#     writeDict["unwrapPhaseModeled"] = modeledPhase.astype(np.float32)

#     # 7. Write output file
#     writefile.write(
#         datasetDict=writeDict,
#         out_file=fnameModStack,
#         metadata=meta,
#         ref_file=fnameStackObs,
#     )

#     print(f"Successfully generated HDF5 stack: {fnameModStack}")
#     return fnameModStack

# %%
def createModelStackHdf5(
    fnameStackObs,
    fnameGeom,
    fnameModStack,
    modelType="velocity",
    modelParams=None,
    datasetDict=None,
    metadataDict=None,
):
    """Create a new HDF5 stack containing synthetic modeled unwrapped phase
    using selectable forward models:
      - 'velocity' : 1st-order linear LOS velocity (+ optional intercept)
      - 'okada'    : Okada (1985) rectangular dislocation projected to LOS
      - callable   : custom function fn(X, Y, dt_years, los_vec, meta, params) -> (N, H, W) rad
    """
    # 1. Read baseline metadata and datasets from reference stack
    meta = readfile.read_attribute(fnameStackObs)
    if metadataDict:
        meta.update(metadataDict)

    writeDict = {}
    for ds_name in readfile.get_dataset_list(fnameStackObs):
        data_arr, _ = readfile.read(fnameStackObs, datasetName=ds_name)
        writeDict[ds_name] = data_arr

    # Inject explicit user datasets if provided
    if datasetDict:
        for dsName, dsData in datasetDict.items():
            writeDict[dsName] = np.asarray(dsData, dtype=np.float32)

    # 2. Extract date pairs directly from HDF5 file
    with h5py.File(fnameStackObs, "r") as h5f:
        if "date" in h5f:
            raw_dates = h5f["date"][:]
        elif "date12" in h5f:
            raw_dates = h5f["date12"][:]
        else:
            raise KeyError("Neither 'date' nor 'date12' dataset found in stack file.")

    date12List = []
    if raw_dates.ndim == 2 and raw_dates.shape[1] == 2:
        for row in raw_dates:
            d1 = row[0].decode("utf-8") if isinstance(row[0], bytes) else str(row[0])
            d2 = row[1].decode("utf-8") if isinstance(row[1], bytes) else str(row[1])
            date12List.append(f"{d1}_{d2}")
    else:
        for item in raw_dates:
            s = item.decode("utf-8") if isinstance(item, bytes) else str(item)
            date12List.append(s)

        if len(date12List) > 0 and "_" not in date12List[0]:
            single_dates = date12List
            date12List = [
                f"{single_dates[i]}_{single_dates[i + 1]}"
                for i in range(len(single_dates) - 1)
            ]

    # 3. Calculate temporal baseline dt (years) for each pair
    numIfgs = len(date12List)
    dt_years = np.zeros(numIfgs, dtype=np.float64)
    for i, d12 in enumerate(date12List):
        d1_str, d2_str = d12.split("_")
        t1 = datetime.strptime(d1_str, "%Y%m%d")
        t2 = datetime.strptime(d2_str, "%Y%m%d")
        dt_years[i] = (t2 - t1).days / 365.25

    wavelength = float(meta.get("WAVELENGTH", 0.0554658))
    phase_scale = -4.0 * np.pi / wavelength

    # Build valid pixel mask from observed stack (finite and != NO_DATA_VALUE)
    obs_stack = writeDict["unwrapPhase"]
    _, length, width = obs_stack.shape
    no_data_val = float(meta["NO_DATA_VALUE"]) if "NO_DATA_VALUE" in meta else None

    valid_mask = np.any(np.isfinite(obs_stack), axis=0)
    if no_data_val is not None and not np.isnan(no_data_val):
        valid_mask &= np.any(obs_stack != no_data_val, axis=0)

    # 4. Dispatch forward model
    if isinstance(modelType, str) and modelType.lower() == "velocity":
        if not isinstance(modelParams, str):
            raise ValueError("For modelType='velocity', modelParams must be the path to velocity.h5.")

        modelDsNames = readfile.get_dataset_list(modelParams)
        velocity, _ = readfile.read(modelParams, datasetName="velocity")
        writeDict["velocity"] = velocity

        intercept = None
        if "intercept" in modelDsNames:
            intercept, _ = readfile.read(modelParams, datasetName="intercept")
            writeDict["intercept"] = intercept

        clean_velocity = np.nan_to_num(velocity, nan=0.0)
        modeledPhase = (
            dt_years[:, np.newaxis, np.newaxis]
            * clean_velocity[np.newaxis, :, :]
            * phase_scale
        )
        if intercept is not None:
            modeledPhase += np.nan_to_num(intercept, nan=0.0)[np.newaxis, :, :] * phase_scale

        modeledPhase[:, np.isnan(velocity)] = np.nan

    elif isinstance(modelType, str) and modelType.lower() == "okada":
        if not isinstance(modelParams, dict):
            raise ValueError("For modelType='okada', modelParams must be a dict of fault parameters.")

        # Build UTM coordinate grids and LOS unit vectors
        x = float(meta["X_FIRST"]) + np.arange(width) * float(meta["X_STEP"])
        y = float(meta["Y_FIRST"]) + np.arange(length) * float(meta["Y_STEP"])
        X, Y = np.meshgrid(x, y)

        inc = readfile.read(fnameGeom, datasetName="incidenceAngle")[0]
        az = readfile.read(fnameGeom, datasetName="azimuthAngle")[0]
        ve, vn, vu = calc_los_unit_vector(inc, az)

        valid_mask &= np.isfinite(ve) & np.isfinite(vn) & np.isfinite(vu)

        # Evaluate Okada 3D displacement/velocity (m or m/yr) only on valid pixels
        uE_val, uN_val, uU_val = okada85_surface(
            X[valid_mask],
            Y[valid_mask],
            x0=modelParams["x0"],
            y0=modelParams["y0"],
            depth=modelParams["depth"],
            length=modelParams["length"],
            width=modelParams["width"],
            strike_deg=modelParams["strike_deg"],
            dip_deg=modelParams["dip_deg"],
            strike_slip=modelParams.get("strike_slip", 0.0),
            dip_slip=modelParams.get("dip_slip", 0.0),
            opening=modelParams.get("opening", 0.0),
            poisson=modelParams.get("poisson", 0.25),
        )

        # Project 3D vector onto LOS (positive = toward satellite)
        los_val = (
            uE_val * ve[valid_mask]
            + uN_val * vn[valid_mask]
            + uU_val * vu[valid_mask]
        )

        los_2d = np.full((length, width), np.nan, dtype=np.float64)
        los_2d[valid_mask] = los_val

        # Store 3D modeled components in output HDF5 for inspection
        for comp_name, comp_val in [("modelEast", uE_val), ("modelNorth", uN_val), ("modelUp", uU_val)]:
            comp_2d = np.full((length, width), np.nan, dtype=np.float32)
            comp_2d[valid_mask] = comp_val
            writeDict[comp_name] = comp_2d

        # Scale by dt_years if rate-based (default True), or treat as static step if False
        is_rate = modelParams.get("is_rate", True)
        if is_rate:
            modeledPhase = dt_years[:, None, None] * los_2d[None, :, :] * phase_scale
        else:
            modeledPhase = np.broadcast_to(los_2d * phase_scale, (numIfgs, length, width)).copy()

    elif callable(modelType):
        # Generic custom model function:
        # signature: fn(X, Y, dt_years, los_vec, meta, modelParams) -> modeledPhase (N, H, W) in rad
        x = float(meta["X_FIRST"]) + np.arange(width) * float(meta["X_STEP"])
        y = float(meta["Y_FIRST"]) + np.arange(length) * float(meta["Y_STEP"])
        X, Y = np.meshgrid(x, y)

        inc = readfile.read(fnameGeom, datasetName="incidenceAngle")[0]
        az = readfile.read(fnameGeom, datasetName="azimuthAngle")[0]
        ve, vn, vu = ut.calc_los_unit_vector(inc, az)

        modeledPhase = modelType(X, Y, dt_years, (ve, vn, vu), meta, modelParams)

    else:
        raise ValueError(
            f"Unsupported modelType={modelType!r}. Expected 'velocity', 'okada', or a callable."
        )

    # 5. Re-reference modeled phase to REF_Y, REF_X if present in metadata
    if "REF_Y" in meta and "REF_X" in meta:
        ref_y, ref_x = int(meta["REF_Y"]), int(meta["REF_X"])
        ref_phase = modeledPhase[:, ref_y : ref_y + 1, ref_x : ref_x + 1]
        if np.all(np.isfinite(ref_phase)):
            modeledPhase = modeledPhase - ref_phase

    # Standardize output dataset name
    writeDict["unwrapPhaseModeled"] = modeledPhase.astype(np.float32)

    # 6. Write output file safely on network mounts (remove existing file first)
    if os.path.exists(fnameModStack):
        os.remove(fnameModStack)

    writefile.write(
        datasetDict=writeDict,
        out_file=fnameModStack,
        metadata=meta,
        ref_file=fnameStackObs,
    )

    print(f"Successfully generated HDF5 stack ({modelType}): {fnameModStack}")
    return fnameModStack


# %%
import copy
import os
from datetime import datetime

import h5py
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator
import numpy as np
from mintpy.utils import readfile, writefile


def calc_los_unit_vector(inc_deg, az_deg):
    """Compute ground-to-satellite LOS unit vector (ve, vn, vu) from MintPy
    incidenceAngle (deg from vertical) and azimuthAngle (deg CCW from East).
    """
    inc = np.deg2rad(inc_deg)
    az = np.deg2rad(az_deg)
    ve = np.sin(inc) * np.cos(az)
    vn = np.sin(inc) * np.sin(az)
    vu = np.cos(inc)
    return ve, vn, vu


def okada85_surface(
    x_obs,
    y_obs,
    x0,
    y0,
    depth,
    length,
    width,
    strike_deg,
    dip_deg,
    strike_slip=0.0,
    dip_slip=0.0,
    opening=0.0,
    poisson=0.25,
):
    """Compute 3D surface displacement (uE, uN, uU) from a finite rectangular
    dislocation in an elastic half-space using Okada (1985, BSSA, Vol. 75,
    No. 4, pp. 1135-1154).
    """
    x_obs = np.asarray(x_obs, dtype=np.float64)
    y_obs = np.asarray(y_obs, dtype=np.float64)

    strike = np.deg2rad(strike_deg)
    dip = np.deg2rad(dip_deg)
    alp = 1.0 - 2.0 * poisson

    sin_dip = np.sin(dip)
    cos_dip = np.cos(dip)
    sin_str = np.sin(strike)
    cos_str = np.cos(strike)

    is_vertical = np.abs(cos_dip) < 1e-12

    # Rotate observation coordinates relative to fault center into fault-aligned frame
    dx = x_obs - x0
    dy = y_obs - y0
    x_f = dx * sin_str + dy * cos_str
    y_f = -dx * cos_str + dy * sin_str

    # Convert center-referenced coordinates to Okada's lower-edge-referenced frame
    half_L = 0.5 * length
    half_W = 0.5 * width
    d_bottom = depth + half_W * sin_dip
    y_shifted = y_f + half_W * cos_dip

    p = y_shifted * cos_dip + d_bottom * sin_dip
    q = y_shifted * sin_dip - d_bottom * cos_dip

    def _chinnery_eval(xi, eta):
        R = np.sqrt(xi**2 + eta**2 + q**2)
        R = np.maximum(R, 1e-12)

        y_tilde = eta * cos_dip + q * sin_dip
        d_tilde = eta * sin_dip - q * cos_dip

        R_plus_xi = np.maximum(R + xi, 1e-12)
        R_plus_eta = np.maximum(R + eta, 1e-12)
        R_plus_d = np.maximum(R + d_tilde, 1e-12)

        ln_R_eta = np.log(R_plus_eta)
        ln_R_xi = np.log(R_plus_xi)
        ln_R_d = np.log(R_plus_d)

        if is_vertical:
            I5 = -alp * xi * sin_dip / R_plus_d
            I4 = -alp * q / R_plus_d
            I3 = 0.5 * alp * (eta / R_plus_d + y_tilde * q / (R_plus_d**2) - ln_R_eta)
            I2 = alp * (-ln_R_eta) - I3
            I1 = -0.5 * alp * xi * q / (R_plus_d**2)
        else:
            tan_dip = sin_dip / cos_dip
            X = np.sqrt(xi**2 + q**2)
            I5 = (
                alp
                * (2.0 / cos_dip)
                * np.arctan2(
                    eta * (X + q * cos_dip) + X * (R + X) * sin_dip,
                    xi * (R + X) * cos_dip,
                )
            )
            I5 = np.where(np.abs(xi) < 1e-12, 0.0, I5)
            I4 = (alp / cos_dip) * (ln_R_d - sin_dip * ln_R_eta)
            I3 = alp * (y_tilde / (cos_dip * R_plus_d) - ln_R_eta) + tan_dip * I4
            I2 = alp * (-ln_R_eta) - I3
            I1 = alp * (-xi / (cos_dip * R_plus_d)) - tan_dip * I5

        atan_term = np.arctan2(xi * eta, q * R)
        atan_term = np.where(np.abs(q) < 1e-12, 0.0, atan_term)
        R_R_eta = R * R_plus_eta
        R_R_xi = R * R_plus_xi

        ux = np.zeros_like(R)
        uy = np.zeros_like(R)
        uz = np.zeros_like(R)

        if strike_slip != 0.0:
            ux += -strike_slip / (2.0 * np.pi) * (
                xi * q / R_R_eta + atan_term + I1 * sin_dip
            )
            uy += -strike_slip / (2.0 * np.pi) * (
                y_tilde * q / R_R_eta + q * cos_dip / R_plus_eta + I2 * sin_dip
            )
            uz += -strike_slip / (2.0 * np.pi) * (
                d_tilde * q / R_R_eta + q * sin_dip / R_plus_eta + I4 * sin_dip
            )

        if dip_slip != 0.0:
            ux += -dip_slip / (2.0 * np.pi) * (q / R - I3 * sin_dip * cos_dip)
            uy += -dip_slip / (2.0 * np.pi) * (
                y_tilde * q / R_R_xi + cos_dip * atan_term - I1 * sin_dip * cos_dip
            )
            uz += -dip_slip / (2.0 * np.pi) * (
                d_tilde * q / R_R_xi + sin_dip * atan_term - I5 * sin_dip * cos_dip
            )

        if opening != 0.0:
            ux += opening / (2.0 * np.pi) * (q**2 / R_R_eta - I3 * (sin_dip**2))
            uy += opening / (2.0 * np.pi) * (
                -d_tilde * q / R_R_xi
                - sin_dip * (xi * q / R_R_eta - atan_term)
                - I1 * (sin_dip**2)
            )
            uz += opening / (2.0 * np.pi) * (
                y_tilde * q / R_R_xi
                + cos_dip * (xi * q / R_R_eta - atan_term)
                - I5 * (sin_dip**2)
            )

        return ux, uy, uz

    ux1, uy1, uz1 = _chinnery_eval(x_f + half_L, p)
    ux2, uy2, uz2 = _chinnery_eval(x_f + half_L, p - width)
    ux3, uy3, uz3 = _chinnery_eval(x_f - half_L, p)
    ux4, uy4, uz4 = _chinnery_eval(x_f - half_L, p - width)

    ux_f = ux1 - ux2 - ux3 + ux4
    uy_f = uy1 - uy2 - uy3 + uy4
    uz_f = uz1 - uz2 - uz3 + uz4

    # Rotate displacements from fault-aligned frame back to geographic (East, North, Up)
    uE = ux_f * sin_str - uy_f * cos_str
    uN = ux_f * cos_str + uy_f * sin_str
    uU = uz_f

    return uE, uN, uU



# %%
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



# %%
def okada3(x_obs, y_obs, x0, y0, depth, nu, dV, width, Gshear=30e9):
    """
    Compute 3D surface displacement (uE, uN, uU) from three mutually orthogonal
    square tensile dislocations intersecting at center (x0, y0, depth).

    Approximates an isotropic volume change dV using three orthogonal square
    patches of side length `width`, each with tensile opening:
        opening = dV / (width * width) / 3.0

    Parameters
    ----------
    x_obs, y_obs : array_like
        Observation point coordinates in meters (UTM Easting, Northing).
    x0, y0 : float
        Center coordinates of the intersecting patches in meters.
    depth : float
        Depth to the center of the intersecting patches in meters (positive downward).
    nu : float
        Poisson's ratio (e.g., 0.25).
    dV : float
        Total volume change in cubic meters (m^3).
    width : float
        Side length of each square fault patch in meters (length = width).
    Gshear : float, optional
        Shear modulus in Pa (default 30e9 Pa; retained for interface compatibility).

    Returns
    -------
    uE, uN, uU : ndarray
        Total surface displacement components in meters (East, North, Up).
    """
    if width <= 0.0:
        raise ValueError("width must be positive.")
    if Gshear <= 0.0:
        raise ValueError("Gshear must be positive.")

    opening_each = (dV / (width * width)) / 3.0

    # Three orthogonal square planes centered at (x0, y0, depth):
    # 1. Horizontal plane (dip = 0 deg) -> vertical opening
    # 2. Vertical plane striking North (strike = 0 deg, dip = 90 deg) -> E-W opening
    # 3. Vertical plane striking East (strike = 90 deg, dip = 90 deg) -> N-S opening
    orientations = [
        (0.0, 0.0),
        (0.0, 90.0),
        (90.0, 90.0),
    ]

    uE_total = np.zeros_like(np.asarray(x_obs, dtype=np.float64))
    uN_total = np.zeros_like(uE_total)
    uU_total = np.zeros_like(uE_total)

    for strike_deg, dip_deg in orientations:
        uE, uN, uU = okada85_surface(
            x_obs=x_obs,
            y_obs=y_obs,
            x0=x0,
            y0=y0,
            depth=depth,
            length=width,
            width=width,
            strike_deg=strike_deg,
            dip_deg=dip_deg,
            strike_slip=0.0,
            dip_slip=0.0,
            opening=opening_each,
            poisson=nu,
        )
        uE_total += uE
        uN_total += uN
        uU_total += uU

    return uE_total, uN_total, uU_total


# %%
def plot_stack_comparison(
    fnameStackObs,
    fnameModStack,
    dname,
    model_type=None,
    saveFigs=True,
):
    """Plot 1x3 maps (Observed, Modeled, Residual) in mm with UTM axes,
    model_type in the title, and dname / filename / date12 in the subtitle.
    """
    phaseObs, metaObs = readfile.read(fnameStackObs, datasetName="unwrapPhase")
    phaseMod, metaMod = readfile.read(fnameModStack, datasetName="unwrapPhaseModeled")
    date12_list = get_date12_list(fnameStackObs)

    if model_type is None:
        model_type = metaMod.get("MODEL_TYPE", "unknown")

    mod_basename = os.path.basename(fnameModStack)

    wavelength = float(metaObs.get("WAVELENGTH", 0.0554658))
    rad2mm = -(wavelength / (4.0 * np.pi)) * 1000.0

    no_data_val = metaObs.get("NO_DATA_VALUE", None)
    if no_data_val is not None:
        no_data_val = float(no_data_val)

    cmap = copy.copy(plt.get_cmap("RdBu_r"))
    cmap.set_bad(color="gray")

    n_rows, n_cols = phaseObs.shape[1], phaseObs.shape[2]
    x_first = float(metaObs["X_FIRST"])
    x_step = float(metaObs["X_STEP"])
    y_first = float(metaObs["Y_FIRST"])
    y_step = float(metaObs["Y_STEP"])

    extent = [
        x_first - 0.5 * x_step,
        x_first + (n_cols - 0.5) * x_step,
        y_first + (n_rows - 0.5) * y_step,
        y_first - 0.5 * y_step,
    ]

    def utm_superscript_formatter(val, pos):
        val_int = int(round(val))
        sign = "-" if val_int < 0 else ""
        thousands, rem = divmod(abs(val_int), 1000)
        if rem == 0:
            return rf"${sign}{thousands}^{{000}}$"
        return rf"${sign}{thousands}^{{{rem:03d}}}$"

    utm_formatter = FuncFormatter(utm_superscript_formatter)

    if saveFigs:
        os.makedirs(os.path.join(dname, "pic"), exist_ok=True)

    numIfgs = phaseObs.shape[0]
    print(f"Plotting maps for {numIfgs} interferograms ({model_type})...")

    for ifgIdx in range(numIfgs):
        date12 = date12_list[ifgIdx] if ifgIdx < len(date12_list) else f"pair_{ifgIdx + 1}"
        print(f"[{model_type}] Pair {ifgIdx + 1} of {numIfgs} {date12}")

        obs_slice = phaseObs[ifgIdx].copy()
        mod_slice = phaseMod[ifgIdx].copy()

        if no_data_val is not None and not np.isnan(no_data_val):
            obs_slice[obs_slice == no_data_val] = np.nan
            mod_slice[mod_slice == no_data_val] = np.nan

        obs_mm = obs_slice * rad2mm
        mod_mm = mod_slice * rad2mm
        res_mm = mod_mm - obs_mm

        valid_obs = obs_mm[np.isfinite(obs_mm)]
        if len(valid_obs) == 0:
            continue

        abs_lim = np.nanpercentile(np.abs(valid_obs), 99)
        vmin, vmax = -abs_lim, abs_lim

        fig, axes = plt.subplots(1, 3, figsize=(18, 5.6), sharex=True, sharey=True)

        # Figure title (model_type) + subtitle (dname, file name, date)
        fig.suptitle(
            f"InSAR Displacement Comparison — Model: {model_type}",
            fontsize=14,
            fontweight="bold",
            y=0.99,
        )
        fig.text(
            0.5,
            0.925,
            f"Directory: {dname}  |  File: {mod_basename}  |  Date: {date12} [{ifgIdx + 1}/{numIfgs}]",
            ha="center",
            va="top",
            fontsize=10.5,
            color="dimgray",
        )

        panels = [
            (obs_mm, "Observed Displacement"),
            (mod_mm, f"Modeled ({model_type})"),
            (res_mm, "Residual [Mod - Obs]"),
        ]

        for i, (ax, (data_slice, title)) in enumerate(zip(axes, panels)):
            im = ax.imshow(data_slice, cmap=cmap, vmin=vmin, vmax=vmax, extent=extent)
            ax.set_title(title, fontsize=11)
            ax.grid(False)

            ax.xaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 5, 10]))
            ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 5, 10]))

            ax.xaxis.set_major_formatter(utm_formatter)
            ax.yaxis.set_major_formatter(utm_formatter)
            ax.tick_params(axis="y", labelrotation=90)
            ax.set_xlabel("UTM Easting (m)")
            if i == 0:
                ax.set_ylabel("UTM Northing (m)")
            plt.colorbar(im, ax=ax, label="Displacement (mm)", fraction=0.046, pad=0.04)

        plt.tight_layout(rect=[0, 0, 1, 0.89])
        plt.show(fig)

        if saveFigs:
            out_pdf_name = os.path.join(dname, "pic", f"map3_{model_type}_{date12}.pdf")
            if os.path.exists(out_pdf_name):
                os.remove(out_pdf_name)
            fig.savefig(out_pdf_name, dpi=600, bbox_inches="tight", format="pdf")
            print(f"[{ifgIdx + 1}/{numIfgs}] Saved: {out_pdf_name}")

        plt.close(fig)


# %%
def _get_grid_and_los(meta, fnameGeom, length, width):
    """Build UTM coordinate grids (X, Y) and ground-to-satellite LOS unit vectors."""
    x = float(meta["X_FIRST"]) + np.arange(width) * float(meta["X_STEP"])
    y = float(meta["Y_FIRST"]) + np.arange(length) * float(meta["Y_STEP"])
    X, Y = np.meshgrid(x, y)

    inc = readfile.read(fnameGeom, datasetName="incidenceAngle")[0]
    az = readfile.read(fnameGeom, datasetName="azimuthAngle")[0]
    ve, vn, vu = calc_los_unit_vector(inc, az)
    return X, Y, (ve, vn, vu)



# %%
def _project_3d_to_phase(
    uE_val, uN_val, uU_val, valid_mask, los_vec, dt_years, phase_scale, is_rate, writeDict
):
    """Scatter valid 3D vector components into 2D arrays, project to LOS, and scale to phase."""
    ve, vn, vu = los_vec
    shape = valid_mask.shape
    numIfgs = len(dt_years)

    los_2d = np.full(shape, np.nan, dtype=np.float64)
    los_2d[valid_mask] = (
        uE_val * ve[valid_mask]
        + uN_val * vn[valid_mask]
        + uU_val * vu[valid_mask]
    )

    for comp_name, comp_val in [("modelEast", uE_val), ("modelNorth", uN_val), ("modelUp", uU_val)]:
        comp_2d = np.full(shape, np.nan, dtype=np.float32)
        comp_2d[valid_mask] = comp_val
        writeDict[comp_name] = comp_2d

    if is_rate:
        return dt_years[:, None, None] * los_2d[None, :, :] * phase_scale
    return np.broadcast_to(los_2d * phase_scale, (numIfgs, *shape)).copy()



# %%
# Okada formulation 
# Gemini translated from Matlab
# Beauducel, F. (2014), Okada: Surface deformation due to a finite rectangular
# source, edited.
# https://www.mathworks.com/matlabcentral/fileexchange/25982-okada--surface-deformation-due-to-a-finite-rectangular-source
# The Okada [1985] model calculates analytical solution for surface deformation due
# to shear and tensile faults in an elastic half-space. This model is widely
# used to simulate ground deformation produced by local perturbation like
# tectonic faults (earthquakes) or volcanic dykes (magmatic intrusion). Given
# rectangular fault geometry (length, width, depth, strike, dip) and 3-component
# dislocation amplitude (rake, slip and open), it computes the displacements,
# tilts and strains at the free-surface. The proposed Matlab script is a literal
# transcription of the Okada's equations, except that it is transposed in a
# geographical referential (East, North, Up), where the fault is defined by a
# strike angle relative to the North, and dislocation parameters are given by:
# rake, slip and opening (instead of U1, U2, U3), following Aki & Richards
# [1980] definition. All coordinates and depth are relative to fault centroid.
# Lamé's constants λ and μ are replaced by Poisson's ratio ν (with a default
# value of 0.25 for isotropic medium), since the equations are independent of
# other elastic parameters. The equations are also vectorized for (x,y)
# coordinates and all input parameters except dip angle.

# To check the consistency of numerical calculations, run the script
# okada85_checklist.m, a transcription of table 2 cases 2, 3, and 4 checklist
# from [Okada, 1985] paper (needs also the roundsd.m function).

# See help for further details, syntax, example, and script comments for
# technical details.

def okada85(E, N, depth, strike, dip, length, width, rake, slip, open_, nu=0.25):
    """
    Direct Python translation of François Beauducel's okada85.m (v2.0).
    Computes surface displacements (uE, uN, uZ) due to a finite rectangular
    dislocation in an elastic half-space (Okada, 1985, BSSA 75(4), 1135-1154).

    Parameters
    ----------
    E, N : array_like
        Observation coordinates relative to the fault center (m).
    depth : float
        Depth to the fault center (m, positive downward).
    strike : float
        Strike angle in degrees clockwise from North.
    dip : float
        Dip angle in degrees from horizontal (0 <= dip <= 90).
    length : float
        Fault length along strike (m).
    width : float
        Fault width along dip (m).
    rake : float
        Rake angle in degrees counter-clockwise from strike.
    slip : float
        Dislocation slip magnitude along rake (m).
    open_ : float
        Tensile opening dislocation (m).
    nu : float, optional
        Poisson's ratio (default 0.25).

    Returns
    -------
    uE, uN, uZ : ndarray
        Surface displacements in East, North, and Up (m).
    """
    E = np.asarray(E, dtype=np.float64)
    N = np.asarray(N, dtype=np.float64)

    # Convert angles to radians
    strike_rad = np.deg2rad(strike)
    dip_rad = np.deg2rad(dip)
    rake_rad = np.deg2rad(rake)

    # Dislocation components (U1 = strike-slip, U2 = dip-slip, U3 = tensile opening)
    U1 = np.cos(rake_rad) * slip
    U2 = np.sin(rake_rad) * slip
    U3 = float(open_)

    # Convert fault-center coordinates (E, N, depth) to Okada's lower-edge frame
    d = depth + np.sin(dip_rad) * width / 2.0
    ec = E + np.cos(strike_rad) * np.cos(dip_rad) * width / 2.0
    nc = N - np.sin(strike_rad) * np.cos(dip_rad) * width / 2.0
    x = np.cos(strike_rad) * nc + np.sin(strike_rad) * ec
    y = np.sin(strike_rad) * nc - np.cos(strike_rad) * ec

    # Variable substitutions (Okada, 1985, p. 1140)
    p = y * np.cos(dip_rad) + d * np.sin(dip_rad)
    q = y * np.sin(dip_rad) - d * np.cos(dip_rad)

    ux = (
        -U1 / (2.0 * np.pi) * _chinnery(_ux_ss, x, p, length, width, q, dip_rad, nu)
        - U2 / (2.0 * np.pi) * _chinnery(_ux_ds, x, p, length, width, q, dip_rad, nu)
        + U3 / (2.0 * np.pi) * _chinnery(_ux_tf, x, p, length, width, q, dip_rad, nu)
    )

    uy = (
        -U1 / (2.0 * np.pi) * _chinnery(_uy_ss, x, p, length, width, q, dip_rad, nu)
        - U2 / (2.0 * np.pi) * _chinnery(_uy_ds, x, p, length, width, q, dip_rad, nu)
        + U3 / (2.0 * np.pi) * _chinnery(_uy_tf, x, p, length, width, q, dip_rad, nu)
    )

    uz = (
        -U1 / (2.0 * np.pi) * _chinnery(_uz_ss, x, p, length, width, q, dip_rad, nu)
        - U2 / (2.0 * np.pi) * _chinnery(_uz_ds, x, p, length, width, q, dip_rad, nu)
        + U3 / (2.0 * np.pi) * _chinnery(_uz_tf, x, p, length, width, q, dip_rad, nu)
    )

    # Rotate fault-frame displacements back to geographic (East, North, Up)
    uE = np.sin(strike_rad) * ux - np.cos(strike_rad) * uy
    uN = np.cos(strike_rad) * ux + np.sin(strike_rad) * uy
    uZ = uz

    return uE, uN, uZ


# ==============================================================================
# Beauducel's Chinnery and Sub-Functions (Okada 1985, Eqs. 25–30)
# ==============================================================================
def _chinnery(f, x, p, L, W, q, dip, nu):
    """Chinnery's notation: f(x,p)|| = f(x,p) - f(x,p-W) - f(x-L,p) + f(x-L,p-W)."""
    return (
        f(x + L / 2.0, p, q, dip, nu)
        - f(x + L / 2.0, p - W, q, dip, nu)
        - f(x - L / 2.0, p, q, dip, nu)
        + f(x - L / 2.0, p - W, q, dip, nu)
    )


def _ux_ss(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    u = xi * q / (R * (R + eta)) + _I1(xi, eta, q, dip, nu, R) * np.sin(dip)
    k = q != 0
    u = np.where(k, u + np.arctan((xi * eta) / np.where(k, q * R, 1.0)), u)
    return u


def _uy_ss(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    yt = eta * np.cos(dip) + q * np.sin(dip)
    return (
        yt * q / (R * (R + eta))
        + q * np.cos(dip) / (R + eta)
        + _I2(eta, q, dip, nu, R) * np.sin(dip)
    )


def _uz_ss(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    db = eta * np.sin(dip) - q * np.cos(dip)
    return (
        db * q / (R * (R + eta))
        + q * np.sin(dip) / (R + eta)
        + _I4(db, eta, q, dip, nu, R) * np.sin(dip)
    )


def _ux_ds(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    return q / R - _I3(eta, q, dip, nu, R) * np.sin(dip) * np.cos(dip)


def _uy_ds(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    yt = eta * np.cos(dip) + q * np.sin(dip)
    u = yt * q / (R * (R + xi)) - _I1(xi, eta, q, dip, nu, R) * np.sin(dip) * np.cos(dip)
    k = q != 0
    u = np.where(k, u + np.cos(dip) * np.arctan((xi * eta) / np.where(k, q * R, 1.0)), u)
    return u


def _uz_ds(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    db = eta * np.sin(dip) - q * np.cos(dip)
    u = db * q / (R * (R + xi)) - _I5(xi, eta, q, dip, nu, R, db) * np.sin(dip) * np.cos(dip)
    k = q != 0
    u = np.where(k, u + np.sin(dip) * np.arctan((xi * eta) / np.where(k, q * R, 1.0)), u)
    return u


def _ux_tf(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    return q**2 / (R * (R + eta)) - _I3(eta, q, dip, nu, R) * (np.sin(dip) ** 2)


def _uy_tf(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    db = eta * np.sin(dip) - q * np.cos(dip)
    u = (
        -db * q / (R * (R + xi))
        - np.sin(dip) * (xi * q / (R * (R + eta)))
        - _I1(xi, eta, q, dip, nu, R) * (np.sin(dip) ** 2)
    )
    k = q != 0
    u = np.where(k, u + np.sin(dip) * np.arctan((xi * eta) / np.where(k, q * R, 1.0)), u)
    return u


def _uz_tf(xi, eta, q, dip, nu):
    R = np.sqrt(xi**2 + eta**2 + q**2)
    yt = eta * np.cos(dip) + q * np.sin(dip)
    db = eta * np.sin(dip) - q * np.cos(dip)
    u = (
        yt * q / (R * (R + xi))
        + np.cos(dip) * (xi * q / (R * (R + eta)))
        - _I5(xi, eta, q, dip, nu, R, db) * (np.sin(dip) ** 2)
    )
    k = q != 0
    u = np.where(k, u - np.cos(dip) * np.arctan((xi * eta) / np.where(k, q * R, 1.0)), u)
    return u


def _I1(xi, eta, q, dip, nu, R):
    db = eta * np.sin(dip) - q * np.cos(dip)
    if np.abs(np.cos(dip)) > 1e-12:
        return (1.0 - 2.0 * nu) * (-xi / (np.cos(dip) * (R + db))) - (
            np.sin(dip) / np.cos(dip)
        ) * _I5(xi, eta, q, dip, nu, R, db)
    else:
        return -(1.0 - 2.0 * nu) / 2.0 * xi * q / ((R + db) ** 2)


def _I2(eta, q, dip, nu, R):
    return (1.0 - 2.0 * nu) * (-np.log(R + eta)) - _I3(eta, q, dip, nu, R)


def _I3(eta, q, dip, nu, R):
    yt = eta * np.cos(dip) + q * np.sin(dip)
    db = eta * np.sin(dip) - q * np.cos(dip)
    if np.abs(np.cos(dip)) > 1e-12:
        return (1.0 - 2.0 * nu) * (
            yt / (np.cos(dip) * (R + db)) - np.log(R + eta)
        ) + (np.sin(dip) / np.cos(dip)) * _I4(db, eta, q, dip, nu, R)
    else:
        return (
            (1.0 - 2.0 * nu)
            / 2.0
            * (eta / (R + db) + yt * q / ((R + db) ** 2) - np.log(R + eta))
        )


def _I4(db, eta, q, dip, nu, R):
    if np.abs(np.cos(dip)) > 1e-12:
        return (1.0 - 2.0 * nu) * (1.0 / np.cos(dip)) * (
            np.log(R + db) - np.sin(dip) * np.log(R + eta)
        )
    else:
        return -(1.0 - 2.0 * nu) * q / (R + db)


def _I5(xi, eta, q, dip, nu, R, db):
    X = np.sqrt(xi**2 + q**2)
    if np.abs(np.cos(dip)) > 1e-12:
        i5 = np.zeros_like(R)
        k = xi != 0
        denom = np.where(k, xi * (R + X) * np.cos(dip), 1.0)
        num = eta * (X + q * np.cos(dip)) + X * (R + X) * np.sin(dip)
        i5 = np.where(
            k,
            (1.0 - 2.0 * nu) * (2.0 / np.cos(dip)) * np.arctan(num / denom),
            0.0,
        )
        return i5
    else:
        return -(1.0 - 2.0 * nu) * xi * np.sin(dip) / (R + db)


# %%
def okada85_surface(
    x_obs,
    y_obs,
    x0,
    y0,
    depth,
    length,
    width,
    strike_deg,
    dip_deg,
    strike_slip=0.0,
    dip_slip=0.0,
    opening=0.0,
    poisson=0.25,
):
    """Adapter mapping (strike_slip, dip_slip, opening) to Beauducel's okada85()."""
    slip = np.hypot(strike_slip, dip_slip)
    rake = np.rad2deg(np.arctan2(dip_slip, strike_slip)) if slip > 0.0 else 0.0
    return okada85(
        E=np.asarray(x_obs) - x0,
        N=np.asarray(y_obs) - y0,
        depth=depth,
        strike=strike_deg,
        dip=dip_deg,
        length=length,
        width=width,
        rake=rake,
        slip=slip,
        open_=opening,
        nu=poisson,
    )


# %%
def plot_stack_comparison(
    fnameStackObs,
    fnameModStack,
    dname,
    model_type=None,
    saveFigs=True,
):
    """Plot 1x3 maps (Observed, Modeled, Residual) in mm with UTM axes,
    model_type in the title, and dname / filename / date12 in the subtitle.
    """
    phaseObs, metaObs = readfile.read(fnameStackObs, datasetName="unwrapPhase")
    phaseMod, metaMod = readfile.read(fnameModStack, datasetName="unwrapPhaseModeled")
    date12_list = get_date12_list(fnameStackObs)

    if model_type is None:
        model_type = metaMod.get("MODEL_TYPE", "unknown")

    mod_basename = os.path.basename(fnameModStack)

    wavelength = float(metaObs.get("WAVELENGTH", 0.0554658))
    rad2mm = -(wavelength / (4.0 * np.pi)) * 1000.0

    no_data_val = metaObs.get("NO_DATA_VALUE", None)
    if no_data_val is not None:
        no_data_val = float(no_data_val)

    cmap = copy.copy(plt.get_cmap("RdBu_r"))
    cmap.set_bad(color="gray")

    n_rows, n_cols = phaseObs.shape[1], phaseObs.shape[2]
    x_first = float(metaObs["X_FIRST"])
    x_step = float(metaObs["X_STEP"])
    y_first = float(metaObs["Y_FIRST"])
    y_step = float(metaObs["Y_STEP"])

    extent = [
        x_first - 0.5 * x_step,
        x_first + (n_cols - 0.5) * x_step,
        y_first + (n_rows - 0.5) * y_step,
        y_first - 0.5 * y_step,
    ]

    def utm_superscript_formatter(val, pos):
        val_int = int(round(val))
        sign = "-" if val_int < 0 else ""
        thousands, rem = divmod(abs(val_int), 1000)
        if rem == 0:
            return rf"${sign}{thousands}^{{000}}$"
        return rf"${sign}{thousands}^{{{rem:03d}}}$"

    utm_formatter = FuncFormatter(utm_superscript_formatter)

    if saveFigs:
        os.makedirs(os.path.join(dname, "pic"), exist_ok=True)

    numIfgs = phaseObs.shape[0]
    print(f"Plotting maps for {numIfgs} interferograms ({model_type})...")

    for ifgIdx in range(numIfgs):
        date12 = date12_list[ifgIdx] if ifgIdx < len(date12_list) else f"pair_{ifgIdx + 1}"
        print(f"[{model_type}] Pair {ifgIdx + 1} of {numIfgs} {date12}")

        obs_slice = phaseObs[ifgIdx].copy()
        mod_slice = phaseMod[ifgIdx].copy()

        if no_data_val is not None and not np.isnan(no_data_val):
            obs_slice[obs_slice == no_data_val] = np.nan
            mod_slice[mod_slice == no_data_val] = np.nan

        obs_mm = obs_slice * rad2mm
        mod_mm = mod_slice * rad2mm
        res_mm = mod_mm - obs_mm

        valid_obs = obs_mm[np.isfinite(obs_mm)]
        if len(valid_obs) == 0:
            continue

        abs_lim = np.nanpercentile(np.abs(valid_obs), 99)
        vmin, vmax = -abs_lim, abs_lim

        fig, axes = plt.subplots(1, 3, figsize=(18, 5.6), sharex=True, sharey=True)

        # Figure title (model_type) + subtitle (dname, file name, date)
        fig.suptitle(
            f"InSAR Displacement Comparison — Model: {model_type}",
            fontsize=14,
            fontweight="bold",
            y=0.99,
        )
        fig.text(
            0.5,
            0.925,
            f"Directory: {dname}  |  File: {mod_basename}  |  Date: {date12} [{ifgIdx + 1}/{numIfgs}]",
            ha="center",
            va="top",
            fontsize=10.5,
            color="dimgray",
        )

        panels = [
            (obs_mm, "Observed Displacement"),
            (mod_mm, f"Modeled ({model_type})"),
            (res_mm, "Residual [Mod - Obs]"),
        ]

        for i, (ax, (data_slice, title)) in enumerate(zip(axes, panels)):
            im = ax.imshow(data_slice, cmap=cmap, vmin=vmin, vmax=vmax, extent=extent)
            ax.set_title(title, fontsize=11)
            ax.grid(False)

            ax.xaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 5, 10]))
            ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 5, 10]))

            ax.xaxis.set_major_formatter(utm_formatter)
            ax.yaxis.set_major_formatter(utm_formatter)
            ax.tick_params(axis="y", labelrotation=90)
            ax.set_xlabel("UTM Easting (m)")
            if i == 0:
                ax.set_ylabel("UTM Northing (m)")
            plt.colorbar(im, ax=ax, label="Displacement (mm)", fraction=0.046, pad=0.04)

        plt.tight_layout(rect=[0, 0, 1, 0.89])
        plt.show(fig)

        if saveFigs:
            out_pdf_name = os.path.join(dname, "pic", f"map3_{model_type}_{date12}.pdf")
            if os.path.exists(out_pdf_name):
                os.remove(out_pdf_name)
            fig.savefig(out_pdf_name, dpi=600, bbox_inches="tight", format="pdf")
            print(f"[{ifgIdx + 1}/{numIfgs}] Saved: {out_pdf_name}")

        plt.close(fig)


# %%
## main logic here
saveFigs = True  # Set to True to save figures as PDF
hostname = socket.gethostname().lower()

if "kurt" in hostname:
    DataDirLocal = "/Volumes/feigl/insar"
else:
    DataDirLocal = "/data/insar"

# site = "SANEM"
# soln = "84"
# aord ='DESCENDING'

site = "MAULE"
soln = "91_2PAIRS"
aord ='DESCENDING'

dname = os.path.join(DataDirLocal, site, "SDK", f"{aord}", f"mintpy{soln}")

if not os.path.exists(dname):
    os.makedirs(dname, exist_ok=True)

fnameStackObs = os.path.join(dname, "inputs/ifgramStack.h5")
fnameStackMod = os.path.join(dname, "modeledIfgramStack.h5")
#fnameGeom = os.path.join(dname, "inputs/geometry.h5")
fnameGeom = os.path.join(dname, "inputs/geometryGeo.h5")
fnameModParams = os.path.join(dname, "velocity.h5")
fnameModStack = os.path.join(dname, "modeledIfgramStack.h5")

# 1. Read sample dataset to mirror shape (length, width, num_ifgrams)
data, meta = readfile.read(fnameStackObs, datasetName="unwrapPhase")
numIfgs, length, width = data.shape

# 2. Generate simulated model parameters (e.g., synthetic interferograms or residual stack)
modeledUnwrapPhase = np.zeros((numIfgs, length, width), dtype=np.float32)
modeledCoherence = np.ones((numIfgs, length, width), dtype=np.float32)

# 3. Populate dataset dictionary
datasetDict = {"unwrapPhase": modeledUnwrapPhase}
# omit "coherence": modeledCoherence

# 4. Call function to write new file

# center coordinates in UTM meters
Ecenter = 358000.0
Ncenter = 6005000.0

# %%
# Define model configurations keyed by modelType
models = {
    # constant velocity from mintpy fit
    "velocity": os.path.join(dname, "velocity.h5"),

    # Okada
    
    "okada": {
        "x0": Ecenter,
        "y0": Ncenter,
        "depth": 5000.0,
        "length": 8000.0,
        "width": 4000.0,
        "strike_deg": -35.0,
        "dip_deg": 0,
        "strike_slip": 0.0,
        "dip_slip": 0.0,
        "opening": 2.0,
        "is_rate": True,
    },
    "okada85_surface": {
        "x0": Ecenter,          # Fault center UTM Easting (m)
        "y0": Ncenter,          # Fault center UTM Northing (m)
        "depth": 5000.0,        # Depth to fault center (m, positive downward)
        "length": 8000.0,       # Fault length along strike (m)
        "width": 4000.0,        # Fault width down-dip (m)
        "strike_deg": -35.0,    # Strike azimuth (deg clockwise from North)
        "dip_deg": 0.0,         # Dip angle (deg from horizontal, 0..90)
        "strike_slip": 0.0,     # Strike-slip dislocation (m or m/yr; + = left-lateral)
        "dip_slip": 0.0,        # Dip-slip dislocation (m or m/yr; + = reverse)
        "opening": 2.0,         # Tensile opening dislocation (m or m/yr; + = opening)
        "poisson": 0.25,        # Poisson's ratio
        "is_rate": True,        # True: scale by dt_years; False: static step
    },
    "okada3": {
        "x0": Ecenter,
        "y0": Ncenter,
        "depth": 5000.0,
        "nu": 0.25,
        "dV": 1.0e7,
        "width": 3000.0,
        "Gshear": 30e9,
        "is_rate": True,
    },

}

for model_type, model_params in models.items():
    print(f"\n=== Running forward model: {model_type} ===")
    fnameModStack = os.path.join(dname, "inputs", f"ifgramStackModeled_{model_type}.h5")

    createModelStackHdf5(
        fnameStackObs=fnameStackObs,
        fnameGeom=fnameGeom,
        fnameModStack=fnameModStack,
        modelType=model_type,
        modelParams=model_params,
    )

    plot_stack_comparison(
        fnameStackObs=fnameStackObs,
        fnameModStack=fnameModStack,
        dname=dname,
        model_type=model_type,
        saveFigs=True,
    )
