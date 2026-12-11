import os
def get_site_dims(sitecode5):
    """
    Return bounding box and UTM limits from site_dims.txt for given 5-character site code.
    Equivalent to MATLAB function by Kurt Feigl (2021/10/18).
    """
    home = os.environ.get('HOME')
    fname = os.path.join(home, 'siteinfo', 'site_dims.txt')

    LIMITS = {}
    try:
        with open(fname, 'rt') as fid:
            lines = fid.readlines()

        i = 0
        while i < len(lines):
            tline = lines[i].strip()
            #if len(tline) == 6 and ':' in tline and tline[:5].lower() == sitecode5.lower():
            if tline.split('#', 1)[0].strip().lower() == f"{sitecode5.lower()}:":
                # Found matching site
                if i + 3 >= len(lines):
                    raise ValueError("Insufficient lines after match in file.")

                # Line 1: lat/lon
                latlon_line = lines[i+1].strip().replace('-R', '').replace('/', ',')
                lonMin, lonMax, latMin, latMax = map(float, latlon_line.split(','))
                LIMITS['lonMin'] = lonMin
                LIMITS['lonMax'] = lonMax
                LIMITS['latMin'] = latMin
                LIMITS['latMax'] = latMax

                # Line 2: UTM
                utm_line = lines[i+2].strip().replace('-R', '').replace('/', ',')
                Emin, Emax, Nmin, Nmax = map(float, utm_line.split(','))
                LIMITS['Emin'] = Emin
                LIMITS['Emax'] = Emax
                LIMITS['Nmin'] = Nmin
                LIMITS['Nmax'] = Nmax

                # Line 3: UTM zone
                utm_zone_line = lines[i+3].strip()
                LIMITS['UTMzone'] = int(utm_zone_line)
                break

            i += 1

        if not LIMITS:
            raise ValueError(f"Site code {sitecode5} not found in {fname}")

        return LIMITS

    except FileNotFoundError:
        raise FileNotFoundError(f"Could not open file named {fname}")