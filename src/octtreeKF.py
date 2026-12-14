import datetime as dt
import os
import time
from dataclasses import dataclass
from typing import List, Tuple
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
            f"Zero={n_zero:,} | min={vmin:.4f}, max={vmax:.4f}"
        )
    else:
        n_zero = int((arr == 0).sum())
        n_nonzero = total - n_zero
        print(
            f"  [STATS] {name}: shape={arr.shape}, dtype={arr.dtype} | "
            f"NonZero={n_nonzero:,} ({100.0 * n_nonzero / total:.2f}%), "
            f"Zero={n_zero:,} | min={int(np.min(arr))}, max={int(np.max(arr))}"
        )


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
    uint8 [0, 255], and saves a clean mask dataset and UTM coordinate vectors.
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
# STEP 2: 3-D Octree Decomposition on Unit Circle S^1 with CMD Splitting
# ==============================================================================
@dataclass
class OctreeLeaf:
    x_slice: Tuple[int, int]
    y_slice: Tuple[int, int]
    t_slice: Tuple[int, int]
    x0: float
    y0: float
    dt0: float
    phi0: float
    omega_x: float
    omega_y: float
    omega_t: float
    cmd: float
    valid_count: int


def _estimate_octant_model(
    z_sub: np.ndarray,
    m_sub: np.ndarray,
    ix_grid: np.ndarray,
    iy_grid: np.ndarray,
    dt_vec: np.ndarray,
    x0: float,
    y0: float,
    dt0: float,
) -> Tuple[float, float, float, float, float]:
    """
    Fits (phi0, omega_x, omega_y, omega_t) on unit-circle phasors z_sub
    and computes Circular Mean Deviation (CMD) over valid masked voxels.
    """
    valid_x = m_sub[:-1, :, :] & m_sub[1:, :, :]
    if np.any(valid_x):
        prod_x = z_sub[1:, :, :][valid_x] * np.conj(z_sub[:-1, :, :][valid_x])
        omega_x = float(np.angle(np.sum(prod_x)))
    else:
        omega_x = 0.0

    valid_y = m_sub[:, :-1, :] & m_sub[:, 1:, :]
    if np.any(valid_y):
        prod_y = z_sub[:, 1:, :][valid_y] * np.conj(z_sub[:, :-1, :][valid_y])
        omega_y = float(np.angle(np.sum(prod_y)))
    else:
        omega_y = 0.0

    dx = ix_grid[:, np.newaxis, np.newaxis] - x0
    dy = iy_grid[np.newaxis, :, np.newaxis] - y0
    spatial_ramp = np.exp(-1j * (omega_x * dx + omega_y * dy))
    z_deramped_xy = np.where(m_sub, z_sub * spatial_ramp, 0.0 + 0.0j)
    Z_t = np.sum(z_deramped_xy, axis=(0, 1))
    layer_valid = np.abs(Z_t) > 0

    n_cycles = np.round(dt_vec / 12.0).astype(np.int32)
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

    ddt = (dt_vec - dt0)[np.newaxis, np.newaxis, :]
    full_ramp = spatial_ramp * np.exp(-1j * omega_t * ddt)
    z_res = z_sub[m_sub] * full_ramp[m_sub]
    phi0 = float(np.angle(np.sum(z_res)))

    ang_res = np.angle(z_res * np.exp(-1j * phi0))
    cmd = float(np.mean(np.abs(ang_res)))

    return phi0, omega_x, omega_y, omega_t, cmd


