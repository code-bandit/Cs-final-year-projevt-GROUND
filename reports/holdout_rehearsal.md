# Rehearsal of the hold-out code on the development season (not a result)

Hold-out season 2025-08-08 → 2025-12-31, scored once with the models frozen in `docs/evaluation_protocol.md` (hashes in `reports/holdout_artifacts.json`). Nothing was refitted, recalibrated or re-thresholded: thresholds and conformal q̂ come from the development season. Run 2026-12-22 09:02 UTC.

## Flood

Labels: {'positives': 263, 'negatives': 7640, 'unknowns': 72, 'prevalence': 0.0332785018347463}. Flood labels are **proxies**: the training label model applied to observed IMERG Late rain, terrain and paving (D-025, D-029); no verified flood reports exist for 2026.

### Ranking and probability quality

| model | pr_auc | pr_auc/prevalence | brier | ece | pr_auc_95ci |
|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.105 | 3.1 | – | – | 0.081-0.143 |
| logreg_all | 0.084 | 2.5 | 0.099 | 0.190 | 0.060-0.128 |
| lgbm_weather | 0.056 | 1.7 | 0.037 | 0.037 | 0.042-0.076 |
| lgbm_all | 0.079 | 2.4 | 0.037 | 0.035 | 0.062-0.108 |
| gnn_all | 0.046 | 1.4 | 0.081 | 0.104 | 0.035-0.064 |
| stack_all | 0.059 | 1.8 | 0.103 | 0.173 | 0.045-0.082 |
| stack_all calibrated | 0.059 | 1.8 | 0.032 | 0.006 | 0.045-0.082 |

Paired differences in PR-AUC (bootstrap over spatial block × ISO week, 1000 resamples):

| comparison | mean_diff | ci_low | ci_high | share_above_0 |
|---|---|---|---|---|
| stack_all − rule baseline (fixed thresholds) | -0.047 | -0.073 | -0.026 | 0.000 |
| stack_all − lgbm_all | -0.020 | -0.032 | -0.012 | 0.000 |
| lgbm_all − lgbm_weather | 0.024 | 0.016 | 0.035 | 1.0 |
| stack_all − logreg_all | -0.028 | -0.056 | -0.010 | 0.000 |

### Decisions: fixed thresholds vs conformal levels

| stratum | decision rule | tp | fp | fn | tn | precision | pod | far | csi | f1 |
|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | rule baseline (fixed thresholds) | 24 | 280 | 239 | 7,360 | 0.079 | 0.091 | 0.921 | 0.044 | 0.085 |
| all known windows | logreg_all @ dev threshold | 115 | 1,289 | 148 | 6,351 | 0.082 | 0.437 | 0.918 | 0.074 | 0.138 |
| all known windows | lgbm_weather @ dev threshold | 143 | 1,919 | 120 | 5,721 | 0.069 | 0.544 | 0.931 | 0.066 | 0.123 |
| all known windows | lgbm_all @ dev threshold | 96 | 918 | 167 | 6,722 | 0.095 | 0.365 | 0.905 | 0.081 | 0.150 |
| all known windows | gnn_all @ dev threshold | 36 | 638 | 227 | 7,002 | 0.053 | 0.137 | 0.947 | 0.040 | 0.077 |
| all known windows | stack_all @ dev threshold | 24 | 359 | 239 | 7,281 | 0.063 | 0.091 | 0.937 | 0.039 | 0.074 |
| all known windows | stack + conformal: Warning only | 73 | 1,006 | 190 | 6,634 | 0.068 | 0.278 | 0.932 | 0.058 | 0.109 |
| all known windows | stack + conformal: Watch or Warning | 254 | 5,265 | 9 | 2,375 | 0.046 | 0.966 | 0.954 | 0.046 | 0.088 |
| rainy windows (>= 20 mm) | rule baseline (fixed thresholds) | 24 | 0 | 239 | 160 | 1.0 | 0.091 | 0.000 | 0.091 | 0.167 |
| rainy windows (>= 20 mm) | logreg_all @ dev threshold | 115 | 33 | 148 | 127 | 0.777 | 0.437 | 0.223 | 0.389 | 0.560 |
| rainy windows (>= 20 mm) | lgbm_weather @ dev threshold | 143 | 61 | 120 | 99 | 0.701 | 0.544 | 0.299 | 0.441 | 0.612 |
| rainy windows (>= 20 mm) | lgbm_all @ dev threshold | 96 | 0 | 167 | 160 | 1.0 | 0.365 | 0.000 | 0.365 | 0.535 |
| rainy windows (>= 20 mm) | gnn_all @ dev threshold | 36 | 9 | 227 | 151 | 0.800 | 0.137 | 0.200 | 0.132 | 0.234 |
| rainy windows (>= 20 mm) | stack_all @ dev threshold | 24 | 0 | 239 | 160 | 1.0 | 0.091 | 0.000 | 0.091 | 0.167 |
| rainy windows (>= 20 mm) | stack + conformal: Warning only | 73 | 8 | 190 | 152 | 0.901 | 0.278 | 0.099 | 0.269 | 0.424 |
| rainy windows (>= 20 mm) | stack + conformal: Watch or Warning | 254 | 102 | 9 | 58 | 0.714 | 0.966 | 0.286 | 0.696 | 0.821 |

### Conformal coverage (target 1 − α per class)

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 263 | 254 | 96.6% | 93.6% | 98.4% | 90.0% | yes |
| no impact | 7,640 | 6,634 | 86.8% | 86.1% | 87.6% | 90.0% | yes |

Mean set size 1.56; empty-set rate 0.0%. Levels issued: Warning 1079, Watch 4440, No alert 2384.

### Spatial check: stack PR-AUC per spatial block

| cv_block | windows | positives | pr_auc | prevalence |
|---|---|---|---|---|
| 87589c980ffffff | 1,007 | 47 | 0.084 | 0.047 |
| 87589c981ffffff | 145 | 9 | 0.106 | 0.062 |
| 87589c982ffffff | 999 | 39 | 0.086 | 0.039 |
| 87589c984ffffff | 999 | 15 | 0.032 | 0.015 |
| 87589c985ffffff | 717 | 29 | 0.060 | 0.040 |
| 87589c986ffffff | 725 | 37 | 0.093 | 0.051 |
| 87589c990ffffff | 137 | 1 | 0.025 | 0.007 |
| 87589c991ffffff | 717 | 29 | 0.064 | 0.040 |
| 87589c995ffffff | 145 | 1 | 0.022 | 0.007 |
| 87589c99cffffff | 145 | 9 | 0.051 | 0.062 |
| 87589c9a0ffffff | 145 | 1 | 0.030 | 0.007 |
| 87589c9a2ffffff | 725 | 21 | 0.082 | 0.029 |
| 87589c9a3ffffff | 1,007 | 23 | 0.046 | 0.023 |
| 87589c9b1ffffff | 290 | 2 | 0.027 | 0.007 |


## Heat

Labels: {'positives': 0, 'negatives': 7975, 'unknowns': 0, 'prevalence': 0.0}. Heat labels are observed ERA5-Land wet-bulb maxima at or above the training danger level (27.22 °C; D-016, D-028).

Only one class among known hold-out labels: ranking metrics are not estimable.

