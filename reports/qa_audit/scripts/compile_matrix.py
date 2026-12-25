"""Build reports/qa_audit/test_matrix.md from the evidence files and the manually executed tests below.

  python compile_matrix.py     (run from reports/qa_audit/)
"""
import json

E = "evidence"
MANUAL = [
    # id, name, expected, actual, status, evidence
    ("SUITE-001", "Existing Python test suite (ml/tests)", "all pass", "257 passed, 0 failed (48.9 s)", "PASS", "evidence/pytest.txt"),
    ("SUITE-002", "Existing .NET test suite (backend)", "all pass", "58 passed, 0 failed", "PASS", "evidence/dotnet_test.txt"),
    ("SUITE-003", "Mobile app type check and lint", "clean", "tsc OK, expo lint exit 0", "PASS", "evidence/mobile_static.txt"),
    ("SUITE-004", "Dashboard automated tests", "a test suite exists", "web/ has no test files (react-scripts test finds nothing)", "FAIL", "web/src"),
    ("AUTH-020", "User self-registration, password reset", "—", "Not implemented by design: accounts are created on the server (add-user)", "N/A", "Program.cs add-user"),
    ("ML-010", "Hold-out flood ranking (PR-AUC), Apr–Oct 2026, 11,558 known windows, 599 proxy positives",
     "documented, with CI", "rule baseline 0.276 (0.214–0.341) > lgbm_all 0.161 > stack 0.119 (0.089–0.158); prevalence 0.052", "PASS", "reports/holdout.md"),
    ("ML-011", "Hold-out flood calibration (Brier / ECE, calibrated stack)", "reported", "Brier 0.048, ECE 0.005", "PASS", "reports/holdout.md"),
    ("ML-012", "Hold-out flood confusion matrix, Warning level (all windows)", "reported", "TP 394, FP 3,635, FN 205, TN 7,324; precision 0.098, recall 0.658, F1 0.170", "PASS", "reports/holdout.md"),
    ("ML-013", "Flood false negatives, Watch-or-Warning (all windows)", "few missed impacts", "FN 34 of 599 (POD 0.943), at FAR 0.942", "PASS", "reports/holdout.md"),
    ("ML-014", "Flood conformal coverage, no-impact class", "≥ 90% target", "66.8% (65.9–67.7) — fails the documented target", "FAIL", "reports/holdout.md"),
    ("ML-015", "Hold-out heat ranking and calibration (9 positives, one block)", "reported", "stack PR-AUC 0.007 (prevalence 0.0008), calibrated Brier 0.011, ECE 0.041; impact coverage 9/9, no-impact 88.7%", "PASS", "reports/holdout.md"),
    ("ML-016", "Log loss on hold-out", "reported", "Not in the frozen protocol; hold-out is locked (run once) so not recomputed", "BLOCKED", "docs/evaluation_protocol.md"),
    ("ML-017", "Leakage checks: timing, splits, label evidence vs features, provenance", "automated checks pass", "ml/tests/test_no_leakage.py, test_splits.py pass (in SUITE-001); spatial block CV + 3-day buffers in protocol", "PASS", "ml/src/ground/evaluation/checks.py"),
    ("ML-018", "Missing or stale inputs give insufficient_data, never high", "documented behaviour tested", "ml/tests/test_predict.py passes (in SUITE-001)", "PASS", "ml/tests/test_predict.py"),
    ("ML-019", "Live outlook inputs complete (nightly job)", "all sources available", "since 23 Dec: 'antecedent rain from the forecast only (imerg-early unavailable: Earthdata login failed)'", "FAIL", "journalctl ground-outlook"),
    ("ML-020", "Repeated prediction determinism", "identical outputs", "Not executed (needs the full feature rebuild)", "BLOCKED", "—"),
    ("DB-010", "SQLite integrity (test DB and live DB)", "ok", "PRAGMA integrity_check ok on both; 0 orphans; 0 probabilities out of range on live", "PASS", "evidence/db_integrity.txt"),
    ("DB-011", "Foreign keys enforced on the SQLite deployment", "FKs declared", "0 FKs in the EnsureCreated SQLite schema (init.sql for Postgres has 9)", "FAIL", "evidence/db_integrity.txt"),
    ("DB-012", "Outlook import rejects out-of-range probability", "reject p=1.7", "accepted and stored (would show as 170%)", "FAIL", "evidence/failure_import.txt"),
    ("DB-013", "Outlook import rejects malformed JSON / unknown level / undefined day, writes nothing", "rejected, rolled back", "all three rejected; issue count unchanged", "PASS", "evidence/failure_import.txt"),
    ("DB-014", "Live database backup", "scheduled backup exists", "none (only dpkg-db-backup); single copy at /var/lib/ground/ground.db", "FAIL", "systemctl list-timers"),
    ("DB-015", "PostgreSQL provider", "migrations/queries work", "Not testable: no PostgreSQL/Docker on this machine", "BLOCKED", "—"),
    ("FAIL-010", "Process restart keeps data", "data persists", "10 reports and 1,320 outlook levels served after restart", "PASS", "evidence/failure_import.txt"),
    ("FAIL-011", "Database cannot be opened at startup", "fail fast with clear log", "exits 134 with 'unable to open database file'; systemd Restart=always on live", "PASS", "evidence/failure_import.txt"),
    ("FAIL-012", "Network offline in the web app", "clear error, no fake data", "\"Can't reach the GROUND server (Failed to fetch)…\"", "PASS", "evidence/ui/app_offline.png"),
    ("FAIL-013", "Local LLM unavailable", "reviewed answer, no crash", ".NET test Local_mode…falls_back_on_failure passes; live runs without an LLM", "PASS", "AdvisorTests.cs"),
    ("SOC-030", "False/sarcastic/wrong-place posts never auto-verified", "0 accepted without review", "0 auto-accepted; old, other-city and rain-only posts excluded; sarcasm, wrong place, misleading go to the review queue as low quality", "PASS", "evidence/social.json"),
    ("SOC-031", "Duplicate post text with a different id", "flagged", "both enter the review queue, not flagged", "FAIL", "evidence/social.json"),
    ("SOC-032", "Severity suggestion for 'water in houses'", "3 (water in buildings)", "suggested 1", "FAIL", "evidence/social.json"),
    ("SOC-033", "Live X / Threads collection", "operational", "Not operational: Threads awaits Meta App Review, X needs a paid tier; code tested with mocks in SUITE-001", "BLOCKED", "ml/tests/test_social.py"),
    ("SEC-030", "Secrets in git (files and history)", "none", "no .env/keys/service accounts ever committed; only fake test push tokens", "PASS", "evidence/secrets_scan.txt"),
    ("SEC-031", "Keys in shipped JS bundles (dashboard, web app)", "none", "no API keys, private keys or passwords", "PASS", "scratch bundle scan"),
    ("SEC-032", "Dependency vulnerabilities — backend", "none high", "SQLitePCLRaw.lib.e_sqlite3 2.1.6: High (GHSA-2m69-gcr7-jv3q)", "FAIL", "evidence/deps_dotnet.txt"),
    ("SEC-033", "Dependency vulnerabilities — dashboard (production deps)", "none shipped", "40 advisories, all in the react-scripts build/dev-server toolchain (incl. 1 critical websocket-driver); not in the static bundle", "PASS", "evidence/deps_npm.txt"),
    ("SEC-034", "Dependency vulnerabilities — mobile", "none high", "3 moderate (minimatch via Expo build tooling)", "PASS", "evidence/deps_npm.txt"),
    ("SEC-035", "HTTP security headers on live", "HSTS, nosniff, frame-ancestors, CSP", "none of them sent (HTTP→HTTPS redirect works)", "FAIL", "evidence/live_headers.txt"),
    ("SEC-036", "Stored XSS through report text in the dashboard", "rendered as text", "React escapes; map tooltip HTML uses only server numbers", "PASS", "web/src/App.tsx, MapView.tsx"),
    ("SEC-037", "Live API runs in Production (no exception details)", "Production", "ASPNETCORE_ENVIRONMENT=Production; API-013/014 clean on live", "PASS", "evidence/api_live.json"),
    ("PERF-010", "Local load: /public/outlook 1→200 concurrent", "no errors; baseline", "0 errors; ~220 req/s plateau; p95 25 ms (1) → 1,350 ms (200); RSS 191 → 685 MB", "PASS", "evidence/load_local.json"),
    ("PERF-011", "Local load: /public/cells and /public/advisor 1→200 concurrent", "no errors; baseline", "0 errors; cells ~580 req/s; advisor ~250 req/s, p95 1.15 s at 200", "PASS", "evidence/load_local.json"),
    ("PERF-012", "Recovery after stress", "health OK", "health 200 in 6 ms right after", "PASS", "evidence/load_local.json"),
    ("PERF-013", "Memory headroom on the live VM", "peak load fits in RAM", "live VM 887 MB total, 571 MB available, API idle 204 MB; local peak 685 MB at 200 concurrent", "FAIL", "evidence/live_perf.txt"),
    ("PERF-014", "Live response times (15 sequential requests from Lagos-bound client)", "baseline", "outlook median 1.48 s (285 KB, 14.7 KB gzip); app 0.65 s; cells 0.54 s", "PASS", "evidence/live_perf.txt"),
    ("UI-001", "Responsive layout, web app, 6 viewports (320→1920)", "no horizontal scroll", "none at any size", "PASS", "evidence/ui/app_*.png"),
    ("UI-002", "Responsive layout, dashboard sign-in, 6 viewports", "no horizontal scroll", "none at any size", "PASS", "evidence/ui/dashboard_*.png"),
    ("UI-003", "Button labels fit at 320–375 px", "full labels", "'Find my area' truncated to 'Find …' / 'Find my a…'", "FAIL", "evidence/ui/app_small-mobile.png"),
    ("UI-004", "Language menu opens, lists 3 languages, switches content", "works", "menu shows English ✓, Pidgin, Yorùbá; Pidgin switches the notice", "PASS", "evidence/ui/app_lang_menu.png"),
    ("UI-005", "Interface text follows the chosen language", "buttons and tabs translated", "buttons/tabs stay English after choosing Pidgin", "FAIL", "evidence/ui/app_pidgin.png"),
    ("UI-006", "All tabs open without overflow", "5 tabs ok", "Outlook, Warnings, Report, Ask, About all ok", "PASS", "evidence/ui/app.json"),
    ("UI-007", "Ask chat end to end on live (compare Akoka and Yaba)", "grounded answer matching live data", "Akoka Yellow 29 Dec 6%, Yaba Yellow 29 Dec 7% — matches /public/outlook", "PASS", "evidence/ui/app_ask.png"),
    ("UI-008", "Accessibility basics (alt text, control names, input labels, target size)", "no issues", "0 images without alt, 0 unnamed controls, 0 unlabelled inputs, 0 tiny targets", "PASS", "evidence/ui/app.json"),
    ("UI-009", "Headings for screen readers in the web app", "heading structure", "0 headings exposed", "FAIL", "evidence/ui/app.json"),
    ("XP-001", "Android APK opens on a real device", "opens", "v1.0.2 opened on itel A676L (Android 15 Go) after the launch-crash fix; v1.0.3 not device-tested", "PASS", "earlier session"),
    ("XP-002", "iOS device, Safari, Firefox, Edge", "tested", "No devices/browsers available; Chrome only", "BLOCKED", "—"),
    ("ALERT-001", "Alarm rules (levels, heat p ≥ 0.2, no repeats, flood vs heat)", "tests pass", "PushTests and mobile alertsFor checks pass (SUITE-002)", "PASS", "PushTests.cs"),
    ("RETEST-D01", "Earthdata login works on the server; reduced-input notice shown", "48 IMERG files; dataNotice on degraded issue", "48 half-hour files fetched for 24 Dec; live /public/outlook carries dataNotice for the 24 Dec issue", "PASS", "README §7"),
    ("RETEST-D02", "Sign-in limiter on live (fake username)", "429 after 5 failures", "401×5 then 429, Retry-After 900", "PASS", "evidence/retest_d02_live.txt"),
    ("RETEST-D07", "Import refuses probability 1.7", "rejected, nothing written", "rejected, issue count unchanged", "PASS", "evidence/retest_d07.txt"),
    ("RETEST-D08", "Nightly backup and restore", "backup made, restorable", "164 KB backup ok, pulled off-VM, restored server serves 1,540 levels", "PASS", "evidence/retest_d08.txt"),
    ("RETEST-SUITE", ".NET suite after fixes", "all pass", "63 passed, 0 failed", "PASS", "QaFixTests.cs"),
    ("RETEST-D03", "Old cookie replayed after sign-out (local)", "401", "401", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D04", "Chatbot follow-ups: issue time, causes, precautions, confidence band", "correct route", "issue_time / reasons / before_rain / concept", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D05", "Place outside the pilot (Ikeja)", "says not covered, no numbers", "'Ikeja is outside GROUND's pilot area'", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D06", "Posts, casualties, roads, far date", "says it doesn't know", "fixed replies; '15 Mar 2027' outside the outlook", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D09", "Load test after caching (local, 200 users)", "memory well under 887 MB", "peak 199 MB (was 685), 0 errors; advisor ~100 req/s (was ~250)", "PASS", "evidence/load_local_after_fix.json"),
    ("RETEST-D10", "Vulnerable NuGet packages", "none", "none (SQLitePCLRaw 2.1.14)", "PASS", "evidence/retest_d10.txt"),
    ("RETEST-D11", "Security headers and CSP in headless Chrome (local)", "0 violations, map tiles load", "0 violations; 9 tiles; live: headers present, 0 violations", "PASS", "evidence/csp_check.json"),
    ("RETEST-D12", "Login timing existing vs unknown (local)", "similar", "101 ms vs 94 ms (median of 3)", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D13", "CSV formula injection", "prefixed '", "'=HYPERLINK(", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D14", "Duplicate resident report", "stored once", "same id, 0 extra rows", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-D15", "Severity hints for water in houses and deaths", "severity 3", "severity 3 (pytest)", "PASS", "ml/tests/test_social.py"),
    ("RETEST-D16", "Web app labels, headings, Find my area at 375 px", "no clipping, headings, translated labels", "all three; translations need native check", "PASS", "evidence/retest_d16.txt"),
    ("RETEST-D17", "Dashboard Jest tests", "tests exist and pass", "7 passed", "PASS", "web/src/*.test.ts*"),
    ("RETEST-D18", "Orphan-row check", "orphans detected", "planted orphan found, exit 2 (mitigation, no FKs in SQLite)", "PASS", "evidence/retest_d18.txt"),
    ("RETEST-AUDIT2", "Local API audit after round 2", "no new failures", "87 PASS / 2 FAIL (API-013/014: Development-only)", "PASS", "evidence/api_local_after_fix.json"),
    ("RETEST-LIVE2", "Live after round 2 deploy", "read-only audit passes, headers, chatbot, DB check", "34/34 PASS; 6 headers; 0 CSP violations; 0 orphans; outlook ~0.6 s", "PASS", "evidence/api_live_after_fix.json"),
    ("RETEST-SUITE2", "All suites after round 2", "all pass", ".NET 88, Python 259, dashboard 7, mobile tsc+lint clean", "PASS", "README §7"),
    ("ALERT-002", "Push delivery to real devices", "delivered", "Not testable: no Firebase file in the APK; 0 live subscriptions", "BLOCKED", "journalctl: 0 subscriptions"),
]


def main():
    rows = []
    for f, env in [("api_local.json", "local"), ("api_live.json", "live")]:
        for r in json.load(open(f"{E}/{f}")):
            rows.append((r["id"] + ("" if env == "local" else "-L"), f"{r['name']} [{env}]", r["expected"], r["actual"], r["status"], f"evidence/{f}"))
    rows += MANUAL
    n = {}
    for r in rows:
        n[r[4]] = n.get(r[4], 0) + 1
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    lines = ["# GROUND QA test execution matrix", "",
             f"{len(rows)} tests: " + ", ".join(f"{k} {v}" for k, v in sorted(n.items())) + ". "
             "`[local]` = throwaway local server (Development, temp SQLite, 22 Dec outlook); `[live]` = read-only against production. "
             "Original FAIL rows are kept as found; RETEST-* rows record the fixes of 25 Dec. Generated by `scripts/compile_matrix.py`.", "",
             "| Test ID | Test | Expected | Actual | Status | Evidence |", "|---|---|---|---|---|---|"]
    lines += [f"| {r[0]} | {esc(r[1])} | {esc(r[2])} | {esc(r[3])[:220]} | **{r[4]}** | {esc(r[5])} |" for r in rows]
    open("test_matrix.md", "w").write("\n".join(lines) + "\n")
    print(n, len(rows))


if __name__ == "__main__":
    main()
