# Active-learning simulation: flood (D-040)

Pool: the training season's 31,463 labelled windows (1,076 positive); each window's label is revealed only when a strategy picks it. Seed set 40 windows (5 positive), then 20 rounds of 40; 10 repeats with different seed sets (shared across strategies, so differences are paired). Model: Stage B logistic regression, C = 1, 25 features. Score: PR-AUC on the development season (7,903 windows). Trained on the whole pool the same model scores 0.0706.

`aulc` is the mean development PR-AUC over all rounds (area under the learning curve); `aulc_vs_random` is the paired difference with a 95% interval over repeats. `labels_to_match_random_max` is the median number of labels a strategy needs to reach what random labelling scores with all 840.

| strategy | pr_auc@40 | pr_auc@240 | pr_auc@440 | pr_auc@840 | aulc | aulc_vs_random | aulc_vs_random_95ci | repeats_better_than_random | labels_to_match_random_max | positives_found@max |
|---|---|---|---|---|---|---|---|---|---|---|
| random | 0.070 | 0.067 | 0.068 | 0.072 | 0.070 | 0.000 | - | - | 160 (1 never) | 33.9 |
| uncertainty | 0.070 | 0.074 | 0.076 | 0.075 | 0.074 | 0.004 | -0.0119 to +0.0218 | 6/10 | 80 (1 never) | 101.2 |
| ground | 0.070 | 0.082 | 0.084 | 0.083 | 0.081 | 0.011 | -0.0027 to +0.0397 | 9/10 | 120 | 96.6 |


Limits: the labels that play the reviewer are the weak proxy labels (D-029) for flood, so this measures how efficiently a strategy recovers the label model's view, not real flood truth; heat labels are observed wet-bulb (ERA5-Land). Real reviewers are slower on uncertain windows, which the simulation does not price in.

Curves: `reports/active_learning_flood_curves.csv`.
