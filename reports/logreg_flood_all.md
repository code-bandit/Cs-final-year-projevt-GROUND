# Logistic regression: flood, all features

Fitted on the training season (31463 known windows); C = 0.01 by spatial block cross-validation; threshold 0.383 chosen on the development season. Scores are on the development season, so they are optimistic for the threshold; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 115 | 1,289 | 148 | 6,351 | 0.082 | 0.437 | 0.918 | 0.074 | 0.138 | 0.099 | 0.084 | 2.5 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 115 | 33 | 148 | 127 | 0.777 | 0.437 | 0.223 | 0.389 | 0.560 | 0.307 | 0.774 | 1.2 |

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Standardised coefficients (a sign against `feature_spec.json` is flagged, not forced):

| feature | coef | expected_sign | sign_matches |
|---|---|---|---|
| wx_fc_twb_mean_window | 1.3 | 0 | – |
| wx_fc_tmax_window | -1.2 | 0 | – |
| wx_fc_twb_max_window | 0.847 | 0 | – |
| miss_heat_hours | -0.681 | 0 | – |
| wx_fc_rain_window_sum | 0.624 | 1 | 1 |
| wx_fc_rain_window_max_1h | 0.549 | 1 | 1 |
| built_impervious_frac | 0.475 | 1 | 1 |
| phy_water_frac | 0.435 | 0 | – |
| wx_fc_rh_mean_window | 0.389 | 0 | – |
| built_building_frac | 0.267 | 0 | – |
| phy_twi_mean | 0.263 | 0 | – |
| wx_fc_model_spread | -0.256 | 0 | – |
| built_road_km_per_km2 | -0.250 | 0 | – |
| ante_rain_72h | 0.228 | 1 | 1 |
| wx_fc_twb_model_spread | -0.151 | 0 | – |
| phy_low_hand_frac | 0.146 | 1 | 1 |
| phy_hand_median | 0.146 | 0 | – |
| phy_slope_mean | 0.089 | -1 | 0 |
| built_building_per_km2 | -0.066 | 0 | – |
| miss_fc_hours | -0.046 | 0 | – |
| missing:wx_fc_tmax_window | -0.043 | 0 | – |
| missing:wx_fc_twb_max_window | -0.043 | 0 | – |
| missing:wx_fc_rain_window_max_1h | -0.043 | 0 | – |
| missing:wx_fc_model_spread | -0.043 | 0 | – |
| missing:wx_fc_rain_window_sum | -0.043 | 0 | – |
| missing:wx_fc_rh_mean_window | -0.043 | 0 | – |
| missing:wx_fc_twb_mean_window | -0.043 | 0 | – |
| missing:wx_fc_twb_model_spread | -0.043 | 0 | – |
| phy_hand_p10 | -0.028 | -1 | 1 |
| phy_elev_mean | 0.018 | 0 | – |
| ante_rain_24h | 0.007 | 1 | 1 |
| ante_rain_6h | 0.004 | 1 | 1 |
| built_drain_km_per_km2 | -0.001 | 0 | – |

