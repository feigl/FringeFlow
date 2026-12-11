# ---
# jupyter:
#   jupytext:
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#       jupytext_version: 1.19.6
#   kernelspec:
#     display_name: fringeflow
#     language: python
#     name: python3
# ---

# %%
## plot_maps.ipynb
# 2026/11/23 Kurt Feigl

# %%
import os
import subprocess
import warnings
from datetime import datetime
import h5py
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
#import utm
import numpy as np
from pyproj import Proj
import warnings
from logging import config


# ==========================================
# Constants & Flags
# ==========================================
kilo = 1000.0
milli = 1e-3
nfMaps = 2
nfTser = 5


#os.environ["HDF5_PLUGIN_PATH"] = "/usr/local/hdf5/"



# %%
def get_site_config(site: str) -> dict:
    """Returns configuration dictionary for a given geothermal site.

    Args:
        site (str): Site identifier (e.g., 'SANEM', 'MCGIN', 'DCAMP').

    Returns:
        dict: Site parameters including well data, solution IDs, orbit
          direction, and reference location.

    Raises:
        ValueError: If the requested site keyword is unknown.
    """
    site = site.upper().strip()

    # Default structure
    config = {
        "site": site,
        "solns": [],
        "aord": "DESCENDING",  # Default orbit direction
        "wellToWatch": None,
        "wellfile": None,
        "Twells": None,
        "iReferenceStyle": 4,
        "refRadius": 500.0,
        "gps_lat": None,
        "gps_lon": None,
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

        config["solns"] = ["84", "84hcorr","84era"] # test case
        #config["solns"] = ["84big", "84bighcorr", "84bigera"] # npairs > 7000
        config["aord"] = "DESCENDING"
        config["iReferenceStyle"] = 4
        config["refRadius"] = 500

        # Coordinate calculation (DMS to Decimal Degrees)
        config["gps_lat"] = 40 + 25 / 60 + 1.2 / 3600
        config["gps_lon"] = -119 - 21 / 60 - 18.0 / 3600

        # UTM conversion helper
        Eref, Nref, _ = deg2utm_vec(
            np.array([config["gps_lat"]]), np.array([config["gps_lon"]])
        )
        config["Eref"], config["Nref"] = Eref[0], Nref[0]
        config["wellToWatch"] = "76-16"

    elif site == "MCGIN":
        config["solns"] = ["15", "15era", "15hcorr"]
        config["wellToWatch"] = "61-22"

    elif site == "DCAMP":
        config["solns"] = ["33era"]
        config["wellToWatch"] = "65-11"
    elif site == "DIXVA":
            config["wellfile"] = "/home/feigl/siteinfo/dixva/dixieValleyWellsCorrected.csv"
            if os.path.exists(config["wellfile"]):
                config["Twells"] = pd.read_csv(config["wellfile"])
                config["Twells"] = config["Twells"].rename(columns={"Well ID": "Well_Name",
                                                                    "Utility": "Type",
                                                                    "UTM Easting (m)": "Easting",
                                                                    "UTM Northing (m)": "Northing"})
                config["Twells"]["Easting_m"] = (config["Twells"]["Easting"].astype(str).str.replace(",", "", regex=False).astype(float))
                config["Twells"]["Northing_m"] = (config["Twells"]["Northing"].astype(str).str.replace(",", "", regex=False).astype(float))
                print(config["Twells"][["Well_Name", "Easting_m", "Northing_m"]].head())

                #print(f"{config["Twells"]}")

            # config["aord"] = "DESCENDING"
            # config["solns"] = ["85"]; 
            config["aord"] = "ASCENDING"
            config["solns"] = ["86"]; 
                           

            config["iReferenceStyle"] = 1 # use same reference point as chosen by MintPy criteria
            config["refRadius"] = 500.0
            if not config["Twells"].empty and "Northing_m" in config["Twells"].columns:
                max_northing_idx = config["Twells"]["Northing_m"].idxmax()
                config["wellToWatch"] = str(config["Twells"].loc[max_northing_idx, "Well_Name"])
                print(f"Well with maximum northing: {config['wellToWatch']}")
            # gps_lat = 40 + 25 / 60 + 1.2 / 3600
            # gps_lon = -119 - 21 / 60 - 18.0 / 3600
            # print(f"Reference GPS coordinates: lat={gps_lat}, lon={gps_lon}")
            # Eref, Nref, _ = deg2utm_vec(np.array([gps_lat]), np.array([gps_lon]))
            # Eref, Nref = Eref[0], Nref[0]

            
            #wellToWatch = "DV 73-7"
    elif site == "TOLGO":
            #config["solns"] = ["100"]; config["aord"] = "DESCENDING"
            config["solns"] = ["101"]; config["aord"] = "ASCENDING"
            config["iReferenceStyle"] = 4
            config["refRadius"] = 500.0
            config["wellToWatch"] = ""
    elif site == "CARAP":
            config["solns"] = ["99"]; config["aord"] = "DESCENDING"
            config["iReferenceStyle"] = 1
            config["refRadius"] = 500.0
            config["wellToWatch"] = ""
    
    else:
        raise ValueError(
            f"Unknown site keyword: '{site}'. Valid options: SANEM, MCGIN, DCAMP, etc."
        )

    return config

# %%
# def deg2utm_vec(lat, lon):
#     """Convert numpy arrays of lat/lon to UTM Easting and Northing."""
#     easting, northing = [], []
#     zone_num, zone_let = None, None
#     for la, lo in zip(np.ravel(lat), np.ravel(lon)):
#         if np.isnan(la) or np.isnan(lo):
#             easting.append(np.nan)
#             northing.append(np.nan)
#         else:
#             e, n, z_num, z_let = utm.from_latlon(la, lo)
#             easting.append(e)
#             northing.append(n)
#             zone_num, zone_let = z_num, z_let
#     return (
#         np.array(easting).reshape(lat.shape),
#         np.array(northing).reshape(lat.shape),
#         f"{zone_num} {zone_let}",
#     )



# %%
from pyproj import Transformer

def deg2utm_vec(lat, lon):
    easting, northing = [], []
    zone_num, zone_let = None, None
    for la, lo in zip(lat, lon):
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
    return np.array(easting), np.array(northing), (zone_num, zone_let)


# %%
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



# %%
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
    min_rows: int = 0,
    min_cols: int = 0
):
    """Extract and reference velocity grid while forcing shape alignment."""
    # 1. Align grid dimensions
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

    # 2. Filtering
    iok = (XGRD >= UTMranges[0]) & (XGRD <= UTMranges[1])
    jok = (YGRD >= UTMranges[2]) & (YGRD <= UTMranges[3])
    kok = iok & jok & np.isfinite(VGRD)

    if SGRD is not None and np.any(np.isfinite(SGRD)):
        kok = kok & (np.abs(VGRD / SGRD) > 2.0)

    # 3. Reference selection
    if iReferencePoint == 0:
        kref = np.isfinite(VGRD) & np.isfinite(XGRD) & np.isfinite(YGRD)
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. overall median"
    # elif iReferencePoint == 1:
    #     ref_x = AV.get("REF_X", None)
    #     ref_y = AV.get("REF_Y", None)
    #     rx = int(ref_x) - 1 if ref_x is not None else -1
    #     ry = int(ref_y) - 1 if ref_y is not None else -1

    #     if 0 <= rx < VGRD.shape[0] and 0 <= ry < VGRD.shape[1]:
    #         if np.isfinite(VGRD[rx, ry]):
    #             tstring = "w.r.t. most coherent pixel"
    #             V0 = VGRD[rx, ry]
    #             kref = np.zeros(VGRD.shape, dtype=bool)
    #             kref[rx, ry] = True
    #         else:
    #             V0 = 0.0
    #             tstring = "from MintPy"
    #             kref = np.isfinite(VGRD)
    #     else:
    #         V0 = 0.0
    #         tstring = "from MintPy"
    #         kref = np.isfinite(VGRD)
    elif iReferencePoint == 1:
        ref_x = AV.get("REF_X", None)
        ref_y = AV.get("REF_Y", None)
        rx = int(ref_x) if ref_x is not None else -1  # column (axis 1, Easting)
        ry = int(ref_y) if ref_y is not None else -1  # row    (axis 0, Northing)

        if 0 <= ry < VGRD.shape[0] and 0 <= rx < VGRD.shape[1]:
            if np.isfinite(VGRD[ry, rx]):
                tstring = "w.r.t. most coherent pixel"
                V0 = VGRD[ry, rx]
                kref = np.zeros(VGRD.shape, dtype=bool)
                kref[ry, rx] = True
            else:
                V0 = 0.0
                tstring = "from MintPy"
                kref = np.isfinite(VGRD)
    elif iReferencePoint == 4:
        iref_b = iok & (np.abs(XGRD - Eref) <= refRadius)
        jref_b = jok & (np.abs(YGRD - Nref) <= refRadius)
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = f"w.r.t. median square at (E,N) =({Eref/kilo:.3f} {Nref/kilo:.3f}) [km]"
    else:
        kref = np.isfinite(VGRD)
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. default median"

    iref, jref = np.where(kref)
    V2 = (VGRD - V0) / np.cos(np.radians(IGRD))
    kok = kok & np.isfinite(V2)

    return (
        V2,
        tstring,
        iref,
        jref,
        kref,
        kok,
        V0,
        XGRD,
        YGRD,
        IGRD,
        min_rows,
        min_cols,
    )



