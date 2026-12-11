"""Merge all sources into one record per deployment, check them, and publish metadata/api/.

Usage: python metadata/scripts/build.py

Sources, highest priority first (a field is taken from the first source that has it):
  curated/*.yaml            corrections and additions by the Project Office or the PIs
  sources/files/            OceanSITES file headers (CDL/NetCDF) from the data centres and PI archives
  sources/oceanops_export/  OceanOPS platform exports (CSV) sent in by PIs
  sources/oceanops/         OceanOPS, harvested daily
Every merged field records which source it came from (provenance).
"""
import csv
import datetime as dt
import glob
import io
import json
import os
import re

import yaml

from common import ROOT, load_ships, save, ship_from_cruise

PRIO = [('curated', 'Project Office / PI'), ('files', 'data files'), ('oceanops_export', 'OceanOPS export'), ('oceanops', 'OceanOPS')]
NESTED = ('deployed', 'recovered')
SCALARS = ('wmo', 'programme', 'country', 'platform_type', 'status', 'data_end', 'water_depth_m', 'pi', 'institution', 'ending_cause')
API = os.path.join(ROOT, 'api')


SITE_FILES = {}   # site -> {'periods': [...], 'info': {...}, 'files': [...]} from multi-deployment NetCDF files


def load():
    recs = []
    for src, _ in PRIO:
        if src == 'curated':
            for p in sorted(glob.glob(os.path.join(ROOT, 'curated', '*.yaml'))):
                y = yaml.safe_load(open(p)) or {}
                for name, d in (y.get('deployments') or {}).items():
                    d = dict(d or {}); d.setdefault('site', y.get('site')); d['name'] = str(name)
                    recs.append((src, d))
        else:
            for p in sorted(glob.glob(os.path.join(ROOT, 'sources', src, '*.json'))):
                j = json.load(open(p))
                if j.get('sensor_periods'):
                    SITE_FILES[j['site']] = {'periods': j['sensor_periods'], 'info': j.get('site_info', {}), 'files': j.get('files', [])}
                for d in j.get('deployments', []):
                    recs.append((src, d))
    return recs


def norm(s):
    return re.sub(r'[^A-Z0-9]', '', (s or '').upper())


def group(recs, aliases):
    """Assign every source record to one deployment.
    OceanOPS records are one deployment each (keyed by OceanOPS ref and site). Other records join one by
    OceanOPS ref, then by name if that name is unique at the site, then by deployment date (within 3 days)."""
    groups, by_ref = [], {}
    by_name = {}
    order = [s for s, _ in PRIO]

    def close(a, b):
        return a and b and abs((dt.date.fromisoformat(a[:10]) - dt.date.fromisoformat(b[:10])).days) <= 3

    for src, d in sorted(recs, key=lambda x: order.index(x[0]), reverse=True):   # OceanOPS first
        site = aliases.get(d.get('site'), d.get('site'))
        ref = (d.get('oceanops') or {}).get('ref')
        key = (ref, norm(site)) if ref else None          # a platform can be linked to several sites
        dd = (d.get('deployed') or {}).get('date')
        g = by_ref.get(key) if key else None
        if g is None and src != 'oceanops':
            cands = by_name.get((norm(site), norm(d.get('name'))), [])
            if len(cands) == 1:
                g = cands[0]
            else:
                pool = cands or [c for c in groups if norm(c['_site']) == norm(site)]
                hits = [c for c in pool if close(c['_date'], dd)]
                if len(hits) == 1:
                    g = hits[0]
        if g is None:
            g = {'_site': site, '_date': dd, '_src': []}
            groups.append(g)
        g['_src'].append((src, d))
        if key:
            by_ref[key] = g
        if d.get('name'):
            lst = by_name.setdefault((norm(site), norm(d['name'])), [])
            if g not in lst:
                lst.append(g)
    return groups


