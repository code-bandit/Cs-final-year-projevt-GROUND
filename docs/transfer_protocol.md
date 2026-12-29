# Transfer test protocol: frozen pilot models on the rest of Lagos State

**Status:** written 2026-12-26, before any data for the new area was downloaded or any result was seen. The models are the frozen hold-out models; nothing is refitted, recalibrated or re-thresholded. Any change after this point is a deviation, listed at the end with a date and a reason.

## Question

How well do the models trained on Yaba–Bariga work in parts of Lagos they have never seen? This is an out-of-area test. It complements the single hold-out run (`docs/evaluation_protocol.md`), which tested a new season in the same 55 cells. The hold-out run itself is not repeated and its results do not change.

## Area and season

- **Area:** every H3 resolution-8 cell whose centre lies inside the Lagos State boundary (OpenStreetMap, retrieved through Nominatim), minus the 55 pilot cells. CV blocks are the resolution-7 parents, as in the pilot.
- **Season:** the hold-out season, 2026-04-01 → 2026-10-31, the same daily windows (issue 12:00 UTC, 24 h).
- The training and development seasons are not used for the new area. Nothing about the new area enters any model.

## Models (frozen)

The files pinned in `reports/holdout_artifacts.json`, checked by SHA-256 before scoring:
- rule baseline, logistic regression (all), LightGBM (weather, all), GNN (all), stack (all) with its development threshold;
- the stack's calibrator and class-conditional conformal sets (α = 0.10).

**GNN on a new graph.** The GNN's weights are shared across cells, so the frozen weights are applied to a graph built for the new area by the same rules (drainage edges from the DEM, road edges from the dated OSM snapshot, row-normalised). Pilot cells are not in the new graph. The arithmetic is the same as `models/gnn.py`, done with sparse matrices for speed, and checked against the original on the pilot data before use.

## Inputs (same rules as the pilot)

- Forecasts: Open-Meteo Previous Runs, the same three models, lead rule and publication delay.
- Antecedent rain: IMERG Early with the same latency rules.
- Terrain: FABDEM with the same HAND and wetness settings. Built environment and roads: OSM as of 2026-03-31.
- No-hindsight checks (`evaluation/checks.py`) must pass, as in the pilot.

## Labels

- **Flood:** protocol v1 rules on observed IMERG Late rain, then the weak-label model fitted on the **pilot's training-season rows only** (pilot cut-offs and class prior), applied to the new cells. These are proxy labels, as in the hold-out. No evidence or SAR exists for the new area.
- **Heat:** ERA5-Land wet-bulb maximum per window at or above the pilot's training danger level (27.22 °C).

## Metrics

The same as the hold-out (`step_holdout`), on the new cells:
- counts and prevalence; PR-AUC with prevalence and a 95% bootstrap interval (1,000 resamples of spatial block × ISO week); Brier; ECE;
- the same paired differences (stack − rule baseline, stack − LightGBM all, LightGBM all − weather, stack − logistic regression);
- decisions at the development thresholds and from the conformal levels, for all windows and, for flood, rainy windows (≥ 20 mm);
- conformal coverage per class with intervals, mean set size and levels issued.

**Secondary, fixed now:**
- Results by distance from the nearest pilot cell: under 5 km, 5–20 km, over 20 km.
- Input shift: for each feature, the share of new-area values outside the range seen in the pilot's training season. This describes the shift and is not a success measure.

## How it will be read

- The pilot hold-out is the reference: flood stack PR-AUC 0.119 (2.3 × prevalence), ECE 0.005, coverage 94.3% (impact) and 66.8% (no impact).
- Flood labels in the new area come from the same rules the rule baseline resembles, so the stack-vs-baseline comparison has the same circularity as the hold-out. Calibration and coverage are the more informative flood results.
- Heat danger windows may again be few. Results with fewer than 30 positive windows are reported, but not treated as evidence either way.

## Output

`reports/transfer/transfer.md` and `transfer.json`. The run is reproducible with `python -m ground.transfer` (see the module docstring). Raw and processed data for the new area are kept in `ml/data_transfer/`, separate from the pilot's `ml/data/`, so no pilot file is overwritten.

## Deviations from the pilot pipeline (declared in advance)

1. **Forecast locations.** The pilot fetched forecasts at every cell centre. For about 4,500 cells that would exceed Open-Meteo's free limits, so forecasts are fetched on a fixed 0.05° lattice (about 5.5 km, finer than all three forecast models: 9–28 km) and each cell takes its nearest lattice point. Observed heat (ERA5-Land, 0.1°) is fetched on the same lattice. A cell can occasionally get a neighbouring model grid point's values.
2. **OSM tiles.** The new area is downloaded in tiles of about 0.03°, the pilot's tile size, and only tiles that touch Lagos State are requested.
3. **Graph edge.** Edges between new cells and pilot cells are left out.

## Deviations after this file was written

1. **2026-12-26, OSM server.** The main Overpass server (overpass-api.de) stopped answering after 19 of 487 tiles. The remaining tiles were requested from the public mirror overpass.private.coffee, with the same dated query (`[date:"2026-03-31T00:00:00Z"]`), set with `GROUND_OVERPASS_URL`. Before switching, one tile already downloaded from the main server was requested again from the mirror, and the two answers had identical elements (4,510 out of 4,510). The mirror then stayed busy (504) and supplied no tiles. The main server recovered the same day (two cached tiles were requested again and matched exactly), then failed again after 46 tiles. From then on the download alternated between the main server and the mirror overpass.kumi.systems, retrying until every tile was cached. Before kumi.systems was used, two tiles already downloaded from the main server were requested from it and matched exactly (4,510 and 297 elements). The query is the same on every server, so a tile's content does not depend on which server answered. Which server supplied each tile can be read from the `generator` field of each cached tile (`overpass-rust` for the main server, `Overpass API 0.7.62` for kumi.systems), and the attempts are logged in `ml/data_transfer/logs/osm_loop.log`. The download finished on 2026-12-28 at 12:20 after 36 attempts: 150 tiles from the main server and 337 from kumi.systems, 487 in all. No result had been seen.