# %%
def extract_and_plot_timeseries(
    AT, DT,
    site: str,
    soln: str,
    wellToWatch: str,
    target_lat: float,
    target_lon: float,
    ref_radius_px: int = 0,
    nfTser: int = 1,
    show_plot: bool = True,
    min_rows: int = 0,
    min_cols: int = 0
) -> tuple:
    """Extracts vertical displacement time series from MintPy timeseries and geometry files,

    derives spatial indices from lat/lon, fits linear/quadratic trends, and plots the result.

    Args:
        fnameT (str): Path to timeseries.h5 file.
        fnameG (str): Path to geometry file (e.g., geometryGeo.h5 or inputs/geometryGeo.h5).
        site (str): Site name identifier.
        sSoln (str): MintPy solution identifier.
        wellToWatch (str): Well identifier label for plot title.
        target_lat (float): Latitude of the target well/point.
        target_lon (float): Longitude of the target well/point.
        ref_radius_px (int, optional): Radius in pixels around target for reference averaging.
        nfTser (int, optional): Figure number offset for plot title.
        show_plot (bool, optional): Whether to trigger plt.show().

    Returns:
        tuple: (dates, uz_series_mm, p_line, p_quad, fig, ax) or (None, ...) if file missing.
    """

    timeseries = DT.get("timeseries")
    dates_str = DT.get("date", [])

    dates = [
        datetime.strptime(
            d.decode("utf-8") if isinstance(d, bytes) else str(d),
            "%Y%m%d",
        )
        for d in dates_str
    ]

    # Shape alignment for time series stack vs geometry
    ts_rows = min(timeseries.shape[1], min_rows)
    ts_cols = min(timeseries.shape[2], min_cols)

    timeseries = timeseries[:, :ts_rows, :ts_cols]
    cos_inc = np.cos(np.radians(inc_angle[:ts_rows, :ts_cols]))
    kref_slice = kref[:ts_rows, :ts_cols]

    uz_series = []
    for it in range(len(dates)):
        uz1 = timeseries[it, iTrk, jTrk] / cos_inc[iTrk, jTrk]
        if np.any(kref_slice):
            uz0 = np.nanmedian(
                timeseries[it, kref_slice] / cos_inc[kref_slice]
            )
        else:
            uz0 = np.nanmean(timeseries[it, :, :] / cos_inc)
        uz_series.append(uz1 - uz0)

    uz_series = np.array(uz_series)

    # Linear & Quadratic Fits
    t_days = np.array([(d - dates[0]).days for d in dates])
    p_line = np.polyfit(t_days, uz_series / milli, 1)
    p_quad = np.polyfit(t_days, uz_series / milli, 2)

    # Time Series Visualization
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
    ax.set_title(
        f"Figure {nfTser}. mintpy{soln} Vertical Displacement ({site} Well {wellToWatch})"
    )
    ax.grid(True)
    plt.legend()
    
    if show_plot:
        plt.show()

    return dates, uz_series, p_line, p_quad, fig, ax

