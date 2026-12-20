# GNN: flood, all features

Relational GCN over {'cells': 55, 'drainage_edges': 192, 'drainage_isolated_cells': 0, 'road_edges': 64, 'road_isolated_cells': 5}; 16 hidden units, 79 epochs (early stopping on the last fifth of the training season); threshold 0.510 chosen on the development season. Not monotonic: the constraints live in LightGBM.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 76 | 652 | 187 | 6,988 | 0.104 | 0.289 | 0.896 | 0.083 | 0.153 | 0.079 | 0.089 | 2.7 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 76 | 23 | 187 | 137 | 0.768 | 0.289 | 0.232 | 0.266 | 0.420 | 0.429 | 0.756 | 1.2 |

Notes: none
