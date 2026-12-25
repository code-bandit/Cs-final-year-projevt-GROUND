#!/usr/bin/env bash
# Copy the newest server backup to this laptop (off-VM copy, QA D-08), then check it opens.
#   bash deploy/pull_backup.sh azureuser@<host> [dest-dir]
set -euo pipefail
HOST="$1"; DEST="${2:-$HOME/ground-backups}"
KEY="${GROUND_SSH_KEY:-$HOME/.ssh/ground_azure}"
mkdir -p "$DEST"
latest=$(ssh -i "$KEY" "$HOST" 'ls -1t /var/backups/ground/ground-*.db.gz | head -1')
scp -q -i "$KEY" "$HOST:$latest" "$DEST/"
f="$DEST/$(basename "$latest")"
gunzip -c "$f" > "${f%.gz}.check" && echo "integrity: $(sqlite3 "${f%.gz}.check" 'PRAGMA integrity_check;')" && rm -f "${f%.gz}.check"
echo "saved $f"
