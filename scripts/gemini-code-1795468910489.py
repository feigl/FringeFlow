# Read native NoData and resolution from source band
        srcDs = gdal.Open(srcPathStrResolved)
        srcBand = srcDs.GetRasterBand(1)
        srcNodata = srcBand.GetNoDataValue()
        srcDs = None

        isDiscrete = any(k in filePath.name for k in ("water_mask", "conncomp"))

        if "wrapped_phase" in filePath.name:
            effectiveNodata = float(srcNodata) if srcNodata is not None else float("nan")
            success = warpWrappedPhaseInMemory(
                srcPath=srcPathStrResolved,
                dstPath=dstFileStr,
                EPSG_source=EPSG_source,
                EPSG_target=EPSG_target,
                outputBounds=outputBounds,
                nodataVal=effectiveNodata,
            )
        else:
            try:
                # Lock output pixel spacing to the first warped raster so all outputs share identical (nx, ny)
                if warpedCount == 0:
                    targetResX, targetResY = resX, resY

                # Discrete masks/labels must use nearest-neighbor and never treat 0 as NoData
                if isDiscrete:
                    resampleAlg = "near"
                    effectiveSrcNodata = srcNodata  # None unless explicitly set in GeoTIFF header
                    effectiveDstNodata = srcNodata
                else:
                    resampleAlg = "bilinear"
                    effectiveSrcNodata = float(srcNodata) if srcNodata is not None else float("nan")
                    effectiveDstNodata = effectiveSrcNodata

                gdal.Warp(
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
                success = True
            except Exception as err:
                print(f"  [ERROR] Standard warp failed for {filePath.name}: {err}")
                success = False