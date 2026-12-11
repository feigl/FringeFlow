import argparse
from pathlib import Path
from typing import List, Optional, Tuple, Union

from osgeo import gdal
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
import numpy as np
import rasterio
from rasterio.plot import plotting_extent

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
)

from pathlib import Path
from typing import Union
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from rasterio.plot import plotting_extent


def plot_geotiff_to_pdf(input_tif: Union[str, Path], dpi: int = 600) -> Path:
    """Plot a single GeoTIFF raster with map coordinates and save as a high-resolution PDF.

    Parameters
    ----------
    input_tif : Union[str, Path]
        Path to the input GeoTIFF file.
    dpi : int, optional
        Resolution for the exported PDF file in dots per inch, by default 600.

    Returns
    -------
    Path
        Path to the saved output PDF file.
    """
    input_path = Path(input_tif).resolve()

    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    # Auto-generate output PDF path using the same filename stem
    pdf_out_path = input_path.with_suffix(".pdf")

    with rasterio.open(input_path) as src:
        # Read the first band and handle masked/nodata values
        data = src.read(1, masked=True)

        # Extract spatial extent [xmin, xmax, ymin, ymax]
        extent = plotting_extent(src)

        # Extract metadata for subtitle
        crs_info = (
            f"EPSG:{src.crs.to_epsg()}"
            if src.crs and src.crs.to_epsg()
            else (src.crs.to_string() if src.crs else "Unknown SRS")
        )
        units = src.crs.linear_units if src.crs else "Unknown units"
        resolution = (
            f"{abs(src.transform.a):.2f} x {abs(src.transform.e):.2f}"
        )
        dimensions = f"{src.width} x {src.height} px"

        # Construct subtitle string
        subtitle_text = (
            f"CRS: {crs_info} | Units: {units} | "
            f"Res: {resolution} | Dim: {dimensions} | Bands: {src.count}"
        )

        # Determine dynamic color scale limits ignoring nodata
        valid_vals = data.compressed()
        if len(valid_vals) > 0:
            vmin, vmax = np.nanpercentile(valid_vals, [2, 98])
        else:
            vmin, vmax = None, None

        # Setup figure and axis
        fig, ax = plt.subplots(figsize=(10, 8))

        im = ax.imshow(
            data,
            extent=extent,
            cmap="viridis",
            vmin=vmin,
            vmax=vmax,
            origin="upper",
        )

        # Labels and Title
        ax.set_title(
            input_path.name, fontsize=11, fontweight="bold", pad=14
        )
        ax.text(
            0.5,
            1.01,
            subtitle_text,
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=8.5,
            color="#333333",
            style="italic",
        )

        ax.set_xlabel(f"Easting / X ({units})", fontsize=9)
        ax.set_ylabel(f"Northing / Y ({units})", fontsize=9)

        # Prevent scientific notation on coordinate tick labels
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.tick_params(axis="x", rotation=30, labelsize=8)
        ax.tick_params(axis="y", labelsize=8)

        # Add colorbar
        cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        cbar.ax.tick_params(labelsize=8)
        cbar.set_label("Raster Value", fontsize=8.5)

        # Save output PDF at 600 DPI
        plt.savefig(
            pdf_out_path, format="pdf", dpi=dpi, bbox_inches="tight"
        )
        plt.close(fig)

    print(f"[SUCCESS] Exported PDF map: {pdf_out_path} ({dpi} DPI)")
    return pdf_out_path

