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
from datetime import datetime

import h5py
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter, MaxNLocator
from mintpy.objects import ifgramStack
from mintpy.utils import readfile, writefile
from mintpy.utils.time_func import get_design_matrix4time_func
from scipy.stats import norm

try:
    from mintpy.utils.time_func import prep_model
except ImportError:
    prep_model = None


# %%
# ==============================================================================
# Helper Functions: Metadata, Geometry, and 3D-to-Phase Projection
# ==============================================================================
def get_date12_list(fnameStack):
    """Retrieve sorted list of 'YYYYMMDD_YYYYMMDD' pairs from a MintPy stack."""
    stack_obj = ifgramStack(fnameStack)
    stack_obj.open(print_msg=False)
    return stack_obj.date12List


def calc_los_unit_vector(inc_deg, az_deg):
    """Compute ground-to-satellite LOS unit vector [ve, vn, vu] from MintPy geometry angles.

    MintPy convention:
      - incidenceAngle: degrees from vertical (nadir)
      - azimuthAngle: degrees counter-clockwise from East (positive toward North)
    Positive dot product u . los indicates motion toward the satellite (range decrease).
    """
    inc = np.deg2rad(inc_deg)
    az = np.deg2rad(az_deg)
    ve = -np.sin(inc) * np.cos(az)
    vn = np.sin(inc) * np.sin(az)
    vu = np.cos(inc)
    return ve, vn, vu


def parse_time_func_meta(paramMeta):
    """Parse raw metadata dict into structured model dict expected by get_design_matrix4time_func."""
    if prep_model is not None:
        try:
            return prep_model(paramMeta)
        except Exception:
            pass

    # Default empty structure required by get_design_matrix4time_func
    model_dict = {
        "polynomial": 1,
        "periodic": [],
        "stepDate": [],
        "polyline": [],
        "exp": {},
        "log": {},
    }

    # Extract polynomial degree if present
    poly_val = paramMeta.get("mintpy.timeFunc.polynomial", paramMeta.get("polynomial", "1"))
    if str(poly_val).lower() not in ["no", "none", "auto", "false"]:
        try:
            model_dict["polynomial"] = int(poly_val)
        except ValueError:
            model_dict["polynomial"] = 1

    return model_dict


def _get_grid_and_los(meta, fnameGeom, length, width):
    """Build UTM coordinate grids (X, Y) and ground-to-satellite LOS unit vectors."""
    x = float(meta["X_FIRST"]) + np.arange(width) * float(meta["X_STEP"])
    y = float(meta["Y_FIRST"]) + np.arange(length) * float(meta["Y_STEP"])
    X, Y = np.meshgrid(x, y)

    geom_ds_names = readfile.get_dataset_list(fnameGeom)
    if "incidenceAngle" in geom_ds_names:
        inc = readfile.read(fnameGeom, datasetName="incidenceAngle")[0]
    else:
        inc_deg = float(meta.get("INCIDENCE_ANGLE", 34.0))
        inc = np.full((length, width), inc_deg, dtype=np.float32)

    if "azimuthAngle" in geom_ds_names:
        az = readfile.read(fnameGeom, datasetName="azimuthAngle")[0]
        ve, vn, vu = calc_los_unit_vector(inc, az)
    else:
        # Fallback to nominal satellite heading angle from stack metadata
        head_rad = np.deg2rad(float(meta.get("HEADING", -166.0)))
        inc_rad = np.deg2rad(inc)
        ve = -np.sin(inc_rad) * np.sin(head_rad)
        vn = -np.sin(inc_rad) * np.cos(head_rad)
        vu = np.cos(inc_rad)

    return X, Y, (ve, vn, vu)


