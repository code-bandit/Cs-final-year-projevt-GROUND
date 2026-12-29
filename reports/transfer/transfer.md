# Transfer test: frozen pilot models on the rest of Lagos State

Protocol: `docs/transfer_protocol.md` (written before any new-area data was downloaded). 6,091 cells of Lagos State outside the 55 pilot cells, season 2026-04-01 → 2026-10-31. The models are the frozen hold-out models (hashes checked against `reports/holdout_artifacts.json`); nothing was refitted, recalibrated or re-thresholded. Run 2026-12-28 19:53 UTC.

## Flood

Labels: {'positives': 41682, 'negatives': 1202737, 'unknowns': 52964, 'prevalence': 0.033495149141888704}. Flood labels are proxies: the label model fitted on the pilot's training rows, applied to observed IMERG Late rain, terrain and paving in the new cells.

### Ranking and probability quality

| model | pr_auc | pr_auc/prevalence | brier | ece | pr_auc_95ci |
|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.167 | 5.0 | – | – | 0.159-0.175 |
| logreg_all | 0.173 | 5.2 | 0.239 | 0.390 | 0.164-0.182 |
| lgbm_weather | 0.075 | 2.2 | 0.045 | 0.044 | 0.072-0.077 |
| lgbm_all | 0.136 | 4.1 | 0.036 | 0.031 | 0.131-0.141 |
| gnn_all | 0.072 | 2.1 | 0.119 | 0.198 | 0.067-0.077 |
| stack_all | 0.087 | 2.6 | 0.153 | 0.285 | 0.082-0.092 |
| stack_all calibrated | 0.087 | 2.6 | 0.032 | 0.013 | 0.082-0.092 |

Against the pilot hold-out (same models, same season):

| model | pilot hold-out pr_auc | new area pr_auc | pilot pr_auc/prevalence | new area pr_auc/prevalence | pilot ece | new area ece |
|---|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.276 | 0.167 | 5.3 | 5.0 | – | – |
| logreg_all | 0.247 | 0.173 | 4.8 | 5.2 | 0.330 | 0.390 |
| lgbm_weather | 0.104 | 0.075 | 2.0 | 2.2 | 0.076 | 0.044 |
| lgbm_all | 0.161 | 0.136 | 3.1 | 4.1 | 0.058 | 0.031 |
| gnn_all | 0.120 | 0.072 | 2.3 | 2.1 | 0.266 | 0.198 |
| stack_all | 0.119 | 0.087 | 2.3 | 2.6 | 0.318 | 0.285 |
| stack_all calibrated | 0.119 | 0.087 | 2.3 | 2.6 | 0.005 | 0.013 |

Paired differences in PR-AUC (bootstrap over spatial block × ISO week, 1000 resamples):

| comparison | mean_diff | ci_low | ci_high | share_above_0 | resamples |
|---|---|---|---|---|---|
| stack_all − rule baseline (fixed thresholds) | -0.080 | -0.087 | -0.074 | 0.000 | 1,000 |
| stack_all − lgbm_all | -0.049 | -0.053 | -0.046 | 0.000 | 1,000 |
| lgbm_all − lgbm_weather | 0.061 | 0.058 | 0.065 | 1.0 | 1,000 |
| stack_all − logreg_all | -0.086 | -0.093 | -0.079 | 0.000 | 1,000 |

### Decisions: fixed thresholds vs conformal levels

