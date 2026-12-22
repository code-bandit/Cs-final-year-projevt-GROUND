# Hold-out evaluation (single run)

Hold-out season 2026-04-01 → 2026-10-31, scored once with the models frozen in `docs/evaluation_protocol.md` (hashes in `reports/holdout_artifacts.json`). Nothing was refitted, recalibrated or re-thresholded: thresholds and conformal q̂ come from the development season. Run 2026-12-22 09:51 UTC.

## Flood

Labels: {'positives': 599, 'negatives': 10959, 'unknowns': 157, 'prevalence': 0.051825575359058663}. Flood labels are **proxies**: the training label model applied to observed rain (imerg-late 11,715 windows), terrain and paving (D-025, D-029); no verified flood reports exist for this season.

### Ranking and probability quality

| model | pr_auc | pr_auc/prevalence | brier | ece | pr_auc_95ci |
|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.276 | 5.3 | – | – | 0.214-0.341 |
| logreg_all | 0.247 | 4.8 | 0.197 | 0.330 | 0.179-0.321 |
| lgbm_weather | 0.104 | 2.0 | 0.077 | 0.076 | 0.085-0.129 |
| lgbm_all | 0.161 | 3.1 | 0.063 | 0.058 | 0.126-0.204 |
| gnn_all | 0.120 | 2.3 | 0.204 | 0.266 | 0.079-0.166 |
| stack_all | 0.119 | 2.3 | 0.210 | 0.318 | 0.089-0.158 |
| stack_all calibrated | 0.119 | 2.3 | 0.048 | 0.005 | 0.089-0.158 |

Paired differences in PR-AUC (bootstrap over spatial block × ISO week, 1000 resamples):

| comparison | mean_diff | ci_low | ci_high | share_above_0 |
|---|---|---|---|---|
| stack_all − rule baseline (fixed thresholds) | -0.157 | -0.212 | -0.110 | 0.000 |
| stack_all − lgbm_all | -0.042 | -0.063 | -0.021 | 0.000 |
| lgbm_all − lgbm_weather | 0.057 | 0.038 | 0.080 | 1.0 |
| stack_all − logreg_all | -0.127 | -0.180 | -0.077 | 0.000 |

### Decisions: fixed thresholds vs conformal levels

| stratum | decision rule | tp | fp | fn | tn | precision | pod | far | csi | f1 |
|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | rule baseline (fixed thresholds) | 213 | 772 | 386 | 10,187 | 0.216 | 0.356 | 0.784 | 0.155 | 0.269 |
| all known windows | logreg_all @ dev threshold | 459 | 4,494 | 140 | 6,465 | 0.093 | 0.766 | 0.907 | 0.090 | 0.165 |
| all known windows | lgbm_weather @ dev threshold | 493 | 5,222 | 106 | 5,737 | 0.086 | 0.823 | 0.914 | 0.085 | 0.156 |
| all known windows | lgbm_all @ dev threshold | 429 | 2,761 | 170 | 8,198 | 0.135 | 0.716 | 0.866 | 0.128 | 0.226 |
| all known windows | gnn_all @ dev threshold | 279 | 3,068 | 320 | 7,891 | 0.083 | 0.466 | 0.917 | 0.076 | 0.141 |
| all known windows | stack_all @ dev threshold | 246 | 1,661 | 353 | 9,298 | 0.129 | 0.411 | 0.871 | 0.109 | 0.196 |
| all known windows | stack + conformal: Warning only | 394 | 3,635 | 205 | 7,324 | 0.098 | 0.658 | 0.902 | 0.093 | 0.170 |
| all known windows | stack + conformal: Watch or Warning | 565 | 9,167 | 34 | 1,792 | 0.058 | 0.943 | 0.942 | 0.058 | 0.109 |
| rainy windows (>= 20 mm) | rule baseline (fixed thresholds) | 213 | 0 | 386 | 343 | 1.0 | 0.356 | 0.000 | 0.356 | 0.525 |
| rainy windows (>= 20 mm) | logreg_all @ dev threshold | 459 | 205 | 140 | 138 | 0.691 | 0.766 | 0.309 | 0.571 | 0.727 |
| rainy windows (>= 20 mm) | lgbm_weather @ dev threshold | 493 | 306 | 106 | 37 | 0.617 | 0.823 | 0.383 | 0.545 | 0.705 |
| rainy windows (>= 20 mm) | lgbm_all @ dev threshold | 429 | 57 | 170 | 286 | 0.883 | 0.716 | 0.117 | 0.654 | 0.791 |
| rainy windows (>= 20 mm) | gnn_all @ dev threshold | 279 | 84 | 320 | 259 | 0.769 | 0.466 | 0.231 | 0.408 | 0.580 |
| rainy windows (>= 20 mm) | stack_all @ dev threshold | 246 | 23 | 353 | 320 | 0.914 | 0.411 | 0.086 | 0.396 | 0.567 |
| rainy windows (>= 20 mm) | stack + conformal: Warning only | 394 | 99 | 205 | 244 | 0.799 | 0.658 | 0.201 | 0.565 | 0.722 |
| rainy windows (>= 20 mm) | stack + conformal: Watch or Warning | 565 | 329 | 34 | 14 | 0.632 | 0.943 | 0.368 | 0.609 | 0.757 |