def _project_3d_to_phase(
    uE_val, uN_val, uU_val, valid_mask, los_vec, dt_years, phase_scale, is_rate, writeDict
):
    """Scatter valid 3D vector components into 2D arrays, project to LOS, and scale to phase."""
    ve, vn, vu = los_vec
    shape = valid_mask.shape
    numIfgs = len(dt_years)

    # Project 3D displacement onto LOS (positive = motion toward satellite)
    los_2d = np.full(shape, np.nan, dtype=np.float64)
    los_2d[valid_mask] = (
        uE_val * ve[valid_mask]
        + uN_val * vn[valid_mask]
        + uU_val * vu[valid_mask]
    )

    # Save 3D modeled displacement components to output HDF5 dictionary
    for comp_name, comp_val in [("modelEast", uE_val), ("modelNorth", uN_val), ("modelUp", uU_val)]:
        comp_2d = np.full(shape, np.nan, dtype=np.float32)
        comp_2d[valid_mask] = comp_val
        writeDict[comp_name] = comp_2d

    # Scale by dt_years for rate-based models (m/yr or m^3/yr), or broadcast for static steps
    if is_rate:
        return dt_years[:, None, None] * los_2d[None, :, :] * phase_scale
    return np.broadcast_to(los_2d * phase_scale, (numIfgs, *shape)).copy()


# %%
# ==============================================================================
# Analytical Deformation Models: Mogi (1958) and Beauducel's Okada (1985)
# ==============================================================================
def mogi_3d(x_obs, y_obs, x0, y0, depth, dV, nu=0.25):
    """Analytical 3D surface displacement (uE, uN, uU) for a Mogi point volume source.

    Parameters
    ----------
    x_obs, y_obs : array_like
        Observation Easting and Northing coordinates (m).
    x0, y0 : float
        Source center Easting and Northing coordinates (m).
    depth : float
        Source depth d below free surface (m, positive downward).
    dV : float
        Volume change delta V (m^3 for static step, or m^3/yr when is_rate=True).
    nu : float, optional
        Poisson's ratio of the elastic half-space (default 0.25).

    Returns
    -------
    uE, uN, uU : ndarray
        3D surface displacement components in East, North, and Up (m or m/yr).
    """
    x_obs = np.asarray(x_obs, dtype=np.float64)
    y_obs = np.asarray(y_obs, dtype=np.float64)

    # Mogi source strength constant C = (1 - nu) * dV / pi
    C = ((1.0 - nu) / np.pi) * float(dV)

    # Horizontal offsets and slant distance R from source center to surface point
    dx = x_obs - x0
    dy = y_obs - y0
    R = np.sqrt(dx**2 + dy**2 + depth**2)
    R3 = np.maximum(R**3, 1e-30)

    # 3D displacement vector components in meters (or m/yr)
    uE = C * (dx / R3)
    uN = C * (dy / R3)
    uU = C * (depth / R3)

    return uE, uN, uU


