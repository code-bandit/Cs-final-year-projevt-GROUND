# Monotonic LightGBM: flood, weather features

Fitted on the training season (31463 known windows) with 5 monotonic constraints from `feature_spec.json`; settings {'n_estimators': 400, 'num_leaves': 15} by spatial block cross-validation; threshold 0.000 chosen on the development season. Scores are on the development season; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 143 | 1,919 | 120 | 5,721 | 0.069 | 0.544 | 0.931 | 0.066 | 0.123 | 0.037 | 0.056 | 1.7 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 143 | 61 | 120 | 99 | 0.701 | 0.544 | 0.299 | 0.441 | 0.612 | 0.602 | 0.654 | 1.1 |

Constraint check (rows where nudging a constrained feature moved the prediction the wrong way): `wx_fc_rain_window_sum` 0, `wx_fc_rain_window_max_1h` 0, `ante_rain_6h` 0, `ante_rain_24h` 0, `ante_rain_72h` 0

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Feature importance (gain):

| feature | gain | monotone | gain_share |
|---|---|---|---|
| wx_fc_rain_window_max_1h | 164,789.3 | 1 | 0.245 |
| wx_fc_rain_window_sum | 131,454.7 | 1 | 0.196 |
| wx_fc_model_spread | 68,883.3 | 0 | 0.103 |
| wx_fc_twb_mean_window | 59,545.2 | 0 | 0.089 |
| wx_fc_rh_mean_window | 56,913.0 | 0 | 0.085 |
| wx_fc_tmax_window | 55,099.9 | 0 | 0.082 |
| wx_fc_twb_max_window | 51,297.1 | 0 | 0.076 |
| wx_fc_twb_model_spread | 46,014.2 | 0 | 0.069 |
| ante_rain_72h | 16,383.4 | 1 | 0.024 |
| ante_rain_24h | 11,443.5 | 1 | 0.017 |
| ante_rain_6h | 9,277.3 | 1 | 0.014 |
| miss_heat_hours | 338.4 | 0 | 0.001 |
| miss_fc_hours | 0.000 | 0 | 0.000 |

