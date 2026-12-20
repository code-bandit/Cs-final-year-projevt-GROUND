# Collecting flood evidence (Yaba–Bariga)

**Who:** R1 leads; everyone helps. **Template:** `ml/data_templates/evidence_template.csv`.
Save filled sheets as `ml/data/raw/evidence/<your-initials>_<batch>.csv` (gitignored) and run:

```bash
python -m ground.ingest.evidence ml/data/raw/evidence/*.csv
```

The loader checks every row and tells you what to fix.

## Period

Collect for **2024-01-19 to 2025-07-31** (training period) first. Do **not** look for hold-out evidence (April–October 2026) until the label protocol is frozen (§6, D-005).

## Where to start: the wettest days

Floods are reported on the days it rained hard, so search those days first. From `ml/`:

```bash
python -m ground.pipeline evidence-leads --start 2024-01-01 --end 2025-12-31
```

This writes `ml/data/review/evidence_leads.csv`: the rainiest 24-hour windows of the training period
(IMERG Final, averaged over the pilot), wettest first, each with a dated Google News search link.
Split the list between collectors and fill `checked_by` and `reports_found` (write `0` when you searched
and found nothing; that is useful too). Rain only says where to look: it is never evidence of flooding.

Known events to start with (found by search, **not yet read or verified**; the news sites block
automated reading, so a person must open each link):

