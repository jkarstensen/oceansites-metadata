"""OceanSITES file headers (CDL, i.e. `ncdump -h`) → deployment records in sources/files/<SITE>.json.

Usage:
  python metadata/scripts/from_cdl.py NTAS https://uop.whoi.edu/currentprojects/NTAS/ntasarchive.html
  python metadata/scripts/from_cdl.py NTAS --cache cdl.json      # {url: cdl text} fetched earlier

Reads the global attributes (deployment number, dates, cruises, PI, water depth) and the
instrument variables (manufacturer, model, serial number) that OceanSITES files carry.
"""
import collections
import json
import os
import re
import sys
import urllib.parse
import urllib.request

from common import ROOT, deployment_number, save

UA = {'User-Agent': 'OceanSITES metadata harvester (projectoffice@oceansites.org)'}
VAR = {'AIRT': 'air temperature', 'RELH': 'relative humidity', 'ATMS': 'air pressure', 'LW': 'longwave radiation',
       'SW': 'shortwave radiation', 'RAIN': 'precipitation', 'UWND': 'wind', 'VWND': 'wind', 'WSPD': 'wind', 'WDIR': 'wind',
       'TEMP': 'temperature', 'PSAL': 'salinity', 'CNDC': 'salinity', 'UCUR': 'current', 'VCUR': 'current', 'CSPD': 'current',
       'CDIR': 'current', 'PRES': 'pressure', 'PRESS': 'pressure', 'DOX2': 'oxygen', 'DOXY': 'oxygen', 'CHLT': 'chlorophyll'}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read().decode('utf-8', 'replace')


def parse(x):
    """CDL text → ({var: (dims, {attr: value})}, {global attr: value})"""
    v, g = x.find('variables:'), x.find('// global attributes:')
    body = x[v:g if g > 0 else len(x)]
    out = collections.OrderedDict()
    for p in re.split(r'\n\t(?=(?:char|float|double|int|short|byte|string) \w+)', body)[1:]:
        hm = re.match(r'(char|float|double|int|short|byte|string) (\w+)(\(([^)]*)\))? ;', p)
        if not hm:
            continue
        attrs = {}
        for a in re.finditer(r'\t\t\w+:(\w+) = (.*?) ;\n(?=\t\t\w|\Z)', p[hm.end():] + '\n\t\tZ:', re.S):
            val = re.sub(r'"\s*,\s*\n\s*"', '', a.group(2).strip()).strip().strip('"')
            attrs[a.group(1)] = re.sub(r'\.$', '', val) if re.fullmatch(r'-?[\d.]+', val) else val
        out[hm.group(2)] = (hm.group(4) or '', attrs)
    glob = {}
    if g > 0:
        for a in re.finditer(r'\n\t\t:(\w+) = (.*?) ;(?=\n)', x[g:], re.S):
            glob[a.group(1)] = re.sub(r'\s+', ' ', re.sub(r'"\s*,\s*\n\s*"', '', a.group(2)).strip().strip('"'))
    return out, glob


def num(s):
    try:
        return float(re.sub(r'[^\d.\-]', '', str(s)))
    except ValueError:
        return None


def cruise(s):
    s = re.sub(r'^R/V [\w .]+?, cruise ', '', s or '').strip()
    return s or None