| stratum | decision rule | tp | fp | fn | tn | precision | pod | far | csi | f1 |
|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | rule baseline (fixed thresholds) | 15,129 | 81,760 | 26,553 | 1,120,977 | 0.156 | 0.363 | 0.844 | 0.123 | 0.218 |
| all known windows | logreg_all @ dev threshold | 34,464 | 576,727 | 7,218 | 626,010 | 0.056 | 0.827 | 0.944 | 0.056 | 0.106 |
| all known windows | lgbm_weather @ dev threshold | 34,100 | 598,351 | 7,582 | 604,386 | 0.054 | 0.818 | 0.946 | 0.053 | 0.101 |
| all known windows | lgbm_all @ dev threshold | 24,913 | 206,916 | 16,769 | 995,821 | 0.107 | 0.598 | 0.892 | 0.100 | 0.182 |
| all known windows | gnn_all @ dev threshold | 11,424 | 171,817 | 30,258 | 1,030,920 | 0.062 | 0.274 | 0.938 | 0.053 | 0.102 |
| all known windows | stack_all @ dev threshold | 8,679 | 66,469 | 33,003 | 1,136,268 | 0.116 | 0.208 | 0.884 | 0.080 | 0.149 |
| all known windows | stack + conformal: Warning only | 20,924 | 278,632 | 20,758 | 924,105 | 0.070 | 0.502 | 0.930 | 0.065 | 0.123 |
| all known windows | stack + conformal: Watch or Warning | 40,255 | 1,083,399 | 1,427 | 119,338 | 0.036 | 0.966 | 0.964 | 0.036 | 0.069 |
| rainy windows (>= 20 mm) | rule baseline (fixed thresholds) | 15,129 | 0 | 26,553 | 45,141 | 1.0 | 0.363 | 0.000 | 0.363 | 0.533 |
| rainy windows (>= 20 mm) | logreg_all @ dev threshold | 34,464 | 31,206 | 7,218 | 13,935 | 0.525 | 0.827 | 0.475 | 0.473 | 0.642 |
| rainy windows (>= 20 mm) | lgbm_weather @ dev threshold | 34,100 | 37,201 | 7,582 | 7,940 | 0.478 | 0.818 | 0.522 | 0.432 | 0.604 |
| rainy windows (>= 20 mm) | lgbm_all @ dev threshold | 24,913 | 7,506 | 16,769 | 37,635 | 0.768 | 0.598 | 0.232 | 0.506 | 0.672 |
| rainy windows (>= 20 mm) | gnn_all @ dev threshold | 11,424 | 5,622 | 30,258 | 39,519 | 0.670 | 0.274 | 0.330 | 0.241 | 0.389 |
| rainy windows (>= 20 mm) | stack_all @ dev threshold | 8,679 | 1,660 | 33,003 | 43,481 | 0.839 | 0.208 | 0.161 | 0.200 | 0.334 |
| rainy windows (>= 20 mm) | stack + conformal: Warning only | 20,924 | 8,236 | 20,758 | 36,905 | 0.718 | 0.502 | 0.282 | 0.419 | 0.591 |
| rainy windows (>= 20 mm) | stack + conformal: Watch or Warning | 40,255 | 40,348 | 1,427 | 4,793 | 0.499 | 0.966 | 0.501 | 0.491 | 0.658 |

### Conformal coverage (target 1 − α per class)

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 41,682 | 40,255 | 96.6% | 96.4% | 96.7% | 90.0% | yes |
| no impact | 1,202,737 | 924,105 | 76.8% | 76.8% | 76.9% | 90.0% | yes |

Mean set size 1.66; empty-set rate 0.0%. Levels issued: Warning 299556, Watch 824098, No alert 120765.

### By distance from the pilot

| distance from pilot | cells | windows | positives | prevalence | stack_pr_auc | rule_pr_auc | ece_calibrated | coverage_impact | coverage_no_impact |
|---|---|---|---|---|---|---|---|---|---|
| under 5 km | 323 | 67,955 | 4,312 | 0.064 | 0.160 | 0.322 | 0.008 | 0.971 | 0.639 |
| 5-20 km | 1,587 | 330,671 | 13,158 | 0.040 | 0.107 | 0.201 | 0.011 | 0.957 | 0.746 |
| over 20 km | 4,181 | 845,793 | 24,212 | 0.029 | 0.064 | 0.150 | 0.016 | 0.970 | 0.787 |


## Heat

Labels: {'positives': 27779, 'negatives': 1269604, 'unknowns': 0, 'prevalence': 0.021411564665175974}. Heat labels: ERA5-Land wet-bulb maximum at or above the pilot's training danger level (27.22 °C).

