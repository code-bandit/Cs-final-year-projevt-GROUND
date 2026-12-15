# Data inventory (Milestone 0)

One row per source (handbook §5.1). "Verify" means not yet confirmed for the pilot area.

| Source | Purpose | Coverage | Resolution | Timing (`available_at`) | Licence / cost | Access | Decision |
|---|---|---|---|---|---|---|---|
| Open-Meteo Previous Runs | Forecast rain, temperature and humidity over the window (heat: D-016) | Global; from about Jan 2024 (verify per model) | Model grid, hourly | Rule in D-004 | CC BY 4.0, free non-commercial | HTTP API, no key | now |
| ERA5-Land via Open-Meteo archive | Observed temperature and humidity for heat labels (never a feature) | Global land; pilot = 2 grid points | 0.1°, hourly | Labels only | Copernicus licence (free, attribution) | HTTP API, no key (`pipeline heatobs`) | now |
| GPM IMERG Early/Late | Antecedent rain features | Global 60°N–60°S; pilot = 3 pixels (D-014) | 0.1°, 30 min | Obs end + ~4 h (Early) / ~14 h (Late) | Open (NASA) | Earthdata login; OPeNDAP subset (`ingest/imerg.py`) | now |
| GPM IMERG Final | Observed window rain for labels | As above; ~3.5-month delay | 0.1°, 30 min | Labels only | Open (NASA) | Earthdata login; OPeNDAP subset (`ingest/imerg.py`) | now |
| Copernicus GLO-30 DEM | HAND, TWI, slope, elevation | Global | 30 m | Static | Free with attribution (verify terms) | AWS open data / Copernicus | now |
| OpenStreetMap | Built-up proxy; Phase 2 graph | Pilot: ~77k buildings mapped since mid-2024; drains sparse (D-015) | Vector | Dated snapshot 2026-03-31 via Overpass `[date:]` (2024-01-01 sensitivity) | ODbL | Overpass API (`ingest/osm.py`) | now |
| Sentinel-1 GRD | Water-change labelling function | Global; 12-day revisit until S-1C (2025) | 10 m | Labels only | Free (Copernicus) | Earth Engine | MS5 |
| Agency bulletins, news | Flood-impact evidence | Pilot area (verify sources) | Varies | Labels only | Check each source | GDELT DOC 2.0 links + NEMA WordPress API (`web-search`, D-023); manual open of each link | now |
| Public posts (X, Threads) | Candidate flood-impact evidence (D-022) | X: paid API tier for 2024–2025; Threads: approved Meta app; manual copy from X search always | Minutes | Labels only, after a person accepts each | X Developer Agreement / Meta Platform Terms; no usernames stored | `social-search` (API) or `social-import` (manual) | now |
| Nairaland | Candidate flood-impact evidence (D-023) | Pilot place names; search pages reach archived posts | Minutes (post time) | Labels only, after a person accepts each | Public search, read-only; no usernames or contact details stored | `web-search` (robots-respecting) | now |
| AlphaEarth embeddings | Phase 2 features | Global, annual | 10 m | Y−1, by publication date | Verify | Earth Engine | later |
