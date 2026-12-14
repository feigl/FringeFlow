import datetime as dt
import os
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple
import h5py
import numpy as np

""" 
octtree.py
Use octtree resampling to generate hdf file of wrapped phase and associated metadata.
For each leaf, use a fitting model function with five parameters:
    "los0c", desc="arbitrary additive LOS displacement at center of leaf, positive upward", units='m'
    "gradx", desc="eastward gradient", units='m/m'
    "grady", desc="northward gradient", units='m/m'
    "gradz", desc="upward gradient", units='m/m'
    "trate", desc="time-derivative of LOS displacement", units='m/s'

Use right-handed coordinate system (X,Y,Z) = (Easting, Northing, Elevation) in meters from input geometry 

Use circular mean deviation (CMD) of modeled minus observed residuals as misfit function for deciding to split leaf.
Each data set should include data sets of the following sizes.
These values should be included as attributes:
    Npairs number of interferometric pairs
    Nepochs number of epochs
    Npixels number of valid pixels 
    Nleaves number of octree leaves
    Nx number of columns in original image
    Ny number of rows in original image
    Dx step size in original image in meters
    Dy step size in original image in meters
    Xmin minimum value of X-coordinates of pixel centers
    Xmax maximum value of X-coordinates of pixel centers
    Ymin minimum value of Y-coordinates of pixel centers
    Ymax maximum value of Y-coordinates of pixel centers
    ExtW Westward extent of image = Xmin - abs(Dx)/2
    ExtE Eastward extent of image = Xmax + abs(Dx)/2
    ExtS Southward extent of image = Ymin - abs(Dy)/2
    ExtN Northward extent of image = Ymin + abs(Dy)/2

Each of the following datasets should have the same shape (Nleaves,1). 
Compression should be gzip.
Variable names starting with letter i should be dtype=int32. 
All other variables should be stored as float.

Add print statements with progress, diagnostic statistics, and file names.
Retain these comments.

---------

HDF5 dataset "/leaf_id": desc="ID number of leaf", units="1"
HDF5 dataset "/ix0", desc="starting index along X-axis", units='1"
HDF5 dataset "/ix1", desc="ending   index along X-axis", units='1"
HDF5 dataset "/iy0", desc="starting index along Y-axis", units='1"
HDF5 dataset "/iy1", desc="ending   index along Y-axis", units='1"
HDF5 dataset "/it0", desc="starting index along t-axis", units='1"
HDF5 dataset "/it1", desc="ending   index along t-axis", units='1"
HDF5 dataset "/xc",  desc="x-coordinate of center of leaf", units='m"
HDF5 dataset "/yc",  desc="y-coordinate of center of leaf", units='m"
HDF5 dataset "/zc",  desc="z-coordinate of center of leaf", units='m"
HDF5 dataset "/tc1", desc="date1 of center of leaf. YYYYMMDD", units='UTC"
HDF5 dataset "/tc2", desc="date2 of center of leaf. YYYYMMDD", units='UTC"
HDF5 dataset "/tc2", desc="date2 of center of leaf. YYYYMMDD", units='UTC"
HDF5 dataset "/dts", desc="time span of leaf", units='s"
HDF5 dataset "/los0c", desc="arbitrary additive LOS displacement at center of leaf", units='m"
HDF5 dataset "/gradx", desc="eastward gradient", units='m/m"
HDF5 dataset "/grady", desc="northward gradient", units='m/m"
HDF5 dataset "/gradz", desc="upward gradient", units='m/m"
HDF5 dataset "/trate", desc="time-derivative of LOS displacement", units='m/s"
HDF5 dataset "/uvE", desc="Eastward  component of unit vector pointing from pixel center toward satellite at reference epoch", units="1"
HDF5 dataset "/uvN", desc="Northward component of unit vector pointing from pixel center toward satellite at reference epoch", units="1"
HDF5 dataset "/uvU", desc="Upward    component of unit vector pointing from pixel center toward satellite at reference epoch", units="1"
HDF5 dataset "/cmd": desc="circular mean deviation", units="radian"
 """
# ----
# These data sets may be useful for validation
# HDF5 dataset "/leaf_id             ": shape=(Npixels, Npairs)       , dtype=int32     , compression=gzip
# HDF5 dataset "/mask                ": shape=(Npixels, Npairs)       , dtype=uint8     , compression=gzip
# HDF5 dataset "/omega_t             ": shape=(Npixels, Npairs)       , dtype=float32   , compression=gzip
# HDF5 dataset "/omega_x             ": shape=(Npixels, Npairs)       , dtype=float32   , compression=gzip
# HDF5 dataset "/omega_y             ": shape=(Npixels, Npairs)       , dtype=float32   , compression=gzip
# HDF5 dataset "/wrapPhase_resampled ": shape=(Npixels, Npairs)       , dtype=float32   , compression=gzip
# HDF5 dataset "/yyyymmdd1           ": shape=(Npairs,1)               , dtype=|S8       , compression=None
# HDF5 dataset "/yyyymmdd2           ": shape=(Npairs,1)               , dtype=|S8       , compression=None
# HDF5 dataset "/delta_t_days        ": shape=(Npairs,1)               , dtype=float64   , compression=None
# HDF5 dataset "/easting             ": shape=(Npixels,1)              , dtype=float64   , compression=None
# HDF5 dataset "/northing            ": shape=(Npixels,1)              , dtype=float64   , compression=None


def _print_array_stats(name: str, arr: np.ndarray) -> None:
    """Prints shape, dtype, NaN count, zero count, and min/max for diagnostics."""
    total = arr.size
    if total == 0:
        print(f"  [STATS] {name}: shape={arr.shape}, dtype={arr.dtype} (EMPTY)")
        return
    if np.issubdtype(arr.dtype, np.floating):
        n_nan = int(np.isnan(arr).sum())
        n_inf = int(np.isinf(arr).sum())
        n_zero = int((arr == 0).sum())
        finite_vals = arr[np.isfinite(arr)]
        vmin = float(np.min(finite_vals)) if finite_vals.size > 0 else np.nan
        vmax = float(np.max(finite_vals)) if finite_vals.size > 0 else np.nan
        print(
            f"  [STATS] {name}: shape={arr.shape}, dtype={arr.dtype} | "
            f"NaN={n_nan:,} ({100.0 * n_nan / total:.2f}%), Inf={n_inf:,}, "
            f"Zero={n_zero:,} | min={vmin:.6g}, max={vmax:.6g}"
        )
    else:
        n_zero = int((arr == 0).sum())
        n_nonzero = total - n_zero
        print(
            f"  [STATS] {name}: shape={arr.shape}, dtype={arr.dtype} | "
            f"NonZero={n_nonzero:,} ({100.0 * n_nonzero / total:.2f}%), "
            f"Zero={n_zero:,} | min={int(np.min(arr))}, max={int(np.max(arr))}"
        )


