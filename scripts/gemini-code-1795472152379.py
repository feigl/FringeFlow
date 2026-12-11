#!/usr/bin/env python3
"""
Robust HyP3 GeoTIFF re-warper and pre-MintPy quality auditor.
Enforces identical grid dimensions, proper NoData/resampling per layer type,
validates output arrays, and identifies an optimal reference pixel (REF_Y, REF_X).
"""

import argparse
import glob
import os
import sys
import numpy as np
from osgeo import gdal

gdal.UseExceptions()


def classify_layer(filename: str) -> str:
    """Classify HyP3 GeoTIFF by filename suffix."""
    name = os.path.basename(filename).lower()
    if "water_mask" in name:
        return "water_mask"
    if "conncomp" in name:
        return "conncomp"
    if "unw_phase" in name:
        return "unw_phase"
    if "corr" in name:
        return "corr"
    return "geometry"


def get_grid_spec(ref_path: str) -> dict:
    """Extract exact bounds, dimensions, and CRS from the reference GeoTIFF."""
    ds = gdal.Open(ref_path, gdal.GA_ReadOnly)
    gt = ds.GetGeoTransform()
    nx = ds.RasterXSize
    ny = ds.RasterYSize
    proj = ds.GetProjection()
    minx = gt[0]
    maxy = gt[3]
    maxx = minx + nx * gt[1]
    miny = maxy + ny * gt[5]
    ds = None
    return {
        "bounds": (minx, miny, maxx, maxy),
        "width": nx,
        "height": ny,
        "srs": proj,
        "gt": gt,
    }


def warp_single_file(src_path: str, dst_path: str, spec: dict, layer_type: str) -> dict:
    """Warp one GeoTIFF onto the locked grid using layer-specific rules."""
    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
    tmp_path = dst_path + ".tmp.tif"

    if layer_type in ("water_mask", "conncomp"):
        # Discrete integer masks: nearest-neighbor, NEVER set srcNodata=0
        warp_opts = gdal.WarpOptions(
            format="GTiff",
            outputBounds=spec["bounds"],
            width=spec["width"],
            height=spec["height"],
            dstSRS=spec["srs"],
            resampleAlg=gdal.GRA_NearestNeighbour,
            outputType=gdal.GDT_Int16 if layer_type == "conncomp" else gdal.GDT_Byte,
            dstNodata=0,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )
    else:
        # Continuous float rasters: bilinear, preserve NaN as NoData
        warp_opts = gdal.WarpOptions(
            format="GTiff",
            outputBounds=spec["bounds"],
            width=spec["width"],
            height=spec["height"],
            dstSRS=spec["srs"],
            resampleAlg=gdal.GRA_Bilinear,
            outputType=gdal.GDT_Float32,
            srcNodata=np.nan,
            dstNodata=np.nan,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )

    gdal.Warp(tmp_path, src_path, options=warp_opts)

    # Post-warp sanitization & validation
    ds = gdal.Open(tmp_path, gdal.GA_Update)
    band = ds.GetRasterBand(1)
    arr = band.ReadAsArray()

    if layer_type == "water_mask":
        # Ensure strict binary {0, 1}
        arr = np.where(np.isfinite(arr) & (arr > 0), 1, 0).astype(np.uint8)
        band.WriteArray(arr)
        band.DeleteNoDataValue()
    elif layer_type == "conncomp":
        # Ensure non-negative integer labels (0 = unconnected)
        arr = np.where(np.isfinite(arr) & (arr > 0), np.rint(arr), 0).astype(np.int16)
        band.WriteArray(arr)
        band.SetNoDataValue(0)
    elif layer_type == "corr":
        # Clamp valid coherence to [0, 1]; keep NaN outside footprint
        arr = np.where(np.isfinite(arr), np.clip(arr, 0.0, 1.0), np.nan).astype(np.float32)
        band.WriteArray(arr)
        band.SetNoDataValue(np.nan)
    elif layer_type == "unw_phase":
        # Convert exact 0.0 padding outside valid radar swath to NaN
        arr = np.where(np.isfinite(arr) & (arr != 0.0), arr, np.nan).astype(np.float32)
        band.WriteArray(arr)
        band.SetNoDataValue(np.nan)

    ds.FlushCache()
    ds = None
    os.replace(tmp_path, dst_path)

    finite_mask = np.isfinite(arr)
    nonzero_count = int(np.count_nonzero(arr[finite_mask]))
    return {
        "layer": layer_type,
        "shape": arr.shape,
        "finite": int(np.count_nonzero(finite_mask)),
        "nonzero": nonzero_count,
        "min": float(np.nanmin(arr)) if np.any(finite_mask) else np.nan,
        "max": float(np.nanmax(arr)) if np.any(finite_mask) else np.nan,
        "array": arr,
    }


