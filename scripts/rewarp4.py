import argparse
from pathlib import Path
import sys
from typing import List, Optional, Union
from osgeo import gdal
import numpy as np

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
        src_path = file_path.resolve()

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

        # Resolve symlink to absolute path
        src_real_path_str = str(file_path.resolve())
        dst_file_str = str(dst_file)

        success = False

        if "_wrapped_phase" in file_path.name:
            # warp_wrapped_phase_in_memory returns a boolean (True / False)
            success = warp_wrapped_phase_in_memory(
                src_path=src_real_path_str,
                dst_path=dst_file_str,
                target_srs=target_srs,
                output_bounds=output_bounds,
                nodata_val=NODATA_VALUE,
            )
        else:
            try:
                # Direct GDAL Warp for standard rasters
                gdal.Warp(
                    dst_file_str,
                    src_real_path_str,
                    dstSRS=target_srs,
                    outputBounds=output_bounds,
                    srcNodata=NODATA_VALUE,
                    dstNodata=NODATA_VALUE,
                    resampleAlg="bilinear",
                )
                success = True
            except Exception as err:
                print(f"  [ERROR] Standard warp failed for {file_path.name}: {err}")
                success = False

        # Unified success evaluation & reporting
        if success:
            warped_count += 1
            print(f"  [SUCCESS] {file_path.name} -> {dst_file.name}")
        else:
            print(f"  [SKIPPED/FAILED] Could not process {file_path.name}")

def warp_wrapped_phase_in_memory(
    src_path: Union[str, Path],
    dst_path: Union[str, Path],
    target_srs: str,
    output_bounds: Tuple[float, float, float, float],
    nodata_val: float = -9999.0,
) -> bool:
    """Warp wrapped phase in-memory using trigonometric decomposition (cos/sin),

    applying an explicit nodata value throughout processing.

    Parameters
    ----------
    src_path : Union[str, Path]
        Path to input wrapped phase GeoTIFF (radians).
    dst_path : Union[str, Path]
        Path to output warped GeoTIFF file.
    target_srs : str
        Target SRS (e.g., 'EPSG:9265' or 'EPSG:32719').
    output_bounds : Tuple[float, float, float, float]
        Bounding box (minX, minY, maxX, maxY).
    nodata_val : float, optional
        Explicit NoData value to evaluate and apply, by default -9999.0.

    Returns
    -------
    bool
        True if warping completed successfully, False otherwise.
    """
    src_str = str(Path(src_path).resolve())
    dst_str = str(Path(dst_path).resolve())

    try:
        orig_ds = gdal.Open(src_str)
        if orig_ds is None:
            raise FileNotFoundError(f"Could not open input file: {src_str}")

        geotransform = orig_ds.GetGeoTransform()
        projection = orig_ds.GetProjection()

        band = orig_ds.GetRasterBand(1)
        phase = band.ReadAsArray()
        ny, nx = phase.shape

        # Detect source nodata value set in dataset metadata if present
        ds_nodata = band.GetNoDataValue()
        if ds_nodata is not None:
            effective_nodata = float(ds_nodata)
        else:
            effective_nodata = float(nodata_val)

        # 1. Create input valid mask based on explicit nodata value & NaN/Inf checks
        valid_mask = (
            (phase != effective_nodata)
            & ~np.isnan(phase)
            & ~np.isinf(phase)
        )

        # 2. Decompose into continuous trigonometric components
        cos_phase = np.full((ny, nx), effective_nodata, dtype=np.float32)
        sin_phase = np.full((ny, nx), effective_nodata, dtype=np.float32)

        cos_phase[valid_mask] = np.cos(phase[valid_mask])
        sin_phase[valid_mask] = np.sin(phase[valid_mask])

        # 3. Create In-Memory Datasets (MEM driver)
        driver = gdal.GetDriverByName("MEM")

        cos_ds = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        cos_ds.SetGeoTransform(geotransform)
        cos_ds.SetProjection(projection)
        cos_band = cos_ds.GetRasterBand(1)
        cos_band.WriteArray(cos_phase)
        cos_band.SetNoDataValue(effective_nodata)

        sin_ds = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        sin_ds.SetGeoTransform(geotransform)
        sin_ds.SetProjection(projection)
        sin_band = sin_ds.GetRasterBand(1)
        sin_band.WriteArray(sin_phase)
        sin_band.SetNoDataValue(effective_nodata)

        # 4. Perform In-Memory GDAL Warps applying explicit nodata_val
        warp_opts = gdal.WarpOptions(
            format="MEM",
            dstSRS=target_srs,
            outputBounds=output_bounds,
            srcNodata=effective_nodata,
            dstNodata=effective_nodata,
            resampleAlg="bilinear",
        )

        warped_cos_ds = gdal.Warp("", cos_ds, options=warp_opts)
        warped_sin_ds = gdal.Warp("", sin_ds, options=warp_opts)

        # 5. Extract warped arrays
        warped_cos = warped_cos_ds.GetRasterBand(1).ReadAsArray()
        warped_sin = warped_sin_ds.GetRasterBand(1).ReadAsArray()

        # Build output valid mask
        out_valid_mask = (
            (warped_cos != effective_nodata)
            & (warped_sin != effective_nodata)
            & ~np.isnan(warped_cos)
            & ~np.isnan(warped_sin)
        )

        # 6. Reconstruct wrapped phase [-pi, pi]
        warped_phase = np.full(
            warped_cos.shape, effective_nodata, dtype=np.float32
        )
        warped_phase[out_valid_mask] = np.arctan2(
            warped_sin[out_valid_mask], warped_cos[out_valid_mask]
        )

        # 7. Write output to GTiff
        gtiff_driver = gdal.GetDriverByName("GTiff")
        out_ds = gtiff_driver.Create(
            dst_str,
            warped_cos_ds.RasterXSize,
            warped_cos_ds.RasterYSize,
            1,
            gdal.GDT_Float32,
            options=["COMPRESS=LZW"],
        )
        out_ds.SetGeoTransform(warped_cos_ds.GetGeoTransform())
        out_ds.SetProjection(warped_cos_ds.GetProjection())

        out_band = out_ds.GetRasterBand(1)
        out_band.WriteArray(warped_phase)
        out_band.SetNoDataValue(effective_nodata)
        out_ds.FlushCache()

        # Clean up C++ dataset handles
        orig_ds = cos_ds = sin_ds = warped_cos_ds = warped_sin_ds = (
            out_ds
        ) = None
        return True

    except Exception as e:
        print(f"  [ERROR] Phase warping failed for {src_str}: {e}")
        return False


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