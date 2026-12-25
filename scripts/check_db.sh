#!/usr/bin/env bash
# Referential check of the SQLite database (QA D-18). The SQLite schema was made by EnsureCreated without foreign
# keys, so the database itself does not stop orphan rows; this script finds them. The PostgreSQL schema
# (infra/db/init.sql) has the same links as real foreign keys. Exit 0 = no orphans, 2 = orphans found.
#   scripts/check_db.sh [/var/lib/ground/ground.db]
set -euo pipefail
DB="${1:-${GROUND_DB:-/var/lib/ground/ground.db}}"
read -r -d '' SQL <<'Q' || true
select 'predictions without a cell', count(*) from core_predictions p where not exists (select 1 from core_cells c where c.CellId = p.CellId)
union all select 'outlook levels without an issue', count(*) from core_outlook_levels l where not exists (select 1 from core_outlook_issues i where i.IssueId = l.IssueId)
union all select 'outlook levels without a cell', count(*) from core_outlook_levels l where not exists (select 1 from core_cells c where c.CellId = l.CellId)
union all select 'warnings without a cell', count(*) from review_warnings w where not exists (select 1 from core_cells c where c.CellId = w.CellId)
union all select 'warnings replacing a missing warning', count(*) from review_warnings w where w.ReplacesWarningId is not null and not exists (select 1 from review_warnings r where r.WarningId = w.ReplacesWarningId)
union all select 'warning events without a warning', count(*) from review_warning_events e where not exists (select 1 from review_warnings w where w.WarningId = e.WarningId)
union all select 'labels without a cell', count(*) from labels_labels l where not exists (select 1 from core_cells c where c.CellId = l.CellId)
union all select 'push subscriptions for an unknown cell', count(*) from review_push_subscriptions s where s.CellId is not null and s.CellId <> '' and not exists (select 1 from core_cells c where c.CellId = s.CellId);
Q
integrity=$(sqlite3 "$DB" "PRAGMA integrity_check;")
echo "integrity: $integrity"
total=0
while IFS='|' read -r what n; do
  echo "  $what: $n"
  total=$((total + n))
done < <(sqlite3 "$DB" "$SQL")
if [ "$integrity" != "ok" ] || [ "$total" -gt 0 ]; then echo "database check FAILED ($total orphan rows)"; exit 2; fi
echo "database check ok (no orphan rows)"
