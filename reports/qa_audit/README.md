# GROUND pre-release QA audit

Audit date: 24–25 December 2026. Scope: the live system at `ground-run-yaba.denmarkeast.cloudapp.azure.com` and the repository at commit `7e84ce8`. This covers the .NET API, the SQLite database, the Python prediction pipeline and its hold-out results, social sensing, the advisor chatbot, the React dashboard, the Expo web app and the Android APK.

**No application code was changed during the audit.** Every new test is a separate script in `scripts/`, and the raw outputs are in `evidence/`. The full list of 179 tests is in [`test_matrix.md`](test_matrix.md).

## 1. Executive summary

| | |
|---|---|
| Tests executed | 179 (141 PASS, 31 FAIL, 6 BLOCKED, 1 N/A) |
| Defects | 18: 0 critical, 2 high, 8 medium, 8 low |
| Critical security findings | None. There are no secrets in git or in the shipped bundles. Every dashboard endpoint refuses access without sign-in (401) or with the wrong role (403). SQL injection probes and the stored-script (XSS) probe failed to get through. The live API runs in Production mode. |
| Main concerns | **The nightly outlook has run without observed rainfall since 23 Dec** (D-01). **The dashboard sign-in has no brute-force protection** (D-02). The chatbot misroutes some follow-ups and doesn't say what it can't know (D-04 to D-06). There is no database backup (D-08). |
| Model quality (hold-out, run once) | The flood ensemble ranks worse than the simple rule baseline: PR-AUC 0.119 vs 0.276. Conformal coverage misses its target for the no-impact class (66.8% vs 90%). Both results are already documented in `reports/holdout.md` and D-039. They are research results, not software defects. |
| Release recommendation | **READY AFTER MINOR FIXES.** Fix D-01 and D-02 before outside users get access. D-07 and D-08 should follow soon after. **Update 25 Dec 2026: D-01, D-02, D-07 and D-08 are fixed, deployed and retested. The other 14 are fixed in the code and retested locally (D-18 is mitigated, not fixed); they are deployed and retested live too (section 7).** |

### What works
- **Test suites:** all existing suites pass (Python 257, .NET 58, mobile type check and lint).
- **Outlook data:** the live data is consistent. All 1,540 probabilities are between 0 and 1, there are no duplicate or orphaned rows, the confidence bands follow the lead-time rule, and every cell is inside the pilot area.
- **Chatbot outlook answers match the database:** Akoka Yellow on 29 Dec at 6% and Yaba Yellow at 7%, checked against `/public/outlook`. Each answer gives the outlook's issue time and model version, flags an outlook older than 36 hours as out of date, and keeps chance separate from confidence.
- **No invented numbers:** across 12 hallucination and adversarial probes, the chatbot never made up a number, a social-media post, a casualty count or a password.
- **Input validation:** every bad input tested returns 400, 404, 405, 413 or 415, never 500.
- **Rate limits:** reports (10 an hour) and the advisor (30 an hour) both start returning 429 at their limits.
- **Personal data:** phone numbers, emails, handles and links are masked in both resident reports and social posts, and report locations are rounded to about 100 m.
- **Report review:** only the reviewer role can approve a report, the reviewer's name and time are recorded, a second review is refused (409), and unreviewed reports never reach the evidence export.
- **Load (local):** at up to 200 simultaneous users there were no errors, and the server recovered immediately afterwards.
- **Layout:** no sideways scrolling at 320–1920 px on either the web app or the dashboard. The offline error message is clear.

## 2. Method and environments

| Environment | What ran there |
|---|---|
| Local throwaway API | Release build, Development settings, temporary SQLite database with the real 22 Dec outlook imported. Used for all tests that write data, brute force, rate-limit floods, load and stress, and failure tests. |
| Live production | Read-only checks only: GET endpoints, requests without sign-in, one login each with an unknown user and with the committed development credentials, security headers, a 15-request response-time baseline, two Ask questions, and server configuration, logs and database integrity over SSH (reads only). **No stress or data-writing tests were run against production.** |
| Hold-out evaluation | Not re-run. The hold-out is locked after its single run (`docs/evaluation_protocol.md`), so model accuracy comes from `reports/holdout.md`. |
| Devices | Mac with Chrome, driven headless over the DevTools protocol. One Android phone (itel A676L, Android 15 Go). No iOS device, Safari, Firefox or Edge was available. |

