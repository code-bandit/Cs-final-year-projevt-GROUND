# Stacked model: flood, all features

Monotonic LightGBM + GNN, combined on the log-odds scale by a logistic meta-learner fitted on out-of-fold predictions from 5 time folds of the training season (3-day buffers). Meta weights: lgbm 0.170, gnn 0.358; intercept 1.323.
Threshold 0.721 chosen on the development season; the hold-out is untouched.

Out-of-fold PR-AUC on the training season: lgbm 0.143, gnn 0.131, stack 0.154 (31463 rows).

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 59 | 362 | 204 | 7,278 | 0.140 | 0.224 | 0.860 | 0.094 | 0.173 | 0.103 | 0.098 | 3.0 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 59 | 3 | 204 | 157 | 0.952 | 0.224 | 0.048 | 0.222 | 0.363 | 0.315 | 0.829 | 1.3 |

Physics constraints: the GNN is not monotonic, so the stack can break a constraint LightGBM keeps. Cell-days that moved the wrong way when one constrained feature was raised (sampled days): `wx_fc_rain_window_sum` 3, `wx_fc_rain_window_max_1h` 0, `ante_rain_6h` 5, `ante_rain_24h` 0, `ante_rain_72h` 60, `phy_hand_p10` 982, `phy_low_hand_frac` 38, `phy_slope_mean` 443, `built_impervious_frac` 22
