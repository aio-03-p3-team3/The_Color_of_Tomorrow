#!/usr/bin/env bash
set -euo pipefail

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ON_ERROR_STOP=1 --set=app_user="$APP_DB_USER" \
  --single-transaction --file=- <<'SQL'
CREATE SCHEMA IF NOT EXISTS game AUTHORIZATION :"app_user";
CREATE SCHEMA IF NOT EXISTS integration AUTHORIZATION :"app_user";
SQL
