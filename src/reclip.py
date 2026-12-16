#!/usr/bin/env python3
"""
Lossless nearest-neighbor clipper and burst-edge protector for ASF HyP3 stacks.
- Crops all GeoTIFFs to site bounds `wesn = [west, east, south, north]` from
  `get_site_dims(site)` (snapped strictly to the master pixel grid).
- Preserves integer mask labels (0 vs 1) without GDAL 0->1 remapping.
- Writes 0.0 for unw_phase NoData padding so MintPy does not drop pixels on
  single-pair burst-edge NaNs.
- Composites static geometry (DEM, look/azimuth angles) and water_mask across
  the stack so a single pair's shifted burst edge never masks valid pixels.
- Audits stack-wide valid pixel coverage and outputs an optimal REF_YX.
"""

import argparse
import glob
import math
import os
import re
import sys
import numpy as np
from osgeo import gdal, osr

gdal.UseExceptions()

DEFAULT_PATTERNS = [
    "*unw_phase.tif",
    "*corr.tif",
    "*conncomp.tif",
    "*water_mask.tif",
    "*dem.tif",
    "*lv_theta.tif",
    "*lv_phi.tif",
    "*inc_map.tif",
    "*wrapped_phase.tif",
]


def load_get_site_dims():
    """Import get_site_dims() from /home/feigl/FringeFlow/src or active environment."""
    for path in (
        os.path.dirname(os.path.abspath(__file__)),
        "/home/feigl/FringeFlow/src",
    ):
        if os.path.isdir(path) and path not in sys.path:
            sys.path.insert(0, path)

    try:
        from get_site_dims import get_site_dims
        return get_site_dims
    except ImportError:
        return None


def infer_site_from_path(input_dir: str) -> str | None:
    """Infer site code (e.g., CARAP, TOLGO) from input_dir or current working directory."""
    search_str = f"{os.path.abspath(input_dir)} {os.getcwd()}".upper()
    for token in re.findall(r"[A-Z0-9_]+", search_str):
        if token in {"CARAP", "TOLGO"}:
            return token
    return None



def parse_wesn_result(raw) -> list[float]:
    """Normalize get_site_dims() output into [west, east, south, north]."""
    if isinstance(raw, dict):
        if all(k in raw for k in ("Emin", "Emax", "Nmin", "Nmax")):
            return [float(raw["Emin"]), float(raw["Emax"]), float(raw["Nmin"]), float(raw["Nmax"])]
        if all(k in raw for k in ("lonMin", "lonMax", "latMin", "latMax")):
            return [float(raw["lonMin"]), float(raw["lonMax"]), float(raw["latMin"]), float(raw["latMax"])]
        for key in ("wesn_utm", "utm", "wesn", "bounds"):
            if key in raw:
                return parse_wesn_result(raw[key])

    if isinstance(raw, str):
        matches = re.findall(r"-R([-\d.]+)/([-\d.]+)/([-\d.]+)/([-\d.]+)", raw)
        if matches:
            parsed = [[float(x) for x in m] for m in matches]
            for vals in parsed:
                if any(abs(v) > 360.0 for v in vals):
                    return vals
            return parsed[0]

    if isinstance(raw, (list, tuple)):
        if len(raw) == 4 and all(isinstance(v, (int, float, np.number)) for v in raw):
            return [float(v) for v in raw]
        candidates = []
        for item in raw:
            if isinstance(item, (list, tuple, dict, str)):
                try:
                    candidates.append(parse_wesn_result(item))
                except ValueError:
                    continue
        for vals in candidates:
            if any(abs(v) > 360.0 for v in vals):
                return vals
        if candidates:
            return candidates[0]

    raise ValueError(f"Could not extract [W, E, S, N] bounds from get_site_dims() output: {raw!r}")
def classify_layer(path: str) -> str:
    name = os.path.basename(path).lower()
    if "water_mask" in name:
        return "water_mask"
    if "conncomp" in name:
        return "conncomp"
    if "unw_phase" in name:
        return "unw_phase"
    if "corr" in name:
        return "corr"
    if "dem" in name:
        return "dem"
    if "lv_theta" in name:
        return "lv_theta"
    if "lv_phi" in name:
        return "lv_phi"
    if "inc_map" in name:
        return "inc_map"
    if "wrapped_phase" in name:
        return "wrapped_phase"
    return "other"


