# Landing page redesign and risk communication: implementation report

Date: 25 December 2026. Decision record: D-043 in `docs/decisions.md`.

This report covers the work done for the team's "GROUND — Landing Page Redesign & Risk Communication Specification". It lists what changed, what was tested, and what is still limited.

## 1. Summary

- The resident app opens on **Overview**, a climate dashboard. It has five tabs: **Overview, Warnings, Map, Ask, About**.
- **Report flooding** is no longer a tab. Buttons on Overview and Warnings open it, with a Back bar.
- Each hazard is shown as a **risk category** decided by the API from the calibrated probability: No expected risk, Low, Moderate, High, Very high, or Prediction unavailable.
- "Watch" is no longer shown to residents.
- Day labels ("Today", "Tomorrow", weekday) now come from the day's date compared with the current Lagos date.
  - The old screen called the outlook's first day "Tomorrow" even after that day had begun (for example on 25 Dec, for an outlook issued on the evening of 24 Dec).
- Missing data is shown as "Prediction unavailable / Chance not available", never as no risk.
- No model, database table or stored outlook was changed, and the hold-out was not re-run.

## 2. Risk categories

| Category | Status | Flood chance | Heat chance | Alarm |
|---|---|---|---|---|
| No expected risk | No alert | < 10% | < 25% | No |
| Low | No alert | 10–25% | 25–50% | No |
| Moderate | Monitor | 25–50% | 50–70% | Yes |
| High | Warning | 50–80% | 70–90% | Yes |
| Very high | Severe warning | ≥ 80% | ≥ 90% | Yes |
| Prediction unavailable | No prediction | no probability | no probability | No |

- The thresholds live in `configs/risk_bands.json`, with a note on the evidence behind them. The API refuses a file whose bands do not rise strictly within (0, 1].
- An operator's activated warning always alarms, as at least High (Very high for Red).
- The heat bands start higher because the heat model over-states its chance (development reliability table in D-043).

## 3. Files changed

### Backend (.NET)
| File | Change |
|---|---|
| `Domain/Risk.cs` (new) | `RiskBands`: loads and validates the config, `Classify`, `ForAlarm`, `Alarms`, category names and statuses in English, Pidgin and Yoruba, and `Describe` for the API. |
| `Program.cs` | Loads `configs/risk_bands.json` at start-up (setting `Risk:File`). |
| `Domain/Outlook.cs` | Levels carry `risk` and `previousRisk`; the outlook carries `stale` (older than 36 h) and `risk` (thresholds, alert category, names, statuses). |
| `Domain/Push.cs` | Alarms use categories (Moderate and above, operator warnings always); notification titles use category words. Replaces D-041. |
| `Domain/OutlookAdvisor.cs` | Ask's outlook answers use the same categories, and they say when a day has no prediction. |
| `Api/PublicEndpoints.cs` | `/public/warnings` adds `probability`, `risk` and `updatedAt`. |

