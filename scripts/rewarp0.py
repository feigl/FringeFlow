#
# %%
from pathlib import Path
from dateutil.parser import parse as parse_date
import datetime
import asf_search as asf
import pandas as pd
import hyp3_sdk as sdk
import os
from pathlib import Path
from typing import List, Union

#from osgeo import gdal # Import "osgeo" could not be resolved
from osgeo import gdal, osr
#import gdal 
import numpy as np
import shapely 
import matplotlib.pyplot as plt
from osgeo import osr
import matplotlib.ticker as ticker
from pyproj import Proj, transform, CRS, Transformer


def get_epsg(file_path): 
        dataset = gdal.Open(file_path)
        wkt_crs = dataset.GetProjection()
        #print(f"{wkt_crs}")

        # Optional: Parse it into a spatial reference object
        srs = osr.SpatialReference()
        srs.ImportFromWkt(wkt_crs)

        #wkt = dataset.GetProjection()

        # Try getting the EPSG code
        epsg = srs.GetAuthorityCode(None)
        #print(f"epsg: {epsg} wkt_crs {wkt_crs} {file_path}")
        
        return epsg




def warp_hyp3_products_to_common_overlap(
    data_dir: Union[str, Path], overlap: Any, epsgAOI: Union[int, str]
) -> None:
    """Warp geocoded HyP3 GeoTIFF rasters to common spatial extent and target SRS.
    

    Accepts `overlap` as either a Shapely Polygon or a list/tuple of bounding
    coordinates.

    # updated 2026/11/04
    """
    #data_dir = Path(data_dir).resolve()
    NODATA_VALUE = 0

    # Extract bounding box from Shapely Polygon or List/Tuple
    if hasattr(overlap, "bounds"):
        # Shapely object .bounds returns (minx, miny, maxx, maxy)
        xmin, ymin, xmax, ymax = map(float, overlap.bounds)
    elif isinstance(overlap, (list, tuple)) and len(overlap) == 4:
        x_coords = [float(overlap[0]), float(overlap[2])]
        y_coords = [float(overlap[1]), float(overlap[3])]
        xmin, xmax = min(x_coords), max(x_coords)
        ymin, ymax = min(y_coords), max(y_coords)
    else:
        raise TypeError(
            f"Unsupported type for 'overlap': {type(overlap)}. Expected Shapely Polygon or 4-element list/tuple."
        )

    if xmin == xmax or ymin == ymax:
        raise ValueError(
            f"Invalid bounding box area: xmin={xmin}, xmax={xmax}, ymin={ymin}, ymax={ymax}"
        )

    # GDAL outputBounds parameter order: (minX, minY, maxX, maxY)
    output_bounds = (xmin, ymin, xmax, ymax)

    epsg_clean = str(epsgAOI).replace("EPSG:", "").strip()
    target_srs = f"EPSG:{epsg_clean}"

    # Target geocoded HyP3 product suffixes required by MintPy
    target_keys = (
        "_water_mask.tif",
        "_corr.tif",
        "_unw_phase.tif",
        "_dem.tif",
        "_lv_theta.tif",
        "_lv_phi.tif",
        "_wrapped_phase.tif",
        "_conncomp.tif",
    )

    matched_files = []

    # Traverse subdirectories explicitly bypassing top-level .zip files
    for entry in data_dir.iterdir():
        if not entry.is_dir():
            continue

        for root, _, files in os.walk(entry):
            for filename in files:
                # Ignore radar-geometry files (_rdr) and prior warp/clip deliverables
                if (
                    "_rdr" in filename
                    or "_warped" in filename
                    or "_clipped" in filename
                ):
                    continue

                if filename.endswith(target_keys):
                    matched_files.append(Path(root) / filename)

    if not matched_files:
        print(f"[WARNING] No un-warped HyP3 rasters found in {data_dir}")
        return

    print(
        f"Computed outputBounds (minX, minY, maxX, maxY): {output_bounds}"
    )
    print(
        f"Warping {len(matched_files)} GeoTIFF rasters to target SRS {target_srs}..."
    )

    warped_count = 0
    for file_path in matched_files:
        dst_file = (
            file_path.parent / f"{file_path.stem}_warped{file_path.suffix}"
        )

        try:
            res = gdal.Warp(
                str(dst_file),
                str(file_path),
                dstSRS=target_srs,
                outputBounds=output_bounds,
                srcNodata=NODATA_VALUE,
                dstNodata=NODATA_VALUE,
                resampleAlg="bilinear",
            )
            # Flush write buffer to disk
            res = None
            warped_count += 1
            print(f"  [SUCCESS] {file_path.name} -> {dst_file.name}")
        except Exception as e:
            print(f"  [ERROR] Failed to warp {file_path.name}: {e}")

    print(
        f"\nExecution complete. Successfully generated {warped_count} warped GeoTIFF files."
    )



# set up directories
#project_name = 'mintpy72'
#work_dir = Path.cwd() 
work_dir = Path('/data/insar/MAULE/SDK/DESCENDING/mintpy91')
#
data_dir = work_dir / 'data'
# data_dir.mkdir(parents=True, exist_ok=True)


print(f'data_dir is {data_dir}')

# insar_products = data_dir.glob('*.zip')
# print(f'{insar_products}')

#insar_products = [sdk.util.extract_zipped_product(ii,delete=False) for ii in insar_products]

# for insar_product in insar_products:
#     print(f'Extracting {insar_product}')
#     sdk.util.extract_zipped_product(insar_product, delete=False)    


# larger BRADY
#epsgAOI=32611 # UTM Zone 11 
#bBoxAOI = [303800.0, 4433800.0, 413200.0, 4392680.0]

## maule:
# -R-70.65669/-70.43079/-36.17219/-35.97105
# -R351000/371000/5996000/6018000
# -19
# The primary EPSG code for UTM Zone 19S (WGS 84) is EPSG:32719. 
epsgAOI=32719
#bBoxAOI = [351000, 5996000, 371000, 6018000]

#in EPSG [32719] bBoxUnion is     [299560.0, 6031880.0, 412360.0, 5978160.0]
bBoxAOI = [299560.0, 6031880.0, 412360.0, 5978160.0]
print(f"bBoxAOI is {bBoxAOI}")
print(f'data_dir is {data_dir}')
file_list = data_dir.glob('*/*_dem.tif')

# for file_path in file_list:
#     epsgTIF1 = get_epsg(file_path)
#     if epsgTIF1 == epsgAOI:
#         print(f"EPSG code {epsgTIF1} ")
#     else:
#         print(f"ERROR TIF file {file_path} has EPSG code {epsgTIF1} that does not match expected {epsgAOI}")
        
      

epsgTIFs = [get_epsg(file_path) for file_path in file_list]
#print(f"{epsgTIFs}")

epsgTIF1=np.unique(epsgTIFs)
if len(epsgTIF1) == 1:
    print(f"epsgTIF1 is {epsgTIF1}")   
else:
    print(f"WARNING TIF files do not all have the same EPSG codes. {len(epsgTIF1)}")   



warp_hyp3_products_to_common_overlap(data_dir, bBoxAOI, epsgAOI)


