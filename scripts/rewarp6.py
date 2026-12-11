import argparse
from operator import gt
from pathlib import Path
import sys
from typing import List, Optional, Union
from osgeo import gdal
import numpy as np

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

import matplotlib.pyplot as plt

# Default geocoded HyP3 product suffixes required by MintPy
DEFAULTKeys = (
    "water_mask.tif",
    "corr.tif",
    "unw_phase.tif",
    "dem.tif",
    "lv_theta.tif",
    "lv_phi.tif",
    "wrapped_phase.tif",
    "conncomp.tif",
    "wrapped_phase.tif",
)



from pathlib import Path
from typing import Optional, Tuple

from osgeo import gdal, osr
import matplotlib.pyplot as plt
import numpy as np

def extractSpatialMetadata(tifFile: str) -> Tuple[str, str, str]:
    # extract spatial metadata from geotiff file named tifFile
    # ds: GDAL dataset representing the GeoTIFF file
    # Returns: xLabel, yLabel, subtitle, epsgStr, nx, ny, resX, resY
    ds = gdal.Open(tifFile)
    """Extract spatial reference metadata, units, and axis labels from dataset SRS."""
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
            unitName = srs.GetAngularUnitName() or "deg"
            epsgCode = srs.GetAuthorityCode(None)
            epsgStr = f"EPSG:{epsgCode}" if epsgCode else "Geographic SRS"

    if isProjected:
        xLabel = f"Easting ({unitName})"
        yLabel = f"Northing ({unitName})"
    else:
        xLabel = f"Longitude ({unitName})"
        yLabel = f"Latitude ({unitName})"

    gt = ds.GetGeoTransform()
    resX = abs(gt[1])
    resY = abs(gt[5])
    band = ds.GetRasterBand(1)
    dtypeName = gdal.GetDataTypeName(band.DataType)
    nx, ny = ds.RasterXSize, ds.RasterYSize

    x1 = gt[0]
    x2 = gt[0] + (nx * gt[1]) + (ny * gt[2])
    y1 = gt[3] + (nx * gt[4]) + (ny * gt[5])
    y2 = gt[3]

    xmin = min(x1, x2)
    xmax = max(x1, x2)
    ymin = min(y1, y2)
    ymax = max(y1, y2)

    wesn  = (xmin, xmax, ymin, ymax)

    subtitle = (
        f"SRS: {epsgStr}  |  Res: {resX:.2f} × {resY:.2f} {unitName}  |  "
        f"Dim: {nx}×{ny} px  |  Dtype: {dtypeName}"
    )

    return xLabel, yLabel, subtitle, epsgStr, nx, ny, resX, resY, wesn

# def getGdalExtent(ds: gdal.Dataset) -> Tuple[float, float, float, float]:
#     """Calculate matplotlib image extent [xmin, xmax, ymin, ymax] from GDAL GeoTransform."""
#     gt = ds.GetGeoTransform()
#     nx, ny = ds.RasterXSize, ds.RasterYSize

#     xmin = gt[0]
#     xmax = gt[0] + (nx * gt[1]) + (ny * gt[2])
#     ymin = gt[3] + (nx * gt[4]) + (ny * gt[5])
#     ymax = gt[3]

#     return (xmin, xmax, min(ymin, ymax), max(ymin, ymax))


# def getSpatialMetadataLabels(ds: gdal.Dataset) -> Tuple[str, str, str, str, int, int, float, float]:
#     """Extract axis labels and metadata summary string from dataset SRS and GeoTransform."""
#     projWkt = ds.GetProjection()
#     srs = osr.SpatialReference()
    
#     epsgStr = "Unknown EPSG"
#     unitName = "units"
#     isProjected = False

#     if projWkt and srs.ImportFromWkt(projWkt) == 0:
#         if srs.IsProjected():
#             isProjected = True
#             unitName = srs.GetLinearUnitsName() or "m"
#             epsgCode = srs.GetAuthorityCode(None)
#             epsgStr = f"EPSG:{epsgCode}" if epsgCode else "Projected SRS"
#         elif srs.IsGeographic():
#             unitName = srs.GetAngularUnitsName() or "deg"
#             epsgCode = srs.GetAuthorityCode(None)
#             epsgStr = f"EPSG:{epsgCode}" if epsgCode else "Geographic SRS"

#     # Set dynamic axis labels based on SRS coordinate definitions
#     if isProjected:
#         xLabel = f"Easting ({unitName})"
#         yLabel = f"Northing ({unitName})"
#     else:
#         xLabel = f"Longitude ({unitName})"
#         yLabel = f"Latitude ({unitName})"