def main(site, src, cache=None):
    if cache:
        texts = json.load(open(cache))
    else:
        page = get(src)
        links = sorted({urllib.parse.urljoin(src, h) for h in re.findall(r'href="([^"]+\.cdl)"', page, re.I)})
        texts = {u: get(u) for u in links}
    deps = collections.OrderedDict()
    for url, text in sorted(texts.items()):
        V, G = parse(text)
        n = deployment_number(G.get('deployment_number', '')) or deployment_number(G.get('id', ''))
        if n is None:
            continue
        rec = deps.setdefault(n, {'site': site, 'name': f'{site}{n}', 'deployed': {}, 'recovered': {}, 'instruments': [], 'links': [], 'notes': []})
        fn = url.rsplit('/', 1)[-1]
        rec['links'].append(url)
        meteo = fn.endswith('_M.cdl')
        if meteo or not rec['deployed'].get('date'):
            rec['deployed'].update({k: v for k, v in {
                'date': (G.get('time_coverage_start') or '')[:10] or None,
                'lat': num(G.get('geospatial_lat_min')), 'lon': num(G.get('geospatial_lon_min')),
                'cruise': cruise(G.get('deployment_cruise') or G.get('platform_deployment_cruise_name'))}.items() if v is not None})
            if G.get('recovery_cruise'):
                rec['recovered']['cruise'] = cruise(G['recovery_cruise'])
            if G.get('time_coverage_end'):
                rec['data_end'] = G['time_coverage_end'][:10]
            if G.get('water_depth'):
                rec['water_depth_m'] = num(G['water_depth'])
            for k in ('principal_investigator', 'institution', 'wmo_platform_code'):
                if G.get(k):
                    rec[{'principal_investigator': 'pi', 'wmo_platform_code': 'wmo'}.get(k, k)] = G[k]
        # instruments
        dep = V.get('DEPTH', ('', {}))[1]
        d0, d1 = num(dep.get('valid_min') or G.get('geospatial_vertical_min')), num(dep.get('valid_max') or G.get('geospatial_vertical_max'))
        insts = {n_: a for n_, (dims, a) in V.items() if n_.startswith('INST') and ('model' in a or 'manufacturer' in a)}
        data = [(n_, a) for n_, (dims, a) in V.items() if 'TIME' in dims and n_ not in ('TIME', 'LATITUDE', 'LONGITUDE', 'DEPTH')
                and not n_.startswith(('INST', 'HEIGHT')) and not n_.endswith('_QC') and n_ in VAR]
        groups = collections.OrderedDict()
        for n_, a in data:
            key = a.get('instrument') if a.get('instrument') in insts else ('INST' if 'INST' in insts else None)
            groups.setdefault(key, set()).add(VAR[n_])
        m = re.search(r'deepTS-(SBE\w+?)-(\d+)', fn)
        for key, vs in groups.items():
            a = insts.get(key, {})
            model = ' '.join(x for x in (a.get('manufacturer', ''), a.get('model', '')) if x).strip()
            serial = str(a.get('SN', '') or '')
            if m and not model:
                model, serial = 'Sea-Bird ' + m.group(1).replace('SBE', 'SBE '), m.group(2)
            if meteo and vs & {'temperature', 'salinity'} and key in (None, 'INST', 'INST_STC'):
                depth, height = 1.0, None                               # sea surface sensors under the buoy
            elif meteo:
                depth, height = None, None                              # on the buoy tower; height in the data section
            else:
                depth, height = (d0 if d0 == d1 else None), None
            rec['instruments'].append({
                'model': model or '(not in file header)', 'serial': serial or None, 'depth_m': depth, 'height_m': height,
                'depth_range_m': [d0, d1] if (not meteo and d0 != d1) else None,
                'l22': a.get('SeaVoX_L22_code'), 'variables': sorted(vs), 'file': fn,
                'accuracy': a.get('accuracy'), 'mount': a.get('sensor_mount')})
    recs = list(deps.values())
    for r in recs:
        r['links'] = sorted(set(r['links']))
    save(os.path.join(ROOT, 'sources', 'files', site + '.json'), {'source': 'OceanSITES file headers', 'from': src, 'deployments': recs})
    print(site, len(recs), 'deployments,', sum(len(r['instruments']) for r in recs), 'instrument entries')


if __name__ == '__main__':
    a = sys.argv[1:]
    if '--cache' in a:
        i = a.index('--cache'); main(a[0], 'https://uop.whoi.edu/currentprojects/NTAS/ntasarchive.html' if a[0] == 'NTAS' else '', a[i + 1])
    else:
        main(a[0], a[1])