def okada85(E, N, depth, strike, dip, length, width, rake, slip, open_, nu=0.25):
    """Direct Python translation of François Beauducel's okada85.m (v2.0).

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
    return -(1.0 - 2.0 * nu) * q / (R + db)


def _I5(xi, eta, q, dip, nu, R, db):
    X = np.sqrt(xi**2 + q**2)
    if np.abs(np.cos(dip)) > 1e-12:
        k = xi != 0
        denom = np.where(k, xi * (R + X) * np.cos(dip), 1.0)
        num = eta * (X + q * np.cos(dip)) + X * (R + X) * np.sin(dip)
        return np.where(
            k,
            (1.0 - 2.0 * nu) * (2.0 / np.cos(dip)) * np.arctan(num / denom),
            0.0,
        )
    return -(1.0 - 2.0 * nu) * xi * np.sin(dip) / (R + db)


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


def okada3(x_obs, y_obs, x0, y0, depth, nu, dV, width, Gshear=30e9):
    """Volume-source approximation using three mutually orthogonal square Okada patches
    intersecting at (x0, y0, depth), each opening by u3 = dV / (3 * width^2).
    """
    if width >= 2.0 * depth:
        raise ValueError(
            f"Patch width ({width} m) must be < 2 * depth ({2.0 * depth} m) so vertical patches stay subsurface."
        )

    # Split total volume change dV equally among 3 orthogonal square patches
    opening_patch = float(dV) / (3.0 * (float(width) ** 2))

    # 1. Horizontal sill (dip = 0 deg)
    uE1, uN1, uU1 = okada85_surface(
        x_obs, y_obs, x0, y0, depth, width, width,
        strike_deg=0.0, dip_deg=0.0, opening=opening_patch, poisson=nu,
    )
    # 2. Vertical N-S dike (strike = 0 deg, dip = 90 deg)
    uE2, uN2, uU2 = okada85_surface(
        x_obs, y_obs, x0, y0, depth, width, width,
        strike_deg=0.0, dip_deg=90.0, opening=opening_patch, poisson=nu,
    )
    # 3. Vertical E-W dike (strike = 90 deg, dip = 90 deg)
    uE3, uN3, uU3 = okada85_surface(
        x_obs, y_obs, x0, y0, depth, width, width,
        strike_deg=90.0, dip_deg=90.0, opening=opening_patch, poisson=nu,
    )

    return uE1 + uE2 + uE3, uN1 + uN2 + uN3, uU1 + uU2 + uU3


# %%
# ==============================================================================
# Forward-Modeling HDF5 Stack Generator
# ==============================================================================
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
      - 'velocity'        : linear LOS velocity (+ optional intercept) from velocity.h5
      - 'mogi'            : Mogi (1958) point volume-change source projected to LOS
      - 'okada'           : Okada (1985) rectangular dislocation projected to LOS
      - 'okada85_surface' : alias for 'okada'
      - 'okada3'          : Three orthogonal square Okada patches (volume source)
      - callable          : custom function fn(X, Y, dt_years, los_vec, meta, params) -> (N, H, W) rad
    """
    # 1. Read metadata/header attributes from the template stack file
    meta = readfile.read_attribute(fnameStackObs)
    if metadataDict:
        meta.update(metadataDict)

    model_label = modelType.__name__ if callable(modelType) else str(modelType)
    meta["MODEL_TYPE"] = model_label

    # 2. Copy baseline datasets from template stack and merge any extra datasets
    writeDict = {
        ds_name: readfile.read(fnameStackObs, datasetName=ds_name)[0]
        for ds_name in readfile.get_dataset_list(fnameStackObs)
    }
    if datasetDict:
        for dsName, dsData in datasetDict.items():
            writeDict[dsName] = np.asarray(dsData, dtype=np.float32)

    # 3. Compute interferogram temporal baselines in decimal years
    date12List = get_date12_list(fnameStackObs)
    dt_years = np.array(
        [
            (
                datetime.strptime(d.split("_")[1], "%Y%m%d")
                - datetime.strptime(d.split("_")[0], "%Y%m%d")
            ).days
            / 365.25
            for d in date12List
        ],
        dtype=np.float64,
    )

    # MintPy sign convention: positive motion toward satellite -> negative phase (rad)
    wavelength = float(meta.get("WAVELENGTH", 0.0554658))
    phase_scale = -4.0 * np.pi / wavelength

    # 4. Build spatial valid-pixel mask matching observed unwrapPhase stack
    obs_stack = writeDict["unwrapPhase"]
    _, length, width = obs_stack.shape
    no_data_val = float(meta["NO_DATA_VALUE"]) if "NO_DATA_VALUE" in meta else None

    valid_mask = np.any(np.isfinite(obs_stack), axis=0)
    if no_data_val is not None and not np.isnan(no_data_val):
        valid_mask &= np.any(obs_stack != no_data_val, axis=0)

    model_key = modelType.lower() if isinstance(modelType, str) else None

    # 5. Evaluate selected forward model
    if model_key == "velocity":
        if not isinstance(modelParams, str):
            raise ValueError("For modelType='velocity', modelParams must be the path to velocity.h5.")

        modelDsNames = readfile.get_dataset_list(modelParams)
        velocity, _ = readfile.read(modelParams, datasetName="velocity")
        writeDict["velocity"] = velocity

        clean_velocity = np.nan_to_num(velocity, nan=0.0)
        modeledPhase = (
            dt_years[:, np.newaxis, np.newaxis]
            * clean_velocity[np.newaxis, :, :]
            * phase_scale
        )
        if "intercept" in modelDsNames:
            intercept, _ = readfile.read(modelParams, datasetName="intercept")
            writeDict["intercept"] = intercept
            modeledPhase += np.nan_to_num(intercept, nan=0.0)[np.newaxis, :, :] * phase_scale

        modeledPhase[:, np.isnan(velocity)] = np.nan

    elif model_key in ("mogi", "okada", "okada85_surface", "okada3") or callable(modelType):
        X, Y, los_vec = _get_grid_and_los(meta, fnameGeom, length, width)
        ve, vn, vu = los_vec
        valid_mask &= np.isfinite(ve) & np.isfinite(vn) & np.isfinite(vu)

        if callable(modelType):
            modeledPhase = modelType(X, Y, dt_years, los_vec, meta, modelParams)
        else:
            if not isinstance(modelParams, dict):
                raise ValueError(f"For modelType={modelType!r}, modelParams must be a dict.")

            if model_key == "mogi":
                uE_val, uN_val, uU_val = mogi_3d(
                    X[valid_mask],
                    Y[valid_mask],
                    x0=modelParams["x0"],
                    y0=modelParams["y0"],
                    depth=modelParams["depth"],
                    dV=modelParams["dV"],
                    nu=modelParams.get("nu", 0.25),
                )
            elif model_key in ("okada", "okada85_surface"):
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
            elif model_key == "okada3":
                uE_val, uN_val, uU_val = okada3(
                    X[valid_mask],
                    Y[valid_mask],
                    x0=modelParams["x0"],
                    y0=modelParams["y0"],
                    depth=modelParams["depth"],
                    nu=modelParams.get("nu", 0.25),
                    dV=modelParams["dV"],
                    width=modelParams["width"],
                    Gshear=modelParams.get("Gshear", 30e9),
                )

            modeledPhase = _project_3d_to_phase(
                uE_val,
                uN_val,
                uU_val,
                valid_mask,
                los_vec,
                dt_years,
                phase_scale,
                modelParams.get("is_rate", True),
                writeDict,
            )

    else:
        raise ValueError(
            f"Unsupported modelType={modelType!r}. Expected 'velocity', 'mogi', 'okada', 'okada85_surface', 'okada3', or a callable."
        )

    # 6. Refer modeled phase to the stack reference pixel (REF_Y, REF_X) if present
    if "REF_Y" in meta and "REF_X" in meta:
        ref_y, ref_x = int(meta["REF_Y"]), int(meta["REF_X"])
        ref_phase = modeledPhase[:, ref_y : ref_y + 1, ref_x : ref_x + 1]
        if np.all(np.isfinite(ref_phase)):
            modeledPhase = modeledPhase - ref_phase

    writeDict["unwrapPhaseModeled"] = modeledPhase.astype(np.float32)

    # 7. Write output HDF5 stack and persist MODEL_TYPE attribute on disk
    if os.path.exists(fnameModStack):
        os.remove(fnameModStack)

    writefile.write(
        datasetDict=writeDict,
        out_file=fnameModStack,
        metadata=meta,
        ref_file=fnameStackObs,
    )

    with h5py.File(fnameModStack, "a") as h5f:
        h5f.attrs["MODEL_TYPE"] = model_label

    print(f"Successfully generated HDF5 stack ({model_label}): {fnameModStack}")
    return fnameModStack


