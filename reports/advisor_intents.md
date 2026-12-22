# Advisor intent model (intent-v1, D-032)

Trained 2026-12-22T04:49:48Z on 349 questions (20 intents, 4906 features). C = 100 chosen by 5-fold stratified cross-validation.
A question is answered only when the best intent has probability ≥ 0.3; otherwise the API falls back to passage search.

## Cross-validation (training questions)

| C | accuracy | answered | accuracy when answered |
|---|---|---|---|
| 1 | 0.616 | 0.014 | 1.000 |
| 3 | 0.688 | 0.335 | 0.974 |
| 10 | 0.719 | 0.590 | 0.908 |
| 30 | 0.736 | 0.731 | 0.867 |
| 100 | 0.745 | 0.834 | 0.828 |
| 300 | 0.745 | 0.891 | 0.807 |
| 1000 | 0.742 | 0.934 | 0.785 |

## Separate test questions (never used in training): 60

Accuracy 0.867; answered 0.883; accuracy when answered 0.943.

| language | questions | accuracy |
|---|---|---|
| en | 20 | 0.90 |
| pcm | 20 | 0.85 |
| yo | 20 | 0.85 |

### Test mistakes

- [pcm] "water full our parlour now": expected flood_home, got emergency_contacts (0.22)
- [pcm] "flood don comot wetin next": expected after_flood, got flood_home (0.55)
- [yo] "báwo ni mo ṣe lè fara da ooru yìí": expected heat_safe, got heat_exhaustion (0.23)
- [pcm] "how una take know say flood go happen": expected how_estimates, got report_flood (0.38)
- [yo] "báwo lẹ ṣe ń mọ̀ pé omi máa kún": expected how_estimates, got outlook (0.20)
- [en] "does this app track where I go": expected privacy, got what_ground (0.74)
- [en] "what time does the bank open": expected out_of_scope, got heat_safe (0.19)
- [yo] "ibo ni mo ti lè ra fóònù": expected out_of_scope, got report_flood (0.29)

Cross-validation folds share paraphrases written by the same people, so the separate test set is the fairer estimate. Both sets were written by the team, not collected from residents; real questions are likely to be harder.
