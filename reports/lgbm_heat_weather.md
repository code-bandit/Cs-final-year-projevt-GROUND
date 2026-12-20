# Monotonic LightGBM: heat, weather features

Fitted on the training season (20075 known windows) with 3 monotonic constraints from `feature_spec.json`; settings {'n_estimators': 400, 'num_leaves': 15} by spatial block cross-validation; threshold 0.000 chosen on the development season. Scores are on the development season; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 9 | 1,254 | 7 | 18,365 | 0.007 | 0.562 | 0.993 | 0.007 | 0.014 | 0.001 | 0.005 | 6.2 |

Constraint check (rows where nudging a constrained feature moved the prediction the wrong way): `wx_fc_tmax_window` 0, `wx_fc_twb_max_window` 0, `wx_fc_twb_mean_window` 0

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Feature importance (gain):

| feature | gain | monotone | gain_share |
|---|---|---|---|
| wx_fc_twb_max_window | 137,781.2 | 1 | 0.356 |
| wx_fc_twb_mean_window | 100,960.4 | 1 | 0.261 |
| wx_fc_tmax_window | 26,103.9 | 1 | 0.067 |
| wx_fc_model_spread | 19,965.3 | 0 | 0.052 |
| ante_rain_24h | 17,126.3 | 0 | 0.044 |
| ante_rain_72h | 16,496.0 | 0 | 0.043 |
| wx_fc_twb_model_spread | 14,315.9 | 0 | 0.037 |
| wx_fc_rh_mean_window | 13,112.9 | 0 | 0.034 |
| ante_rain_6h | 12,503.8 | 0 | 0.032 |
| wx_fc_rain_window_sum | 12,270.5 | 0 | 0.032 |
| wx_fc_rain_window_max_1h | 12,031.0 | 0 | 0.031 |
| miss_heat_hours | 4,094.2 | 0 | 0.011 |
| miss_fc_hours | 0.000 | 0 | 0.000 |