### App (Expo / React Native)
| File | Change |
|---|---|
| `App.tsx` | New header (GROUND / Climate Intelligence / area, Lagos, language menu). Five tabs, with Report reached from Overview and Warnings. **Overview:** Current outlook summary, flood and heat risk cards, a 14-day strip of selectable day cards, alarms, and "How to read" with the threshold table. **Map:** schematic map. **Warnings:** checked warnings plus advisories for the saved area. |
| `src/outlook.ts` | Category types, `riskOf` (missing means unavailable), `alarmCategory`/`alarming`, category-based `alertsFor`, `summarise`, and `relativeDay`. |
| `src/alerts.ts` | Phone alarms use the category and the API's `alertFrom`. |
| `src/strings.ts` | All new text, with a description and an action for each hazard and category, in English, Pidgin and Yoruba. |
| `src/ui.tsx` | Category colours (`RISK`). |
| `src/api.ts` | New warning fields. |
| `tests/outlook.test.mjs`, `package.json` | `npm test` (Node's built-in test runner; no new dependency). |

There are no new packages and no database migration.

## 4. How the screens behave

**Current outlook**
- Shows one summary for the selected day:
  - "Conditions look relatively safe" only when both hazards are No expected risk or Low;
  - "Elevated … risk" when either hazard is Moderate or above;
  - "Only part of the forecast is available" or "No prediction for this day" when data is missing.
- Says that GROUND forecasts risk and does not measure current conditions.
- Notes when a checked warning covers the day.

**Risk cards**
- Each card shows the category name in its colour, the chance ("31% chance", "<1%", or "Chance not available"), a description, the status, an action, and the forecast confidence.
- It also shows any change from the previous evening's category, and whether an operator has checked it.
- Colour is never the only signal: every coloured element carries the category name, and each card has a spoken label.

**14-day strip**
- Day cards scroll sideways inside their own row; the page itself never scrolls sideways.
- Each card shows Today, Tomorrow or the weekday, the date, and the flood and heat chance and category.
- A card is marked when either category changed since the previous outlook. Tapping a card selects that day.

**Map**
- One circle per area, at its real centre (longitude scaled by cos(latitude)), coloured and labelled with the chance. The resident's area has a dark ring.
- Flood/heat switch and a day selector. Tapping a circle shows that area's category, chance, description and action.
- There is no basemap and streets are not drawn; the screen says so. Areas without stored coordinates are counted and skipped.

**Warnings**
- **Checked warnings:** operator warnings with category, status, area, end time, chance, message, action and last update.
- **Advisories for your area:** outlook days at Moderate or above for the saved area. A day already covered by a checked warning is not listed twice.
- Each list has a clear empty message.

**Out of date**
- An outlook older than 36 hours shows a banner telling the resident to treat it with caution.

## 5. Tests and checks run

| Check | Result |
|---|---|
| `dotnet test` | 114 passed, 0 failed |
| `npm test` (mobile risk logic) | 6 passed, 0 failed |
| `npx tsc --noEmit`, `npx expo lint` | clean |
| Headless Chrome on the web build against a local API (320, 375, 430, 768 and 1366 px; English, Pidgin, Yoruba) | no horizontal page scroll on Overview, Warnings, Map or Report; no unnamed controls; no targets under 24 px; Report opens from Overview and Back returns |

For the browser check, a local copy of the 21 Dec database was used, with some probabilities raised in that scratch copy so that Moderate, High and unavailable days appeared. That copy is not committed, and the live database was not touched.

## 6. Limitations

1. **Automatic flood alarms will in practice not fire.** The current flood model's live probabilities are 0.7–7.5%. With a Moderate threshold of 25%, almost every flood day is "No expected risk" or "Low", so only operator warnings alarm for flood. This follows from the calibrated model, not from a bug. Changing it is a one-line config change, but it needs a team decision.
2. Heat bands are set by hand from the development reliability table, not fitted. Re-calibrating the heat model (for example isotonic regression on development data) would be the better long-term fix.
3. The map is schematic, with no streets or basemap. A tiled map would need a new dependency and a tile provider; it is left as a future enhancement.
4. The change shown on a card is measured only against the previous evening's outlook.
5. The Pidgin and Yoruba text is the project team's own and needs a native speaker's check.
6. The live site and the Android app show none of this until the server is redeployed and a new APK is built. An older server sends no categories, so this app would show "Prediction unavailable" rather than guess.

## 7. Recommendations

- Decide, with the supervisor, whether flood should alarm at a lower chance (for example Moderate at ≥ 5%), given the low base rate (about 5% of area-days flood).
- Re-calibrate the heat model, then move the heat bands back toward the flood bands.
- Have native speakers review the new Pidgin and Yoruba text.
- After deployment, check the live outlook at 20:15 Lagos time: categories present, `stale` false, and the Current outlook labelled "Today" or "Tomorrow" correctly.
