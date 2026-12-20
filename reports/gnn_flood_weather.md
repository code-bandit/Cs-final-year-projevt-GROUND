# GNN: flood, weather features

Relational GCN over {'cells': 55, 'drainage_edges': 192, 'drainage_isolated_cells': 0, 'road_edges': 64, 'road_isolated_cells': 5}; 16 hidden units, 62 epochs (early stopping on the last fifth of the training season); threshold 0.513 chosen on the development season. Not monotonic: the constraints live in LightGBM.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 263 | 7,640 | 72 | 0.033 | 102 | 787 | 161 | 6,853 | 0.115 | 0.388 | 0.885 | 0.097 | 0.177 | 0.092 | 0.095 | 2.8 |
| rainy windows (>= 20 mm) | 263 | 160 | 72 | 0.622 | 102 | 46 | 161 | 114 | 0.689 | 0.388 | 0.311 | 0.330 | 0.496 | 0.367 | 0.667 | 1.1 |

Notes: none
