import numpy as np
import pandas as pd

from ground.labels.review import active_learning_sample


def frame():
    rows = []
    for d in range(6):
        for c in range(8):
            rows.append({"cell_id": f"c{c}", "window_start": pd.Timestamp("2024-06-01", tz="UTC") + pd.Timedelta(days=d),
                         "split": "train", "label": 1.0 if (c + d) % 3 == 0 else 0.0,
                         "label_prob": [0.5, 0.55, 0.9, 0.02, 0.45, 0.99, 0.6, 0.3][c], "label_source": "weak"})
    rows.append({"cell_id": "c0", "window_start": pd.Timestamp("2024-07-01", tz="UTC"), "split": "train",
                 "label": 1.0, "label_prob": 0.5, "label_source": "evidence"})
    labels = pd.DataFrame(rows)
    cells = pd.DataFrame({"cell_id": [f"c{c}" for c in range(8)], "cv_block": [f"b{c % 2}" for c in range(8)],
                          "centroid_lat": 6.5, "centroid_lon": 3.38})
    return labels, cells


def test_most_uncertain_first_and_spread_out():
    labels, cells = frame()
    out = active_learning_sample(labels, cells, 10)
    assert len(out) == 10
    assert (out.label_source == "weak").all()                       # evidence is never re-queued
    assert out.groupby("window_start").size().max() <= 3            # no single storm fills the batch
    assert set(out.cv_block) == {"b0", "b1"}
    assert out.priority.iloc[0] >= 0.9 and out.label_prob.iloc[0] in (0.5, 0.55, 0.45)


def test_model_disagreement_raises_priority():
    labels, cells = frame()
    idx = pd.MultiIndex.from_frame(labels[["cell_id", "window_start"]])
    model_p = pd.Series(np.where(labels.cell_id == "c5", 0.0, labels.label), index=idx)   # c5 is weak-labelled ~0.99
    out = active_learning_sample(labels, cells, 6, model_p=model_p)
    assert "c5" in set(out.cell_id[out.label == 1.0]) or (out.cell_id == "c5").any()
