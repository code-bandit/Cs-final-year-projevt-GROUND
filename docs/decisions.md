# Decision log

Format (handbook §15): context, options, decision, reason, evidence, trade-offs, revisit if.
Status is **open** (not decided), **proposed** (written down, team has not agreed) or **accepted**.

| ID | Topic | Status |
|---|---|---|
| D-001 | Pilot area and H3 resolution | area accepted; boundary proxy and resolution 8 proposed |
| D-002 | 24-hour target and issue hour | proposed |
| D-003 | Positive, negative and unknown | proposed (protocol v1 draft) |
| D-004 | Previous Runs `available_at` rule and delay | checked against docs and live API; proposed |
| D-005 | Train, development and hold-out boundaries | proposed |
| D-006 | Threshold cost ratio | open |
| D-007 | Conformal α and class-conditional choice | proposed |
| D-008 | Phase 1 exclusions | proposed |
| D-009 | C# API + React vs Streamlit fallback | proposed |
| D-010 | No cross-module foreign keys (Phase 2) | proposed |
| D-011 | Antecedent rain windows end at T − latency | proposed |
| D-012 | Label conflicts become unknown and go to review | proposed |
| D-013 | DEM product and terrain settings | proposed |
| D-014 | IMERG source, subsetting and cell assignment | proposed; switched to NASA Earthdata Cloud, verified on real data 2026-12-06 |
| D-015 | Built-environment proxy from dated OpenStreetMap | proposed |
| D-016 | Heat: forecast inputs, wet-bulb formula and label source | proposed |
| D-017 | GNN graph and implementation | proposed |
| D-018 | SHAP explanations for warnings | proposed |
| D-019 | API, dashboard and the run-file contract | proposed |
| D-020 | Reviewed multilingual message templates | proposed; texts are drafts awaiting fluent-speaker review |
| D-021 | Daily prediction job | proposed |
| D-022 | X and Threads posts as candidate evidence | proposed; Threads token works (2026-12-14), public search waits on App Review |
| D-023 | News, agency bulletins and Nairaland as candidate evidence | proposed |
| D-024 | Rainy-window and SAR rain thresholds (20 mm) | proposed |
| D-025 | IMERG Late as the label-rain fallback | proposed |
| D-026 | Sentinel-1 water detection for the SAR negative basis | built; **off** for labels (failed the rain check) |
| D-027 | AlphaEarth embeddings, Y−2 layer | proposed |
| D-028 | Heat labels: training 90th percentile, own train/development split, pooled calibration | proposed (team chose the percentile 2026-12-20) |
| D-029 | Weak flood labels (Snorkel-style label model) and active learning | proposed (team chose weak labels 2026-12-20) |
| D-030 | Resident app and resident flood reports | proposed |
| D-031 | Multilingual advisor (retrieval + Claude) | superseded in part by D-032 (Claude is now optional) |
| D-032 | Advisor: trained intent model over reviewed answers; optional local open model | proposed (team chose 2026-12-22); answers awaiting review |
| D-033 | Two-week outlook and phone alarms, location kept on the phone | proposed (team asked 2026-12-22) |
| D-034 | Push alarms through Expo (Android APK), area-level subscriptions | proposed (team asked 2026-12-22); needs Expo + Firebase setup |
| D-035 | Online server (student credits) and free web push for iPhone | proposed (team chose 2026-12-22) |
| D-036 | Automatic first review of warning texts (one fluent reviewer instead of two) | proposed (team chose 2026-12-22) |
| D-037 | Area names for cells from OpenStreetMap neighbourhood points | proposed (team chose 2026-12-22) |
| D-038 | Feature-group ablation; AlphaEarth embeddings tested, left out of the model | proposed (2026-12-22) |
| D-039 | Evaluation protocol frozen; single hold-out run | proposed (team unlocked the hold-out 2026-12-22) |
| D-040 | Active-learning simulation and expert panel for the advisor | proposed (2026-12-22); panel ratings pending |
| D-041 | Heat alarms only for heat Warnings with probability ≥ 0.2 | proposed (team chose 2026-12-22) |
| D-042 | Ask answers outlook questions from the stored outlook records, not a language model; LoRA fine-tuning deferred | proposed (2026-12-24) |

---

## D-001 Pilot area and H3 resolution
- **Area — accepted 2026-10-29:** Yaba–Bariga, Lagos. Start here, establish a working pipeline, and expand once this area is validated.
- **Boundary — proposed:** OpenStreetMap has Yaba and Bariga only as points, with no LCDA polygons. The boundary file (`configs/boundaries/yaba_bariga.geojson`) is the union of Lagos Mainland LGA (OSM relation 5403871, contains Yaba LCDA) and Shomolu LGA (relation 3718199, contains Bariga LCDA): 33 km². It also includes Ebute Metta, Iddo, Otto and Shomolu. Replace it with official LCDA boundaries (for example from Lagos State GIS) when available; the grid test will flag the change.
- **Resolution — proposed: 8** (about 0.6 km² per cell), with resolution-7 parents as spatial-CV blocks.

  | Resolution | Cells | CV blocks |
  |---|---|---|
  | 7 | 8 | 1 (res-5 parents) |
  | 8 | 55 | 14 (res-7 parents) |
  | 9 | 367 | 16 (res-7 parents) |

  At 7, spatial CV and the RQ3 geography test are impossible. At 9, most cells would never have evidence.