| Event | Leads | What to check |
|---|---|---|
| Wed 3 Jul 2024, about 9 h of rain from early morning (window 2 Jul 13:00, 68 mm pilot mean) | [allAfrica / Vanguard](https://allafrica.com/stories/202407040080.html), [Vanguard aftermath](https://www.vanguardngr.com/2024/07/aftermath-of-heavy-rain-chaos-lamentations-as-flood-grounds-lagos/), [Vanguard video](https://www.vanguardngr.com/2024/07/videos-lagos-roads-homes-flooded-after-downpour/), [TheCable](https://www.thecable.ng/lagos-heavy-flooding-caused-by-rising-lagoon-level/), [SaharaReporters](https://saharareporters.com/2024/07/04/lagos-govt-apologises-residents-severe-flooding-blames-it-nature-rather-poor-planning) | The Commissioner for the Environment named Iyana-Oworo, which is just outside the pilot grid; a party statement named Yaba and Ikorodu Road (a political claim: `low` unless an independent source agrees). Look for street-level detail inside the pilot. |
| Fri 25 to Sat 26 Oct 2024 (70 mm, the wettest window) | none found yet | Search the leads link. |
| Sat 22 to Sun 23 Feb 2025 (63 mm) | none found yet | Unusual for February; search the leads link. |

Don't record 2026 events (hold-out) even if a search shows them.

## Finding coordinates

Look places up in the pilot's OpenStreetMap data instead of a web map:

```bash
python -m ground.pipeline place "Herbert Macaulay Way" --near "Yaba bus stop"
python -m ground.pipeline place "Ilaje Bariga"
```

It prints matching streets, bus stops, landmarks and neighbourhoods with `lat`, `lon`, the cell and a
suggested `location_precision`. A street crosses several cells: use `--near` with a second place from
the report to pick the stretch. If the report gives only a large area ("parts of Yaba"), use `district`.

## Check and load

```bash
python -m ground.pipeline evidence      # checks every sheet in ml/data/raw/evidence/
python -m ground.pipeline labels --start 2024-01-01 --end 2025-12-31
```

## X and Threads posts

Posts are leads, not evidence, until a person accepts them (D-022). From `ml/`:

1. **Find posts.** With API access, put `X_BEARER_TOKEN` or `THREADS_ACCESS_TOKEN` in `ground/.env` and run
   `python -m ground.pipeline social-search --platform x --start 2024-01-01 --end 2025-12-31`.
   Without it, open the `x_search` links in `evidence_leads.csv` (signed in to X; they are already limited
   to the dates and the pilot's place names) and copy each relevant post into a CSV with three columns:
   `url`, `created_at` (as shown, with `+01:00`), `text`. Then run
   `python -m ground.pipeline social-import --file <your csv>`.
   (December 2026: the team has no time for copying X posts by hand. X is used only if a paid
   `X_BEARER_TOKEN` with full-archive search is obtained; otherwise posts come from Threads once App Review
   approves keyword search.)
2. **Make candidates.** `python -m ground.pipeline social-candidates` writes `ml/data/review/social_candidates.csv`:
   one row per post that mentions flooding and a pilot place, with the place, time and severity filled in as
   suggestions, `quality` = `low`.
3. **Check each one.** Open the link. Is it about flooding in this place at this time (not a repost of an old
   photo)? Fix the place, coordinates, precision and severity if needed, then write `yes` or `no` in `accept`.
   Raise `quality` only if the post itself shows clear proof (for example a photo of a street you can identify).
4. **Load.** `python -m ground.pipeline social-accept` copies the `yes` rows (without the post text) into
   `ml/data/raw/evidence/social_accepted.csv` and runs the checker. Re-running `social-candidates` keeps your marks.

### Setting up the Threads API (once)

1. In the Meta developer dashboard, create an app with the **Access the Threads API** use case and add the
   `threads_basic` and `threads_keyword_search` permissions.
2. Add your Threads account as a tester: **Use cases > Access the Threads API > Customize > Settings > Add or
   Remove Threads Test Users**, which opens **App roles > Roles**. Click **Add People** and choose **Threads Tester**
   (not "Tester", which needs a Facebook developer account), then enter the Threads username. Accept the invite on
   threads.com under **Settings > Account > Website permissions > Invites**.
3. Under the same Threads settings, add a **Redirect Callback URL** (any https address you control; we use the repo's
   GitHub address). Put `THREADS_APP_ID`, `THREADS_APP_SECRET` (**App settings > Basic**) and the same
   `THREADS_REDIRECT_URI` in `ground/.env`. Run `python -m ground.pipeline threads-token login-url`, open the link,
   press **Allow**, and put the address the browser lands on into `ground/.env` as `THREADS_AUTH_CODE=...` (it
   works for about an hour, once). Then run `threads-token code`: it saves a 60-day token as
   `THREADS_ACCESS_TOKEN` and clears the code. Run `threads-token refresh` before the 60 days are up.
   (A 1-hour token from Meta's token generator also works: put it in `THREADS_SHORT_TOKEN` and run
   `threads-token exchange`.)
4. Run `python -m ground.pipeline threads-token check`. It says whether search reaches public posts.
   **Until Meta's App Review approves `threads_keyword_search`, search covers only your own posts.** App Review
   needs a privacy policy URL, a data deletion URL, an app icon, a screencast of a keyword search, a description
   of the use, and Business Verification. Drafts of all of these are in `docs/meta-app-review/`.

Never copy usernames, profile names, faces or phone numbers; the tools mask handles and phone numbers in the
text, but check anything you type yourself.

## News, agency bulletins and Nairaland

Article links, NEMA bulletins and Nairaland posts are leads too, not evidence, until a person accepts them
(D-023). From `ml/` (the grid and gazetteer must exist):

1. **Find leads.** `python -m ground.pipeline web-search --start 2024-01-01 --end 2025-07-31`. The dates are
   clipped to the training period; the hold-out waits for the frozen protocol. This writes
   `ml/data/review/web_leads.csv` (one row per link, with a suggested place and severity, `quality` = `low`)
   and caches each response under `ml/data/raw/web/`. A run takes a while: GDELT allows one request every 5 s.
2. **Check each one.** Open the link. Is it about flooding at this place, and did it happen at this time?
   A bulletin may cover the whole state; a headline may point at a different year. Fix the place, coordinates,
   precision and severity, then write `yes` or `no` in `accept`. Raise `quality` only with clear proof in the
   report itself. Never paste the article or post text into the sheet: the `snippet` column is for reading only.
3. **Load.** `python -m ground.pipeline web-accept` copies the `yes` rows (without `title`, `snippet` or the
   other review aids) into `ml/data/raw/evidence/web_accepted.csv` and runs the checker. Re-running
   `web-search` keeps your marks; it needs the same links to match, so do not edit the `url` or `lead_id`.

Some outlets refuse automated reading (Punch, Vanguard, Guardian Nigeria, TheCable). That is why the search
goes through GDELT: it returns the article's own link, which you open by hand in a browser. Do not script
around a block.

## Where to look

- Lagos State Emergency Management Agency (LASEMA) and NEMA public situation reports and press releases.
  They keep no incident logs at street or ward level that they can share (checked December 2026), so do not
  wait on a log request; use only what they publish.
- Lagos State Ministry of the Environment / Drainage Services announcements.
- News: Punch, Vanguard, Guardian Nigeria, Premium Times, Channels TV, TVC; search "flood" with Yaba, Akoka, Bariga, Ebute Metta, Makoko, Iwaya, Onike, Sabo, Abule-Ijesha, Igbobi, Shomolu, Pedro, Gbagada border, Herbert Macaulay Way, Murtala Muhammed Way, Ikorodu Road.
- Public posts **only where the platform's terms allow**. Record the link, never usernames. X and Threads use the steps above; Nairaland links come from `web-search`. Facebook has no usable public search, so it is left out (D-023).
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

## Hold-out reports found by accident

Searches for training-period floods also turn up reports from the hold-out season (April–October 2026).
Don't review them or put them in an evidence sheet. Record the link only, in `ml/data/holdout_locked/`
(gitignored, read-only, never read by the `evidence` step), and leave it until the protocol and the
evaluation protocol are frozen. The folder's README says when it may be opened.
