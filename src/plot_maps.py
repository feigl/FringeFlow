#!/usr/bin/env python3
"""
plot_maps.py — Plot MintPy spatial velocity maps and displacement time series.
"""

from datetime import datetime
import argparse
import os
import subprocess
import warnings

from pandas._config import config

import h5py
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from pyproj import Transformer

# ==========================================
# Constants & Flags
# ==========================================
kilo = 1000.0
milli = 1e-3
nfMaps = 2
nfTser = 5

doTimeSeries = True
doMaps = True
saveFigs = True
saveCSVs = True
doRsync = False

DataDirLocal = "/data/insar"
DataDirRemote = "emidio:/data/insar"


def deg2utm_vec(lat, lon):
    """Convert arrays of lat/lon to UTM Easting and Northing, preserving input shape."""
    lat_arr = np.asarray(lat, dtype=float)
    lon_arr = np.asarray(lon, dtype=float)
    orig_shape = lat_arr.shape

    easting, northing = [], []
    zone_num, zone_let = None, None

    for la, lo in zip(lat_arr.ravel(), lon_arr.ravel()):
        if np.isnan(la) or np.isnan(lo):
            easting.append(np.nan)
            northing.append(np.nan)
            continue

        z_num = int((lo + 180) // 6) + 1
        epsg = (32600 if la >= 0 else 32700) + z_num
        transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
        e, n = transformer.transform(lo, la)

        easting.append(e)
        northing.append(n)
        zone_num = z_num
        zone_let = "CDEFGHJKLMNPQRSTUVWXX"[int((la + 80) // 8)] if -80 <= la <= 84 else ""

    return (
        np.array(easting).reshape(orig_shape),
        np.array(northing).reshape(orig_shape),
        (zone_num, zone_let),
    )


def get_site_config(site: str, soln: str) -> dict:
    """Returns configuration dictionary for a given site."""
    site = site.upper().strip()

    config = {
        "site": site,
        "solns": [],
        "aord": "DESCENDING",
        "wellToWatch": "",
        "wellfile": None,
        "Twells": pd.DataFrame(),
        "iReferenceStyle": 1,  # Default: MintPy REF_X/REF_Y unless Eref/Nref specified
        "refRadius": 500.0,
        "Etrk": None,
        "Ntrk": None,
        "Eref": np.nan,
        "Nref": np.nan,
    }

    if site == "SANEM":
        config["wellfile"] = (
            "/Users/feigl/WHOLESCALE_local/Hydro/1DataPreprocessing/"
            "WellLocations/Wells_2022_Summary_comparison.xlsx"
        )
        if os.path.exists(config["wellfile"]):
            df = pd.read_excel(config["wellfile"])
            config["Twells"] = df.rename(
                columns={"Well_ID": "Well_Name", "Utility": "Type"}
            )
        config["solns"] = ["84", "84hcorr", "84era"]
        config["aord"] = "DESCENDING"
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        gps_lat = 40 + 25 / 60 + 1.2 / 3600
        gps_lon = -119 - 21 / 60 - 18.0 / 3600
        Eref, Nref, _ = deg2utm_vec(np.array([gps_lat]), np.array([gps_lon]))
        config["Eref"], config["Nref"] = Eref[0], Nref[0]
        config["wellToWatch"] = "76-16"

    elif site == "MCGIN":
        config["solns"] = ["15", "15era", "15hcorr"]
        config["wellToWatch"] = "61-22"

    elif site == "DCAMP":
        config["solns"] = ["33era"]
        config["wellToWatch"] = "65-11"

    elif site == "MAULE":
            config["solns"] = ["91_2PAIRS"]
            config["wellToWatch"] = ""

    elif site == "DIXVA":
        config["wellfile"] = "/home/feigl/siteinfo/dixva/dixieValleyWellsCorrected.csv"
        if os.path.exists(config["wellfile"]):
            twells = pd.read_csv(config["wellfile"]).rename(
                columns={
                    "Well ID": "Well_Name",
                    "Utility": "Type",
                    "UTM Easting (m)": "Easting",
                    "UTM Northing (m)": "Northing",
                }
            )
            twells["Easting_m"] = (
                twells["Easting"].astype(str).str.replace(",", "", regex=False).astype(float)
            )
            twells["Northing_m"] = (
                twells["Northing"].astype(str).str.replace(",", "", regex=False).astype(float)
            )
            config["Twells"] = twells
        config["aord"] = "ASCENDING"
        config["solns"] = ["86"]
        config["iReferenceStyle"] = 1
        config["refRadius"] = 500.0
        if not config["Twells"].empty and "Northing_m" in config["Twells"].columns:
            max_northing_idx = config["Twells"]["Northing_m"].idxmax()
            config["wellToWatch"] = str(config["Twells"].loc[max_northing_idx, "Well_Name"])

    elif site == "TOLGO":
        if soln == "100" or soln == "100B" or soln == "100C":
            config["solns"] = ["100"];config["aord"] = "DESCENDING"
        elif soln == "101":
            config["solns"] = ["101"];config["aord"] = "ASCENDING"
        elif soln == "107":
            config["solns"] = ["107"];config["aord"] = "ASCENDING"
        else:
            raise ValueError(f"Unknown solution {soln} for site {site}")

        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        config["Eref"] =  642431
        config["Nref"] = 4771460
        # Center of predicted subsidence area from 
        # Strength_GEC (2024), 
        # Independent Environmental and Social Consultant Compliance Monitoring Report Oyu Tolgoi Mine: September 2024.  
        # https://admin.ot.mn/wp-content/uploads/IESC-Audit-Report_September_2024.pdf

        #config["Etrk"] =  651222 #   UTM Easting in meters in zone 48T
        #config["Ntrk"] = 4768204  #   UTM Northing in meters in zone 48T

        # center of predicted subsidence reshifted by HS (at center of fenced area)
        config["Etrk"] =  651591
        config["Ntrk"] = 4767640
    elif site == "BLUEM":
        config["solns"] = ["42"]
        config["aord"] = "DESCENDING"
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        config["Eref"] =  407715 # UTM Easting in meters in zone 11T
        config["Nref"] = 4540671 # UTM Northing in meters in zone 11T
        
        config["Etrk"] =  651591
        config["Ntrk"] = 4767640

    elif site == "CARAP":
        config["solns"] = ["99"]
        config["aord"] = "DESCENDING"
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        config["Eref"] = 733675
        config["Nref"] = 6543971

    elif site == "LGTDK":
        if soln == "94":
           config["solns"] = ["94"]; config["aord"] = "DESCENDING"
        elif soln == "66":
           config["solns"] = ["66"]; config["aord"] = "ASCENDING"
        else:
           raise ValueError(f"Unknown solution {soln} for site {site}")
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        config["Eref"] =  711411 # UTM Easting  in meters in zone 12S
        config["Nref"] = 3558404 # UTM Northing in meters in zone 12S
        config["Etrk"] =  703925 # UTM Easting  in meters in zone 12S
        config["Ntrk"] = 3558388 # UTM Northing in meters in zone 12S

    elif site == "QUESTA":
        config["solns"] = ["104"]
        config["aord"] = "DESCENDING"
        config["iReferenceStyle"] = 1
        config["refRadius"] = 500.0

    elif site == "OMIAZ":
        if soln == "103":
            config["solns"] = ["103"]; config["aord"] = "ASCENDING"
        elif soln == "106":
            config["solns"] = ["106"]; config["aord"] = "DESCENDING"
        else:
            raise ValueError(f"Unknown solution {soln} for site {site}")
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500.0
        config["Eref"] =  511435 # UTM Easting in meters in zone 12S
        config["Nref"] = 3691430 # UTM Northing in meters in zone 12S
        config["Etrk"] =  507776 # North-facing side of open pit UTM Easting in meters in zone 12S
        config["Ntrk"] = 3694684 # North-facing side of open pit UTM Northing in meters in zone 12S

    return config


def read_mintpy_h5(fname):
    """Read data and attributes from a MintPy HDF5 file."""
    data_dict = {}
    attr_dict = {}
    with h5py.File(fname, "r") as hf:
        for k, v in hf.attrs.items():
            attr_dict[k] = v.decode("utf-8") if isinstance(v, bytes) else v
        for k in hf.keys():
            data_dict[k] = np.array(hf[k])
    return attr_dict, data_dict


def resolve_mintpy_ref(AV: dict, VGRD: np.ndarray) -> tuple[float, np.ndarray, str]:
    """Resolve MintPy's chosen reference pixel (REF_Y, REF_X) with NaN fallback."""
    ref_x = AV.get("REF_X", None)
    ref_y = AV.get("REF_Y", None)
    rx = int(ref_x) if ref_x is not None else -1
    ry = int(ref_y) if ref_y is not None else -1

    kref = np.zeros(VGRD.shape, dtype=bool)

    if 0 <= ry < VGRD.shape[0] and 0 <= rx < VGRD.shape[1]:
        if np.isfinite(VGRD[ry, rx]):
            kref[ry, rx] = True
            return float(VGRD[ry, rx]), kref, f"w.r.t. MintPy reference pixel ({ry}, {rx})"

        # Fallback: MintPy's REF_Y/REF_X is masked/NaN in velocity.h5; keep kref on
        # MintPy's reference pixel (or nearest finite pixel) instead of whole scene
        warnings.warn(
            f"Velocity at MintPy reference pixel (REF_Y={ry}, REF_X={rx}) is NaN; "
            "falling back to MintPy reference pixel."
        )
        valid_y, valid_x = np.where(np.isfinite(VGRD))
        if valid_y.size > 0:
            nearest_idx = np.argmin((valid_y - ry) ** 2 + (valid_x - rx) ** 2)
            ny_ref, nx_ref = int(valid_y[nearest_idx]), int(valid_x[nearest_idx])
            kref[ny_ref, nx_ref] = True
            return (
                float(VGRD[ny_ref, nx_ref]),
                kref,
                f"w.r.t. MintPy reference fallback ({ny_ref}, {nx_ref})",
            )

        kref[ry, rx] = True
        return 0.0, kref, f"w.r.t. MintPy reference pixel ({ry}, {rx})"

    warnings.warn("MintPy REF_Y/REF_X is outside of AOI; falling back to zero offset.")
    return 0.0, np.isfinite(VGRD), "w.r.t. MintPy zero reference"


def extract_and_reference_velocity(
    AV,
    VGRD,
    SGRD,
    XGRD,
    YGRD,
    IGRD,
    UTMranges,
    iReferencePoint,
    Eref,
    Nref,
    refRadius=1000.0,
):
    """Extract and reference InSAR velocity grid (VGRD) to a baseline vertical velocity (V2)."""
    min_rows = min(
        VGRD.shape[0],
        IGRD.shape[0],
        XGRD.shape[0],
        YGRD.shape[0],
        SGRD.shape[0] if SGRD is not None else VGRD.shape[0],
    )
    min_cols = min(
        VGRD.shape[1],
        IGRD.shape[1],
        XGRD.shape[1],
        YGRD.shape[1],
        SGRD.shape[1] if SGRD is not None else VGRD.shape[1],
    )

    VGRD = VGRD[:min_rows, :min_cols]
    IGRD = IGRD[:min_rows, :min_cols]
    XGRD = XGRD[:min_rows, :min_cols]
    YGRD = YGRD[:min_rows, :min_cols]
    if SGRD is not None:
        SGRD = SGRD[:min_rows, :min_cols]

    iok = (XGRD >= UTMranges[0]) & (XGRD <= UTMranges[1])
    jok = (YGRD >= UTMranges[2]) & (YGRD <= UTMranges[3])
    kok = iok & jok & np.isfinite(VGRD)

    if SGRD is not None and np.any(np.isfinite(SGRD)):
        kok = kok & (np.abs(VGRD / SGRD) > 2.0)
    else:
        warnings.warn("SGRD is not defined or contains no finite values.")

    if iReferencePoint == 0:
        kref = np.isfinite(VGRD) & np.isfinite(XGRD) & np.isfinite(YGRD)
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. overall median"

    elif iReferencePoint == 1:
        V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 2:
        if SGRD is not None and np.any(np.isfinite(SGRD)):
            flat_idx = np.nanargmin(SGRD)
            iref_idx, jref_idx = np.unravel_index(flat_idx, SGRD.shape)
            V0 = VGRD[iref_idx, jref_idx]
            kref = np.zeros(VGRD.shape, dtype=bool)
            kref[iref_idx, jref_idx] = True
            tstring = "w.r.t. pixel with minimum std dev"
        else:
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 3:
        iref_b = (XGRD - UTMranges[0] <= 2 * refRadius) & (XGRD - UTMranges[0] > 0)
        jref_b = (YGRD - UTMranges[2] <= 2 * refRadius) & (YGRD - UTMranges[2] > 0)
        kref = iref_b & jref_b
        if np.any(np.isfinite(VGRD[kref])):
            V0 = np.nanmedian(VGRD[kref])
            tstring = "w.r.t. median SW corner"
        else:
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 4:
        iref_b = iok & (np.abs(XGRD - Eref) <= refRadius)
        jref_b = jok & (np.abs(YGRD - Nref) <= refRadius)
        kref = iref_b & jref_b
        if np.any(np.isfinite(VGRD[kref])):
            V0 = np.nanmedian(VGRD[kref])
            tstring = f"w.r.t. median square at (E,N)=({Eref/kilo:.3f}, {Nref/kilo:.3f}) [km]"
        else:
            warnings.warn(
                f"No finite velocity pixels within {refRadius} m of (E={Eref}, N={Nref}); "
                "falling back to MintPy reference pixel."
            )
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 5:
        iref_b = (XGRD - UTMranges[0] <= 2 * refRadius) & (XGRD - UTMranges[0] > 0)
        jref_b = (YGRD - UTMranges[3] <= 0) & (YGRD - UTMranges[3] >= -2 * refRadius)
        kref = iref_b & jref_b
        if np.any(np.isfinite(VGRD[kref])):
            V0 = np.nanmedian(VGRD[kref])
            tstring = "w.r.t. NW corner"
        else:
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 6:
        iref_b = (XGRD - UTMranges[1] <= 0) & (XGRD - UTMranges[1] >= -2 * refRadius)
        jref_b = (YGRD - UTMranges[3] <= 0) & (YGRD - UTMranges[3] >= -2 * refRadius)
        kref = iref_b & jref_b
        if np.any(np.isfinite(VGRD[kref])):
            V0 = np.nanmedian(VGRD[kref])
            tstring = "w.r.t. NE corner"
        else:
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    elif iReferencePoint == 7:
        iref_b = (XGRD - UTMranges[1] <= 0) & (XGRD - UTMranges[1] >= -2 * refRadius)
        jref_b = (YGRD - UTMranges[2] <= 2 * refRadius) & (YGRD - UTMranges[2] > 0)
        kref = iref_b & jref_b
        if np.any(np.isfinite(VGRD[kref])):
            V0 = np.nanmedian(VGRD[kref])
            tstring = "w.r.t. SE corner"
        else:
            V0, kref, tstring = resolve_mintpy_ref(AV, VGRD)

    else:
        raise ValueError(f"unknown iReferencePoint {iReferencePoint}")

    iref, jref = np.where(kref)
    V2 = (VGRD - V0) / np.cos(np.radians(IGRD))
    kok = kok & np.isfinite(V2)
    nok = np.count_nonzero(kok)
    if nok < 100:
        warnings.warn(f"Very few points {nok}")

    return V2, tstring, iref, jref, kref, kok, V0


def extract_and_plot_timeseries(
    AT,
    DT,
    inc_angle,
    kref,
    iTrk: int,
    jTrk: int,
    eTrk: float,
    nTrk: float,
    site: str,
    soln: str,
    wellToWatch: str,
    subtitle_str: str = "",
    nfTser: int = 1,
    show_plot: bool = True,
    min_rows: int = 0,
    min_cols: int = 0,
) -> tuple:
    """Extracts vertical displacement time series from MintPy arrays and plots the result."""
    timeseries = DT.get("timeseries")
    dates_str = DT.get("date", [])

    dates = [
        datetime.strptime(
            d.decode("utf-8") if isinstance(d, bytes) else str(d),
            "%Y%m%d",
        )
        for d in dates_str
    ]

    ts_rows = min(timeseries.shape[1], min_rows) if min_rows > 0 else timeseries.shape[1]
    ts_cols = min(timeseries.shape[2], min_cols) if min_cols > 0 else timeseries.shape[2]

    timeseries = timeseries[:, :ts_rows, :ts_cols]
    cos_inc = np.cos(np.radians(inc_angle[:ts_rows, :ts_cols]))
    kref_slice = kref[:ts_rows, :ts_cols]

    uz_series = []
    for it in range(len(dates)):
        uz1 = timeseries[it, iTrk, jTrk] / cos_inc[iTrk, jTrk]
        if np.any(kref_slice):
            uz0 = np.nanmedian(timeseries[it, kref_slice] / cos_inc[kref_slice])
        else:
            uz0 = np.nanmean(timeseries[it, :, :] / cos_inc)
        uz_series.append(uz1 - uz0)

    uz_series = np.array(uz_series)

    t_days = np.array([(d - dates[0]).days for d in dates])
    p_line = np.polyfit(t_days, uz_series / milli, 1)
    p_quad = np.polyfit(t_days, uz_series / milli, 2)

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(dates, uz_series / milli, "r+-", label="Observed")
    ax.plot(
        dates,
        np.polyval(p_line, t_days),
        "k-",
        label=f"Linear Fit: {p_line[0]*365.25:.2f} mm/yr",
    )
    ax.plot(
        dates,
        np.polyval(p_quad, t_days),
        "b:",
        label="Quadratic Fit",
    )

    ax.set_xlabel("date [UTC]")
    ax.set_ylabel("vertical displacement [mm]")
    utm_label = f"UTM E={eTrk:.0f} m, N={nTrk:.0f} m"
    label_target = f"Well {wellToWatch} ({utm_label})" if wellToWatch else utm_label
    ax.set_title(
        f"Figure {nfTser}. mintpy{soln} Vertical Displacement ({site} {label_target})"
    )
    if subtitle_str:
        fig.suptitle(subtitle_str, fontsize=9, y=0.01, color="dimgray")
    ax.grid(True)
    plt.legend()
    fig.tight_layout()

    if show_plot:
        plt.show()

    return dates, uz_series, p_line, p_quad, fig, ax


def main():
    parser = argparse.ArgumentParser(description="Plot MintPy maps and time series.")
    parser.add_argument("--site", required=True, help="Site identifier, e.g. OMIAZ, CARAP")
    parser.add_argument("--soln", required=True, help="MintPy solution ID, e.g. 106 or mintpy106")
    parser.add_argument("--aord", default=None, help="Orbit direction override (ASCENDING or DESCENDING)")
    parser.add_argument("--data", default="/data/insar", help="Data directory.")
    args = parser.parse_args()

    site = args.site.upper().strip()
    soln = args.soln.strip()
    DataDirLocal = args.data
    
    if soln.lower().startswith("mintpy"):
        soln = soln[6:]

    run_date_str = datetime.now().strftime("%Y%m%d")
    site_cfg = get_site_config(site,soln)

    wellToWatch = site_cfg["wellToWatch"]
    Eref, Nref = site_cfg["Eref"], site_cfg["Nref"]
    Twells = site_cfg["Twells"]
    aord = args.aord.upper().strip() if args.aord else site_cfg["aord"]
    iReferenceStyle = site_cfg["iReferenceStyle"]
    refRadius = site_cfg["refRadius"]

    if iReferenceStyle == 4 and (np.isnan(Eref) or np.isnan(Nref)):
        iReferenceStyle = 1

    dname = os.path.join(DataDirLocal, site, "SDK", f"{aord}", f"mintpy{soln}")
    os.makedirs(dname, exist_ok=True)
    print(f"Working directory: {dname}")

    fnameV = os.path.join(dname, "velocity.h5")
    fnameT = os.path.join(dname, "timeseries.h5")
    fnameG = os.path.join(dname, "inputs", "geometryGeo.h5")

    if doRsync:
        try:
            subprocess.run(["bash", "go.sh"], check=True)
        except Exception:
            print("rsync call skipped or failed. Continuing locally...")

    if not os.path.isfile(fnameV):
        raise FileNotFoundError(f"Velocity file not found: {fnameV}")
    if not os.path.isfile(fnameG):
        raise FileNotFoundError(f"Geometry file not found: {fnameG}")

    AV, DV_raw = read_mintpy_h5(fnameV)
    velocity = DV_raw.get("velocity", next(iter(DV_raw.values())))

    no_data_val = float(AV.get("NO_DATA_VALUE", np.nan))
    if not np.isnan(no_data_val):
        velocity[np.isclose(velocity, no_data_val)] = np.nan

    AG, DG = read_mintpy_h5(fnameG)
    inc_angle = DG.get("incidenceAngle")

    min_rows = min(
        velocity.shape[0],
        inc_angle.shape[0] if inc_angle is not None else velocity.shape[0],
    )
    min_cols = min(
        velocity.shape[1],
        inc_angle.shape[1] if inc_angle is not None else velocity.shape[1],
    )

    velocity = velocity[:min_rows, :min_cols]
    if inc_angle is not None:
        inc_angle = inc_angle[:min_rows, :min_cols]

    width, length = int(AV["WIDTH"]), int(AV["LENGTH"])
    x_first, x_step = float(AV["X_FIRST"]), float(AV["X_STEP"])
    y_first, y_step = float(AV["Y_FIRST"]), float(AV["Y_STEP"])

    x_coords = np.linspace(x_first, x_first + (width - 1) * x_step, width)
    y_coords = np.linspace(y_first, y_first + (length - 1) * y_step, length)
    XGRD, YGRD = np.meshgrid(x_coords, y_coords)

    if AV.get("X_UNIT") == "degrees":
        XGRD, YGRD, _ = deg2utm_vec(YGRD, XGRD)

    XGRD = XGRD[:min_rows, :min_cols]
    YGRD = YGRD[:min_rows, :min_cols]
    UTMranges = [np.nanmin(XGRD), np.nanmax(XGRD), np.nanmin(YGRD), np.nanmax(YGRD)]

    V2, tstring, iref, jref, kref, kok, V0 = extract_and_reference_velocity(
        AV,
        velocity,
        None,
        XGRD,
        YGRD,
        inc_angle,
        UTMranges,
        iReferenceStyle,
        Eref,
        Nref,
        refRadius,
    )

    if (
        not Twells.empty
        and "Well_Name" in Twells.columns
        and wellToWatch in Twells["Well_Name"].values
    ):
        well_row = Twells[Twells["Well_Name"] == wellToWatch].iloc[0]
        wellE = well_row["Easting_m"]
        wellN = well_row["Northing_m"]
        rdist = np.hypot(XGRD - wellE, YGRD - wellN)
        iTrk, jTrk = np.unravel_index(np.nanargmin(rdist), rdist.shape)
    elif site_cfg["Etrk"] is not None and site_cfg["Ntrk"] is not None:
        rdist = np.hypot(XGRD - site_cfg["Etrk"], YGRD - site_cfg["Ntrk"])
        iTrk, jTrk = np.unravel_index(np.nanargmin(rdist), rdist.shape)
    else:
        iTrk, jTrk = np.unravel_index(np.nanargmin(V2), V2.shape)

    iTrk = min(iTrk, min_rows - 1)
    jTrk = min(jTrk, min_cols - 1)
    eTrk = float(XGRD[iTrk, jTrk])
    nTrk = float(YGRD[iTrk, jTrk])

    if doMaps:
        map_fname = f"Fig{nfMaps}_{site}_mintpy{soln}_map.pdf"
        map_pdf = os.path.join(dname, map_fname)
        map_subtitle = f"File: {map_fname} | Folder: {dname} | Date: {run_date_str}"

        fig, ax = plt.subplots(figsize=(10, 8))
        ax.set_facecolor([0.9, 0.9, 0.9])

        qlim1 = np.nanpercentile(np.abs(V2[kok]), 99)
        climits = [-qlim1 / milli, qlim1 / milli]

        sc = ax.scatter(
            XGRD[kok] / kilo,
            YGRD[kok] / kilo,
            c=V2[kok] / milli,
            s=15,
            cmap="coolwarm",
            vmin=climits[0],
            vmax=climits[1],
            edgecolors="none",
            rasterized=True,
        )

        if kref is not None and np.sum(kref) < 1000:
            ax.scatter(
                XGRD[kref] / kilo,
                YGRD[kref] / kilo,
                s=8,
                c="k",
                label="reference pixel",
            )

        ax.plot(
            eTrk / kilo,
            nTrk / kilo,
            "yo",
            markersize=12,
            fillstyle="none",
            markeredgewidth=2,
            label="monitored pixel",
        )

        if not Twells.empty and "Easting_m" in Twells.columns:
            ax.plot(
                Twells["Easting_m"] / kilo,
                Twells["Northing_m"] / kilo,
                "r^",
                markersize=8,
                fillstyle="none",
                label="Wells",
            )

        ax.set_aspect("equal")
        ax.set_xlabel("UTM Easting [km]")
        ax.set_ylabel("UTM Northing [km]")
        cb = plt.colorbar(sc, ax=ax)
        cb.set_label("mm/year")

        tStamp = f"{AV.get('START_DATE', '')} to {AV.get('END_DATE', '')}"
        ax.set_title(f"Figure {nfMaps}. mintpy{soln} Site {site} {tStamp}\n{tstring}", fontsize=11)
        fig.suptitle(map_subtitle, fontsize=9, y=0.01, color="dimgray")
        plt.legend()
        fig.tight_layout()

        if saveFigs:
            fig.savefig(map_pdf, dpi=600, bbox_inches="tight")
            print(f"Saved map PDF: {map_pdf}")

        plt.show()

    if doTimeSeries and os.path.isfile(fnameT):
        ts_fname = f"Fig{nfTser}_{site}_mintpy{soln}_timeseries.pdf"
        ts_pdf = os.path.join(dname, ts_fname)
        ts_subtitle = f"File: {ts_fname} | Folder: {dname} | Date: {run_date_str}"

        AT, DT = read_mintpy_h5(fnameT)

        dates, uz_mm, p_line, p_quad, fig, ax = extract_and_plot_timeseries(
            AT,
            DT,
            inc_angle=inc_angle,
            kref=kref,
            iTrk=iTrk,
            jTrk=jTrk,
            eTrk=eTrk,
            nTrk=nTrk,
            site=site_cfg["site"],
            soln=soln,
            wellToWatch=wellToWatch,
            subtitle_str=ts_subtitle,
            nfTser=nfTser,
            show_plot=True,
            min_rows=min_rows,
            min_cols=min_cols,
        )
        if saveFigs:
            fig.savefig(ts_pdf, bbox_inches="tight")
            print(f"Saved timeseries PDF: {ts_pdf}")


if __name__ == "__main__":
    main()