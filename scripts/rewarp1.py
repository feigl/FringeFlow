import argparse
from pathlib import Path
import sys
from typing import List, Optional, Union
from osgeo import gdal

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

# Default geocoded HyP3 product suffixes required by MintPy
DEFAULT_keys = (
    "_water_mask.tif",
    "_corr.tif",
    "_unw_phase.tif",
    "_dem.tif",
    "_lv_theta.tif",
    "_lv_phi.tif",
    "_wrapped_phase.tif",
    "_conncomp.tif",
    "_wrapped_phase.tif",
)


def warp_hyp3_products_to_common_overlap(
    data_dir: Union[str, Path],
    overlap: List[float],
    epsgAOI: Union[int, str],
    keys: Optional[tuple] = None,
) -> None:
    """Warp geocoded HyP3 GeoTIFF rasters to a common bounding box and target SRS.

    Reads inputs through symbolic links, but writes output *_warped.tif
    files locally inside `data_dir`.
    """
    data_dir = Path(data_dir).resolve()
    NODATA_VALUE = 0

    if keys is None:
        keys = DEFAULT_keys

    # Unpack and compute bounding box: (minX, minY, maxX, maxY)
    if len(overlap) != 4:
        raise ValueError("overlap / bBoxAOI must contain exactly 4 numbers.")

    x_coords = [float(overlap[0]), float(overlap[2])]
    y_coords = [float(overlap[1]), float(overlap[3])]
    xmin, xmax = min(x_coords), max(x_coords)
    ymin, ymax = min(y_coords), max(y_coords)

    if xmin == xmax or ymin == ymax:
        raise ValueError(
            f"Invalid bounding box area: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
        )

    output_bounds = (xmin, ymin, xmax, ymax)
    epsg_clean = str(epsgAOI).replace("EPSG:", "").strip()
    target_srs = f"EPSG:{epsg_clean}"

    matched_files = []

    # Traverse data_dir while following symlinks to locate source files
    for entry in data_dir.iterdir():
        if not entry.is_dir():
            continue

        # rglob finds files recursively, following symlinks via entry path
        for file_path in entry.rglob("*.tif"):
            filename = file_path.name
            if (
                "_rdr" in filename
                or "_warped" in filename
                or "_clipped" in filename
            ):
                continue

            if filename.endswith(keys):
                # Keep path relative to data_dir for local destination mapping
                matched_files.append(file_path)

    if not matched_files:
        print(f"[WARNING] No un-warped HyP3 rasters found in {data_dir}")
        return

    print(f"Computed outputBounds (minX, minY, maxX, maxY): {output_bounds}")
    print(
        f"Warping {len(matched_files)} GeoTIFF rasters to target SRS {target_srs}..."
    )

    warped_count = 0
    for file_path in matched_files:
        # Resolve real path to read across symlinks
        src_real_path = file_path.resolve()

        # Build local target directory strictly under data_dir
        try:
            rel_subpath = file_path.relative_to(data_dir)
            local_target_dir = data_dir / rel_subpath.parent.name
        except ValueError:
            local_target_dir = data_dir / file_path.parent.name

        local_target_dir.mkdir(parents=True, exist_ok=True)

        dst_file = (
            local_target_dir / f"{file_path.stem}_warped{file_path.suffix}"
        )

        try:
            res = gdal.Warp(
                str(dst_file),
                str(src_real_path),
                dstSRS=target_srs,
                outputBounds=output_bounds,
                srcNodata=NODATA_VALUE,
                dstNodata=NODATA_VALUE,
                resampleAlg="bilinear",
            )
            res = None
            warped_count += 1
            print(f"  [SUCCESS] {file_path.name} -> {dst_file}")
        except Exception as e:
            print(f"  [ERROR] Failed to warp {file_path.name}: {e}")

    print(
        f"\nExecution complete. Successfully written {warped_count} warped GeoTIFF files inside {data_dir}."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Warp HyP3 GeoTIFF products to a common bounding box and EPSG projection."
    )
    parser.add_argument(
        "work_dir",
        type=str,
        help="Path to the working directory containing HyP3 subdirectories.",
    )
    parser.add_argument(
        "bBoxAOI",
        type=float,
        nargs=4,
        metavar=("X1", "Y1", "X2", "Y2"),
        help="Bounding box coordinates separated by spaces (e.g. minX minY maxX maxY or x1 y1 x2 y2).",
    )
    parser.add_argument(
        "epsgAOI",
        type=str,
        help="Target EPSG code (e.g., 9265, 32719, or EPSG:9265).",
    )
    parser.add_argument(
        "--keys",
        nargs="+",
        default=None,
        help="Optional custom file suffixes to target for warping (e.g., _unw_phase.tif _corr.tif).",
    )

    args = parser.parse_args()

    keys_tuple = (
        tuple(args.keys) if args.keys else DEFAULT_keys
    )

    warp_hyp3_products_to_common_overlap(
        data_dir=args.work_dir,
        overlap=args.bBoxAOI,
        epsgAOI=args.epsgAOI,
        keys=keys_tuple,
    )


if __name__ == "__main__":
    main()