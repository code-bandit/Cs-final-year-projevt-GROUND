# Screencast script for App Review (about 2 minutes)

Meta wants to see the permission being used end to end: a user signing in and granting it, then the
feature that uses it. Record the screen with QuickTime (File > New Screen Recording) at a readable zoom.
Speak or add captions in English. Don't show the app secret, the token or the `.env` file.

## Before recording

```bash
cd "ground/ml"
source .venv/bin/activate
```

Make sure the terminal font is large (Cmd + a few times).

## Scene 1: signing in and granting access (30 s)

1. Run `python -m ground.pipeline threads-token login-url` and open the printed link in the browser.
2. Show the Threads consent screen listing **threads_basic** and **threads_keyword_search**.
   Caption: "A research team member signs in and grants the app permission to search public posts."
3. Press **Allow**. Show the browser landing on the redirect page (the code in the address bar).
   Scroll or crop so the full code is not readable.
4. Back in the terminal, run `python -m ground.pipeline threads-token check`.
   Caption: "The tool stores the token privately and confirms keyword search works."

## Scene 2: the keyword search (45 s)

1. Run:
   ```bash
   python -m ground.pipeline social-search --platform threads --start 2024-07-01 --end 2024-07-05
   ```
   Caption: "The tool searches public Threads posts that mention flooding and a Yaba or Bariga place
   name, only on days with heavy measured rainfall."
2. Show the printed summary (queries run, posts found).

## Scene 3: what happens to the results (45 s)

1. Run `python -m ground.pipeline social-candidates` and open `ml/data/review/social_candidates.csv`
   in a spreadsheet.
2. Point at the columns: masked text (handles, phones and links replaced), post time, suggested place
   and severity, and the empty `accept` column.
   Caption: "A researcher reads each post and accepts it only if it reports a real flood. Nothing is
   published or posted."
3. Mark one row `yes` and one `no`, save, and run `python -m ground.pipeline social-accept`.
   Caption: "Only the date, place and severity of accepted posts enter the research data. No account
   names or post text."

## Note on results

Until the permission is approved, search only returns the tester's own posts, so the search may return
nothing. That is fine for the screencast: say so in a caption ("results are empty until access is
approved"). Optionally, post a test message from the tester account first, such as
"Test: flood at Yaba bus stop", so the search has something to show.
