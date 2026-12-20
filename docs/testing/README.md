# Team testing guide

Everything here runs on one laptop, plus phones on the same Wi-Fi. You do **not** need the data or the
trained models: `runs/` holds ready-made prediction files (the trained flood and heat models replayed on
a real past day and re-dated to the day they were made).

## 1. Install once

- .NET SDK 8 or newer (`dotnet --version`)
- Node.js 20 or newer (`node --version`)
- On your phone: **Expo Go** (Play Store / App Store)

```bash
git pull
cd web && npm install && cd ..
cd mobile && npm install && cd ..
```

## 2. Start the API (terminal 1)

```bash
cd backend/Ground.Api
rm -f ground-dev.db*            # fresh database after a pull that changed the schema
ASPNETCORE_ENVIRONMENT=Development dotnet run --urls http://0.0.0.0:5080
```

`0.0.0.0` lets phones on the same Wi-Fi reach it. Development mode creates two sign-ins:
`operator` / `operator-dev` and `reviewer` / `reviewer-dev`.

Load the test predictions (terminal 2, while the API runs or before starting it):

```bash
cd backend/Ground.Api
dotnet run -- import ../../docs/testing/runs/test_flood.json
dotnet run -- import ../../docs/testing/runs/test_heat.json
```

If the files are more than a day old, warnings can't be drafted (their window has ended); ask Emerie
to regenerate them (`python -m ground.pipeline test-runs --start 2024-01-01 --end 2025-12-31` in `ml/`).

## 3. Start the dashboard (terminal 3)

```bash
cd web && npm start             # http://localhost:3000
```

## 4. Start the app (terminal 4)

Find the laptop's Wi-Fi address (macOS: `ipconfig getifaddr en0`; Windows: `ipconfig`), then:

```bash
cd mobile
EXPO_PUBLIC_API_URL=http://<laptop-ip>:5080 npx expo start
```

Scan the QR code with Expo Go (Android) or the Camera app (iPhone). You can also change the server
address later under **About** in the app.

**Optional, the AI advisor:** without a key the advisor returns the matching safety notes in English.
For generated answers in Pidgin and Yoruba, start the API with an Anthropic API key:
`ANTHROPIC_API_KEY=... dotnet run --urls http://0.0.0.0:5080` (each question is one paid API call).

## 5. What to test

Write down every problem in a GitHub issue: what you did, what you expected, what happened, device and
OS, and a screenshot.

**Operator (dashboard, sign in as `operator`)**
1. Predictions: switch Flood / Heat. Check the map, the table sort, and a cell's drivers and history.
2. The banner says TEST REPLAY with the day the weather came from.
3. Warnings: open a draft, read its messages, activate it with a reason. Then cancel one. Check the history.

**Reviewer (dashboard, sign in as `reviewer`)**
4. Messages: approve a warning text (it needs two different reviewers to become usable in the app).
5. Resident reports: accept one report and reject one, each with a note; download the evidence CSV.
6. Review queue: label one item.

**Resident (app)**
7. Warnings: an activated warning appears (pull down to refresh). Change the language. Text that is not
   yet approved by two reviewers says so instead of showing an unreviewed message.
8. Report: use location, choose severity, send. Try one with a phone number in the description; the
   reviewer should see `[phone]`.
9. Ask: "Is it safe to walk through flood water?", "My grandmother is dizzy in the heat, what do I do?"
10. About: read the privacy text.

**Usability study:** after the tasks, fill in `docs/evaluation/sus_tam_questionnaire.md` (participant
codes only, no names). Only team members until ethics approval arrives.

## 6. Known limits (say these in the thesis, don't file them as bugs)

- **Flood labels are weak labels** (D-029): rules on observed rain, low ground and paving, not verified
  floods. Flood scores show agreement with those rules.
- **Heat danger** is the 90th percentile of 2024's observed wet-bulb (27.2 °C), not a medical limit (D-028).
  Heat development had only 16 heat days, so calibration also uses training out-of-fold predictions.
- Many heat cells show **Watch**: with so few heat days the model is honestly uncertain.
- The advisor's safety notes and all message translations are **drafts** awaiting two reviewers.
- The app is a test build: there is no push notification and no app-store release.
