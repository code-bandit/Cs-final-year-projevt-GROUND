# Evaluation protocol

**Status:** draft, not frozen. Freeze before any modelling (Milestone 3) and before setting `splits.frozen: true`.

## Splits (D-005)

| Set | Period | Use |
|---|---|---|
| Train | 2024-01-01 → 2025-07-31 | Fit models and the label model |
| Development | 2025-08-08 → 2025-12-31 | Features, threshold, calibration, conformal `q̂` |
| Hold-out | 2026-04-01 → 2026-10-31 | One run, after this file is frozen |

- A window counts only if it lies entirely inside a set; windows in the 7-day gaps are never evaluated.
- The model is fitted on train only, calibrated on development only, then frozen. No refit on train + development.
- Spatial block CV on the training period is a secondary check (H3 resolution-5 parents as blocks).

## No-hindsight checks (`ml/src/ground/evaluation/checks.py`)

Any failure blocks the run: inputs available by issue time; no stitched or reanalysis weather and no IMERG Final features; fitting only before the training cutoff; windows inside their split; label evidence never a feature; yearly imagery from Y−1 or earlier; provenance saved.

## Metrics

- Always with counts of positives, negatives and unknowns, and prevalence.
- Precision, recall (POD), false-alarm ratio at the development-chosen threshold; confusion matrix; PR-AUC with prevalence.
- Brier score; ECE with a reliability diagram.
- Conformal coverage per class (with binomial intervals and counts), mean set size, empty-set rate. Coverage is "not estimable" for a class with fewer than 9 calibration examples.
- Paired bootstrap intervals for model differences (1,000 resamples, by spatial block and week).
- **Two strata for every RQ2–RQ4 metric:** all known windows, and rainy windows only (`rainy_window_mm`, set on training data).
- Headline results on reviewed labels only; also report a label-model variant without the physics labelling functions.

## Comparisons (identical splits)

Rule baseline; weather-only; weather + geography (RQ3); logistic regression vs LightGBM; uncalibrated vs calibrated vs conformal (RQ4); label model vs majority vote vs single sources (RQ1).
