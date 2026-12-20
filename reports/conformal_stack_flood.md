# Calibration and conformal sets: stack, flood

Calibration pool: development season. Development labels: {'positives': 263, 'negatives': 7640, 'unknowns': 72, 'prevalence': 0.0332785018347463}. Headline coverage must later use reviewed labels once each class has at least 9 reviewed cases (§8); until then these figures refer to protocol labels.

Calibration method chosen by Brier score cross-validated over time folds of the development season: none 0.1030, platt 0.0321, isotonic 0.0328 → **platt**.

| probabilities | brier | ece |
|---|---|---|
| uncalibrated | 0.103 | 0.175 |
| calibrated (platt, out-of-fold) | 0.032 | 0.007 |

Class-conditional conformal at α = 0.1: q̂(impact) = 0.9828 from 263 cases, q̂(no impact) = 0.0610 from 7640 cases. These are the development-season figures; the test of coverage is the hold-out.

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 263 | 238 | 90.5% | 86.3% | 93.8% | 90.0% | yes |
| no impact | 7,640 | 6,877 | 90.0% | 89.3% | 90.7% | 90.0% | yes |

Mean set size 1.59; empty-set rate 0.0%.

Warning levels on the development season: Warning 803, Watch 4694, No alert 2406.

Reliability (calibrated, out-of-fold):

| bin | count | mean_predicted | observed |
|---|---|---|---|
| 0.0–0.1 | 7,684 | 0.028 | 0.033 |
| 0.1–0.2 | 219 | 0.120 | 0.037 |
| 0.2–0.3 | 0 | – | – |
| 0.3–0.4 | 0 | – | – |
| 0.4–0.5 | 0 | – | – |
| 0.5–0.6 | 0 | – | – |
| 0.6–0.7 | 0 | – | – |
| 0.7–0.8 | 0 | – | – |
| 0.8–0.9 | 0 | – | – |
| 0.9–1.0 | 0 | – | – |