# %%
# ==============================================================================
# Visualization: Spatial Comparison Maps (Observed, Modeled, Residual)
# ==============================================================================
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
        model_type = metaMod.get("MODEL_TYPE")
        if isinstance(model_type, bytes):
            model_type = model_type.decode("utf-8")
        if not model_type:
            stem = os.path.splitext(os.path.basename(fnameModStack))[0]
            model_type = stem.replace("ifgramStackModeled_", "") if "ifgramStackModeled_" in stem else "unknown"

    mod_basename = os.path.basename(fnameModStack)

    # Conversion factor from phase (rad) to displacement (mm)
    wavelength = float(metaObs.get("WAVELENGTH", 0.0554658))
    rad2mm = -(wavelength / (4.0 * np.pi)) * 1000.0

    no_data_val = metaObs.get("NO_DATA_VALUE", None)
    if no_data_val is not None:
        no_data_val = float(no_data_val)

    # Set up shared diverging colormap with gray background for NaN values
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

        # Replace NO_DATA_VALUE with NaN
        if no_data_val is not None and not np.isnan(no_data_val):
            obs_slice[obs_slice == no_data_val] = np.nan
            mod_slice[mod_slice == no_data_val] = np.nan

        # Convert stack datasets from radians to millimeters
        obs_mm = obs_slice * rad2mm
        mod_mm = mod_slice * rad2mm
        res_mm = mod_mm - obs_mm  # Residual: Modeled - Observed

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

        if saveFigs:
            out_pdf_name = os.path.join(dname, "pic", f"map3_{model_type}_{date12}.pdf")
            if os.path.exists(out_pdf_name):
                os.remove(out_pdf_name)
            fig.savefig(out_pdf_name, dpi=600, bbox_inches="tight", format="pdf")
            print(f"[{ifgIdx + 1}/{numIfgs}] Saved: {out_pdf_name}")

        plt.show()
        plt.close(fig)


