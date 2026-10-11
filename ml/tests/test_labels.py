"""§6: three label states; unknowns are never coerced to 0; every 0 has a basis."""
from conftest import utc
from ground.labels.protocol import Evidence, ProtocolConfig, SarPass, resolve

WS, WE = utc("2024-06-02 12:00"), utc("2024-06-03 12:00")
CFG = ProtocolConfig(version="v1-draft", sar_could_flood_mm=20.0)


def ev(i, quality="high", severity=2, group=None, cell="c1", when="2024-06-02 18:00"):
    return Evidence(i, cell, utc(when), None, quality, severity, group or f"g{i}")


def test_no_evidence_is_unknown_not_negative():
    d = resolve("c1", WS, WE, [], CFG, window_rain_mm=None)
    assert d.label is None and d.negative_basis is None


def test_high_quality_report_is_positive():
    d = resolve("c1", WS, WE, [ev(1)], CFG, window_rain_mm=40.0)
    assert d.label == 1 and d.evidence_ids == [1]


def test_two_independent_medium_sources_are_positive_but_reposts_are_not():
    assert resolve("c1", WS, WE, [ev(1, "medium"), ev(2, "medium")], CFG).label == 1
    reposts = [ev(1, "medium", group="same-outlet"), ev(2, "medium", group="same-outlet")]
    d = resolve("c1", WS, WE, reposts, CFG)
    assert d.label is None and d.needs_review


def test_low_severity_or_other_cell_or_outside_window_doesnt_count():
    items = [ev(1, severity=1), ev(2, cell="c2"), ev(3, when="2024-06-03 12:00")]  # window end is excluded
    assert resolve("c1", WS, WE, items, CFG).label is None


def test_dry_window_is_negative_with_basis():
    d = resolve("c1", WS, WE, [], CFG, window_rain_mm=1.2)
    assert d.label == 0 and d.negative_basis == "dry_window"


def test_unknown_rain_never_counts_as_dry():
    assert resolve("c1", WS, WE, [], CFG, window_rain_mm=float("nan")).label is None


def test_sar_negative_needs_a_pass_and_enough_rain():
    no_water = [SarPass(utc("2024-06-03 05:00"), False)]
    assert resolve("c1", WS, WE, [], CFG, 30.0, no_water).negative_basis == "sar_no_new_water"
    assert resolve("c1", WS, WE, [], CFG, 10.0, no_water).label is None          # too little rain to tell
    assert resolve("c1", WS, WE, [], CFG, 30.0, []).label is None                # no pass
    disabled = ProtocolConfig(version="v1-draft")                                # threshold not set yet
    assert resolve("c1", WS, WE, [], disabled, 30.0, no_water).label is None


def test_conflict_goes_to_review_as_unknown():
    d = resolve("c1", WS, WE, [ev(1)], CFG, window_rain_mm=0.5)
    assert d.label is None and d.needs_review and "conflict" in d.rationale


def test_weak_report_with_negative_basis_is_flagged():
    d = resolve("c1", WS, WE, [ev(1, "low")], CFG, window_rain_mm=0.5)
    assert d.label == 0 and d.needs_review


def test_every_negative_has_a_basis():
    cases = [
        dict(window_rain_mm=0.0),
        dict(window_rain_mm=30.0, sar_passes=[SarPass(utc("2024-06-02 20:00"), False)]),
        dict(reviewer_confirmed_no_flood=True),
    ]
    for kw in cases:
        d = resolve("c1", WS, WE, [], CFG, **kw)
        assert d.label == 0 and d.negative_basis
