import argparse
from pathlib import Path
import sys
from typing import List, Optional, Union
from osgeo import gdal
import numpy as np

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

import matplotlib.pyplot as plt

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



from pathlib import Path
from typing import Optional, Tuple

from osgeo import gdal, osr
import matplotlib.pyplot as plt
import numpy as np

def extract_spatial_metadata(ds: gdal.Dataset) -> Tuple[str, str, str]:
    """Extract spatial reference metadata, units, and axis labels from dataset SRS."""
    proj_wkt = ds.GetProjection()
    srs = osr.SpatialReference()

    epsg_str = "Unprojected / Local"
    unit_name = "units"
    is_projected = False

    if proj_wkt and srs.ImportFromWkt(proj_wkt) == 0:
        if srs.IsProjected():
            is_projected = True
            unit_name = srs.GetLinearUnitsName() or "m"
            epsg_code = srs.GetAuthorityCode(None)
            epsg_str = f"EPSG:{epsg_code}" if epsg_code else "Projected SRS"
        elif srs.IsGeographic():
            unit_name = srs.GetAngularUnitName() or "deg"
            epsg_code = srs.GetAuthorityCode(None)
            epsg_str = f"EPSG:{epsg_code}" if epsg_code else "Geographic SRS"

    if is_projected:
        x_label = f"Easting ({unit_name})"
        y_label = f"Northing ({unit_name})"
    else:
        x_label = f"Longitude ({unit_name})"
        y_label = f"Latitude ({unit_name})"

    gt = ds.GetGeoTransform()
    res_x = abs(gt[1])
    res_y = abs(gt[5])
    band = ds.GetRasterBand(1)
    dtype_name = gdal.GetDataTypeName(band.DataType)
    nx, ny = ds.RasterXSize, ds.RasterYSize

    subtitle = (
        f"SRS: {epsg_str}  |  Res: {res_x:.2f} × {res_y:.2f} {unit_name}  |  "
        f"Dim: {nx}×{ny} px  |  Dtype: {dtype_name}"
    )

    return x_label, y_label, subtitle

def get_gdal_extent(ds: gdal.Dataset) -> Tuple[float, float, float, float]:
    """Calculate matplotlib image extent [xmin, xmax, ymin, ymax] from GDAL GeoTransform."""
    gt = ds.GetGeoTransform()
    nx, ny = ds.RasterXSize, ds.RasterYSize

    xmin = gt[0]
    xmax = gt[0] + (nx * gt[1]) + (ny * gt[2])
    ymin = gt[3] + (nx * gt[4]) + (ny * gt[5])
    ymax = gt[3]

    return (xmin, xmax, min(ymin, ymax), max(ymin, ymax))


def get_spatial_metadata_labels(ds: gdal.Dataset) -> Tuple[str, str, str]:
    """Extract axis labels and metadata summary string from dataset SRS and GeoTransform."""
    proj_wkt = ds.GetProjection()
    srs = osr.SpatialReference()
    
    epsg_str = "Unknown EPSG"
    unit_name = "units"
    is_projected = False

    if proj_wkt and srs.ImportFromWkt(proj_wkt) == 0:
        if srs.IsProjected():
            is_projected = True
            unit_name = srs.GetLinearUnitName() or "m"
            epsg_code = srs.GetAuthorityCode(None)
            epsg_str = f"EPSG:{epsg_code}" if epsg_code else "Projected SRS"
        elif srs.IsGeographic():
            unit_name = srs.GetAngularUnitName() or "deg"
            epsg_code = srs.GetAuthorityCode(None)
            epsg_str = f"EPSG:{epsg_code}" if epsg_code else "Geographic SRS"

    # Set dynamic axis labels based on SRS coordinate definitions
    if is_projected:
        x_label = f"Easting ({unit_name})"
        y_label = f"Northing ({unit_name})"
    else:
        x_label = f"Longitude ({unit_name})"
        y_label = f"Latitude ({unit_name})"

    # Extract pixel resolution and band data type metadata
    gt = ds.GetGeoTransform()
    res_x = abs(gt[1])
    res_y = abs(gt[5])
    band = ds.GetRasterBand(1)
    dtype_name = gdal.GetDataTypeName(band.GetDataType())
    nx, ny = ds.RasterXSize, ds.RasterYSize

    # Construct formatted subtitle string
    subtitle = (
        f"SRS: {epsg_str}  |  Res: {res_x:.2f} × {res_y:.2f} {unit_name}  |  "
        f"Dim: {nx}×{ny} px  |  Dtype: {dtype_name}"
    )

    return x_label, y_label, subtitle