- **Forecast resolution caveat:** the forecast models are much coarser than the cells (ECMWF 0.25° ≈ 28 km; GFS and ICON map the pilot to 1–2 grid points). In June 2024 the median within-day spread of forecast rain across cells was 0.6 mm, so weather is almost uniform across the pilot. Differences between cells must come from terrain and the built environment, which is exactly what RQ3 tests.
- **Revisit if:** evidence locations are mostly street-precise and dense enough for resolution 9. Never change the resolution to improve a score.
- **Official boundary, checked 2026-12-14:** none is published. OSM still has Yaba and Bariga only as points (Nominatim), GRID3 and HDX publish LGA and ward boundaries but no LCDAs, and GRID3 notes its ward data is not government-validated. The LGA proxy stays; replace it only if Lagos State publishes LCDA polygons. (Overpass's main server, overpass-api.de, now refuses queries from the development machine; use another instance for future OSM pulls.)

## D-002 Target and issue hour — proposed
- **Decision:** flood impact in [T, T + 24 h), issued daily at 12:00 UTC (13:00 Lagos). Called "next 24 hours", never "tomorrow".
- **Reason:** handbook §2. Midday issue gives operators the afternoon and evening, when convective rain peaks.
- **Revisit if:** operators in the RQ5 sessions need an earlier issue time.

## D-003 Label states — proposed
- **Decision:** three states, rules in `docs/label_protocol.md` and `ml/src/ground/labels/protocol.py`.
- **Open points:** `sar_could_flood_mm` is unset, so SAR negatives are off until it is chosen on training data.

## D-004 Previous Runs `available_at` — proposed (checked 2026-10-29)
- **Decision:** `available_at = (valid_time − N × 24 h) + 9 h`; use the smallest N ≥ 1 available at T; live inference uses the same rule. Models: `ecmwf_ifs025`, `gfs_seamless`, `icon_seamless`.
- **What the checks found:**
  1. **Definition** (Open-Meteo docs): "_previous_day1 is the value that was predicted 24 hours before valid time." Global models run every 6 h, so the run started at or before h − 24 h. Using exactly h − N × 24 h is the latest possible start, so the rule is conservative.
  2. **Archive start** (live API, Lagos): `gfs_seamless` and `icon_seamless` day-1 from **2024-01-19 12:00**, day-2 a day later; `ecmwf_ifs025` from **2024-02-03 22:00**. No gaps after the start. `ecmwf_ifs` (9 km) only from 2025-10-01, so it is excluded. The handbook's "January 2024" is approximate.
  3. **Response format** (live API): several locations come back as a list in request order; with several models, keys end in `_<model>`; times are ISO strings in GMT. Matches the code.
  4. **Publication delay:** the docs give none. 9 h is used because ECMWF open data can take several hours after the run; a later `available_at` can only make the rule stricter. With 9 h, window hours 0–15 use day-1 and 16–23 use day-2.
  5. **`best_match` is unsafe:** it returned data from January 2024 at the same grid points `ecmwf_ifs` uses, although `ecmwf_ifs` starts only in October 2025, so its underlying model changed over time. The config now rejects it.
- **Verified:** stored values for a sample cell and day match a fresh API call for all 24 hours.
- **Revisit if:** Open-Meteo publishes real delays per model, or the archive is extended back.

## D-005 Splits — proposed
- **Decision:** train 2024-01-01 → 2025-07-31; development 2025-08-08 → 2025-12-31; hold-out 2026-04-01 → 2026-10-31; 7-day gaps. Fixed after the data audit and before modelling.
- **Note:** with all three forecast models, complete windows start on issue day 2024-02-04 (D-004). The data audit (2026-11-11) counts 34 incomplete issue days (2024-01-01 to 2024-02-03), all in the training period: 95.3% of feature rows are complete. Before 2026-11-11 the feature code marked 20 Jan to 2 Feb 2024 complete although ECMWF was absent; fixed, and features rebuilt (same `wx-v1` name, since nothing had used them yet).
- **Guard:** `evaluation/splits.py` refuses hold-out data unless `splits.frozen: true`, `allow_holdout=True` and `GROUND_HOLDOUT_UNLOCK=evaluation-protocol-frozen` all agree.

## D-006 Threshold cost ratio — open
- **To decide with operators:** how many false alarms one missed flood is worth.

## D-007 Conformal — proposed
- **Decision:** α = 0.10, class-conditional. A class needs ≥ 9 calibration examples; below that its coverage is "not estimable".
- **Implementation (2026-12-06, `models/calibrate.py`, `models/conformal.py`, step `conformal`):**
  - Calibration on the development season: none, Platt or isotonic, chosen by Brier score **cross-validated over 4 time folds** (in-sample Brier would always pick isotonic).
  - Conformal thresholds from **out-of-fold** calibrated probabilities, so they don't come from the data the calibrator learned; the deployed calibrator is refitted on the whole development season. This is a practical approximation of a separate calibration set, chosen because the development season is short.
  - Score 1 − P(true class); q̂ per class = ⌈(n + 1)(1 − α)⌉-th smallest score; fewer than 9 cases → infinite q̂ and "not estimable".
  - Sets → warning levels (Chapter 3.5): {impact} Warning, {both} Watch, {no impact} No alert; an empty set is shown as Watch and its rate reported.
  - Reported (RQ4): Brier and ECE before and after, reliability table, coverage per class with exact (Clopper–Pearson) 95% intervals, mean set size, empty-set rate, counts of each level. Development figures are by construction close to target; the real test is the hold-out.
  - Labels: protocol labels until each class has 9 reviewed development cases; every report says which.
  - Tested: over 200 simulated draws, mean per-class coverage on fresh data ≥ 0.895 at α = 0.10.

## D-008 Phase 1 exclusions — proposed
- GNN, embeddings, advisor, push alerts, heat, mobile app, active learning (handbook §0).

## D-009 Interface — proposed
- ASP.NET Core API + React dashboard; Streamlit if Milestone 4 slips.

## D-010 No cross-module foreign keys — proposed (Phase 2)

## D-011 Antecedent windows end at T − latency — proposed
- **Context:** IMERG Early arrives about 4 h late. A window ending at T would always miss its last 4 hours, so `ante_rain_6h` would really be a 2-hour total.
- **Decision:** `ante_rain_<h>h` = rain observed in [T − latency − h, T − latency).
- **Trade-off:** the most recent 4 hours of rain are not used. Forecast rain over the window partly covers them.

## D-012 Label conflicts — proposed
- **Context:** a cell-window can have a credible flood report and a negative basis (for example, a dry-window reading), usually because of location or timing errors in one of them.
- **Decision:** the label is unknown and the item goes to the review queue. A reviewer's decision is stored with `method = 'reviewed'`.
- **Alternative rejected:** letting the report win would turn rainfall-product errors into positives without anyone looking.

## D-013 DEM product and terrain settings — proposed
- **Context:** Copernicus GLO-30 (the handbook's DEM) is a surface model: it includes roofs and trees. In the pilot it reads 0–37 m, while ground level is roughly 0–10 m.
- **Decision:** **FABDEM V1-2** (Copernicus GLO-30 with buildings and forests removed) is the primary DEM; Copernicus GLO-30 is kept as a sensitivity check. Only the Lagos tile (N06E003, 12.6 MB) is extracted from the 1.1 GB archive, by HTTP range requests.
- **Evidence (pilot, 55 cells):** Copernicus is on average 1.9 m higher and its mean slope is 3.8× FABDEM's (rooftop edges read as slopes). The two agree on ranking cells by elevation (Spearman 1.00) and HAND (0.96), but not by slope (0.68).
- **Settings:**
  - crop = pilot extent + 0.05° (about 5.5 km), so drainage from outside the pilot is counted;
  - drainage lines for HAND = contributing area ≥ 0.5 km²;
  - `phy_low_hand_frac` threshold **1 m**, not the handbook's 5 m: at 5 m the median cell is 99% "low" and the feature barely varies; at 1 m the cell values spread most (IQR 0.26–0.86). One metre is also roughly the depth at which roads become impassable (severity 2). Chosen before any labels exist, so not tuned to outcomes;
  - `phy_water_frac` = share of pixels at or below 0 m (lagoon). Ten cells are more than half water. They are kept, not dropped: waterfront communities such as Makoko are in the pilot.
- **Trade-offs:** FABDEM's licence is CC BY-NC-SA 4.0: fine for the thesis, but any derived dataset we publish must also be non-commercial and share-alike. Report this in the data statement.
- **Revisit if:** a better water mask is added (for example ESA WorldCover), or a drainage-network survey becomes available for the pilot.

## D-014 IMERG source, subsetting and cell assignment — proposed (2026-11-11)
- **Context:** antecedent-rain features need IMERG Early (D-011) and dry-window negatives need IMERG Final (D-003). Whole global files are about 10 MB each, 48 per day, so 2024–2025 would be about 350 GB per product.
- **Decision:** download only the pilot pixels from NASA GES DISC by OPeNDAP (DAP2 ASCII), one request per half-hour file, products `GPM_3IMERGHHE.07` (Early, features), `GPM_3IMERGHH.07` (Final, labels) and optionally `GPM_3IMERGHHL.07` (Late). Code: `ml/src/ground/ingest/imerg.py`; step `python -m ground.pipeline rainfall`.
- **What was checked (public catalog and metadata, 2026-11-11):**
  1. File names: `3B-HHR-E.MS.MRG.3IMERG.<date>-S<hhmmss>-E<hhmmss>.<minute of day>.V07B.HDF5` (Final has no `-E`/`-L`). The code reads each day's catalog instead of guessing names, and takes the latest version if a slot has several.
  2. `precipitation` is `[time=1][lon=3600][lat=1800]`, mm/hr, fill value −9999.9. Every response also returns the pixel lon/lat, and the code stops if they are not the expected centres.
  3. Data requests redirect to the Earthdata login. **Not yet checked:** the exact DAP2 ASCII layout of a real response. The parser is tested on the documented layout; run one day first once a login exists, then mark this verified.
- **Cell assignment:** each cell takes the pixel containing its centroid. **The 55 cells fall in only 3 IMERG pixels** (lon index 1833–1834, lat 964–965; 17, 32 and 6 cells). Like the forecasts (D-001), observed rain is almost uniform across the pilot; between-cell differences must come from terrain and the built environment.
- **Gaps:** a missing file or a fill value gives no row, so it counts as unobserved time (`miss_ante_hours`; Final label rain becomes NaN), never as zero rain.
- **Hold-out:** downloading Final (the label product) for any hold-out day needs the hold-out unlock (§9.1). Early is a feature input and is guarded by the features step.
- **Limitation:** the archive holds V07 Early/Late **reprocessed** retrospectively, not the V06 files that were live in early 2024. Each Early value still uses only data available about 4 h after observation (the Early algorithm has no backward pass), so the timing rule holds, but the values are not exactly what an operator would have seen. Report this in the thesis.
- **Final latency:** Final arrives about 3.5 months after the month ends, so hold-out (April–October 2026) labels that need Final can't be finished before about February 2027. Plan the final hold-out run accordingly.
- **Update 2026-12-06 (first real download):** the `gpm1` server first returned empty catalog pages, then refused connections (TLS reset) while other GES DISC hosts worked. The code now lists files through NASA's CMR search (public) and takes the pixel subsets from the **Earthdata Cloud OPeNDAP** server (`opendap.earthdata.nasa.gov`, collections C2723758340 Early, C2723754845 Late, C2723754847 Final), with `gpm1` kept as a fallback. Verified on 2024-06-01..06: 288/288 half-hour files, pixel centres as expected, daily totals of 28–44 mm on the two rainy days, consistent across the three pixels. An empty listing is never cached.
- **Final lags:** on 2026-12-06 IMERG Final V07 ends at **2025-09-30**. Development windows from October to December 2025 therefore have no dry-window negatives until NASA publishes them; they stay unknown, and the next run fetches them.
- **Revisit if:** downloads are too slow, the cloud service changes its paths, or a denser gauge source becomes available.

## D-015 Built-environment proxy from dated OpenStreetMap — proposed (2026-11-12)
- **Context:** §5.2 allows OSM only as a dated snapshot before the hold-out, or with a stated limitation. Overpass `[date:...]` returns OSM as it was on a past day, so a dated snapshot is possible.
- **Mapping history in the pilot (Overpass, building ways in the bounding box):** 36,595 on 2024-01-01, 43,389 on 2024-05-01, 76,549 on 2024-07-01, 77,190 on 2025-01-01, 77,302 on 2026-03-31. The jump is one organised event: of a 3,000-edit sample of buildings added May–June 2024, almost all new ones were created on 17–18 May 2024 in 37 changesets by 9 mappers, tagged plain `building=yes`. That is before the June–July floods, so it does not look like flood-response mapping.
- **Decision:** one static snapshot, **2026-03-31** (the day before the hold-out), as the primary features; **2024-01-01** (before the mapping event) as a sensitivity version. The step refuses any snapshot on or after the hold-out start. The buildings existed throughout; what changed in 2024 is mapping effort, not the city.
- **Features** (`ml/src/ground/features/built.py`): `built_impervious_frac` (union of building footprints, road surfaces from centre lines × width per class in `experiment.yaml`, and parking), `built_building_frac`, `built_building_per_km2`, `built_road_km_per_km2`, `built_drain_km_per_km2`. Shares use the whole cell area; bridges and tunnels are excluded (Third Mainland Bridge crosses the pilot).
- **Results (2026-03-31):** 49,522 buildings in the 55 cells. Impervious share: median 0.33, max 0.48; on the 38 mostly-land cells (water < 10%) median 0.38, 10th percentile 0.23. All 9 cells under 5% are more than half lagoon. 26 cells have any mapped drain.
- **Sensitivity (2024-01-01 vs 2026-03-31, 55 cells):** buildings 26,820 → 49,522; 18 cells gained more than 500. Median building share 0.11 → 0.23, impervious 0.19 → 0.33. Cell ranks agree only partly for buildings (Spearman 0.70) and impervious share (0.79); roads barely change (0.99). The snapshot changes **which cells look built up**, so every RQ3 result with built features must be repeated with the 2024-01-01 version.
- **Limitations:**
  1. `built_impervious_frac` is a **lower bound** (unmapped lanes, paved yards and informal roads are missing); the cap near 0.5 in dense Yaba is a mapping limit, not reality.
  2. Drain mapping is sparse and uneven; treat `built_drain_km_per_km2` as "mapped drains", and don't give it a monotonic constraint.
  3. Built share and low terrain are correlated (Spearman −0.56 with `phy_low_hand_frac`): low ground by the lagoon is less built. RQ3 ablations must report this, since the two groups can stand in for each other.
  4. Road widths are assumptions, not measurements.
- **Not used:** present-day OSM (would include edits made after the hold-out started). A satellite built-up layer (e.g. GHSL GHS-BUILT-S) would avoid mapping-effort bias and could be a later check.
- **Revisit if:** the 2024-01-01 sensitivity version changes the RQ3 conclusion, or official land-cover data for Lagos becomes available.

## D-016 Heat: forecast inputs, wet-bulb formula and label source — proposed (2026-12-06)
- **Context:** the agreed scope (pre-data defence slides, 2026-12-06) covers flood **and** heat. Chapter 3.2 defines a heat physics labelling function on daily maximum wet-bulb temperature, and 3.3 uses forecast wet-bulb temperature as a feature.
- **Forecast inputs:** `temperature_2m` and `relative_humidity_2m` from the same Open-Meteo Previous Runs archive and the same three models, timed by the same `available_at` rule (D-004). Each variable is its own cached request, so adding heat did not re-download rain. Checked against the live API (2026-12-06): GFS and ICON have both from January 2024; ECMWF has temperature from 2024-02-04 and humidity from 2024-02-29 18:00 (data audit, 2026-12-06). 91.8% of cell-windows have complete heat inputs; the incomplete ones are all in January–February 2024 (training period). Rain features are unchanged by the rebuild (all 40,205 rows identical to `wx-v1`).
- **Wet-bulb temperature:** Stull (2011) from T and RH, the formula cited in Chapter 3.1.3. RH is clipped to 99% (humid Lagos nights report 100%; the formula is stated for 5–99%), and T outside −20–50 °C gives NaN. A wet-bulb hour needs both inputs; its `available_at` is the later of the two.
- **Features (`features/heat.py`, feature version `wx-v2`):** `wx_fc_tmax_window`, `wx_fc_twb_max_window`, `wx_fc_twb_mean_window`, `wx_fc_rh_mean_window`, `wx_fc_twb_model_spread`, `miss_heat_hours`. Means over models, as for rain. The no-hindsight check now covers rain and heat inputs together.
- **Observed heat for labels:** ERA5-Land reanalysis (0.1°) through the Open-Meteo archive API (`pipeline heatobs`), **labels only**. Reanalysis is revised data the system could not have had at issue time, so the config refuses any `era5*` model as a forecast input. A window's observed maximum is NaN unless all 24 hours are present. ERA5-Land was chosen over ERA5 (0.25°) because it is finer; both returned values for all 55 cells.
- **What the data show (2024–2025):** observed (ERA5-Land) wet-bulb temperature has median 25.1 °C, 99th percentile 27.2 °C and maximum 27.8 °C; no hour reached 28 °C. The forecast daily maximum peaks in March–April (monthly median 26.7 °C) and is lowest in July–August (23.6 °C); it reached 27 °C on 50 of 731 days. Across the 55 cells it differs by a median of 0.17 °C on a given day.
- **Not decided:** the wet-bulb danger level for the heat labelling function (`heat.danger_wetbulb_c`). Chapter 3.2 says it is agreed with local experts and set below 35 °C; until then the heat labelling function abstains. Because Lagos never came near 35 °C, a useful level must be local (around 26–28 °C on these data) and should be justified from health or impact evidence, not from the survivability limit.
- **Limitation:** forecast and reanalysis grids are far coarser than the cells (ERA5-Land gives 2 grid points for the pilot, adjusted by Open-Meteo for each cell's elevation), so heat will be close to uniform across the pilot. Differences between cells must come from the built environment (D-015) and, later, land-surface temperature and embeddings.
- **Revisit if:** a local weather-station record (e.g. NiMet Lagos) becomes available for labels, or experts set the danger level.

## D-017 GNN graph and implementation — proposed (2026-12-06)
- **Context:** Chapter 3.4 and the pre-data defence slides stack monotonic LightGBM with a GNN in which each cell is a node, with edges downhill along the drainage network and between neighbours along major roads.
- **Graph (`spatial/graph.py`, step `graph`):**
  - *Drainage*, directed u → v: water leaves pixels of u for pixels of v (D8 flow directions of the conditioned FABDEM, D-013). Weight = contributing area carried across (km²). Pilot: 192 edges, no isolated cell; the strongest chain carries about 35 km² into a 94%-lagoon cell. 64 neighbouring pairs drain both ways (flat ground).
  - *Road*, undirected: a tertiary-or-higher road from the 2026-03-31 OSM snapshot (D-015) runs from u into v. Pilot: 64 edges; 5 cells have no major road (one is all lagoon).
  - Both are static and pre-hold-out.
- **Model (`models/gnn.py`, step `gnn`):** a two-layer relational GCN with separate weights for self, drainage (upstream average) and road neighbours; same imputation and scaling as the logistic regression; class-weighted cross-entropy on known labels only; L2; Adam; early stopping on the last fifth of the training season by date.
- **Why NumPy, not PyTorch:** the graph has 55 nodes; the last PyTorch build for Intel Macs (2.2) clashes with NumPy 2 in this environment and would make CI much heavier. Gradients are written by hand and checked against finite differences in the tests, which also makes the method easy to describe in Chapter 3.
- **Not monotonic:** the physics constraints are enforced in LightGBM; the stacked model will report how often the combination breaks a constraint.
- **Evidence it works (tests):** on a synthetic chain where a cell floods only when the cell upstream gets heavy rain, the GNN reaches PR-AUC > 0.9 while the same model without edges stays near prevalence.
- **Revisit if:** a surveyed drainage network becomes available (better drainage edges than the DEM), or the city-wide grid makes the graph large enough to justify a framework.
- **Stacking (`models/stack.py`, step `stack`):** p = sigmoid(c0 + c1·logit(p_LightGBM) + c2·logit(p_GNN)), a class-weighted logistic regression fitted on **out-of-fold** predictions: 5 blocks of consecutive training days, each predicted by base models fitted without it and without the 3 days either side (neighbouring days share weather). Time folds, not spatial ones, because the GNN needs every cell of a day together. A base model with a negative weight is dropped and the meta-learner refitted. Base models for deployment are fitted on the full training season; LightGBM's tree settings come from its own spatial CV and are reused in every fold. The stack can break a constraint where LightGBM alone cannot; the count on sampled development days is in every stack report. Synthetic test (flooding from a cell's own rain or its upstream neighbour's): development PR-AUC LightGBM 0.68, GNN 0.997, stack 0.998.

## D-018 SHAP explanations for warnings — proposed (2026-12-06)
- **Context:** Chapter 3.5: SHAP values for every Warning and Watch, stored with the warning and passed to the advisor.
- **LightGBM:** exact TreeSHAP computed by LightGBM itself (`pred_contrib`), in log-odds; no extra package. Contributions plus the expected value equal the raw score (tested).
- **Stack:** its log-odds are c0 + c1·logit(p_LightGBM) + c2·logit(p_GNN), so per-feature contributions are c1 × TreeSHAP and the GNN adds one term, c2 × (its log-odds − its training-season mean), shown as "water and traffic from neighbouring cells". The split is exact (tested) except where a base probability is within 10⁻⁶ of 0 or 1. The GNN term is not split into features: what it captures is the neighbourhood, and saying so is more honest than an approximate per-feature split.
- **Scale:** drivers are ranked in log-odds before calibration; calibration is monotonic, so the ranking doesn't change, but the numbers are not probability points (each report says so).
- **Wording:** each driver is a sentence with its value and unit (e.g. "forecast rain 34 mm in the next 24 hours", "low-lying ground: 62% of the cell within 1 m of drainage"); only factors pushing towards impact are listed for an alert.
- **Stored:** `explanations_<model>_<hazard>_<feature version>.parquet` (probabilities, level, drivers, all contributions); report `reports/explain_<model>_<hazard>.md` with the mean |SHAP| ranking and the highest-risk alerts.

## D-019 API, dashboard and the run-file contract — proposed (2026-12-06)
- **Stack:** ASP.NET Core 8 (LTS) minimal API + EF Core; React 18 with **Create React App** (react-scripts 5, changed from Vite on 2026-12-06 at the team's request) + Leaflet + h3-js (cells drawn from their ids, so the API needs no geometry). As in the slides and Chapter 3.9. Note: CRA was deprecated by the React team in February 2025 and is no longer updated; its dependencies carry audit warnings. Moving back to Vite only touches `web/package.json`, `public/index.html` and the dev proxy.
- **Database:** PostgreSQL in production with `infra/db/init.sql` as the only schema (EF maps onto it, never migrates it). SQLite for local development and tests, because the dev machine has no Docker. `init.sql` gained `core.prediction_runs`, `core.predictions.drivers` and `review.users`.
- **Contract with the Python job:** one JSON run file per issue time (issue time, window, model and feature versions, freshness, cells, predictions with conformal set, category and SHAP drivers, optional labels). `ImportService` loads it in one transaction; a prediction already present for (cell, issue time, model version) is skipped, so re-imports change nothing (§11.1).
- **Warning lifecycle (§11.2):** in `WarningService`; only high-risk predictions create or update a draft; only an operator activates, with a reason; activating a replacement cancels the old active warning in the same transaction; cancelled and expired warnings never return; every transition writes `warning_events`. Partial unique indexes (one draft, one active per cell) back the rules up. Added: a draft whose window ends unreviewed is cancelled by `system`, with that reason, so it can't linger.
- **Severity colour (proposed):** red if calibrated probability ≥ 0.8, amber ≥ 0.5, yellow otherwise or when no validated probability exists (config `Warnings:*Probability`). To revisit with operators (RQ5) alongside D-006.
- **Auth:** cookie sign-in, two roles (operator activates/cancels; reviewer labels), passwords hashed with ASP.NET Core Identity's PasswordHasher. Every response carries issue time, window, model version, freshness and an "experimental, not sent to the public" notice.
- **Demo:** `pipeline dashboard-demo` writes a run file from real features with a placeholder score, model version `demo-not-a-model`, today's issue time; development only, labelled on every screen.
- **Tested:** 13 .NET tests (lifecycle rules on a real SQLite database with its indexes; API auth, roles, envelope, idempotent import, review rules); CI builds and tests backend and dashboard.
- **Not yet:** the multilingual message templates (§11.4), the daily prediction job writing real run files (§11.1), map geometry for official boundaries, and an RQ5 session script.

## D-020 Reviewed multilingual message templates — proposed (2026-12-06)
- **Context:** handbook §11.4 and the slides: messages in English, Nigerian Pidgin and Yoruba from a reviewed template table; uncertain cases use "forecast is uncertain, be prepared, check again" wording; no LLM text in Phase 1.
- **Table:** `configs/message_templates.csv` (versioned, editable as a spreadsheet): template × hazard (flood, heat) × level (warning: yellow/amber/red; watch: uncertain) × language. 24 texts. Placeholders: `{area}`, `{start}`, `{end}` only (Lagos time, `dd/MM HH:mm`); SHAP drivers are English sentences and are not inserted into Pidgin or Yoruba.
- **Approval:** a text is usable only when **two different reviewers** approved **that exact text** (approvals store its SHA-256; editing the text voids them) and nobody's latest decision on it is "changes". A warning whose language has no approved text shows "not usable yet" for that language, never an unreviewed draft.
- **Uncertain sets:** a conformal set other than {impact} ({impact, no impact} or empty) always gets the watch template (tested).
- **Comprehension (RQ5):** tests with residents are recorded per text (tested, understood, notes); the dashboard flags fewer than 5.
- **Drafts:** all 24 texts were drafted on 2026-12-06 and are **awaiting review**. The Yoruba drafts in particular (wording and tone marks) need fluent reviewers before any use; colour words (ofeefee, ọsàn, pupa) and "Ìṣọ́ra" for "watch" are proposals.
- **Where:** `backend/Ground.Api/Domain/Messages.cs`, endpoints `/templates`, `/templates/{id}/{lang}/review`, `/templates/{id}/{lang}/comprehension`, `/warnings/{id}/messages`; tables `review.template_approvals`, `review.comprehension_tests`; dashboard tab "Messages". 9 tests.

## D-021 Daily prediction job — proposed (2026-12-06)
- **Context:** handbook §11.1; Chapter 3.10 sequence diagram (scheduler → forecasts → prediction engine → warnings).
- **Steps (`pipeline predict`, `predict/run.py`):** fetch the day's forecasts with the training `available_at` rule (§2.1 rule 4), IMERG Early when the model uses antecedent rain, build features and the model-table row for every cell, predict with the active model (`predict.model`, default the stack), calibrate and apply the conformal sets, attach the top-3 SHAP drivers, write `run_<issue>_<model>.json` and `summary_<issue>_<model>.json`. The C# API imports the run file (D-019).
- **Required sources** come from the features the model uses (`required_sources`): forecast always, IMERG Early only for a model trained with `ante_rain_*`.
- **Freshness:** age of each source's newest input at issue time; `predict.max_age_hours` forecast 36 h, IMERG Early 12 h. A stale or missing required source makes every cell `insufficient_data`; a failed download is recorded in the summary, not fatal.
- **Fail safe:** a cell with incomplete required inputs is `insufficient_data` (no set, no probability, no drivers, no draft). The rule is asserted in code and tested; an end-to-end check (Python run file → C# import) drafted a warning only for the complete high cell, not for an incomplete cell scored 0.99.
- **Without conformal files** every usable cell is `review`: no firm category until calibration exists.
- **Model version** = model name + feature version + first 8 hex of the model file's SHA-256, so a retrained model never collides with old predictions.
- **Hold-out:** building features for a hold-out day needs the hold-out unlock, as everywhere else.


## D-022 X and Threads posts as candidate evidence — proposed (2026-12-07)
- **Context:** the pre-data-defence slides name X and Threads as data sources. Posts are timely and local but unverified, and the news sites that carry verified reports block automated reading.
- **Options:** (a) label directly from posts; (b) posts as candidates a person accepts or rejects; (c) leave social media out.
- **Decision:** (b). `ingest/social.py` turns posts into rows in the evidence-sheet format with `quality=low`, a suggested place (gazetteer match: bus stop or landmark first, a street placed near a named neighbourhood, else the neighbourhood; a long street with no other hint is `district`), the post time as `event_start` (`hour` precision) and a severity hint from the wording. A collector marks `accept`; only accepted rows reach `ml/data/raw/evidence/`, without the post text. Under protocol v1 a single low-quality post never makes a positive on its own.
- **Sources:** X API v2 full-archive search (paid tier; the free recent search reaches back only 7 days), Threads keyword search (a Meta app approved for `threads_keyword_search`), and posts copied by hand from X's own search page, which takes `since:`/`until:` for free (`x_search` links in `evidence_leads.csv`). Searches are limited to the wettest training windows (the evidence leads) plus 12 h, and to at most 500 posts per query and window, because X bills per post read.
- **Privacy:** no usernames, author ids or profile fields are requested or stored; text is kept for the reviewer with @handles, phone numbers, e-mail addresses and links masked. Raw API pages are cached under `ml/data/raw/social/` (gitignored) and logged in the manifest.
- **Hold-out:** searches and candidates stay inside the training period until the protocol is frozen.
- **Trade-offs:** post time is when it was posted, not when flooding started; place names in posts are often vague, so many candidates will be `district` and give no cell. Keyword matching misses posts that name no place and posts in Yoruba that don't use the listed terms.
- **Threads API facts (Meta docs, read 2026-12-07):** host `graph.threads.com`; `keyword_search` takes `q`, `search_type` TOP|RECENT, `since`/`until` as Unix seconds or dates, `since` no earlier than 1688540400 (5 Jul 2023), `limit` up to 100. The `owner` field is never returned. 2,200 queries per user per rolling 24 h across all apps (empty results don't count). Until App Review approves `threads_keyword_search`, search covers only the token owner's own posts; Advanced Access needs Business Verification. Short-lived tokens last 1 h, long-lived 60 days, refreshable after 24 h. Not stated in the docs: whether 2024–2025 posts are actually returned, and whether results are paged. Check both with the first approved token.
- **Threads permalinks** contain the account name. They are kept in the review sheet so a reviewer can open the post, but they are not copied anywhere else. X links are rewritten to `x.com/i/status/<id>`, which carries no account name.
- **Revisit if:** API access is granted (record which tier and its terms here), or reviewers find the suggested places or severities often wrong.


## D-023 News, agency bulletins and Nairaland as candidate evidence — proposed (2026-12-15)
- **Context:** the evidence build needs flood-impact reports from the training period, but the outlets that carry them block automated reading and their own archives are shallow. The pilot still has too few dated, place-specific reports.
- **Options:** (a) scrape the outlets' article pages directly; (b) use an index that links to them, plus the agencies' own APIs, and keep everything a lead; (c) leave news out and rely on satellite labels alone.
- **Decision:** (b). `ingest/web.py` collects article and post metadata from three sources, removes duplicates by canonical link, suggests the place from the gazetteer (falling back to the place named in the search query) and a severity from the wording, and writes `ml/data/review/web_leads.csv` with `quality=low`. Rows use the evidence-sheet columns so an accepted lead loads beside the others, and the snippet and title stay in the review file only. A person opens each link, fixes place, time and severity, and writes `yes` or `no`; `web-accept` copies the `yes` rows (without the snippet) to `ml/data/raw/evidence/web_accepted.csv` and runs the checker. Nothing here writes a label.
- **Sources:** GDELT DOC 2.0 article search with explicit `startdatetime`/`enddatetime`, which reaches 2024–2025 articles that the outlets' front pages no longer list (one request every 5 s; a result set at the 250-record cap is split by date so older articles are not lost); NEMA's WordPress REST API with `after`/`before` (bulletins and PDF situation reports); Nairaland's public search pages, read-only (post times are exact).
- **Deliberately not used:** punchng.com, vanguardngr.com, guardian.ng and thecable.ng (Cloudflare refuses automated reading; bypassing it would break their terms — GDELT still finds their articles as links); Google News RSS (robots.txt disallows the feed); Facebook (no usable public search). robots.txt is checked before each source is queried; a refusal is reported, never worked around.
- **Privacy:** no usernames, author ids or profile fields are stored; Nairaland anchors are removed before the snippet is kept, and @handles, phone numbers, e-mail addresses and links are masked. Raw responses are cached under `ml/data/raw/web/` (gitignored) and logged in the manifest with a licence note per source.
- **Hold-out:** searches and leads stay inside the training period until the protocol is frozen; a wider date range is clipped, not silently extended.
- **Trade-offs:** publication or index time is not necessarily when flooding happened, so `event_start` is a suggestion the reviewer must confirm. GDELT returns links and headlines, not article text, so a lead can look relevant and turn out not to be. Agency bulletins are written for the whole state, so many name no pilot place and are dropped. Nairaland search results are HTML pages that can change layout, so the parser skips anything it cannot read rather than guessing.
- **Revisit if:** an outlet grants access or publishes an archive API, GDELT's terms change, or reviewers find the suggested places or severities often wrong.

## D-024 Rainy-window and SAR rain thresholds — proposed (2026-12-14)
- **Context:** §9.4 asks for every RQ2–RQ4 metric on rainy windows only, with `rainy_window_mm` set on training data; the SAR negative basis needs a "could have flooded" rain level (§6.2).
- **Decision:** both 20 mm of observed rain in the 24-hour window: ETCCDI's R20mm "very heavy precipitation day" index, a standard climate threshold chosen without looking at labels.
- **Training data (IMERG Final):** 35 of 577 windows (6%) and 1,923 cell-windows reach 20 mm; the cell-window 95th percentile is 24.7 mm. Development so far: 4 windows.
- **Consequence:** rainy-window negatives can only come from SAR or reviewer-confirmed reports (dry-window negatives are below 5 mm by definition). With SAR off (D-026), the rainy stratum has no negatives yet, so RQ3 cannot be answered until reviewers confirm some "no flood" cell-windows.
- **Revisit if:** a local gauge record suggests a different heavy-rain level for Lagos.

## D-025 IMERG Late as the label-rain fallback — proposed (2026-12-14)
- **Context:** NASA's catalogue now closes the IMERG Final V07 collection at 2025-09-30 (CMR collection end date), so October–December 2025 development windows had no label rain and no dry-window negatives.
- **Decision:** labels use Final where it exists and IMERG Late (V07, ~14 h latency, no monthly gauge correction) otherwise. Every label records `rain_product`. Config: `rainfall_obs.label_fallback_product: imerg-late`; only Late is accepted.
- **Check (Jul–Sep 2025, 5,005 cell-windows where both exist):** correlation 0.98, median absolute difference 0.31 mm; dry (< 5 mm) or not agrees 94.7%. Of 4,087 cell-windows Late calls dry, 89 (2.2%) were ≥ 5 mm by Final and none ≥ 20 mm.
- **Effect:** development dry-window negatives 2,519 → 6,469 (5,115 cell-windows now use Late). Training is unchanged (all Final).
- **Revisit if:** NASA publishes Final V08 for 2025–2026; then rerun the labels step and Late drops out automatically.

## D-026 Sentinel-1 water detection for the SAR negative basis — built, off (2026-12-14)
- **Source:** Sentinel-1 RTC on Microsoft Planetary Computer (STAC search, anonymous SAS token, COG reads; `ingest/sentinel1.py`, `pipeline sar`). 112 Sentinel-1A passes over the pilot in 2024–2025 on two tracks (05:30 UTC descending, 18:02 UTC ascending). VV resampled onto one 20 m UTM 31N grid.
- **Method:** water = VV < −15 dB. In the pilot, lagoon pixels have median ≈ −18.4 dB and land −4 to −6 dB, so −15 separates them (77–94% of lagoon pixels below, 0% of land); −18 split the lagoon in half and was rejected. Permanent water = water in ≥ 50% of the 86 training-period passes (29% of pixels). A pass votes only in cells with ≥ 8 ha of open land seen and impervious share ≤ 0.30 (double bounce in built-up streets): 22 of 55 cells.
- **Validation (why it is off):** if the detector saw flooding, new water would rise after heavy rain. It doesn't: median new-water share is 0.018 after < 1 mm in the previous 24 h and 0.011 after > 30 mm; change from the previous same-track pass is flat too. The 05:30 UTC pass on 3 July 2024, during a reported flood morning with 59 mm in 24 h, showed the *least* newly wet ground of any pass. Using "no new water" as a negative basis would therefore create negatives the detector can't support.
- **Decision:** `sar.use_for_labels: false`. The step, masks and per-cell table stay so a better detector (VH, scene-adaptive thresholds, change ratio to a dry reference, or a validated flood example) can be tested with the same rain check. The protocol's SAR rule is unchanged.
- **Hold-out:** the step refuses hold-out dates without the unlock; SAR is label evidence.

## D-027 AlphaEarth embeddings, Y−2 layer — proposed (2026-12-14)
- **Source:** Google Satellite Embedding V1 (AlphaEarth Foundations) as open COGs on Source Cooperative (CC BY 4.0; attribution "The AlphaEarth Foundations Satellite Embedding dataset is produced by Google and Google DeepMind."). One tile per year covers the pilot (UTM 31N, 10 m, 64 int8 bands). Only the pilot window is read (`ingest/aef.py`, `pipeline embeddings`). De-quantised as (v/127.5)²·sign(v); a cell's embedding is the mean of its ~6,000 pixel vectors, renormalised.
- **Which layer:** layers 2017–2024 were first published on 2025-07-30; the 2025 layer is in the index but its release date is unknown (recorded as 2026-12-14, the date first seen). The strict rule "latest layer published by the issue time" would give training rows nothing, because the dataset didn't exist before July 2025.
- **Decision:** use the **Y−2 layer** for every window (2024 windows → 2022, 2025 → 2023, 2026 hold-out → 2024). For the hold-out this also meets the publication rule (2024 layer out 2025-07-30, before 2026-04-01), and training and hold-out share the same lag. Training rows break only the publication rule, never the content rule (no same- or previous-year imagery). `require_published: false`, `lag_years: 2`; the config refuses `lag_years < 1`.
- **Features:** 5 principal components fitted on the training-period layers only (2022, 2023), `emb_pc1..5` plus `emb_year`; for the RQ3 ablation, not the default feature set.
- **Data:** 2022–2024 downloaded; consecutive years agree closely (median per-cell cosine 0.994 and 0.985).
- **Limitation:** the AlphaEarth model itself was trained on imagery that overlaps our study years. Report this; the ablation shows whether embeddings add anything beyond terrain and OSM.

## D-028 Heat labels, heat split and pooled calibration — proposed (2026-12-20)
- **Context:** heat labels abstained because no danger level had been agreed (D-016). Observed ERA5-Land daily maximum wet-bulb in the pilot never exceeds about 27.8 °C in 2024–2025, so any fixed level from the literature (28 °C and above) gives no positives.
- **Level:** until local experts agree a fixed level (`heat.danger_wetbulb_c`, which overrides), a cell-window is a heat event when its observed maximum wet-bulb reaches the **90th percentile of the training season** (`danger_wetbulb_percentile: 90`), computed on training windows only: 27.22 °C. This is a relative ("unusually hot for here") definition, like percentile heatwave indices (ETCCDI TX90p), not a physiological limit; say so in the thesis.
- **Split:** Lagos heat peaks February–May; the shared development season (Aug–Dec 2025) had 2 heat days. Heat uses its own split, `heat.splits`: train 2024, development 2025-01-08..2025-12-31 (7-day gap), hold-out, gap rule and lock shared with flood. Train: 1,963 positive / 18,112 negative; development: 16 / 19,619 (2025 was cooler than 2024).
- **Calibration:** with 16 development positives, time-fold calibration and class-conditional conformal are not estimable (q̂ = 1, every cell "Watch"). When development has fewer than `conformal.min_dev_cases_per_class` (50) cases of a class, calibration and conformal pool the training season's **out-of-fold** stack predictions (each row predicted by models that never saw it) with development. Result: per-class coverage 0.900 (impact) and 0.900 (no impact) at α = 0.10. Pooled rows include the meta-learner's own training data, so coverage is slightly optimistic; the hold-out is the real test.
- **Limitation:** ERA5-Land is ~9 km; most windows have 4 distinct values over 55 cells, so heat labels are close to area-wide.

## D-029 Weak flood labels and active learning — proposed (2026-12-20)
- **Context:** no verified flood evidence exists for 2024–2025 in the pilot (news rarely names streets; agencies have no shareable logs; X needs a paid API; Threads waits on App Review), so the flood models had no positives. The slides specify a Snorkel label model.
- **Decision:** `labels/weak.py`. Seven labelling functions vote from label-side data only (observed IMERG rain, static terrain and paving, accepted evidence — never forecasts): dry window (< 5 mm) → no flood; 5–20 mm → no flood; ≥ 20 mm on low ground (low-HAND share ≥ training 75th percentile) → flood; ≥ 20 mm on heavily paved ground (impervious ≥ training 75th percentile) → flood; ≥ 50 mm anywhere → flood; ≥ 20 mm (< 50 mm) on high ground → no flood; accepted evidence → its label.
- **Label model:** the data-programming model behind Snorkel (Ratner et al. 2016): each LF has one accuracy, kept above chance, learnt by EM on the training season; class balance fixed at 0.5 (Snorkel's default), because one-sided LFs that rarely conflict cannot identify it (learning it drove P(flood) to 0; a Dawid–Skene model with class-specific rates collapsed into "rained / didn't rain"). P(flood) ≥ 0.5 → 1. Evidence always overrides. Result: train 1,076 flood / 30,387 no flood (3.4 %), development 263 / 7,640.
- **What the labels mean:** "rain and ground conditions the rules associate with flooding", not verified floods. Metrics against them measure agreement with the rules, not real detection; the thesis must say this, and the hold-out still needs evidence.
- **Active learning:** `review-sample --strategy uncertainty` sends reviewers the weak-labelled cell-windows with the highest priority = max(label-model uncertainty 1 − |2p − 1|, |stack probability − weak label|), round-robin over CV blocks, at most 3 per issue window. Reviewed labels then replace weak ones through the existing review tools (§6.5).

## D-030 Resident app and resident flood reports — proposed (2026-12-20)
- **App:** Expo React Native (`mobile/`), four tabs: active warnings, report a flood, ask the advisor, about. It calls only `/public/*`. It shows **only warnings an operator has activated**, with message text only where two reviewers approved it (§11.4); model scores, drafts and labels stay in the dashboard. Every screen says it is a test build, not an official warning service.
- **Reports:** `POST /public/reports` — position (refused outside the pilot), time seen (last 7 days), severity 1–3 on the evidence scale, optional place and description. No account, name or phone; position rounded to 3 decimals (~100 m); phone numbers, e-mails, links and @handles masked; 10 per client per hour. Reviewers accept or reject each in the dashboard with a note; accepted reports export as evidence rows (`source_type=other`, `source_group=resident_report`, `quality=low`, `location_precision=street`) and go through the normal evidence checks. Nothing becomes a label without a reviewer.
- **Ethics:** collecting reports from residents needs the ethics approval already pending; until then, testers only.

## D-031 Multilingual advisor — proposed (2026-12-20)
- **Decision:** `POST /public/advisor` answers from `configs/advisor/*.md` (one passage per `## ` section, BM25 retrieval, top 4) and the active warnings only. With an Anthropic API key (`ANTHROPIC_API_KEY` or `Anthropic:ApiKey`) Claude (`claude-opus-5-5`, low effort, server-side refusal fallback) writes a short answer in English, Pidgin or Yoruba under a system prompt that forbids inventing warnings, numbers or doses and puts "call 112 or 767" first for emergencies; non-English answers are labelled machine-translated and unreviewed. Without a key, or if the call fails or is refused, it returns the retrieved passages in English. Sources are listed with every answer; 30 questions per client per hour.
- **Before residents use it:** two reviewers check the knowledge base against LASEMA, NEMA and Lagos State Ministry of Health guidance (`configs/advisor/README.md`), the same rule as warning messages.
- **Cost:** each answered question is one API call; `Advisor:Model` can be set to a cheaper model.

## D-032 Advisor: trained intent model, optional local open model — proposed (2026-12-22)
- **Why:** the team chose not to depend on a paid API. Training a language model ourselves is out of reach (data and compute), so the advisor's main engine is a model we train that only *chooses* among reviewed answers and never writes text.
- **Decision:** `ground.pipeline advisor-train` trains a multinomial logistic regression on TF-IDF features (words, word pairs, character 2–4-grams after removing accents and tone marks) of `configs/advisor/questions.csv` (349 questions, 20 intents, English, Pidgin and Yoruba), C by 5-fold stratified CV, and exports `configs/advisor/intent_model.json`. The C# API computes the same features and scores (tests check it reproduces Python's outputs). Every intent maps to a reviewed section (`## Title {#id}`) in English (`configs/advisor/*.md`), Pidgin (`pcm/`) or Yoruba (`yo/`); fixed replies (greeting, out of scope, warning status) are in `_replies.md`. Below probability 0.3 the API falls back to passage search, then to the "can't answer" reply.
- **Result (`reports/advisor_intents.md`):** 60 separate test questions never used in training: accuracy 0.87 (en 0.90, pcm 0.85, yo 0.85); 88% answered, 0.94 accurate when answered. Both sets were written by the team, so real residents' questions will be harder.
- **Optional generation:** `Advisor:Mode = local` sends the reviewed passages and active warnings to an open model served by Ollama on our own machine (`Advisor:Local:Url`, default model `qwen2.5:3b`); Yoruba stays on reviewed text by default (`Advisor:Local:Languages = en,pcm`) because small open models write poor Yoruba. `Advisor:Mode = claude` keeps the D-031 path. Any failure returns the reviewed answer. Fixed replies are never generated.
- **Before residents use it:** two reviewers approve every section in all three languages (`configs/advisor/README.md`). The Pidgin and Yoruba texts are drafts written without a fluent reviewer.

## D-033 Two-week outlook and alarms — proposed (2026-12-22)
- **Request:** a severity level for each user's area for the next two weeks, able to go up or down, final the night before, with alarms.
- **Decision:** each evening `ground.pipeline outlook` (or `scripts/nightly_outlook.sh`) takes the live Open-Meteo forecast (the three training models, 16 days), builds each of the next 14 windows' features with the training code, and applies the trained stack, calibration and conformal sets; levels follow the API's rule (No alert / Watch / Yellow / Amber / Red). The API keeps every evening's issue (`core.outlook_*`), serves the latest with the previous level of the same window, and raises a level to any stronger active operator warning.
- **Privacy:** the app downloads every area's levels (`GET /public/outlook`, ~150 kB) and finds its own area on the phone from the nearest cell centre; the location is never sent. Alarms are local notifications on the phone: the evening before a day at Yellow or above, and when a later day rises to Yellow or above or comes back down. Watch never alarms (flood Watch covers most dry days, see below). Every outlook and alarm says it is automatic and unchecked. This deliberately departs from `warnings.public_notifications_enabled: false`, which still applies to operator warnings.
- **Not validated beyond lead 1:** the models were trained and evaluated on forecasts 1–2 days ahead. Days 2–14 carry confidence labels (final, medium to day 3, low to day 7, very low after); forecasts that far ahead are smoother, so levels tend to be lower and less reliable. For future windows the antecedent rain is observed IMERG Early up to the last observation and forecast after it, and `src_age_hours` is set to the training median. ICON ends after ~7.5 days; a model is used for a window only when it covers all 24 hours. A skill-by-lead check on Previous Runs leads 1–7 is possible and is the natural next evaluation.
- **Observed on the first live run (2026-12-22):** flood Watch for most cells on most days, because the flood conformal threshold for "impact" is very low (10% of weak-label positives score below 0.017); heat Yellow for all 55 cells tomorrow. Both are properties of the trained models, also seen by the daily job.
- **Delivery limits (before D-034):** without server push, alarms depend on the phone refreshing: when the app opens, and in the background when the OS allows (Android at most every 15 min, iOS often less; physical iOS devices only).

## D-034 Push alarms — proposed (2026-12-22)
- **Request:** alarms that arrive even when the app is closed.
- **Decision:** the installed app (an Android APK built with EAS; Expo Go cannot receive push on Android) gets an Expo push token and sends it with the chosen area and language to `POST /public/push/subscribe`. The API stores only those three (`review.push_subscriptions`) plus what it has already pushed; no coordinates, name or number. After each outlook import and every 30 minutes (so an operator's newly activated warning goes out quickly), `PushService` applies the same rules as the app's local alarms (D-033) and sends through Expo's push API (FCM on Android); tokens Expo reports as `DeviceNotRegistered` are deleted, and failed sends are retried next run. Turning alarms off deletes the subscription. Where push is unavailable (Expo Go, iPhones without an Apple developer account), the phone keeps raising the alarms locally.
- **Privacy:** an area (~0.7 km²) linked to an anonymous device token is location data at area level. It is opt-in, explained in the app and the advisor's privacy answer, and deleted on opt-out. Add it to the ethics application.
- **Setup:** `docs/push_setup.md` (Expo account, Firebase project, FCM key uploaded to Expo, cloud build). The test APK allows plain HTTP so it can reach the laptop on the same Wi-Fi; a public release would use HTTPS only.

## D-035 Hosting and the free iPhone route — proposed (2026-12-22)
- **Why:** a laptop on one Wi-Fi network cannot serve testers elsewhere, a supervisor's demo or a grant application; and push to an installed iPhone app needs a paid Apple developer account.
- **Hosting:** one small Ubuntu server paid for by student credits (Azure for Students, chosen by the team; the same scripts work on Oracle Cloud Always Free or DigitalOcean). Caddy serves the dashboard at `/`, the resident web app at `/app/` and the API at `/api/` over HTTPS with free Let's Encrypt certificates; the API keeps its data in SQLite on the server; a systemd timer runs the outlook and pushes alarms at 19:15 UTC. `deploy/server_setup.sh` (once) and `deploy/push.sh` (each release) do the work; dashboard sign-ins are made with `dotnet Ground.Api.dll add-user`. The API takes the client address from Caddy's `X-Forwarded-For` (trusted from loopback only) so per-client limits still work.
- **iPhone (and any browser):** the resident app is also built for the web and can be added to the home screen. Alarms use standard Web Push: the server's own VAPID key pair (created on first start, kept outside the repo) and RFC 8291 encryption written with .NET's built-in cryptography, checked in tests against an independent decryption. The server only posts to known push services (Apple, Google, Mozilla, Microsoft). On iPhone this needs iOS 16.4+ and GROUND opened from the home screen; the app says so. No Apple, Google or Expo account is needed for this route.
- **Privacy:** the same as D-034: a web subscription stores the browser's push endpoint and keys, the area and the language; nothing else.

## D-036 Automatic first review of warning texts — proposed (2026-12-22)
- **Request:** replace manual approval with an algorithm. **Decision:** an algorithm does the first review, a fluent person still does the second. Full replacement was rejected: no model can reliably judge whether Yoruba or Pidgin is natural and correct, comprehension (RQ5) can only be measured with residents, and public warning practice keeps a named person accountable for what is published.
- **Checks (`MessageCheck`, every text, every language):** `{area}`, `{start}`, `{end}` each once; the hazard named in that language (flood / ìkún omi, heat / ooru); the level named (the colour in brackets for warnings, "(ọsàn)" not the look-alike "ọ̀sán", afternoon; watch / ìṣọ́ra for uncertain texts) and no other colour; watch texts say the forecast is uncertain and firm warnings don't; at least two actions; at most 320 characters and 160 characters per sentence (characters, not words, because Yoruba is written with many short words); in Yoruba at least 25% of vowels keep tone or under-dot marks (catches text stripped by a keyboard or copy-paste); no links or numbers other than 112 and 767; the three languages agree on agencies and emergency numbers.
- **Rule:** a passing check counts as one of the two approvals, so one fluent reviewer makes a text usable; a failing check shows its problems on the dashboard and two reviewers are needed. A reviewer asking for changes always wins. `Messages:AutoCheckCounts = false` restores two human reviewers. Editing a text still voids every approval.
- **Result:** all 24 committed texts pass. The first draft of the sentence rule (25 words) flagged the Yoruba red heat warning (38 words, 147 characters); that measured Yoruba's orthography rather than readability, so the rule counts characters.
- **Not checked:** meaning beyond these markers (a back-translation model was not available offline), tone, register, and whether residents understand the text.

## D-037 Area names — proposed (2026-12-22)
- **Why:** residents, alarms and warning messages need "Akoka North-East", not "88589c9849fffff".
- **Decision:** `ground.pipeline area-names` downloads OSM place points (suburb, neighbourhood, quarter, town, ...) around the grid (logged in `data/raw/manifest.jsonl`) and names each cell after the nearest one: the nearest cell gets the plain name, the others a compass direction from it ("Akoka North-East"), cells more than 1.5 km away "South-East of Akoka"; repeats get "(2)". Result: `configs/area_names.csv`, 55 unique names from 15 places, reviewed and committed. The prediction and outlook exports include the names, and the API applies the table at start-up and after each import.
- **Limits:** OSM has label points, not boundaries, in Lagos, so names are for orientation, not official boundaries. A team member who knows the area should check the table, especially the six edge cells by the lagoon.

## D-038 Feature-group ablation and the embeddings — proposed (2026-12-22)
- **Why:** RQ3 asks what each kind of input adds. Before this, only weather-only and all features were compared, and the embeddings (D-027) were downloaded but never tested.
- **Method:** `pipeline ablation --hazard flood|heat`. Monotonic LightGBM is refitted on the training season for each feature set:
  - `weather`, `all`, and `all_emb` (all features plus `emb_pc1..5`);
  - leave one group out of `all_emb` (`no_wx`, `no_ante`, `no_phy`, `no_built`).

  Each fit is scored on the development season, with intervals from 1,000 resamples of whole cells and the difference against `all_emb` measured on the same resamples. The deployed models are not changed.
- **Result (development, `reports/ablation_*.md`):**
  - **Embeddings add nothing measurable:** flood +0.0007 PR-AUC (interval −0.001 to +0.002), heat +0.0013 (−0.004 to +0.008).
  - **Forecast weather is the group that matters:** without it, flood PR-AUC falls 0.017 and heat 0.082.
  - **Built environment helps a little:** flood −0.003 and heat −0.007 without it.
  - **Antecedent rain and heat terrain have negative value on development:** dropping antecedent rain raises flood PR-AUC by 0.009 and heat by 0.098; dropping terrain raises heat by 0.022. The training cross-validation scores do not show this, so it points to a train-to-development shift in those features rather than noise.
- **Decision:** the frozen models keep `all` (no embeddings). The thesis reports the embeddings as tested with no gain beyond terrain and OSM; "crowd-sourced drainage indicators" becomes "OSM-derived drainage and road indicators" (the graph's drainage and road edges). The negative antecedent result is reported, not tuned away: the protocol fixed the feature set before the hold-out.

## D-039 Evaluation protocol frozen; single hold-out run — proposed (2026-12-22)
- **Decision:** `docs/evaluation_protocol.md` v1.0 frozen.
  - `pipeline freeze` pinned the SHA-256 of the 14 model files to be scored (`reports/holdout_artifacts.json`).
  - `splits.frozen: true` was set.
  - Only after that were the hold-out label sources downloaded with `GROUND_HOLDOUT_UNLOCK`: IMERG Late, and ERA5-Land wet-bulb.
- **Run:** `pipeline holdout` builds the 2026 features and labels and scores the frozen models once, writing `reports/holdout.md` and `reports/holdout.json`.
  - Flood labels use the label model refitted on training rows only; heat labels use the training danger level.
  - Nothing is refitted or re-thresholded.
  - The same code was rehearsed on the development season first (`--rehearsal`).
- **Limits:**
  - Flood hold-out labels are proxies from IMERG Late rain (Final is not published for 2026). Development labels from October 2025 already used Late.
  - There are no reviewed hold-out labels.
- **Result (run once 2026-12-22, `reports/holdout.md`), judged by the rules fixed in the protocol:**
  - **Flood ranking, stack vs baseline:** the stack does not beat the rule baseline (PR-AUC 0.119 vs 0.276; difference −0.157, interval −0.212 to −0.110). The proxy labels are built from rain thresholds, which favours a rain-threshold rule. The stack is also below LightGBM alone (−0.042).
  - **Flood ranking, geography (RQ3):** adding geography helps (LightGBM all vs weather +0.057, interval +0.038 to +0.080).
  - **Calibration (Platt):** flood ECE goes from 0.318 to 0.005.
  - **Flood decisions on rainy windows:**
    - conformal Warning has CSI 0.565 and F1 0.722, against 0.356 and 0.525 for the fixed-threshold baseline and 0.396 and 0.567 for the stack at its fixed threshold;
    - Watch-or-Warning catches 94% of flood windows.
  - **Flood conformal coverage:** holds for impact (94.3%, interval 92.2–96.0%) but **fails for no impact** (66.8%). The development season (Aug–Dec) was drier than the April–October hold-out.
  - **Heat:** only 9 positive windows, all in one block. The stack beats the baseline and logistic regression on PR-AUC (intervals above 0) but not LightGBM.
  - **Heat conformal coverage:** impact 9/9 (interval 66–100%). No impact is 88.7% (88.1–89.3%), just short of 90%.
  - **Heat levels are unusable as issued:** every window was Watch or Warning, never No alert.

## D-040 Active-learning simulation and an expert panel for the advisor — proposed (2026-12-22)
- **Why:** research gap (iv) claims that active learning makes reviewers' time count and that the advisor gives sound advice. Both were built but untested.
- **Active learning (`pipeline al-sim --hazard flood|heat`, `evaluation/active_learning.py`):**
  - Pool-based retrospective simulation on the training season; the labels play the reviewer.
  - Each repeat starts from 40 windows (5 positive) and adds 20 rounds of 40.
  - Ten repeats with shared seed sets, so the comparisons are paired. Fixed-C Stage B logistic regression, scored on the development season.
  - Three strategies: random; uncertainty; GROUND's rule (uncertainty, at most 3 per issue window, round-robin over spatial blocks).
- **Result (`reports/active_learning_*.md`):**
  - **Flood:** GROUND's rule beats random in 9 of 10 repeats; mean development PR-AUC over the curve is 0.081 vs 0.070 (paired interval −0.003 to +0.040). It needs 120 labels to match random's score at 840, and puts 3× as many flood windows in front of reviewers (97 vs 34 at 840).
  - **Heat:** GROUND's rule beats random in 10 of 10 repeats (+0.0095, interval +0.0025 to +0.0245), with 2.4× as many hot windows. Plain uncertainty sampling sits in between for both hazards: the window and block caps matter.
- **Limits:** flood "reviewers" in the simulation are the weak proxy labels, so this shows efficient recovery of the label model's view, not of real floods. Real reviewers are slower on hard windows.
- **Expert panel (`pipeline advisor-panel --reviewers E1 E2 E3`, then `advisor-panel-score`):**
  - Setup: 30 held-out test questions (10 per language, all 20 intents) answered by the live advisor, one blind, shuffled sheet per expert in `reports/advisor_panel/`.
  - Ratings: accuracy, actionability and fluency on 1–5, plus a safe yes/no.
  - Scoring: means with question-bootstrap intervals, the share rated ≥ 4, unsafe answers, and quadratic-weighted kappa between experts.
  - The advisor matched the expected intent on 28 of 30. One mistake: an off-topic Pidgin question got the privacy answer.
  - **Needs:** 2–3 people with flood or public-health knowledge, at least one fluent Yoruba reader.

## D-041 Heat alarms need probability ≥ 0.2 — superseded by D-043 (team chose 2026-12-22)
- **Why:** alarms already fired only on Warning (Yellow or above), but heat Warnings covered about 1 area-day in 10.
  - The live outlook had 124 of 770 heat area-days at Yellow.
  - On the hold-out, 9 of 1,332 heat Warnings were real.
  - Residents would learn to ignore the alarm.
- **Decision:** a heat Warning sends a phone alarm or push only if its calibrated probability is ≥ 0.2. Flood is unchanged. Operator warnings always alarm, and a level with no probability alarms (err on the side of warning).
  - The app still **shows** every level; only the alarm changes.
  - The same rule is in `mobile/src/outlook.ts` (`HEAT_ALARM_MIN_P`) and `Push.cs` (`HeatAlarmMinProbability`), with tests on both sides.
- **How 0.2 was chosen:** on the **development** season (19,635 heat windows, 16 dangerous), not the hold-out:

  | Rule | Alarms | Dangerous windows caught |
  |---|---|---|
  | Any Warning | 9.6% | 16/16 |
  | p ≥ 0.2 | 1.5% | 13/16 |
  | p ≥ 0.3 | 0.45% | 8/16 |
  | Amber (p ≥ 0.5) | 0.02% | 1/16 |

  The team accepted missing about 1 in 5 dangerous windows for about 6× fewer alarms.
- **Not a change to the evaluation:** this is an alarm setting after the levels are issued. The models, the levels and `reports/holdout.md` are unchanged, and the hold-out was not used to pick the number.

## D-042 Grounded outlook answers in Ask; fine-tuning deferred — proposed (2026-12-24)
- **Why:** the team's chatbot specification ("GROUND Climate Intelligence Assistant") asks Ask to explain an area's flood and heat outlook from the real prediction records, with follow-up questions, and never to invent results. Before this, Ask only gave reviewed safety answers and pointed to the Outlook tab.
- **Decision (first milestone of the specification):** questions about an area's outlook are answered by `Domain/OutlookAdvisor.cs` from the latest stored 14-day outlook, using fixed sentence templates in English, Pidgin and Yoruba. No language model writes these answers.
  - **Recognises:** area names in the question ("Akoka" means all its map cells, "Akoka South" one cell), flood or heat, comparisons of two areas, "why", and questions on what chance and confidence mean. "My area" uses the area saved on the phone.
  - **Each answer gives:** the first day's level, the highest level in the next 14 days, the Warning days, the number of Watch days, the chance and the confidence band, the outlook's issue time and model version, and operator warnings.
  - **Safeguards from the specification:** an outlook older than 36 hours is flagged as out of date; no outlook means it says so; chance (the model's probability) and confidence (how settled the forecast is for that lead) are always explained as different things; "why" uses the latest daily prediction's SHAP drivers if there is one, otherwise it says the outlook does not store reasons and gives the general drivers, labelled as general.
  - **Safety first:** emergency questions (water entering the house, heat stroke, electricity, emergency numbers) keep the reviewed safety answers even when an area is named, and advice questions without an area keep the reviewed answers.
  - **Follow-ups:** the app sends back the area of the last answer, so "and the heat?" needs no area. The server keeps no conversation (no personal data stored).
  - **App:** Ask is now a chat with history, a "New chat" button, the area being discussed, and outlook suggestions.
  - Pidgin and Yoruba template wording is marked as not yet checked, until a reviewer approves it.
- **Not done, and why:** LoRA fine-tuning of an open model (Qwen 2.5 1.5B, Llama 3.2 1B or Gemma 3 1B). The live server has under 1 GB of memory and no GPU, the development Mac is Intel with 16 GB, and there is no budget for paid APIs. The optional local-model mode (Ollama, D-031) remains for machines that can run one. Fine-tuning, and evaluating it on held-out questions, is future work.
- **Tests:** `OutlookAdvisorTests` on the real 22 Dec 2026 outlook and the real area names (area, follow-up, out-of-date, comparison, why, concept, unknown area, Pidgin, and safety questions staying with reviewed answers).

## D-043 Resident risk categories from calibrated probability; alarms from Moderate — proposed (2026-12-25)
- **Why:** the team's "Landing Page Redesign & Risk Communication Specification" asks the app to show each hazard as a category residents can act on (No expected risk, Low, Moderate, High, Very high), with the chance, a description, a status and an action. It also asks that Watch is not the default, that missing data is never shown as safe, and that one backend rule decides the category.
  - The pipeline's conformal level (none / watch / yellow / amber / red) answers a different question: whether the model can rule the hazard out. On the live outlook most area-days are Watch, even at a 1–2% flood chance. That is what residents saw as the default.
- **Decision:** the API classifies each outlook day from its calibrated probability, using per-hazard thresholds in `configs/risk_bands.json`:

  | Hazard | Low | Moderate | High | Very high |
  |---|---|---|---|---|
  | Flood | ≥ 10% | ≥ 25% | ≥ 50% | ≥ 80% |
  | Heat | ≥ 25% | ≥ 50% | ≥ 70% | ≥ 90% |

  - Below Low is "No expected risk". No probability, a level of "unknown", or a value outside 0–1 is "Prediction unavailable", never "none".
  - **One source of truth:** `Domain/Risk.cs` (`RiskBands`) is the only code that classifies. It loads and validates the file at start-up, and the outlook, the warnings feed, the push alarms and the Ask outlook answers all use it. The app only displays what the API sends.
  - The conformal level stays in the API, the dashboard and the thesis for operators and evaluation. Residents now see categories.
- **How the thresholds were chosen** (development season and live outlook only; the hold-out was not used and the models were not changed):
  - Flood is calibrated (hold-out ECE 0.005, reported before this change). The spec's defaults were kept, and High and Very high line up with the existing Amber (p ≥ 0.5) and Red (p ≥ 0.8) policy.
  - Heat over-states its chance. On development data, a predicted 0.5–0.6 was followed by heat stress about 20% of the time, 0.6–0.7 about 28%, 0.7–0.8 about 41% and 0.8–1.0 about 50%. The heat bands therefore start higher.
- **Alarms:** a push or phone alarm fires when a day reaches `alert_from` (Moderate) or above, using the same rules as before (the night before, raised, lowered). Low and No expected risk never alarm. An operator's activated warning always alarms, as at least High (Very high when Red). This replaces D-041's heat rule (p ≥ 0.2) and the Yellow-level rule.
- **Consequence, stated plainly:** the live flood model's probabilities are 0.7–7.5% (development: nothing above 0.2). With these bands, flood days are almost always "No expected risk" or "Low", and **automatic flood alarms will in practice not fire** with the current model. Only an operator's warning will alarm for flood. Heat days reach Moderate on a few hot days.
  - The team accepts this for now, because the alternative was showing residents "Watch" at a 2% chance. Lowering the flood bands (for example Moderate ≥ 5%) is a single-file change, but needs a decision with evidence. See `docs/risk_communication.md`.
- **API changes (additive, no database change):** outlook levels gain `risk` and `previousRisk`; the outlook gains `stale` (older than 36 hours) and `risk` (thresholds, `alertFrom`, category names and statuses in the requested language); warnings gain `probability`, `risk` and `updatedAt`.
- **Tests:** `RiskTests` (26 cases: bands, boundaries including float rounding, unavailable inputs, alarms and operator warnings, the config file and refusing a bad one, the public outlook fields, stale, previous category), updated `PushTests` and `WebPushTests`, and `mobile/tests/outlook.test.mjs` (`npm test`).


## D-044 Connection cap, visible overload and cached public reads — proposed (2026-12-29)
- **Why:** in a local 10,000-user test, a spike of 10,000 users in 10 s crashed the API (`reports/load_10k`). The request limit from QA D-09 limits requests, not connections. Every waiting request held a connection until the process ran out of file descriptors: about 12,500 on macOS, where .NET lowers its own limit to 10,240. Then it could neither accept connections nor open the SQLite file, and the runtime aborted with "Out of memory." at about 340 MB. Memory, CPU, blocking calls and slow clients were ruled out (`reports/load_10k/investigation`).
- **Decision:**
  - Kestrel accepts at most `Server:MaxConnections` connections (default 4,000) and closes idle ones after `Server:KeepAliveSeconds` (default 20). Caddy's upstream keepalive is 15 s, so it never reuses a connection the API has closed.
  - A request refused by the limit gets 503 with `Retry-After` (`Public:RetryAfterSeconds`, 30) and a JSON reason. Refusals are counted in the log: the first at once, then every minute (`BusyLog`).
  - The app gives every request a 20 s limit, shows "The GROUND service is busy right now" instead of "Server error 503", and retries a read once after min(Retry-After, 10 s) with jitter. Sends (reports, questions, alarm sign-ups) are never repeated automatically.
  - Public reads use the outlook cache:
    - the latest issue id is checked every 5 s, or at once after an import in the same process;
    - cells are kept 60 s;
    - warnings are kept 15 s, with expiry checked on every request and the cache cleared by operator and reviewer changes;
    - the advisor uses the cached outlook;
    - `OutlookService.Latest` reads only the two newest issues.
  - The 32 + 200 request limit itself is unchanged: raising it would only hide overload.
- **Effect (same Mac, `reports/load_10k/after_fix`):**
  - The crash reproducer and the original scenario no longer crash the API.
  - A realistic spike through Caddy (the app's own requests, gzip) served 89.5% of requests, refused the rest with 503, and had no connection failures, timeouts or 500s.
- **Not shown:** behaviour on the live VM (Linux, 1 CPU, 887 MB). Caddy used 475 MB for 10,000 phone connections locally, so a test on a VM of that size comes before a large public launch.

## D-045 API on .NET 10 — proposed (2026-12-29)
- **Why:** .NET 8 left Microsoft support on 10 November 2026, so it no longer gets security fixes. .NET 10 is the current long-term release, supported until November 2028.
- **Decision:**
  - The API and its tests target `net10.0`, with EF Core 10.0.16, Npgsql 10.0.4 and `Microsoft.AspNetCore.Mvc.Testing` 10.0.16.
  - `Microsoft.Extensions.Identity.Core` is dropped: the password hasher ships with ASP.NET Core 10.
  - The native SQLite pin (QA D-10, 2.1.14) is kept as a floor; EF 10 already needs that version.
  - CI uses the 10.0 SDK.
  - `server_setup.sh` installs `aspnetcore-runtime-10.0`: from Ubuntu's archive on 24.04, from `ppa:dotnet/backports` on 22.04. Microsoft's package feed no longer carries .NET for Ubuntu.
  - `push.sh` refuses to deploy to a server without the .NET 10 runtime. `deploy/README.md` has the one-time upgrade steps for the existing server.
- **Checked:**
  - .NET 118/118 tests pass, with no vulnerable packages.
  - The D-044 changes pass on both .NET 8 and .NET 10.
  - The connection-cap reproducer and the 10,000-user spike were rerun on the .NET 10 build (`reports/load_10k/after_fix/net10/`).
- **Not done:** the live server still runs .NET 8 until its runtime is upgraded and the release is pushed.