def _write_leaf_dataset(
    f_out: h5py.File,
    name: str,
    data: np.ndarray,
    desc: str,
    units: str,
) -> None:
    """
    Writes a 2-D (Nleaves, 1) gzip-compressed dataset with standardized metadata.
    Variable names starting with 'i' use dtype=int32; all others use float64.
    """
    is_int_var = name.startswith("i")
    target_dtype = np.int32 if is_int_var else np.float64
    arr_2d = np.asarray(data, dtype=target_dtype).reshape(-1, 1)

    ds = f_out.create_dataset(
        name,
        data=arr_2d,
        compression="gzip",
        compression_opts=4,
    )
    ds.attrs["desc"] = desc
    ds.attrs["units"] = units
    _print_array_stats(f"/{name} (units={units})", arr_2d)


# ==============================================================================
# STEP 0: Re-wrap unwrapPhase into wrapPhase inside inputs/ifgramStack.h5
# ==============================================================================
def step0_create_wrap_phase(
    ifgram_h5_path: str = "inputs/ifgramStack.h5",
    overwrite: bool = False,
) -> None:
    """
    Creates the 'wrapPhase' dataset in inputs/ifgramStack.h5 by wrapping
    'unwrapPhase' modulo 2*pi onto [-pi, pi), preserving NaNs and MintPy
    chunking/compression settings.
    """
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 0: Re-wrapping unwrapPhase -> wrapPhase in ifgramStack.h5")
    print("=" * 72)
    print(f"  Target HDF5 file  : {os.path.abspath(ifgram_h5_path)}")

    if not os.path.exists(ifgram_h5_path):
        raise FileNotFoundError(f"Missing input file: {os.path.abspath(ifgram_h5_path)}")

    with h5py.File(ifgram_h5_path, "r+") as f_ifg:
        print(f"  Existing keys     : {list(f_ifg.keys())}")
        if "unwrapPhase" not in f_ifg:
            raise KeyError(f"'unwrapPhase' dataset not found in {ifgram_h5_path}")

        if "wrapPhase" in f_ifg:
            if not overwrite:
                print("  [SKIP] 'wrapPhase' already exists (set overwrite=True to recompute).")
                _print_array_stats("existing wrapPhase", f_ifg["wrapPhase"][:])
                return
            print("  [INFO] Overwriting existing 'wrapPhase' dataset...")
            del f_ifg["wrapPhase"]

        unw_ds = f_ifg["unwrapPhase"]
        shape = unw_ds.shape
        dtype = unw_ds.dtype
        chunks = unw_ds.chunks
        compression = unw_ds.compression
        compression_opts = unw_ds.compression_opts

        print(
            f"  [INFO] unwrapPhase: shape={shape}, dtype={dtype}, "
            f"chunks={chunks}, compression={compression}"
        )

        wrap_ds = f_ifg.create_dataset(
            "wrapPhase",
            shape=shape,
            dtype=dtype,
            chunks=chunks,
            compression=compression,
            compression_opts=compression_opts,
        )
        for k, v in unw_ds.attrs.items():
            wrap_ds.attrs[k] = v
        wrap_ds.attrs["UNIT"] = "radian"

        # Process layer-by-layer along axis 0 (N_ifgram) to keep memory usage low
        n_layers = shape[0]
        total_nans = 0
        for it in range(n_layers):
            unw_slice = unw_ds[it, :, :]
            nan_mask = ~np.isfinite(unw_slice)
            total_nans += int(nan_mask.sum())

            wrap_slice = (unw_slice + np.pi) % (2.0 * np.pi) - np.pi
            wrap_slice[nan_mask] = np.nan
            wrap_ds[it, :, :] = wrap_slice.astype(dtype)

        total_voxels = int(np.prod(shape))
        print(
            f"  [STATS] wrapPhase written: shape={shape}, dtype={dtype} | "
            f"NaN={total_nans:,} ({100.0 * total_nans / total_voxels:.2f}%)"
        )

    print(f"  [DONE] Step 0 finished in {time.time() - t0:.2f}s")


