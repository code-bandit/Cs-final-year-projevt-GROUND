# GROUND

A weakly supervised, physics-constrained and uncertainty-calibrated framework for estimating local flood impact risk in a data-scarce West African city.

The project handbook (`../GROUND_Development_Guide.md`) is the specification. Section numbers in code comments (for example `§2.1`) refer to Part B of the handbook.

## Status

Milestone 0–1 foundation:

| Area | State |
|---|---|
| Pilot area | Yaba–Bariga, Lagos (D-001): 55 cells at H3 resolution 8, 14 CV blocks |
| Configs (`configs/`) | Handbook values, plus the checked forecast models and delay (D-004) |
| Database (`infra/db/init.sql`) | Phase 1 schema (§10); not yet run (no Docker on the dev machine) |
| H3 grid (`ml/src/ground/spatial/grid.py`) | Done |
| Previous Runs forecasts (`ingest/openmeteo.py`) | Done and checked against the live API; June 2024 pulled |
| Pipeline (`ml/src/ground/pipeline.py`) | `rebuild` runs grid → weather → terrain → rainfall → features → evidence → audit; offline rebuild reproduces the features exactly |
| Terrain (`features/terrain.py`, `ingest/dem.py`) | HAND, TWI, slope, elevation, water fraction from FABDEM (Copernicus as sensitivity), D-013 |
| Observed rainfall (`ingest/imerg.py`, `ingest/rainfall_obs.py`) | Latency rules and OPeNDAP download of the 3 pilot pixels (D-014); not run yet: needs an Earthdata login |
| Window weather features (`features/weather.py`) | Done; a model absent for a whole window now counts as missing (2026-11-11) |
| Built environment (`ingest/osm.py`, `features/built.py`) | OSM as of 2026-03-31 (2024-01-01 sensitivity): impervious, building, road and drain features (D-015) |
| Data audit (`ingest/audit.py`) | `reports/data_audit.md`: sources and checksums, duplicates, missingness, time ranges, evidence and label readiness |
| Label protocol v1 (`labels/protocol.py`) | Draft rules; team must confirm (D-003) |
| Splits and hold-out lock (`evaluation/splits.py`) | Done |
| No-hindsight checks (`evaluation/checks.py`) | §9.2 checks 1–7 |
| C# API, React dashboard | Milestone 4, not started |

## Run the tests

```bash
cd ml
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The code supports Python 3.9+; the handbook recommends 3.11. Use a Python built with OpenSSL (for example MacPorts `/opt/local/bin/python3.10`): the macOS system Python 3.9 uses LibreSSL 2.8, which Overpass and NASA servers reject. On Intel Macs add `--only-binary llvmlite,numba` to the `pip install`.

## Local database

```bash
cd infra && docker compose up -d
```

## Run the pipeline

From `ml/`, rebuild everything (train + development periods; never the hold-out) and rewrite the audit:

```bash
python -m ground.pipeline rebuild             # downloads only what is not cached
python -m ground.pipeline rebuild --offline   # stored inputs only; about 4 minutes
```

IMERG is skipped (and flagged in the audit) until every day is cached or an Earthdata login is set. Or run one step at a time:

```bash
python -m ground.pipeline grid
python -m ground.pipeline weather  --start 2024-06-01 --end 2024-06-30
python -m ground.pipeline features --start 2024-06-01 --end 2024-06-30
python -m ground.pipeline terrain              # FABDEM; add --dem cop30 for the sensitivity version
python -m ground.pipeline rainfall --start 2024-06-01 --end 2024-06-30                        # IMERG Early (features)
python -m ground.pipeline rainfall --start 2024-06-01 --end 2024-06-30 --product imerg-final  # IMERG Final (labels)
python -m ground.pipeline built                # OSM built environment as of the config snapshot date
python -m ground.pipeline audit                # rewrites reports/data_audit.md (about a minute)
```

The weather step pauses about a minute between monthly downloads: Open-Meteo counts each of the 55 locations as a call. A full 2024–2025 pull takes about 20 minutes the first time and seconds afterwards (cached).

The rainfall step needs a free NASA Earthdata account: put `EARTHDATA_USERNAME` and `EARTHDATA_PASSWORD` in `ground/.env` (see `.env.example`) and approve the "NASA GESDISC DATA ARCHIVE" application in your Earthdata profile. It makes one small request per half-hour file (about 1,500 per month per product) and caches each finished day.

Outputs go to `ml/data/` (gitignored). Downloads are cached by query and listed in `data/raw/manifest.jsonl`. The features step refuses hold-out windows unless they are unlocked (§9.1) and fails if any input was available after issue time.