def find_hyp3_tifs(input_dir: str, patterns: list[str]) -> list[str]:
    matched = set()
    for pat in patterns:
        for path in glob.glob(os.path.join(input_dir, "**", pat), recursive=True):
            base = os.path.basename(path).lower()
            if "_reclip.tif" in base or "_clip.tif" in base:
                continue
            matched.add(os.path.abspath(path))
    return sorted(matched)


def wesn_to_raster_srs(wesn: list[float], dst_srs_wkt: str) -> tuple[float, float, float, float]:
    """Convert [west, east, south, north] to raster CRS if provided in lon/lat degrees."""
    west, east, south, north = [float(v) for v in wesn]
    dst_srs = osr.SpatialReference()
    dst_srs.ImportFromWkt(dst_srs_wkt)

    if dst_srs.IsProjected() and (-180.0 <= west <= 180.0) and (-90.0 <= south <= 90.0):
        src_srs = osr.SpatialReference()
        src_srs.ImportFromEPSG(4326)
        src_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        dst_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = osr.CoordinateTransformation(src_srs, dst_srs)

        corners = [
            transform.TransformPoint(west, south),
            transform.TransformPoint(west, north),
            transform.TransformPoint(east, south),
            transform.TransformPoint(east, north),
        ]
        xs = [pt[0] for pt in corners]
        ys = [pt[1] for pt in corners]
        return min(xs), max(xs), min(ys), max(ys)

    return west, east, south, north


def compute_snapped_grid(files: list[str], wesn=None) -> dict:
    """Compute target grid from wesn=[W, E, S, N] (or stack overlap) snapped to reference pixels."""
    ref_ds = gdal.Open(files[0], gdal.GA_ReadOnly)
    ref_gt = ref_ds.GetGeoTransform()
    ref_srs = ref_ds.GetProjection()
    dx, dy = ref_gt[1], ref_gt[5]  # dy is negative
    ref_ulx, ref_uly = ref_gt[0], ref_gt[3]
    ref_ds = None

    ulx_list, uly_list, lrx_list, lry_list = [], [], [], []
    for f in files:
        ds = gdal.Open(f, gdal.GA_ReadOnly)
        gt = ds.GetGeoTransform()
        if round(gt[1], 6) != round(dx, 6) or round(gt[5], 6) != round(dy, 6):
            sys.exit(f"ERROR: Resolution mismatch in {f}: ({gt[1]}, {gt[5]}) vs ({dx}, {dy})")
        if ds.GetProjection() != ref_srs:
            sys.exit(f"ERROR: CRS mismatch in {f}")

        ulx, uly = gt[0], gt[3]
        lrx = ulx + ds.RasterXSize * gt[1]
        lry = uly + ds.RasterYSize * gt[5]
        ulx_list.append(ulx)
        uly_list.append(uly)
        lrx_list.append(lrx)
        lry_list.append(lry)
        ds = None

    if wesn is not None:
        raw_ulx, raw_lrx, raw_lry, raw_uly = wesn_to_raster_srs(wesn, ref_srs)
    else:
        raw_ulx, raw_uly = max(ulx_list), min(uly_list)
        raw_lrx, raw_lry = min(lrx_list), max(lry_list)

    # Snap bounds to exact integer multiples of (dx, dy) from reference origin
    col_start = math.floor((raw_ulx - ref_ulx) / dx + 1e-6)
    col_end = math.ceil((raw_lrx - ref_ulx) / dx - 1e-6)
    row_start = math.floor((raw_uly - ref_uly) / dy + 1e-6)  # dy < 0
    row_end = math.ceil((raw_lry - ref_uly) / dy - 1e-6)

    nx = col_end - col_start
    ny = row_end - row_start
    if nx <= 0 or ny <= 0:
        sys.exit(f"ERROR: Invalid target grid dimensions (ny={ny}, nx={nx}) for bounds {wesn}")

    snap_ulx = ref_ulx + col_start * dx
    snap_uly = ref_uly + row_start * dy
    snap_lrx = snap_ulx + nx * dx
    snap_lry = snap_uly + ny * dy

    return {
        "bounds": (snap_ulx, snap_lry, snap_lrx, snap_uly),  # (minx, miny, maxx, maxy)
        "wesn_snapped": [snap_ulx, snap_lrx, snap_lry, snap_uly],
        "width": nx,
        "height": ny,
        "srs": ref_srs,
    }

