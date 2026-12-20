# GNN: heat, weather features

Relational GCN over {'cells': 55, 'drainage_edges': 192, 'drainage_isolated_cells': 0, 'road_edges': 64, 'road_isolated_cells': 5}; 16 hidden units, 400 epochs (early stopping on the last fifth of the training season); threshold 0.334 chosen on the development season. Not monotonic: the constraints live in LightGBM.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 3 | 59 | 13 | 19,560 | 0.048 | 0.188 | 0.952 | 0.040 | 0.077 | 0.002 | 0.025 | 30.6 |

Notes: no known positives in the last fifth of train: no early stopping
