# Push alarms: one-time setup (D-034)

The server pushes outlook alarms through Expo's free push service. Phones need the **installed GROUND app**
(an APK built by Expo's cloud), not Expo Go: Expo Go on Android cannot receive push. iPhones would need a
paid Apple Developer account ($99/year), so the test build is Android only; iPhone testers keep the on-phone
alarms in Expo Go.

Everything below is free. Steps 1–3 happen once; step 4 again whenever the app changes.

**iPhones without paying:** use the web app instead (D-035): open `https://<server>/app/` in Safari, tap
Share → Add to Home Screen, open GROUND from the home screen and turn alarms on. This needs the online
server (`deploy/README.md`), not this page.

## 1. Expo account and project

```bash
cd mobile
npx eas-cli@latest login          # create an account at expo.dev first if needed
npx eas-cli@latest init           # links the app to a project; prints a projectId
```

`eas init` cannot edit `app.config.js`; if it asks, add the printed id to `app.json` under
`expo.extra.eas.projectId` and set `expo.owner` to your Expo username.

## 2. Firebase (Android delivery)

1. https://console.firebase.google.com → **Add project** (any name, Analytics off).
2. **Add app → Android**, package name `ng.edu.run.ground`. Download `google-services.json` and put it in
   `mobile/` (it may be committed; `app.config.js` picks it up automatically).
3. Project settings → **Service accounts** → **Generate new private key**. Keep this JSON private: never
   commit it (it is not needed in the repo).
4. Upload it to Expo: `npx eas-cli@latest credentials` → Android → production → Google Service Account →
   *Manage your Google Service Account Key for Push Notifications (FCM V1)* → *Upload a new service account key*.

## 3. Server address the app starts with

`eas.json` (profile `preview`) sets `EXPO_PUBLIC_API_URL` to the online server,
`https://ground-run-yaba.denmarkeast.cloudapp.azure.com/api` (set up 22 Dec 2026, `deploy/README.md`).
For a laptop-only test on one Wi-Fi network use `http://<laptop-ip>:5080` instead. Testers can also
change the address under **About** in the app. Push itself does not need the phone to reach the laptop;
subscribing and loading the outlook do.

## 4. Build and install

```bash
npx eas-cli@latest build -p android --profile preview
```

The build runs in Expo's cloud (about 10–20 minutes) and ends with a link and QR code. Open it on each
Android phone, download the APK and install it (allow "install unknown apps" when asked).

## 5. Run the server

On the online server (`deploy/README.md`) nothing more is needed: the API pushes alarms every 30 minutes
(`Push:IntervalMinutes`) and right after each evening outlook. On a laptop instead:

```bash
cd backend/Ground.Api && ASPNETCORE_ENVIRONMENT=Development dotnet run --urls http://0.0.0.0:5080
# each evening (or from cron): scripts/nightly_outlook.sh   -> imports the outlook and pushes
```

To check delivery, open the app, choose an area
with a Yellow-or-above day, turn alarms on (the About text under the switch says "Sent by the GROUND
server"), then run `dotnet run -- import-outlook ../../docs/testing/runs/outlook.json` or wait for the job.
Optional: turn on enhanced push security at expo.dev/settings/access-tokens and set `Push:AccessToken`
(environment variable `Push__AccessToken`); never commit it.
