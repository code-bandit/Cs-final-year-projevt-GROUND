# Why warnings were issued: stack, heat

Development season; levels from conformal sets on calibrated probabilities. Contributions are SHAP values in log-odds (TreeSHAP from LightGBM, scaled by the meta-learner, plus one term for what the GNN adds from neighbouring cells); they add up exactly to the model's log-odds before calibration.

Levels: Watch 17744, Warning 1891.

Average impact per feature (mean |SHAP|):

| feature | group | mean_abs_log_odds |
|---|---|---|
| neighbours_gnn | gnn | 0.875 |
| wx_fc_twb_max_window | wx | 0.452 |
| wx_fc_tmax_window | wx | 0.294 |
| wx_fc_twb_mean_window | wx | 0.292 |
| built_road_km_per_km2 | built | 0.209 |
| wx_fc_model_spread | wx | 0.143 |
| wx_fc_rain_window_max_1h | wx | 0.111 |
| wx_fc_twb_model_spread | wx | 0.109 |
| ante_rain_72h | ante | 0.106 |
| wx_fc_rain_window_sum | wx | 0.101 |
| wx_fc_rh_mean_window | wx | 0.080 |
| ante_rain_24h | ante | 0.079 |
| phy_elev_mean | phy | 0.065 |
| phy_hand_median | phy | 0.053 |
| phy_low_hand_frac | phy | 0.040 |
| ante_rain_6h | ante | 0.037 |
| phy_twi_mean | phy | 0.035 |
| phy_hand_p10 | phy | 0.019 |
| built_drain_km_per_km2 | built | 0.017 |
| built_building_frac | built | 0.017 |
| built_building_per_km2 | built | 0.016 |
| miss_heat_hours | miss | 0.015 |
| phy_slope_mean | phy | 0.014 |
| built_impervious_frac | built | 0.008 |
| phy_water_frac | phy | 0.004 |
| miss_fc_hours | miss | 0.000 |

Highest-risk alerts and their main drivers:

| cell_id | issue_time | p_calibrated | level | drivers |
|---|---|---|---|---|
| 88589c9a05fffff | 2025-03-08 12:00 | 0.725 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+2.38); forecast wet-bulb temperature up to 26.8 °C (+0.90); mean elevation 5.3 m (+0.49) |
| 88589c9a05fffff | 2025-04-22 12:00 | 0.661 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+2.46); forecast wet-bulb temperature up to 26.8 °C (+0.90); mean elevation 5.3 m (+0.60) |
| 88589c9a05fffff | 2025-04-13 12:00 | 0.530 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+2.01); forecast wet-bulb temperature up to 26.7 °C (+0.82); mean elevation 5.3 m (+0.51) |
| 88589c9a05fffff | 2025-04-26 12:00 | 0.518 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+1.99); forecast wet-bulb temperature up to 26.5 °C (+0.60); mean elevation 5.3 m (+0.57) |
| 88589c9a05fffff | 2025-04-23 12:00 | 0.480 | Warning | water and traffic from neighbouring cells (drainage and road network) (no data) (+1.80); forecast wet-bulb temperature up to 26.5 °C (+0.73); mean elevation 5.3 m (+0.59) |

