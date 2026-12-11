"""Print the header (dimensions, variables with attributes, global attributes) of NetCDF files given by URL.
Usage: python scripts/dump_netcdf.py URL [URL ...]   (needs netCDF4; reads by byte ranges where the server allows)"""
import os
import sys
import tempfile
import urllib.request

import netCDF4


def open_nc(url):
    try:
        return netCDF4.Dataset(url + '#mode=bytes')
    except Exception:
        fd, path = tempfile.mkstemp(suffix='.nc'); os.close(fd)
        urllib.request.urlretrieve(url, path)
        return netCDF4.Dataset(path)


for url in sys.argv[1:]:
    ds = open_nc(url)
    print('=' * 20, url)
    print('dimensions:', {k: len(v) for k, v in ds.dimensions.items()})
    for n, v in ds.variables.items():
        print(f'  {v.dtype} {n}{v.dimensions}')
        for a in v.ncattrs():
            print(f'      {n}:{a} = {str(v.getncattr(a))[:300]!r}')
        if n.upper().startswith('INST') or n.upper().startswith('SENSOR') or v.dtype == str or str(v.dtype).startswith('|S'):
            try:
                print('      values:', str(netCDF4.chartostring(v[:]) if str(v.dtype).startswith('|S') else v[:])[:600])
            except Exception as e:
                print('      values: ?', e)
    for a in ds.ncattrs():
        print(f'  :{a} = {str(ds.getncattr(a))[:400]!r}')
    ds.close()