### Ranking and probability quality

| model | pr_auc | pr_auc/prevalence | brier | ece | pr_auc_95ci |
|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.065 | 3.0 | – | – | 0.062-0.068 |
| logreg_all | 0.054 | 2.5 | 0.053 | 0.060 | 0.052-0.057 |
| lgbm_weather | 0.053 | 2.5 | 0.027 | 0.028 | 0.051-0.056 |
| lgbm_all | 0.052 | 2.4 | 0.027 | 0.027 | 0.049-0.055 |
| gnn_all | 0.071 | 3.3 | 0.030 | 0.031 | 0.068-0.075 |
| stack_all | 0.065 | 3.1 | 0.160 | 0.279 | 0.062-0.069 |
| stack_all calibrated | 0.065 | 3.1 | 0.028 | 0.034 | 0.062-0.069 |

Against the pilot hold-out (same models, same season):

| model | pilot hold-out pr_auc | new area pr_auc | pilot pr_auc/prevalence | new area pr_auc/prevalence | pilot ece | new area ece |
|---|---|---|---|---|---|---|
| rule baseline (fixed thresholds) | 0.002 | 0.065 | 2.7 | 3.0 | – | – |
| logreg_all | 0.002 | 0.054 | 2.7 | 2.5 | 0.064 | 0.060 |
| lgbm_weather | 0.002 | 0.053 | 2.0 | 2.5 | 0.009 | 0.028 |
| lgbm_all | 0.008 | 0.052 | 10.2 | 2.4 | 0.010 | 0.027 |
| gnn_all | 0.006 | 0.071 | 8.0 | 3.3 | 0.018 | 0.031 |
| stack_all | 0.007 | 0.065 | 9.5 | 3.1 | 0.208 | 0.279 |
| stack_all calibrated | 0.007 | 0.065 | 9.5 | 3.1 | 0.041 | 0.034 |

Paired differences in PR-AUC (bootstrap over spatial block × ISO week, 1000 resamples):

| comparison | mean_diff | ci_low | ci_high | share_above_0 | resamples |
|---|---|---|---|---|---|
| stack_all − rule baseline (fixed thresholds) | 0.001 | -0.000 | 0.002 | 0.938 | 1,000 |
| stack_all − lgbm_all | 0.013 | 0.013 | 0.014 | 1.0 | 1,000 |
| lgbm_all − lgbm_weather | -0.001 | -0.002 | -0.000 | 0.006 | 1,000 |
| stack_all − logreg_all | 0.011 | 0.010 | 0.012 | 1.0 | 1,000 |

### Decisions: fixed thresholds vs conformal levels

| stratum | decision rule | tp | fp | fn | tn | precision | pod | far | csi | f1 |
|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | rule baseline (fixed thresholds) | 2,627 | 62,013 | 25,152 | 1,207,591 | 0.041 | 0.095 | 0.959 | 0.029 | 0.057 |
| all known windows | logreg_all @ dev threshold | 3,812 | 78,982 | 23,967 | 1,190,622 | 0.046 | 0.137 | 0.954 | 0.036 | 0.069 |
| all known windows | lgbm_weather @ dev threshold | 5,089 | 115,243 | 22,690 | 1,154,361 | 0.042 | 0.183 | 0.958 | 0.036 | 0.069 |
| all known windows | lgbm_all @ dev threshold | 1,161 | 21,779 | 26,618 | 1,247,825 | 0.051 | 0.042 | 0.949 | 0.023 | 0.046 |
| all known windows | gnn_all @ dev threshold | 2,072 | 27,697 | 25,707 | 1,241,907 | 0.070 | 0.075 | 0.930 | 0.037 | 0.072 |
| all known windows | stack_all @ dev threshold | 1,397 | 25,888 | 26,382 | 1,243,716 | 0.051 | 0.050 | 0.949 | 0.026 | 0.051 |
| all known windows | stack + conformal: Warning only | 17,310 | 204,833 | 10,469 | 1,064,771 | 0.078 | 0.623 | 0.922 | 0.074 | 0.139 |
| all known windows | stack + conformal: Watch or Warning | 27,779 | 1,269,604 | 0 | 0 | 0.021 | 1.0 | 0.979 | 0.021 | 0.042 |

