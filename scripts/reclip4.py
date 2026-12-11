#!/usr/bin/env python3
"""
Lossless nearest-neighbor clipper and burst-edge protector for ASF HyP3 stacks.
- Aligns all GeoTIFFs to a single master pixel grid using nearest-neighbor
  without remapping 0 -> 1 in integer masks.
- Composites static geometry (DEM, look/azimuth angles) and water_mask across
  the stack so a single pair's shifted burst edge never masks valid pixels.
- Audits stack-wide valid pixel coverage and outputs an optimal REF_YX.
"""

import argparse
import glob
import math
import os
import sys
import numpy as np
from osgeo import gdal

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
]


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


def compute_snapped_grid(files: list[str]) -> dict:
    """Compute common intersection snapped strictly to the reference pixel grid."""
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

    raw_ulx, raw_uly = max(ulx_list), min(uly_list)
    raw_lrx, raw_lry = min(lrx_list), max(lry_list)

    # Snap bounds to exact integer multiples of (dx, dy) from reference origin
    col_start = math.ceil((raw_ulx - ref_ulx) / dx - 1e-6)
    col_end = math.floor((raw_lrx - ref_ulx) / dx + 1e-6)
    row_start = math.ceil((raw_uly - ref_uly) / dy - 1e-6)  # dy < 0
    row_end = math.floor((raw_lry - ref_uly) / dy + 1e-6)

    nx = col_end - col_start
    ny = row_end - row_start
    if nx <= 0 or ny <= 0:
        sys.exit("ERROR: No valid spatial overlap across stack.")

    snap_ulx = ref_ulx + col_start * dx
    snap_uly = ref_uly + row_start * dy
    snap_lrx = snap_ulx + nx * dx
    snap_lry = snap_uly + ny * dy

    return {
        "bounds": (snap_ulx, snap_lry, snap_lrx, snap_uly),  # (minx, miny, maxx, maxy)
        "width": nx,
        "height": ny,
        "srs": ref_srs,
    }


def warp_nearest(src: str, dst: str, grid: dict, layer_type: str) -> np.ndarray:
    """Snap raster onto target grid using nearest-neighbor without remapping 0 -> 1."""
    tmp = dst + ".tmp.tif"

    if layer_type == "water_mask":
        # Use 255 as sentinel NoData so source 0 and 1 are preserved verbatim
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
        # Use -1 as sentinel NoData so source 0 (unconnected) is preserved verbatim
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
        # 1 = land, 0 = water/outside (255 -> 0)
        arr = np.where(arr == 1, 1, 0).astype(np.uint8)
        band.WriteArray(arr)
        band.DeleteNoDataValue()
    elif layer_type == "conncomp":
        # Keep positive component IDs; map -1 sentinel and <=0 to 0
        arr = np.where(arr > 0, arr, 0).astype(np.int16)
        band.WriteArray(arr)
        band.SetNoDataValue(0)
    elif layer_type == "unw_phase":
        arr = np.where(np.isfinite(arr) & (arr != 0.0), arr, np.nan).astype(np.float32)
        band.WriteArray(arr)
        band.SetNoDataValue(np.nan)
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
        description="Nearest-neighbor grid-aligned clipper for HyP3 stacks (*_reclip.tif)."
    )
    parser.add_argument("-i", "--input-dir", required=True, help="Root folder of HyP3 products")
    parser.add_argument("-o", "--output-dir", default=None, help="Optional output folder (defaults to in-place)")
    args = parser.parse_args()

    files = find_hyp3_tifs(args.input_dir, DEFAULT_PATTERNS)
    if not files:
        sys.exit(f"ERROR: No matching HyP3 GeoTIFFs found under {args.input_dir}")

    grid = compute_snapped_grid(files)
    ny, nx = grid["height"], grid["width"]
    print(f"Found {len(files)} HyP3 rasters -> locked grid (ny={ny}, nx={nx})")

    by_type = {k: [] for k in ["unw_phase", "corr", "conncomp", "water_mask", "dem", "lv_theta", "lv_phi", "inc_map", "other"]}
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
            valid_unw_counts += np.isfinite(arr).astype(np.int32)
        elif ltype == "corr":
            m = np.isfinite(arr)
            corr_sum[m] += arr[m]
            corr_cnt[m] += 1

        if idx % 200 == 0 or idx == len(files):
            print(f"Processed {idx}/{len(files)} files...")

    # 1. Union water_mask across stack so a single pair's burst edge never masks valid land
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