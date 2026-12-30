#!/usr/bin/env bash
# Back up the database, then PROVE the backup restores.
#   BACKUP_DATABASE_URL=postgresql://user:pass@host/db ./scripts/backup_db.sh [folder]
#   RESTORE_CHECK_URL=postgresql://user:pass@host/scratch_db   (optional, an EMPTY throwaway database)
set -euo pipefail
: "${BACKUP_DATABASE_URL:?set BACKUP_DATABASE_URL (a plain postgresql:// address)}"
dir="${1:-backups}"
mkdir -p "$dir"
umask 077                                   # backups hold personal data
file="$dir/tourwayva-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --file="$file" "$BACKUP_DATABASE_URL"
pg_restore --list "$file" > /dev/null        # the archive is readable
echo "backup written: $file ($(du -h "$file" | cut -f1))"
if [ -n "${RESTORE_CHECK_URL:-}" ]; then
  pg_restore --no-owner --exit-on-error --dbname="$RESTORE_CHECK_URL" "$file"
  count() { psql "$1" -tAc "select (select count(*) from users) || '/' || (select count(*) from trips) || '/' || (select version_num from alembic_version)"; }
  source_count="$(count "$BACKUP_DATABASE_URL")"; restored="$(count "$RESTORE_CHECK_URL")"
  [ "$source_count" = "$restored" ] || { echo "restore mismatch: $source_count vs $restored" >&2; exit 1; }
  echo "restore verified (users/trips/schema): $restored"
fi
