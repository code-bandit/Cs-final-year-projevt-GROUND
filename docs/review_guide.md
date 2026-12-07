# Reviewing labels (Milestone 2)

**Who:** two reviewers work on the same batch independently; a third settles disagreements. Don't discuss items before both sheets are returned.
**Why:** the reviewed set measures how good the labels and models are (§6.5). It is never used to train anything.

## 1. Get your sheet

The data lead runs (from `ml/`):

```bash
python -m ground.pipeline labels        --start 2024-01-01 --end 2025-12-31
python -m ground.pipeline review-sample --start 2024-01-01 --end 2025-12-31 --n 300 --reviewers OC AD
```

Each reviewer gets `ml/data/review/<batch>/<your code>.csv`. The two sheets hold the same items in a different order. The protocol's own label is not shown, so you judge each item yourself.

## 2. For each row

The question is: **did flooding with real impact happen in this cell during this 24-hour window?**
"Real impact" means at least severity 2: a road impassable, or water entering buildings.

| Column | What to do |
|---|---|
| `map_link` | Opens the cell centre on OpenStreetMap. The cell is about 0.8 km across. |
| `window_start_lagos`, `window_end_lagos` | The window, in Lagos time (13:00 to 13:00 next day). |
| `observed_rain_mm` | Satellite rain in the window (IMERG Final). Empty means not observed, not dry. |
| `evidence` | The reports linked to this cell and window. Open the links. You may also search for others. |
| `label` | `1` (impact happened), `0` (it didn't, and you have a basis), or `unknown`. |
| `negative_basis` | Only for a `0`: `dry_window` (under 5 mm observed), `reviewer_confirmed` (a source says no flooding here that day) or `sar_no_new_water`. |
| `rationale` | One line: why. Name the source you relied on. |
| `reviewer` | Your code (initials). |

## 3. Rules

- **No report is not a 0.** If you can't tell, write `unknown`. Unknown is a valid, useful answer.
- A `0` always needs a basis.
- Reposts of one story count as one source.
- Don't copy usernames, phone numbers or faces into the sheet.
- Hold-out items (April–October 2026) are never in a batch until the protocol is frozen.

## 4. Return and check

Save your CSV in the same folder and tell the data lead, who runs:

```bash
python -m ground.pipeline review-check --batch <batch>
```

It lists anything to fix, reports agreement (Cohen's κ), and writes `adjudication.csv` with only the disagreements. The third reviewer fills that in the same way; running `review-check` again merges it into the reviewed set.

# Reviewing message templates (fluent speakers)

**Who:** two fluent speakers per language (English, Nigerian Pidgin, Yoruba), signed in with the reviewer role.
**Where:** the dashboard's **Messages** tab. The texts themselves are in `configs/message_templates.csv`.

For each text in your language:

1. Read it as a resident would. Is it clear, correct and natural? Are the tone marks right (Yoruba)?
2. **Approve** if it is ready, or **Request changes** and say exactly what to change. A text is usable only after two different reviewers approve it.
3. Changes are made in the CSV (one pull request per batch). Any edit voids the approvals on that text, so it is reviewed again.
4. Watch texts are for uncertain forecasts: they must never sound like a firm prediction.

**Comprehension tests (RQ5):** show the approved text to at least five residents who speak that language, ask what they would do, and record how many understood it correctly with **Record test**. Note anything that was misunderstood.