# ==============================================================================
# STEP 1: Quantize MintPy ifgramStack.h5 to 8-bit Wrapped Phase + Mask
# ==============================================================================
def step1_quantize_mintpy_stack(
    ifgram_h5_path: str = "inputs/ifgramStack.h5",
    geom_h5_path: str = "inputs/geometryGeo.h5",
    out_quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    coh_thresh: float = 0.25,
) -> None:
    """
    Reads MintPy geocoded outputs (ifgramStack.h5 and geometryGeo.h5),
    filters dropped interferograms, quantizes wrapped phase [-pi, pi) onto
    uint8 [0, 255], and saves mask, DEM elevation, LOS unit vectors (E, N, U),
    and right-handed UTM (X, Y) coordinate vectors.
    """
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 1: Quantizing MintPy wrapped phase stack to 8-bit integers")
    print("=" * 72)
    print(f"  Working directory : {os.getcwd()}")
    print(f"  Input ifgramStack : {os.path.abspath(ifgram_h5_path)}")
    print(f"  Input geometryGeo : {os.path.abspath(geom_h5_path)}")
    print(f"  Output 8-bit H5   : {os.path.abspath(out_quant_h5_path)}")

    if not os.path.exists(ifgram_h5_path):
        raise FileNotFoundError(f"Missing input file: {os.path.abspath(ifgram_h5_path)}")
    if not os.path.exists(geom_h5_path):
        raise FileNotFoundError(f"Missing input file: {os.path.abspath(geom_h5_path)}")

    os.makedirs(os.path.dirname(os.path.abspath(out_quant_h5_path)), exist_ok=True)

    with h5py.File(ifgram_h5_path, "r") as f_ifg, h5py.File(geom_h5_path, "r") as f_geo:
        print(f"  ifgramStack keys  : {list(f_ifg.keys())}")
        print(f"  geometryGeo keys  : {list(f_geo.keys())}")

        if "wrapPhase" not in f_ifg:
            raise KeyError(f"'wrapPhase' dataset not found in {ifgram_h5_path}. Run step0 first.")

        phase_raw = f_ifg["wrapPhase"][:]
        dates = f_ifg["date"][:]
        _print_array_stats("raw wrapPhase (MintPy order)", phase_raw)

        has_coh = "coherence" in f_ifg
        coh = f_ifg["coherence"][:] if has_coh else None
        if has_coh:
            _print_array_stats("raw coherence", coh)
        else:
            print("  [INFO] 'coherence' dataset not found; skipping coherence threshold.")

        # Filter out pairs marked False in dropIfgram if present
        if "dropIfgram" in f_ifg:
            keep_ifgram = f_ifg["dropIfgram"][:].astype(bool)
            n_dropped = int((~keep_ifgram).sum())
            print(
                f"  [IFGRAM] dropIfgram: keeping {keep_ifgram.sum()}/{len(keep_ifgram)} "
                f"pairs (dropping {n_dropped})"
            )
            phase_raw = phase_raw[keep_ifgram, :, :]
            dates = dates[keep_ifgram]
            if has_coh:
                coh = coh[keep_ifgram, :, :]

        attrs = dict(f_ifg.attrs)
        for k, v in f_geo.attrs.items():
            attrs.setdefault(k, v)

        # Compute exact time spans Delta_t in days for each interferometric pair
        delta_t_days = np.zeros(dates.shape[0], dtype=np.int32)
        for idx, (d1, d2) in enumerate(dates):
            s1 = d1.decode("utf-8") if isinstance(d1, bytes) else str(d1)
            s2 = d2.decode("utf-8") if isinstance(d2, bytes) else str(d2)
            t1 = dt.datetime.strptime(s1, "%Y%m%d")
            t2 = dt.datetime.strptime(s2, "%Y%m%d")
            delta_t_days[idx] = abs((t2 - t1).days)

        non_mult_12 = int(np.sum(delta_t_days % 12 != 0))
        print(
            f"  [TIME] Loaded {len(delta_t_days)} interferometric pairs | "
            f"Delta_t range: [{delta_t_days.min()}, {delta_t_days.max()}] days | "
            f"Non-12-day multiples: {non_mult_12}"
        )

        # Transpose from MintPy (N_t, N_y, N_x) -> (N_x, N_y, N_t)
        pha_xyt = np.transpose(phase_raw, (2, 1, 0))
        nx, ny, nt = pha_xyt.shape
        total_voxels = pha_xyt.size
        print(f"  [GRID] Transposed stack to (i_x, i_y, i_t) = ({nx}, {ny}, {nt}) = {total_voxels:,} voxels")

        # Track mask attrition step-by-step
        finite_mask = np.isfinite(pha_xyt)
        print(
            f"  [MASK] Finite phase voxels           : {finite_mask.sum():,} / {total_voxels:,} "
            f"(NaN/Inf: {total_voxels - finite_mask.sum():,})"
        )

        nonzero_mask = finite_mask & (pha_xyt != 0.0)
        print(f"  [MASK] After excluding exact 0.0     : {nonzero_mask.sum():,} / {total_voxels:,}")

        valid_mask = nonzero_mask.copy()
        if has_coh:
            coh_xyt = np.transpose(coh, (2, 1, 0))
            valid_mask &= np.isfinite(coh_xyt) & (coh_xyt >= coh_thresh)
            print(f"  [MASK] After coherence >= {coh_thresh:<4}       : {valid_mask.sum():,} / {total_voxels:,}")

        if "waterMask" in f_geo:
            wmask_raw = f_geo["waterMask"][:]
            _print_array_stats("waterMask (raw)", wmask_raw)
            wmask = (wmask_raw > 0).T[:, :, np.newaxis]
            valid_mask &= wmask
            print(f"  [MASK] After waterMask > 0           : {valid_mask.sum():,} / {total_voxels:,}")

        if "shadowMask" in f_geo:
            smask_raw = f_geo["shadowMask"][:]
            _print_array_stats("shadowMask (raw)", smask_raw)
            smask = (smask_raw == 0).T[:, :, np.newaxis]
            valid_mask &= smask
            print(f"  [MASK] After shadowMask == 0         : {valid_mask.sum():,} / {total_voxels:,}")

        if valid_mask.sum() == 0:
            raise ValueError(
                "Zero valid voxels remain after masking! Check wrapPhase values, coh_thresh, or waterMask."
            )

        # Map phase [-pi, pi) -> [0, 2pi) -> uint8 [0, 255]
        pha_wrapped = np.mod(np.nan_to_num(pha_xyt, nan=0.0), 2.0 * np.pi)
        pha_uint8 = np.floor(pha_wrapped * (256.0 / (2.0 * np.pi))).astype(np.uint8)
        pha_uint8[~valid_mask] = 0
        _print_array_stats("quantized wrapPhase_uint8", pha_uint8)

        # Extract DEM elevation Z (upward in meters) in (N_x, N_y) order
        height_xy = None
        if "height" in f_geo:
            height_xy = f_geo["height"][:].T.astype(np.float64)
            _print_array_stats("DEM height (i_x, i_y)", height_xy)
        else:
            print("  [WARN] 'height' dataset not found in geometryGeo.h5; Z will be NaN.")

        # Compute LOS unit vector pointing from ground pixel toward satellite (E, N, U)
        # MintPy convention: incidenceAngle (deg from vertical), azimuthAngle (deg CCW from East)
        uv_e_xy = None
        uv_n_xy = None
        uv_u_xy = None
        if ("incidenceAngle" in f_geo) and ("azimuthAngle" in f_geo):
            inc_rad = np.deg2rad(f_geo["incidenceAngle"][:].T.astype(np.float64))
            az_rad = np.deg2rad(f_geo["azimuthAngle"][:].T.astype(np.float64))
            uv_e_xy = np.sin(inc_rad) * np.cos(az_rad)
            uv_n_xy = np.sin(inc_rad) * np.sin(az_rad)
            uv_u_xy = np.cos(inc_rad)
            _print_array_stats("LOS unit vector uvE (i_x, i_y)", uv_e_xy)
            _print_array_stats("LOS unit vector uvN (i_x, i_y)", uv_n_xy)
            _print_array_stats("LOS unit vector uvU (i_x, i_y)", uv_u_xy)
        else:
            print("  [WARN] incidenceAngle/azimuthAngle missing in geometryGeo.h5; uvE/uvN/uvU will be NaN.")

        utm_easting = None
        utm_northing = None
        if all(k in attrs for k in ("X_FIRST", "X_STEP", "Y_FIRST", "Y_STEP")):
            x_first = float(attrs["X_FIRST"])
            x_step = float(attrs["X_STEP"])
            y_first = float(attrs["Y_FIRST"])
            y_step = float(attrs["Y_STEP"])
            utm_easting = x_first + np.arange(nx, dtype=np.float64) * x_step
            utm_northing = y_first + np.arange(ny, dtype=np.float64) * y_step
            print(
                f"  [UTM] Easting: [{utm_easting[0]:.1f}, {utm_easting[-1]:.1f}] (step={x_step}), "
                f"Northing: [{utm_northing[0]:.1f}, {utm_northing[-1]:.1f}] (step={y_step})"
            )
        else:
            print("  [WARN] X_FIRST/Y_FIRST/X_STEP/Y_STEP missing; UTM vectors not generated.")

    print(f"  [WRITE] Writing {out_quant_h5_path} ...")
    with h5py.File(out_quant_h5_path, "w") as f_out:
        f_out.create_dataset("wrapPhase_uint8", data=pha_uint8, compression="gzip", compression_opts=4)
        f_out.create_dataset("mask", data=valid_mask.astype(np.uint8), compression="gzip", compression_opts=4)
        f_out.create_dataset("delta_t_days", data=delta_t_days)
        f_out.create_dataset("date", data=dates)
        if height_xy is not None:
            f_out.create_dataset("height", data=height_xy, compression="gzip", compression_opts=4)
        if uv_e_xy is not None:
            f_out.create_dataset("uvE", data=uv_e_xy, compression="gzip", compression_opts=4)
            f_out.create_dataset("uvN", data=uv_n_xy, compression="gzip", compression_opts=4)
            f_out.create_dataset("uvU", data=uv_u_xy, compression="gzip", compression_opts=4)
        if utm_easting is not None:
            f_out.create_dataset("easting", data=utm_easting)
        if utm_northing is not None:
            f_out.create_dataset("northing", data=utm_northing)

        for k, v in attrs.items():
            f_out.attrs[k] = v
        f_out.attrs["AXIS_ORDER"] = "(i_x, i_y, i_t)"
        f_out.attrs["QUANTIZATION_SCALE_RAD"] = 2.0 * np.pi / 256.0

    size_mb = os.path.getsize(out_quant_h5_path) / (1024 ** 2)
    print(f"  [DONE] Step 1 finished in {time.time() - t0:.2f}s | File size: {size_mb:.2f} MB")


