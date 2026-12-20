# Logistic regression: heat, all features

Fitted on the training season (20075 known windows); C = 10 by spatial block cross-validation; threshold 0.277 chosen on the development season. Scores are on the development season, so they are optimistic for the threshold; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 3 | 293 | 13 | 19,326 | 0.010 | 0.188 | 0.990 | 0.010 | 0.019 | 0.005 | 0.007 | 8.1 |

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Standardised coefficients (a sign against `feature_spec.json` is flagged, not forced):

| feature | coef | expected_sign | sign_matches |
|---|---|---|---|
| wx_fc_twb_max_window | 5.4 | 1 | 1 |
| wx_fc_rain_window_sum | 4.6 | 0 | – |
| wx_fc_twb_mean_window | 2.9 | 1 | 1 |
| wx_fc_rain_window_max_1h | -2.8 | 0 | – |
| wx_fc_rh_mean_window | -2.6 | 0 | – |
| miss_fc_hours | -2.0 | 0 | – |
| built_impervious_frac | 1.5 | 0 | – |
| ante_rain_24h | 1.1 | 0 | – |
| built_building_frac | -1.1 | 0 | – |
| built_road_km_per_km2 | -0.954 | 0 | – |
| wx_fc_tmax_window | 0.904 | 1 | 1 |
| ante_rain_6h | -0.787 | 0 | – |
| miss_heat_hours | 0.654 | 0 | – |
| phy_hand_median | -0.537 | 0 | – |
| phy_elev_mean | 0.420 | 0 | – |
| wx_fc_twb_model_spread | 0.312 | 0 | – |
| phy_low_hand_frac | -0.275 | 0 | – |
| ante_rain_72h | -0.245 | 0 | – |
| wx_fc_model_spread | -0.212 | 0 | – |
| missing:wx_fc_rh_mean_window | -0.163 | 0 | – |
| missing:wx_fc_twb_mean_window | -0.163 | 0 | – |
| missing:wx_fc_twb_max_window | -0.163 | 0 | – |
| missing:wx_fc_model_spread | -0.163 | 0 | – |
| missing:wx_fc_rain_window_max_1h | -0.163 | 0 | – |
| missing:wx_fc_rain_window_sum | -0.163 | 0 | – |
| missing:wx_fc_twb_model_spread | -0.163 | 0 | – |
| missing:wx_fc_tmax_window | -0.163 | 0 | – |
| phy_hand_p10 | 0.157 | 0 | – |
| phy_water_frac | -0.109 | 0 | – |
| phy_slope_mean | -0.105 | 0 | – |
| phy_twi_mean | 0.086 | 0 | – |
| built_drain_km_per_km2 | -0.057 | 0 | – |
| built_building_per_km2 | 0.015 | 0 | – |

