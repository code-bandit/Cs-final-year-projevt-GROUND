#!/usr/bin/env bash
# Nightly backup of the live GROUND database (QA D-08). Run by ground-backup.timer on the server.
# Uses SQLite's online backup (consistent while the API is running), checks the copy, compresses it and keeps
# 14 days. A copy on the same VM does not survive losing the VM: also run deploy/pull_backup.sh from the laptop.
set -euo pipefail
DB="${GROUND_DB:-/var/lib/ground/ground.db}"
DIR="${GROUND_BACKUP_DIR:-/var/backups/ground}"
KEEP_DAYS="${GROUND_BACKUP_DAYS:-14}"
mkdir -p "$DIR"
out="$DIR/ground-$(date -u +%Y%m%dT%H%MZ).db"
sqlite3 "$DB" ".backup '$out'"
check=$(sqlite3 "$out" "PRAGMA integrity_check;")
if [ "$check" != "ok" ]; then echo "backup integrity check failed: $check" >&2; rm -f "$out"; exit 1; fi
rows=$(sqlite3 "$out" "select (select count(*) from core_outlook_issues)||' outlook issues, '||(select count(*) from review_citizen_reports)||' reports, '||(select count(*) from review_warnings)||' warnings';")
gzip -f "$out"
find "$DIR" -name 'ground-*.db.gz' -mtime +"$KEEP_DAYS" -delete
echo "backup ok: $out.gz ($(du -h "$out.gz" | cut -f1); $rows)"
# QA D-18: orphan-row check on the live database (SQLite has no foreign keys here). The backup is kept either way;
# a non-zero exit marks ground-backup.service as failed so `systemctl --failed` shows it.
"$(dirname "$0")/check_db.sh" "$DB"
