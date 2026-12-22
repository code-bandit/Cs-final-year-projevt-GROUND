# Feature-group ablation: flood

Monotonic LightGBM refitted per feature set on the training season, settings by spatial block cross-validation (`cv_pr_auc`), scored on the development season (7,903 known windows, 263 positives; base rate 0.0333). Intervals: 1000 bootstrap resamples of whole cells; `diff_vs_full` is the PR-AUC change against the full set `all_emb` on the same resamples, so an interval below zero means the dropped group helps. `emb` = AlphaEarth Y-2 layer, 5 components (D-027). The hold-out is untouched.

| feature_set | groups | n_features | cv_pr_auc | dev_pr_auc | dev_brier | pr_auc_95ci | diff_vs_full | diff_95ci |
|---|---|---|---|---|---|---|---|---|
| weather | wx+ante+miss | 13 | 0.881 | 0.056 | 0.037 | 0.044-0.068 | -0.025 | -0.031 to -0.019 |
| all | wx+ante+miss+phy+built | 25 | 0.973 | 0.079 | 0.037 | 0.069-0.091 | -0.001 | -0.002 to +0.001 |
| all_emb | wx+ante+miss+phy+built+emb | 30 | 0.974 | 0.080 | 0.037 | 0.069-0.092 | 0.000 | - |
| no_wx | ante+miss+phy+built+emb | 22 | 0.144 | 0.064 | 0.207 | 0.058-0.069 | -0.017 | -0.024 to -0.010 |
| no_ante | wx+miss+phy+built+emb | 27 | 0.968 | 0.088 | 0.039 | 0.078-0.102 | 0.009 | +0.005 to +0.016 |
| no_phy | wx+ante+miss+built+emb | 23 | 0.958 | 0.078 | 0.037 | 0.066-0.090 | -0.002 | -0.004 to +0.001 |
| no_built | wx+ante+miss+phy+emb | 25 | 0.921 | 0.077 | 0.037 | 0.067-0.087 | -0.003 | -0.006 to -0.000 |

