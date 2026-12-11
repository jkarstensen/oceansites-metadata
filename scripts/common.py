"""Shared helpers for the OceanSITES metadata store.

A deployment record (one per mooring deployment) looks the same in every source:

{
  "site": "NTAS", "name": "NTAS18",
  "oceanops": {"id": 1126935, "ref": "4800401_017"}, "wmo": "4800401",
  "programme": "OS-WHOI", "country": "United States", "status": "data retrieved",
  "deployed":  {"date": "2020-01-10", "lat": 14.74, "lon": -50.97, "cruise": "RB-20-01", "ship": "Ronald H. Brown", "ship_ices": "33RO"},
  "recovered": {"date": "2020-04-28", "cruise": "", "ship": "", "ship_ices": ""},
  "data_end": "2020-04-28", "water_depth_m": 5055, "pi": "Albert Plueddemann",
  "instruments": [{"model": "SBE 37", "l22": "TOOL1457", "serial": "11392", "depth_m": 4983,
                   "variables": ["temperature", "salinity"]}],
  "links": ["https://..."], "notes": ["buoy went adrift"]
}

Every field is optional; build.py merges the sources field by field.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS = {'OPERATIONAL': 'in water', 'REGISTERED': 'planned', 'INACTIVE': 'data retrieved', 'CLOSED': 'data retrieved'}

# ICES ship codes (ICES Platform Codes, vocabulary C17); OceanOPS ship refs are added on the fly
SHIPS_FILE = os.path.join(ROOT, 'vocab', 'ships.json')


def load_ships():
    with open(SHIPS_FILE) as f:
        return json.load(f)


def ship_from_cruise(cruise, ships):
    """Guess the ship from a cruise label (RB-20-01, EN590, PC 18-03, 06M320191029, Oceanus449-1)."""
    if not cruise:
        return None
    c = cruise.upper().replace('R/V ', '').replace('NOAA ', '')
    m = re.match(r'^([0-9]{2}[A-Z0-9]{2})(19|20)\d{6}', c)          # ICES cruise id: ship code + yyyymmdd
    if m and m.group(1) in ships['codes']:
        return m.group(1)
    for code, s in ships['codes'].items():
        for p in s.get('cruise_prefixes', []):
            if re.match(rf'^{re.escape(p.upper())}[\s\-_]?\d', c):
                return code
        if s['name'].upper().split(' ')[-1] in c:
            return code
    return None


def day(s):
    return (s or '')[:10] or None


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, indent=1, ensure_ascii=False, sort_keys=False)
        f.write('\n')


def deployment_number(name):
    m = re.search(r'(\d+)\D*$', name or '')
    return int(m.group(1)) if m else None
