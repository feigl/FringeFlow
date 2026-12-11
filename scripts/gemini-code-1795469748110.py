import argparse
import os
from pathlib import Path
import sys
from typing import List, Optional, Tuple, Union

import matplotlib.pyplot as plt
import numpy as np
from osgeo import gdal, osr

# Enable explicit GDAL C++ exceptions
gdal.UseExceptions()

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
)


def get_site_dims(sitecode5: str) -> dict:
    """
    Return bounding box and UTM limits from site_dims.txt for given 5-character site code.
    Equivalent to MATLAB function by Kurt Feigl (2021/10/18).
    """
    home = os.environ.get("HOME")
    fname = os.path.join(home, "siteinfo", "site_dims.txt")

    LIMITS = {}
    try:
        with open(fname, "rt") as fid:
            lines = fid.readlines()

        i = 0
        while i < len(lines):
            tline = lines[i].strip()
            if len(tline) == 6 and ":" in tline and tline[:5].lower() == sitecode5.lower():
                if i + 3 >= len(lines):
                    raise ValueError("Insufficient lines after match in file.")

                # Line 1: lat/lon
                latlon_line = lines[i + 1].strip().replace("-R", "").replace("/", ",")
                lonMin, lonMax, latMin, latMax = map(float, latlon_line.split(","))
                LIMITS["lonMin"] = lonMin
                LIMITS["lonMax"] = lonMax
                LIMITS["latMin"] = latMin
                LIMITS["latMax"] = latMax

                # Line 2: UTM
                utm_line = lines[i + 2].strip().replace("-R", "").replace("/", ",")
                Emin, Emax, Nmin, Nmax = map(float, utm_line.split(","))
                LIMITS["Emin"] = Emin
                LIMITS["Emax"] = Emax
                LIMITS["Nmin"] = Nmin
                LIMITS["Nmax"] = Nmax

                # Line 3: UTM zone
                utm_zone_line = lines[i + 3].strip()
                LIMITS["UTMzone"] = int(utm_zone_line)
                break

            i += 1

        if not LIMITS:
            raise ValueError(f"Site code {sitecode5} not found in {fname}")

        return LIMITS

    except FileNotFoundError:
        raise FileNotFoundError(f"Could not open file named {fname}")


def extractSpatialMetadata(
    tifFile: str,
) -> Tuple[str, str, str, str, int, int, float, float, Tuple[float, float, float, float]]:
    """Extract spatial reference metadata, SRS/EPSG code, units, and axis labels from dataset."""
    ds = gdal.Open(tifFile)
    if ds is None:
        raise FileNotFoundError(f"GDAL could not open file: {tifFile}")

    try:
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

        wesn = (xmin, xmax, ymin, ymax)

        subtitle = (
            f"SRS: {epsgStr}  |  Res: {resX:.2f} × {resY:.2f} {unitName}  |  "
            f"Dim: {nx}×{ny} px  |  Dtype: {dtypeName}"
        )

        return xLabel, yLabel, subtitle, epsgStr, nx, ny, resX, resY, wesn
    finally:
        ds = None


