#!/usr/bin/env python3
import argparse
from pathlib import Path
from typing import Optional, Union

import matplotlib.pyplot as plt
import numpy as np
from osgeo import gdal, osr

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()


def extractSpatialMetadata(tifFile: str):
    """Extract spatial metadata, EPSG/SRS, units, resolution, and coordinate bounding box."""
    ds = gdal.Open(tifFile)
    projWkt = ds.GetProjection()
    srs = osr.SpatialReference()

    epsgStr = "Unprojected / Local"
    unitName = "units"
    isProjected = False

    if projWkt and srs.ImportFromWkt(projWkt) == 0:
        if srs.IsProjected():
            isProjected = True
            unitName = srs.GetLinearUnitsName() or "m"
            epsgCode = srs.GetAuthorityCode(None)
            epsgStr = f"EPSG:{epsgCode}" if epsgCode else "Projected SRS"
        elif srs.IsGeographic():
            unitName = srs.GetAngularUnitsName() or "deg"
            epsgCode = srs.GetAuthorityCode(None)
            epsgStr = f"EPSG:{epsgCode}" if epsgCode else "Geographic SRS"

    xLabel = f"Easting ({unitName})" if isProjected else f"Longitude ({unitName})"
    yLabel = f"Northing ({unitName})" if isProjected else f"Latitude ({unitName})"

    gt = ds.GetGeoTransform()
    resX, resY = abs(gt[1]), abs(gt[5])
    band = ds.GetRasterBand(1)
    dtypeName = gdal.GetDataTypeName(band.DataType)
    nx, ny = ds.RasterXSize, ds.RasterYSize

    x1 = gt[0]
    x2 = gt[0] + (nx * gt[1]) + (ny * gt[2])
    y1 = gt[3] + (nx * gt[4]) + (ny * gt[5])
    y2 = gt[3]

    wesn = (min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2))
    subtitle = (
        f"SRS: {epsgStr}  |  Res: {resX:.2f} × {resY:.2f} {unitName}  |  "
        f"Dim: {nx}×{ny} px  |  Dtype: {dtypeName}"
    )

    return xLabel, yLabel, subtitle, epsgStr, nx, ny, resX, resY, wesn


def exportTifToPdfMap(
    tifPath: Union[str, Path],
    pdfOutPath: Optional[Union[str, Path]] = None,
    dpi: int = 600,
    cmap: str = "viridis",
    vmin: Optional[float] = None,
    vmax: Optional[float] = None,
) -> Path:
    """Read GeoTIFF, extract spatial metadata/coordinates, and plot to a high-resolution PDF."""
    tifFile = Path(tifPath).resolve()

    if pdfOutPath is None:
        outPdf = tifFile.parent / f"{tifFile.stem}.pdf"
    else:
        outPdf = Path(pdfOutPath).resolve()

    ds = gdal.Open(str(tifFile))
    if ds is None:
        raise FileNotFoundError(f"GDAL could not open file: {tifFile}")

    try:
        band = ds.GetRasterBand(1)
        data = band.ReadAsArray().astype(np.float32)

        nodata = band.GetNoDataValue()
        if nodata is not None:
            data = np.ma.masked_equal(data, nodata)
        data = np.ma.masked_invalid(data)

        xLabel, yLabel, subtitleStr, epsgStr, nx, ny, resX, resY, wesn = extractSpatialMetadata(
            str(tifFile)
        )

        if vmin is None or vmax is None:
            compressed = data.compressed()
            if len(compressed) > 0:
                calc_vmin, calc_vmax = np.nanpercentile(compressed, [2, 98])
                vmin = calc_vmin if vmin is None else vmin
                vmax = calc_vmax if vmax is None else vmax

        # Build figure
        fig, ax = plt.subplots(figsize=(8, 7.5))
        ax.set_facecolor("#e0e0e0")

        im = ax.imshow(
            data,
            extent=wesn,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            origin="upper",
            interpolation="none",
        )

        # Plot Subtitle ABOVE Title
        ax.set_title(
            f"GeoTIFF {tifFile.name}",
            fontsize=10,
            fontweight="bold",
            pad=14,
        )
        ax.text(
            0.5,
            1.08,
            subtitleStr,
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=7.5,
            color="#333333",
        )

        ax.set_xlabel(xLabel, fontsize=9)
        ax.set_ylabel(yLabel, fontsize=9)
        ax.ticklabel_format(useOffset=False, style="plain")
        ax.tick_params(axis="x", rotation=30)

        if "binary" in cmap:
            cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Binary Mask")
            cbar.set_ticks([0.0, 1.0])
            cbar.set_ticklabels(["0 (False)", "1 (True)"])
        elif cmap == "hsv":
            cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Phase (rad)")
            cbar.set_ticks([-np.pi, -np.pi / 2, 0, np.pi / 2, np.pi])
            cbar.set_ticklabels([r"$-\pi$", r"$-\pi/2$", r"$0$", r"$\pi/2$", r"$\pi$"])
        else:
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Value")

        outPdf.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(outPdf, format="pdf", dpi=dpi, bbox_inches="tight")
        plt.close(fig)

        print(f"  [PDF] successfully wrote {outPdf} ({dpi} DPI)")
        return outPdf

    finally:
        ds = None


def main():
    parser = argparse.ArgumentParser(
        description="Render a GeoTIFF raster file into a high-resolution QA PDF map."
    )
    parser.add_argument(
        "tif",
        type=str,
        help="Path to input GeoTIFF raster file.",
    )
    parser.add_argument(
        "-o",
        "--output",
        dest="pdf_out",
        type=str,
        default=None,
        help="Path to output PDF file (defaults to input filename with .pdf extension).",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="DPI resolution for exported PDF map (default: 600).",
    )
    parser.add_argument(
        "--cmap",
        type=str,
        default="viridis",
        help="Matplotlib colormap string (e.g., viridis, hsv, gray, binary, plasma).",
    )
    parser.add_argument(
        "--vmin",
        type=float,
        default=None,
        help="Minimum display value bounds.",
    )
    parser.add_argument(
        "--vmax",
        type=float,
        default=None,
        help="Maximum display value bounds.",
    )

    args = parser.parse_args()

    exportTifToPdfMap(
        tifPath=args.tif,
        pdfOutPath=args.pdf_out,
        dpi=args.dpi,
        cmap=args.cmap,
        vmin=args.vmin,
        vmax=args.vmax,
    )


if __name__ == "__main__":
    main()