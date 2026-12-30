#!/bin/sh
# Database backups (the "backup" service in compose.yml).
#   backup.sh loop    one backup now if the last good one is old, then nightly at 02:30
#   backup.sh once    one backup now
#   backup.sh check   exit 0 if the last run worked and is recent (Docker health check)
#
# pg_dump must run as the "postgres" superuser: the app's own role is held back by
# Row Level Security, so its dumps fail.
#
# A file only gets its final name after it was read back completely. Old backups are
# only deleted after a new one worked.
set -u

DIR=/backups
OK=$DIR/.last-ok          # touched after a run in which everything worked
KEEP_DAYS=14
RETRY_SECONDS=3600

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

# Tell the monitor (healthchecks.io or similar): "" worked, "/fail" did not. If no
# signal arrives at all (server down), the monitor sends the alert by itself.
ping_monitor() {
  [ -n "${BACKUP_PING_URL:-}" ] || return 0
  rclone copyurl --stdout --timeout 20s --retries 3 "${BACKUP_PING_URL%/}$1" >/dev/null 2>&1 ||
    log "WARNING: could not reach the backup monitor (BACKUP_PING_URL)"
}

dump() {
  f=$DIR/getmatics-$(date +%Y%m%d-%H%M%S).dump
  rm -f "$DIR"/getmatics-*.dump.tmp
  pg_dump -Fc -f "$f.tmp" || { log "ERROR: pg_dump failed"; return 1; }
  # Read the whole file back, and make sure it holds table data.
  pg_restore -f /dev/null "$f.tmp" || { log "ERROR: the backup cannot be read back"; return 1; }
  pg_restore --list "$f.tmp" | grep -q "TABLE DATA public users " ||
    { log "ERROR: the backup has no user data"; return 1; }
  mv "$f.tmp" "$f" || return 1
  log "backup saved: $(basename "$f") ($(du -h "$f" | cut -f1))"
  find "$DIR" -name 'getmatics-*.dump' -mtime +$KEEP_DAYS -delete
}

# Copy every backup the bucket does not have yet (so a missed night catches up).
offsite() {
  set -- "${BACKUP_S3_ENDPOINT:-}" "${BACKUP_S3_BUCKET:-}" \
    "${BACKUP_S3_ACCESS_KEY_ID:-}" "${BACKUP_S3_SECRET_ACCESS_KEY:-}"
  if [ -z "$1$2$3$4" ]; then
    log "WARNING: no off-server copy (BACKUP_S3_* is not set)"
    return 0
  fi
  if [ -z "$1" ] || [ -z "$2" ] || [ -z "$3" ] || [ -z "$4" ]; then
    log "ERROR: BACKUP_S3_* is only partly set; all four values are needed"
    return 1
  fi
  RCLONE_CONFIG_OFFSITE_TYPE=s3 RCLONE_CONFIG_OFFSITE_PROVIDER=Other \
    RCLONE_CONFIG_OFFSITE_ENDPOINT=$1 RCLONE_CONFIG_OFFSITE_REGION=${BACKUP_S3_REGION:-auto} \
    RCLONE_CONFIG_OFFSITE_ACCESS_KEY_ID=$3 RCLONE_CONFIG_OFFSITE_SECRET_ACCESS_KEY=$4 \
    RCLONE_CONFIG_OFFSITE_NO_CHECK_BUCKET=true \
    rclone copy "$DIR" "offsite:$2" --include 'getmatics-*.dump' ||
    { log "ERROR: the off-server copy failed (the backup on this server is fine)"; return 1; }
  log "off-server copy up to date"
}

run() {
  if dump && offsite; then
    touch "$OK"
    ping_monitor ""
  else
    rm -f "$OK"
    ping_monitor /fail
    return 1
  fi
}

fresh() { [ -n "$(find "$OK" -mmin "-$1" 2>/dev/null)" ]; }

case "${1:-loop}" in
  once) run ;;
  check) fresh 1560 ;; # 26 hours
  loop)
    if ! fresh 1200; then # 20 hours
      until run; do sleep $RETRY_SECONDS; done
    fi
    while true; do
      now=$(date +%s)
      next=$(date -d "today 02:30" +%s)
      [ "$next" -gt "$now" ] || next=$(date -d "tomorrow 02:30" +%s)
      sleep $((next - now))
      until run; do sleep $RETRY_SECONDS; done
    done
    ;;
  *) echo "usage: backup.sh loop|once|check" >&2; exit 2 ;;
esac