def generate_qa_pdf(
    src_file: Path,
    dst_file: Path,
    pdf_out_path: Path,
    dpi: int = 600,
    title_suffix: str = "Warp Comparison",
) -> None:
    """Generate a high-resolution side-by-side comparison map PDF of input and warped GeoTIFFs.

    Plots rasters in real spatial coordinates with matching color scales.
    """
    try:
        with rasterio.open(src_file) as src, rasterio.open(dst_file) as dst:
            src_data = src.read(1, masked=True)
            dst_data = dst.read(1, masked=True)

            src_ext = plotting_extent(src)
            dst_ext = plotting_extent(dst)

            # Determine common color limits ignoring masked nodata values
            valid_vals = np.concatenate(
                [src_data.compressed(), dst_data.compressed()]
            )
            if len(valid_vals) > 0:
                vmin, vmax = np.nanpercentile(valid_vals, [2, 98])
            else:
                vmin, vmax = None, None

            fig = plt.figure(figsize=(14, 6))
            gs = GridSpec(1, 2, figure=fig, wspace=0.25)

            # --- Left Panel: Input Raster ---
            ax1 = fig.add_subplot(gs[0, 0])
            im1 = ax1.imshow(
                src_data,
                extent=src_ext,
                cmap="viridis",
                vmin=vmin,
                vmax=vmax,
                origin="upper",
            )
            ax1.set_title(f"Input: {src_file.name}", fontsize=9, pad=8)
            ax1.set_xlabel("Easting / Longitude")
            ax1.set_ylabel("Northing / Latitude")
            ax1.ticklabel_format(useOffset=False, style="plain")
            ax1.tick_params(axis="x", rotation=30)
            fig.colorbar(im1, ax=ax1, fraction=0.046, pad=0.04, label="Value")

            # --- Right Panel: Output Warped Raster ---
            ax2 = fig.add_subplot(gs[0, 1])
            im2 = ax2.imshow(
                dst_data,
                extent=dst_ext,
                cmap="viridis",
                vmin=vmin,
                vmax=vmax,
                origin="upper",
            )
            ax2.set_title(f"Warped (EPSG Target): {dst_file.name}", fontsize=9, pad=8)
            ax2.set_xlabel("Easting / Longitude")
            ax2.ticklabel_format(useOffset=False, style="plain")
            ax2.tick_params(axis="x", rotation=30)
            fig.colorbar(im2, ax=ax2, fraction=0.046, pad=0.04, label="Value")

            fig.suptitle(
                f"{title_suffix}: {src_file.stem}", fontsize=12, fontweight="bold", y=0.98
            )

            # Save PDF at requested DPI
            pdf_out_path.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(pdf_out_path, format="pdf", dpi=dpi, bbox_inches="tight")
            plt.close(fig)
            print(f"    [PDF QA] Written: {pdf_out_path.name} ({dpi} DPI)")

    except Exception as e:
        print(f"    [WARNING] Failed to generate PDF QA map for {src_file.name}: {e}")


# def warp_hyp3_products_to_common_overlap(
#     data_dir: Union[str, Path],
#     overlap: List[float],
#     epsgAOI: Union[int, str],
#     keys: Optional[Tuple[str, ...]] = None,
#     generate_pdf: bool = False,
#     pdf_dpi: int = 600,
# ) -> None:
#     """Warp geocoded HyP3 GeoTIFF rasters to common spatial extent and target SRS.

#     Reads inputs through symbolic links, writes output *_warped.tif files locally
#     inside data_dir, and optionally generates side-by-side comparison PDFs.
#     """
#     data_dir = Path(data_dir).resolve()
#     NODATA_VALUE = 0

#     if keys is None:
#         keys = DEFAULT_keys

#     if len(overlap) != 4:
#         raise ValueError("overlap / bBoxAOI must contain exactly 4 numbers.")

#     x_coords = [float(overlap[0]), float(overlap[2])]
#     y_coords = [float(overlap[1]), float(overlap[3])]
#     xmin, xmax = min(x_coords), max(x_coords)
#     ymin, ymax = min(y_coords), max(y_coords)

#     if xmin == xmax or ymin == ymax:
#         raise ValueError(
#             f"Invalid bounding box area: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
#         )

#     output_bounds = (xmin, ymin, xmax, ymax)
#     epsg_clean = str(epsgAOI).replace("EPSG:", "").strip()
#     target_srs = f"EPSG:{epsg_clean}"

#     matched_files = []

#     for entry in data_dir.iterdir():
#         if not entry.is_dir():
#             continue

#         for file_path in entry.rglob("*.tif"):
#             filename = file_path.name
#             if (
#                 "_rdr" in filename
#                 or "_warped" in filename
#                 or "_clipped" in filename
#             ):
#                 continue

#             if filename.endswith(keys):
#                 matched_files.append(file_path)

#     if not matched_files:
#         print(f"[WARNING] No un-warped HyP3 rasters found in {data_dir}")
#         return

#     print(f"Computed outputBounds (minX, minY, maxX, maxY): {output_bounds}")
#     print(
#         f"Warping {len(matched_files)} GeoTIFF rasters to target SRS {target_srs}..."
#     )

#     warped_count = 0
#     for file_path in matched_files:
#         src_real_path = file_path.resolve()

#         try:
#             rel_subpath = file_path.relative_to(data_dir)
#             local_target_dir = data_dir / rel_subpath.parent.name
#         except ValueError:
#             local_target_dir = data_dir / file_path.parent.name

#         local_target_dir.mkdir(parents=True, exist_ok=True)

#         dst_file = local_target_dir / f"{file_path.stem}_warped{file_path.suffix}"

#         if "_wrapped_phase.tif" in file_path.name:
#             # decompose wrapped phase [radians] into real and imaginary components
#             ds = gdal.Open(str(src_real_path))
#             band = ds.GetRasterBand(1)
#             data = band.ReadAsArray()
#             realDataIn = np.cos(data)
#             imagDataIn = np.sin(data)