def exportTifToPdfMap(
    tifPath: Union[str, Path],
    pdfOutPath: Optional[Union[str, Path]] = None,
    dpi: int = 600,
    cmap: str = "viridis",
    vmin=None,
    vmax=None,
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
        if nodata is not None and not np.isnan(nodata):
            data = np.ma.masked_equal(data, nodata)
        data = np.ma.masked_invalid(data)

        xLabel, yLabel, subtitleStr, epsgStr, nx, ny, resX, resY, wesn = extractSpatialMetadata(
            str(tifFile)
        )

        if vmin is None or vmax is None:
            compressed = data.compressed()
            if len(compressed) > 0:
                vmin, vmax = np.nanpercentile(compressed, [2, 98])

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

        print(f"  [PDF QA] Written: {outPdf.name} ({dpi} DPI)")
        return outPdf

    finally:
        ds = None


def warpWrappedPhaseInMemory(
    srcPath: Union[str, Path],
    dstPath: Union[str, Path],
    EPSG_source: str,
    EPSG_target: str,
    outputBounds: Tuple[float, float, float, float],
    xRes: float,
    yRes: float,
    nodataVal: float = float("nan"),
) -> bool:
    """Warp wrapped phase in-memory using trigonometric decomposition (cos/sin) on a locked grid."""
    srcStr = str(Path(srcPath).resolve())
    dstStr = str(Path(dstPath).resolve())

    origDs = cosDs = sinDs = warpedCosDs = warpedSinDs = outDs = None
    try:
        origDs = gdal.Open(srcStr)
        if origDs is None:
            raise FileNotFoundError(f"Could not open input file: {srcStr}")

        geotransform = origDs.GetGeoTransform()
        projection = origDs.GetProjection()

        band = origDs.GetRasterBand(1)
        phase = band.ReadAsArray().astype(np.float32)
        ny, nx = phase.shape

        dsNodata = band.GetNoDataValue()
        effectiveNodata = float(dsNodata) if dsNodata is not None else float(nodataVal)

        if np.isnan(effectiveNodata):
            validMask = np.isfinite(phase)
        else:
            validMask = np.isfinite(phase) & ~np.isclose(phase, effectiveNodata)

        cosPhase = np.full((ny, nx), effectiveNodata, dtype=np.float32)
        sinPhase = np.full((ny, nx), effectiveNodata, dtype=np.float32)

        cosPhase[validMask] = np.cos(phase[validMask])
        sinPhase[validMask] = np.sin(phase[validMask])

        driver = gdal.GetDriverByName("MEM")

        cosDs = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        cosDs.SetGeoTransform(geotransform)
        cosDs.SetProjection(projection)
        cosDs.GetRasterBand(1).WriteArray(cosPhase)
        cosDs.GetRasterBand(1).SetNoDataValue(effectiveNodata)

        sinDs = driver.Create("", nx, ny, 1, gdal.GDT_Float32)
        sinDs.SetGeoTransform(geotransform)
        sinDs.SetProjection(projection)
        sinDs.GetRasterBand(1).WriteArray(sinPhase)
        sinDs.GetRasterBand(1).SetNoDataValue(effectiveNodata)

        warpOpts = gdal.WarpOptions(
            format="MEM",
            srcSRS=EPSG_source if EPSG_source != "Unprojected / Local" else None,
            dstSRS=EPSG_target,
            outputBounds=outputBounds,
            xRes=xRes,
            yRes=yRes,
            srcNodata=effectiveNodata,
            dstNodata=effectiveNodata,
            resampleAlg="bilinear",
        )

        warpedCosDs = gdal.Warp("", cosDs, options=warpOpts)
        warpedSinDs = gdal.Warp("", sinDs, options=warpOpts)

        warpedCos = warpedCosDs.GetRasterBand(1).ReadAsArray()
        warpedSin = warpedSinDs.GetRasterBand(1).ReadAsArray()

        if np.isnan(effectiveNodata):
            outValidMask = np.isfinite(warpedCos) & np.isfinite(warpedSin)
        else:
            outValidMask = (
                np.isfinite(warpedCos)
                & np.isfinite(warpedSin)
                & ~np.isclose(warpedCos, effectiveNodata)
                & ~np.isclose(warpedSin, effectiveNodata)
            )

        warpedPhase = np.full(warpedCos.shape, effectiveNodata, dtype=np.float32)
        warpedPhase[outValidMask] = np.arctan2(
            warpedSin[outValidMask], warpedCos[outValidMask]
        )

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

        return True

    except Exception as e:
        print(f"  [ERROR] Phase warping failed for {srcStr}: {e}")
        return False

    finally:
        origDs = cosDs = sinDs = warpedCosDs = warpedSinDs = outDs = None


def warpHyp3ProductsToCommonOverlap(
    dataDir: Union[str, Path],
    overlap: List[float],
    epsgAOI: Union[int, str],
    keys: Optional[tuple] = None,
    makePdf: bool = False,
    pdfDpi: int = 600,
) -> None:
    """Warp geocoded HyP3 GeoTIFF rasters to a common bounding box, resolution, and target SRS."""
    dataDir = Path(dataDir).resolve()

    if keys is None:
        keys = DEFAULTKeys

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
    EPSG_target = f"EPSG:{epsgClean}"

    matchedFiles = []
    for entry in sorted(dataDir.iterdir()):
        if not entry.is_dir():
            continue

        for filePath in sorted(entry.rglob("*.tif")):
            filename = filePath.name
            if "Rdr" in filename or "warped" in filename or "clipped" in filename:
                continue

            if filename.endswith(keys):
                matchedFiles.append(filePath)

    if not matchedFiles:
        print(f"[WARNING] No unwarped HyP3 raster .tif files found in {dataDir}")
        return

    print(f"Computed outputBounds (minX, minY, maxX, maxY): {outputBounds}")
    print(f"Warping {len(matchedFiles)} GeoTIFF rasters to target SRS {EPSG_target}...")

    warpedCount = 0
    targetResX: Optional[float] = None
    targetResY: Optional[float] = None
    expectedShape: Optional[Tuple[int, int]] = None

    for filePath in matchedFiles:
        srcPathStrResolved = str(filePath.resolve())

        try:
            relSubpath = filePath.relative_to(dataDir)
            localTargetDir = dataDir / relSubpath.parent.name
        except ValueError:
            localTargetDir = dataDir / filePath.parent.name

        localTargetDir.mkdir(parents=True, exist_ok=True)
        dstFile = localTargetDir / f"{filePath.stem}_warped{filePath.suffix}"
        dstFileStr = str(dstFile)

        (
            xLabel,
            yLabel,
            subtitleStr,
            EPSG_source,
            nx,
            ny,
            resX,
            resY,
            wesn,
        ) = extractSpatialMetadata(srcPathStrResolved)

        # Lock output pixel spacing to the first raster so every output has identical (nx, ny)
        if targetResX is None or targetResY is None:
            targetResX, targetResY = resX, resY

        # Read native NoData from source band
        srcDs = gdal.Open(srcPathStrResolved)
        srcBand = srcDs.GetRasterBand(1)
        srcNodata = srcBand.GetNoDataValue()
        srcDs = None

        isDiscrete = any(k in filePath.name for k in ("water_mask", "conncomp"))
        success = False

        if "wrapped_phase" in filePath.name:
            effectiveNodata = float(srcNodata) if srcNodata is not None else float("nan")
            success = warpWrappedPhaseInMemory(
                srcPath=srcPathStrResolved,
                dstPath=dstFileStr,
                EPSG_source=EPSG_source,
                EPSG_target=EPSG_target,
                outputBounds=outputBounds,
                xRes=targetResX,
                yRes=targetResY,
                nodataVal=effectiveNodata,
            )
        else:
            try:
                if isDiscrete:
                    # Preserve integer masks/component IDs (0 is valid data, never NoData)
                    resampleAlg = "near"
                    effectiveSrcNodata = srcNodata
                    effectiveDstNodata = srcNodata
                else:
                    resampleAlg = "bilinear"
                    effectiveSrcNodata = (
                        float(srcNodata) if srcNodata is not None else float("nan")
                    )
                    effectiveDstNodata = effectiveSrcNodata

                outDs = gdal.Warp(
                    dstFileStr,
                    srcPathStrResolved,
                    srcSRS=EPSG_source if EPSG_source != "Unprojected / Local" else None,
                    dstSRS=EPSG_target,
                    outputBounds=outputBounds,
                    xRes=targetResX,
                    yRes=targetResY,
                    srcNodata=effectiveSrcNodata,
                    dstNodata=effectiveDstNodata,
                    resampleAlg=resampleAlg,
                    creationOptions=["COMPRESS=LZW"],
                )
                outDs = None
                success = True
            except Exception as err:
                print(f"  [ERROR] Standard warp failed for {filePath.name}: {err}")
                success = False

        if success:
            # Verify uniform output dimensions across all warped rasters
            chkDs = gdal.Open(dstFileStr)
            outShape = (chkDs.RasterYSize, chkDs.RasterXSize)
            chkDs = None

            if expectedShape is None:
                expectedShape = outShape
            elif outShape != expectedShape:
                raise RuntimeError(
                    f"Dimension mismatch on {dstFile.name}: got {outShape}, expected {expectedShape}"
                )

            warpedCount += 1
            print(
                f"  [SUCCESS] warped {filePath.name} -> {dstFile.name} "
                f"({outShape[0]}x{outShape[1]}, {EPSG_target})"
            )

            if makePdf:
                if "wrapped_phase" in filePath.name:
                    cmap = "hsv"
                    vmin, vmax = -np.pi, np.pi
                elif "water_mask" in filePath.name:
                    cmap = "binary_r"
                    vmin, vmax = 0.0, 1.0
                elif "conncomp" in filePath.name:
                    cmap = "gray"
                    vmin, vmax = None, None
                else:
                    cmap = "viridis"
                    vmin, vmax = None, None

                srcPdfPath = localTargetDir / f"{filePath.stem}_input_QA.pdf"
                dstPdfPath = localTargetDir / f"{dstFile.stem}_warped_QA.pdf"

                exportTifToPdfMap(
                    tifPath=srcPathStrResolved,
                    pdfOutPath=srcPdfPath,
                    dpi=pdfDpi,
                    cmap=cmap,
                    vmin=vmin,
                    vmax=vmax,
                )
                exportTifToPdfMap(
                    tifPath=dstFileStr,
                    pdfOutPath=dstPdfPath,
                    dpi=pdfDpi,
                    cmap=cmap,
                    vmin=vmin,
                    vmax=vmax,
                )
        else:
            print(f"  [SKIPPED/FAILED] Could not process {filePath.name}")

    print(
        f"Completed: {warpedCount}/{len(matchedFiles)} rasters warped to uniform shape {expectedShape}."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Warp HyP3 GeoTIFF products to a common bounding box and target EPSG projection."
    )
    parser.add_argument(
        "-d",
        "--workDir",
        type=str,
        required=True,
        help="Path to the working directory containing HyP3 subdirectories.",
    )

    box_group = parser.add_mutually_exclusive_group(required=True)
    box_group.add_argument(
        "-b",
        "--bbox",
        "--box",
        dest="bbox",
        type=float,
        nargs=4,
        metavar=("X1", "Y1", "X2", "Y2"),
        help="Bounding box coordinates (minX minY maxX maxY).",
    )
    box_group.add_argument(
        "-w",
        "--wesn",
        dest="wesn",
        type=float,
        nargs=4,
        metavar=("W", "E", "S", "N"),
        help="Bounding box coordinates (West East South North).",
    )
    box_group.add_argument(
        "-s",
        "--site",
        dest="site",
        type=str,
        help="Site identifier with 5 characters, e.g., 'TOLGO' or 'BRADY'.",
    )

    parser.add_argument(
        "-e",
        "--epsgAOI",
        type=str,
        required=False,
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
        help="Generate 600 DPI PDF QA maps comparing input vs warped rasters.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="DPI resolution for QA PDFs (default: 600).",
    )

    args = parser.parse_args()
    keysTuple = tuple(args.keys) if args.keys else DEFAULTKeys

    if args.wesn:
        bboxAOI = (args.wesn[0], args.wesn[2], args.wesn[1], args.wesn[3])
    elif args.site:
        LIMITS = get_site_dims(args.site)
        bboxAOI = (LIMITS["Emin"], LIMITS["Nmin"], LIMITS["Emax"], LIMITS["Nmax"])
    else:
        bboxAOI = tuple(args.bbox)

    if not args.epsgAOI and args.site:
        UTMzone = LIMITS["UTMzone"]
        epsgAOI = (32700 + abs(UTMzone)) if UTMzone < 0 else (32600 + abs(UTMzone))
        print(f"Using UTM projection with EPSG code {epsgAOI} derived from site {args.site}")
    else:
        epsgAOI = args.epsgAOI

    if not epsgAOI:
        parser.error("--epsgAOI is required when using --bbox or --wesn.")

    warpHyp3ProductsToCommonOverlap(
        dataDir=args.workDir,
        overlap=bboxAOI,
        epsgAOI=epsgAOI,
        keys=keysTuple,
        makePdf=args.pdf,
        pdfDpi=args.dpi,
    )


if __name__ == "__main__":
    main()