# Team testing guide

**If GROUND is online** (`deploy/README.md`), testers need none of the setup below: open
`https://<server>/app/` on any phone (iPhone: Share → Add to Home Screen for alarms), and the dashboard at
`https://<server>/` with the sign-in you were given. Sections 5–6 still apply.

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
dotnet run -- import-outlook ../../docs/testing/runs/outlook.json
```

`outlook.json` is a real two-week outlook (live forecast of 2026-12-22, trained models), valid until
early January; days already over are hidden. Emerie can refresh it with `scripts/nightly_outlook.sh`.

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

**The advisor** needs nothing extra: a model we trained picks the reviewed answer in your language (D-032).
Optional generated answers from a free open model on the laptop: install Ollama (ollama.com), run
`ollama pull qwen2.5:3b`, then start the API with `Advisor__Mode=local` in front of `dotnet run`. Answers
take 10–30 s on a laptop without a GPU.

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
0. Outlook (opens first): tap "Find my area" (or choose from the list), allow notifications, check the
   14 days of flood and heat levels and the confidence under each day. Turn alarms off and on. Choosing a
   different area with Yellow or above days should raise a notification.
7. Warnings: an activated warning appears (pull down to refresh). Change the language. Text that is not
   yet approved by two reviewers says so instead of showing an unreviewed message.
8. Report: use location, choose severity, send. Try one with a phone number in the description; the
   reviewer should see `[phone]`.
9. Ask, in each language: "Is it safe to walk through flood water?", "My grandmother is dizzy in the heat,
   what do I do?", "water dey enter my house wetin I go do", "Ta ni kí n pè nígbà pàjáwìrì", and something
   off-topic ("who won the match"). Note any wrong answer with the question you typed.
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
- The app is a test build with no app-store release. In Expo Go, alarms are local notifications raised when
  the app refreshes. The installed Android APK gets alarms pushed by the server even when the app is closed
  (setup: `docs/push_setup.md`).
- The outlook is validated only for tomorrow; later days are a guide (D-033). Flood Watch appears on most
  days because of how the weak-label model is calibrated.