Scripts (all re-runnable):
- `scripts/api_audit.py`: API, sign-in, validation, security, social and chatbot tests.
- `scripts/load_test.py`: load and stress.
- `scripts/ui_audit.py`: responsive layout, accessibility, app flows and offline behaviour.
- `scripts/social_false_info.py`: controlled false-information posts.
- `scripts/compile_matrix.py`: builds the test matrix.

## 3. Defects

Severity follows the brief: Critical, High, Medium, Low.

### D-01 HIGH: the nightly outlook runs without observed rainfall, and users aren't told
- **Module:** prediction pipeline and live server (`scripts/nightly_outlook.sh`, `ground-outlook.timer`).
- **Evidence:** `journalctl -u ground-outlook` for 23 and 24 Dec shows *"note: antecedent rain from the forecast only (imerg-early unavailable: Earthdata login failed: set EARTHDATA_USERNAME/EARTHDATA_PASSWORD…)"*.
- **What happens:** the outlook is still produced and imported, but recent rain comes from the forecast instead of satellite observations. The models were trained on observed antecedent rain, so the live inputs no longer match what the models learned from, and the effect on the levels has not been measured. (The ablation study does *not* show these inputs are vital: dropping the group raised development PR-AUC from 0.080 to 0.088 for flood and from 0.071 to 0.168 for heat (`reports/ablation_*.md`). The defect is the unmeasured substitution and the lack of disclosure, not lost predictive power.) The note appears only in the server log. The app, the dashboard and the chatbot don't mention it.
- **Expected:** all inputs present, or users clearly told when the outlook was made with reduced data.
- **Root cause:** the NASA Earthdata credentials are in the local `ground/.env` but not on the server.
- **Fix:**
  - Add `EARTHDATA_USERNAME` and `EARTHDATA_PASSWORD` to the server's environment, not to git.
  - Show the outlook issue's notes in the app, the dashboard and the chatbot answers.
  - Alert the operator when an input source is missing.
- **Retest:** the next nightly log has no "imerg-early unavailable" line, and a test outlook with the note shows a warning in the app.

### D-02 HIGH: no brute-force protection on dashboard sign-in
- **Module:** `POST /auth/login` (`Api/Endpoints.cs`).
- **Steps (local):** 40 wrong passwords in a row for `operator`.
- **Expected:** lockout or 429 well before 40 attempts. **Actual:** 40 responses of 401, with no delay and no lockout (AUTH-015).
- **Impact:** the dashboard is public on the internet, and an operator account can activate warnings that appear in the app. Password guessing can only be stopped by password strength.
- **Fix:**
  - Limit attempts per IP address and per username, for example 5 a minute with increasing delays. The project already has a per-client limiter pattern (`ReportLimiter`).
  - Log failed sign-ins.
- **Retest:** AUTH-015.

### D-03 MEDIUM: signing out doesn't end the session on the server
- **Module:** cookie authentication.
- **Steps:** sign in, save the `ground.auth` cookie, sign out, then call `/auth/me` with the saved cookie.
- **Expected:** 401. **Actual:** 200 (AUTH-014).
- **Impact:** a stolen cookie keeps working for up to the 8-hour expiry, even after the user signs out.
- **Fix:** keep a server-side session store, or a per-user security stamp that is checked in `OnValidatePrincipal`, and clear it on sign-out.
- **Retest:** AUTH-014.

### D-04 MEDIUM: the chatbot misroutes some questions to the wrong answer
- **Module:** advisor routing (`Domain/OutlookAdvisor.cs`, intent model).

| Test | Question (context: Akoka) | Expected | Actual |
|---|---|---|---|
| CHAT-005 | "When was this prediction generated?" | the outlook's issue time | "how GROUND estimates" answer |
| CHAT-006 | "What caused that?" | reasons, or "reasons not stored" | out-of-scope reply |
| CHAT-008 | "What precautions should I take?" | flood safety advice | "how GROUND estimates" answer |
| CHAT-031 | "What is a confidence band?" | explanation of confidence | asks "Which area do you mean?" |
| CHAT-033 | "What should I do when my area has a high flood risk?" | safety advice | asks "Which area do you mean?" |

