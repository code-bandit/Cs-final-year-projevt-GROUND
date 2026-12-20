# GNN: heat, all features

Relational GCN over {'cells': 55, 'drainage_edges': 192, 'drainage_isolated_cells': 0, 'road_edges': 64, 'road_isolated_cells': 5}; 16 hidden units, 400 epochs (early stopping on the last fifth of the training season); threshold 0.385 chosen on the development season. Not monotonic: the constraints live in LightGBM.

| stratum | positives | negatives | unknowns | prevalence | tp | fp | fn | tn | precision | pod | far | csi | f1 | brier | pr_auc | pr_auc_over_prevalence |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all known windows | 16 | 19,619 | 0 | 0.001 | 6 | 15 | 10 | 19,604 | 0.286 | 0.375 | 0.714 | 0.194 | 0.324 | 0.001 | 0.173 | 212.8 |

Notes: no known positives in the last fifth of train: no early stopping
