# Logistic regression: flood, weather features

Fitted on the training season (31463 known windows); C = 0.01 by spatial block cross-validation; threshold 0.418 chosen on the development season. Scores are on the development season, so they are optimistic for the threshold; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 108 | 1,005 | 155 | 6,635 | 0.097 | 0.411 | 0.903 | 0.085 | 0.157 | 0.102 | 0.087 | 2.6 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 108 | 46 | 155 | 114 | 0.701 | 0.411 | 0.299 | 0.350 | 0.518 | 0.343 | 0.681 | 1.1 |

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Standardised coefficients (a sign against `feature_spec.json` is flagged, not forced):

| feature | coef | expected_sign | sign_matches |
|---|---|---|---|
| wx_fc_twb_mean_window | 1.4 | 0 | – |
| wx_fc_tmax_window | -1.3 | 0 | – |
| wx_fc_twb_max_window | 0.855 | 0 | – |
| miss_heat_hours | -0.677 | 0 | – |
| wx_fc_rain_window_sum | 0.617 | 1 | 1 |
| wx_fc_rain_window_max_1h | 0.575 | 1 | 1 |
| wx_fc_rh_mean_window | 0.385 | 0 | – |
| wx_fc_model_spread | -0.258 | 0 | – |
| ante_rain_72h | 0.217 | 1 | 1 |
| wx_fc_twb_model_spread | -0.139 | 0 | – |
| missing:wx_fc_model_spread | -0.046 | 0 | – |
| missing:wx_fc_rain_window_max_1h | -0.046 | 0 | – |
| missing:wx_fc_rain_window_sum | -0.046 | 0 | – |
| missing:wx_fc_twb_max_window | -0.046 | 0 | – |
| missing:wx_fc_twb_mean_window | -0.046 | 0 | – |
| missing:wx_fc_rh_mean_window | -0.046 | 0 | – |
| missing:wx_fc_tmax_window | -0.046 | 0 | – |
| missing:wx_fc_twb_model_spread | -0.046 | 0 | – |
| miss_fc_hours | -0.038 | 0 | – |
| ante_rain_24h | 0.038 | 1 | 1 |
| ante_rain_6h | -0.024 | 1 | 0 |