#             # warp real and imaginary components to target SRS separately as numpy arrays
#             realDataOut = gdal.Warp("", realDataIn, dstSRS=target_srs, outputBounds=output_bounds, srcNodata=NODATA_VALUE, dstNodata=NODATA_VALUE, resampleAlg="bilinear")
#             imagDataOut = gdal.Warp("", imagDataIn, dstSRS=target_srs, outputBounds=output_bounds, srcNodata=NODATA_VALUE, dstNodata=NODATA_VALUE, resampleAlg="bilinear")

#             # compute wrapped phase from real and imaginary components using atan2
#             wrapped_phase = np.arctan2(imagDataOut, realDataOut)

#             # Write wrapped warped phase to a GeoTIFF file named dst_file
#             driver = gdal.GetDriverByName("GTiff")
#             wrapped_ds = driver.Create(str(dst_file), ds.RasterXSize, ds.RasterYSize, 1, band.DataType)
#             wrapped_ds.SetGeoTransform(ds.GetGeoTransform())
#             wrapped_ds.SetProjection(ds.GetProjection())
#             wrapped_ds.GetRasterBand(1).WriteArray(wrapped_phase)
#             wrapped_ds = None
#             ds = None
#         else:
#             res = gdal.Warp(str(dst_file),str(src_real_path),dstSRS=target_srs, outputBounds=output_bounds, srcNodata=NODATA_VALUE, dstNodata=NODATA_VALUE, resampleAlg="bilinear", )
        
#         warped_count += 1
#         print(f"  [SUCCESS] {file_path.name} -> {dst_file.name}")

#         # Generate side-by-side QA PDF if requested
#         if generate_pdf:
#             # Match output stem: S1_..._conncomp_warped.pdf
#             #pdf_out_path = dst_file.with_suffix(".pdf")
#             # generate_qa_pdf(
#             #     src_file=src_real_path,
#             #     dst_file=dst_file,
#             #     pdf_out_path=pdf_out_path,
#             #     dpi=pdf_dpi,    
#             #     )
#             plot_geotiff_to_pdf(input_tif=src_real_path)
#             plot_geotiff_to_pdf(input_tif=dst_file)

#     print(
#         f"\nExecution complete. Successfully wrote {warped_count} warped GeoTIFF files inside {data_dir}."
#     )


import argparse
from pathlib import Path
import tempfile
from typing import List, Optional, Tuple, Union

from osgeo import gdal
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
import numpy as np
import rasterio
from rasterio.plot import plotting_extent

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

# Default geocoded HyP3 product suffixes required by MintPy
DEFAULT_TARGET_KEYS = (
    "_water_mask.tif",
    "_corr.tif",
    "_unw_phase.tif",
    "_dem.tif",
    "_lv_theta.tif",
    "_lv_phi.tif",
    "_wrapped_phase.tif",
    "_conncomp.tif",
)


def generate_qa_pdf(
    src_file: Path,
    dst_file: Path,
    pdf_out_path: Path,
    dpi: int = 600,
    title_suffix: str = "Warp Comparison",
) -> None:
    """Generate a high-resolution side-by-side comparison map PDF of input and warped GeoTIFFs."""
    try:
        with rasterio.open(src_file) as src, rasterio.open(dst_file) as dst:
            src_data = src.read(1, masked=True)
            dst_data = dst.read(1, masked=True)

            src_ext = plotting_extent(src)
            dst_ext = plotting_extent(dst)

            valid_vals = np.concatenate(
                [src_data.compressed(), dst_data.compressed()]
            )
            if len(valid_vals) > 0:
                vmin, vmax = np.nanpercentile(valid_vals, [2, 98])
            else:
                vmin, vmax = None, None

            fig = plt.figure(figsize=(14, 6))
            gs = GridSpec(1, 2, figure=fig, wspace=0.25)

            # --- Left Panel: Input Raster ---
            ax1 = fig.add_subplot(gs[0, 0])
            im1 = ax1.imshow(
                src_data,
                extent=src_ext,
                cmap="viridis",
                vmin=vmin,
                vmax=vmax,
                origin="upper",
            )
            ax1.set_title(f"Input: {src_file.name}", fontsize=9, pad=8)
            ax1.set_xlabel("Easting / Longitude")
            ax1.set_ylabel("Northing / Latitude")
            ax1.ticklabel_format(useOffset=False, style="plain")
            ax1.tick_params(axis="x", rotation=30)
            fig.colorbar(im1, ax=ax1, fraction=0.046, pad=0.04, label="Value")

            # --- Right Panel: Output Warped Raster ---
            ax2 = fig.add_subplot(gs[0, 1])
            im2 = ax2.imshow(
                dst_data,
                extent=dst_ext,
                cmap="viridis",
                vmin=vmin,
                vmax=vmax,
                origin="upper",
            )
            ax2.set_title(f"Warped (EPSG Target): {dst_file.name}", fontsize=9, pad=8)
            ax2.set_xlabel("Easting / Longitude")
            ax2.ticklabel_format(useOffset=False, style="plain")
            ax2.tick_params(axis="x", rotation=30)
            fig.colorbar(im2, ax=ax2, fraction=0.046, pad=0.04, label="Value")

            fig.suptitle(
                f"{title_suffix}: {src_file.stem}", fontsize=12, fontweight="bold", y=0.98
            )

            pdf_out_path.parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(pdf_out_path, format="pdf", dpi=dpi, bbox_inches="tight")
            plt.close(fig)
            print(f"    [PDF QA] Written: {pdf_out_path.name} ({dpi} DPI)")

    except Exception as e:
        print(f"    [WARNING] Failed to generate PDF QA map for {src_file.name}: {e}")


