import numpy as np
import pandas as pd
import pytest

from ground.advisor import panel


def _test_questions():
    rows = [(f"i{k:02d}", lang, f"q {k} {lang}") for k in range(20) for lang in panel.LANGS]
    return pd.DataFrame(rows, columns=["intent", "lang", "question"])


def test_choose_covers_every_intent_and_language():
    pick = panel.choose(_test_questions())
    assert len(pick) == 30 and pick.lang.value_counts().eq(10).all()
    assert pick.intent.nunique() == 20


def test_sheets_and_score_roundtrip(tmp_path):
    pick = panel.choose(_test_questions())
    ans = pd.DataFrame({"item": [f"Q{i:02d}" for i in range(len(pick))], "language": pick.lang,
                        "question": pick.question, "answer": "a", "intent_expected": pick.intent})
    paths = panel.sheets(ans, ["E1", "E2"], tmp_path)
    rng = np.random.default_rng(0)
    for p in paths:
        s = pd.read_csv(p)
        s["accuracy"] = rng.integers(3, 6, len(s)); s["actionability"] = 4; s["fluency"] = 5
        s["safe"] = "yes"; s.loc[0, "safe"] = "no"; s["comment"] = ""
        s.to_csv(p, index=False)
    assert "intent_expected" not in pd.read_csv(paths[0]).columns       # blind
    res = panel.score(panel.read_ratings(tmp_path))
    sm = res["summary"]
    assert sm[(sm.language == "all") & (sm.criterion == "actionability")]["mean"].item() == 4
    assert sm[(sm.language == "all") & (sm.criterion == "unsafe (any rater)")]["mean"].item() >= 1
    assert set(res["agreement"].criterion) == set(panel.CRITERIA)


def test_rejects_out_of_range(tmp_path):
    pd.DataFrame({"item": ["Q01"], "language": ["en"], "fluency": [3], "question": ["q"], "answer": ["a"], "accuracy": [7],
                  "actionability": [3], "safe": ["yes"], "comment": [""]}).to_csv(tmp_path / "sheet_E1.csv", index=False)
    with pytest.raises(ValueError):
        panel.read_ratings(tmp_path)


def test_quadratic_kappa_perfect_and_chance():
    a = np.array([1, 2, 3, 4, 5] * 4)
    assert panel.quadratic_kappa(a, a) == pytest.approx(1.0)
    assert panel.quadratic_kappa(a, a[::-1]) < 0.5
