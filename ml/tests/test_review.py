import pandas as pd
import pytest

from conftest import utc
from ground.labels import review
from ground.labels.protocol import Evidence, ProtocolConfig

CFG = ProtocolConfig(version="v1-draft")


def windows(cells=("a", "b", "c"), days=4, split="train"):
    rows = []
    for d in range(days):
        ws = utc("2024-06-01 12:00") + pd.Timedelta(days=d)
        rows += [{"cell_id": c, "window_start": ws, "window_end": ws + pd.Timedelta(hours=24), "split": split}
                 for c in cells]
    return pd.DataFrame(rows)


def test_protocol_labels_keep_unknown_and_need_a_basis_for_zero():
    w = windows()
    ev = [Evidence(0, "a", utc("2024-06-01 18:00"), None, "high", 3, "g0")]
    rain = pd.DataFrame({"cell_id": ["b"], "window_start": [utc("2024-06-01 12:00")], "rain_mm": [1.0]})
    lab = review.protocol_labels(w, ev, CFG, rain).set_index(["cell_id", "window_start"])
    assert lab.loc[("a", utc("2024-06-01 12:00")), "label"] == 1
    b = lab.loc[("b", utc("2024-06-01 12:00"))]
    assert b.label == 0 and b.negative_basis == "dry_window"
    assert pd.isna(lab.loc[("c", utc("2024-06-01 12:00")), "label"])       # no evidence, no rain: unknown
    assert str(lab.label.dtype) == "Int64"


def test_counts_report_unknowns_and_prevalence_among_known():
    lab = pd.DataFrame({"split": ["train"] * 4, "label": pd.array([1, 0, None, None], dtype="Int64"),
                        "negative_basis": [None, "dry_window", None, None], "needs_review": [False, False, True, False],
                        "observed_rain_mm": [30.0, 1.0, None, None]})
    c = review.label_counts(lab, rainy_window_mm=10.0).iloc[0]
    assert (c.positive, c.negative, c.unknown, c.needs_review) == (1, 1, 2, 1)
    assert c.neg_dry_window == 1 and c.prevalence == 0.5 and c.rainy_negatives == 0


def cells_table(n=6):
    return pd.DataFrame({"cell_id": [chr(97 + i) for i in range(n)], "cv_block": [f"k{i % 3}" for i in range(n)],
                         "centroid_lat": 6.5, "centroid_lon": 3.39})


def labelled(n_cells=6, days=10):
    w = windows(tuple(chr(97 + i) for i in range(n_cells)), days)
    lab = w.assign(hazard="flood", label=pd.array([None] * len(w), dtype="Int64"), negative_basis=None,
                   evidence_ids="", needs_review=False, rationale="", observed_rain_mm=float("nan"))
    lab.loc[:9, "label"] = 1
    lab.loc[10:39, "label"] = 0
    lab.loc[10:39, "negative_basis"] = "dry_window"
    return lab


def test_sample_is_stratified_by_state_and_skips_holdout():
    lab = labelled()
    lab = pd.concat([lab, labelled().assign(split="holdout", label=pd.array([1] * len(lab), dtype="Int64"))])
    s = review.sample_for_review(lab, cells_table(), n=30, seed=1)
    assert len(s) == 30 and (s.split != "holdout").all()
    states = s.label.astype("string").fillna("unknown").value_counts()
    assert states["1"] == 10 and states["0"] == 10 and states["unknown"] == 10
    assert s.cv_block.nunique() == 3 and s.review_id.is_unique


def test_small_strata_are_topped_up_not_padded():
    lab = labelled()
    lab.loc[:9, "label"] = pd.NA            # no positives at all
    s = review.sample_for_review(lab, cells_table(), n=30, seed=1)
    assert len(s) == 30 and (s.label != 1).all()


def test_reviewer_sheets_are_blind_and_shuffled():
    s = review.sample_for_review(labelled(), cells_table(), n=12, seed=1)
    ev = pd.DataFrame(columns=["cell_id"])
    a, b = review.reviewer_sheet(s, ev, seed=2), review.reviewer_sheet(s, ev, seed=3)
    assert list(a.columns) == review.SHEET_COLUMNS
    assert "negative_basis" in a and (a.label == "").all()            # columns to fill, empty
    assert not {"split", "needs_review", "rationale_protocol"} & set(a.columns)
    assert sorted(a.review_id) == sorted(b.review_id) and list(a.review_id) != list(b.review_id)


def test_returned_sheets_are_checked():
    sheet = pd.DataFrame({"review_id": ["R1", "R2", "R3", "R4"], "label": ["1", "0", "maybe", "0"],
                          "negative_basis": ["", "dry_window", "", ""], "rationale": ["x", "x", "x", "x"],
                          "reviewer": ["OC", "OC", "OC", "OC"]})
    ok, problems = review.read_reviews(sheet, "OC.csv")
    assert list(ok.review_id) == ["R1", "R2"]
    assert any("R3" in p and "label must be" in p for p in problems)
    assert any("R4" in p and "needs negative_basis" in p for p in problems)


def test_kappa_matches_a_hand_calculation():
    # p_o = 0.75, p_e = 0.5*0.25 + 0.5*0.75 = 0.5 -> kappa = 0.5
    assert review.cohen_kappa(["1", "1", "0", "0"], ["1", "0", "0", "0"], ("0", "1")) == pytest.approx(0.5)
    assert review.cohen_kappa(["1", "0"], ["1", "0"]) == pytest.approx(1.0)


def rev(labels, code):
    return pd.DataFrame({"review_id": [f"R{i}" for i in range(len(labels))], "label": labels,
                         "negative_basis": ["dry_window" if x == "0" else "" for x in labels],
                         "rationale": "r", "reviewer": code})


def test_disagreements_go_to_adjudication_and_merge_back():
    r1, r2 = rev(["1", "0", "unknown", "1"], "OC"), rev(["1", "0", "1", "0"], "AD")
    stats, dis = review.agreement(r1, r2)
    assert stats["items_both_reviewed"] == 4 and stats["observed_agreement"] == 0.5
    assert list(dis.review_id) == ["R2", "R3"]
    sample = pd.DataFrame({"review_id": [f"R{i}" for i in range(4)], "cell_id": list("abcd")})
    pending = review.reviewed_set(sample, r1, r2)
    assert pending.resolution.tolist() == ["agreed", "agreed", "pending", "pending"]
    adj = rev(["unknown", "0"], "XY").assign(review_id=["R2", "R3"])
    done = review.reviewed_set(sample, r1, r2, adj).set_index("review_id")
    assert done.loc["R3", "reviewed_label"] == 0 and done.loc["R3", "resolution"] == "adjudicated"
    assert pd.isna(done.loc["R2", "reviewed_label"])                  # 'unknown' stays unknown