def merge(g, ships):
    srcs = sorted(g['_src'], key=lambda x: [s for s, _ in PRIO].index(x[0]))
    label = dict(PRIO)
    out, prov = {'site': None, 'site_id': None, 'name': None, 'oceanops': None}, {}
    for k in ('site_id', 'oceanops'):
        for s, d in srcs:
            if d.get(k):
                out[k] = d[k]; break
    oo = next((d for s, d in srcs if s == 'oceanops'), None)
    out['site'] = oo['site'] if oo else g['_site']
    if oo and oo.get('platform_type'):
        out['platform_type'] = oo['platform_type']
    out['name'] = next((d['name'] for s, d in srcs if d.get('name')), None)
    for k in SCALARS:
        for s, d in srcs:
            if d.get(k) not in (None, '', []):
                out[k] = d[k]; prov[k] = label[s]; break
    for k in NESTED:
        out[k] = {}
        for f in ('date', 'lat', 'lon', 'cruise', 'ship', 'ship_ices'):
            for s, d in srcs:
                v = (d.get(k) or {}).get(f)
                if v not in (None, ''):
                    out[k][f] = v; prov[f'{k}.{f}'] = label[s]; break
        # ship from the cruise label, ship name from the ICES code
        if not out[k].get('ship_ices') and out[k].get('cruise'):
            c = ship_from_cruise(out[k]['cruise'], ships)
            if c:
                out[k]['ship_ices'] = c; prov[f'{k}.ship_ices'] = 'derived from cruise name'
        code = out[k].get('ship_ices')
        if code and code in ships['codes']:
            if not out[k].get('ship') or prov.get(f'{k}.ship') == 'OceanOPS':
                out[k]['ship'] = ships['codes'][code]['name']; prov.setdefault(f'{k}.ship', 'ICES code')
        elif code and code in ships['oceanops'] and not out[k].get('ship'):
            out[k]['ship'] = ships['oceanops'][code]; prov[f'{k}.ship'] = 'OceanOPS ship list'
    for s, d in srcs:
        if d.get('instruments'):
            out['instruments'] = d['instruments']; prov['instruments'] = label[s]; break
    else:
        out['instruments'] = []
    sf = SITE_FILES.get(out['site']) or SITE_FILES.get(g['_site'])
    if sf and prov.get('instruments') in (None, 'OceanOPS') and out['deployed'].get('date'):
        a, b = out['deployed']['date'], out['recovered'].get('date') or out.get('data_end') or a
        use = [dict(p) for p in sf['periods'] if not p.get('ship_based') and (p.get('start') or '0') < b and (p.get('end') or '9999') > a]
        if use:
            for p in use:
                p.pop('ship_based', None)
            n_oo = len(out['instruments'])
            out['instruments'] = use; prov['instruments'] = 'data files'
            srcs.append(('files', {'instruments': use}))
        for f in sf['files']:
            if not f.get('ship_based') and (f.get('start') or '0') <= b and (f.get('end') or '9999') >= a:
                out.setdefault('_file_links', []).append(f['url'])
        info = sf['info']
        if not out.get('pi') and info.get('principal_investigator'):
            out['pi'] = info['principal_investigator']; prov['pi'] = 'data files'
        if not out.get('water_depth_m') and info.get('bottom_depth'):
            m = re.search(r'\d+(\.\d+)?', info['bottom_depth'])
            if m:
                out['water_depth_m'] = float(m.group(0)); prov['water_depth_m'] = 'data files'
    cnt = {}
    for s, d in srcs:
        if 'instruments' in d:
            cnt[label[s]] = max(cnt.get(label[s], 0), len(d.get('instruments') or []))
    out['instrument_counts'] = cnt
    out['links'] = sorted({l for s, d in srcs for l in d.get('links') or []} | set(out.pop('_file_links', [])))
    out['notes'] = [n for s, d in srcs for n in (d.get('notes') or ([d['note']] if d.get('note') else []))]
    out['sources'] = sorted({label[s] for s, d in srcs}, key=[l for _, l in PRIO].index)
    out['provenance'] = prov
    out['issues'] = check(out)
    out['_oceanops'] = oo
    return out


PLACE = re.compile(r'unknown|^n/?a$|^-$|^0+$', re.I)


