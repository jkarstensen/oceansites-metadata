"""OceanSITES NetCDF files (by URL) → sources/files/<SITE>.json

Usage: python scripts/from_netcdf.py SITE URL [URL ...]

For files that hold many deployments in one time series (OceanSITES 1.4 style), each variable lists its
sensors as comma-separated attributes: sensor_name, sensor_serial_number, sensor_SeaVoX_L22_code,
sensor_data_start_date, sensor_data_end_date (plus sensor_depth or sensor_height). Each entry becomes a
"sensor period". build.py gives every OceanOPS deployment of the site the sensors that were in use
during it. Files from ships (CTD stations) are kept as site information, not as mooring instruments.
"""
import os
import re
import sys
import tempfile
import urllib.request

import netCDF4

from common import ROOT, save

VAR = {'AIRT': 'air temperature', 'RELH': 'relative humidity', 'CAPH': 'air pressure', 'ATMS': 'air pressure',
       'WSPD': 'wind', 'WDIR': 'wind', 'UWND': 'wind', 'VWND': 'wind', 'TEMP': 'temperature', 'PSAL': 'salinity',
       'CNDC': 'salinity', 'DOXY': 'oxygen', 'DOX2': 'oxygen', 'FLU2': 'chlorophyll fluorescence', 'CPHL': 'chlorophyll',
       'UCUR': 'current', 'VCUR': 'current', 'WCUR': 'current', 'PRES': 'pressure', 'SW': 'shortwave radiation',
       'LW': 'longwave radiation', 'RAIN': 'precipitation', 'PCO2': 'pCO2', 'PH': 'pH', 'NTRA': 'nitrate',
       'LATITUDE': 'position', 'LONGITUDE': 'position'}


def open_nc(url):
    try:
        return netCDF4.Dataset(url + '#mode=bytes')
    except Exception:
        fd, path = tempfile.mkstemp(suffix='.nc'); os.close(fd)
        urllib.request.urlretrieve(url, path)
        return netCDF4.Dataset(path)


def lst(v, attr_names):
    for a in attr_names:
        if a in v.ncattrs():
            return [x.strip() for x in str(v.getncattr(a)).split(',')]
    return []


def metres(s):
    m = re.search(r'(-?\d+(?:\.\d+)?)\s*m\b', s or '')
    return float(m.group(1)) if m else None


def day(s):
    m = re.match(r'(\d{4}-\d{2}-\d{2})', (s or '').strip())
    return m.group(1) if m else None


def main(site, urls):
    periods, files, info = [], [], {}
    for url in urls:
        ds = open_nc(url)
        g = {a: str(ds.getncattr(a)) for a in ds.ncattrs()}
        ship_based = bool(re.search(r'ship|vessel|research vessel|cruise', g.get('source', ''), re.I))
        files.append({'url': url, 'id': g.get('id'), 'title': g.get('title'), 'platform': g.get('platform_code'),
                      'source': g.get('source'), 'start': day(g.get('time_coverage_start')), 'end': day(g.get('time_coverage_end')),
                      'ship_based': ship_based})
        for k in ('wmo_platform_code', 'principal_investigator', 'institution', 'bottom_depth', 'data_assembly_center', 'project'):
            if g.get(k) and k not in info:
                info[k] = g[k]
        for n, v in ds.variables.items():
            names = lst(v, ['sensor_name'])
            if not names or n.endswith('_QC'):
                continue
            serials = lst(v, ['sensor_serial_number', 'sensor_serial number'])
            l22 = lst(v, ['sensor_SeaVoX_L22_code'])
            st = lst(v, ['sensor_data_start_date', 'sensor_data_start_time'])
            en = lst(v, ['sensor_data_end_date', 'sensor_data_end_time'])
            a = {x: str(v.getncattr(x)) for x in v.ncattrs()}
            depth = metres(a.get('sensor_depth') or a.get('sensor_deptht'))
            height = metres(a.get('sensor_height'))
            k = max(len(serials), len(st), 1)
            if len(names) == 1 and k > 1:
                names = names * k
            for i in range(k):
                periods.append({
                    'model': names[i] if i < len(names) else names[-1],
                    'l22': (l22[i] if i < len(l22) else (l22[-1] if l22 else None)) if (l22 and 'ZZZ' not in (l22[i] if i < len(l22) else l22[-1])) else None,
                    'serial': serials[i] if i < len(serials) else None,
                    'start': day(st[i]) if i < len(st) else None, 'end': day(en[i]) if i < len(en) else None,
                    'depth_m': depth, 'height_m': height, 'variable': VAR.get(n.split('_')[0], n.lower()),
                    'ship_based': ship_based, 'file': g.get('id') or url.rsplit('/', 1)[-1]})
        ds.close()
    # one entry per sensor (model, serial, depth, height) and period, with all its variables
    merged = {}
    for p in periods:
        key = (p['model'], p['serial'], p['depth_m'], p['height_m'], p['start'], p['end'], p['ship_based'])
        if key in merged:
            if p['variable'] not in merged[key]['variables']:
                merged[key]['variables'].append(p['variable'])
        else:
            q = dict(p); q['variables'] = [q.pop('variable')]
            merged[key] = q
    out = sorted(merged.values(), key=lambda p: (p['ship_based'], p['start'] or '', p['model']))
    save(os.path.join(ROOT, 'sources', 'files', site + '.json'),
         {'source': 'OceanSITES NetCDF files', 'site': site, 'site_info': info, 'files': files, 'sensor_periods': out, 'deployments': []})
    print(site, len(files), 'files,', len(out), 'sensor periods')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
