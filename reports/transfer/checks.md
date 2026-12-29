# Transfer test: code checks on the pilot development season

## flood

- labels: 263 positive, 7640 negative; rehearsal: {'positives': 263, 'negatives': 7640, 'unknowns': 72, 'prevalence': 0.0332785018347463}
- sparse GNN vs frozen GNN: max |Δp| = 7.8e-16; stack: 3.3e-16
- PR-AUC vs rehearsal: largest difference 0.0e+00
  rule baseline (fixed thresholds) 0.1046 (rehearsal 0.1046); logreg_all 0.0843 (rehearsal 0.0843); lgbm_weather 0.0556 (rehearsal 0.0556); lgbm_all 0.0794 (rehearsal 0.0794); gnn_all 0.0465 (rehearsal 0.0465); stack_all 0.0595 (rehearsal 0.0595); stack_all calibrated 0.0595 (rehearsal 0.0595)

## heat

- labels: 0 positive, 7975 negative; rehearsal: one class (see holdout_rehearsal.md)
- sparse GNN vs frozen GNN: max |Δp| = 5.6e-18; stack: 2.8e-16

**All checks pass.**