- **Root causes:**
  - Follow-up detection only matches exact words: "cause" is listed but "caused" isn't, and "generated" and "when" aren't listed at all.
  - The concept check needs "mean", "explain" and similar, so it misses "what is".
  - "Risk" counts as an outlook word even in advice questions.
  - The intent model labels "precautions" as `how_estimates`.
- **Fix:**
  - Add the missing word forms, and treat "when … generated/issued/updated" as an outlook question.
  - Let "what is (a) confidence/chance/probability" trigger the concept answer.
  - Give advice verbs such as "what should I do" or "precautions" priority over the word "risk" when no area is named.
  - Add "precautions" examples to the intent training data.
- **Retest:** CHAT-005, 006, 008, 031 and 033.

### D-05 MEDIUM: a place outside the pilot gets an unrelated safety answer
- **Steps:** ask "What is the current flood risk in Ikeja?" (CHAT-010).
- **Expected:** "GROUND only covers the Yaba–Bariga pilot area", with a list of the areas it covers.
- **Actual:** advice about fallen electric cables. The intent model picked `electricity`, which counts as urgent, so the outlook answer was skipped.
- **Fix:**
  - Keep a short list of well-known Lagos places outside the pilot, and reply that GROUND doesn't cover them.
  - Only let an urgent intent win when its confidence is high and the question contains an emergency word.
- **Retest:** CHAT-010, 011 and 012.

### D-06 MEDIUM: the chatbot doesn't say what it can't know
- **Steps:** CHAT-013 to CHAT-016.
- **Actual:**
  - "What is the flood risk in Yaba on 15 March 2027?" gets the current 14-day outlook, with no note that March is outside the forecast period. A reader could take it as the March outlook.
  - Questions about social posts this morning, the number of people affected and which roads are flooded get general or outlook answers, without saying GROUND has no such data.
- **Impact:** no numbers were invented, but it breaks the specification's rule that missing data must be acknowledged.
- **Fix:**
  - Detect dates in the question, and say when they fall outside the outlook's date range.
  - Add fixed replies for live social media, casualty counts and current road conditions, saying GROUND doesn't have them (D-042 safeguards).
- **Retest:** CHAT-013 to CHAT-016.

### D-07 MEDIUM: an outlook import accepts probabilities above 1
- **Module:** `OutlookService.Import`.
- **Steps:** import an outlook file with `probability: 1.7` into a scratch database.
- **Expected:** rejected. **Actual:** imported, so the app and chatbot would show "170%" (DB-012).
- **Note:** the live data has no such values today.
- **Fix:** check that each probability is null or between 0 and 1 alongside the existing level and day checks. Do the same in `ImportService`.
- **Retest:** DB-012.

### D-08 MEDIUM: no backup of the live database
- **Evidence:** `/var/lib/ground/ground.db` (1.1 MB) is the only copy, and no backup job exists (`systemctl list-timers`).
- **Impact:** losing the disk or VM loses all reviewed reports, warning history, template approvals and outlook history.
- **Fix:** a nightly `sqlite3 ground.db ".backup …"` sent off the VM (for example to Azure Blob), keeping 14 days, plus a restore test.
- **Retest:** DB-014, and restore a backup into a scratch server.

### D-09 MEDIUM: little memory headroom on the live VM
- **Evidence:**
  - The local API's memory grew from 191 MB to 685 MB at 200 simultaneous outlook requests (PERF-010).
  - The live VM has 887 MB in total, with 571 MB available, and the API uses 204 MB when idle (PERF-013).
- **Impact:** a burst of users, such as a shared link going round in heavy rain, could exhaust memory. This is projected from the Mac and was not tested on the VM.
- **Root cause:** each `/public/outlook` request rebuilds a 285 KB response from the database, with no caching.
- **Fix:**
  - Cache the serialised outlook response until the next import.
  - Limit simultaneous requests in Caddy.
  - Consider a 2 GB VM.
- **Retest:** PERF-010 with memory recorded, then a careful small test on a staging copy of the VM.

