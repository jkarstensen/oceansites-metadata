"""OceanOPS platform export (the semicolon CSV that the OceanOPS website gives for one platform)
→ deployment record in sources/oceanops_export/<SITE>.json (records are added or replaced by name).

Usage: python metadata/scripts/from_oceanops_csv.py export.csv [more.csv ...]

The export packs all sensors into semicolon lists. Their order is the only link between models,
serials and heights, and the lists are not always complete: the numbered instrument list in the
WEBLINKS NAMES column is used to find instruments that are missing from the sensor lists.
"""
import csv
import json
import os
import re
import sys

from common import ROOT, save

PLACEHOLDER = re.compile(r'unknown_serialnumber|^unknown$', re.I)


def split(s):
    return [x.strip() for x in (s or '').split(';')]


def one(path):
    row = next(csv.DictReader(open(path, encoding='utf-8-sig'), delimiter=';'))
    models, serials, heights = split(row['SENSOR MODELS']), split(row['SENSOR SERIALS']), split(row['SENSOR HEIGHTS'])
    listed = []
    for nm in split(row.get('WEBLINKS NAMES')):
        m = re.match(r'Data for Instrument (\d+) \(Height: (-?\d+) / Serial number: (.*)\)', nm)
        if m:
            listed.append((int(m.group(1)), float(m.group(2)), m.group(3).strip()))
    inst, issues = [], []
    for i, mdl in enumerate(models):
        if not mdl:
            continue
        ser = serials[i] if i < len(serials) else ''
        m = re.match(r'(.*?) with sn: (.*)', ser)
        model_text = None
        if m:
            model_text, ser = m.group(1), m.group(2)
        h = float(heights[i]) if i < len(heights) and heights[i] else None
        inst.append({'model': model_text or ('' if re.match(r'TOOL\d{4}$', mdl) else mdl.replace('_', ' ')),
                     'l22': mdl if re.match(r'TOOL\d{4}$', mdl) else None,
                     'serial': None if PLACEHOLDER.search(ser or '') else (ser or None),
                     'depth_m': -h if h is not None and h <= 0 else None, 'height_m': h if h is not None and h > 0 else None,
                     'variables': []})
    # instruments named in the numbered list but missing from the sensor lists
    have = {(i['serial'], i['depth_m']) for i in inst}
    for n, h, ser in listed:
        s = None if PLACEHOLDER.search(ser) else ser
        if (s, -h if h <= 0 else None) not in have and not (s is None and any(i['serial'] is None and i['depth_m'] == -h for i in inst)):
            inst.append({'model': '', 'l22': None, 'serial': s, 'depth_m': -h if h < 0 else None,
                         'height_m': None if h < 0 else h, 'variables': [], 'note': f'instrument {n:02d}: in the instrument list, missing from the sensor list'})
            issues.append(f'instrument {n:02d} ({ser}, {abs(h):g} m) is missing from the sensor list')
    inst.sort(key=lambda i: (i['depth_m'] if i['depth_m'] is not None else -1))
    wd = float(row['WATER DEPTH']) if row.get('WATER DEPTH') else None
    rec = {
        'site': row['SITE NAME'], 'name': row['NAME'],
        'oceanops': {'id': row['ID'], 'ref': row['REFERENCE']}, 'wmo': row.get('WMO') or None,
        'programme': row.get('PROGRAM'), 'pi': row.get('PRINCIPAL INVESTIGATOR'),
        'deployed': {'date': (row.get('DEPLOYMENT DATE') or '')[:10] or None, 'lat': float(row['DEPLOYMENT LAT']), 'lon': float(row['DEPLOYMENT LON']),
                     'cruise': row.get('CRUISE') or None, 'ship_ices': row.get('DEPLOYMENT SHIP') or None},
        'recovered': {'date': (row.get('RETRIEVAL END DATE') or row.get('RETRIEVAL START DATE') or '')[:10] or None,
                      'cruise': row.get('RETRIEVAL CRUISE') or None, 'ship_ices': row.get('RETRIEVAL SHIP') or None},
        'water_depth_m': abs(wd) if wd is not None else None,
        'ending_cause': row.get('ENDING CAUSE') or None,
        'categories': [c.strip() for c in (row.get('CATEGORIES') or '').split(',') if c.strip()],
        'instruments': inst, 'notes': issues,
    }
    return rec


def main(paths):
    for p in paths:
        rec = one(p)
        out = os.path.join(ROOT, 'sources', 'oceanops_export', rec['site'] + '.json')
        cur = json.load(open(out)) if os.path.exists(out) else {'source': 'OceanOPS platform export (CSV)', 'deployments': []}
        cur['deployments'] = [d for d in cur['deployments'] if d['name'] != rec['name']] + [rec]
        cur['deployments'].sort(key=lambda d: d['deployed']['date'] or '')
        save(out, cur)
        print(rec['site'], rec['name'], len(rec['instruments']), 'instruments;', '; '.join(rec['notes']) or 'no issues')


if __name__ == '__main__':
    main(sys.argv[1:])
