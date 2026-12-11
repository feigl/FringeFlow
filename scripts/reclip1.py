#!/usr/bin/env python3
"""
Lossless common-overlap clipper for ASF HyP3 GeoTIFF stacks.
Crops all matching rasters to their exact spatial intersection without resampling
and saves them as *_reclip.tif alongside the original HyP3 metadata (.txt) files.
"""

import argparse
import glob
import os
import sys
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


def find_hyp3_tifs(input_dir: str, patterns: list[str]) -> list[str]:
    """Recursively find HyP3 GeoTIFFs, ignoring previously clipped/warped outputs."""
    matched = set()
    for pat in patterns:
        for path in glob.glob(os.path.join(input_dir, "**", pat), recursive=True):
            base = os.path.basename(path).lower()
            if "_reclip.tif" in base or "_clip.tif" in base:
                continue
            matched.add(os.path.abspath(path))
    return sorted(matched)


def compute_common_overlap(files: list[str]) -> tuple[list[float], tuple[int, int]]:
    """Compute the exact intersection projWin [ulx, uly, lrx, lry] and verify grid consistency."""
    ulx_list, uly_list, lrx_list, lry_list = [], [], [], []
    ref_res = None
    ref_srs = None

    for f in files:
        ds = gdal.Open(f, gdal.GA_ReadOnly)
        gt = ds.GetGeoTransform()
        srs = ds.GetProjection()
        nx, ny = ds.RasterXSize, ds.RasterYSize

        res = (round(gt[1], 6), round(gt[5], 6))
        if ref_res is None:
            ref_res = res
            ref_srs = srs
        else:
            if res != ref_res:
                sys.exit(f"ERROR: Pixel resolution mismatch in {f}: {res} vs {ref_res}")
            if srs != ref_srs:
                sys.exit(f"ERROR: CRS/Projection mismatch in {f}")

        ulx, uly = gt[0], gt[3]
        lrx = ulx + nx * gt[1]
        lry = uly + ny * gt[5]

        ulx_list.append(ulx)
        uly_list.append(uly)
        lrx_list.append(lrx)
        lry_list.append(lry)
        ds = None

    common_ulx = max(ulx_list)
    common_uly = min(uly_list)
    common_lrx = min(lrx_list)
    common_lry = max(lry_list)

    if common_ulx >= common_lrx or common_lry >= common_uly:
        sys.exit(
            f"ERROR: No valid spatial overlap across stack: "
            f"[{common_ulx}, {common_uly}, {common_lrx}, {common_lry}]"
        )

    expected_nx = int(round((common_lrx - common_ulx) / ref_res[0]))
    expected_ny = int(round((common_lry - common_uly) / ref_res[1]))
    return [common_ulx, common_uly, common_lrx, common_lry], (expected_ny, expected_nx)


def main():
    parser = argparse.ArgumentParser(
        description="Crop ASF HyP3 GeoTIFFs to their exact common overlap (*_reclip.tif)."
    )
    parser.add_argument(
        "-i",
        "--input-dir",
        required=True,
        help="Root directory containing HyP3 pair folders and GeoTIFFs",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        default=None,
        help="Optional separate output directory (defaults to writing next to each input .tif)",
    )
    args = parser.parse_args()

    files = find_hyp3_tifs(args.input_dir, DEFAULT_PATTERNS)
    if not files:
        sys.exit(f"ERROR: No matching HyP3 GeoTIFFs found under {args.input_dir}")

    projwin, expected_shape = compute_common_overlap(files)
    print(f"Found {len(files)} HyP3 rasters.")
    print(f"Common overlap (ulx, uly, lrx, lry): {projwin}")
    print(f"Target grid shape (ny, nx): {expected_shape}")

    shapes = set()
    for idx, src in enumerate(files, 1):
        if args.output_dir:
            rel = os.path.relpath(src, os.path.abspath(args.input_dir))
            dst = os.path.join(args.output_dir, rel.replace(".tif", "_reclip.tif"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
        else:
            dst = src.replace(".tif", "_reclip.tif")

        tmp_dst = dst + ".tmp.tif"
        gdal.Translate(
            tmp_dst,
            src,
            projWin=projwin,
            creationOptions=["COMPRESS=LZW", "TILED=YES"],
        )
        os.replace(tmp_dst, dst)

        ds = gdal.Open(dst, gdal.GA_ReadOnly)
        shapes.add((ds.RasterYSize, ds.RasterXSize))
        ds = None

        if idx % 200 == 0 or idx == len(files):
            print(f"Clipped {idx}/{len(files)} files...")

    if len(shapes) != 1:
        sys.exit(f"ERROR: Output shapes are inconsistent: {shapes}")

    final_shape = shapes.pop()
    print(f"\nSuccess: All {len(files)} *_reclip.tif files locked to shape (ny={final_shape[0]}, nx={final_shape[1]}).")


if __name__ == "__main__":
    main()