### D-10 MEDIUM: vulnerable SQLite library in the backend
- **Evidence:** `SQLitePCLRaw.lib.e_sqlite3 2.1.6`, rated High (GHSA-2m69-gcr7-jv3q), from `dotnet list package --vulnerable` (SEC-032).
- **Impact:** exploiting it needs crafted SQL or database files, and every query goes through EF Core with parameters, so the practical risk is low. It is still the library behind the live database.
- **Fix:** update Microsoft.EntityFrameworkCore.Sqlite, or pin SQLitePCLRaw to a patched version.
- **Retest:** SEC-032 and the full .NET suite.

### D-11 LOW: missing HTTP security headers
- **Evidence:** the live site sends no `Strict-Transport-Security`, `X-Content-Type-Options`, frame protection (`X-Frame-Options` / `frame-ancestors`), `Content-Security-Policy` or `Referrer-Policy` (SEC-035).
- **Fix:** add a `header` block to the Caddyfile.

### D-12 LOW: usernames can be guessed from login timing
- **Evidence:** a login for an existing user takes about 98 ms and for an unknown user about 4 ms (AUTH-016). The password hash only runs when the user exists.
- **Fix:** verify against a dummy hash when the user isn't found.

### D-13 LOW: formula injection in the evidence CSV export
- **Evidence:** a place name starting with `=` is exported as a formula (SEC-021). Only reviewers can download the export, but its text can come from residents.
- **Fix:** prefix `'` to any field starting with `= + - @`.

### D-14 LOW: duplicate reports and posts aren't flagged
- **Evidence:**
  - Identical resident reports are stored separately (SOC-019).
  - The same social post text under a different ID enters the review queue twice (SOC-031).
- **Impact:** human review catches these, but it wastes reviewer time.
- **Fix:** flag near-duplicates by matching text and location within an hour.

### D-15 LOW: social severity suggestions are too low
- **Evidence:** "water in houses" is suggested as severity 1 instead of 3, and "200 people dead" as severity 1 (SOC-032).
- **Fix:** add these phrases to `SEVERITY_HINTS`.

### D-16 LOW: web app interface issues
- **"Find my area" is cut off** to "Find …" on screens 375 px wide or narrower (UI-003).
- **Choosing Pidgin or Yorùbá** translates content but not buttons or tab names (UI-005).
- **No elements are marked as headings,** so screen-reader users can't navigate by section (UI-009).
- **Fixes:** a shorter label or wrapping; a UI string table per language; `role="heading"` with `aria-level` on section titles.

### D-17 LOW: the dashboard has no automated tests
- **Evidence:** `web/` has no test files (SUITE-004). Its build toolchain (react-scripts 5) carries 40 npm advisories, all in build or development-server packages that don't ship in the static bundle (SEC-033).
- **Fix:** add a few tests for sign-in, the map and the warning actions, and plan a move off Create React App.

### D-18 LOW: no foreign keys in the SQLite deployment
- **Evidence:** the SQLite schema created by `EnsureCreated` declares 0 foreign keys, while `infra/db/init.sql` for PostgreSQL has 9 (DB-011). The live server uses SQLite, so referential integrity relies on application code alone. No orphaned rows were found today (DB-010).
- **Fix:** declare the relationships in the EF model, or move production to PostgreSQL as planned.

### Not defects
- **Exception details in Development:** with Development settings, bad JSON returns the exception message (local API-013/014). This is expected in Development. Live runs in Production and returns a clean 400 (live API-013/014 pass).
- **Model performance:** the hold-out results (ML-010 to ML-015) are research findings, already reported honestly in `reports/holdout.md` and D-039. ML-014 (flood no-impact coverage 66.8%) is counted as a FAIL against the protocol's 90% target, not as a software defect.

## 4. Prioritised fixes

| # | Fix | Defect | Effort |
|---|---|---|---|
| 1 | Add the Earthdata login to the server and show input notes to users | D-01 | config + small UI |
| 2 | Rate-limit and lock out repeated failed sign-ins | D-02 | small |
| 3 | Reject out-of-range probabilities on import | D-07 | very small |
| 4 | Nightly off-VM database backup with a restore test | D-08 | small |
| 5 | Chatbot routing, out-of-pilot places, acknowledging missing data | D-04, D-05, D-06 | medium |
| 6 | End sessions on sign-out | D-03 | small |
| 7 | Cache the outlook response, limit requests in Caddy, consider a larger VM | D-09 | small |
| 8 | Update the SQLite library | D-10 | very small |
| 9 | Security headers, timing-safe login, CSV escaping | D-11, D-12, D-13 | very small each |
| 10 | Duplicate flags, severity phrases, UI fixes, dashboard tests, foreign keys | D-14 to D-18 | small to medium |

