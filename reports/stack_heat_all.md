# Stacked model: heat, all features

Monotonic LightGBM + GNN, combined on the log-odds scale by a logistic meta-learner fitted on out-of-fold predictions from 5 time folds of the training season (3-day buffers). Meta weights: lgbm 0.291, gnn 0.224; intercept 4.065.
Threshold 0.955 chosen on the development season; the hold-out is untouched.

Out-of-fold PR-AUC on the training season: lgbm 0.373, gnn 0.349, stack 0.368 (20075 rows).

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 7 | 34 | 9 | 19,585 | 0.171 | 0.438 | 0.829 | 0.140 | 0.246 | 0.099 | 0.112 | 137.9 |

Physics constraints: the GNN is not monotonic, so the stack can break a constraint LightGBM keeps. Cell-days that moved the wrong way when one constrained feature was raised (sampled days): `wx_fc_tmax_window` 0, `wx_fc_twb_max_window` 0, `wx_fc_twb_mean_window` 0
