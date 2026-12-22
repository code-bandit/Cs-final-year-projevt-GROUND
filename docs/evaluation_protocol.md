# Evaluation protocol

**Status:** frozen 2026-12-22 (v1.0), before any hold-out label or outcome was downloaded or looked at. The model files scored on the hold-out are pinned by SHA-256 in `reports/holdout_artifacts.json`; `pipeline holdout` refuses to run if any of them changes. `splits.frozen: true` was set in `configs/experiment.yaml` at the same time. Changes after this point are deviations: they are listed under "Deviations" with a date and a reason, never applied silently.

## Splits (D-005, D-028)

| Set | Period | Use |
|---|---|---|
| Train | 2024-01-01 → 2025-07-31 (heat: 2024) | Fit models and the label model |
| Development | 2025-08-08 → 2025-12-31 (heat: 2025-01-08 → 2025-12-31) | Features, threshold, calibration, conformal `q̂` |
| Hold-out | 2026-04-01 → 2026-10-31 | One run, after this file is frozen |

- A window counts only if it lies entirely inside a set; windows in the 7-day gaps are never evaluated.
- The model is fitted on train only, calibrated on development only, then frozen. No refit on train + development.
- Spatial block CV on the training period is a secondary check. The blocks are the `cv_block` H3 resolution-7 parents: resolution 5 would put the whole pilot in one block.

## No-hindsight checks (`ml/src/ground/evaluation/checks.py`)

Any failure blocks the run:
- inputs available by issue time;
- no stitched or reanalysis weather and no IMERG Final features;
- fitting only before the training cutoff;
- windows inside their split;
- label evidence never a feature;
- yearly imagery from Y−1 or earlier (the embeddings use Y−2, D-027);
- provenance saved.

## What the hold-out run scores (frozen)

Per hazard (flood, heat), the files in `reports/holdout_artifacts.json`:
- the rule baseline (fixed thresholds);
- logistic regression (all features);
- monotonic LightGBM (weather, all);
- GNN (all);
- the stacked LightGBM + GNN (all) with its development threshold;
- the stack's Platt/none calibrator and class-conditional conformal sets (α = 0.10).

The deployed system uses the stack with conformal levels: Warning = {impact} only, Watch = both classes, No alert = {no impact} only.

The AlphaEarth embeddings are **not** in the frozen models. The development-season ablation (`reports/ablation_*.md`, D-038) found no gain beyond terrain and OSM features.

## Hold-out labels

- **Flood:** the protocol v1 rules on observed rain, then the weak-label model (D-029), refitted exactly as before on the **training-season rows only** (same LF cut-offs and class prior, from train), applied to hold-out windows.
  - Label rain is IMERG Final where published, else IMERG Late (D-025). For 2026 that is IMERG Late.
  - These are **proxy labels**, not verified floods. Every flood number is reported as agreement with the proxy.
- **Heat:** observed ERA5-Land wet-bulb maximum per window at or above the danger level computed from the training season (D-016, D-028). Reanalysis, so a label only, never a feature.
- No headline on reviewed labels: no reviewed hold-out labels exist (D-026). The protocol's earlier wish for a reviewed-label headline is a stated limitation, not met.

## Metrics

- Always with counts of positives, negatives and unknowns, and prevalence.
- Precision, POD, false-alarm ratio, CSI and F1 at the development-chosen threshold; confusion matrix; PR-AUC with prevalence.
- Brier score; ECE.
- Conformal coverage per class (with Clopper–Pearson intervals and counts), mean set size, empty-set rate.
- Paired bootstrap intervals for model differences: 1,000 resamples of spatial block × ISO week clusters.
- **Two strata for flood:** all known windows, and rainy windows only (`rainy_window_mm` = 20 mm, set on training data).
- Spatial check: stack PR-AUC per spatial block on the hold-out.

## Comparisons (identical windows)

- Rule baseline vs stack (RQ2).
- Weather-only vs all features (RQ3; the embeddings ablation is on development only, D-038).
- Logistic regression vs LightGBM vs GNN vs stack.
- Fixed thresholds vs uncalibrated vs calibrated vs conformal levels (RQ4).

## Decision rule fixed in advance

- The stack "beats" a comparator on ranking only if the 95% bootstrap interval of the PR-AUC difference lies above 0.
- Conformal coverage "holds" for a class if the target 0.90 lies inside, or below, its 95% interval.
- Whatever the outcome, `reports/holdout.md` is reported as produced. The hold-out is not re-run after changes to the models.

## Rehearsal

`pipeline holdout --rehearsal` runs the same code on the development season (`reports/holdout_rehearsal.md`). It was used once before the freeze to check the code; its figures are development figures, not results.

## Deviations

None yet.