def check(r):
    iss = []
    if r.get('platform_type') and re.search(r'float|svp|drift|glider|ship|vessel', r['platform_type'], re.I):
        iss.append(f"a {r['platform_type'].lower()} (not a fixed platform) is assigned to this site")
    today = dt.date.today().isoformat()
    dep, rec = r['deployed'], r['recovered']
    if not dep.get('date'):
        iss.append('no deployment date')
    if not dep.get('cruise'):
        iss.append('no deployment cruise name')
    if not dep.get('ship_ices'):
        iss.append('no ICES code for the deployment ship')
    if r.get('status') == 'data retrieved':
        if not rec.get('date'):
            iss.append('recovered, but no recovery date')
        if not rec.get('cruise'):
            iss.append('no recovery cruise name')
        if rec.get('cruise') and not rec.get('ship_ices'):
            iss.append('no ICES code for the recovery ship')
    if r.get('status') == 'in water' and dep.get('date') and dep['date'] < str(int(today[:4]) - 3):
        iss.append('in the water for more than 3 years: still deployed?')
    if dep.get('date') and rec.get('date') and rec['date'] < dep['date']:
        iss.append('recovery date before deployment date')
    ins = r['instruments']
    if not ins:
        iss.append('no instruments registered')
    else:
        n_ser = sum(1 for i in ins if not i.get('serial') or PLACE.search(str(i.get('serial'))))
        n_mod = sum(1 for i in ins if not i.get('model') and not i.get('l22'))
        n_var = sum(1 for i in ins if not [v for v in i.get('variables') or [] if v])
        n_pos = sum(1 for i in ins if i.get('depth_m') is None and i.get('height_m') is None and not i.get('depth_range_m') and not i.get('mount'))
        if n_ser: iss.append(f'{n_ser} instrument(s) without serial number')
        if n_mod: iss.append(f'{n_mod} instrument(s) without model')
        if n_var: iss.append(f'{n_var} instrument(s) without measured variables')
        if n_pos: iss.append(f'{n_pos} instrument(s) without depth or height')
    c = r['instrument_counts']
    if len(set(c.values())) > 1:
        iss.append('instrument counts differ between sources: ' + ', '.join(f'{k} {v}' for k, v in c.items()))
    return iss


def oceanops_updates(r):
    """What OceanOPS should change, as rows: field, OceanOPS now, proposed, source."""
    oo = r.get('_oceanops')
    if not oo:
        return []
    rows = []
    for k in NESTED:
        for f in ('cruise', 'ship_ices', 'date'):
            new, old = r[k].get(f), (oo.get(k) or {}).get(f)
            src = r['provenance'].get(f'{k}.{f}')
            if new and src != 'OceanOPS' and str(new) != str(old or ''):
                if f == 'date' and old and abs((dt.date.fromisoformat(old) - dt.date.fromisoformat(new)).days) <= 2:
                    continue
                rows.append([f'{k} {f}'.replace('ship_ices', 'ship (ICES code)'), old or '', new, src])
    n_oo = len(oo.get('instruments') or [])
    if r['provenance'].get('instruments') not in (None, 'OceanOPS') and len(r['instruments']) > n_oo:
        rows.append(['instruments', f'{n_oo} registered', f"{len(r['instruments'])} in {r['provenance']['instruments']}", r['provenance']['instruments']])
    return rows


def to_csv(path, header, rows):
    with open(path, 'w', newline='') as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)