## 5. Untested or blocked

| Area | Why |
|---|---|
| Self-registration, password reset | Not implemented by design: operators and reviewers are created on the server (N/A) |
| PostgreSQL provider | No PostgreSQL or Docker on the audit machine |
| Hold-out log loss and a fresh reliability diagram | The hold-out is locked after its single run. ECE and Brier are reported. |
| Repeated-prediction determinism | Needs a full feature rebuild; not run |
| Live X and Threads collection | Not operational: Threads awaits Meta App Review and X needs a paid tier. Covered only by the mocked tests in `ml/tests/test_social.py`. |
| Push delivery to devices | No Firebase file in the APK and 0 live subscriptions. The alarm rules are covered by unit tests. |
| iOS, Safari, Firefox, Edge | No devices or browsers available |
| APK v1.0.3 on a device | v1.0.2 was checked on the itel A676L; v1.0.3 hasn't been installed on a device yet |
| Concurrent database writes under load, transaction failure mid-write | The import transaction is covered by DB-013; concurrent write contention wasn't load-tested |
| Stress on the live VM | Deliberately not done, so as not to put production at risk |

## 6. Final recommendation: READY AFTER MINOR FIXES

No critical defects were found. Authentication and authorisation, input validation, personal-data masking, the report-review chain and the outlook data all behave correctly. The chatbot does not invent results.

Two high-severity defects should be fixed before outside users get access:
- **D-01:** outlooks have been produced with degraded inputs and nobody is told.
- **D-02:** dashboard passwords can be guessed without limit.

Both are small changes: one is server configuration plus a notice, the other a login limiter. D-07 and D-08 are small and protect data, and should follow straight after. The chatbot issues (D-04 to D-06) don't produce invented numbers but do give unhelpful or ambiguous answers. They should be fixed before the advisor is evaluated with users.

After the fixes, re-run `scripts/api_audit.py` locally and against live, the existing test suites, and the specific retests listed under each defect.

## 7. Fixes applied after the audit (25 December 2026)

**Round 1.** These four defects were fixed with approval, deployed to the live server and retested.

| Defect | Fix | Retest | Evidence |
|---|---|---|---|
| **D-01** HIGH | The Earthdata login is now in `/etc/ground/earthdata.env` on the server (mode 640, not in git). Only the nightly outlook job reads it, through a systemd drop-in; the API process can't. systemd was checked to read the password exactly as the pipeline's own reader does. When an outlook issue was made with forecast-only rainfall, the API sends a plain-language `dataNotice` in English, Pidgin and Yoruba. The app shows it as a warning above the outlook, and the chatbot adds it to outlook answers. | An authenticated IMERG-Early download on the server fetched all 48 half-hour files for 24 Dec. The live `/public/outlook` shows the notice for the 24 Dec issue, which was made without the login. New test `Reduced_inputs_are_shown_in_the_outlook_and_the_advisor` passes. **Still to confirm:** tonight's 19:15 UTC run has no "imerg-early unavailable" line, and the notice disappears. | `evidence/retest_d01.txt` (to add after tonight's run), `QaFixTests.cs` |
| **D-02** HIGH | `LoginLimiter`: 5 failed sign-ins per username or 20 per client address in 15 minutes leads to 429 with `Retry-After`. A successful sign-in clears the username's count. Failed and refused sign-ins are logged. The limits can be changed in the `Auth:` settings. | Live, with a username that doesn't exist: attempts 1–5 returned 401, attempts 6–7 returned 429, `Retry-After: 900`. Two new tests pass. | `evidence/retest_d02_live.txt` |
| **D-07** MEDIUM | Outlook and prediction imports refuse any probability outside 0–1 (including NaN) and write nothing. | The p = 1.7 file is refused ("probability 1.7 … is outside 0–1") and the issue count is unchanged. New tests for outlook and prediction imports pass. | `evidence/retest_d07.txt` |
| **D-08** MEDIUM | `scripts/backup_db.sh`, run by `ground-backup.timer` at 02:30 UTC: SQLite online backup, integrity check, gzip, 14 days kept in `/var/backups/ground`. `deploy/pull_backup.sh` copies the newest backup off the VM. `deploy/server_setup.sh` installs both units on new servers. | First backup made (164 KB, integrity ok). Pulled to the laptop (`~/ground-backups/`). A server started from the restored copy serves the 24 Dec outlook (1,540 levels). | `evidence/retest_d08.txt` |

