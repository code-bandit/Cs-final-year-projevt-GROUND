# Why warnings were issued: stack, flood

Development season; levels from conformal sets on calibrated probabilities. Contributions are SHAP values in log-odds (TreeSHAP from LightGBM, scaled by the meta-learner, plus one term for what the GNN adds from neighbouring cells); they add up exactly to the model's log-odds before calibration.

Levels: Watch 4441, No alert 2410, Warning 1124.

Average impact per feature (mean |SHAP|):

| feature | group | mean_abs_log_odds |
|---|---|---|
| neighbours_gnn | gnn | 1.2 |
| wx_fc_rain_window_sum | wx | 0.209 |
| wx_fc_model_spread | wx | 0.185 |
| built_impervious_frac | built | 0.181 |
| wx_fc_rain_window_max_1h | wx | 0.138 |
| wx_fc_twb_model_spread | wx | 0.124 |
| wx_fc_twb_max_window | wx | 0.110 |
| phy_low_hand_frac | phy | 0.099 |
| wx_fc_tmax_window | wx | 0.097 |
| wx_fc_twb_mean_window | wx | 0.086 |
| wx_fc_rh_mean_window | wx | 0.079 |
| ante_rain_72h | ante | 0.070 |
| phy_hand_median | phy | 0.058 |
| phy_twi_mean | phy | 0.052 |
| ante_rain_24h | ante | 0.030 |
| ante_rain_6h | ante | 0.027 |
| built_building_frac | built | 0.017 |
| phy_hand_p10 | phy | 0.015 |
| phy_elev_mean | phy | 0.013 |
| built_building_per_km2 | built | 0.008 |
| built_road_km_per_km2 | built | 0.007 |
| phy_slope_mean | phy | 0.007 |
| built_drain_km_per_km2 | built | 0.001 |
| miss_heat_hours | miss | 0.000 |
| phy_water_frac | phy | 0.000 |
| miss_fc_hours | miss | 0.000 |

Highest-risk alerts and their main drivers:

| cell_id | issue_time | p_calibrated | level | drivers |
|---|---|---|---|---|
| 88589c982bfffff | 2025-10-07 12:00 | 0.220 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+3.22); forecast rain 29 mm in the next 24 hours (+0.65); forecast downpour of 5 mm in the wettest hour (+0.37) |
| 88589c9829fffff | 2025-10-07 12:00 | 0.216 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+3.20); forecast rain 29 mm in the next 24 hours (+0.65); forecast downpour of 5 mm in the wettest hour (+0.39) |
| 88589c9805fffff | 2025-10-07 12:00 | 0.211 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+3.14); forecast rain 29 mm in the next 24 hours (+0.65); forecast downpour of 5 mm in the wettest hour (+0.38) |
| 88589c9913fffff | 2025-10-07 12:00 | 0.209 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+3.09); forecast rain 29 mm in the next 24 hours (+0.65); forecast downpour of 5 mm in the wettest hour (+0.37) |
| 88589c99cdfffff | 2025-10-07 12:00 | 0.199 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+2.96); forecast rain 29 mm in the next 24 hours (+0.65); forecast downpour of 5 mm in the wettest hour (+0.37) |

