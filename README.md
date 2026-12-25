# GROUND

A weakly supervised, physics-constrained and uncertainty-calibrated framework for estimating local flood impact risk in a data-scarce West African city.

The project handbook (`../GROUND_Development_Guide.md`) is the specification. Section numbers in code comments (for example `§2.1`) refer to Part B of the handbook.

## Status

Complete system for team testing (2026-12-20). **To try it, follow `docs/testing/README.md`.** To put it online
(HTTPS server, dashboard, resident web app for iPhone and Android, evening outlook and push alarms), follow
`deploy/README.md`.

## Try it

| What | Where |
|---|---|
| Android app (APK, v1.0.4, 70 MB) | [Download](https://expo.dev/artifacts/eas/Cjj4icw5JIuSAKWbjKhIwfHhfwrWxQy8FWZ7O6s8x3c.apk). Open the link on an Android phone, tap the file and allow installs from the browser when asked. |
| Resident web app (iPhone or Android) | https://ground-run-yaba.denmarkeast.cloudapp.azure.com/app/ (in the browser, "Add to Home screen") |
| Review dashboard | https://ground-run-yaba.denmarkeast.cloudapp.azure.com/ |

The APK connects to the live server above. It does not receive server push alerts (no Firebase file, D-034), but the phone's
own evening check still raises the outlook alarms. Expo hosts the file and may remove it after its retention period; to build
it again run `cd mobile && npx eas-cli build -p android --profile preview` (needs the project's Expo login).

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
| Heat (`features/heat.py`, `pipeline heatobs`) | Forecast temperature and humidity, Stull wet-bulb, heat window features; ERA5-Land observed heat for labels only (D-016) |
| Built environment (`ingest/osm.py`, `features/built.py`) | OSM as of 2026-03-31 (2024-01-01 sensitivity): impervious, building, road and drain features (D-015) |
| Model-ready table (`features/table.py`) | One row per cell-window: 27 features (rain, heat, antecedent rain, terrain, built environment, missingness) in a fixed order; `configs/feature_spec.json` records unit, source, timing, missing rule and monotonic direction per hazard (§7) |
| Data audit (`ingest/audit.py`) | `reports/data_audit.md`: sources and checksums, duplicates, missingness, time ranges, evidence and label readiness |
| Label protocol v1 (`labels/protocol.py`) | Draft rules; team must confirm (D-003) |
| Rule baseline (`models/baseline.py`, `evaluation/metrics.py`) | Stage A (§8): flood = forecast rain ≥ X and low-HAND share ≥ Y; heat = forecast wet-bulb ≥ Z; thresholds fitted on train only, scored on development with counts, POD, FAR, CSI, Brier and PR-AUC vs prevalence, plus the rainy-window stratum (§9.4). Trained for flood (weak labels) and heat (2026-12-20) |
| Logistic regression (`models/logreg.py`) | Stage B (§8): median imputation + missing flags, standardised, class-weighted L2; C by spatial block CV on train; threshold on development; weather-only vs all features for RQ3; coefficient signs checked against `feature_spec.json`. Trained for flood (weak labels) and heat (2026-12-20) |
| Monotonic LightGBM (`models/lgbm.py`) | Stage B (§8): flood risk can only rise with rain, antecedent rain, low-HAND share and impervious surface and only fall with HAND and slope; heat risk only rises with wet-bulb and maximum temperature (directions from `feature_spec.json`); NaN handled natively; class-weighted; trees by spatial block CV; a post-fit check fails the run if any constraint is broken; native model file saved for ONNX. Trained for flood (weak labels) and heat (2026-12-20) |
| GNN (`models/gnn.py`, `spatial/graph.py`) | Chapter 3.4: cells as nodes; drainage edges from DEM flow directions (weighted by catchment area crossing) and road edges from the dated OSM snapshot; a relational GCN in NumPy with gradients checked against finite differences; class-weighted, early stopping on the last fifth of train (D-017). Trained for flood (weak labels) and heat (2026-12-20) |
| Stacked model (`models/stack.py`) | Chapter 3.4: LightGBM + GNN combined on the log-odds scale by a logistic meta-learner trained on out-of-fold predictions from 5 time folds of the training season (3-day buffers); a base model with a negative weight is dropped; constraint breaks by the combined model are counted and reported. Trained for flood (weak labels) and heat (2026-12-20) |
| Calibration and conformal (`models/calibrate.py`, `models/conformal.py`) | §8 Stage C, Chapter 3.5: none / Platt / isotonic chosen by Brier cross-validated over time folds of the development season; class-conditional (Mondrian) conformal at α = 0.10 on out-of-fold calibrated probabilities, with the minimum-count rule; sets → Warning / Watch / No alert; ECE, reliability, per-class coverage with exact intervals, set size, empty-set rate (RQ4). Trained for flood (weak labels) and heat (2026-12-20) |
| SHAP explanations (`models/explain.py`) | Chapter 3.5: exact TreeSHAP from LightGBM (no extra package); for the stack an exact log-odds split into per-feature contributions plus one "neighbouring cells (GNN)" term; top drivers of every Warning and Watch in plain language with values and units (D-018). Trained for flood (weak labels) and heat (2026-12-20) |
| Label review tools (`labels/review.py`) | Protocol labels for every cell-window, label counts per split, stratified blind review sheets, Cohen's κ, adjudication and the reviewed set (§6.5); guide in `docs/review_guide.md` |
| Splits and hold-out lock (`evaluation/splits.py`) | Done |
| No-hindsight checks (`evaluation/checks.py`) | §9.2 checks 1–7 |
| C# API (`backend/`) | ASP.NET Core 8 + EF Core: PostgreSQL in production (schema `infra/db/init.sql`), SQLite for local development and tests; warning lifecycle (§11.2) with audit log; cookie sign-in with operator and reviewer roles; imports the Python run file (D-019) |
| Daily prediction job (`predict/run.py`, step `predict`) | §11.1: builds the day's inputs with the training rules, checks freshness per required source, predicts with the active model and its conformal sets, attaches SHAP drivers, writes the run file the API imports; incomplete or stale inputs give `insufficient_data`, never `high` (D-021). Runs both hazards, one run file each |
| Message templates (`configs/message_templates.csv`, `Domain/Messages.cs`) | §11.4: flood and heat × yellow/amber/red warning + uncertain watch × English, Nigerian Pidgin, Yoruba (24 drafts); usable only after two different reviewers approve the exact text; comprehension tests recorded for RQ5 (D-020) |
| Review dashboard (`web/`) | React (Create React App): map of H3 cells and sortable table, drivers, history, warnings with activate/cancel and audit history, review queue, resident reports (reviewers), flood/heat switch; "experimental" banner, window, model version and freshness on every screen |
| Heat labels (`labels/heat.py`, `labels --hazard heat`) | Observed ERA5-Land wet-bulb ≥ the training 90th percentile (27.2 °C); heat's own train/development split; calibration pooled with training out-of-fold predictions when development is thin (D-028) |
| Weak flood labels (`labels/weak.py`) | Seven labelling functions on observed rain, terrain, paving and evidence; Snorkel-style data-programming label model; evidence overrides (D-029) |
| Active learning (`review-sample --strategy uncertainty`) | Review batches of the most uncertain weak labels and the largest model disagreements, spread over areas and days (D-029) |
| Resident app (`mobile/`) | Expo React Native: two-week outlook for the resident's area with alarms; active (operator-approved) warnings in English, Pidgin and Yoruba; flood reports (no personal data, ~100 m position); advisor; privacy (D-030, D-033) |
| Advisor (`Domain/Advisor.cs`, `Domain/IntentModel.cs`, `advisor/intents.py`, `configs/advisor/`) | A trained intent model picks a reviewed answer in English, Pidgin or Yoruba (0.87 accuracy on separate test questions); passage search as fallback; optional local open model (Ollama) or Claude to write answers (D-031, D-032) |
| Two-week outlook (`predict/outlook.py`, step `outlook`, `Domain/Outlook.cs`, `scripts/nightly_outlook.sh`) | Each evening the trained models on the live 16-day forecast: a flood and heat level per cell for 14 days, final the night before; the app finds its area on the phone; alarms are pushed by the server to the installed app (`Domain/Push.cs`, `docs/push_setup.md`) or raised on the phone in Expo Go (D-033, D-034) |
| Test runs (`test-runs`, `docs/testing/runs/`) | Trained models replayed on a real past day and re-dated to today, for testers without data or models |
| Evaluation forms (`docs/evaluation/`) | SUS and TAM questionnaire, task script, cross-platform checks |

## Run the tests

```bash
cd ml
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The code supports Python 3.9+; the handbook recommends 3.11. Use a Python built with OpenSSL (for example MacPorts `/opt/local/bin/python3.10`): the macOS system Python 3.9 uses LibreSSL 2.8, which Overpass and NASA servers reject. On Intel Macs add `--only-binary llvmlite,numba` to the `pip install`. LightGBM on macOS needs OpenMP: `sudo port install libomp` (or `brew install libomp`); without admin rights, point it at the copy bundled with scikit-learn: `install_name_tool -add_rpath "$PWD/.venv/lib/python3.10/site-packages/sklearn/.dylibs" .venv/lib/python3.10/site-packages/lightgbm/lib/lib_lightgbm.dylib && codesign -f -s - .venv/lib/python3.10/site-packages/lightgbm/lib/lib_lightgbm.dylib`.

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
python -m ground.pipeline heatobs --start 2024-06-01 --end 2024-06-30   # observed heat (ERA5-Land), labels only
python -m ground.pipeline built                # OSM built environment as of the config snapshot date
python -m ground.pipeline table --start 2024-01-01 --end 2025-12-31   # model-ready table + configs/feature_spec.json
python -m ground.pipeline labels --start 2024-01-01 --end 2025-12-31   # protocol labels + counts
python -m ground.pipeline review-sample --start 2024-01-01 --end 2025-12-31 --n 300 --reviewers OC AD
python -m ground.pipeline review-check --batch <batch>
python -m ground.pipeline baseline --start 2024-01-01 --end 2025-12-31   # rule baseline -> reports/baseline_flood.md
python -m ground.pipeline logreg --start 2024-01-01 --end 2025-12-31     # logistic regression -> reports/logreg_flood_*.md
python -m ground.pipeline lgbm --start 2024-01-01 --end 2025-12-31       # monotonic LightGBM -> reports/lgbm_flood_*.md
python -m ground.pipeline graph                # cell graph: drainage + road edges
python -m ground.pipeline gnn --start 2024-01-01 --end 2025-12-31        # GNN -> reports/gnn_flood_*.md
python -m ground.pipeline stack --start 2024-01-01 --end 2025-12-31      # stacked model -> reports/stack_flood_all.md
python -m ground.pipeline conformal --start 2024-01-01 --end 2025-12-31  # calibration + conformal sets -> reports/conformal_stack_flood.md
python -m ground.pipeline explain --start 2024-01-01 --end 2025-12-31    # SHAP drivers -> reports/explain_stack_flood.md
python -m ground.pipeline audit                # rewrites reports/data_audit.md (about a minute)
```

The weather step pauses about a minute between monthly downloads: Open-Meteo counts each of the 55 locations as a call. A full 2024–2025 pull takes about 20 minutes the first time and seconds afterwards (cached).

The rainfall step needs a free NASA Earthdata account: put `EARTHDATA_USERNAME` and `EARTHDATA_PASSWORD` in `ground/.env` (see `.env.example`) and approve the "NASA GESDISC DATA ARCHIVE" application in your Earthdata profile. It makes one small request per half-hour file (about 1,500 per month per product) and caches each finished day.

Outputs go to `ml/data/` (gitignored). Downloads are cached by query and listed in `data/raw/manifest.jsonl`. The features step refuses hold-out windows unless they are unlocked (§9.1) and fails if any input was available after issue time.

## Review dashboard (local, no Docker needed)

```bash
cd ml && python -m ground.pipeline dashboard-demo --start 2024-01-01 --end 2025-12-31   # demo run file
cd ../backend/Ground.Api && ASPNETCORE_ENVIRONMENT=Development dotnet run --urls http://127.0.0.1:5080
cd ../../web && npm install && npm start          # http://localhost:3000
```

Development sign-ins: `operator` / `operator-dev` and `reviewer` / `reviewer-dev` (development only, in
`appsettings.Development.json`). The demo uses real features with a placeholder score and says
**DEMO DATA, NOT A MODEL** on every screen. A real run file from the prediction job is loaded with
`dotnet run -- import <run.json>`. Tests: `cd backend && dotnet test`. After a schema change, delete
`backend/Ground.Api/ground-dev.db` (development data is rebuilt from the demo file at start-up).

## Daily run (once a model is trained)

```bash
cd ml && python -m ground.pipeline predict --start 2026-12-07 --end 2026-12-07
cd ../backend/Ground.Api && dotnet run -- import ../../ml/data/export/runs/run_2026120712_stack.json
```

Scheduled at the issue time, for example with cron (13:05 Lagos = 12:05 UTC):

```
5 12 * * *  cd /path/to/ground/ml && .venv/bin/python -m ground.pipeline predict --start $(date -u +\%F) --end $(date -u +\%F) && cd ../backend/Ground.Api && dotnet run -- import ../../ml/data/export/runs/run_$(date -u +\%Y\%m\%d)12_stack.json
```