### Conformal coverage (target 1 − α per class)

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 599 | 565 | 94.3% | 92.2% | 96.0% | 90.0% | yes |
| no impact | 10,959 | 7,324 | 66.8% | 65.9% | 67.7% | 90.0% | yes |

Mean set size 1.49; empty-set rate 0.0%. Levels issued: Warning 4029, Watch 5703, No alert 1826.

### Spatial check: stack PR-AUC per spatial block

| cv_block | windows | positives | pr_auc | prevalence |
|---|---|---|---|---|
| 87589c980ffffff | 1,474 | 101 | 0.172 | 0.069 |
| 87589c981ffffff | 213 | 17 | 0.243 | 0.080 |
| 87589c982ffffff | 1,455 | 93 | 0.108 | 0.064 |
| 87589c984ffffff | 1,457 | 38 | 0.071 | 0.026 |
| 87589c985ffffff | 1,048 | 57 | 0.085 | 0.054 |
| 87589c986ffffff | 1,065 | 84 | 0.245 | 0.079 |
| 87589c990ffffff | 195 | 3 | 0.079 | 0.015 |
| 87589c991ffffff | 1,047 | 69 | 0.086 | 0.066 |
| 87589c995ffffff | 213 | 3 | 0.086 | 0.014 |
| 87589c99cffffff | 213 | 21 | 0.078 | 0.099 |
| 87589c9a0ffffff | 213 | 3 | 0.037 | 0.014 |
| 87589c9a2ffffff | 1,065 | 49 | 0.184 | 0.046 |
| 87589c9a3ffffff | 1,474 | 55 | 0.092 | 0.037 |
| 87589c9b1ffffff | 426 | 6 | 0.049 | 0.014 |


## Heat

Labels: {'positives': 9, 'negatives': 11706, 'unknowns': 0, 'prevalence': 0.0007682458386683739}. Heat labels are observed ERA5-Land wet-bulb maxima at or above the training danger level (27.22 °C; D-016, D-028).

### Ranking and probability quality

| model | pr_auc | pr_auc/prevalence | brier | ece | pr_auc_95ci |
|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.002 | 2.7 | – | – | 0.001-0.005 |
| logreg_all | 0.002 | 2.7 | 0.045 | 0.064 | 0.001-0.005 |
| lgbm_weather | 0.002 | 2.0 | 0.007 | 0.009 | 0.001-0.003 |
| lgbm_all | 0.008 | 10.2 | 0.007 | 0.010 | 0.003-0.018 |
| gnn_all | 0.006 | 8.0 | 0.010 | 0.018 | 0.003-0.016 |
| stack_all | 0.007 | 9.5 | 0.110 | 0.208 | 0.003-0.017 |
| stack_all calibrated | 0.007 | 9.5 | 0.011 | 0.041 | 0.003-0.017 |