def main():
    ships = load_ships()
    p = os.path.join(ROOT, 'vocab', 'ships_oceanops.json')
    ships['oceanops'] = json.load(open(p)) if os.path.exists(p) else {}
    for code, name in ships['oceanops'].items():
        ships['codes'].setdefault(code, {'name': name, 'cruise_prefixes': []})
    al = os.path.join(ROOT, 'vocab', 'site_aliases.json')
    aliases = json.load(open(al))['aliases'] if os.path.exists(al) else {}
    recs = [merge(g, ships) for g in group(load(), aliases)]
    recs.sort(key=lambda r: (r['site'] or '', r['deployed'].get('date') or '', r['name'] or ''))
    os.makedirs(os.path.join(API, 'sites'), exist_ok=True)
    for f in glob.glob(os.path.join(API, 'sites', '*.json')):
        os.remove(f)
    by_site, upd, dep_rows, ins_rows, qa_rows = {}, [], [], [], []
    for r in recs:
        by_site.setdefault(r['site'] or 'unknown', []).append(r)
        for row in oceanops_updates(r):
            upd.append([r['site'], r['name'], (r['oceanops'] or {}).get('ref', ''), *row])
        d, v = r['deployed'], r['recovered']
        dep_rows.append([r['site'], r['name'], (r['oceanops'] or {}).get('ref', ''), r.get('status', ''), d.get('date', ''), d.get('lat', ''), d.get('lon', ''),
                         d.get('cruise', ''), d.get('ship', ''), d.get('ship_ices', ''), v.get('date', ''), v.get('cruise', ''), v.get('ship', ''), v.get('ship_ices', ''),
                         r.get('water_depth_m', ''), r.get('pi', ''), r.get('programme', ''), len(r['instruments']), '; '.join(r['sources']), len(r['issues'])])
        for i in r['instruments']:
            ins_rows.append([r['site'], r['name'], i.get('model', ''), i.get('l22', '') or '', i.get('serial', '') or '', i.get('depth_m', '') if i.get('depth_m') is not None else '',
                             i.get('height_m', '') if i.get('height_m') is not None else '', '; '.join(x for x in i.get('variables') or [] if x)])
        for x in r['issues']:
            qa_rows.append([r['site'], r['name'], (r['oceanops'] or {}).get('ref', ''), x])
    sites = []
    for site, rs in sorted(by_site.items()):
        for r in rs:
            r.pop('_oceanops', None)
        fn = re.sub(r'[^A-Za-z0-9_-]', '_', site)
        save(os.path.join(API, 'sites', fn + '.json'), {'site': site, 'deployments': rs})
        sites.append({'site': site, 'site_id': rs[0].get('site_id'), 'file': f'sites/{fn}.json', 'deployments': len(rs),
                      'first': min((r['deployed'].get('date') or '9999') for r in rs)[:4], 'last': max((r['deployed'].get('date') or '') for r in rs)[:4],
                      'in_water': sum(r.get('status') == 'in water' for r in rs),
                      'sources': sorted({s for r in rs for s in r['sources']}, key=[l for _, l in PRIO].index),
                      'issues': sum(len(r['issues']) for r in rs), 'oceanops_updates': sum(1 for u in upd if u[0] == site)})
    now = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    save(os.path.join(API, 'sites.json'), {'generated': now, 'sites': sites})
    to_csv(os.path.join(API, 'deployments.csv'), ['site', 'deployment', 'oceanops_ref', 'status', 'deployed', 'lat', 'lon', 'deployment_cruise', 'deployment_ship',
           'deployment_ship_ices', 'recovered', 'recovery_cruise', 'recovery_ship', 'recovery_ship_ices', 'water_depth_m', 'pi', 'programme', 'instruments', 'sources', 'issues'], dep_rows)
    to_csv(os.path.join(API, 'instruments.csv'), ['site', 'deployment', 'model', 'l22', 'serial', 'depth_m', 'height_m', 'variables'], ins_rows)
    to_csv(os.path.join(API, 'issues.csv'), ['site', 'deployment', 'oceanops_ref', 'issue'], qa_rows)
    to_csv(os.path.join(API, 'oceanops_updates.csv'), ['site', 'deployment', 'oceanops_ref', 'field', 'oceanops_now', 'proposed', 'source'], upd)
    save(os.path.join(API, 'index.json'), {
        'name': 'OceanSITES metadata', 'generated': now, 'licence': 'CC BY 4.0', 'contact': 'projectoffice@oceansites.org',
        'sources': [l for _, l in PRIO], 'sites': len(sites), 'deployments': len(recs), 'instruments': len(ins_rows),
        'issues': len(qa_rows), 'oceanops_updates': len(upd),
        'files': {'sites': 'sites.json', 'site': 'sites/<SITE>.json', 'deployments': 'deployments.csv', 'instruments': 'instruments.csv',
                  'issues': 'issues.csv', 'oceanops_updates': 'oceanops_updates.csv'}})
    print(f'{len(sites)} sites, {len(recs)} deployments, {len(ins_rows)} instruments, {len(qa_rows)} issues, {len(upd)} proposed OceanOPS updates')


if __name__ == '__main__':
    main()
