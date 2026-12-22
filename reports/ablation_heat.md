# Feature-group ablation: heat

Monotonic LightGBM refitted per feature set on the training season, settings by spatial block cross-validation (`cv_pr_auc`), scored on the development season (19,635 known windows, 16 positives; base rate 0.0008). Intervals: 1000 bootstrap resamples of whole cells; `diff_vs_full` is the PR-AUC change against the full set `all_emb` on the same resamples, so an interval below zero means the dropped group helps. `emb` = AlphaEarth Y-2 layer, 5 components (D-027). The hold-out is untouched.

| feature_set | groups | n_features | cv_pr_auc | dev_pr_auc | dev_brier | pr_auc_95ci | diff_vs_full | diff_95ci |
|---|---|---|---|---|---|---|---|---|
| weather | wx+ante+miss | 13 | 0.992 | 0.005 | 0.001 | 0.005-0.020 | -0.078 | -0.106 to -0.058 |
| all | wx+ante+miss+phy+built | 25 | 0.993 | 0.069 | 0.001 | 0.062-0.122 | -0.002 | -0.008 to +0.004 |
| all_emb | wx+ante+miss+phy+built+emb | 30 | 0.993 | 0.071 | 0.001 | 0.063-0.125 | 0.000 | - |
| no_wx | ante+miss+phy+built+emb | 22 | 0.920 | 0.003 | 0.080 | 0.003-0.010 | -0.082 | -0.115 to -0.060 |
| no_ante | wx+miss+phy+built+emb | 27 | 0.993 | 0.168 | 0.001 | 0.153-0.225 | 0.098 | +0.087 to +0.110 |
| no_phy | wx+ante+miss+built+emb | 23 | 0.990 | 0.095 | 0.001 | 0.088-0.141 | 0.022 | +0.016 to +0.028 |
| no_built | wx+ante+miss+phy+emb | 25 | 0.993 | 0.065 | 0.001 | 0.057-0.119 | -0.006 | -0.011 to -0.002 |