# %%
# ==============================================================================
# Visualization: Probability Density Histograms with Gaussian Fits
# ==============================================================================
def plot_stack_histograms(
    fnameStackObs,
    fnameModStack,
    dname,
    model_type=None,
    saveFigs=True,
):
    """Plot 1x3 displacement histograms (Observed, Modeled, Residual) with Gaussian fits."""
    phaseObs, metaObs = readfile.read(fnameStackObs, datasetName="unwrapPhase")
    phaseMod, metaMod = readfile.read(fnameModStack, datasetName="unwrapPhaseModeled")
    date12_list = get_date12_list(fnameStackObs)

    if model_type is None:
        model_type = metaMod.get("MODEL_TYPE")
        if isinstance(model_type, bytes):
            model_type = model_type.decode("utf-8")
        if not model_type:
            stem = os.path.splitext(os.path.basename(fnameModStack))[0]
            model_type = stem.replace("ifgramStackModeled_", "") if "ifgramStackModeled_" in stem else "unknown"

    # Extract unit conversion factor (phase in rad -> displacement in mm)
    wavelength = float(metaObs.get("WAVELENGTH", 0.0554658))
    rad2mm = -(wavelength / (4.0 * np.pi)) * 1000.0

    # Handle NO_DATA_VALUE
    no_data_val = float(metaObs.get("NO_DATA_VALUE", np.nan))
    if not np.isnan(no_data_val):
        phaseObs[phaseObs == no_data_val] = np.nan
        phaseMod[phaseMod == no_data_val] = np.nan

    if saveFigs:
        os.makedirs(os.path.join(dname, "pic"), exist_ok=True)

    numIfgs = phaseObs.shape[0]

    for ifgIdx in range(numIfgs):
        date12 = date12_list[ifgIdx] if ifgIdx < len(date12_list) else f"pair_{ifgIdx + 1}"

        # Calculate displacements in mm
        obs_mm = phaseObs[ifgIdx] * rad2mm
        mod_mm = phaseMod[ifgIdx] * rad2mm
        res_mm = mod_mm - obs_mm  # Residual: Modeled - Observed

        # Filter out NaNs for statistical calculations
        v_obs = obs_mm[~np.isnan(obs_mm)]
        v_mod = mod_mm[~np.isnan(mod_mm)]
        v_res = res_mm[~np.isnan(res_mm)]

        if len(v_obs) == 0 or len(v_mod) == 0 or len(v_res) == 0:
            continue

        # Determine global x-axis range across all three datasets for identical bins
        combined_valid = np.concatenate([v_obs, v_mod, v_res])
        xmin, xmax = np.nanpercentile(combined_valid, [0.1, 99.9])
        shared_bins = np.linspace(xmin, xmax, 60)

        # Calculate shared y-axis limit for probability density across datasets
        max_pdf = max(
            1.0 / (np.std(v_obs) * np.sqrt(2 * np.pi)),
            1.0 / (np.std(v_mod) * np.sqrt(2 * np.pi)),
            1.0 / (np.std(v_res) * np.sqrt(2 * np.pi)),
        )
        ymax = max_pdf * 1.15

        fig, axes = plt.subplots(1, 3, figsize=(18, 5), sharex=True, sharey=True)

        datasets = [
            (v_obs, "Observed Displacement", "steelblue"),
            (v_mod, f"Modeled ({model_type})", "darkorange"),
            (v_res, "Stack Residual (Mod - Obs)", "seagreen"),
        ]

        x_pdf = np.linspace(xmin, xmax, 300)

        for ax, (data_vals, title, color) in zip(axes, datasets):
            mu = np.mean(data_vals)
            sigma = np.std(data_vals)

            # Plot normalized histogram
            ax.hist(
                data_vals,
                bins=shared_bins,
                density=True,
                alpha=0.6,
                color=color,
                edgecolor="black",
                label="Sample Distribution",
            )

            # Compute and plot fitted Gaussian curve
            pdf = norm.pdf(x_pdf, mu, sigma)
            ax.plot(
                x_pdf,
                pdf,
                "r-",
                lw=2,
                label=f"Gaussian Fit:\n$\\mu = {mu:.3f}$ mm\n$\\sigma = {sigma:.3f}$ mm",
            )

            midpoint = (xmin + xmax) / 2.0
            legend_loc = "upper right" if mu < midpoint else "upper left"

            ax.set_title(f"{title}\n{date12} [pair {ifgIdx + 1}/{numIfgs}]")
            ax.set_xlabel("Displacement (mm)")
            ax.set_ylabel("Probability Density")
            ax.set_ylim(0, ymax)
            ax.legend(loc=legend_loc, frameon=True)
            ax.grid(True, linestyle="--", alpha=0.5)

        plt.tight_layout()

        if saveFigs:
            out_pdf_name = os.path.join(dname, "pic", f"hist_{model_type}_{date12}.pdf")
            if os.path.exists(out_pdf_name):
                os.remove(out_pdf_name)
            fig.savefig(out_pdf_name, dpi=600, bbox_inches="tight", format="pdf")
            print(f"Saved: {out_pdf_name}")

        plt.show()
        plt.close(fig)


