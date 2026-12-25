#!/bin/sh
# Runs once, when the database volume is first created. The app's role is NOT a
# superuser and cannot bypass Row Level Security, exactly like local development.
set -eu
psql -v ON_ERROR_STOP=1 --username postgres -v pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE getmatics LOGIN PASSWORD :'pw' NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE getmatics OWNER getmatics;
SQL
