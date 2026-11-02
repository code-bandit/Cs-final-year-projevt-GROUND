# Label protocol

**Version:** v1-draft (not frozen). Code: `ml/src/ground/labels/protocol.py`.
Freeze it at Milestone 2 using training-period examples only. Changes after freezing get a new version and a change-log entry.

## Unit

One cell, one window [T, T + 24 h), hazard = flood.

## States

| State | Rule |
|---|---|
| **Positive (1)** | A qualifying impact (severity ≥ 2: road impassable, or water in buildings) in the cell during the window, from **one high-quality** item or **medium-quality items from two or more independent sources** |
| **Negative (0)** | An observation basis (below) and no positive evidence |
| **Unknown (NULL)** | Everything else. No report means unknown, never negative |

Low-quality items never make a positive on their own.

## Negative bases (record which one)

1. `reviewer_confirmed`: a reviewer-confirmed source explicitly reports no flooding for the area and date.
2. `sar_no_new_water`: a Sentinel-1 pass in the window or up to 24 h after shows no new water, and observed window rain was at least `sar_could_flood_mm`. Disabled until that threshold is set on training data.
3. `dry_window`: observed window rain (IMERG Final) below 5 mm. The window must be fully observed; partial data is unknown.

## Conflicts and review

- Positive evidence plus a negative basis → **unknown**, sent to review (D-012).
- Negative basis plus weaker reports → negative, flagged for review.
- One medium-quality source alone → unknown, flagged for review.

## Evidence quality rubric (starting point)

- **High:** an official report, or two or more independent sources agreeing on place and time.
- **Medium:** one credible source with some uncertainty in place or time.
- **Low:** vague place, unclear date, unverified, or a likely duplicate.

Items from the same outlet, and reposts of the same item, share a `source_group` and count as one source.

## Change log

| Version | Date | Change |
|---|---|---|
| v1-draft | 2026-10-29 | First draft from handbook §6 |
