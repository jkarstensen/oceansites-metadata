# OceanSITES metadata store

One record per mooring deployment: dates, position, cruises and ships (with ICES codes), PI, and the
instruments with model, SeaVoX L22 code, serial number, depth and measured variables. Records are
merged automatically from what already exists, checked, and published as open CSV/JSON in `api/`.

PIs do not have to maintain anything here. Information is collected automatically; people only add
what no file or database knows, and they can do that by email to projectoffice@oceansites.org.

## How it works

```
OceanOPS (daily) ─────────────┐
OceanOPS CSV exports ─────────┤
OceanSITES file headers ──────┼──► build.py ──► api/  (CSV, JSON, issues, updates for OceanOPS)
  (weekly, archives.json)     │     merge + check
curated/*.yaml (Project Office)┘
```

| Layer | Folder | Written by | Priority |
|---|---|---|---|
| Corrections and additions | `curated/<SITE>.yaml` | Project Office (from PI emails) | 1 (wins) |
| OceanSITES file headers (CDL/NetCDF) | `sources/files/` | `scripts/from_cdl.py` and `scripts/from_netcdf.py`, weekly, for the servers in `archives.json` | 2 |
| OceanOPS platform exports (CSV) | `sources/oceanops_export/` | `scripts/from_oceanops_csv.py`, when a PI sends one | 3 |
| OceanOPS | `sources/oceanops/` | `scripts/from_oceanops.py`, daily | 4 |

`scripts/build.py` takes each field from the highest-priority source that has it and records where it
came from (`provenance`). It derives ship ICES codes from cruise names (`vocab/ships.json`) and lists
open issues: missing cruises or ship codes, instruments without serial number, model, depth or
variables, sources that disagree, floats assigned to a mooring site, and moorings that seem to have
been in the water for too long.

## Output (`api/`)

| File | Content |
|---|---|
| `index.json` | counts, sources, file list |
| `sites.json` | one entry per site, with counts of issues and proposed OceanOPS updates |
| `sites/<SITE>.json` | full deployment records with provenance |
| `deployments.csv` | one row per deployment |
| `instruments.csv` | one row per instrument |
| `issues.csv` | open questions per deployment |
| `oceanops_updates.csv` | what OceanOPS should add or change, field by field, with the source |

OceanOPS can read `oceanops_updates.csv` (or the JSON records) to fill its database.

## Adding a correction

Edit `curated/<SITE>.yaml`. Only the fields that change are needed; the deployment is named as on the
website (OceanOPS name, e.g. `NTAS13`):

```yaml
site: NTAS
deployments:
  NTAS13:
    deployed: {ship: Ronald H. Brown, ship_ices: 33RO}
    note: deployed on RB-13-05, not Endeavor as in OceanOPS
```

Fields: `status`, `pi`, `wmo`, `programme`, `water_depth_m`, `data_end`, `deployed` and `recovered`
(`date`, `lat`, `lon`, `cruise`, `ship`, `ship_ices`), `instruments` (list of `model`, `l22`, `serial`,
`depth_m` or `height_m`, `variables`), `note`.

NetCDF files that hold many deployments in one series (OceanSITES 1.4: comma-separated `sensor_name`,
`sensor_serial_number`, `sensor_data_start_date`, … per variable) are split into sensor periods, and each
OceanOPS deployment of the site gets the sensors that were in use during it.

Other names of a site (in files or exports) go in `vocab/site_aliases.json`; ships in `vocab/ships.json`;
new file archives in `archives.json`.

## Running it

```
pip install pyyaml
python scripts/fetch_oceanops.py raw.json
python scripts/from_oceanops.py raw.json
python scripts/from_cdl.py NTAS https://uop.whoi.edu/currentprojects/NTAS/ntasarchive.html
python scripts/from_oceanops_csv.py export.csv
python scripts/build.py
```

The GitHub Action in `.github/workflows/update.yml` runs these steps every day, and again whenever a
correction, a vocabulary, the archive list or a script changes. The browse page on the website
(<https://www.oceansites.org/metadata/>) reads `api/` from this repository.

Licence of the published metadata: CC BY 4.0. Contact: projectoffice@oceansites.org