""" modify following function to handle layer "wrapped_phase" using following steps:
Add a new elif condition for layer_type == "wrapped_phase".
use only valid points (finite values) for both real and imaginary parts 
verify that values are in radians between -pi and pi
decompose arrays into real and imaginary parts
interpolate each part onto the target grid using nearest-neighbor resampling
 use only the single nearest neighbor value for each target pixel, without any averaging or smoothing.
 compute the phase using np.arctan2(imag, real).
set the outputType to gdal.GDT_Float32

Because gdal.Warp requires a GDAL dataset (or in-memory /vsimem/ raster) with
spatial metadata to resample onto the target grid, the cleanest way to resample
the real and imaginary arrays independently with strict single nearest-neighbor
resampling (gdal.GRA_NearestNeighbour) is to write them into temporary /vsimem/
datasets carrying the source geotransform/projection, warp each to the target
grid, and recombine via np.arctan2(imag, real).
"""
 
#  def warp_nearest(src: str, dst: str, grid: dict, layer_type: str) -> np.ndarray:
#     """Snap raster onto target grid using nearest-neighbor without remapping 0 -> 1."""
#     tmp = dst + ".tmp.tif"

#     if layer_type == "water_mask":
#         opts = gdal.WarpOptions(
#             format="GTiff",
#             outputBounds=grid["bounds"],
#             width=grid["width"],
#             height=grid["height"],
#             dstSRS=grid["srs"],
#             resampleAlg=gdal.GRA_NearestNeighbour,
#             outputType=gdal.GDT_Byte,
#             srcNodata=255,
#             dstNodata=255,
#             creationOptions=["COMPRESS=LZW", "TILED=YES"],
#         )
#     elif layer_type == "conncomp":
#         opts = gdal.WarpOptions(
#             format="GTiff",
#             outputBounds=grid["bounds"],
#             width=grid["width"],
#             height=grid["height"],
#             dstSRS=grid["srs"],
#             resampleAlg=gdal.GRA_NearestNeighbour,
#             outputType=gdal.GDT_Int16,
#             srcNodata=-1,
#             dstNodata=-1,
#             creationOptions=["COMPRESS=LZW", "TILED=YES"],
#         )
#     else:
#         opts = gdal.WarpOptions(
#             format="GTiff",
#             outputBounds=grid["bounds"],
#             width=grid["width"],
#             height=grid["height"],
#             dstSRS=grid["srs"],
#             resampleAlg=gdal.GRA_NearestNeighbour,
#             outputType=gdal.GDT_Float32,
#             srcNodata=np.nan,
#             dstNodata=np.nan,
#             creationOptions=["COMPRESS=LZW", "TILED=YES"],
#         )

#     gdal.Warp(tmp, src, options=opts)

#     ds = gdal.Open(tmp, gdal.GA_Update)
#     band = ds.GetRasterBand(1)
#     arr = band.ReadAsArray()

#     if layer_type == "water_mask":
#         arr = np.where(arr == 1, 1, 0).astype(np.uint8)
#         band.WriteArray(arr)
#         band.DeleteNoDataValue()
#     elif layer_type == "conncomp":
#         arr = np.where(arr > 0, arr, 0).astype(np.int16)
#         band.WriteArray(arr)
#         band.SetNoDataValue(0)
#     elif layer_type == "unw_phase":
#         arr = np.where(np.isfinite(arr), arr, 0.0).astype(np.float32)
#         band.WriteArray(arr)
#         band.SetNoDataValue(0.0)
#     else:
#         arr = np.where(np.isfinite(arr), arr, np.nan).astype(np.float32)
#         band.WriteArray(arr)
#         band.SetNoDataValue(np.nan)

#     ds.FlushCache()
#     ds = None
#     os.replace(tmp, dst)
#     return arr

import os
import numpy as np
from osgeo import gdal