# ==============================================================================
# STEP 2: 3-D Octree Decomposition on Unit Circle S^1 with 5-Parameter Model
# ==============================================================================
@dataclass
class OctreeLeaf:
    x_slice: Tuple[int, int]
    y_slice: Tuple[int, int]
    t_slice: Tuple[int, int]
    ix_center: float
    iy_center: float
    xc_m: float
    yc_m: float
    zc_m: float
    dt0_days: float
    phi0: float
    omega_x_rad_m: float
    omega_y_rad_m: float
    omega_z_rad_m: float
    omega_t_rad_day: float
    cmd: float
    valid_count: int


def _estimate_octant_model_5param(
    z_sub: np.ndarray,
    m_sub: np.ndarray,
    x_vec_m: np.ndarray,
    y_vec_m: np.ndarray,
    z_sub_m: Optional[np.ndarray],
    dt_vec_days: np.ndarray,
    xc_m: float,
    yc_m: float,
    zc_m: float,
    dt0_days: float,
    dx_m: float,
    dy_m: float,
    min_relief_std_m: float = 10.0,
) -> Tuple[float, float, float, float, float, float]:
    """
    Fits the 5-parameter circular phase model in right-handed (X, Y, Z, dt) coordinates:
        phi_hat(X, Y, Z, dt) = phi0
                             + omega_x * (X - xc)
                             + omega_y * (Y - yc)
                             + omega_z * (Z - zc)
                             + omega_t * (dt - dt0)
    where (X, Y, Z) = (Easting, Northing, Elevation) in meters, and computes the
    Circular Mean Deviation (CMD) of modeled minus observed residuals in radians.
    """
    # 1. Eastward gradient omega_x (rad/m) via 1-lag complex cross-product along +X
    valid_x = m_sub[:-1, :, :] & m_sub[1:, :, :]
    if np.any(valid_x):
        prod_x = z_sub[1:, :, :][valid_x] * np.conj(z_sub[:-1, :, :][valid_x])
        omega_x = float(np.angle(np.sum(prod_x))) / dx_m
    else:
        omega_x = 0.0

    # 2. Northward gradient omega_y (rad/m) via 1-lag complex cross-product along +Y
    # Note: dy_m = Y[iy+1] - Y[iy] (negative when rows run North-to-South), so dividing
    # by signed dy_m yields the true right-handed northward (+Y) gradient.
    valid_y = m_sub[:, :-1, :] & m_sub[:, 1:, :]
    if np.any(valid_y):
        prod_y = z_sub[:, 1:, :][valid_y] * np.conj(z_sub[:, :-1, :][valid_y])
        omega_y = float(np.angle(np.sum(prod_y))) / dy_m
    else:
        omega_y = 0.0

    dx = (x_vec_m - xc_m)[:, np.newaxis, np.newaxis]
    dy = (y_vec_m - yc_m)[np.newaxis, :, np.newaxis]
    horiz_ramp = np.exp(-1j * (omega_x * dx + omega_y * dy))

    # 3. Temporal rate omega_t (rad/day) via sparse 1-D FFT on horizontally deramped stack
    z_deramped_xy = np.where(m_sub, z_sub * horiz_ramp, 0.0 + 0.0j)
    Z_t = np.sum(z_deramped_xy, axis=(0, 1))
    layer_valid = np.abs(Z_t) > 0

    n_cycles = np.round(dt_vec_days / 12.0).astype(np.int32)
    if np.sum(layer_valid) < 2:
        omega_t = 0.0
    else:
        dn = np.diff(n_cycles)
        if np.all(dn == 1) and np.all(layer_valid):
            prod_t = Z_t[1:] * np.conj(Z_t[:-1])
            omega_t = float(np.angle(np.sum(prod_t))) / 12.0
        else:
            n_min = int(np.min(n_cycles[layer_valid]))
            n_shifted = n_cycles[layer_valid] - n_min
            n_span = int(np.max(n_shifted)) + 1
            n_fft = max(64, 1 << (n_span * 4 - 1).bit_length())
            sparse_seq = np.zeros(n_fft, dtype=np.complex128)
            np.add.at(sparse_seq, n_shifted, Z_t[layer_valid])

            spec = np.fft.fft(sparse_seq)
            peak_bin = int(np.argmax(np.abs(spec)))
            psi_hat = 2.0 * np.pi * peak_bin / n_fft
            if psi_hat > np.pi:
                psi_hat -= 2.0 * np.pi
            omega_t = float(psi_hat) / 12.0

    ddt = (dt_vec_days - dt0_days)[np.newaxis, np.newaxis, :]
    xyt_ramp = horiz_ramp * np.exp(-1j * omega_t * ddt)

    # 4. Upward elevation gradient omega_z (rad/m) over non-planar relief (Z - zc)
    omega_z = 0.0
    if z_sub_m is not None and np.isfinite(zc_m):
        dz_2d = z_sub_m - zc_m
        dz_3d = np.broadcast_to(dz_2d[:, :, np.newaxis], z_sub.shape)
        valid_z = m_sub & np.isfinite(dz_3d)
        if np.sum(valid_z) >= 8:
            dz_vals = dz_3d[valid_z]
            z_std = float(np.std(dz_vals))
            if z_std >= min_relief_std_m:
                z_deramped_xyt = z_sub[valid_z] * xyt_ramp[valid_z]
                wz_max = min(0.05, np.pi / max(z_std, 1.0))
                wz_grid = np.linspace(-wz_max, wz_max, 81)
                coh_scores = np.abs(
                    np.sum(
                        z_deramped_xyt[:, np.newaxis]
                        * np.exp(-1j * dz_vals[:, np.newaxis] * wz_grid[np.newaxis, :]),
                        axis=0,
                    )
                )
                best_idx = int(np.argmax(coh_scores))
                omega_z = float(wz_grid[best_idx])

                step_coarse = float(wz_grid[1] - wz_grid[0])
                wz_fine = np.linspace(omega_z - step_coarse, omega_z + step_coarse, 41)
                coh_fine = np.abs(
                    np.sum(
                        z_deramped_xyt[:, np.newaxis]
                        * np.exp(-1j * dz_vals[:, np.newaxis] * wz_fine[np.newaxis, :]),
                        axis=0,
                    )
                )
                omega_z = float(wz_fine[int(np.argmax(coh_fine))])

    if omega_z != 0.0 and z_sub_m is not None and np.isfinite(zc_m):
        dz_2d = np.nan_to_num(z_sub_m - zc_m, nan=0.0)
        full_ramp = xyt_ramp * np.exp(-1j * omega_z * dz_2d[:, :, np.newaxis])
    else:
        full_ramp = xyt_ramp

    # 5. Wrapped phase intercept phi0 at leaf center (xc, yc, zc, dt0) & CMD misfit
    z_res = z_sub[m_sub] * full_ramp[m_sub]
    phi0 = float(np.angle(np.sum(z_res)))

    # Modeled minus observed angular residual in [-pi, pi)
    ang_res = np.angle(np.exp(1j * phi0) * np.conj(z_res))
    cmd = float(np.mean(np.abs(ang_res)))

    return phi0, omega_x, omega_y, omega_z, omega_t, cmd


