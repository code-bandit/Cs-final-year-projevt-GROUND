# Collecting flood evidence (Yaba–Bariga)

**Who:** R1 leads; everyone helps. **Template:** `ml/data_templates/evidence_template.csv`.
Save filled sheets as `ml/data/raw/evidence/<your-initials>_<batch>.csv` (gitignored) and run:

```bash
python -m ground.ingest.evidence ml/data/raw/evidence/*.csv
```

The loader checks every row and tells you what to fix.

## Period

Collect for **2024-01-19 to 2025-07-31** (training period) first. Do **not** look for hold-out evidence (April–October 2026) until the label protocol is frozen (§6, D-005).

## Where to look

- Lagos State Emergency Management Agency (LASEMA) and NEMA situation reports and press releases.
- Lagos State Ministry of the Environment / Drainage Services announcements.
- News: Punch, Vanguard, Guardian Nigeria, Premium Times, Channels TV, TVC; search "flood" with Yaba, Akoka, Bariga, Ebute Metta, Makoko, Iwaya, Onike, Sabo, Abule-Ijesha, Igbobi, Shomolu, Pedro, Gbagada border, Herbert Macaulay Way, Murtala Muhammed Way, Ikorodu Road.
- Public posts (X, Facebook, Nairaland) **only where the platform's terms allow**. Record the link, never usernames.
- University of Lagos (Akoka) campus notices about flooding.

## One row per report

| Column | What to write |
|---|---|
| `source_type` | `agency`, `news`, `post`, `other` |
| `source_name` | Outlet or agency, e.g. `Punch`, `LASEMA` |
| `source_group` | Same value for items from the same outlet or reposts of one item (they count as one source) |
| `url` | Link to the item |
| `published_at` | When it was published, with timezone, e.g. `2024-06-10T09:30+01:00` |
| `event_start`, `event_end` | When the flooding happened (local time with `+01:00`). Leave `event_end` empty for a single moment. If only the date is known, use `T00:00+01:00` and `T23:59+01:00` and set `time_precision` to `day` |
| `time_precision` | `hour`, `day` |
| `place_text` | Place as written, e.g. "Herbert Macaulay Way by Yaba bus stop" |
| `lat`, `lon` | Your best point for that place (from a map), decimal degrees |
| `location_precision` | `exact`, `street`, `neighbourhood`, `district` |
| `severity` | 0 none, 1 nuisance, **2 road impassable**, **3 water in buildings** |
| `quality` | `high` (official, or two independent sources agree), `medium` (one credible source), `low` (vague or unverified) |
| `notes` | Anything a reviewer should know. No personal data |

## Rules

- No usernames, phone numbers, faces or home addresses in the sheet.
- One event reported by three outlets = three rows with **different** `source_group` values. A repost = same `source_group`.
- If the place can only be placed to a district, record it as `district`. It will not be assigned to a single cell.
- Don't decide the label yourself; the protocol does that (`docs/label_protocol.md`).
