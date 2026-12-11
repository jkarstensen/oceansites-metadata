"""OceanOPS → deployment records, one file per site in sources/oceanops/.

Usage: python metadata/scripts/from_oceanops.py raw.json
raw.json is written by scripts/fetch_oceanops.py (the daily website update).
"""
import collections
import json
import os
import sys

from common import ROOT, STATUS, day, save


def main(raw_path):
    raw = json.load(open(raw_path))
    # site names as on the website (scripts/metrics.py): most common OceanSITES label, else the OceanOPS short name
    ogc = {s['id']: s.get('name_short') for s in raw.get('sites_ogc', [])}
    loc = {l['ptf_id']: l for l in raw.get('oceansites_locations', [])}
    tok = collections.defaultdict(collections.Counter)
    for p in raw['platforms']:
        l = loc.get(p['id'])
        if l and l.get('site_name'):
            for x in p.get('sitePtfs') or []:
                for t in l['site_name'].split(';'):
                    tok[x['siteId']][t.strip()] += 1
    sites = {i: (tok[i].most_common(1)[0][0] if tok[i] else ogc.get(i) or f'Site {i}') for i in set(ogc) | set(tok)}
    by_site = collections.defaultdict(list)
    ships = {}
    for p in raw['platforms']:
        d = p.get('ptfDepl') or {}
        r = p.get('retrieval') or {}
        ds, rs = d.get('ship') or {}, r.get('ship') or {}
        for s in (ds, rs):
            if s.get('ref') and s.get('name'):
                ships[s['ref']] = s['name'].title()
        instruments = []
        for v in p.get('ptfVariables') or []:
            h = v.get('height')
            instruments.append({
                'model': (v.get('sensorModel') or {}).get('name') or '',
                'serial': v.get('serialNo') or '',
                'depth_m': round(-h, 1) if isinstance(h, (int, float)) and h <= 0 else None,
                'height_m': round(h, 1) if isinstance(h, (int, float)) and h > 0 else None,
                'variables': [(v.get('variable') or {}).get('name') or ''],
            })
        # one entry per physical sensor: merge variables of the same model, serial and depth
        merged = collections.OrderedDict()
        for i in instruments:
            k = (i['model'], i['serial'], i['depth_m'], i['height_m'])
            if k in merged:
                merged[k]['variables'] = sorted(set(merged[k]['variables'] + i['variables']))
            else:
                merged[k] = i
        rec = {
            'name': p.get('name') or p.get('ref'),
            'oceanops': {'id': p['id'], 'ref': p.get('ref')},
            'wmo': ','.join(sorted({w.get('wmo') for w in p.get('wmos') or [] if w.get('wmo')})) or None,
            'programme': (p.get('program') or {}).get('nameShort'),
            'country': ((p.get('program') or {}).get('country') or {}).get('name'),
            'platform_type': ((p.get('ptfModel') or {}).get('ptfType') or {}).get('name'),
            'status': STATUS.get((p.get('ptfStatus') or {}).get('name'), (p.get('ptfStatus') or {}).get('name')),
            'deployed': {'date': day(d.get('deplDate')), 'lat': d.get('lat'), 'lon': d.get('lon'),
                         'cruise': d.get('cruiseName') or None, 'ship': (ds.get('name') or '').title() or None, 'ship_ices': ds.get('ref') or None},
            'recovered': {'date': day(r.get('startDate')) or day(p.get('endingDate')), 'cruise': r.get('cruiseName') or None,
                          'ship': (rs.get('name') or '').title() or None, 'ship_ices': rs.get('ref') or None},
            'water_depth_m': d.get('maxMooringDepth'),
            'instruments': list(merged.values()),
        }
        for x in p.get('sitePtfs') or [{'siteId': None}]:
            site = sites.get(x['siteId']) or 'unknown'
            by_site[site].append(dict(site=site, site_id=x['siteId'], **rec))
    out = os.path.join(ROOT, 'sources', 'oceanops')
    for f in os.listdir(out) if os.path.isdir(out) else []:     # sites that left OceanOPS do not linger
        if f.endswith('.json'):
            os.remove(os.path.join(out, f))
    for site, recs in by_site.items():
        recs.sort(key=lambda r: (r['deployed']['date'] or '', r['name'] or ''))
        save(os.path.join(out, safe(site) + '.json'), {'source': 'OceanOPS', 'retrieved': raw.get('retrieved'), 'deployments': recs})
    save(os.path.join(ROOT, 'vocab', 'ships_oceanops.json'), dict(sorted(ships.items())))
    print(len(by_site), 'sites,', sum(map(len, by_site.values())), 'deployments')


def safe(name):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in name)


if __name__ == '__main__':
    main(sys.argv[1])
