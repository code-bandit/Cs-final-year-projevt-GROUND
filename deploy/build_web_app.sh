#!/usr/bin/env bash
# Build the resident app for the web (D-035), served by the server at /app/ and installable to the home screen.
# The API address is left empty so the web app uses its own site's /api.
set -euo pipefail
cd "$(dirname "$0")/../mobile"
rm -rf dist
EXPO_PUBLIC_API_URL= npx expo export -p web
# Home-screen install: manifest, iPhone icon and full-screen mode.
python3 - <<'PY'
p = "dist/index.html"
s = open(p, encoding="utf-8").read()
tags = ('<link rel="manifest" href="/app/manifest.json">'
        '<link rel="apple-touch-icon" href="/app/apple-touch-icon.png">'
        '<meta name="apple-mobile-web-app-capable" content="yes">'
        '<meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-title" content="GROUND">'
        '<meta name="theme-color" content="#0f1b2d">')
if 'rel="manifest"' not in s:
    s = s.replace("</head>", tags + "</head>", 1)
open(p, "w", encoding="utf-8").write(s)
PY
echo "web app -> mobile/dist (deploy/push.sh copies it to the server)"
