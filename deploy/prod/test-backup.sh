#!/bin/sh
# End-to-end test of the backup service: back up a migrated database, copy it to a
# (fake) S3 bucket, lose the data, restore it, and check that failures are reported.
# For CI and development machines, never the server. Needs the getmatics:latest image.
#   docker build -t getmatics:latest . && sh deploy/prod/test-backup.sh
set -eu
cd "$(dirname "$0")"
[ ! -e .env ] || { echo "deploy/prod/.env exists: not running on a real server"; exit 1; }
[ ! -e backups ] || { echo "deploy/prod/backups exists: move it away first"; exit 1; }

P=getmatics-backup-test
dc() { docker compose -p $P -f compose.yml "$@"; }
sql() { dc exec -T db psql -U postgres -d getmatics -v ON_ERROR_STOP=1 -Atc "$1"; }
fail() { echo "FAILED: $*"; dc logs backup | tail -20; exit 1; }
cleanup() {
  docker rm -f $P-s3 $P-ping >/dev/null 2>&1 || true
  dc down -v >/dev/null 2>&1 || true
  # Files in backups/ belong to root (written by the container).
  docker run --rm -v "$PWD:/w" postgres:16 rm -rf /w/backups
  rm -f .env
}
trap cleanup EXIT

cat > .env <<ENV
POSTGRES_PASSWORD=app-test
POSTGRES_SUPERUSER_PASSWORD=super-test
SITE_DOMAIN=example.test
APP_DOMAIN=app.example.test
MCP_DOMAIN=mcp.example.test
ACME_EMAIL=test@example.test
WORKOS_CLIENT_ID=test
WORKOS_API_KEY=test
SESSION_SECRET=test-test-test-test-test-test-test-test-test
BACKUP_PING_URL=http://$P-ping:8000/check
BACKUP_S3_ENDPOINT=http://$P-s3:8080
BACKUP_S3_BUCKET=bucket
BACKUP_S3_ACCESS_KEY_ID=key
BACKUP_S3_SECRET_ACCESS_KEY=secret
ENV

dc build backup
dc up -d db migrate
docker run -d --name $P-s3 --network ${P}_internal --entrypoint sh rclone/rclone:1 -c \
  'mkdir -p /data/bucket && exec rclone serve s3 --auth-key key,secret --addr :8080 /data' >/dev/null
docker run -d --name $P-ping --network ${P}_internal --entrypoint sh getmatics:latest -c \
  'mkdir -p /tmp/w/check && touch /tmp/w/check/fail && cd /tmp/w && exec python -u -m http.server 8000' >/dev/null
dc wait migrate >/dev/null 2>&1 || true
sql "INSERT INTO users (id, workos_user_id, email) VALUES (gen_random_uuid(), 'w1', 'a@example.test')"

echo "== the service backs up by itself on start"
dc up -d backup
for _ in $(seq 30); do dc exec -T backup sh /usr/local/bin/backup.sh check 2>/dev/null && break; sleep 1; done
dc exec -T backup sh /usr/local/bin/backup.sh check || fail "no good backup after start"
f=$(ls backups/getmatics-*.dump)
docker exec $P-s3 test -s "/data/bucket/$(basename "$f")" || fail "no off-server copy"
docker logs $P-ping 2>&1 | grep -q 'GET /check[ /]' || fail "monitor not told about success"

echo "== restore after losing the data"
before=$(sql "SELECT count(*) FROM pg_policies")
sql "TRUNCATE users CASCADE" >/dev/null
dc exec -T db pg_restore -U postgres -d getmatics --clean --if-exists --no-owner \
  --role=getmatics --single-transaction < "$f"
[ "$(sql "SELECT email FROM users")" = "a@example.test" ] || fail "user not restored"
[ "$(sql "SELECT count(*) FROM pg_policies")" = "$before" ] || fail "RLS policies not restored"
[ "$(sql "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tableowner <> 'getmatics'")" = 0 ] ||
  fail "tables not owned by the app's role"

echo "== a failed off-server copy is reported, the local backup is kept"
docker stop -t 1 $P-s3 >/dev/null
# One attempt is enough here; with rclone's default retries this step takes 13 minutes.
dc exec -T -e RCLONE_RETRIES=1 -e RCLONE_LOW_LEVEL_RETRIES=1 backup \
  sh /usr/local/bin/backup.sh once && fail "failure not noticed (offsite)"
[ "$(ls backups/getmatics-*.dump | wc -l)" = 2 ] || fail "local backup missing"
docker logs $P-ping 2>&1 | grep -q 'GET /check/fail ' || fail "monitor not told about failure"

echo "== a failed dump is reported and deletes nothing"
dc exec -T -e PGUSER=getmatics -e PGPASSWORD=app-test backup sh /usr/local/bin/backup.sh once &&
  fail "failure not noticed (dump)"
[ "$(ls backups/getmatics-*.dump | wc -l)" = 2 ] || fail "good backups changed"
dc exec -T backup sh /usr/local/bin/backup.sh check && fail "still healthy after a failure"
echo "All backup checks passed."
