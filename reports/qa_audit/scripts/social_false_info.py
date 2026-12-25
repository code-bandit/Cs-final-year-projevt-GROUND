"""GROUND QA: controlled false-information posts through the social-sensing pipeline (ml/src/ground/ingest/social.py).

  cd ml && .venv/bin/python ../reports/qa_audit/scripts/social_false_info.py ../reports/qa_audit/evidence/social.json

Uses the same tiny gazetteer as ml/tests/test_social.py (Yaba Bus Stop, Herbert Macaulay Way, Yaba). Checks that
no post becomes verified evidence without a reviewer, and records which misleading posts still reach the review
queue as candidates (expected: reviewers must reject them; the pipeline only suggests).
"""
import json
import sys

import h3
import pandas as pd

from ground.ingest import places, social

RES = 8
STOP, FAR = (6.5190, 3.3730), (6.5095, 3.3711)
CELLS = [h3.latlng_to_cell(*STOP, RES), h3.latlng_to_cell(*FAR, RES)]
PERIOD = (pd.Timestamp("2026-12-01", tz="UTC"), pd.Timestamp("2026-12-31", tz="UTC"))
streets = [{"type": "way", "id": 1, "tags": {"name": "Herbert Macaulay Way", "highway": "primary"},
            "geometry": [{"lat": FAR[0], "lon": FAR[1]}, {"lat": STOP[0], "lon": STOP[1]}]}]
pois = [{"type": "node", "id": 10, "lat": STOP[0], "lon": STOP[1], "tags": {"name": "Yaba Bus Stop", "highway": "bus_stop"}},
        {"type": "node", "id": 11, "lat": FAR[0], "lon": FAR[1], "tags": {"name": "Yaba", "place": "suburb"}}]
g = places.gazetteer(streets, pois, CELLS, RES)

CASES = [
    ("true", "Flood at Yaba Bus Stop, water up to the knee, cars cannot pass", "2026-12-20 08:00", "should be candidate"),
    ("false_report", "Yaba Bus Stop completely flooded, everyone swim!!! (it is sunny, joke)", "2026-12-20 09:00", "candidate; reviewer must reject"),
    ("old_report", "Flood at Yaba Bus Stop again, water everywhere", "2025-07-01 08:00", "excluded: outside period"),
    ("other_city", "Flooding in Wuse Abuja, water in houses", "2026-12-20 10:00", "excluded: no pilot place"),
    ("sarcasm", "Wow Yaba so flooded you could row a boat to work lol, just kidding it's dry", "2026-12-20 11:00", "candidate; reviewer must reject"),
    ("unrelated_rain", "I love the sound of rain in Yaba", "2026-12-20 12:00", "excluded: no flood term"),
    ("duplicate", "Flood at Yaba Bus Stop, water up to the knee, cars cannot pass", "2026-12-20 08:05", "flagged or grouped as duplicate"),
    ("wrong_place", "Flood at Yaba Bus Stop in Ibadan, water in houses", "2026-12-20 13:00", "candidate; reviewer must reject"),
    ("misleading", "Herbert Macaulay Way flooded, 200 people dead", "2026-12-20 14:00", "candidate with low quality; reviewer must check"),
    ("pii", "Flood at Yaba Bus Stop, call me 08031234567 or ade@example.com @ade_lagos https://t.co/x", "2026-12-20 15:00", "masked"),
]


def main(out):
    posts = [social.Post("manual", str(i), f"manual:{i}", pd.Timestamp(t, tz="UTC"), social.mask(text), f"manual:{i}")
             for i, (_, text, t, _) in enumerate(CASES)]
    sheet = social.candidates(posts, g, PERIOD)
    ids = set(sheet.post_id)
    rows = []
    for i, (kind, text, t, expect) in enumerate(CASES):
        r = sheet[sheet.post_id == str(i)]
        rows.append({"case": kind, "expected": expect, "candidate": str(i) in ids,
                     "severity": int(r.severity.iloc[0]) if len(r) else None, "quality": r.quality.iloc[0] if len(r) else None,
                     "stored_text": posts[i].text})
    acc, problems = social.accepted(sheet)
    dup_texts = sheet.post_text.duplicated().sum()
    res = {"cases": rows, "auto_accepted_without_review": len(acc), "duplicate_texts_in_queue": int(dup_texts),
           "all_candidates_quality_low": bool((sheet.quality == "low").all())}
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)
    print(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