def warp_nearest(src: str, dst: str, grid: dict, layer_type: str) -> np.ndarray:
    """Snap raster onto target grid using nearest-neighbor without remapping 0 -> 1."""
    tmp = dst + ".tmp.tif"

    if layer_type == "water_mask":
        opts = gdal.WarpOptions(
            format="GTiff",
            outputBounds=grid["bounds"],
            width=grid["width"],
            height=grid["height"],
            dstSRS=grid["srs"],
            resampleAlg=gdal.GRA_NearestNeighbour,
            outputType=gdal.GDT_Byte,
            srcNodata=255,
            dstNodata=255,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )
    elif layer_type == "conncomp":
        opts = gdal.WarpOptions(
            format="GTiff",
            outputBounds=grid["bounds"],
            width=grid["width"],
            height=grid["height"],
            dstSRS=grid["srs"],
            resampleAlg=gdal.GRA_NearestNeighbour,
            outputType=gdal.GDT_Int16,
            srcNodata=-1,
            dstNodata=-1,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )
    elif layer_type == "wrapped_phase":
        # 1. Read source wrapped phase and spatial reference
        src_ds = gdal.Open(src, gdal.GA_ReadOnly)
        if src_ds is None:
            raise FileNotFoundError(f"Could not open source raster: {src}")
        src_band = src_ds.GetRasterBand(1)
        phase = src_band.ReadAsArray().astype(np.float32)
        src_nodata = src_band.GetNoDataValue()
        src_gt = src_ds.GetGeoTransform()
        src_proj = src_ds.GetProjection()
        src_ds = None

        # Mask out NoData and non-finite points
        valid = np.isfinite(phase)
        if src_nodata is not None and np.isfinite(src_nodata):
            valid &= ~np.isclose(phase, src_nodata)

        # 2. Verify that valid values are in radians between -pi and pi
        if np.any(valid):
            p_min = float(np.nanmin(phase[valid]))
            p_max = float(np.nanmax(phase[valid]))
            tol = 1e-5
            if p_min < (-np.pi - tol) or p_max > (np.pi + tol):
                raise ValueError(
                    f"wrapped_phase values out of [-pi, pi] radian range: [{p_min}, {p_max}]"
                )

        # 3. Decompose into real and imaginary parts (use only finite valid points)
        real_src = np.where(valid, np.cos(phase), np.nan).astype(np.float32)
        imag_src = np.where(valid, np.sin(phase), np.nan).astype(np.float32)

        def _warp_component_vsimem(comp_arr: np.ndarray, tag: str) -> np.ndarray:
            vsi_in = f"/vsimem/warp_nearest_{tag}_{os.getpid()}_in.tif"
            vsi_out = f"/vsimem/warp_nearest_{tag}_{os.getpid()}_out.tif"
            drv = gdal.GetDriverByName("GTiff")

            in_ds = drv.Create(
                vsi_in, comp_arr.shape[1], comp_arr.shape[0], 1, gdal.GDT_Float32
            )
            in_ds.SetGeoTransform(src_gt)
            in_ds.SetProjection(src_proj)
            in_band = in_ds.GetRasterBand(1)
            in_band.SetNoDataValue(np.nan)
            in_band.WriteArray(comp_arr)
            in_ds.FlushCache()
            in_ds = None

            comp_opts = gdal.WarpOptions(
                format="GTiff",
                outputBounds=grid["bounds"],
                width=grid["width"],
                height=grid["height"],
                dstSRS=grid["srs"],
                resampleAlg=gdal.GRA_NearestNeighbour,
                outputType=gdal.GDT_Float32,
                srcNodata=np.nan,
                dstNodata=np.nan,
            )
            gdal.Warp(vsi_out, vsi_in, options=comp_opts)

            out_ds = gdal.Open(vsi_out, gdal.GA_ReadOnly)
            warped = out_ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
            out_ds = None

            gdal.Unlink(vsi_in)
            gdal.Unlink(vsi_out)
            return warped

        # 4. Interpolate real and imaginary parts onto target grid using single nearest neighbor
        real_warped = _warp_component_vsimem(real_src, "real")
        imag_warped = _warp_component_vsimem(imag_src, "imag")

        # 5. Recompute wrapped phase using np.arctan2(imag, real) on finite points only
        both_finite = np.isfinite(real_warped) & np.isfinite(imag_warped)
        arr = np.full(real_warped.shape, np.nan, dtype=np.float32)
        arr[both_finite] = np.arctan2(
            imag_warped[both_finite], real_warped[both_finite]
        ).astype(np.float32)

        # 6. Write final Float32 GeoTIFF onto target grid
        drv = gdal.GetDriverByName("GTiff")
        ds = drv.Create(
            tmp,
            grid["width"],
            grid["height"],
            1,
            gdal.GDT_Float32,
            options=["COMPRESS=LZW", "TILED=YES"],
        )
        xmin, ymin, xmax, ymax = grid["bounds"]
        xres = (xmax - xmin) / float(grid["width"])
        yres = (ymax - ymin) / float(grid["height"])
        ds.SetGeoTransform((xmin, xres, 0.0, ymax, 0.0, -yres))
        ds.SetProjection(grid["srs"])

        band = ds.GetRasterBand(1)
        band.SetNoDataValue(np.nan)
        band.WriteArray(arr)
        ds.FlushCache()
        ds = None

        os.replace(tmp, dst)
        return arr
    else:
        opts = gdal.WarpOptions(
            format="GTiff",
            outputBounds=grid["bounds"],
            width=grid["width"],
            height=grid["height"],
            dstSRS=grid["srs"],
            resampleAlg=gdal.GRA_NearestNeighbour,
            outputType=gdal.GDT_Float32,
            srcNodata=np.nan,
            dstNodata=np.nan,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )

    gdal.Warp(tmp, src, options=opts)

    ds = gdal.Open(tmp, gdal.GA_Update)
    band = ds.GetRasterBand(1)
    arr = band.ReadAsArray()

    if layer_type == "water_mask":
        arr = np.where(arr == 1, 1, 0).astype(np.uint8)
        band.WriteArray(arr)
        band.DeleteNoDataValue()
    elif layer_type == "conncomp":
        arr = np.where(arr > 0, arr, 0).astype(np.int16)
        band.WriteArray(arr)
        band.SetNoDataValue(0)
    elif layer_type == "unw_phase":
        arr = np.where(np.isfinite(arr), arr, 0.0).astype(np.float32)
        band.WriteArray(arr)
        band.SetNoDataValue(0.0)
    else:
        arr = np.where(np.isfinite(arr), arr, np.nan).astype(np.float32)
        band.WriteArray(arr)
        band.SetNoDataValue(np.nan)

    ds.FlushCache()
    ds = None
    os.replace(tmp, dst)
    return arr
