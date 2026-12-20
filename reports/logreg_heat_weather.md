# Logistic regression: heat, weather features

Fitted on the training season (20075 known windows); C = 10 by spatial block cross-validation; threshold 0.122 chosen on the development season. Scores are on the development season, so they are optimistic for the threshold; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 8 | 1,140 | 8 | 18,479 | 0.007 | 0.500 | 0.993 | 0.007 | 0.014 | 0.005 | 0.005 | 6.5 |

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Standardised coefficients (a sign against `feature_spec.json` is flagged, not forced):

| feature | coef | expected_sign | sign_matches |
|---|---|---|---|
| wx_fc_twb_max_window | 5.7 | 1 | 1 |
| wx_fc_rain_window_sum | 4.4 | 0 | – |
| wx_fc_rain_window_max_1h | -2.7 | 0 | – |
| wx_fc_twb_mean_window | 2.7 | 1 | 1 |
| wx_fc_rh_mean_window | -2.5 | 0 | – |
| miss_fc_hours | -1.9 | 0 | – |
| ante_rain_24h | 1.0 | 0 | – |
| ante_rain_6h | -0.785 | 0 | – |
| wx_fc_tmax_window | 0.770 | 1 | 1 |
| miss_heat_hours | 0.690 | 0 | – |
| wx_fc_twb_model_spread | 0.340 | 0 | – |
| ante_rain_72h | -0.216 | 0 | – |
| missing:wx_fc_rain_window_sum | -0.182 | 0 | – |
| missing:wx_fc_twb_max_window | -0.182 | 0 | – |
| missing:wx_fc_rain_window_max_1h | -0.182 | 0 | – |
| missing:wx_fc_model_spread | -0.182 | 0 | – |
| missing:wx_fc_tmax_window | -0.182 | 0 | – |
| missing:wx_fc_rh_mean_window | -0.182 | 0 | – |
| missing:wx_fc_twb_mean_window | -0.182 | 0 | – |
| missing:wx_fc_twb_model_spread | -0.182 | 0 | – |
| wx_fc_model_spread | -0.135 | 0 | – |

