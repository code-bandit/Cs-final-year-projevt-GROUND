# Rule baseline: heat

Thresholds chosen on 20075 known training windows (1963 positive) by f1: `wx_fc_twb_max_window` >= 26.9.
Scored on the development season. Metrics count agreement with the available labels, not real-world detection; unknown labels are excluded and counted.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 0 | 0 | 16 | 19,619 | – | 0.000 | – | 0.000 | 0.000 | 0.001 | 0.006 | 7.5 |