# %%
# def deg2utm_vec(lat, lon):
#     """Convert numpy arrays of lat/lon to UTM Easting and Northing."""
#     easting, northing, zone_num, zone_let = [], [], None, None
#     for la, lo in zip(np.ravel(lat), np.ravel(lon)):
#         if np.isnan(la) or np.isnan(lo):
#             easting.append(np.nan)
#             northing.append(np.nan)
#         else:
#             e, n, z_num, z_let = utm.from_latlon(la, lo)
#             easting.append(e)
#             northing.append(n)
#             zone_num, zone_let = z_num, z_let
#     return (np.array(easting).reshape(lat.shape), 
#             np.array(northing).reshape(lat.shape), 
#             f"{zone_num} {zone_let}")


# %%

def read_mintpy_h5(fname):
    """Read data and attributes from a MintPy HDF5 file."""
    data_dict = {}
    attr_dict = {}
    with h5py.File(fname, 'r') as hf:
        # Attributes
        for k, v in hf.attrs.items():
            attr_dict[k] = v.decode('utf-8') if isinstance(v, bytes) else v
        
        # Datasets
        for k in hf.keys():
            data_dict[k] = np.array(hf[k])
            
    return attr_dict, data_dict



# %%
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
    # -------------------------------------------------------------------------
    # 1. Shape Alignment: Crop all 2D grids to minimum common dimensions
    # -------------------------------------------------------------------------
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

    kilo = 1000.0

    # -------------------------------------------------------------------------
    # 2. Spatial and finite bounds filtering
    # -------------------------------------------------------------------------
    iok = (XGRD >= UTMranges[0]) & (XGRD <= UTMranges[1])
    jok = (YGRD >= UTMranges[2]) & (YGRD <= UTMranges[3])
    kok = iok & jok & np.isfinite(VGRD)

    # Signal-to-Noise Ratio (SNR) filtering
    if SGRD is not None and np.any(np.isfinite(SGRD)):
        kok = kok & (np.abs(VGRD / SGRD) > 2.0)
    else:
        warnings.warn("SGRD is not defined or contains no finite values.")

    # -------------------------------------------------------------------------
    # 3. Select reference point style
    # -------------------------------------------------------------------------
    if iReferencePoint == 0:
        # Overall median
        kref = np.isfinite(VGRD) & np.isfinite(XGRD) & np.isfinite(YGRD)
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. overall median"

    elif iReferencePoint == 1:
        # Most coherent pixel from MintPy metadata
        ref_x = AV.get("REF_X", None)
        ref_y = AV.get("REF_Y", None)

        rx = int(ref_x) - 1 if ref_x is not None else -1
        ry = int(ref_y) - 1 if ref_y is not None else -1

        if 0 <= rx < VGRD.shape[0] and 0 <= ry < VGRD.shape[1]:
            if np.isfinite(VGRD[rx, ry]):
                tstring = "w.r.t. most coherent pixel"
                V0 = VGRD[rx, ry]
                kref = np.zeros(VGRD.shape, dtype=bool)
                kref[rx, ry] = True
            else:
                warnings.warn("velocity at most coherent pixel is NaN")
                V0 = 0.0
                tstring = "from MintPy"
                kref = np.isfinite(VGRD)
        else:
            warnings.warn("most coherent pixel is outside of AOI")
            V0 = 0.0
            tstring = "from MintPy"
            kref = np.isfinite(VGRD)

    elif iReferencePoint == 2:
        # Minimum standard deviation pixel
        if SGRD is not None and np.any(np.isfinite(SGRD)):
            flat_idx = np.nanargmin(SGRD)
            iref_idx, jref_idx = np.unravel_index(flat_idx, SGRD.shape)
            V0 = VGRD[iref_idx, jref_idx]
            kref = np.zeros(VGRD.shape, dtype=bool)
            kref[iref_idx, jref_idx] = True
            tstring = "w.r.t. pixel with minimum std dev"
        else:
            V0 = np.nanmedian(VGRD[kok])
            kref = kok
            tstring = "w.r.t. median fallback"

    elif iReferencePoint == 3:
        # SW corner median
        iref_b = (XGRD - UTMranges[0] <= 2 * refRadius) & (
            XGRD - UTMranges[0] > 0
        )
        jref_b = (YGRD - UTMranges[2] <= 2 * refRadius) & (
            YGRD - UTMranges[2] > 0
        )
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. median SW corner"

    elif iReferencePoint == 4:
        # Area around specified (Eref, Nref) reference point
        iref_b = iok & (np.abs(XGRD - Eref) <= refRadius)
        jref_b = jok & (np.abs(YGRD - Nref) <= refRadius)
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = f"w.r.t. median square at (E,N) =({Eref/kilo:.3f} {Nref/kilo:.3f}) [km]"

    elif iReferencePoint == 5:
        # NW corner median
        iref_b = (XGRD - UTMranges[0] <= 2 * refRadius) & (
            XGRD - UTMranges[0] > 0
        )
        jref_b = (YGRD - UTMranges[3] <= 0) & (
            YGRD - UTMranges[3] >= -2 * refRadius
        )
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. SW corner"

    elif iReferencePoint == 6:
        # NE corner median
        iref_b = (XGRD - UTMranges[1] <= 0) & (
            XGRD - UTMranges[1] >= -2 * refRadius
        )
        jref_b = (YGRD - UTMranges[3] <= 0) & (
            YGRD - UTMranges[3] >= -2 * refRadius
        )
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. NE corner"

    elif iReferencePoint == 7:
        # SE corner median
        iref_b = (XGRD - UTMranges[1] <= 0) & (
            XGRD - UTMranges[1] >= -2 * refRadius
        )
        jref_b = (YGRD - UTMranges[2] <= 2 * refRadius) & (
            YGRD - UTMranges[2] > 0
        )
        kref = iref_b & jref_b
        V0 = np.nanmedian(VGRD[kref])
        tstring = "w.r.t. NE corner"

    else:
        raise ValueError(f"unknown iReferencePoint {iReferencePoint}")

    # Reference indices extraction
    iref, jref = np.where(kref)

    # -------------------------------------------------------------------------
    # 4. Vertical projection using incidence angle (IGRD in degrees)
    # -------------------------------------------------------------------------
    V2 = (VGRD - V0) / np.cos(np.radians(IGRD))

    # Mask valid values
    kok = kok & np.isfinite(V2)
    nok = np.count_nonzero(kok)

    if nok < 100:
        warnings.warn(f"Very few points {nok}")

    return V2, tstring, iref, jref, kref, kok, V0