#     # Extract pixel resolution and band data type metadata
#     gt = ds.GetGeoTransform()
#     resX = abs(gt[1])
#     resY = abs(gt[5])
#     band = ds.GetRasterBand(1)
#     dtypeName = gdal.GetDataTypeName(band.DataType)
#     nx, ny = ds.RasterXSize, ds.RasterYSize

#     # Construct formatted subtitle string
#     subtitle = (
#         f"SRS: {epsgStr}  |  Res: {resX:.2f} × {resY:.2f} {unitName}  |  "
#         f"Dim: {nx}×{ny} px  |  Dtype: {dtypeName}"
#     )

#     return xLabel, yLabel, subtitle

def exportTifToPdfMap(
    tifPath: Union[str, Path],
    pdfPath: Optional[Union[str, Path]] = None,
    pdfOutPath: Optional[Union[str, Path]] = None,
    dpi: int = 600,
    cmap: str = "viridis",
    vmin=None,
    vmax=None,
) -> Path:
    """Read GeoTIFF, extract spatial metadata/coordinates, and plot to a highResolution PDF.

    Parameters
    
    tifPath : Union[str, Path]
        Path to input GeoTIFF file.
    pdfPath : Optional[Union[str, Path]], optional
        Path to output PDF file. If None, derives filename as `<tifStem>QA.pdf`.
    dpi : int, optional
        Resolution for saved PDF output, by default 600.
    cmap : str, optional
        Matplotlib colormap name, by default "viridis".

    Returns
    
    Path
        Path to the output PDF file.
    """
    tifFile = Path(tifPath).resolve()
    
    # AutoGenerate PDF output path derived from input filename if not supplied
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

        # Apply NoData and NaN/Inf masks
        nodata = band.GetNoDataValue()
        if nodata is not None:
            data = np.ma.masked_equal(data, nodata)
        data = np.ma.masked_invalid(data)

        # Extract spatial extent coordinates and SRS metadata labels
        xLabel, yLabel, subtitleStr, epsgStr, nx, ny, resX, resY, wesn = extractSpatialMetadata(tifFile)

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
            extent=wesn,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            origin="upper",
            interpolation="none"
        )

        # Set title, metadata subtitle, and dynamic coordinate axis labels
        ax.set_title(f"GeoTIFF {tifFile.name}", fontsize=10, fontweight="bold", pad=12)
        ax.text(
            0.5,
            1.1,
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

        if 'binary_r' in cmap:
            cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Binary Mask")
            cbar.set_ticks([0.0, 1.0])
            cbar.set_ticklabels(["0 (False)", "1 (True)"])
        else:
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Value")

        # Save PDF output
        outPdf.parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(outPdf, format="pdf", dpi=dpi, bbox_inches="tight")
        plt.close(fig)
        
        print(f"[SUCCESS] Exported {dpi} DPI PDF: {outPdf}")
        return outPdf

    finally:
        ds = None  # Release GDAL handle


        
def warpHyp3ProductsToCommonOverlap(
    dataDir: Union[str, Path],
    overlap: List[float],
    epsgAOI: Union[int, str],
    keys: Optional[tuple] = None,
    makePdf: bool = False,
    pdfDpi: int = 600,
) -> None:
    """Warp geocoded HyP3 GeoTIFF rasters to a common bounding box and target SRS.

    Reads inputs through symbolic links, but writes output *warped.tif
    files locally inside `dataDir`.
    """
    dataDir = Path(dataDir).resolve()
    NODATAVALUE = 0

    if keys is None:
        keys = DEFAULTKeys

    # Unpack and compute bounding box: (minX, minY, maxX, maxY)
    if len(overlap) != 4:
        raise ValueError("overlap / bBoxAOI must contain exactly 4 numbers.")

    xCoords = [float(overlap[0]), float(overlap[2])]
    yCoords = [float(overlap[1]), float(overlap[3])]
    xmin, xmax = min(xCoords), max(xCoords)
    ymin, ymax = min(yCoords), max(yCoords)

    if xmin == xmax or ymin == ymax:
        raise ValueError(
            f"Invalid bounding box area: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
        )

    outputBounds = (xmin, ymin, xmax, ymax)
    epsgClean = str(epsgAOI).replace("EPSG:", "").strip()
    targetSRS  = f"EPSG:{epsgClean}"

    matchedFiles = []

    # Traverse dataDir while following symlinks to locate source files
    for entry in dataDir.iterdir():
        if not entry.is_dir():
            continue

        # rglob finds files recursively, following symlinks via entry path
        for filePath in entry.rglob("*.tif"):
            filename = filePath.name
            if (
                "Rdr" in filename
                or "warped" in filename
                or "clipped" in filename
            ):
                continue

            if filename.endswith(keys):
                # Keep path relative to dataDir for local destination mapping
                matchedFiles.append(filePath)

    if not matchedFiles:
        print(f"[WARNING] No unwarped HyP3 raster .tif files found in {dataDir}")
        return

    print(f"Computed outputBounds (minX, minY, maxX, maxY): {outputBounds}")
    print(
        f"Warping {len(matchedFiles)} GeoTIFF raster images from SRS to target SRS {targetSRS}..."
    )

    warpedCount = 0
    for filePath in matchedFiles:
        # Resolve real path to read across symlinks
        srcPath = filePath.resolve()

        # Build local target directory strictly under dataDir
        try:
            relSubpath = filePath.relative_to(dataDir)
            localTargetDir = dataDir / relSubpath.parent.name
        except ValueError:
            localTargetDir = dataDir / filePath.parent.name

        localTargetDir.mkdir(parents=True, exist_ok=True)

        dstFile = (
            localTargetDir / f"{filePath.stem}_warped{filePath.suffix}"
        )   

        # Resolve symlink to absolute path
        srcPathStrResolved = str(filePath.resolve())
        dstFileStr = str(dstFile)

        success = False

        xLabel, yLabel, subtitleStr, epsgStr, nx, ny, resX, resY, wesn = extractSpatialMetadata(srcPathStrResolved)


        if "wrapped_phase" in filePath.name:
            success = warpWrappedPhaseInMemory(
                srcPath=srcPathStrResolved,
                dstPath=dstFileStr,
                dstSRS=epsgAOI,
                outputBounds=wesn,
                nodataVal=NODATAVALUE,
            )
        else:
            try:
                # Direct GDAL Warp for standard rasters
                gdal.Warp(
                    dstFileStr,
                    srcPathStrResolved,
                    dstSRS=epsgAOI,
                    outputBounds=wesn,
                    srcNodata=NODATAVALUE,
                    dstNodata=NODATAVALUE,
                    resampleAlg="bilinear",
                )
                success = True
            except Exception as err:
                print(f"  [ERROR] Standard warp failed for {filePath.name}: {err}")
                success = False

        # Unified success evaluation & reporting
        if success:
            warpedCount += 1
            print(f"  [SUCCESS] warped {filePath.name} in {epsgStr} to {dstFile.name} in {epsgAOI}")

            if makePdf:
                if "_wrapped_phase" in filePath.name:
                        cmap = "hsv"  # Cyclic colormap for phase [-pi, pi]
                        vmin, vmax = -np.pi, np.pi
                elif "_water_mask" in filePath.name:
                    cmap = "binary"  # strict binary colormap: black for 
                    vmin, vmax = 0, 1
                else:
                    cmap = "viridis"
                    vmin, vmax = None, None

                # replace tif with pdf for both input and output rasters    
                srcPdfPath = localTargetDir / f"{filePath.stem}Input.pdf"
                dstPdfPath = localTargetDir / f"{dstFile.stem}Warped.pdf"
                exportTifToPdfMap(tifPath=srcPathStrResolved, pdfOutPath=None, dpi=pdfDpi, cmap=cmap, vmin=vmin, vmax=vmax)
                exportTifToPdfMap(tifPath=dstFileStr,         pdfOutPath=None, dpi=pdfDpi, cmap=cmap, vmin=vmin, vmax=vmax)
        else:
            print(f"  [SKIPPED/FAILED] Could not process {filePath.name}")

def warpWrappedPhaseInMemory(
    srcPath: Union[str, Path],
    dstPath: Union[str, Path],
    epsgAOI: str,
    outputBounds: Tuple[float, float, float, float],
    nodataVal: float = 9999.0,
)   -> bool:
    """Warp wrapped phase inMemory using trigonometric decomposition (cos/sin),

    applying an explicit nodata value throughout processing.

    Parameters
    
    srcPath : Union[str, Path]
        Path to input wrapped phase GeoTIFF (radians).
    dstPath : Union[str, Path]
        Path to output warped GeoTIFF file.
    epsgAOI : str
        Target SRS (e.g., 'EPSG:9265' or 'EPSG:32719') for the output warped GeoTIFF.
    outputBounds : Tuple[float, float, float, float]
        Bounding box (minX, minY, maxX, maxY).
    nodataVal : float, optional
        Explicit NoData value to evaluate and apply, by default 9999.0.

    Returns
    
    bool
        True if warping completed successfully, False otherwise.
    """
    srcStr = str(Path(srcPath).resolve())
    dstStr = str(Path(dstPath).resolve())

    try:
        origDs = gdal.Open(srcStr)
        if origDs is None:
            raise FileNotFoundError(f"Could not open input file: {srcStr}")

        geotransform = origDs.GetGeoTransform()
        projection = origDs.GetProjection()

        band = origDs.GetRasterBand(1)
        phase = band.ReadAsArray()
        ny, nx = phase.shape

        # Detect source nodata value set in dataset metadata if present
        dsNodata = band.GetNoDataValue()
        if dsNodata is not None:
            effectiveNodata = float(dsNodata)
        else:
            effectiveNodata = float(nodataVal)

        # 1. Create input valid mask based on explicit nodata value & NaN/Inf checks
        validMask = (
            (phase != effectiveNodata)
            & ~np.isnan(phase)
            & ~np.isinf(phase)
        )

        # 2. Decompose into continuous trigonometric components
        cosPhase = np.full((ny, nx), effectiveNodata, dtype=np.float32)
        sinPhase = np.full((ny, nx), effectiveNodata, dtype=np.float32)

        cosPhase[validMask] = np.cos(phase[validMask])
        sinPhase[validMask] = np.sin(phase[validMask])

        # 3. Create InMemory Datasets (MEM driver)
        driver = gdal.GetDriverByName("MEM")

        cosDs = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        cosDs.SetGeoTransform(geotransform)
        cosDs.SetProjection(projection)
        cosBand = cosDs.GetRasterBand(1)
        cosBand.WriteArray(cosPhase)
        cosBand.SetNoDataValue(effectiveNodata)

        sinDs = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        sinDs.SetGeoTransform(geotransform)
        sinDs.SetProjection(projection)
        sinBand = sinDs.GetRasterBand(1)
        sinBand.WriteArray(sinPhase)
        sinBand.SetNoDataValue(effectiveNodata)

        # 4. Perform InMemory GDAL Warps applying explicit nodataVal
        warpOpts = gdal.WarpOptions(
            format="MEM",
            dstSRS=targetSRS,
            outputBounds=outputBounds,
            srcNodata=effectiveNodata,
            dstNodata=effectiveNodata,
            resampleAlg="bilinear",
        )

        warpedCosDs = gdal.Warp("", cosDs, options=warpOpts)
        warpedSinDs = gdal.Warp("", sinDs, options=warpOpts)

        # 5. Extract warped arrays
        warpedCos = warpedCosDs.GetRasterBand(1).ReadAsArray()
        warpedSin = warpedSinDs.GetRasterBand(1).ReadAsArray()

        # Build output valid mask
        outValidMask = (
            (warpedCos != effectiveNodata)
            & (warpedSin != effectiveNodata)
            & ~np.isnan(warpedCos)
            & ~np.isnan(warpedSin)
        )

        # 6. Reconstruct wrapped phase [Pi, pi]
        warpedPhase = np.full(
            warpedCos.shape, effectiveNodata, dtype=np.float32
        )
        warpedPhase[outValidMask] = np.arctan2(
            warpedSin[outValidMask], warpedCos[outValidMask]
        )

        # 7. Write output to GTiff
        gtiffDriver = gdal.GetDriverByName("GTiff")
        outDs = gtiffDriver.Create(
            dstStr,
            warpedCosDs.RasterXSize,
            warpedCosDs.RasterYSize,
            1,
            gdal.GDT_Float32,
            options=["COMPRESS=LZW"],
        )
        outDs.SetGeoTransform(warpedCosDs.GetGeoTransform())
        outDs.SetProjection(warpedCosDs.GetProjection())

        outBand = outDs.GetRasterBand(1)
        outBand.WriteArray(warpedPhase)
        outBand.SetNoDataValue(effectiveNodata)
        outDs.FlushCache()

        # Clean up C++ dataset handles
        origDs = cosDs = sinDs = warpedCosDs = warpedSinDs = (
            outDs
        ) = None
        return True

    except Exception as e:
        print(f"  [ERROR] Phase warping failed for {srcStr}: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Warp HyP3 GeoTIFF products to a common bounding box and EPSG projection."
    )
    parser.add_argument(
        "workDir",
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
        help="Optional custom file suffixes to target for warping (e.g., UnwPhase.tif Corr.tif).",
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

    keysTuple = (
        tuple(args.keys) if args.keys else DEFAULTKeys
    )

    warpHyp3ProductsToCommonOverlap(
        dataDir=args.workDir,
        overlap=args.bBoxAOI,
        epsgAOI=args.epsgAOI,
        keys=keysTuple,
        makePdf=args.pdf,
        pdfDpi=args.dpi,
    )


if __name__ == "__main__":
    main()