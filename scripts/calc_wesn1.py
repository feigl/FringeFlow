#!/usr/env python3
"""Calculate UTM bounding box for a study area given center coordinates."""

import argparse
from pyproj import CRS, Transformer


def get_utm_zone_number(lat: float, lon: float) -> int:
    """Calculate signed UTM zone number from latitude and longitude.

    Returns a positive integer (1 to 60) for the northern hemisphere (lat >= 0)
    and a negative integer (-1 to -60) for the southern hemisphere (lat < 0).
    """
    zone = int((lon + 180) // 6) + 1
    if lat < 0:
        zone = -zone
    return zone


def main():
    parser = argparse.ArgumentParser(
        description="Calculate UTM and Geographic bounding boxes for a study area."
    )
    parser.add_argument("name", type=str, help="Study area tag name (e.g., brady)")
    parser.add_argument("lat", type=float, help="Center latitude in decimal degrees")
    parser.add_argument("lon", type=float, help="Center longitude in decimal degrees")
    parser.add_argument(
        "--buffer",
        type=float,
        default=5000.0,
        help="Buffer distance in meters from center (default: 5000.0 m)",
    )

    args = parser.parse_args()

    # Determine UTM zone and EPSG code (WGS 84 / UTM North or South)
    utm_zone = get_utm_zone_number(args.lat, args.lon)
    is_northern = args.lat >= 0
    epsg_code = (32600 + utm_zone) if is_northern else (32700 + utm_zone)

    # Initialize pyproj coordinate transformers
    crs_geo = CRS.from_epsg(4326)
    crs_utm = CRS.from_epsg(epsg_code)

    transformer_to_utm = Transformer.from_crs(crs_geo, crs_utm, always_xy=True)
    transformer_to_geo = Transformer.from_crs(crs_utm, crs_geo, always_xy=True)

    # Project center point to UTM Easting / Northing
    center_easting, center_northing = transformer_to_utm.transform(args.lon, args.lat)

    # Apply distance buffer (+/- 5000 m) in each direction
    w_utm = int(round(center_easting - args.buffer))
    e_utm = int(round(center_easting + args.buffer))
    s_utm = int(round(center_northing - args.buffer))
    n_utm = int(round(center_northing + args.buffer))

    # Inverse transform UTM bounding box corners back to geographic coordinates
    w_lon, s_lat = transformer_to_geo.transform(w_utm, s_utm)
    e_lon, n_lat = transformer_to_geo.transform(e_utm, n_utm)

    # Output in GMT-style 3-line format
    print(f"{args.name}:")
    print(f"-R{w_lon:.2f}/{e_lon:.2f}/{s_lat:.2f}/{n_lat:.2f}")
    print(f"-R{w_utm}/{e_utm}/{s_utm}/{n_utm}")
    print(f"{utm_zone}")


if __name__ == "__main__":
    main()