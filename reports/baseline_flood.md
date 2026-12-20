# Rule baseline: flood

Thresholds chosen on 31463 known training windows (1076 positive) by f1: `wx_fc_rain_window_sum` >= 7.43, `phy_low_hand_frac` >= 0.643.
Scored on the development season. Metrics count agreement with the available labels, not real-world detection; unknown labels are excluded and counted.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 24 | 280 | 239 | 7,360 | 0.079 | 0.091 | 0.921 | 0.044 | 0.085 | 0.066 | 0.105 | 3.1 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 24 | 0 | 239 | 160 | 1.0 | 0.091 | 0.000 | 0.091 | 0.167 | 0.565 | 0.650 | 1.0 |