def step2_octree_decompose(
    quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    cmd_thresh: float = 0.35,
    max_block_size: Tuple[int, int, int] = (32, 32, 16),
    min_block_size: Tuple[int, int, int] = (2, 2, 2),
) -> List[OctreeLeaf]:
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 2: 3-D Unit-Circle Octree Decomposition (5-Param Model & CMD)")
    print("=" * 72)
    print(f"  Input 8-bit H5    : {os.path.abspath(quant_h5_path)}")
    print(f"  CMD threshold     : {cmd_thresh:.4f} rad ({np.degrees(cmd_thresh):.2f} deg)")
    print(f"  Max root block    : {max_block_size} (i_x, i_y, i_t)")
    print(f"  Min leaf block    : {min_block_size} (i_x, i_y, i_t)")

    with h5py.File(quant_h5_path, "r") as f:
        pha_uint8 = f["wrapPhase_uint8"][:]
        mask = f["mask"][:].astype(bool)
        delta_t_days = f["delta_t_days"][:].astype(np.float64)
        height_xy = f["height"][:].astype(np.float64) if "height" in f else None
        attrs = dict(f.attrs)
        easting = f["easting"][:].astype(np.float64) if "easting" in f else None
        northing = f["northing"][:].astype(np.float64) if "northing" in f else None

    nx, ny, nt = pha_uint8.shape
    dx_m = float(attrs.get("X_STEP", float(easting[1] - easting[0]) if easting is not None and len(easting) > 1 else 1.0))
    dy_m = float(attrs.get("Y_STEP", float(northing[1] - northing[0]) if northing is not None and len(northing) > 1 else -1.0))
    if easting is None:
        easting = float(attrs.get("X_FIRST", 0.0)) + np.arange(nx, dtype=np.float64) * dx_m
    if northing is None:
        northing = float(attrs.get("Y_FIRST", 0.0)) + np.arange(ny, dtype=np.float64) * dy_m

    print(f"  Loaded stack      : ({nx}, {ny}, {nt}) | Valid voxels: {mask.sum():,} / {mask.size:,}")
    print(f"  Grid step (Dx, Dy): ({dx_m:.4f} m, {dy_m:.4f} m) | DEM available: {height_xy is not None}")

    lut = np.exp(1j * (2.0 * np.pi / 256.0) * np.arange(256, dtype=np.float64))
    z_stack = lut[pha_uint8]

    leaves: List[OctreeLeaf] = []
    stats = {"empty_blocks": 0, "splits": 0, "nonzero_gradz_leaves": 0}

    def _recurse(x0_idx: int, x1_idx: int, y0_idx: int, y1_idx: int, t0_idx: int, t1_idx: int) -> None:
        m_sub = mask[x0_idx:x1_idx, y0_idx:y1_idx, t0_idx:t1_idx]
        valid_count = int(np.sum(m_sub))
        if valid_count == 0:
            stats["empty_blocks"] += 1
            return

        z_sub = z_stack[x0_idx:x1_idx, y0_idx:y1_idx, t0_idx:t1_idx]
        x_vec_m = easting[x0_idx:x1_idx]
        y_vec_m = northing[y0_idx:y1_idx]
        dt_vec = delta_t_days[t0_idx:t1_idx]

        ix_c = 0.5 * (x0_idx + x1_idx - 1)
        iy_c = 0.5 * (y0_idx + y1_idx - 1)
        xc_m = float(np.mean(x_vec_m))
        yc_m = float(np.mean(y_vec_m))
        dtc = float(np.mean(dt_vec))

        if height_xy is not None:
            z_sub_m = height_xy[x0_idx:x1_idx, y0_idx:y1_idx]
            spatial_valid = np.any(m_sub, axis=2) & np.isfinite(z_sub_m)
            zc_m = float(np.mean(z_sub_m[spatial_valid])) if np.any(spatial_valid) else np.nan
        else:
            z_sub_m = None
            zc_m = np.nan

        phi0, wx, wy, wz, wt, cmd = _estimate_octant_model_5param(
            z_sub=z_sub,
            m_sub=m_sub,
            x_vec_m=x_vec_m,
            y_vec_m=y_vec_m,
            z_sub_m=z_sub_m,
            dt_vec_days=dt_vec,
            xc_m=xc_m,
            yc_m=yc_m,
            zc_m=zc_m,
            dt0_days=dtc,
            dx_m=dx_m,
            dy_m=dy_m,
        )

        len_x = x1_idx - x0_idx
        len_y = y1_idx - y0_idx
        len_t = t1_idx - t0_idx

        can_split_x = len_x >= 2 * min_block_size[0]
        can_split_y = len_y >= 2 * min_block_size[1]
        can_split_t = len_t >= 2 * min_block_size[2]

        if cmd <= cmd_thresh or not (can_split_x or can_split_y or can_split_t):
            if wz != 0.0:
                stats["nonzero_gradz_leaves"] += 1
            leaves.append(
                OctreeLeaf(
                    x_slice=(x0_idx, x1_idx),
                    y_slice=(y0_idx, y1_idx),
                    t_slice=(t0_idx, t1_idx),
                    ix_center=ix_c,
                    iy_center=iy_c,
                    xc_m=xc_m,
                    yc_m=yc_m,
                    zc_m=zc_m,
                    dt0_days=dtc,
                    phi0=phi0,
                    omega_x_rad_m=wx,
                    omega_y_rad_m=wy,
                    omega_z_rad_m=wz,
                    omega_t_rad_day=wt,
                    cmd=cmd,
                    valid_count=valid_count,
                )
            )
            return

        stats["splits"] += 1
        x_splits = [(x0_idx, (x0_idx + x1_idx) // 2), ((x0_idx + x1_idx) // 2, x1_idx)] if can_split_x else [(x0_idx, x1_idx)]
        y_splits = [(y0_idx, (y0_idx + y1_idx) // 2), ((y0_idx + y1_idx) // 2, y1_idx)] if can_split_y else [(y0_idx, y1_idx)]
        t_splits = [(t0_idx, (t0_idx + t1_idx) // 2), ((t0_idx + t1_idx) // 2, t1_idx)] if can_split_t else [(t0_idx, t1_idx)]

        for xs in x_splits:
            for ys in y_splits:
                for ts in t_splits:
                    _recurse(xs[0], xs[1], ys[0], ys[1], ts[0], ts[1])

    bx, by, bt = max_block_size
    n_roots_x = (nx + bx - 1) // bx
    n_roots_y = (ny + by - 1) // by
    n_roots_t = (nt + bt - 1) // bt
    total_roots = n_roots_x * n_roots_y * n_roots_t
    print(f"  Traversing {total_roots:,} root blocks ({n_roots_x} x {n_roots_y} x {n_roots_t})...")

    root_counter = 0
    log_interval = max(1, total_roots // 10)
    for ix0 in range(0, nx, bx):
        for iy0 in range(0, ny, by):
            for it0 in range(0, nt, bt):
                _recurse(
                    ix0, min(ix0 + bx, nx),
                    iy0, min(iy0 + by, ny),
                    it0, min(it0 + bt, nt),
                )
                root_counter += 1
                if root_counter % log_interval == 0 or root_counter == total_roots:
                    pct = 100.0 * root_counter / total_roots
                    print(
                        f"    Progress: {root_counter:,}/{total_roots:,} roots ({pct:5.1f}%) | "
                        f"Leaves so far: {len(leaves):,} | Splits: {stats['splits']:,}"
                    )

    if len(leaves) == 0:
        raise RuntimeError("Octree decomposition produced 0 leaves!")

    cmds = np.array([lf.cmd for lf in leaves], dtype=np.float64)
    compression_ratio = mask.sum() / len(leaves)
    print(f"  [SUMMARY] Leaves generated      : {len(leaves):,} (Compression ratio: {compression_ratio:.2f} valid voxels/leaf)")
    print(f"  [SUMMARY] Empty octants         : {stats['empty_blocks']:,} | Total splits: {stats['splits']:,}")
    print(f"  [SUMMARY] Leaves w/ gradz != 0  : {stats['nonzero_gradz_leaves']:,} ({100.0 * stats['nonzero_gradz_leaves'] / len(leaves):.1f}%)")
    print(
        f"  [SUMMARY] Leaf CMD (rad)        : min={cmds.min():.4f}, median={np.median(cmds):.4f}, "
        f"mean={cmds.mean():.4f}, max={cmds.max():.4f}"
    )
    print(f"  [DONE] Step 2 finished in {time.time() - t0:.2f}s")
    return leaves


# ==============================================================================
# STEP 3: Export Requested (Nleaves, 1) Datasets & Metadata Attributes to HDF5
# ==============================================================================
def step3_export_octree_leaves_h5(
    leaves: List[OctreeLeaf],
    quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    out_resampled_h5_path: str = "outputs/octree_resampled.h5",
) -> None:
    """
    Writes the requested (Nleaves, 1) gzip-compressed datasets and all grid/extent
    metadata attributes to the output HDF5 file.
    """
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 3: Exporting (Nleaves, 1) octree leaf datasets & attributes to HDF5")
    print("=" * 72)
    print(f"  Input 8-bit H5    : {os.path.abspath(quant_h5_path)}")
    print(f"  Output HDF5 file  : {os.path.abspath(out_resampled_h5_path)}")

    with h5py.File(quant_h5_path, "r") as f_in:
        nx, ny, nt = f_in["wrapPhase_uint8"].shape
        mask = f_in["mask"][:].astype(bool)
        dates = f_in["date"][:]
        attrs = dict(f_in.attrs)
        uv_e_xy = f_in["uvE"][:] if "uvE" in f_in else None
        uv_n_xy = f_in["uvN"][:] if "uvN" in f_in else None
        uv_u_xy = f_in["uvU"][:] if "uvU" in f_in else None
        easting = f_in["easting"][:] if "easting" in f_in else None
        northing = f_in["northing"][:] if "northing" in f_in else None

    # Dimension summary counts
    n_pairs = int(nt)
    unique_epochs = set()
    date1_float = np.zeros(n_pairs, dtype=np.float64)
    date2_float = np.zeros(n_pairs, dtype=np.float64)
    for idx, (d1, d2) in enumerate(dates):
        s1 = d1.decode("utf-8") if isinstance(d1, bytes) else str(d1)
        s2 = d2.decode("utf-8") if isinstance(d2, bytes) else str(d2)
        unique_epochs.add(s1)
        unique_epochs.add(s2)
        date1_float[idx] = float(s1)
        date2_float[idx] = float(s2)

    n_epochs = len(unique_epochs)
    n_pixels = int(np.any(mask, axis=2).sum())
    n_leaves = len(leaves)

    # Radar wavelength (m) for converting radians -> LOS meters (default Sentinel-1 C-band)
    wavelength_m = float(attrs.get("WAVELENGTH", 0.05546576))
    rad_to_m = wavelength_m / (4.0 * np.pi)

    # Spatial coordinates & step sizes in meters
    if "X_STEP" in attrs:
        dx_m = float(attrs["X_STEP"])
    elif easting is not None and len(easting) > 1:
        dx_m = float(easting[1] - easting[0])
    else:
        dx_m = 1.0

    if "Y_STEP" in attrs:
        dy_m = float(attrs["Y_STEP"])  # Negative in MintPy (North-to-South)
    elif northing is not None and len(northing) > 1:
        dy_m = float(northing[1] - northing[0])
    else:
        dy_m = -1.0

    x_first_m = float(attrs["X_FIRST"]) if "X_FIRST" in attrs else (float(easting[0]) if easting is not None else 0.0)
    y_first_m = float(attrs["Y_FIRST"]) if "Y_FIRST" in attrs else (float(northing[0]) if northing is not None else 0.0)

    if easting is None:
        easting = x_first_m + np.arange(nx, dtype=np.float64) * dx_m
    if northing is None:
        northing = y_first_m + np.arange(ny, dtype=np.float64) * dy_m

    x_min = float(np.min(easting))
    x_max = float(np.max(easting))
    y_min = float(np.min(northing))
    y_max = float(np.max(northing))

    ext_w = x_min - abs(dx_m) / 2.0
    ext_e = x_max + abs(dx_m) / 2.0
    ext_s = y_min - abs(dy_m) / 2.0
    ext_n = y_max + abs(dy_m) / 2.0

    print("\n  [METADATA ATTRIBUTES]")
    print(f"    Npairs     = {n_pairs}")
    print(f"    Nepochs    = {n_epochs}")
    print(f"    Npixels    = {n_pixels:,}")
    print(f"    Nleaves    = {n_leaves:,}")
    print(f"    Nx, Ny     = {nx}, {ny}")
    print(f"    Dx, Dy     = {dx_m:.4f} m, {dy_m:.4f} m")
    print(f"    Xmin, Xmax = {x_min:.2f} m, {x_max:.2f} m")
    print(f"    Ymin, Ymax = {y_min:.2f} m, {y_max:.2f} m")
    print(f"    ExtW, ExtE = {ext_w:.2f} m, {ext_e:.2f} m")
    print(f"    ExtS, ExtN = {ext_s:.2f} m, {ext_n:.2f} m")

    # Allocate 1-D buffers for all requested (Nleaves, 1) variables
    leaf_id = np.arange(n_leaves, dtype=np.float64)
    ix0 = np.empty(n_leaves, dtype=np.int32)
    ix1 = np.empty(n_leaves, dtype=np.int32)
    iy0 = np.empty(n_leaves, dtype=np.int32)
    iy1 = np.empty(n_leaves, dtype=np.int32)
    it0 = np.empty(n_leaves, dtype=np.int32)
    it1 = np.empty(n_leaves, dtype=np.int32)

    xc = np.empty(n_leaves, dtype=np.float64)
    yc = np.empty(n_leaves, dtype=np.float64)
    zc = np.empty(n_leaves, dtype=np.float64)
    tc1 = np.empty(n_leaves, dtype=np.float64)
    tc2 = np.empty(n_leaves, dtype=np.float64)
    dts = np.empty(n_leaves, dtype=np.float64)
    los0c = np.empty(n_leaves, dtype=np.float64)
    gradx = np.empty(n_leaves, dtype=np.float64)
    grady = np.empty(n_leaves, dtype=np.float64)
    gradz = np.empty(n_leaves, dtype=np.float64)
    trate = np.empty(n_leaves, dtype=np.float64)
    uvE = np.empty(n_leaves, dtype=np.float64)
    uvN = np.empty(n_leaves, dtype=np.float64)
    uvU = np.empty(n_leaves, dtype=np.float64)
    cmd = np.empty(n_leaves, dtype=np.float64)

    print(f"\n  [COMPUTE] Converting {n_leaves:,} leaves to physical coordinates & LOS parameters...")
    log_step = max(1, n_leaves // 5)
    for idx, lf in enumerate(leaves):
        x_start, x_end = lf.x_slice
        y_start, y_end = lf.y_slice
        t_start, t_end = lf.t_slice

        ix0[idx] = x_start
        ix1[idx] = x_end
        iy0[idx] = y_start
        iy1[idx] = y_end
        it0[idx] = t_start
        it1[idx] = t_end

        # Center right-handed coordinates (X=Easting, Y=Northing, Z=Elevation) in meters
        xc[idx] = lf.xc_m
        yc[idx] = lf.yc_m
        zc[idx] = lf.zc_m

        # Center acquisition dates tc1, tc2 (YYYYMMDD as float) and mean time span dts (s)
        t_mid = (t_start + t_end - 1) // 2
        tc1[idx] = date1_float[t_mid]
        tc2[idx] = date2_float[t_mid]
        dts[idx] = lf.dt0_days * 86400.0

        # Five physical LOS model parameters (positive upward / toward satellite)
        los0c[idx] = lf.phi0 * rad_to_m
        gradx[idx] = lf.omega_x_rad_m * rad_to_m
        grady[idx] = lf.omega_y_rad_m * rad_to_m
        gradz[idx] = lf.omega_z_rad_m * rad_to_m
        trate[idx] = (lf.omega_t_rad_day * rad_to_m) / 86400.0

        # Mean LOS pointing unit vector (E, N, U) over valid spatial pixels in leaf
        if uv_e_xy is not None and uv_n_xy is not None and uv_u_xy is not None:
            spatial_valid = np.any(mask[x_start:x_end, y_start:y_end, t_start:t_end], axis=2)
            ve = uv_e_xy[x_start:x_end, y_start:y_end][spatial_valid]
            vn = uv_n_xy[x_start:x_end, y_start:y_end][spatial_valid]
            vu = uv_u_xy[x_start:x_end, y_start:y_end][spatial_valid]
            finite_uv = np.isfinite(ve) & np.isfinite(vn) & np.isfinite(vu)
            if np.any(finite_uv):
                mean_vec = np.array([np.mean(ve[finite_uv]), np.mean(vn[finite_uv]), np.mean(vu[finite_uv])])
                norm = float(np.linalg.norm(mean_vec))
                if norm > 0:
                    mean_vec /= norm
                uvE[idx], uvN[idx], uvU[idx] = mean_vec
            else:
                uvE[idx], uvN[idx], uvU[idx] = np.nan, np.nan, np.nan
        else:
            uvE[idx], uvN[idx], uvU[idx] = np.nan, np.nan, np.nan

        cmd[idx] = lf.cmd

        if (idx + 1) % log_step == 0 or (idx + 1) == n_leaves:
            print(f"    Processed leaves: {idx + 1:,} / {n_leaves:,} ({100.0 * (idx + 1) / n_leaves:5.1f}%)")

    print(f"\n  [WRITE] Writing HDF5 datasets to {os.path.abspath(out_resampled_h5_path)} ...")
    with h5py.File(out_resampled_h5_path, "w") as f_out:
        # Store required metadata attributes on root group
        f_out.attrs["Npairs"] = np.int32(n_pairs)
        f_out.attrs["Nepochs"] = np.int32(n_epochs)
        f_out.attrs["Npixels"] = np.int32(n_pixels)
        f_out.attrs["Nleaves"] = np.int32(n_leaves)
        f_out.attrs["Nx"] = np.int32(nx)
        f_out.attrs["Ny"] = np.int32(ny)
        f_out.attrs["Dx"] = np.float64(dx_m)
        f_out.attrs["Dy"] = np.float64(dy_m)
        f_out.attrs["Xmin"] = np.float64(x_min)
        f_out.attrs["Xmax"] = np.float64(x_max)
        f_out.attrs["Ymin"] = np.float64(y_min)
        f_out.attrs["Ymax"] = np.float64(y_max)
        f_out.attrs["ExtW"] = np.float64(ext_w)
        f_out.attrs["ExtE"] = np.float64(ext_e)
        f_out.attrs["ExtS"] = np.float64(ext_s)
        f_out.attrs["ExtN"] = np.float64(ext_n)
        f_out.attrs["WAVELENGTH"] = np.float64(wavelength_m)

        # Write all (Nleaves, 1) gzip-compressed datasets
        _write_leaf_dataset(f_out, "leaf_id", leaf_id, desc="ID number of leaf", units="1")
        _write_leaf_dataset(f_out, "ix0", ix0, desc="starting index along X-axis", units="1")
        _write_leaf_dataset(f_out, "ix1", ix1, desc="ending   index along X-axis", units="1")
        _write_leaf_dataset(f_out, "iy0", iy0, desc="starting index along Y-axis", units="1")
        _write_leaf_dataset(f_out, "iy1", iy1, desc="ending   index along Y-axis", units="1")
        _write_leaf_dataset(f_out, "it0", it0, desc="starting index along t-axis", units="1")
        _write_leaf_dataset(f_out, "it1", it1, desc="ending   index along t-axis", units="1")
        _write_leaf_dataset(f_out, "xc", xc, desc="x-coordinate of center of leaf", units="m")
        _write_leaf_dataset(f_out, "yc", yc, desc="y-coordinate of center of leaf", units="m")
        _write_leaf_dataset(f_out, "zc", zc, desc="z-coordinate of center of leaf", units="m")
        _write_leaf_dataset(f_out, "tc1", tc1, desc="date1 of center of leaf. YYYYMMDD", units="UTC")
        _write_leaf_dataset(f_out, "tc2", tc2, desc="date2 of center of leaf. YYYYMMDD", units="UTC")
        _write_leaf_dataset(f_out, "dts", dts, desc="time span of leaf", units="s")
        _write_leaf_dataset(f_out, "los0c", los0c, desc="arbitrary additive LOS displacement at center of leaf", units="m")
        _write_leaf_dataset(f_out, "gradx", gradx, desc="eastward gradient", units="m/m")
        _write_leaf_dataset(f_out, "grady", grady, desc="northward gradient", units="m/m")
        _write_leaf_dataset(f_out, "gradz", gradz, desc="upward gradient", units="m/m")
        _write_leaf_dataset(f_out, "trate", trate, desc="time-derivative of LOS displacement", units="m/s")
        _write_leaf_dataset(f_out, "uvE", uvE, desc="Eastward  component of unit vector pointing from pixel center toward satellite at reference epoch", units="1")
        _write_leaf_dataset(f_out, "uvN", uvN, desc="Northward component of unit vector pointing from pixel center toward satellite at reference epoch", units="1")
        _write_leaf_dataset(f_out, "uvU", uvU, desc="Upward    component of unit vector pointing from pixel center toward satellite at reference epoch", units="1")
        _write_leaf_dataset(f_out, "cmd", cmd, desc="circular mean deviation", units="radian")

    size_mb = os.path.getsize(out_resampled_h5_path) / (1024 ** 2)
    print(f"  [DONE] Step 3 finished in {time.time() - t0:.2f}s | File size: {size_mb:.2f} MB")


# ==============================================================================
# Entry Point
# ==============================================================================
if __name__ == "__main__":
    os.makedirs("outputs", exist_ok=True)
    print(f"Created/verified outputs directory at: {os.path.abspath('outputs')}")

    # Step 0: Create wrapPhase dataset in inputs/ifgramStack.h5 from unwrapPhase
    step0_create_wrap_phase(
        ifgram_h5_path="inputs/ifgramStack.h5",
        overwrite=False,
    )

    # Step 1: Quantize wrapPhase to 8-bit integers + separate mask
    step1_quantize_mintpy_stack(
        ifgram_h5_path="inputs/ifgramStack.h5",
        geom_h5_path="inputs/geometryGeo.h5",
        out_quant_h5_path="outputs/wrapPhase_8bit.h5",
        coh_thresh=0.25,
    )

    # Step 2: Run 3-D unit-circle octree decomposition with 5-parameter model & CMD threshold
    leaves = step2_octree_decompose(
        quant_h5_path="outputs/wrapPhase_8bit.h5",
        cmd_thresh=0.35,
        max_block_size=(32, 32, 16),
        min_block_size=(2, 2, 2),
    )

    # Step 3: Export requested (Nleaves, 1) datasets and metadata attributes
    step3_export_octree_leaves_h5(
        leaves=leaves,
        quant_h5_path="outputs/wrapPhase_8bit.h5",
        out_resampled_h5_path="outputs/octree_resampled.h5",
    )
    print("\nAll steps (0–3) completed successfully.")