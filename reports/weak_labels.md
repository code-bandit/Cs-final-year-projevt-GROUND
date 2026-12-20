# Weak flood labels (D-029)

Labelling functions vote on each cell-window from observed rain, terrain and paving; a data-programming label model (Snorkel-style, fixed class balance) fitted on the training season weighs them. **These are not verified floods**: they are rain and ground conditions the rules associate with flooding. Evidence, where it exists, overrides them.

Class prior used: 0.500. Training cut-offs: low-HAND share >= 0.860, impervious share >= 0.398, median HAND >= 0.97 m.

| lf | votes_flood | votes_no_flood | coverage | learnt_accuracy |
|---|---|---|---|---|
| lf_dry | 0 | 32,712 | 0.814 | 0.746 |
| lf_light_rain | 0 | 5,020 | 0.125 | 0.726 |
| lf_heavy_low_ground | 644 | 0 | 0.016 | 0.990 |
| lf_heavy_paved | 632 | 0 | 0.016 | 0.988 |
| lf_extreme_rain | 414 | 0 | 0.010 | 0.990 |
| lf_heavy_high_ground | 0 | 1,038 | 0.026 | 0.550 |
| lf_evidence | 0 | 0 | 0.000 | 0.550 |


Labels per split:

| split | positive | negative | unknown |
|---|---|---|---|
| development | 263.0 | 7,640.0 | 72.0 |
| train | 1,076.0 | 30,387.0 | 272.0 |