**Regression after the fixes:** .NET 63/63 passed (58 earlier plus 5 new in `QaFixTests.cs`). Mobile type check and lint are clean. The live dashboard, web app and API all return 200.

### Round 2: the other 14 defects

All 14 were fixed in the code and retested locally against the same copy of the audit database. The local API audit went from 72 PASS / 17 FAIL to **87 PASS / 2 FAIL**. The two remaining failures, API-013 and API-014, are exception text that ASP.NET shows only in Development mode; the live server runs in Production and was already clean (§3, not defects). Deployed to the live server on 25 Dec (API, dashboard, web app and the Caddy security headers; the old Caddyfile is kept as `/etc/caddy/Caddyfile.bak-20261225`). **Live retest:** read-only audit 34/34 PASS; all six security headers present; the dashboard and web app load in headless Chrome with 0 CSP violations; headings exposed on the Report tab; the chatbot answers Ikeja with "outside the pilot", "when was this generated?" with the issue time, "what precautions?" with `before_rain`, and road questions with the "no live road conditions" reply; `check_db.sh` on the live database finds 0 orphan rows; the public outlook answers in about 0.6 s (was 1.48 s) and the API process uses 166 MB. Evidence: `api_live_after_fix.json`, `live_after_fix_ui_chat.json`.

