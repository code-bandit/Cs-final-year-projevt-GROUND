# Calibration and conformal sets: stack, heat

Calibration pool: development season + training out-of-fold predictions (20,075 rows), because development has fewer than 50 cases of a class (D-028). Development labels: {'positives': 16, 'negatives': 19619, 'unknowns': 0, 'prevalence': 0.0008148714031066972}. Headline coverage must later use reviewed labels once each class has at least 9 reviewed cases (§8); until then these figures refer to protocol labels.

Calibration method chosen by Brier score cross-validated over time folds of the development season: none 0.1133, platt 0.0507, isotonic 0.0558 → **platt**.

| probabilities | brier | ece |
|---|---|---|
| uncalibrated | 0.113 | 0.198 |
| calibrated (platt, out-of-fold) | 0.051 | 0.041 |

Class-conditional conformal at α = 0.1: q̂(impact) = 0.9995 from 1979 cases, q̂(no impact) = 0.0842 from 37731 cases. These are the development-season figures; the test of coverage is the hold-out.

| class | cases | covered | coverage | ci_low | ci_high | target | estimable |
|---|---|---|---|---|---|---|---|
| impact | 1,979 | 1,782 | 90.0% | 88.6% | 91.3% | 90.0% | yes |
| no impact | 37,731 | 33,959 | 90.0% | 89.7% | 90.3% | 90.0% | yes |

Mean set size 1.77; empty-set rate 0.0%.

Warning levels on the development season: Warning 4066, Watch 30495, No alert 5149.

Reliability (calibrated, out-of-fold):

| bin | count | mean_predicted | observed |
|---|---|---|---|
| 0.0–0.1 | 36,327 | 0.016 | 0.047 |
| 0.1–0.2 | 2,289 | 0.139 | 0.036 |
| 0.2–0.3 | 526 | 0.244 | 0.074 |
| 0.3–0.4 | 160 | 0.340 | 0.050 |
| 0.4–0.5 | 86 | 0.447 | 0.116 |
| 0.5–0.6 | 61 | 0.550 | 0.197 |
| 0.6–0.7 | 46 | 0.648 | 0.283 |
| 0.7–0.8 | 39 | 0.756 | 0.410 |
| 0.8–0.9 | 80 | 0.842 | 0.500 |
| 0.9–1.0 | 96 | 0.955 | 0.469 |