### Conformal coverage (target 1 − α per class)

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 27,779 | 27,779 | 100.0% | 100.0% | 100.0% | 90.0% | yes |
| no impact | 1,269,604 | 1,064,771 | 83.9% | 83.8% | 83.9% | 90.0% | yes |

Mean set size 1.83; empty-set rate 0.0%. Levels issued: Warning 222143, Watch 1075240, No alert 0.

### By distance from the pilot

| distance from pilot | cells | windows | positives | prevalence | stack_pr_auc | rule_pr_auc | ece_calibrated | coverage_impact | coverage_no_impact |
|---|---|---|---|---|---|---|---|---|---|
| under 5 km | 323 | 68,799 | 628 | 0.009 | 0.019 | 0.023 | 0.039 | 1.0 | 0.860 |
| 5-20 km | 1,587 | 338,031 | 3,860 | 0.011 | 0.029 | 0.031 | 0.041 | 1.0 | 0.846 |
| over 20 km | 4,181 | 890,553 | 23,291 | 0.026 | 0.083 | 0.081 | 0.030 | 1.0 | 0.834 |


## Input shift

Share of new-area values outside the range seen in the pilot's training season (describes the shift; not a success measure).

| feature | pilot_train_min | pilot_train_max | new_area_median | share_outside_pilot_range |
|---|---|---|---|---|
| wx_fc_rain_window_sum | 0.000 | 54.0 | 4.2 | 0.000 |
| wx_fc_rain_window_max_1h | 0.000 | 16.3 | 0.990 | 0.000 |
| wx_fc_model_spread | 0.000 | 64.8 | 2.2 | 0.000 |
| wx_fc_tmax_window | 25.6 | 36.2 | 29.7 | 0.000 |
| wx_fc_twb_max_window | 20.7 | 27.5 | 25.3 | 0.011 |
| wx_fc_twb_mean_window | 18.5 | 26.9 | 24.4 | 0.000 |
| wx_fc_rh_mean_window | 40.2 | 91.8 | 84.2 | 0.013 |
| wx_fc_twb_model_spread | 0.022 | 2.0 | 0.416 | 0.001 |
| ante_rain_6h | 0.000 | 62.1 | 0.000 | 0.000 |
| ante_rain_24h | 0.000 | 101.0 | 1.6 | 0.000 |
| ante_rain_72h | 0.000 | 113.5 | 11.4 | 0.005 |
| phy_elev_mean | 0.000 | 16.5 | 4.6 | 0.144 |
| phy_hand_p10 | 0.000 | 7.8 | 0.000 | 0.096 |
| phy_hand_median | 0.000 | 11.7 | 0.620 | 0.119 |
| phy_low_hand_frac | 0.000 | 1.0 | 0.469 | 0.000 |
| phy_twi_mean | 9.2 | 12.4 | 10.4 | 0.187 |
| phy_slope_mean | 0.000 | 1.5 | 0.539 | 0.176 |
| phy_water_frac | 0.000 | 1.0 | 0.000 | 0.000 |
| built_impervious_frac | 0.000 | 0.483 | 0.007 | 0.015 |
| built_building_frac | 0.000 | 0.444 | 0.000 | 0.001 |
| built_building_per_km2 | 0.000 | 7,768.0 | 0.000 | 0.000 |
| built_road_km_per_km2 | 0.000 | 21.1 | 0.790 | 0.008 |
| built_drain_km_per_km2 | 0.000 | 11.1 | 0.000 | 0.000 |
| miss_fc_hours | 0.000 | 24.0 | 0.000 | 0.000 |
| miss_heat_hours | 0.000 | 24.0 | 0.000 | 0.000 |
| miss_ante_hours | 0.000 | 0.000 | 0.000 | 0.000 |
| src_age_hours | 0.000 | 0.000 | 0.000 | 0.000 |


