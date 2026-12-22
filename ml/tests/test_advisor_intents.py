import json
from pathlib import Path

from ground.advisor import intents as it

ADV = Path(__file__).resolve().parents[2] / "configs" / "advisor"


def test_normalise_strips_tone_marks_and_punctuation():
    assert it.normalise("Ìkún omi ti wọ ilé mi!") == "ikun omi ti wo ile mi"
    assert it.normalise("  Water dey enter my HOUSE?? ") == "water dey enter my house"


def test_features_cover_words_pairs_and_char_ngrams():
    f = it.features("Flood dey")
    assert "w:flood" in f and "b:flood_dey" in f
    assert "c: f" in f and "c:ood " in f and "c: dey" in f


def test_every_intent_has_an_answer_in_every_language():
    qs = it.read_questions(ADV / "questions.csv")
    assert it.check_coverage(qs, it.answers(ADV)) == []
    langs = {lang for _, lang, _ in qs}
    assert langs == set(it.LANGS)


def test_test_questions_are_separate_from_training():
    train = {q for _, _, q in it.read_questions(ADV / "questions.csv")}
    test = {q for _, _, q in it.read_questions(ADV / "questions_test.csv")}
    assert not train & test


def test_trained_model_round_trips_and_answers_paraphrases(tmp_path):
    qs = it.read_questions(ADV / "questions.csv")
    vec, clf, C, cv = it.train(qs, grid=(10, 100))
    m = it.export(vec, clf, C, 0.3, tmp_path / "m.json", ["can I drive through the flood", "wetin be heat stroke"])
    saved = json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))
    assert saved["classes"] == sorted(saved["classes"])
    assert len(saved["coef"]) == len(saved["classes"]) and len(saved["coef"][0]) == len(saved["vocab"])
    assert [c["intent"] for c in m["checks"]] == ["flood_moving", "heat_stroke"]
    assert cv[C]["accuracy"] > 0.6
