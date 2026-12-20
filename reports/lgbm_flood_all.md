# Monotonic LightGBM: flood, all features

Fitted on the training season (31463 known windows) with 9 monotonic constraints from `feature_spec.json`; settings {'n_estimators': 400, 'num_leaves': 15} by spatial block cross-validation; threshold 0.004 chosen on the development season. Scores are on the development season; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 96 | 918 | 167 | 6,722 | 0.095 | 0.365 | 0.905 | 0.081 | 0.150 | 0.037 | 0.079 | 2.4 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 96 | 0 | 167 | 160 | 1.0 | 0.365 | 0.000 | 0.365 | 0.535 | 0.586 | 0.931 | 1.5 |

Constraint check (rows where nudging a constrained feature moved the prediction the wrong way): `wx_fc_rain_window_sum` 0, `wx_fc_rain_window_max_1h` 0, `ante_rain_6h` 0, `ante_rain_24h` 0, `ante_rain_72h` 0, `phy_hand_p10` 0, `phy_low_hand_frac` 0, `phy_slope_mean` 0, `built_impervious_frac` 0

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Feature importance (gain):

| feature | gain | monotone | gain_share |
|---|---|---|---|
| wx_fc_rain_window_max_1h | 172,980.4 | 1 | 0.256 |
| wx_fc_model_spread | 115,331.1 | 0 | 0.171 |
| wx_fc_rain_window_sum | 64,548.0 | 1 | 0.096 |
| wx_fc_rh_mean_window | 59,488.1 | 0 | 0.088 |
| wx_fc_twb_mean_window | 53,140.2 | 0 | 0.079 |
| wx_fc_twb_max_window | 44,391.2 | 0 | 0.066 |
| wx_fc_twb_model_spread | 40,072.0 | 0 | 0.059 |
| wx_fc_tmax_window | 32,580.7 | 0 | 0.048 |
| built_impervious_frac | 27,518.8 | 1 | 0.041 |
| ante_rain_72h | 24,611.0 | 1 | 0.036 |
| ante_rain_24h | 9,313.8 | 1 | 0.014 |
| ante_rain_6h | 9,178.0 | 1 | 0.014 |
| phy_twi_mean | 9,017.1 | 0 | 0.013 |
| phy_low_hand_frac | 8,401.1 | 1 | 0.012 |
| phy_hand_median | 2,174.7 | 0 | 0.003 |
| built_building_frac | 1,194.6 | 0 | 0.002 |
| phy_elev_mean | 595.9 | 0 | 0.001 |
| phy_slope_mean | 459.0 | -1 | 0.001 |
| built_building_per_km2 | 180.5 | 0 | 0.000 |
| phy_hand_p10 | 127.1 | -1 | 0.000 |
| built_road_km_per_km2 | 120.4 | 0 | 0.000 |
| miss_heat_hours | 88.4 | 0 | 0.000 |
| built_drain_km_per_km2 | 82.5 | 0 | 0.000 |
| phy_water_frac | 39.2 | 0 | 0.000 |
| miss_fc_hours | 0.000 | 0 | 0.000 |