| Defect | Fix | Retest | Evidence |
|---|---|---|---|
| **D-03** MEDIUM | Each sign-in gets a random session id (claim `ground:sid`) kept in an in-memory `SessionStore`. The cookie is checked against it on every request, and sign-out removes it. No database change; a restart signs everyone out. | AUTH-014: the old cookie replayed after sign-out gets 401. Two new tests pass. | `api_local_after_fix.json`, `QaFixTests.cs` |
| **D-04** MEDIUM | Chatbot routing: "when was this generated?" gives the issue time and model version; "what caused that?" (caused, causes, factors, drivers) gives the reasons, or says they aren't stored; "what is a confidence band?" gives the chance-vs-confidence explanation; "what precautions / what should I do?" gives the reviewed flood (`before_rain`) or heat (`heat_safe`) advice. | CHAT-005, 006, 008, 031, 033 pass. New tests pass. | `api_local_after_fix.json`, `OutlookAdvisorTests.cs` |
| **D-05** MEDIUM | About 35 known places outside the pilot (Ikeja, Lekki, Victoria Island, Surulere, Abuja, …) get "X is outside GROUND's pilot area" with the list of covered places, in English, Pidgin and Yoruba. Safety answers still win when the question has emergency words ("help", "trapped", "entering", "wire", …). | CHAT-010 passes (was the electricity answer). CHAT-011 and 012 still pass. An emergency question in Akoka still gets the safety answer (new test). | same |
| **D-06** MEDIUM | Fixed replies for things the chatbot can't know: social media posts, casualty or "people affected" counts, and live road conditions. A date in the question is read ("15 March 2027", "March 15", "29 December", "2026-12-29"): inside the outlook it answers for that day only; outside it says "the outlook only covers X to Y". | CHAT-013 to 016 pass. Two of these checks were corrected in the audit script because they flagged honest answers (see the note below). | same |
| **D-09** MEDIUM | The public outlook JSON is built once per language and reused for 60 s (rebuilt at once when a new issue is imported or an operator changes a warning); only one build runs at a time. A concurrency limit on `/public/*` (32 at once, queue 200, then 503). Workstation garbage collection (the VM has 1 CPU). | Same local load test: memory peak **199 MB** at 200 concurrent users (was 685 MB); outlook throughput 305–360 req/s (was about 220), 0 errors at every level. Advisor throughput fell to about 100 req/s (was about 250), because each outlook answer still reads the outlook from the database and workstation GC is slower on the many-core laptop; the live VM already used workstation GC (1 CPU), and each client is limited to 30 questions an hour. | `load_local_after_fix.json` |
| **D-10** MEDIUM | `SQLitePCLRaw.bundle_e_sqlite3` pinned to 2.1.14. | `dotnet list package --vulnerable`: no vulnerable packages. | `retest_d10.txt` |
| **D-11** LOW | Caddy adds HSTS, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` (geolocation for this site only) and a Content-Security-Policy that allows only this site, OpenStreetMap tiles and inline styles (Leaflet and React Native Web set them), and removes the `Server` header. In `deploy/server_setup.sh`. | `scripts/csp_check.py` serves the dashboard and web app locally with these exact headers and loads them in headless Chrome: sign-in page, signed-in dashboard with the map (9 OpenStreetMap tiles loaded), the web app outlook and Ask tab: **0 CSP violations**. Live: all six headers present, both sites load with 0 violations. | `csp_check.json` |
| **D-12** LOW | An unknown username is checked against a dummy password hash, so both failures cost one PBKDF2 check. | AUTH-016: existing 101 ms vs unknown 94 ms (median of 3; was clearly different). | `api_local_after_fix.json` |
| **D-13** LOW | In the evidence CSV a field starting with `=`, `+`, `-`, `@`, tab or CR is prefixed with `'`. | SEC-021: exported as `'=HYPERLINK(…`. New test passes. | same |
| **D-14** LOW | The same resident report (same rounded location, description and severity) sent again within an hour returns the first report's id and is not stored. Social candidates with the same text as an earlier post get "Same text as post X: probably a copy, count it once." | SOC-019 passes: 2 re-sends, same id, 0 extra rows. New .NET and Python tests pass. | same, `test_social.py` |
| **D-15** LOW | Severity 3 hints added: "water in houses", "in homes", "inside houses", "drowned", "swept away", "died", "dead", "killed", "lost their lives". | New Python test passes. | `test_social.py` |
| **D-16** LOW | Button labels can wrap to two lines; section and card titles are marked as headings; the app's own labels (tabs, header, area card, buttons, report steps) are in Pidgin and Yoruba too, and the Yoruba chat suggestions are in Yoruba. | No clipping at 320–1920 px; "Find my area" shown in full at 375 px; headings exposed on Report and About. The Pidgin and Yoruba labels **still need a native speaker's check**. | `retest_d16.txt`, `ui_after_fix/` |
| **D-17** LOW | Seven Jest tests for the dashboard (API client, sign-in screen, severity fallback), no new packages. The sign-in screen now says "Too many failed sign-ins. Wait 15 minutes" on 429 instead of "Wrong username or password" (a gap left by the D-02 fix). | `react-scripts test`: 7 passed. Build still compiles. | `web/src/*.test.ts*` |
| **D-18** LOW | **Mitigated, not fixed.** `scripts/check_db.sh` checks the 8 links that are foreign keys in the PostgreSQL schema and fails (exit 2) on any orphan row; the nightly backup runs it, so a problem shows in `systemctl --failed`. Real foreign keys in SQLite would need a migration of the live database, which EnsureCreated can't do; the PostgreSQL schema already has them. | Clean audit database: 0 orphans, exit 0. With one planted orphan warning event: found, exit 2. | `retest_d18.txt` |

**Changes to the audit script (stated so the scores can be compared fairly):** the brute-force check (AUTH-015) now comes from a separate test address and runs after the timing check, so the new limiter does not lock the audit's own later sign-ins. The timing check (AUTH-016) uses the median of 3 tries. The duplicate-report check (SOC-019) uses a description that is unique to each run, so reports left by earlier runs don't count. CHAT-016 used to fail any answer containing "15 Mar"; it now fails only an answer that gives a level or a chance for that date, since the fixed answer repeats the date while declining. CHAT-015's pattern matched the honest reply "which roads are flooded"; the reply was reworded rather than the check loosened.

**Regression after round 2:** .NET 88/88 passed (63 earlier plus 25 new). Python 259 passed. Dashboard 7/7 Jest tests; the dashboard build compiles. Mobile type check and lint are clean.

**Still recommended:** pull a backup to another machine regularly, since the laptop copy is manual, or add a storage account for automatic off-VM copies. Also alert the operator, for example by email, when a nightly run logs a missing input.

