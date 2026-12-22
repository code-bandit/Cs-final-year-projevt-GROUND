#!/usr/bin/env bash
# Evening two-week outlook (D-033): forecast -> trained models -> API -> push alarms (D-034). Run once each
# evening after 19:00 Lagos time, so tomorrow's level is final the night before.
#   Laptop: crontab line, e.g. 15 19 * * * /path/to/ground/scripts/nightly_outlook.sh (19:15 UTC = 20:15 Lagos)
#   Server: the ground-outlook.timer from deploy/ runs it.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/ml"
.venv/bin/python -W ignore -m ground.pipeline outlook
cd "$ROOT/backend/Ground.Api"
if [ -f Ground.Api.dll ]; then                      # server: the published API
  dotnet Ground.Api.dll import-outlook "$ROOT/ml/data/export/outlook/latest.json"
else                                                # laptop: the source tree
  dotnet run -- import-outlook "$ROOT/ml/data/export/outlook/latest.json"
fi