def overwrite_band(path: str, arr: np.ndarray, nodata=None):
    ds = gdal.Open(path, gdal.GA_Update)
    band = ds.GetRasterBand(1)
    band.WriteArray(arr)
    if nodata is None:
        band.DeleteNoDataValue()
    else:
        band.SetNoDataValue(nodata)
    ds.FlushCache()
    ds = None


def main():
    parser = argparse.ArgumentParser(
        description="Nearest-neighbor grid-aligned clipper using wesn from get_site_dims()."
    )
    parser.add_argument("-i", "--input-dir", required=True, help="Root folder of HyP3 products")
    parser.add_argument("-s", "--site", default=None, help="Site code passed to get_site_dims(site) (e.g., CARAP, TOLGO)")
    parser.add_argument("--wesn", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=None, help="Optional manual [west, east, south, north] bounds")
    parser.add_argument("-o", "--output-dir", default=None, help="Optional output folder (defaults to in-place)")
    args = parser.parse_args()

    site = args.site or infer_site_from_path(args.input_dir)
    wesn = None

    if args.wesn is not None:
        wesn = args.wesn
        print(f"Using manual wesn: {wesn}")
    elif site is not None:
        fn_get_site_dims = load_get_site_dims()
        if fn_get_site_dims is None:
            sys.exit("ERROR: Could not import get_site_dims(). Check /home/feigl/FringeFlow/src or pass --wesn W E S N.")
        raw_dims = fn_get_site_dims(site)
        wesn = parse_wesn_result(raw_dims)
        print(f"Loaded wesn for site '{site}': {wesn}")
    else:
        print("WARNING: No --site specified and site could not be inferred from path; falling back to stack overlap.")

    files = find_hyp3_tifs(args.input_dir, DEFAULT_PATTERNS)
    if not files:
        sys.exit(f"ERROR: No matching HyP3 GeoTIFFs found under {args.input_dir}")

    grid = compute_snapped_grid(files, wesn=wesn)
    ny, nx = grid["height"], grid["width"]
    print(f"Found {len(files)} HyP3 rasters -> snapped wesn={grid['wesn_snapped']}, grid=(ny={ny}, nx={nx})")

    by_type = {k: [] for k in ["unw_phase", "corr", "conncomp", "water_mask", "dem", "lv_theta", "lv_phi", "inc_map", "wrapped_phase"]}
    valid_unw_counts = np.zeros((ny, nx), dtype=np.int32)
    corr_sum = np.zeros((ny, nx), dtype=np.float64)
    corr_cnt = np.zeros((ny, nx), dtype=np.int32)

    for idx, src in enumerate(files, 1):
        if args.output_dir:
            rel = os.path.relpath(src, os.path.abspath(args.input_dir))
            dst = os.path.join(args.output_dir, rel.replace(".tif", "_reclip.tif"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
        else:
            dst = src.replace(".tif", "_reclip.tif")

        ltype = classify_layer(src)
        arr = warp_nearest(src, dst, grid, ltype)
        by_type[ltype].append((dst, arr))

        if ltype == "unw_phase":
            valid_unw_counts += (np.isfinite(arr) & (arr != 0.0)).astype(np.int32)
        elif ltype == "corr":
            m = np.isfinite(arr) & (arr > 0.0)
            corr_sum[m] += arr[m]
            corr_cnt[m] += 1

        if idx % 200 == 0 or idx == len(files):
            print(f"Processed {idx}/{len(files)} files...")

    # 1. Union water_mask across stack so a single pair's shifted burst edge never masks valid land
    if by_type["water_mask"]:
        union_land = np.zeros((ny, nx), dtype=np.uint8)
        for _, arr in by_type["water_mask"]:
            union_land |= (arr == 1).astype(np.uint8)
        if np.count_nonzero(union_land) < 0.05 * union_land.size:
            union_land = (corr_cnt > 0).astype(np.uint8)
        for dst, _ in by_type["water_mask"]:
            overwrite_band(dst, union_land, nodata=None)
        print(f"Water mask union valid land pixels: {np.count_nonzero(union_land)} / {union_land.size}")

    # 2. Backfill burst-edge NaNs in static geometry layers so geometryGeo.h5 has full coverage
    for gtype in ("dem", "lv_theta", "lv_phi", "inc_map"):
        if by_type[gtype]:
            stack = np.stack([a for _, a in by_type[gtype]], axis=0)
            composite = np.nanmedian(stack, axis=0).astype(np.float32)
            for dst, arr in by_type[gtype]:
                filled = np.where(np.isfinite(arr), arr, composite).astype(np.float32)
                overwrite_band(dst, filled, nodata=np.nan)

    # 3. Report burst overlap statistics and optimal reference pixel inside core overlap
    n_ifgs = len(by_type["unw_phase"])
    mean_corr = np.divide(corr_sum, corr_cnt, out=np.zeros_like(corr_sum), where=corr_cnt > 0)
    full_cov = np.count_nonzero(valid_unw_counts == n_ifgs)
    high_cov = np.count_nonzero(valid_unw_counts >= int(0.8 * n_ifgs))
    print(f"\n=== Stack Coverage Summary ({n_ifgs} interferograms) ===")
    print(f"Pixels valid in 100% of pairs : {full_cov} / {ny * nx}")
    print(f"Pixels valid in >=80% of pairs: {high_cov} / {ny * nx}")

    core_mask = valid_unw_counts == n_ifgs
    if by_type["water_mask"]:
        core_mask &= (union_land == 1)
    score = np.where(core_mask, mean_corr, -1.0)
    if np.max(score) <= 0:
        score = np.where(valid_unw_counts >= int(0.8 * n_ifgs), mean_corr, -1.0)

    best_y, best_x = np.unravel_index(np.argmax(score), score.shape)
    print(f"Recommended REF_YX : {best_y} {best_x} (valid_pairs={valid_unw_counts[best_y, best_x]}/{n_ifgs}, mean_corr={mean_corr[best_y, best_x]:.3f})")


if __name__ == "__main__":
    main()