# %%
# ==============================================================================
# Main Execution Loop: 'velocity', 'mogi', 'okada85_surface', and 'okada3'
# ==============================================================================
saveFigs = True  # Set to True to save figures, False to display only

DataDirLocal = "/data/insar"
site = "SANEM"
soln = "84"
aord = "DESCENDING"
dname = os.path.join(DataDirLocal, site, "SDK", f"{aord}", f"mintpy{soln}")

os.makedirs(dname, exist_ok=True)

fnameStackObs = os.path.join(dname, "inputs", "ifgramStack.h5")
fnameGeom = os.path.join(dname, "inputs", "geometry.h5")

# Compute scene center coordinates in UTM (m) from stack metadata
meta = readfile.read_attribute(fnameStackObs)
n_rows, n_cols = int(meta["LENGTH"]), int(meta["WIDTH"])
Ecenter = float(meta["X_FIRST"]) + 0.5 * n_cols * float(meta["X_STEP"])
Ncenter = float(meta["Y_FIRST"]) + 0.5 * n_rows * float(meta["Y_STEP"])

# Define forward models to evaluate
models = {
    "velocity": os.path.join(dname, "velocity.h5"),
    "mogi": {
        "x0": Ecenter,
        "y0": Ncenter,
        "depth": 5000.0,      # Source depth below surface (m)
        "dV": 6.4e7,          # Volume change rate (m^3/yr when is_rate=True, or m^3 when False)
        "nu": 0.25,           # Poisson's ratio
        "is_rate": True,
    },
    "okada85_surface": {
        "x0": Ecenter,
        "y0": Ncenter,
        "depth": 5000.0,
        "length": 8000.0,
        "width": 4000.0,
        "strike_deg": -35.0,
        "dip_deg": 0.0,
        "strike_slip": 0.0,
        "dip_slip": 0.0,
        "opening": 2.0,
        "poisson": 0.25,
        "is_rate": True,
    },
    "okada3": {
        "x0": Ecenter,
        "y0": Ncenter,
        "depth": 5000.0,
        "nu": 0.25,
        "dV": 6.4e7,          # Volume change rate (m^3/yr when is_rate=True, or m^3 when False)
        "width": 600.0,       # Side length of each orthogonal square patch (< 2 * depth)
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

    # Load observed and modeled unwrapped phase stacks to print stack-wide statistics
    phaseObs, _ = readfile.read(fnameStackObs, datasetName="unwrapPhase")
    phaseMod, _ = readfile.read(fnameModStack, datasetName="unwrapPhaseModeled")
    phaseRes = phaseObs - phaseMod
    print(f"  Mean Residual Phase ({model_type}): {np.nanmean(phaseRes):.4f} rad")
    print(f"  Overall RMS Error   ({model_type}): {np.sqrt(np.nanmean(phaseRes**2)):.4f} rad")

    plot_stack_comparison(
        fnameStackObs=fnameStackObs,
        fnameModStack=fnameModStack,
        dname=dname,
        model_type=model_type,
        saveFigs=saveFigs,
    )

    plot_stack_histograms(
        fnameStackObs=fnameStackObs,
        fnameModStack=fnameModStack,
        dname=dname,
        model_type=model_type,
        saveFigs=saveFigs,
    )