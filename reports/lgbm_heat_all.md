# Monotonic LightGBM: heat, all features

Fitted on the training season (20075 known windows) with 3 monotonic constraints from `feature_spec.json`; settings {'n_estimators': 400, 'num_leaves': 15} by spatial block cross-validation; threshold 0.102 chosen on the development season. Scores are on the development season; the hold-out is untouched.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 4 | 40 | 12 | 19,579 | 0.091 | 0.250 | 0.909 | 0.071 | 0.133 | 0.001 | 0.069 | 85.2 |

Constraint check (rows where nudging a constrained feature moved the prediction the wrong way): `wx_fc_tmax_window` 0, `wx_fc_twb_max_window` 0, `wx_fc_twb_mean_window` 0

Dropped features: `miss_ante_hours` (constant in train), `src_age_hours` (constant in train)

Feature importance (gain):

| feature | gain | monotone | gain_share |
|---|---|---|---|
| wx_fc_twb_max_window | 138,761.1 | 1 | 0.358 |
| wx_fc_twb_mean_window | 100,233.0 | 1 | 0.258 |
| wx_fc_tmax_window | 24,788.7 | 1 | 0.064 |
| wx_fc_model_spread | 20,039.5 | 0 | 0.052 |
| ante_rain_72h | 18,146.0 | 0 | 0.047 |
| ante_rain_24h | 14,288.2 | 0 | 0.037 |
| wx_fc_rain_window_max_1h | 13,059.5 | 0 | 0.034 |
| wx_fc_rain_window_sum | 12,467.7 | 0 | 0.032 |
| wx_fc_twb_model_spread | 12,007.1 | 0 | 0.031 |
| ante_rain_6h | 11,764.2 | 0 | 0.030 |
| wx_fc_rh_mean_window | 10,312.0 | 0 | 0.027 |
| miss_heat_hours | 3,598.9 | 0 | 0.009 |
| phy_elev_mean | 2,482.0 | 0 | 0.006 |
| built_road_km_per_km2 | 2,298.8 | 0 | 0.006 |
| phy_hand_median | 1,274.3 | 0 | 0.003 |
| phy_low_hand_frac | 690.9 | 0 | 0.002 |
| phy_slope_mean | 454.4 | 0 | 0.001 |
| phy_twi_mean | 331.0 | 0 | 0.001 |
| built_building_per_km2 | 249.4 | 0 | 0.001 |
| phy_hand_p10 | 229.9 | 0 | 0.001 |
| built_impervious_frac | 170.5 | 0 | 0.000 |
| built_building_frac | 109.7 | 0 | 0.000 |
| built_drain_km_per_km2 | 52.8 | 0 | 0.000 |
| phy_water_frac | 41.6 | 0 | 0.000 |
| miss_fc_hours | 0.000 | 0 | 0.000 |