def export_tif_to_pdf_map(
    tif_path: Union[str, Path],
    pdf_path: Optional[Union[str, Path]] = None,
    pdf_out_path: Optional[Union[str, Path]] = None,
    dpi: int = 600,
    cmap: str = "viridis",
) -> Path:
    """Read GeoTIFF, extract spatial metadata/coordinates, and plot to a high-resolution PDF.

    Parameters
    ----------
    tif_path : Union[str, Path]
        Path to input GeoTIFF file.
    pdf_path : Optional[Union[str, Path]], optional
        Path to output PDF file. If None, derives filename as `<tif_stem>_QA.pdf`.
    dpi : int, optional
        Resolution for saved PDF output, by default 600.
    cmap : str, optional
        Matplotlib colormap name, by default "viridis".

    Returns
    -------
    Path
        Path to the output PDF file.
    """
    tif_file = Path(tif_path).resolve()
    
    # Auto-generate PDF output path derived from input filename if not supplied
    if pdf_out_path is None:
        out_pdf = tif_file.parent / f"{tif_file.stem}.pdf"
    else:
        out_pdf = Path(pdf_out_path).resolve()

    ds = gdal.Open(str(tif_file))
    if ds is None:
        raise FileNotFoundError(f"GDAL could not open file: {tif_file}")

    try:
        band = ds.GetRasterBand(1)
        data = band.ReadAsArray().astype(np.float32)

        # Apply NoData and NaN/Inf masks
        nodata = band.GetNoDataValue()
        if nodata is not None:
            data = np.ma.masked_equal(data, nodata)
        data = np.ma.masked_invalid(data)

        # Extract spatial extent coordinates and SRS metadata labels
        extent = get_gdal_extent(ds)
        x_label, y_label, subtitle_str = extract_spatial_metadata(ds)

        # 2nd–98th percentile color scaling to handle outliers
        compressed = data.compressed()
        if len(compressed) > 0:
            vmin, vmax = np.nanpercentile(compressed, [2, 98])
        else:
            vmin, vmax = None, None

        # Build figure
        fig, ax = plt.subplots(figsize=(8, 7.5))
        im = ax.imshow(
            data,
            extent=extent,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            origin="upper",
        )

        # Set title, metadata subtitle, and dynamic coordinate axis labels
        ax.set_title(f"GeoTIFF QA Map: {tif_file.name}", fontsize=10, fontweight="bold", pad=14)
        ax.text(
            0.5,
            1.02,
            subtitle_str,
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=7.5,
            color="#333333",
        )
        ax.set_xlabel(x_label, fontsize=9)
        ax.set_ylabel(y_label, fontsize=9)
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.tick_params(axis="x", rotation=30)

        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Value")

        # Save PDF output
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(out_pdf, format="pdf", dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        
        print(f"[SUCCESS] Exported {dpi} DPI PDF: {out_pdf}")
        return out_pdf

    finally:
        ds = None  # Release GDAL handle


# def generate_single_qa_pdf(
#     tif_path: Path,
#     pdf_out_path: Path,
#     title_prefix: str = "Raster QA",
#     dpi: int = 600,
# ) -> None:
#     """Generate a high-resolution 600 DPI standalone PDF map for a GeoTIFF using GDAL and Matplotlib.

#     Dynamically sets axis labels and populates spatial metadata into the plot subtitle.
#     """
#     try:
#         ds = gdal.Open(str(tif_path.resolve()))
#         if ds is None:
#             raise FileNotFoundError(f"Unable to open raster with GDAL: {tif_path}")

#         band = ds.GetRasterBand(1)
#         data = band.ReadAsArray().astype(np.float32)

#         # Apply NoData and NaN masks
#         nodata = band.GetNoDataValue()
#         if nodata is not None:
#             data = np.ma.masked_equal(data, nodata)
#         data = np.ma.masked_invalid(data)

#         # Extract extent and dynamic metadata labels
#         extent = get_gdal_extent(ds)
#         x_label, y_label, subtitle_str = get_spatial_metadata_labels(ds)

#         # Calculate percentile-based color scaling
#         compressed = data.compressed()
#         if len(compressed) > 0:
#             vmin, vmax = np.nanpercentile(compressed, [2, 98])
#         else:
#             vmin, vmax = None, None

#         # Build Matplotlib figure
#         fig, ax = plt.subplots(figsize=(8, 7.5))
#         im = ax.imshow(
#             data,
#             extent=extent,
#             cmap="viridis",
#             vmin=vmin,
#             vmax=vmax,
#             origin="upper",
#         )

#         # Apply dynamic titles and metadata labels
#         ax.set_title(f"{title_prefix}: {tif_path.name}", fontsize=10, fontweight="bold", pad=14)
#         ax.text(
#             0.5,
#             1.02,
#             subtitle_str,
#             transform=ax.transAxes,
#             ha="center",
#             va="bottom",
#             fontsize=7.5,
#             color="#333333",
#         )
#         ax.set_xlabel(x_label, fontsize=9)
#         ax.set_ylabel(y_label, fontsize=9)
#         ax.ticklabel_format(useOffset=False, style="plain")
#         ax.tick_params(axis="x", rotation=30)
        
#         fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Value")

#         pdf_out_path.parent.mkdir(parents=True, exist_ok=True)
#         plt.savefig(pdf_out_path, format="pdf", dpi=dpi, bbox_inches="tight")
#         plt.close(fig)
#         ds = None
#         print(f"    [PDF QA] Written: {pdf_out_path.name} ({dpi} DPI)")

#     except Exception as e:
#         print(f"    [WARNING] Failed to generate PDF for {tif_path.name}: {e}")
        
def warp_hyp3_products_to_common_overlap(
    data_dir: Union[str, Path],
    overlap: List[float],
    epsgAOI: Union[int, str],
    keys: Optional[tuple] = None,
    make_pdf: bool = False,
    pdf_dpi: int = 600,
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

            if make_pdf:
                # replace tif with pdf for both input and output rasters    
                src_pdf_path = local_target_dir / f"{file_path.stem}_input.pdf"
                dst_pdf_path = local_target_dir / f"{dst_file.stem}_warped.pdf"
                export_tif_to_pdf_map(tif_path=src_real_path_str, pdf_out_path=None, dpi=pdf_dpi, )
                export_tif_to_pdf_map(tif_path=dst_file_str,      pdf_out_path=None, dpi=pdf_dpi, )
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

    parser.add_argument(
        "--pdf",
        action="store_true",
        help="Generate 600 DPI PDF QA maps comparing input vs warped rasters",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="DPI resolution for QA PDFs (default: 600)",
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
        make_pdf=args.pdf,
        pdf_dpi=args.dpi,
    )


if __name__ == "__main__":
    main()