def warp_wrapped_phase_trig(
    src_real_path: Path,
    dst_file: Path,
    target_srs: str,
    output_bounds: Tuple[float, float, float, float],
    nodata_val: float = 0.0,
) -> None:
    """Warp wrapped phase using trigonometric decomposition (cos/sin) in temporary storage."""
    with rasterio.open(src_real_path) as src:
        phase = src.read(1)
        profile = src.profile.copy()
        mask = (phase == nodata_val) | np.isnan(phase)

        cos_phase = np.cos(phase)
        sin_phase = np.sin(phase)
        cos_phase[mask] = 0.0
        sin_phase[mask] = 0.0

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        cos_src = tmp_path / "cos_src.tif"
        sin_src = tmp_path / "sin_src.tif"
        cos_dst = tmp_path / "cos_dst.tif"
        sin_dst = tmp_path / "sin_dst.tif"

        profile.update(dtype=rasterio.float32, nodata=0.0, count=1)
        with rasterio.open(cos_src, "w", **profile) as dst:
            dst.write(cos_phase.astype(np.float32), 1)
        with rasterio.open(sin_src, "w", **profile) as dst:
            dst.write(sin_phase.astype(np.float32), 1)

        # Warp both cos and sin components directly using file paths
        gdal.Warp(
            str(cos_dst),
            str(cos_src),
            dstSRS=target_srs,
            outputBounds=output_bounds,
            srcNodata=0.0,
            dstNodata=0.0,
            resampleAlg="bilinear",
        )
        gdal.Warp(
            str(sin_dst),
            str(sin_src),
            dstSRS=target_srs,
            outputBounds=output_bounds,
            srcNodata=0.0,
            dstNodata=0.0,
            resampleAlg="bilinear",
        )

        with rasterio.open(cos_dst) as cos_in, rasterio.open(sin_dst) as sin_in:
            c_data = cos_in.read(1)
            s_data = sin_in.read(1)
            out_prof = cos_in.profile.copy()

            warped_phase = np.arctan2(s_data, cThe `TypeError: object of wrong GDALDatasetShadow` occurs because `gdal.Warp("", realDataIn, ...)` is receiving `realDataIn` as a Python `pathlib.Path` object (or an unsupported data type) rather than a string path (`str`) or an opened `gdal.Dataset` object.

When `destNameOrDestDS` is an in-memory output (`""`), GDAL's C++ bindings expect `srcDSTab` (the input) to be strictly a string file path or a valid GDAL dataset object.

Here is the refactored `warp_hyp3_products_to_common_overlap` function and script that resolves this type error by converting paths using `str()` and properly executing in-memory warping for phase files or standard warping for regular rasters.

---

### Refactored Code

```python
import argparse
from pathlib import Path
from typing import List, Optional, Tuple, Union

from osgeo import gdal
import numpy as np

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

DEFAULT_TARGET_KEYS = (
    "_water_mask.tif",
    "_corr.tif",
    "_unw_phase.tif",
    "_dem.tif",
    "_lv_theta.tif",
    "_lv_phi.tif",
    "_wrapped_phase.tif",
    "_conncomp.tif",
)


def warp_hyp3_products_to_common_overlap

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
        help="Bounding box coordinates separated by spaces (e.g. minX minY maxX maxY).",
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
        help="Optional custom file suffixes to target for warping.",
    )
    parser.add_argument(
        "--pdf",
        action="store_true",
        help="Generate side-by-side QA map PDF for each warped image with matching stem.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="DPI resolution for exported PDF maps (default: 600).",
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
        generate_pdf=args.pdf,
        pdf_dpi=args.dpi,
    )


if __name__ == "__main__":
    main()