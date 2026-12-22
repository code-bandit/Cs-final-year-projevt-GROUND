# Active-learning simulation: heat (D-040)

Pool: the training season's 20,075 labelled windows (1,963 positive); each window's label is revealed only when a strategy picks it. Seed set 40 windows (5 positive), then 20 rounds of 40; 10 repeats with different seed sets (shared across strategies, so differences are paired). Model: Stage B logistic regression, C = 1, 25 features. Score: PR-AUC on the development season (19,635 windows). Trained on the whole pool the same model scores 0.0064.

`aulc` is the mean development PR-AUC over all rounds (area under the learning curve); `aulc_vs_random` is the paired difference with a 95% interval over repeats. `labels_to_match_random_max` is the median number of labels a strategy needs to reach what random labelling scores with all 840.

| strategy | pr_auc@40 | pr_auc@240 | pr_auc@440 | pr_auc@840 | aulc | aulc_vs_random | aulc_vs_random_95ci | repeats_better_than_random | labels_to_match_random_max | positives_found@max |
|---|---|---|---|---|---|---|---|---|---|---|
| random | 0.004 | 0.006 | 0.006 | 0.007 | 0.006 | 0.000 | - | - | 240 (2 never) | 84.9 |
| uncertainty | 0.004 | 0.009 | 0.008 | 0.011 | 0.009 | 0.003 | -0.0017 to +0.0093 | 7/10 | 120 | 217.5 |
| ground | 0.004 | 0.016 | 0.025 | 0.010 | 0.015 | 0.009 | +0.0025 to +0.0245 | 10/10 | 120 | 201.9 |


Limits: the labels that play the reviewer are the weak proxy labels (D-029) for flood, so this measures how efficiently a strategy recovers the label model's view, not real flood truth; heat labels are observed wet-bulb (ERA5-Land). Real reviewers are slower on uncertain windows, which the simulation does not price in.

Curves: `reports/active_learning_heat_curves.csv`.