def main():
    parser = argparse.ArgumentParser(description="Lock HyP3 GeoTIFFs to a uniform grid for MintPy.")
    parser.add_argument("-i", "--input-dir", required=True, help="Directory containing raw HyP3 subdirectories/GeoTIFFs")
    parser.add_argument("-o", "--output-dir", required=True, help="Output directory for grid-locked GeoTIFFs")
    parser.add_argument("-r", "--ref-tif", default=None, help="Optional reference GeoTIFF (defaults to first *dem.tif or *corr.tif)")
    parser.add_argument("--mintpy-dir", default=None, help="Optional MintPy work dir to purge stale .h5 caches")
    args = parser.parse_args()

    tifs = sorted(glob.glob(os.path.join(args.input_dir, "**", "*.tif"), recursive=True))
    if not tifs:
        sys.exit(f"ERROR: No .tif files found under {args.input_dir}")

    # Pick master reference GeoTIFF
    if args.ref_tif:
        ref_tif = args.ref_tif
    else:
        dem_candidates = [f for f in tifs if "dem.tif" in os.path.basename(f).lower()]
        corr_candidates = [f for f in tifs if "corr.tif" in os.path.basename(f).lower()]
        ref_tif = (dem_candidates or corr_candidates or tifs)[0]

    spec = get_grid_spec(ref_tif)
    print(f"Reference grid: {os.path.basename(ref_tif)} -> (ny={spec['height']}, nx={spec['width']})")

    corr_stack = []
    cc_valid_counts = np.zeros((spec["height"], spec["width"]), dtype=np.int32)
    n_cc_files = 0
    water_masks = []
    empty_files = []

    for idx, src in enumerate(tifs, 1):
        rel = os.path.relpath(src, args.input_dir)
        dst = os.path.join(args.output_dir, rel)
        ltype = classify_layer(src)
        stats = warp_single_file(src, dst, spec, ltype)

        if stats["nonzero"] == 0:
            empty_files.append((rel, ltype))

        if ltype == "corr":
            corr_stack.append(stats["array"])
        elif ltype == "conncomp":
            cc_valid_counts += (stats["array"] > 0).astype(np.int32)
            n_cc_files += 1
        elif ltype == "water_mask":
            water_masks.append((dst, stats["array"]))

        if idx % 100 == 0 or idx == len(tifs):
            print(f"Processed {idx}/{len(tifs)} rasters...")

    # Summary & Sanity Checks
    print("\n=== Post-Warp Validation Summary ===")
    print(f"Total warped files : {len(tifs)}")
    print(f"All-zero/empty files: {len(empty_files)}")
    for rel, ltype in empty_files[:10]:
        print(f"  WARNING [empty {ltype}]: {rel}")

    # Check & repair water masks if any are < 5% land
    if corr_stack:
        mean_corr = np.nanmean(np.stack(corr_stack, axis=0), axis=0)
    else:
        mean_corr = np.ones((spec["height"], spec["width"]), dtype=np.float32)

    valid_land = np.isfinite(mean_corr) & (mean_corr > 0.05)
    for wm_path, wm_arr in water_masks:
        land_frac = np.count_nonzero(wm_arr == 1) / wm_arr.size
        if land_frac < 0.05:
            print(f"  REPAIRING corrupted water_mask ({land_frac:.1%} land): {os.path.basename(wm_path)}")
            repaired = valid_land.astype(np.uint8)
            ds = gdal.Open(wm_path, gdal.GA_Update)
            ds.GetRasterBand(1).WriteArray(repaired)
            ds.FlushCache()
            ds = None
            wm_arr = repaired
        valid_land &= (wm_arr == 1)

    # Recommend optimal reference pixel (REF_Y, REF_X)
    cc_frac = (cc_valid_counts / max(n_cc_files, 1)) if n_cc_files > 0 else np.ones_like(mean_corr)
    candidate_score = np.where(valid_land & (cc_frac >= 0.85), mean_corr * cc_frac, -1.0)
    if np.max(candidate_score) <= 0:
        candidate_score = np.where(valid_land, mean_corr, -1.0)

    best_y, best_x = np.unravel_index(np.argmax(candidate_score), candidate_score.shape)
    print(f"Valid land pixels  : {np.count_nonzero(valid_land)} / {valid_land.size}")
    print(f"Recommended REF_YX : {best_y} {best_x} (mean_corr={mean_corr[best_y, best_x]:.3f}, cc_valid={cc_frac[best_y, best_x]:.1%})")
    print(f"Add to MintPy .cfg : mintpy.reference.yx = {best_y} {best_x}")

    # Optional: purge stale MintPy caches so update-mode cannot reuse old files
    if args.mintpy_dir and os.path.isdir(args.mintpy_dir):
        stale = glob.glob(os.path.join(args.mintpy_dir, "*.h5")) + glob.glob(
            os.path.join(args.mintpy_dir, "inputs", "*.h5")
        )
        for f in stale:
            os.remove(f)
        print(f"Purged {len(stale)} stale .h5 files in {args.mintpy_dir}")


if __name__ == "__main__":
    main()