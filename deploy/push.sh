#!/usr/bin/env bash
# Build on the laptop and copy GROUND to the server (D-035), then (re)start it. Run from the repo root:
#   deploy/push.sh azureuser@<domain>          (RID=linux-arm64 for ARM servers such as Oracle Ampere)
# Copies only what the server needs: the published API, configs, the ML code, the two stacked models and their
# conformal files, the small static data tables, the dashboard and the resident web app.
# Never copies .env, credentials or the raw data.
set -euo pipefail
HOST="${1:?usage: deploy/push.sh user@server}"
RID="${RID:-linux-x64}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cd "$ROOT"

echo "== API"
dotnet publish backend/Ground.Api -c Release -r "$RID" --self-contained false -o "$STAGE/backend/Ground.Api" -v quiet
echo "== dashboard"
(cd web && npm run build --silent)
mkdir -p "$STAGE/web" && cp -R web/build "$STAGE/web/build"
echo "== resident web app (iPhone and Android browsers)"
deploy/build_web_app.sh >/dev/null
mkdir -p "$STAGE/mobile" && cp -R mobile/dist "$STAGE/mobile/dist"

echo "== models, configs, code"
mkdir -p "$STAGE/artifacts" "$STAGE/ml/data/processed" "$STAGE/docs/testing/runs"
cp artifacts/stack_*_all_*.joblib artifacts/conformal_stack_*.joblib "$STAGE/artifacts/"
cp ml/data/processed/cells.parquet ml/data/processed/model_table_*.parquet \
   ml/data/processed/terrain_*.parquet ml/data/processed/built_*.parquet "$STAGE/ml/data/processed/"
cp -R configs scripts "$STAGE/"
cp -R ml/src ml/pyproject.toml "$STAGE/ml/"
cp docs/testing/runs/outlook.json "$STAGE/docs/testing/runs/"
# The saved models only load with the library versions that trained them, so pin those on the server.
ml/.venv/bin/pip freeze | grep -iE '^(scikit-learn|numpy|scipy|lightgbm|joblib|pandas|threadpoolctl)==' > "$STAGE/ml/model-pins.txt"
find "$STAGE" -name '__pycache__' -prune -exec rm -rf {} +

echo "== check the server has the .NET 10 runtime"
# The API is published framework-dependent for .NET 10. A server set up before 29 Dec 2026 has only .NET 8 and must
# get the new runtime first (deploy/README.md, "Upgrading to .NET 10"); stop here rather than copy a build that can't start.
if ! ssh "$HOST" 'dotnet --list-runtimes 2>/dev/null | grep -q "^Microsoft.AspNetCore.App 10\."'; then
  echo "The server has no ASP.NET Core 10 runtime. Install it first (deploy/README.md, \"Upgrading to .NET 10\")." >&2
  exit 1
fi

echo "== copy to $HOST"
chmod 755 "$STAGE"
rsync -az "$STAGE"/ "$HOST":/opt/ground/
ssh "$HOST" 'set -e
  cd /opt/ground/ml
  [ -d .venv ] || python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -e . -c model-pins.txt
  sudo systemctl restart ground-api
  sleep 4
  if ! sqlite3 /var/lib/ground/ground.db "select count(*) from core_outlook_issues" 2>/dev/null | grep -qv "^0$"; then
    cd /opt/ground/backend/Ground.Api && set -a && . /etc/ground/api.env && set +a &&
    dotnet Ground.Api.dll import-outlook /opt/ground/docs/testing/runs/outlook.json
  fi
  systemctl is-active ground-api'
DOMAIN="${HOST#*@}"
echo "Done: dashboard https://$DOMAIN/  resident app https://$DOMAIN/app/  API https://$DOMAIN/api/public/outlook"