Paired differences in PR-AUC (bootstrap over spatial block × ISO week, 1000 resamples):

| comparison | mean_diff | ci_low | ci_high | share_above_0 |
|---|---|---|---|---|
| stack_all − rule baseline (fixed thresholds) | 0.006 | 0.002 | 0.013 | 1.0 |
| stack_all − lgbm_all | -0.001 | -0.003 | 0.001 | 0.336 |
| lgbm_all − lgbm_weather | 0.007 | 0.003 | 0.015 | 1.0 |
| stack_all − logreg_all | 0.006 | 0.002 | 0.013 | 1.0 |

### Decisions: fixed thresholds vs conformal levels

| stratum | decision rule | tp | fp | fn | tn | precision | pod | far | csi | f1 |
|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | rule baseline (fixed thresholds) | 0 | 626 | 9 | 11,080 | 0.000 | 0.000 | 1.0 | 0.000 | 0.000 |
| all known windows | logreg_all @ dev threshold | 1 | 921 | 8 | 10,785 | 0.001 | 0.111 | 0.999 | 0.001 | 0.002 |
| all known windows | lgbm_weather @ dev threshold | 0 | 1,159 | 9 | 10,547 | 0.000 | 0.000 | 1.0 | 0.000 | 0.000 |
| all known windows | lgbm_all @ dev threshold | 0 | 201 | 9 | 11,505 | 0.000 | 0.000 | 1.0 | 0.000 | 0.000 |
| all known windows | gnn_all @ dev threshold | 1 | 209 | 8 | 11,497 | 0.005 | 0.111 | 0.995 | 0.005 | 0.009 |
| all known windows | stack_all @ dev threshold | 1 | 236 | 8 | 11,470 | 0.004 | 0.111 | 0.996 | 0.004 | 0.008 |
| all known windows | stack + conformal: Warning only | 9 | 1,323 | 0 | 10,383 | 0.007 | 1.0 | 0.993 | 0.007 | 0.013 |
| all known windows | stack + conformal: Watch or Warning | 9 | 11,706 | 0 | 0 | 0.001 | 1.0 | 0.999 | 0.001 | 0.002 |

### Conformal coverage (target 1 − α per class)

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 9 | 9 | 100.0% | 66.4% | 100.0% | 90.0% | yes |
| no impact | 11,706 | 10,383 | 88.7% | 88.1% | 89.3% | 90.0% | yes |

Mean set size 1.89; empty-set rate 0.0%. Levels issued: Warning 1332, Watch 10383, No alert 0.

### Spatial check: stack PR-AUC per spatial block

| cv_block | windows | positives | pr_auc | prevalence |
|---|---|---|---|---|
| 87589c980ffffff | 1,491 | 0 | – | 0.000 |
| 87589c981ffffff | 213 | 0 | – | 0.000 |
| 87589c982ffffff | 1,491 | 0 | – | 0.000 |
| 87589c984ffffff | 1,491 | 0 | – | 0.000 |
| 87589c985ffffff | 1,065 | 0 | – | 0.000 |
| 87589c986ffffff | 1,065 | 0 | – | 0.000 |
| 87589c990ffffff | 213 | 0 | – | 0.000 |
| 87589c991ffffff | 1,065 | 0 | – | 0.000 |
| 87589c995ffffff | 213 | 0 | – | 0.000 |
| 87589c99cffffff | 213 | 0 | – | 0.000 |
| 87589c9a0ffffff | 213 | 9 | 0.111 | 0.042 |
| 87589c9a2ffffff | 1,065 | 0 | – | 0.000 |
| 87589c9a3ffffff | 1,491 | 0 | – | 0.000 |
| 87589c9b1ffffff | 426 | 0 | – | 0.000 |