# %%
# Main Processing Loop LOGIC # ==========================================
doTimeSeries = True
doMaps = True
saveFigs = True
saveCSVs = True
doRsync = False

sites =["CARAP"]
#sites = ["TOLGO"] # 
#sites = ["SANEM"] # San Emidio
#sites = ["DIXVA"] # Dixie Valley

#DataDirLocal = "/Volumes/feigl/insar"
DataDirLocal = "/data/insar"
DataDirRemote = "emidio:/data/insar"


for site in sites:
    Twells = pd.DataFrame()
    sSolns = []
    wellToWatch = ""

    # Query site parameters
    site_cfg = get_site_config(site)

    # Unpack dictionary directly or access keys
    well_to_watch = site_cfg["wellToWatch"]
    Eref, Nref = site_cfg["Eref"], site_cfg["Nref"]
    wells_df = site_cfg["Twells"] 
    aord = site_cfg["aord"] 
    solns = site_cfg["solns"]
    iReferenceStyle = site_cfg["iReferenceStyle"]
    refRadius = site_cfg["refRadius"]

    for soln in solns:
            dname = os.path.join(DataDirLocal, site, "SDK", f"{aord}", f"mintpy{soln}")

            if not os.path.exists(dname):
                os.makedirs(dname, exist_ok=True)

            fnameV = os.path.join(dname, "velocity.h5")
            fnameT = os.path.join(dname, "timeseries.h5")
            fnameG = os.path.join(dname, "inputs", "geometryGeo.h5")

            if doRsync:
                try:
                    subprocess.run(["bash", "go.sh"], check=True)
                except Exception:
                    print("rsync call skipped or failed. Continuing locally...")

            # ----------------------------------
            # Read Velocity & Geometry
            # ----------------------------------
            
            if not os.path.isfile(fnameV):
                raise FileNotFoundError(f"Velocity file not found: {fnameV}")
            if not os.path.isfile(fnameG):
                raise FileNotFoundError(f"Geometry file not found: {fnameG}")

            AV, DV_raw = read_mintpy_h5(fnameV)
            velocity = DV_raw.get("velocity", list(DV_raw.values())[0])

            no_data_val = float(AV.get("NO_DATA_VALUE", np.nan))
            if not np.isnan(no_data_val):
                velocity[np.isclose(velocity, no_data_val)] = np.nan

            AG, DG = read_mintpy_h5(fnameG)
            inc_angle = DG.get("incidenceAngle")
            # Make sure the geometry grid matches the velocity grid before using it
            min_rows = min(velocity.shape[0], inc_angle.shape[0] if inc_angle is not None else velocity.shape[0])
            min_cols = min(velocity.shape[1], inc_angle.shape[1] if inc_angle is not None else velocity.shape[1])

            velocity = velocity[:min_rows, :min_cols]
            if inc_angle is not None:
                inc_angle = inc_angle[:min_rows, :min_cols]

            # Meshgrid coordinate generation
            if AV.get("X_UNIT") == "degrees":
                lons = np.linspace(float(AV["X_FIRST"]),float(AV["X_FIRST"]) + (int(AV["WIDTH"])  - 1) * float(AV["X_STEP"]), int(AV["WIDTH"]))
                lats = np.linspace(float(AV["Y_FIRST"]),float(AV["Y_FIRST"]) + (int(AV["LENGTH"]) - 1) * float(AV["Y_STEP"]), int(AV["LENGTH"]))
                XGRD, YGRD = np.meshgrid(lons, lats)
                XGRD, YGRD, _ = deg2utm_vec(YGRD, XGRD)
            else:
                e_coords = np.linspace( float(AV["X_FIRST"]), float(AV["X_FIRST"]) + (int(AV["WIDTH"])  - 1) * float(AV["X_STEP"]), int(AV["WIDTH"]), )
                n_coords = np.linspace( float(AV["Y_FIRST"]), float(AV["Y_FIRST"]) + (int(AV["LENGTH"]) - 1) * float(AV["Y_STEP"]), int(AV["LENGTH"]), )
                XGRD, YGRD = np.meshgrid(e_coords, n_coords)
            UTMranges = [np.nanmin(XGRD), np.nanmax(XGRD), np.nanmin(YGRD), np.nanmax(YGRD)]

            # ----------------------------------
            # Execute Referencing & Shape Alignment
            # ----------------------------------
            V2, tstring, iref, jref, kref, kok, V0  = extract_and_reference_velocity(
                AV, velocity, None, XGRD, YGRD, inc_angle, UTMranges, iReferenceStyle, Eref, Nref, refRadius)

            # Target Pixel Identification
            if (not Twells.empty
                and "Well_Name" in Twells.columns
                and wellToWatch in Twells["Well_Name"].values):
                well_row = Twells[Twells["Well_Name"] == wellToWatch].iloc[0]
                print(f"{well_row}")

                wellE = well_row["Easting_m"]
                wellN = well_row["Northing_m"]
                        
                print(f"{wellE}, {wellN}")
                rdist = np.hypot(XGRD - wellE, YGRD - wellN)
                iTrk, jTrk = np.unravel_index(np.nanargmin(rdist), rdist.shape)
            else:
                iTrk, jTrk = np.unravel_index(np.nanargmin(V2), V2.shape)

            iTrk = min(iTrk, min_rows - 1)
            jTrk = min(jTrk, min_cols - 1)

            # ----------------------------------
            # Plot Spatial Velocity Map
            # ----------------------------------
            print("XGRD shape:", XGRD.shape, "V2 shape:", V2.shape)
            print("Eref, Nref:", Eref, Nref)
            print("XGRD range:", UTMranges[:2], "YGRD range:", UTMranges[2:])
            print("kref type/shape/dtype:", type(kref), getattr(kref, "shape", None), getattr(kref, "dtype", None))
            print("iref, jref:", iref, jref, "-> Plotted Ref (E, N):", XGRD[iref, jref], YGRD[iref, jref])
            if doMaps:
                fig, ax = plt.subplots(figsize=(10, 8))
                ax.set_facecolor([0.9, 0.9, 0.9])

                qlim1 = np.nanpercentile(np.abs(V2[kok]), 99)
                climits = [-qlim1 / milli, qlim1 / milli]

                sc = ax.scatter( XGRD[kok] / kilo, YGRD[kok] / kilo, c=V2[kok] / milli, s=15, cmap="coolwarm", vmin=climits[0], vmax=climits[1], edgecolors="none", )

                if kref is not None and np.sum(kref) < 1000:
                    ax.scatter( XGRD[kref] / kilo, YGRD[kref] / kilo, s=8, c="k", label="reference pixel", )

                ax.plot( XGRD[iTrk, jTrk] / kilo, YGRD[iTrk, jTrk] / kilo, "yo", markersize=12, fillstyle="none", markeredgewidth=2, label="monitored pixel", )

                if not Twells.empty and "Easting_m" in Twells.columns:
                    ax.plot( Twells["Easting_m"] / kilo, Twells["Northing_m"] / kilo, "r^", markersize=8, fillstyle="none", label="Wells", )

                ax.set_aspect("equal")
                ax.set_xlabel("UTM Easting [km]")
                ax.set_ylabel("UTM Northing [km]")
                cb = plt.colorbar(sc, ax=ax)
                cb.set_label("mm/year")

                tStamp = f"{AV.get('START_DATE', '')} to {AV.get('END_DATE', '')}"
                ax.set_title(f"Figure {nfMaps}. mintpy{soln} Site {site} {tStamp}")
                plt.legend()
                plt.show()

        
            if doTimeSeries and os.path.exists(fnameT):
                if not os.path.isfile(fnameT):
                    raise FileNotFoundError(f"Timeseries file not found: {fnameT}")
                AT, DT = read_mintpy_h5(fnameT)

                dates, uz_mm, p_line, p_quad, fig, ax = extract_and_plot_timeseries(
                    AT, DT, site=site_cfg["site"],soln=soln,
                    wellToWatch=site_cfg["wellToWatch"],
                    target_lat=site_cfg["gps_lat"], target_lon=site_cfg["gps_lon"],
                    show_plot=True, min_rows=min_rows, min_cols=min_cols)