def step2_octree_decompose(
    quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    cmd_thresh: float = 0.35,
    max_block_size: Tuple[int, int, int] = (32, 32, 16),
    min_block_size: Tuple[int, int, int] = (2, 2, 2),
) -> List[OctreeLeaf]:
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 2: 3-D Unit-Circle Octree Decomposition (CMD Splitting)")
    print("=" * 72)
    print(f"  CMD threshold     : {cmd_thresh:.4f} rad ({np.degrees(cmd_thresh):.2f} deg)")
    print(f"  Max root block    : {max_block_size} (i_x, i_y, i_t)")
    print(f"  Min leaf block    : {min_block_size} (i_x, i_y, i_t)")

    with h5py.File(quant_h5_path, "r") as f:
        pha_uint8 = f["wrapPhase_uint8"][:]
        mask = f["mask"][:].astype(bool)
        delta_t_days = f["delta_t_days"][:].astype(np.float64)

    nx, ny, nt = pha_uint8.shape
    print(f"  Loaded stack      : ({nx}, {ny}, {nt}) | Valid voxels: {mask.sum():,} / {mask.size:,}")

    lut = np.exp(1j * (2.0 * np.pi / 256.0) * np.arange(256, dtype=np.float64))
    z_stack = lut[pha_uint8]

    leaves: List[OctreeLeaf] = []
    stats = {"empty_blocks": 0, "splits": 0}

    def _recurse(x0_idx: int, x1_idx: int, y0_idx: int, y1_idx: int, t0_idx: int, t1_idx: int) -> None:
        m_sub = mask[x0_idx:x1_idx, y0_idx:y1_idx, t0_idx:t1_idx]
        valid_count = int(np.sum(m_sub))
        if valid_count == 0:
            stats["empty_blocks"] += 1
            return

        z_sub = z_stack[x0_idx:x1_idx, y0_idx:y1_idx, t0_idx:t1_idx]
        ix_grid = np.arange(x0_idx, x1_idx, dtype=np.float64)
        iy_grid = np.arange(y0_idx, y1_idx, dtype=np.float64)
        dt_vec = delta_t_days[t0_idx:t1_idx]

        xc = 0.5 * (x0_idx + x1_idx - 1)
        yc = 0.5 * (y0_idx + y1_idx - 1)
        dtc = float(np.mean(dt_vec))

        phi0, wx, wy, wt, cmd = _estimate_octant_model(
            z_sub, m_sub, ix_grid, iy_grid, dt_vec, xc, yc, dtc
        )

        len_x = x1_idx - x0_idx
        len_y = y1_idx - y0_idx
        len_t = t1_idx - t0_idx

        can_split_x = len_x >= 2 * min_block_size[0]
        can_split_y = len_y >= 2 * min_block_size[1]
        can_split_t = len_t >= 2 * min_block_size[2]

        if cmd <= cmd_thresh or not (can_split_x or can_split_y or can_split_t):
            leaves.append(
                OctreeLeaf(
                    x_slice=(x0_idx, x1_idx),
                    y_slice=(y0_idx, y1_idx),
                    t_slice=(t0_idx, t1_idx),
                    x0=xc,
                    y0=yc,
                    dt0=dtc,
                    phi0=phi0,
                    omega_x=wx,
                    omega_y=wy,
                    omega_t=wt,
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
    print(f"  [SUMMARY] Leaves generated : {len(leaves):,} (Compression ratio: {compression_ratio:.2f} valid voxels/leaf)")
    print(f"  [SUMMARY] Empty octants    : {stats['empty_blocks']:,} | Total splits: {stats['splits']:,}")
    print(
        f"  [SUMMARY] Leaf CMD (rad)   : min={cmds.min():.4f}, median={np.median(cmds):.4f}, "
        f"mean={cmds.mean():.4f}, max={cmds.max():.4f}"
    )
    print(f"  [DONE] Step 2 finished in {time.time() - t0:.2f}s")
    return leaves


# ==============================================================================
# STEP 3: Reconstruct Resampled Phase & 3 Gradients into Final HDF5
# ==============================================================================
def step3_export_resampled_h5(
    leaves: List[OctreeLeaf],
    quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    out_resampled_h5_path: str = "outputs/octree_resampled.h5",
) -> None:
    t0 = time.time()
    print("\n" + "=" * 72)
    print("STEP 3: Reconstructing resampled phase & 3 gradients to HDF5")
    print("=" * 72)
    print(f"  Output resampled H5: {os.path.abspath(out_resampled_h5_path)}")

    with h5py.File(quant_h5_path, "r") as f_in:
        nx, ny, nt = f_in["wrapPhase_uint8"].shape
        mask = f_in["mask"][:].astype(bool)
        delta_t_days = f_in["delta_t_days"][:].astype(np.float64)
        dates = f_in["date"][:]
        attrs = dict(f_in.attrs)
        easting = f_in["easting"][:] if "easting" in f_in else None
        northing = f_in["northing"][:] if "northing" in f_in else None

    pha_resampled = np.full((nx, ny, nt), np.nan, dtype=np.float32)
    omega_x_field = np.full((nx, ny, nt), np.nan, dtype=np.float32)
    omega_y_field = np.full((nx, ny, nt), np.nan, dtype=np.float32)
    omega_t_field = np.full((nx, ny, nt), np.nan, dtype=np.float32)
    cmd_field = np.full((nx, ny, nt), np.nan, dtype=np.float32)
    leaf_id_field = np.full((nx, ny, nt), -1, dtype=np.int32)

    print(f"  Populating 3-D volume ({nx}, {ny}, {nt}) from {len(leaves):,} leaves...")
    for leaf_idx, leaf in enumerate(leaves):
        x0_i, x1_i = leaf.x_slice
        y0_i, y1_i = leaf.y_slice
        t0_i, t1_i = leaf.t_slice

        ix = np.arange(x0_i, x1_i, dtype=np.float64)[:, np.newaxis, np.newaxis]
        iy = np.arange(y0_i, y1_i, dtype=np.float64)[np.newaxis, :, np.newaxis]
        dt_sub = delta_t_days[t0_i:t1_i][np.newaxis, np.newaxis, :]

        phi_hat = (
            leaf.phi0
            + leaf.omega_x * (ix - leaf.x0)
            + leaf.omega_y * (iy - leaf.y0)
            + leaf.omega_t * (dt_sub - leaf.dt0)
        )
        phi_wrapped = (phi_hat + np.pi) % (2.0 * np.pi) - np.pi

        pha_resampled[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = phi_wrapped.astype(np.float32)
        omega_x_field[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = leaf.omega_x
        omega_y_field[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = leaf.omega_y
        omega_t_field[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = leaf.omega_t
        cmd_field[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = leaf.cmd
        leaf_id_field[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = leaf_idx

    uncovered_valid = int(np.sum(mask & np.isnan(pha_resampled)))
    if uncovered_valid > 0:
        print(f"  [WARN] {uncovered_valid:,} valid voxels were not covered by any octree leaf!")

    # Re-apply mask so invalid voxels are NaN
    pha_resampled[~mask] = np.nan
    omega_x_field[~mask] = np.nan
    omega_y_field[~mask] = np.nan
    omega_t_field[~mask] = np.nan
    cmd_field[~mask] = np.nan

    _print_array_stats("wrapPhase_resampled", pha_resampled)
    _print_array_stats("omega_x (rad/pixel)", omega_x_field)
    _print_array_stats("omega_y (rad/pixel)", omega_y_field)
    _print_array_stats("omega_t (rad/day)", omega_t_field)
    _print_array_stats("cmd (rad)", cmd_field)

    leaf_table = np.array(
        [
            [
                lf.x_slice[0], lf.x_slice[1],
                lf.y_slice[0], lf.y_slice[1],
                lf.t_slice[0], lf.t_slice[1],
                lf.phi0, lf.omega_x, lf.omega_y, lf.omega_t, lf.cmd
            ]
            for lf in leaves
        ],
        dtype=np.float64,
    )

    print(f"  [WRITE] Writing {out_resampled_h5_path} ...")
    with h5py.File(out_resampled_h5_path, "w") as f_out:
        f_out.create_dataset("wrapPhase_resampled", data=pha_resampled, compression="gzip", compression_opts=4)
        f_out.create_dataset("omega_x", data=omega_x_field, compression="gzip", compression_opts=4)
        f_out.create_dataset("omega_y", data=omega_y_field, compression="gzip", compression_opts=4)
        f_out.create_dataset("omega_t", data=omega_t_field, compression="gzip", compression_opts=4)
        f_out.create_dataset("cmd", data=cmd_field, compression="gzip", compression_opts=4)
        f_out.create_dataset("leaf_id", data=leaf_id_field, compression="gzip", compression_opts=4)
        f_out.create_dataset("octree_leaf_table", data=leaf_table)

        f_out.create_dataset("mask", data=mask.astype(np.uint8), compression="gzip", compression_opts=4)
        f_out.create_dataset("delta_t_days", data=delta_t_days)
        f_out.create_dataset("date", data=dates)
        if easting is not None:
            f_out.create_dataset("easting", data=easting)
        if northing is not None:
            f_out.create_dataset("northing", data=northing)

        for k, v in attrs.items():
            f_out.attrs[k] = v
        f_out.attrs["NUM_OCTREE_LEAVES"] = len(leaves)
        f_out.attrs["UNITS_OMEGA_XY"] = "rad/pixel"
        f_out.attrs["UNITS_OMEGA_T"] = "rad/day"
        f_out.attrs["UNITS_CMD"] = "rad"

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

    # Step 2: Run 3-D unit-circle octree decomposition with CMD threshold
    leaves = step2_octree_decompose(
        quant_h5_path="outputs/wrapPhase_8bit.h5",
        cmd_thresh=0.35,
        max_block_size=(32, 32, 16),
        min_block_size=(2, 2, 2),
    )

    # Step 3: Export resampled wrapped phase and (omega_x, omega_y, omega_t)
    step3_export_resampled_h5(
        leaves=leaves,
        quant_h5_path="outputs/wrapPhase_8bit.h5",
        out_resampled_h5_path="outputs/octree_resampled.h5",
    )
    print("\nAll steps (0–3) completed successfully.")