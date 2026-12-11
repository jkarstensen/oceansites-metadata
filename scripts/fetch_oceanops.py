"""Download OceanSITES platform metadata from the OceanOPS API.

Writes one raw JSON file with
  - platforms: every OceanOPS platform tagged with the OceanSITES network,
    with deployment, recovery, programme, country, model, site links and
    instruments (ptfVariables: serial number, height, variable, sensor model)
  - sites_ogc: the OceanOPS site list (id, short name)
  - oceansites_locations: per-platform site labels from the OceanSITES layer

Usage: python scripts/fetch_oceanops.py raw.json
Standard library only. Data: OceanOPS (https://www.ocean-ops.org), credit required.
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE = "https://www.ocean-ops.org"
UA = {"User-Agent": "oceansites-website-metrics/1.0 (+https://www.oceansites.org)"}
INCLUDE = [
    "id", "ref", "name", "endingDate", "ptfStatus.name",
    "ptfDepl.lat", "ptfDepl.lon", "ptfDepl.deplDate", "ptfDepl.cruiseName", "ptfDepl.maxMooringDepth",
    "ptfDepl.ship.name", "ptfDepl.ship.ref",
    "retrieval.cruiseName", "retrieval.startDate", "retrieval.ship.name", "retrieval.ship.ref",
    "program.nameShort", "program.country.name", "ptfModel.name", "ptfModel.ptfType.name",
    {"sitePtfs": ["siteId"]}, {"ptfVariables": ["serialNo", "height"]},
    "ptfVariables.variable.name", "ptfVariables.sensorModel.name",
    "networkPtfs.network.nameShort", "wmos.wmo",
]
PAGE = 500


def get_json(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network hiccup: wait and retry
            if i == tries - 1:
                raise
            print(f"retry {i + 1} after error: {e}", file=sys.stderr)
            time.sleep(10 * (i + 1))


def platforms():
    exp = json.dumps(["networkPtfs.network.name='OceanSITES'"])
    inc = json.dumps(INCLUDE)
    out, start, total = [], 0, None
    while total is None or start < total:
        q = urllib.parse.urlencode({"exp": exp, "include": inc, "sort": "id", "start": start, "limit": PAGE})
        page = get_json(f"{BASE}/api/1/data/platform?{q}")
        total = page["total"]
        out += page["data"]
        start += PAGE
        print(f"platforms {len(out)}/{total}", file=sys.stderr)
    return out


def ogc_sites():
    page = get_json(f"{BASE}/arcgis/rest/services/OceanOPS/Sites/OGCFeatureServer/collections/0/items?f=json&limit=1000")
    return [{"id": int(f["id"]), **f["properties"]} for f in page["features"]]


def oceansites_locations():
    out, off = [], 0
    fields = "ptf_id,ptf_ref,site_name,oceansites_ref,name,ptf_status,depl_date"
    while True:
        q = urllib.parse.urlencode({"where": "1=1", "outFields": fields, "returnGeometry": "false", "f": "json",
                                    "resultRecordCount": 2000, "resultOffset": off})
        page = get_json(f"{BASE}/arcgis/rest/services/OceanSITES/OceanSITESLocations/FeatureServer/0/query?{q}")
        feats = [f["attributes"] for f in page.get("features", [])]
        out += feats
        if len(feats) < 2000:
            return out
        off += 2000


def main(path):
    data = {
        "retrieved": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": f"{BASE}/api/1/data/platform exp=[\"networkPtfs.network.name='OceanSITES'\"]",
        "include": INCLUDE,
        "platforms": platforms(),
        "sites_ogc": ogc_sites(),
        "oceansites_locations": oceansites_locations(),
    }
    if len(data["platforms"]) < 1000:
        sys.exit(f"Only {len(data['platforms'])} platforms returned; keeping the previous snapshot.")
    with open(path, "w") as f:
        json.dump(data, f)
    print(f"wrote {path}: {len(data['platforms'])} platforms", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "raw.json")
